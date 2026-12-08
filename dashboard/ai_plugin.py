"""AI chat: proxy a conversation to a provider whose key lives on the server.

Provider keys never leave the server and are never accepted from a request.
Provider calls are asynchronous, so a slow model does not stall other requests.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from tornado.httpclient import AsyncHTTPClient, HTTPClientError, HTTPRequest

from dashboard.http import ApiError, ApiHandler
from dashboard.settings import Settings

_MAX_CONVERSATION_CHARS = 400_000
_ANTHROPIC_MAX_TOKENS = 4096


@dataclass(frozen=True)
class Provider:
    id: str
    name: str
    default_model: str

    def available(self, cfg: Settings) -> bool:
        return self.id == "ollama" or self._key(cfg) is not None

    def _key(self, cfg: Settings) -> str | None:
        return getattr(cfg, f"{self.id}_api_key", None)


PROVIDERS: dict[str, Provider] = {
    provider.id: provider
    for provider in (
        Provider("ollama", "Ollama (Local)", "llama3"),
        Provider("openai", "OpenAI", "gpt-4o"),
        Provider("anthropic", "Anthropic", "claude-sonnet-5-5"),
        Provider("gemini", "Google Gemini", "gemini-2.5-pro"),
    )
}


def load_personas(path: Path) -> list[dict[str, str]]:
    """Read the persona file. A missing or malformed file is a deployment
    error and raises, rather than quietly serving different personas."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    agents = data.get("agents") if isinstance(data, dict) else None
    if not isinstance(agents, list) or not agents:
        raise ValueError(f"{path}: expected a non-empty 'agents' list")
    personas = []
    for agent in agents:
        if not isinstance(agent, dict) or not agent.get("id") or not agent.get("system_prompt"):
            raise ValueError(f"{path}: every agent needs an id and a system_prompt")
        personas.append({
            "id": str(agent["id"]),
            "name": str(agent.get("name", "")),
            "description": str(agent.get("description", "")),
            "system_prompt": str(agent["system_prompt"]),
        })
    if not any(persona["id"] == "default" for persona in personas):
        raise ValueError(f"{path}: an agent with id 'default' is required")
    return personas


def _system_prompt(personas: list[dict[str, str]], persona_id: str) -> str:
    by_id = {persona["id"]: persona for persona in personas}
    if persona_id not in by_id:
        raise ApiError(400, f"Unknown persona: {persona_id}")
    return by_id[persona_id]["system_prompt"]


def _conversation(raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, list) or not raw:
        raise ApiError(400, "messages must be a non-empty list")
    messages = []
    for item in raw:
        if (
            not isinstance(item, dict)
            or item.get("role") not in ("user", "assistant")
            or not isinstance(item.get("content"), str)
        ):
            raise ApiError(400, "each message needs role 'user' or 'assistant' and string content")
        messages.append({"role": item["role"], "content": item["content"]})
    if sum(len(message["content"]) for message in messages) > _MAX_CONVERSATION_CHARS:
        raise ApiError(413, "conversation is too long")
    return messages


def build_request(
    cfg: Settings, provider: str, model: str, system_prompt: str, messages: list[dict[str, str]]
) -> HTTPRequest:
    """The provider HTTP request for one chat turn."""
    headers = {"Content-Type": "application/json"}
    with_system = [{"role": "system", "content": system_prompt}, *messages]
    if provider == "ollama":
        url = cfg.ollama_url
        body: dict[str, Any] = {"model": model, "messages": with_system, "stream": False}
    elif provider == "openai":
        url = cfg.openai_url
        headers["Authorization"] = f"Bearer {cfg.openai_api_key}"
        body = {"model": model, "messages": with_system}
    elif provider == "gemini":
        url = cfg.gemini_url
        headers["Authorization"] = f"Bearer {cfg.gemini_api_key}"
        body = {"model": model, "messages": with_system}
    else:
        url = cfg.anthropic_url
        headers["x-api-key"] = cfg.anthropic_api_key or ""
        headers["anthropic-version"] = "2023-06-01"
        body = {
            "model": model,
            "max_tokens": _ANTHROPIC_MAX_TOKENS,
            "system": system_prompt,
            "messages": messages,
        }
    return HTTPRequest(
        url,
        method="POST",
        headers=headers,
        body=json.dumps(body),
        connect_timeout=min(10.0, cfg.chat_timeout_s),
        request_timeout=cfg.chat_timeout_s,
    )


def extract_reply(provider: str, payload: Any) -> str:
    """The assistant's text from a provider response body."""
    if not isinstance(payload, dict):
        raise ValueError("response is not a JSON object")
    if provider == "ollama":
        return str((payload.get("message") or {}).get("content", ""))
    if provider == "anthropic":
        blocks = payload.get("content") or []
        return "".join(
            block.get("text", "") for block in blocks
            if isinstance(block, dict) and block.get("type") == "text"
        )
    choices = payload.get("choices") or [{}]
    return str((choices[0].get("message") or {}).get("content", ""))


class ProvidersHandler(ApiHandler):
    """GET /api/providers: the providers this server can reach."""

    def get(self) -> None:
        providers = []
        for provider in PROVIDERS.values():
            available = provider.available(self.cfg)
            providers.append({
                "id": provider.id,
                "name": provider.name,
                "available": available,
                "default_model": provider.default_model,
                "models": [provider.default_model] if available else [],
            })
        self.write({"providers": providers})


class AgentsHandler(ApiHandler):
    """GET /api/agents: persona ids for the ``persona`` field of a chat request.
    Off unless FOURD_EXPOSE_AGENTS=1; system prompts are never returned."""

    def get(self) -> None:
        if not self.cfg.expose_agents:
            raise ApiError(404, "Agent metadata is disabled")
        self.write({
            "agents": [
                {key: persona[key] for key in ("id", "name", "description")}
                for persona in self.services.personas
            ]
        })


class AIChatHandler(ApiHandler):
    """POST /api/ai/chat ``{"messages": [{role, content}], "provider"?, "model"?, "persona"?}``."""

    async def post(self) -> None:
        self.rate_limit(self.services.chat_limiter)
        body = self.json_body()
        provider_id = body.get("provider", "ollama")
        provider = PROVIDERS.get(provider_id) if isinstance(provider_id, str) else None
        if provider is None:
            raise ApiError(400, f"Unknown provider: {provider_id}")
        if not provider.available(self.cfg):
            raise ApiError(400, f"{provider.name} is not configured on this server.")
        model = body.get("model") or provider.default_model
        persona = body.get("persona", "default")
        if not isinstance(model, str) or not isinstance(persona, str):
            raise ApiError(400, "model and persona must be strings")

        request = build_request(
            self.cfg,
            provider.id,
            model,
            _system_prompt(self.services.personas, persona),
            _conversation(body.get("messages")),
        )
        try:
            response = await AsyncHTTPClient().fetch(request)
            reply = extract_reply(provider.id, json.loads(response.body))
        except HTTPClientError as exc:
            if exc.code == 599:
                raise ApiError(502, f"Could not reach {provider.name}: {exc.message}") from exc
            raise ApiError(502, f"{provider.name} returned HTTP {exc.code}") from exc
        except (OSError, ValueError) as exc:
            raise ApiError(502, f"Could not get a reply from {provider.name}: {exc}") from exc
        self.write({"status": "ok", "reply": reply})


ROUTES = [
    (r"/api/providers", ProvidersHandler),
    (r"/api/agents", AgentsHandler),
    (r"/api/ai/chat", AIChatHandler),
]
