# Niederer Preview

This file gives a git-visible preview of the shipped Niederer example without
committing the full generated HTML output.

## What This Example Covers

- `4d-image`: one live Niederer slab figure
- `4d-panel`: a synced first-vs-last comparison
- `4d-timeseries`: a synchronized timestep strip
- `4d-graph`: a Plotly JSON graph embed

## Static Preview Images

### Single Figure

![Niederer slab preview](preview/slab.png)

### Synced Panel

![Niederer synced panel preview](preview/panel.png)

### Plotly Graph

![Niederer Plotly graph preview](preview/graph.png)

## Live Render

The live render is published by the GitHub Pages workflow in
[.github/workflows/example-preview-pages.yml](../../.github/workflows/example-preview-pages.yml).

Locally, from the repository root with the package installed
(`venv/bin/pip install -e .`), render a copy so the example directory stays
clean:

```bash
cp -R examples/niederer /tmp/niederer
venv/bin/fourdpapers init /tmp/niederer
venv/bin/fourdpapers render /tmp/niederer/main.qmd --to html
```

The result is one self-contained file, `/tmp/niederer/_output/main-standalone.html`.
