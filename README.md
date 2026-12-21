# 4Dpapers

**Write scientific papers where the 3D figures stay alive.** Rotate them, switch fields, and scrub through time right in the browser — then export the whole paper to HTML or PDF.

![A cardiac electrophysiology simulation — a translucent heart wall with its Purkinje conduction network, rendered as a live figure in 4Dpapers](media/heart-purkinje.png)

### ▶ [See a live paper in your browser](https://4dpapers.github.io/4dpapers/) — no install, just click

---

## Run it yourself in one command

You need [Docker](https://docs.docker.com/get-docker/). Then:

```bash
git clone https://github.com/4dpapers/4dpapers.git
cd 4dpapers
cp .env.example .env
FOURD_WORKSPACE=./examples/niederer docker compose up
```

The first run builds the image from source (several minutes). To use the
published image instead: `IMAGE=ghcr.io/4dpapers/4dpapers:0.2.0 docker compose up`.

Open **http://localhost:5006** — you'll land in the editor with the example cardiac
paper already loaded. Press **Compile**: its 3D figures come up live. Rotate one, switch its
field, press ▶ to animate.

That's the whole app: a file tree, a Markdown editor, and a live preview, in one browser tab.
It is published on `127.0.0.1` only, so nothing but your machine can reach it.

---

## User guide

New to 4Dpapers? The [user guide](docs/guide/getting-started.md) takes you from
install to a finished paper, and has a page for each topic:
[shortcodes](docs/guide/shortcodes.md), [data formats](docs/guide/data-formats.md),
[saved views](docs/guide/saved-views.md) and
[troubleshooting](docs/guide/troubleshooting.md).

---

## Without Docker, or from a terminal

4Dpapers is also a Python library with a command line. You need Python 3.11+,
[Quarto](https://quarto.org) 1.8, and `lualatex` for PDF.

```bash
python3 -m venv venv
venv/bin/pip install -e .
venv/bin/fourdpapers init my-paper
venv/bin/fourdpapers serve --workspace my-paper
```

`init` makes the directory a workspace (and gives an empty one a starter
paper); `serve` starts the same dashboard on http://localhost:5006.

Every other command prints JSON, which makes the tool easy to drive from a
script or an AI agent:

```bash
venv/bin/fourdpapers inspect examples/niederer/data/niederer/niederer.vtk.series
venv/bin/fourdpapers snapshot examples/niederer/data/niederer/niederer.vtk.series --field Vm -o vm.png
venv/bin/fourdpapers validate my-paper/main.qmd
venv/bin/fourdpapers render my-paper/main.qmd --to html
venv/bin/fourdpapers render my-paper/main.qmd --to pdf
```

`inspect` lists a dataset's time steps and fields with their ranges;
`snapshot` renders one picture of it without any paper; `validate` reports a
paper's problems with file and line before you render it. The full reference
is [AGENTS.md](AGENTS.md).

---

## Export one result without creating a paper (beta)

Quick Export accepts one supported simulation file or OpenFOAM case and keeps
only two artifacts: the interactive figure HTML and a self-contained document
HTML. Its generated Quarto project, cache, and state live in a temporary
workspace; the source directory is mounted read-only.

```bash
docker compose build
./development/quick-export/4d-quick.sh /path/to/result.vtu
```

The retained files go to `4dpapers-exports/` beside the source by default. See
the [Quick Export reference](development/quick-export/README.md) for a custom
output directory and the current verification evidence.

---

## Make your own figure

A paper is a Quarto Markdown file (`.qmd`). Drop your data under `data/`, then add one shortcode:

```markdown
{{< 4d-image
  id="fig-aorta"
  src="data/aorta.foam"
  field="U"
  fields="U,p"
  time="last"
  caption="Velocity magnitude"
>}}
```

Click **Compile** in the dashboard and the figure appears — interactive in HTML, a static
snapshot in PDF. That's the core loop: **add data → write a shortcode → compile.**

Formats tested against real files in this repository: the VTK family (`.vtu`, `.vtp`, `.vtk`,
`.pvd`, `.series` and the other XML kinds), XDMF + HDF5, STL/OBJ/PLY, Gmsh, MED, generic HDF5,
and Plotly JSON. OpenFOAM (reconstructed and decomposed), CGNS and Exodus are tested against
small hand-built cases only; EnSight and Abaqus meshes have no real fixture yet. See the
[format table](AGENTS.md#3-data).

---

## What you can do

- **Interactive 3D figures** for simulation and mesh data, with live field switching (`U`, `p`, `T`, `Vm`, …)
- **Time animation** for multi-step datasets — a ▶ button appears automatically
- **Multi-panel and time-series layouts** with synchronized cameras
- **HTML and PDF export** from the same source
- Optional AI sidebar and signed HTML output

AI is opt-in. Prompts and selected paper context go to the provider you
configure; do not send private or embargoed research without reviewing that
provider's data policy. Ollama is available for a local-model workflow.

---

## Use your own paper

Point the app at any folder on your machine instead of the example:

```bash
FOURD_WORKSPACE=/path/to/your/project docker compose up
```

If the folder has no paper yet, 4Dpapers gives it a starter Quarto project. For the smoothest
workflow, open that same folder in your IDE while Docker runs the app — you edit files on the host,
the app renders them. See [Using 4Dpapers with an IDE](docs/ide-workflow.md).

A typical project looks like:

```text
your-project/
├── main.qmd          # the paper (Quarto Markdown)
├── sections/         # reusable content included by main.qmd
├── data/             # your simulation / mesh data
├── references.bib
├── _quarto.yml
├── _extensions       # link to the 4Dpapers Quarto extension (made by `fourdpapers init`)
├── state/            # generated figures, saved cameras and selections
└── _output/          # compiled HTML / PDF
```

---

## Configuration

Copy `.env.example` to `.env` and change only what you need. The common ones:

| Variable | Purpose |
|---|---|
| `PORT` | Dashboard port, default `5006` |
| `FOURD_WORKSPACE` | Host paper folder mounted at `/workspace` |
| `FOURD_API_KEY` | Key for dashboard and API access. Required for anything but your own machine |
| `FOURD_APP_PUBLISH` | Where Docker publishes the port, default `127.0.0.1:5006:5006` |
| `FOURD_ALLOWED_ORIGIN` | The public origin when served behind a proxy |
| `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY` | Enable AI providers |

Full list: [`.env.example`](.env.example).

**The API key is a shell-equivalent credential.** Whoever holds it can write a paper and
render it, and rendering runs code (Quarto cells, filters, hooks). Give it only to people you
would give a shell on that machine. Without a key the app starts only when nothing but your
own machine can reach it.

---

## Deploying to a server

4Dpapers is **single-tenant** — one workspace, one user. It's built to run locally or on a private
host, not as a multi-user service. To put it behind HTTPS on a single Docker host (Caddy terminates
TLS in front of the app):

```bash
cp .env.production.example .env.production
$EDITOR .env.production        # set a strong FOURD_API_KEY
docker compose --env-file .env.production -f docker-compose.yml -f docker-compose.prod.yml up -d
```

This serves the app publicly through Caddy on `80/443` and drops it to an unprivileged user
after startup. It refuses to start without `FOURD_API_KEY`. Details:
[Docker deployment guide](docs/docker-deployment.md).

---

## Troubleshooting

| Symptom | Try |
|---|---|
| Dashboard does not load | `docker compose logs -f` |
| Fields are missing | `fourdpapers inspect <data>` lists the exact field names; `fourdpapers validate <paper>` checks them |
| A figure ignores the `field` or `time` you wrote | A selection saved from the browser overrides it (the build log says so). `fourdpapers state clear <id>` |
| Mesh looks too simplified | Add `decimate="none"` to the shortcode |
| XDMF fails to load | Keep the companion `.h5` file next to the `.xdmf` |
| Volume permission error | Check host folder permissions |

---

## License

Source-available under a dual-license model:

- Free for non-commercial research and educational use
- Paid commercial license required for company/internal commercial use

See [LICENSE.md](LICENSE.md).

Questions and setup help belong in [GitHub Discussions](https://github.com/4dpapers/4dpapers/discussions).
For bugs, security reports, and contributions, see [SUPPORT.md](SUPPORT.md),
[SECURITY.md](SECURITY.md), and [CONTRIBUTING.md](CONTRIBUTING.md).
