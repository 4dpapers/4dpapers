# Troubleshooting

Start with `fourdpapers validate`. It checks the paper and your data without
building anything, and tells you the file and line of each problem:

```bash
fourdpapers validate my-paper/main.qmd
```

The report has two lists. **Errors** stop a render. **Warnings** do not, but
usually mean something is not doing what you meant. Each item has a `code`.
This page says what each code means and what to do.

## Errors

### `missing-source`

The file in `src` is not there. The message prints the full path 4Dpapers
looked at. Check the spelling, and remember that a relative path starts from
the paper's folder. Case matters. A figure whose data is missing is still
rendered if it was built before, so a paper copied without its data keeps its
old figures.

### `unknown-field`

The field in `field` or `fields` is not in the data. The message lists the
fields the file does have; copy one of those exactly. Capital letters count.
`fourdpapers inspect <file>` shows the same list.

### `duplicate-id`

Two figures share an `id`, or a cell of a panel has the id of another figure.
Give each its own. The message says where the first one is.

### `unreadable-source`

The file exists but cannot be used. The message says why. Common causes:

- The file type is not one 4Dpapers opens. See [Data formats](data-formats.md).
- The file is damaged or cut short.
- An OpenFOAM case in the collated `processorsN/` layout. Run `reconstructPar`.
- For `4d-graph`: the file is not JSON, or is JSON but not a Plotly figure
  (it needs a `data` list).
- The data has no time steps.

### `unknown-shortcut`

You wrote `src="@name/..."` and `name` is not defined in `_shortcuts.yml`.
Add it (see [Shortcodes](shortcodes.md#shortcuts-for-long-paths)), or write the
full path. A misspelt shortcode *name*, like `4d-imag`, is a warning, not this.

### `project`

The folder is not set up for 4Dpapers: the extension is not linked, or
`_quarto.yml` does not list the pre-render step. Run `fourdpapers init` in the
folder. It adds what is missing and keeps your files.

## Warnings

### `shortcode`

A shortcode was written in a way 4Dpapers does not understand, and it was
ignored. The message says which. The usual causes are a misspelt shortcode
name (`4d-imag`), an attribute that does not exist for that shortcode
(`colour="red"`), or a value without a name (write `field="Vm"`, not `"Vm"`).
Compare with the [shortcode reference](shortcodes.md).

### `time-out-of-range`

`time="40"` on data with 8 steps. The nearest step is shown instead. Steps
count from 0, so the last of 8 is 7. Use `time="last"` to always mean the end.

## When a render fails

A failed render prints `"ok": false`, an `error`, and a `log` with the end of
the Quarto output. Read the last lines of the log first. If one figure could
not be built, the log names it with its file and line; the other figures are
still built before the render stops.

### Quarto is missing

The report says `quarto executable not found; install Quarto`. Install Quarto
from <https://quarto.org/docs/get-started/>, version 1.8, and check that
`quarto --version` works in the same terminal. 4Dpapers also looks in the
usual install places (`/usr/local/bin`, `/opt/homebrew/bin`,
`/Applications/quarto/bin`, `/opt/quarto/bin`).

### `lualatex` is missing (PDF only)

HTML does not need it. PDF does, and the PDF render fails with a LaTeX error in
the log. Install TeX Live (or MacTeX on a Mac), check that `lualatex
--version` works, then render again. Until then, use `--to html`.

### The PDF shows a different view than the browser

Cameras you saved are used in the PDF. If you only rotated a figure without
saving, it is not. See [Saved views](saved-views.md).

## Things that look wrong but are not errors

**A figure ignores the `field` or `time` I wrote.** A selection saved from the
browser overrides it, and the render log says so. Run `fourdpapers state clear
<id>`, or render with `--ignore-ui-state`. See [Saved views](saved-views.md).

**The surface looks too coarse.** Heavy surfaces are simplified. Add
`decimate="none"`.

**The paper still shows an old figure.** Delete the `state/figures` folder and
render again. Do not edit files inside `state/figures` or `_output`: they are
rebuilt.

**A figure says "is not yet rendered".** The figure has not
been built yet. Render or Compile once.
