# Shortcodes

A shortcode is one line of your paper that turns into a figure. You write it
in the `.qmd` file, between `{{<` and `>}}`.

```markdown
{{< 4d-image id="slab" src="data/niederer/niederer.vtk.series" field="Vm" >}}
```

This page lists every shortcode and every attribute it understands. The
examples use the Niederer slab in `examples/niederer`; replace the paths with
your own data.

## Rules that apply to all of them

- **`id`** must be made of letters, digits, `-` and `_`, and must be different
  in every figure of the paper. (`4d-subimages` is the one exception.)
- Write each attribute as `name="value"`, with the quotes. A bare word is
  ignored with a warning.
- An attribute 4Dpapers does not know is ignored with a warning. Run
  `fourdpapers validate` to see the warnings.
- To show a shortcode as text in your paper, write it with three braces:
  `{{{< 4d-image >}}}`. Shortcodes inside code blocks and inline code are not
  run either.

## Time

`time` can be `first`, `mid` (the default), `last`, or a step number starting
at 0. A number past the end is moved to the nearest step, and `validate` warns
you. To see how many steps your data has, run `fourdpapers inspect`.

## Shortcuts for long paths

If you keep your data outside the paper's folder, give the folder a name in a
file called `_shortcuts.yml` next to your paper:

```yaml
shortcuts:
  cases:
    path: /data/simulations
```

Then write `src="@cases/aorta/aorta.foam"`.

## Styles

`style="dark"` looks up `dark` in a file called `_4dpaper_styles.yml` next to
your paper. A style can set the background, the axis colour, the colour map,
and a colour map for each field:

```yaml
defaults:
  cmap: viridis
styles:
  dark:
    background: black
    axis_color: white
    fields:
      U: plasma
```

## Decimation

Large surfaces are simplified before they are drawn: above 150,000 triangles
the mesh is reduced to about that many. This keeps the page light. Use
`decimate="none"` to draw every face, or `decimate="0.8"` to remove 80% of
them.

## The shortcodes

### `4d-image`

One live figure: a 3D view the reader can turn, with a field menu and, when the data has several steps, a play button.

<!-- BEGIN GENERATED 4d-image -->

| Attribute | What it does |
|---|---|
| `id` | A short name for the figure: letters, digits, `-` and `_`. Every figure needs its own. |
| `caption` | The text printed under the figure. |
| `height` | How tall the figure is, for example `500px`. |
| `decimate` | Simplify a heavy surface: `auto` (the default), `none`, or the fraction of faces to remove, such as `0.8`. |
| `field` | The field shown when the figure opens. |
| `fields` | The fields the reader can switch between, separated by commas. |
| `src` | The data file or folder. A path from the paper's folder, or `@name/path` (see [Shortcuts](#shortcuts-for-long-paths)). |
| `stride` | Use every nth step of the timeline. |
| `style` | A named look from `_4dpaper_styles.yml`. |
| `time` | The step shown: `first`, `mid` (the default), `last`, or a step number. |

<!-- END GENERATED 4d-image -->

```markdown
{{< 4d-image
    id="slab"
    src="data/niederer/niederer.vtk.series"
    field="Vm"
    fields="Vm,activationTime"
    time="last"
    caption="Activation of the slab at the last step."
>}}
```

### `4d-panel`

A grid of live figures. Each cell has its own source and numbers: `src1` goes with `id1`, `field1`, and so on.

<!-- BEGIN GENERATED 4d-panel -->

