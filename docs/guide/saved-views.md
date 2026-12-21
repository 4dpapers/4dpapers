# Saved views

A **view** is the camera of a figure (where you look from) and, in the live
figure, the field and time step it opens on. You choose a view by turning the
figure in the browser editor, or from the command line. 4Dpapers saves it in
the `state/` folder of your paper and uses it every time you render, in HTML
and in PDF. That is how the PDF shows the angle you picked.

## What is saved, and where

| File | Holds |
|---|---|
| `state/camera_<id>.json` | the camera of figure `<id>` |
| `state/field_<id>.json` | the field and time step it opens on |
| `state/camera_<id>_lock.json` | whether its camera is locked |

You rarely need to open these. Use the commands below.

## Saved selections win over the paper

This is the one rule to remember.

If a field or time step was saved for a figure, it is used **instead of** the
`field` and `time` you wrote in the shortcode. The render prints a warning
that names the figure and the two values. Here is what it looks like when
the paper says `field="Vm" time="last"` and a browser selection says
`activationTime`, step 2:

```text
WARNING: figure 'niederer-slab' (main.qmd:12): the selection saved from the browser overrides the
shortcode: field="Vm" → "activationTime", time="last" → "2". ...
```

This lets a choice you made in the live figure reach the PDF. But it also
means that editing `field="..."` in the paper may seem to do nothing. When
that happens, either clear the saved selection:

```bash
fourdpapers state clear niederer-slab --project my-paper
```

or render once while ignoring saved selections:

```bash
fourdpapers render my-paper/main.qmd --to html --ignore-ui-state
```

`--ignore-ui-state` leaves the files in place. The next ordinary render uses
them again. Saved **cameras** are still used with `--ignore-ui-state`; only
the field and time are ignored. (Setting the environment variable
`FOURD_IGNORE_UI_STATE=1` does the same.)

Two small details: the frames of a `4d-timeseries` never take a saved time
step, and a saved field that your data does not have is ignored in favour of
the shortcode's.

## Commands

See what a figure has saved, and what its last build really shows (field,
step, time and colour ranges):

```bash
fourdpapers state show niederer-slab --project my-paper
```

Save a camera. It must be written out, not a preset name:

```bash
fourdpapers state set-camera niederer-slab --project my-paper --camera '{"position":[0.01,0.0015,0.06],"focal_point":[0.01,0.0015,0.0035],"view_up":[0,1,0]}'
```

The camera can also be a file: `--camera @camera.json`. A good way to find
one is to run `fourdpapers snapshot` with `--camera iso`, look at the picture,
and copy the `camera` block it prints, changing the numbers until the picture
is right.

Save the field and step a figure opens on:

```bash
fourdpapers state set-field niederer-slab --project my-paper --field activationTime --time 2
```

List every figure with something saved:

```bash
fourdpapers state list --project my-paper
```

Forget everything saved for a figure:

```bash
fourdpapers state clear niederer-slab --project my-paper
```

After changing a view, render again. Figures whose saved camera changed are
rebuilt; the rest are reused.
