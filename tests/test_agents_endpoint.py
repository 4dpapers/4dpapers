"""GET /api/agents and the persona file."""
from __future__ import annotations

from pathlib import Path

import pytest

from dashboard.ai_plugin import load_personas
from dashboard.settings import Settings
from tests.test_server_support import ServerTestCase


class AgentsHiddenTest(ServerTestCase):
    def test_agents_are_hidden_by_default(self):
        response = self.get("/api/agents")
        assert response.code == 404
        assert self.data(response) == {"error": "Agent metadata is disabled"}


class AgentsExposedTest(ServerTestCase):
    def settings_kwargs(self):
        return {"expose_agents": True}

    def test_agents_lists_the_shipped_personas_without_prompts(self):
        agents = self.data(self.get("/api/agents"))["agents"]
        assert [agent["id"] for agent in agents][:4] == [
            "default", "data_architect", "visualization_engineer", "technical_writer",
        ]
        assert len(agents) == 8
        for agent in agents:
            assert set(agent) == {"id", "name", "description"}
            assert agent["name"] and agent["description"]


def test_the_persona_file_ships_inside_the_dashboard_package():
    """The Docker image copies ``dashboard/``; a file elsewhere would be left behind."""
    path = Settings.__dataclass_fields__["agents_file"].default
    assert path.parent.name == "dashboard" and path.is_file()


def test_missing_or_malformed_persona_file_fails_loudly(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_personas(tmp_path / "agents.yaml")
    for content in ("agents: []\n", "- just a list\n", "agents:\n  - name: no id\n",
                    "agents:\n  - id: other\n    system_prompt: x\n"):
        bad = Path(tmp_path / "bad.yaml")
        bad.write_text(content, encoding="utf-8")
        with pytest.raises(ValueError):
            load_personas(bad)
