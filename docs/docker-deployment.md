# Docker deployment

4Dpapers is single-tenant: one workspace, one user (or a few people who trust
each other with a shell). The image holds the app, Python, Quarto 1.8.27 and
TeX; your paper lives in a directory mounted at `/workspace`.

## On your own machine

```bash
cp .env.example .env
docker compose up
```

The first run builds the image from source. The dashboard is at
http://localhost:5006 and the workspace is `./workspace` (created, with a
starter paper, if it does not exist). To open another paper:

```bash
FOURD_WORKSPACE=/path/to/paper docker compose up
```

Compose publishes the port on `127.0.0.1` only. That is why the app starts
without an API key: nothing but this machine can reach it.

On every start the container runs `fourdpapers init /workspace`, which adds
what a workspace is missing (`_quarto.yml`, `state/`, `_output/`, links to the
image's Quarto extension and render profiles, a starter paper in an empty
directory) and never overwrites a file. Set `SKIP_INIT=true` to skip the
starter paper.

Render from a terminal instead of the dashboard:

```bash
docker compose exec 4dpapers fourdpapers render /workspace/main.qmd --to html
docker compose exec 4dpapers fourdpapers render /workspace/main.qmd --to pdf
```

The files land in `_output/` of your workspace. All `fourdpapers` commands
(see [AGENTS.md](../AGENTS.md)) work the same way inside the container.

## Reaching it from another machine

Do not publish the port beyond loopback without a key. **The API key is a
shell-equivalent credential**: whoever holds it can write a paper and render
it, and rendering runs code inside the container.

```bash
# .env
FOURD_API_KEY=<output of: python3 -c "import secrets; print(secrets.token_urlsafe(32))">
FOURD_APP_PUBLISH=0.0.0.0:5006:5006
```

The server refuses to start without a key when the port is published beyond
loopback, or when `FOURD_ALLOWED_ORIGIN`, `FOURD_ALLOWED_HOSTS` or
`FOURD_TRUSTED_PROXIES` say it is served under a public name or through a
proxy. `FOURD_ALLOW_INSECURE=1` overrides this; do not use it on a network
you do not control.

Plain HTTP sends the key in clear. For anything beyond a trusted LAN, use the
HTTPS setup below.

## Behind HTTPS on one host

`docker-compose.prod.yml` adds Caddy, which obtains a certificate and forwards
to the app.

```bash
cp .env.production.example .env.production
$EDITOR .env.production
docker compose --env-file .env.production -f docker-compose.yml -f docker-compose.prod.yml up -d
```

Set at least:

| Variable | |
|---|---|
| `APP_DOMAIN` | the public hostname; DNS must point at this host and ports 80 and 443 must be open |
| `FOURD_API_KEY` | a long random secret; without one the app refuses to start |
| `FOURD_ALLOWED_ORIGIN` | `https://<APP_DOMAIN>` |
| `FOURD_WORKSPACE` | a directory used for nothing else (`FOURD_CHOWN_WORKSPACE=1` changes its owner) |
| `IMAGE` | a pinned published image, e.g. `ghcr.io/4dpapers/4dpapers:<version>` |
| `FOURD_TRUSTED_PROXIES` | the Docker network Caddy talks from, so rate limits apply per visitor; the example trusts all private ranges, narrow it to the compose network if you can |

With `FOURD_DROP_PRIVILEGES=1` (set in the example) the server runs as the
unprivileged user `fourd` (uid 10001) after preparing the workspace.

## Signing exported HTML

Exported HTML can carry an Ed25519 signature that `/api/verify` and
`scripts/verify_signed_html.py` check.

```bash
python scripts/generate_signing_keys.py --private-key deploy/signing-keys/private.pem --public-key deploy/signing-keys/public.pem
```

Compose mounts `deploy/signing-keys/` (or `FOURD_SIGNING_KEYS_HOST_DIR`)
read-only at `/run/secrets/4dpapers`. Then set
`FOURD_SIGNING_PRIVATE_KEY_PATH=/run/secrets/4dpapers/private.pem` and
`FOURD_SIGNING_PUBLIC_KEY_PATH=/run/secrets/4dpapers/public.pem`. Keep keys out
of the workspace. Rendered documents do not see these variables; the server
signs the finished file.

## Checking an image

```bash
tests/e2e/smoke_deployment.sh
```

Builds the image, starts it with a key as the unprivileged user on a fresh
workspace, compiles the starter paper, exports a PDF and checks that protected
routes need the key. `SKIP_BUILD=1 IMAGE_TAG=<tag>` tests an existing image.
CI runs it on every pull request.

## Environment

The container reads `.env` (or `FOURD_ENV_FILE`). Compose variables:

| Variable | Default | |
|---|---|---|
| `FOURD_WORKSPACE` | `./workspace` | host directory mounted at `/workspace` |
| `FOURD_APP_PUBLISH` | `127.0.0.1:5006:5006` | Docker port spec; also tells the app how it is published |
| `IMAGE` | `4dpapers-local` | image to run; unset builds from source |
| `SKIP_INIT` | `false` | `true`: no starter paper in an empty workspace |
| `FOURD_DROP_PRIVILEGES` | `0` | `1`: run the server as `fourd` |
| `FOURD_CHOWN_WORKSPACE` | `0` | `1`: give the workspace to `fourd` first |

The server's own variables are listed in [AGENTS.md](../AGENTS.md#7-the-server)
and explained in [`.env.example`](../.env.example).

## Troubleshooting

| Symptom | Check |
|---|---|
| Container keeps restarting | `docker compose logs 4dpapers`: "REFUSING TO START" means no API key on a setup other machines can reach |
| Browser shows "Host not allowed" | the hostname you use is not `localhost` or an IP: add it to `FOURD_ALLOWED_HOSTS` |
| Compile fails with "No such kernel" | the image predates the Jupyter kernel fix: rebuild it |
| Files written by the app are owned by root | set `FOURD_DROP_PRIVILEGES=1` and `FOURD_CHOWN_WORKSPACE=1` |
| A figure shows old data | `docker compose exec 4dpapers fourdpapers validate /workspace/main.qmd`, then delete `state/figures/` to rebuild everything |