| Attribute | What it does |
|---|---|
| `id` | A short name for the figure: letters, digits, `-` and `_`. Every figure needs its own. |
| `caption` | The text printed under the figure. |
| `height` | How tall the figure is, for example `500px`. |
| `camera` | `independent` (the default) or `sync`, which makes all the figures turn together. |
| `decimate` | Simplification for every cell that does not set its own. |
| `layout` | The grid as `COLSxROWS`, for example `2x1`. |
| `stride` | Every nth step for every cell that does not set its own. |
| `style` | A named look for every cell that does not set its own. |
| `decimate1`, `decimate2`, … | Simplification for this cell. |
| `field1`, `field2`, … | The field this cell shows. |
| `fields1`, `fields2`, … | The fields the reader can switch between in this cell. |
| `id1`, `id2`, … | The name of this cell's figure. A cell without one is skipped. |
| `src1`, `src2`, … | The data of this cell. |
| `stride1`, `stride2`, … | Every nth step for this cell. |
| `style1`, `style2`, … | The named look of this cell. |
| `time1`, `time2`, … | The step this cell shows. |

<!-- END GENERATED 4d-panel -->

```markdown
{{< 4d-panel
    id="before-after"
    layout="2x1"
    camera="sync"
    caption="First and last step side by side."
    src1="data/niederer/niederer.vtk.series"
    id1="first-step"
    field1="Vm"
    time1="first"
    src2="data/niederer/niederer.vtk.series"
    id2="last-step"
    field2="Vm"
    time2="last"
>}}
```

### `4d-timeseries`

One row of frames from one source, each frame at a different time. The cameras turn together.

<!-- BEGIN GENERATED 4d-timeseries -->

| Attribute | What it does |
|---|---|
| `id` | A short name for the figure: letters, digits, `-` and `_`. Every figure needs its own. |
| `caption` | The text printed under the figure. |
| `height` | How tall the figure is, for example `500px`. |
| `decimate` | Simplify a heavy surface: `auto` (the default), `none`, or the fraction of faces to remove, such as `0.8`. |
| `field` | The field shown in every frame. |
| `src` | The data file or folder. A path from the paper's folder, or `@name/path` (see [Shortcuts](#shortcuts-for-long-paths)). |
| `steps` | How many frames to show. The default is 4. |
| `style` | A named look from `_4dpaper_styles.yml`. |
| `times` | The frames to show, instead of `steps`: for example `0,2,last`. |

<!-- END GENERATED 4d-timeseries -->

```markdown
{{< 4d-timeseries
    id="strip"
    src="data/niederer/niederer.vtk.series"
    field="Vm"
    times="0,2,4,last"
    caption="Four moments of the simulation."
>}}
```

### `4d-multi-image`

Several data sets drawn in one scene, for example a heart wall and its conduction network. Each source has its own numbered attributes.

<!-- BEGIN GENERATED 4d-multi-image -->

| Attribute | What it does |
|---|---|
| `id` | A short name for the figure: letters, digits, `-` and `_`. Every figure needs its own. |
| `caption` | The text printed under the figure. |
| `height` | How tall the figure is, for example `500px`. |
| `stride` | Every nth step, for all sources. |
| `style` | A named look for the whole scene. |
| `time` | The step shown, for all sources. |
| `cmap1`, `cmap2`, … | The colour map of this source, for example `viridis`. |
| `colorbar1`, `colorbar2`, … | Whether this source shows a colour bar. |
| `decimate1`, `decimate2`, … | Simplification for this source. |
| `field1`, `field2`, … | The field this source shows. |
| `fields1`, `fields2`, … | The fields the reader can switch between for this source. |
| `line_width1`, `line_width2`, … | The line width of this source, for sources drawn as lines. |
| `opacity1`, `opacity2`, … | How see-through this source is, from 0 to 1. |
| `src1`, `src2`, … | The data of this source. You need at least one. |

<!-- END GENERATED 4d-multi-image -->

```markdown
{{< 4d-multi-image
    id="two-layers"
    time="last"
    src1="data/niederer/niederer.vtk.series"
    field1="Vm"
    cmap1="viridis"
    opacity1="0.5"
    src2="data/niederer/niederer.vtk.series"
    field2="activationTime"
    caption="The same slab drawn twice, the first layer see-through."
>}}
```

### `4d-video`

An MP4 video that plays through the time steps. Rendering it needs a little more time than the other figures.

<!-- BEGIN GENERATED 4d-video -->

