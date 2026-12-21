# Getting started

This page takes you from nothing to a finished paper in HTML and PDF. Every
command here was run on a copy of the example paper in `examples/niederer`.

## What you need

- Python 3.11 or newer.
- [Quarto](https://quarto.org), version 1.8. It builds the paper.
- `lualatex`, only if you want PDF. It comes with TeX Live or MacTeX.

Prefer not to install these? The Docker route in the [README](../../README.md)
has everything inside it.

## Install

From the folder you downloaded 4Dpapers into:

```bash
python3 -m venv venv
venv/bin/pip install -e .
```

Keep the `-e`. It lets 4Dpapers find its Quarto extension in the folder you
installed from. The commands below write `fourdpapers`; if you did not
activate the environment, write `venv/bin/fourdpapers`.

## Make a paper

```bash
fourdpapers init my-paper
```

This turns the folder `my-paper` into a paper project and, because the folder
was empty, adds a small starter paper. You get:

```text
my-paper/
├── main.qmd            the paper
├── sections/           parts of the paper, included by main.qmd
├── references.bib      your references
├── _quarto.yml         settings (leave this alone to begin with)
├── data/               put your simulation files here
├── state/              made for you: figures and saved views
└── _output/            made for you: the finished paper
```

You can run `init` again at any time. It never overwrites a file. To use
`init` on a folder that already holds a paper, run it there; it only adds the
missing pieces. Add `--no-starter` if you do not want the starter paper.

## Look at your data first

Before writing a figure, see what is in the file:

```bash
fourdpapers inspect examples/niederer/data/niederer/niederer.vtk.series
```

It lists the time steps and every field with its range. For the example it
reports 8 steps and the fields `Jsi`, `Vm`, `activationTime`,
`externalStimulusCurrent` and `ionicCurrent`. Use those exact names in your
shortcodes.

To see a picture:

```bash
fourdpapers snapshot examples/niederer/data/niederer/niederer.vtk.series --field Vm --time last -o vm.png
```

This writes `vm.png` (900 by 600 pixels) and prints which step, colour range
and camera it used. Nothing else is written, and you do not need a paper.
Add `--camera iso` (or `xy`, `xz`, `yz`, `-xy`, `-xz`, `-yz`) to look from
another side, and `--html figure.html` to get the live figure as well.

## Add a figure

Put your data in `data/`, then add a shortcode to `main.qmd`:

```markdown
{{< 4d-image id="slab" src="data/niederer/niederer.vtk.series" field="Vm" time="last" caption="Activation of the slab." >}}
```

The [shortcode reference](shortcodes.md) lists all the figure types.

## Check the paper

```bash
fourdpapers validate my-paper/main.qmd
```

This reads the paper and your data and reports mistakes with the file and line
number: a misspelt field, a missing file, two figures with the same `id`. It
is quick. Run it often. If it says `"ok": true`, you can render. If not, see
[Troubleshooting](troubleshooting.md).

One more error you may meet at first: `the 4dpaper extension is not linked
into this project`. Run `fourdpapers init` in that folder.

## Render

```bash
fourdpapers render my-paper/main.qmd --to html
fourdpapers render my-paper/main.qmd --to pdf
```

- **HTML** is one file, `_output/main-standalone.html`. Every figure is live
  inside it, so you can email it or open it from a USB stick. On the example
  it is 26 MB and took 40 seconds the first time and 9 seconds later.
- **PDF** is `_output/main.pdf`. Each figure appears as a picture of the same
  view. On the example it is 11 MB and took 13 seconds.

Add `-o file` to also copy the result somewhere else.

Each command prints a short report. `"ok": true` means it worked. If it
failed, the report ends with the end of the Quarto log, which says why.

Figures are only rebuilt when something about them changed, so the second
render is faster. To force a rebuild, delete the `state/figures` folder.

## Use the browser editor

If you prefer to write in a browser:

```bash
fourdpapers serve --workspace my-paper
```

Open <http://localhost:5006>. You get a file tree, an editor and a live
preview with a **Compile** button. Rotating a figure and switching its field
in the preview is how you [save a view](saved-views.md).

## Next

- [Shortcodes](shortcodes.md): every figure type.
- [Data formats](data-formats.md): what files 4Dpapers can open.
- [Saved views](saved-views.md): fixing the camera and the field.
- [Troubleshooting](troubleshooting.md).