| Attribute | What it does |
|---|---|
| `id` | A short name for the figure: letters, digits, `-` and `_`. Every figure needs its own. |
| `caption` | The text printed under the figure. |
| `height` | How tall the figure is, for example `500px`. |
| `field` | The field drawn in the video. |
| `fps` | Frames per second of the video. The default is 10. |
| `src` | The data file or folder. A path from the paper's folder, or `@name/path` (see [Shortcuts](#shortcuts-for-long-paths)). |
| `stride` | Use every nth step of the timeline. |
| `time` | The step shown in the poster picture. |

<!-- END GENERATED 4d-video -->

```markdown
{{< 4d-video
    id="slab-video"
    src="data/niederer/niederer.vtk.series"
    field="Vm"
    fps="5"
    caption="The slab over time."
>}}
```

### `4d-graph`

An ordinary chart from a Plotly JSON file. It is interactive in HTML and a picture in PDF.

<!-- BEGIN GENERATED 4d-graph -->

| Attribute | What it does |
|---|---|
| `id` | A short name for the figure: letters, digits, `-` and `_`. Every figure needs its own. |
| `caption` | The text printed under the figure. |
| `height` | How tall the figure is, for example `500px`. |
| `src` | The Plotly JSON file. |

<!-- END GENERATED 4d-graph -->

```markdown
{{< 4d-graph
    id="signal"
    src="data/plots/niederer_signal.json"
    caption="A signal over time."
>}}
```

### `4d-graph-panel`

A grid of Plotly charts.

<!-- BEGIN GENERATED 4d-graph-panel -->

| Attribute | What it does |
|---|---|
| `id` | A short name for the figure: letters, digits, `-` and `_`. Every figure needs its own. |
| `caption` | The text printed under the figure. |
| `height` | How tall the figure is, for example `500px`. |
| `gap` | The space between cells, for example `12px`. |
| `layout` | The grid as `COLSxROWS`, for example `2x1`. |
| `ncols` | The number of columns, instead of `layout`. |
| `alt1`, `alt2`, … | The text a screen reader says for this cell. |
| `cap1`, `cap2`, … | The caption of this cell. |
| `id1`, `id2`, … | The name of this cell's graph. A cell without one is skipped. |
| `src1`, `src2`, … | The Plotly JSON file of this cell. |

<!-- END GENERATED 4d-graph-panel -->

```markdown
{{< 4d-graph-panel
    id="signals"
    layout="2x1"
    src1="data/plots/niederer_signal.json"
    id1="signal-a"
    cap1="First chart"
    src2="data/plots/niederer_signal.json"
    id2="signal-b"
    cap2="Second chart"
>}}
```

### `4d-subimages`

A grid of ordinary pictures (PNG, JPEG, SVG). Nothing is generated: the pictures are shown as they are. This is the only shortcode that does not need an `id`.

<!-- This table is written by hand. The Python parser does not know 4d-subimages: it is
     handled by the Lua filter, _extensions/4dpaper/shortcodes.lua (fourd_subimages). -->
<!-- BEGIN HAND-WRITTEN 4d-subimages -->

| Attribute | What it does |
|---|---|
| `id` | An optional name for the figure, so you can refer to it. |
| `caption` | The text printed under the grid. |
| `layout` | The grid as `COLSxROWS`, for example `3x1`. |
| `ncols` | The number of columns, instead of `layout`. |
| `gap` | The space between pictures, for example `12px`. |
| `src1`, `src2`, … | The picture files, one per cell. |
| `cap1`, `cap2`, … | The caption of each picture. |
| `alt1`, `alt2`, … | The text a screen reader says for each picture. |

<!-- END HAND-WRITTEN 4d-subimages -->

```markdown
{{< 4d-subimages
    layout="2x1"
    caption="Two pictures side by side."
    src1="media/left.png"
    cap1="Left"
    src2="media/right.png"
    cap2="Right"
>}}
```

## Unsupported

`4d-pvsm` appears in some older papers. It has never produced anything, and
`validate` says so. Use `4d-image` instead.
