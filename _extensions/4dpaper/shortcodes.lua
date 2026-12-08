--[[
4Dpapers shortcodes.

The pre-render hook (4dpaper.py) writes every figure to state/figures/. These
handlers only embed what is already there, in one of four ways:

  interactive HTML, dashboard preview (FOURD_APP_MODE=1)
      <iframe src="/state/figures/<id>.html?v=<hash>">
  interactive HTML, standalone export
      <iframe data-fourd-inject="state/figures/<id>.html">, which the
      post-render hook inject_figures.py turns into srcdoc
  paper view (FOURD_PAPER_VIEW=1), the static HTML WeasyPrint prints
      <img src="/state/figures/<id>.png">
  every other format (LaTeX/PDF, docx, ...)
      a pandoc Figure holding the .pdf or .png

Handlers are exercised by tests/lua/harness.lua.
--]]

local FIG_DIR = "state/figures/"
local DEFAULT_FIGURE_HEIGHT = "600px"
local DEFAULT_PANEL_HEIGHT = "800px"
local DEFAULT_TIMESERIES_HEIGHT = "400px"
local GRAPH_PANEL_ROW_HEIGHT_PX = 450
local DEFAULT_GRID_GAP = "8px"

local APP_MODE = os.getenv("FOURD_APP_MODE") == "1"
local PAPER_VIEW = os.getenv("FOURD_PAPER_VIEW") == "1"

local FIGURE_STYLE = "margin:1.5rem 0;"
local IFRAME_STYLE = "border:none;border-radius:4px;display:block;"
local CELL_IFRAME_STYLE = "width:100%;height:100%;border:none;"
local NOTICE_STYLE =
  "border:2px dashed #888;padding:1rem;text-align:center;border-radius:4px;margin:1rem 0;"

local TOOLBAR_STYLE = [[
<style>
.plb-toolbar{
  display:flex;
  align-items:center;
  justify-content:flex-end;
  gap:8px;
  min-height:26px;
  padding:0 8px;
  background:rgba(18,18,26,0.82);
  border-bottom:1px solid rgba(255,255,255,0.09);
  font-family:system-ui,sans-serif;
  font-size:11px;
}
.plb-transport{
  display:flex;
  align-items:center;
  gap:6px;
  min-width:220px;
  flex:1;
}
.plb-play,
.plb-lock{
  background:none;
  border:none;
  color:#ccc;
  cursor:pointer;
  line-height:1;
}
.plb-play{
  flex-shrink:0;
  padding:0 1px;
  font-size:11px;
}
.plb-lock{
  flex-shrink:0;
  padding:0 2px;
  font-size:12px;
}
</style>
]]

-- ── Files ──────────────────────────────────────────────────────────────────

local function file_exists(path)
  local fh = io.open(path, "r")
  if not fh then return false end
  fh:close()
  return true
end

local function read_file(path)
  local fh = io.open(path, "rb")
  if not fh then return nil end
  local data = fh:read("*all")
  fh:close()
  return data
end

-- Changes whenever the file does, so a rebuilt figure is never served from
-- the browser cache.
local function file_version(path)
  local data = read_file(path)
  if not data then return "missing" end
  return pandoc.utils.sha1(data):sub(1, 12)
end

-- ── Text ───────────────────────────────────────────────────────────────────

local function html_escape(value)
  value = tostring(value or "")
  value = value:gsub("&", "&amp;")
  value = value:gsub("<", "&lt;")
  value = value:gsub(">", "&gt;")
  return value
end

local function attr_escape(value)
  value = html_escape(value)
  value = value:gsub('"', "&quot;")
  value = value:gsub("'", "&#39;")
  return value
end

local function is_valid_id(value)
  return value:match("^[A-Za-z0-9_-]+$") ~= nil
end

local function valid_css_length(value)
  if value == nil or value == "" then
    return false
  end
  return value:match("^%d+%.?%d*px$") or
         value:match("^%d+%.?%d*rem$") or
         value:match("^%d+%.?%d*em$") or
         value:match("^%d+%.?%d*vh$") or
         value:match("^%d+%.?%d*%%$")
end

-- Quarto hands back an empty element, not nil, for an attribute the author
-- did not write, so "missing" has to be detected on the string.
local function attribute(kwargs, name, default)
  local value = kwargs[name]
  local text = value and pandoc.utils.stringify(value) or ""
  if text == "" then
    return default or ""
  end
  return text
end

local function css_length(kwargs, name, default)
  local value = attribute(kwargs, name)
  if valid_css_length(value) then
    return value
  end
  return default
end

-- ── Output helpers shared by every handler ─────────────────────────────────

local function is_html()
  return quarto.doc.isFormat("html")
end

local function raw_html(html)
  return pandoc.Blocks({ pandoc.RawBlock("html", html) })
end

local function notice_html(text)
  return '<div class="fourd-notice" style="' .. NOTICE_STYLE .. '">&#9888; ' ..
    html_escape(text) .. '</div>'
end

local function notice(text)
  if is_html() then
    return raw_html(notice_html(text))
  end
  return pandoc.Blocks({ pandoc.Para(pandoc.Inlines("[" .. text .. "]")) })
end

-- fourdpapers/publish/validate.py rejects an export that contains the phrase
-- "not yet rendered", so every placeholder for a missing figure must say it.
local function not_rendered(kind, id)
  return kind .. " " .. id .. " is not yet rendered. Compile the paper to generate it."
end

-- Returns id, or nil plus the notice to return when the id is unusable. The
-- id becomes part of file paths, URLs, element ids and LaTeX labels, so it is
-- held to the same alphabet the backend enforces.
local function required_id(kwargs, shortcode)
  local id = attribute(kwargs, "id")
  if id == "" then
    return nil, notice(shortcode .. ": missing required attribute id")
  end
  if not is_valid_id(id) then
    return nil, notice(shortcode .. ": id may only contain letters, digits, - and _")
  end
  return id
end

local function caption_html(caption)
  if caption == "" then
    return ""
  end
  return '<figcaption style="text-align:center;font-style:italic;margin-top:0.5rem;">' ..
    html_escape(caption) .. '</figcaption>\n'
end

local function figure_html(body, caption, attrs)
  return '<figure' .. (attrs or ' class="fourd-figure" style="' .. FIGURE_STYLE .. '"') .. '>\n' ..
    body .. '\n' .. caption_html(caption) .. '</figure>\n'
end

local runtime_emitted = false

-- The relay script and toolbar styles, the first time a page needs them.
local function page_runtime_once()
  if runtime_emitted then
    return ""
  end
  local path = quarto.utils.resolve_path("assets/relay.js")
  local script = read_file(path)
  if not script then
    error("4dpaper: cannot read " .. path)
  end
  runtime_emitted = true
  -- "</" inside the script would end the <script> element early; "<\/" means
  -- the same to JavaScript in strings and regular expressions.
  return TOOLBAR_STYLE .. "<script>\n" .. script:gsub("</", "<\\/") .. "</script>\n"
end

-- A figure that holds live iframes, followed by the runtime they talk to.
local function interactive_html(figure)
  return raw_html(figure .. page_runtime_once())
end

-- Marks a reference the dashboard serves. With `embed-resources: true` pandoc
-- would otherwise try to read /state/figures/... as a file and fail the render.
local SERVED_BY_APP = 'data-external="1"'

local function state_figure_url(file)
  return "/" .. FIG_DIR .. file .. "?v=" .. file_version(FIG_DIR .. file)
end

-- An iframe showing state/figures/<stem>.html. `fig_id` marks it as one of
-- the page's own figure frames, which is what the relay accepts messages from.
local function figure_iframe(fig_id, stem, extra_attrs, style)
  local source
  if APP_MODE then
    source = 'src="' .. state_figure_url(stem .. ".html") .. '" ' .. SERVED_BY_APP
  else
    source = 'data-fourd-inject="' .. FIG_DIR .. stem .. '.html"'
  end
  return '<iframe ' .. source .. ' data-fourd-fig="' .. fig_id .. '" ' ..
    (extra_attrs or "") .. 'frameborder="0" style="' .. style .. '"></iframe>'
end

-- Height for a single-figure iframe: the author's, else the default. Every
-- generated figure fills its frame, so there is nothing to read from the file.
local function figure_height(kwargs)
  return css_length(kwargs, "height") or DEFAULT_FIGURE_HEIGHT
end

local function single_iframe_figure(fig_id, stem, kwargs, caption, overlay)
  local iframe = figure_iframe(fig_id, stem,
    'width="100%" height="' .. figure_height(kwargs) .. '" ', IFRAME_STYLE)
  return interactive_html(figure_html(overlay and overlay(iframe) or iframe, caption))
end

-- ── Paper view (static HTML that becomes the PDF) ──────────────────────────

local function paperview_image(stem, caption, missing_text)
  if not file_exists(FIG_DIR .. stem .. ".png") then
    return raw_html(figure_html(notice_html(missing_text), caption))
  end
  return raw_html(figure_html(
    '<img ' .. SERVED_BY_APP .. ' src="/' .. FIG_DIR .. stem .. '.png" style="width:100%;display:block;">', caption))
end

local function paperview_png_grid(sub_ids, ncols, caption)
  local cells = {}
  for _, sub_id in ipairs(sub_ids) do
    -- Each PNG sits in a <div>: WeasyPrint's grid layout asserts that grid
    -- items are block containers and crashes on a bare <img>.
    if file_exists(FIG_DIR .. sub_id .. ".png") then
      table.insert(cells,
        '<div><img ' .. SERVED_BY_APP .. ' src="/' .. FIG_DIR .. sub_id .. '.png" style="width:100%;display:block;"></div>\n')
    else
      table.insert(cells, '<div>' .. notice_html(not_rendered("Figure", sub_id)) .. '</div>\n')
    end
  end
  return raw_html(figure_html(
    '<div style="display:grid;grid-template-columns:repeat(' .. ncols ..
    ',1fr);gap:4px;width:100%;background:white;">' .. table.concat(cells) .. '</div>',
    caption,
    ' class="fourd-figure" style="' .. FIGURE_STYLE ..
    'background:white;padding:10px;border-radius:4px;box-shadow:0 2px 8px rgba(0,0,0,0.05);"'))
end

-- ── Print formats (LaTeX/PDF and anything else that is not HTML) ───────────

local function print_image_path(stem)
  local extensions = quarto.doc.isFormat("pdf") and { ".pdf", ".png" } or { ".png" }
  for _, ext in ipairs(extensions) do
    if file_exists(FIG_DIR .. stem .. ext) then
      return FIG_DIR .. stem .. ext
    end
  end
  return nil
end

-- cells: list of { path = <image path or nil>, caption = "", missing = <text> }.
-- Images go through pandoc so the writer escapes their paths; the minipage
-- scaffolding is raw LaTeX and simply disappears in other formats.
local function print_figure(id, caption, cells, cols)
  local function cell_content(cell, width)
    if cell.path then
      return pandoc.Image({}, cell.path, "", pandoc.Attr("", {}, { width = width }))
    end
    return pandoc.Str("[" .. cell.missing .. "]")
  end

  local inlines = pandoc.Inlines({})
  if #cells == 1 then
    inlines:insert(cell_content(cells[1], "90%"))
  else
    local width = string.format("%.3f", 0.98 / cols)
    for i, cell in ipairs(cells) do
      inlines:insert(pandoc.RawInline("latex",
        "\\begin{minipage}{" .. width .. "\\textwidth}\\centering\n"))
      inlines:insert(cell_content(cell, "100%"))
      if cell.caption and cell.caption ~= "" then
        inlines:insert(pandoc.RawInline("latex", "\\par{\\footnotesize "))
        inlines:extend(pandoc.Inlines(cell.caption))
        inlines:insert(pandoc.RawInline("latex", "}"))
      end
      inlines:insert(pandoc.RawInline("latex", "\n\\end{minipage}"))
      if i < #cells then
        inlines:insert(pandoc.RawInline("latex", i % cols == 0 and "\\\\[0.5em]\n" or "\\hfill\n"))
      end
    end
  end

  if pandoc.utils.stringify(pandoc.Inlines(caption)) == "" and quarto.doc.isFormat("latex") then
    -- No caption: no float. pandoc would write \caption{}, which LaTeX prints
    -- as a lone "Figure N"; and a float of our own cannot sit inside the
    -- float of a Quarto figure div, where papers put the caption (with maths)
    -- around the shortcode.
    return pandoc.Blocks({
      pandoc.RawBlock("latex", "\\begin{center}"),
      pandoc.Plain(inlines),
      pandoc.RawBlock("latex", "\\end{center}"),
    })
  end
  return pandoc.Blocks({
    pandoc.Figure(
      { pandoc.Plain(inlines) },
      { pandoc.Plain(pandoc.Inlines(caption)) },
      pandoc.Attr(id)),
  })
end

local function print_single(id, stem, caption, kind)
  return print_figure(id, caption,
    { { path = print_image_path(stem), missing = not_rendered(kind, id) } }, 1)
end

local function print_grid(id, caption, sub_ids, cols)
  local cells = {}
  for _, sub_id in ipairs(sub_ids) do
    table.insert(cells, { path = print_image_path(sub_id), missing = not_rendered("Figure", sub_id) })
  end
  return print_figure(id, caption, cells, cols)
end

-- ── Grids ──────────────────────────────────────────────────────────────────

local function grid_columns(count, layout, ncols)
  local cols = tonumber(ncols)
  if not cols and layout then
    cols = tonumber(tostring(layout):match("^(%d+)x"))
  end
  cols = cols or count
  if cols < 1 then cols = 1 end
  if count > 0 and cols > count then cols = count end
  return cols
end

-- Never fewer rows than the items need: a fixed-height grid would clip them.
local function grid_rows(count, cols, layout)
  local needed = math.ceil(count / math.max(1, cols))
  local rows = nil
  if layout then
    rows = tonumber(tostring(layout):match("x(%d+)$"))
  end
  if rows and rows >= needed then return rows end
  return needed
end

local function subfigure_grid_html(items, cols, gap, cell_html_fn, rows, fill_height)
  local height_css = fill_height and "height:100%;" or ""
  local rows_css = rows and ("grid-template-rows:repeat(" .. rows .. ",minmax(0,1fr));") or ""
  local cells = {}
  for i, item in ipairs(items) do
    local cell = cell_html_fn(item, i)
    local cap = item.caption ~= "" and
      '<div class="fourd-subcaption">' .. html_escape(item.caption) .. '</div>' or ""
    table.insert(cells,
      '<div class="fourd-subfigure" style="min-width:0;max-width:100%;overflow:hidden;' ..
      height_css .. (fill_height and "display:flex;flex-direction:column;" or "") .. '">' ..
      cell .. cap .. '</div>')
  end
  return '<div class="fourd-subfigure-grid" style="' ..
    'display:grid;grid-template-columns:repeat(' .. cols .. ',minmax(0,1fr));' ..
    rows_css ..
    'gap:' .. gap .. ';width:100%;max-width:100%;box-sizing:border-box;' ..
    'overflow:hidden;align-items:start;' .. height_css .. '">' .. table.concat(cells, "\n") .. '</div>'
end

-- srcN / idN / capN / altN attributes, in order, until the first missing srcN.
local function numbered_items(kwargs)
  local items = {}
  local n = 1
  while true do
    local src = attribute(kwargs, "src" .. n)
    if src == "" then break end
    table.insert(items, {
      n = n,
      src = src,
      id = attribute(kwargs, "id" .. n),
      caption = attribute(kwargs, "cap" .. n),
      alt = attribute(kwargs, "alt" .. n),
    })
    n = n + 1
  end
  return items
end

-- The pre-render hook generates a sub-figure only when it has a valid idN,
-- and files are found by that id. Splits `items` into the ones that can be
-- shown and a notice naming the ones that cannot (nil when all can).
local function items_with_ids(shortcode, items)
  local usable, skipped = {}, {}
  for _, item in ipairs(items) do
    if is_valid_id(item.id) then
      table.insert(usable, item)
    else
      table.insert(skipped, "id" .. item.n)
    end
  end
  if #skipped == 0 then
    return usable, nil
  end
  return usable, shortcode .. ": every srcN needs an idN made of letters, digits, - and _; " ..
    "missing or invalid: " .. table.concat(skipped, ", ") ..
    ". Those sub-figures are not generated."
end

local function with_notice(text, blocks)
  if not text then
    return blocks
  end
  local out = notice(text)
  out:extend(blocks)
  return out
end

-- ── Panels of 3D figures (4d-panel, 4d-timeseries) ─────────────────────────

local function read_json(path)
  local text = read_file(path)
  if not text then
    return nil
  end
  local ok, data = pcall(pandoc.json.decode, text, false)
  if not ok or type(data) ~= "table" then
    return nil
  end
  return data
end

-- <panel>.manifest.json is written by the pre-render hook and names the
-- sub-figures it actually generated.
local function read_manifest(id)
  local data = read_json(FIG_DIR .. id .. ".manifest.json")
  if not data then
    return nil
  end
  local sub_ids = {}
  if type(data.subfigures) == "table" then
    for _, sub_id in ipairs(data.subfigures) do
      if type(sub_id) == "string" and is_valid_id(sub_id) then
        table.insert(sub_ids, sub_id)
      end
    end
  end
  return {
    subfigures = sub_ids,
    layout = type(data.layout) == "string" and data.layout or nil,
  }
end

-- The most timesteps any sub-figure of a panel embeds, from the description
-- of what was rendered that the hook leaves in <panel>.meta.json.
local function max_time_frames(panel_id)
  local meta = read_json(FIG_DIR .. panel_id .. ".meta.json")
  local shown = meta and type(meta.shows) == "table" and meta.shows.subfigures
  local most = 0
  if type(shown) == "table" then
    for _, sub in pairs(shown) do
      if type(sub) == "table" and type(sub.steps) == "table" and #sub.steps > most then
        most = #sub.steps
      end
    end
  end
  return most
end

local function panel_toolbar_html(panel_id, frame_count)
  local transport = ""
  local frame_attr = ""
  if frame_count > 1 then
    frame_attr = ' data-frame-count="' .. frame_count .. '"'
    transport =
      '<div class="plb-transport">' ..
      '<button type="button" class="plb-play" title="Play / pause synchronized animation">&#x25B6;</button>' ..
      '</div>'
  end
  return '<div class="plb-toolbar" data-fourd-panel="' .. panel_id .. '"' .. frame_attr .. '>' ..
    transport ..
    '<button type="button" class="plb-lock" title="Lock / unlock panel cameras">&#x1F513;</button>' ..
    '</div>'
end

-- options: sync (one shared camera + lock toolbar), transport (toolbar play
-- button when the sub-figures are animated).
local function interactive_panel(id, caption, sub_ids, ncols, nrows, height, options)
  local panel_attr = options.sync and ('data-panel="' .. id .. '" ') or ""
  local cells = {}
  for _, sub_id in ipairs(sub_ids) do
    if file_exists(FIG_DIR .. sub_id .. ".html") then
      table.insert(cells, figure_iframe(sub_id, sub_id, panel_attr, CELL_IFRAME_STYLE))
    else
      table.insert(cells,
        '<div style="background:#222;display:flex;align-items:center;' ..
        'justify-content:center;color:#888;font-family:sans-serif;font-size:0.85rem;">' ..
        '&#9888; ' .. sub_id .. ' not yet rendered</div>')
    end
  end

  local toolbar = ""
  if options.sync then
    toolbar = panel_toolbar_html(id, options.transport and max_time_frames(id) or 0) .. '\n'
  end

  return interactive_html(figure_html(
    toolbar ..
    '<div style="display:grid;grid-template-columns:repeat(' .. ncols .. ',1fr);' ..
    'grid-template-rows:repeat(' .. nrows .. ',1fr);gap:4px;' ..
    'width:100%;height:' .. height .. ';background:#111;">' .. table.concat(cells) .. '</div>',
    caption))
end

local function any_exists(sub_ids, extension)
  for _, sub_id in ipairs(sub_ids) do
    if file_exists(FIG_DIR .. sub_id .. extension) then
      return true
    end
  end
  return false
end

-- Renders a panel in whichever of the four output modes applies. `kind` names
-- it in messages; the composite <id>.png is the fallback for the static modes
-- when no per-sub-figure image exists.
local function render_panel(kind, id, caption, sub_ids, ncols, nrows, height, options)
  if is_html() and not PAPER_VIEW then
    if #sub_ids == 0 then
      return notice(not_rendered(kind, id))
    end
    return interactive_panel(id, caption, sub_ids, ncols, nrows, height, options)
  end

  if is_html() then
    if any_exists(sub_ids, ".png") then
      return paperview_png_grid(sub_ids, ncols, caption)
    end
    return paperview_image(id, caption, not_rendered(kind, id))
  end

  if any_exists(sub_ids, ".png") or any_exists(sub_ids, ".pdf") then
    return print_grid(id, caption, sub_ids, ncols)
  end
  return print_single(id, id, caption, kind)
end

-- ── Handlers ───────────────────────────────────────────────────────────────

-- A figure the hook writes as one <id>.html / <id>.png pair: a 3D scene
-- (4d-image, 4d-multi-image) or a Plotly graph (4d-graph).
local function single_figure_handler(shortcode, kind)
  return function(args, kwargs)
    local id, problem = required_id(kwargs, shortcode)
    if not id then return problem end
    local caption = attribute(kwargs, "caption")

    if not is_html() then
      return print_single(id, id, caption, kind)
    end
    if PAPER_VIEW then
      return paperview_image(id, caption, not_rendered(kind, id))
    end
    if not file_exists(FIG_DIR .. id .. ".html") then
      return notice(not_rendered(kind, id))
    end
    return single_iframe_figure(id, id, kwargs, caption)
  end
end

local function fourd_video(args, kwargs)
  local id, problem = required_id(kwargs, "4d-video")
  if not id then return problem end
  local caption = attribute(kwargs, "caption")

  if not is_html() then
    return print_single(id, id .. "-frame", caption, "Video")
  end
  if PAPER_VIEW then
    return paperview_image(id .. "-frame", caption, not_rendered("Video", id))
  end
  if not file_exists(FIG_DIR .. id .. "-video.html") then
    return notice(not_rendered("Video", id))
  end

  -- The camera for the video is chosen on an interactive preview of the same
  -- scene, which only the dashboard can save, so the button is app-mode only.
  local with_camera_button = APP_MODE and function(iframe)
    return '<div style="position:relative;display:inline-block;width:100%;">' .. iframe ..
      '<button type="button" data-fourd-camera-preview="' .. id .. '" ' ..
      'data-fourd-preview-src="' .. state_figure_url(id .. "-preview.html") .. '" ' ..
      'style="position:absolute;top:8px;right:8px;z-index:10;' ..
      'background:rgba(0,0,0,0.65);color:#fff;border:none;border-radius:4px;' ..
      'padding:4px 10px;font-size:12px;cursor:pointer;">&#128247; Camera View</button>' ..
      '</div>'
  end or nil
  return single_iframe_figure(id, id .. "-video", kwargs, caption, with_camera_button)
end

local function fourd_panel(args, kwargs)
  local id, problem = required_id(kwargs, "4d-panel")
  if not id then return problem end
  local caption = attribute(kwargs, "caption")
  local manifest = read_manifest(id)

  local sources = numbered_items(kwargs)
  if #sources == 0 and not manifest then
    return notice("4d-panel: provide src1/id1, src2/id2, ...")
  end
  local items, problem_with_ids = items_with_ids("4d-panel", sources)

  -- The manifest lists what was actually generated; before the first build
  -- the ids the author wrote stand in for it.
  local sub_ids = manifest and manifest.subfigures or {}
  if #sub_ids == 0 then
    for _, item in ipairs(items) do
      table.insert(sub_ids, item.id)
    end
  end

  local layout = attribute(kwargs, "layout", manifest and manifest.layout or "1x1")
  local ncols = grid_columns(#sub_ids, layout, nil)
  local nrows = grid_rows(#sub_ids, ncols, layout)
  local sync = attribute(kwargs, "camera", "independent") == "sync"

  return with_notice(problem_with_ids, render_panel("Panel", id, caption, sub_ids, ncols, nrows,
    css_length(kwargs, "height", DEFAULT_PANEL_HEIGHT),
    { sync = sync, transport = sync }))
end

local function fourd_timeseries(args, kwargs)
  local id, problem = required_id(kwargs, "4d-timeseries")
  if not id then return problem end
  local caption = attribute(kwargs, "caption")
  local manifest = read_manifest(id)
  local sub_ids = manifest and manifest.subfigures or {}

  -- Each frame shows one fixed timestep, so there is no shared transport:
  -- only the camera and the lock are synchronized.
  return render_panel("Timeseries", id, caption, sub_ids, math.max(1, #sub_ids), 1,
    css_length(kwargs, "height", DEFAULT_TIMESERIES_HEIGHT),
    { sync = true, transport = false })
end

local function fourd_subimages(args, kwargs)
  local id = attribute(kwargs, "id")
  if id ~= "" and not is_valid_id(id) then
    return notice("4d-subimages: id may only contain letters, digits, - and _")
  end
  local caption = attribute(kwargs, "caption")
  local items = numbered_items(kwargs)
  if #items == 0 then
    return notice("4d-subimages: provide src1, src2, ...")
  end
  local cols = grid_columns(#items, attribute(kwargs, "layout"), attribute(kwargs, "ncols"))

  if not is_html() then
    local cells = {}
    for _, item in ipairs(items) do
      table.insert(cells, { path = item.src, caption = item.caption })
    end
    return print_figure(id, caption, cells, cols)
  end

  local grid = subfigure_grid_html(items, cols, css_length(kwargs, "gap", DEFAULT_GRID_GAP), function(item)
    local src = item.src
    local is_local = not (src:match("^https?://") or src:match("^data:") or src:match("%?"))
    if is_local and not PAPER_VIEW then
      src = src .. "?v=" .. file_version(src)
    end
    return '<img src="' .. attr_escape(src) .. '" alt="' ..
      attr_escape(item.alt ~= "" and item.alt or item.caption) .. '" ' ..
      'style="display:block;width:100%;max-width:100%;height:auto;box-sizing:border-box;">'
  end)
  return raw_html(figure_html(grid, caption,
    (id ~= "" and ' id="' .. id .. '"' or "") .. ' class="fourd-figure fourd-subimages" ' ..
    'style="' .. FIGURE_STYLE .. 'max-width:100%;overflow:hidden;box-sizing:border-box;"'))
end

local function fourd_graph_panel(args, kwargs)
  local id, problem = required_id(kwargs, "4d-graph-panel")
  if not id then return problem end
  local caption = attribute(kwargs, "caption")
  local items, problem_with_ids = items_with_ids("4d-graph-panel", numbered_items(kwargs))
  if #items == 0 then
    return notice(problem_with_ids or "4d-graph-panel: provide src1/id1, src2/id2, ...")
  end

  local layout = attribute(kwargs, "layout")
  local cols = grid_columns(#items, layout, attribute(kwargs, "ncols"))
  local rows = grid_rows(#items, cols, layout)

  if not is_html() then
    local cells = {}
    for _, item in ipairs(items) do
      table.insert(cells, {
        path = print_image_path(item.id),
        caption = item.caption,
        missing = not_rendered("Graph", item.id),
      })
    end
    return with_notice(problem_with_ids, print_figure(id, caption, cells, cols))
  end

  local gap = css_length(kwargs, "gap", DEFAULT_GRID_GAP)
  local figure_attrs = ' id="' .. id .. '" class="fourd-figure fourd-graph-panel" ' ..
    'style="' .. FIGURE_STYLE .. 'max-width:100%;overflow:hidden;box-sizing:border-box;"'

  if PAPER_VIEW then
    return with_notice(problem_with_ids, raw_html(figure_html(subfigure_grid_html(items, cols, gap, function(item)
      return '<img ' .. SERVED_BY_APP .. ' src="/' .. FIG_DIR .. item.id .. '.png" alt="' ..
        attr_escape(item.alt ~= "" and item.alt or item.caption) .. '" ' ..
        'style="display:block;width:100%;max-width:100%;height:auto;box-sizing:border-box;">'
    end), caption, figure_attrs)))
  end

  local grid = subfigure_grid_html(items, cols, gap, function(item)
    if not file_exists(FIG_DIR .. item.id .. ".html") then
      return '<div style="height:100%;min-height:220px;display:flex;align-items:center;' ..
        'justify-content:center;border:2px dashed #888;color:#666;">' ..
        item.id .. ' not yet rendered</div>'
    end
    return figure_iframe(item.id, item.id, "",
      "display:block;width:100%;height:100%;flex:1;min-height:0;border:none;border-radius:4px;box-sizing:border-box;")
  end, rows, true)
  local panel_height = css_length(kwargs, "height", tostring(rows * GRAPH_PANEL_ROW_HEIGHT_PX) .. "px")
  return with_notice(problem_with_ids, interactive_html(figure_html(
    '<div style="width:100%;max-width:100%;height:' .. panel_height ..
    ';overflow:hidden;box-sizing:border-box;">' .. grid .. '</div>',
    caption, figure_attrs)))
end

-- Read by tests/test_extension.py to run the grid arithmetic directly.
_FOURD_GRID_TEST = { columns = grid_columns, rows = grid_rows }

-- Attribute order for writing a shortcode back out: the ones that identify
-- the figure first, then srcN, idN, ... grouped by N.
local ATTRIBUTE_ORDER = {
  id = 1, src = 2, field = 3, fields = 4, time = 5, layout = 6, ncols = 7,
  height = 8, camera = 9, steps = 10, times = 11, cap = 12, alt = 13,
}

local function attribute_sort_key(name)
  local base, digits = name:match("^(%a[%a_]*)(%d*)$")
  local number = tonumber(digits) or 0
  local order = ATTRIBUTE_ORDER[base or name] or 50
  if number > 0 and base == "src" then
    order = 0
  end
  return number, order, name
end

-- Quarto also runs shortcodes it finds inside code (`...` and fenced blocks),
-- passing context "text" and the attribute values as written, quotes
-- included. Code showing how to write a figure must stay as it was, so the
-- shortcode is written back out; only the attribute order may differ.
local function shortcode_source(shortcode, kwargs)
  local names = {}
  for name in pairs(kwargs) do
    table.insert(names, name)
  end
  table.sort(names, function(a, b)
    local an, ao, aname = attribute_sort_key(a)
    local bn, bo, bname = attribute_sort_key(b)
    if an ~= bn then return an < bn end
    if ao ~= bo then return ao < bo end
    return aname < bname
  end)
  local parts = { "{{< " .. shortcode }
  for _, name in ipairs(names) do
    table.insert(parts, name .. "=" .. pandoc.utils.stringify(kwargs[name]))
  end
  return table.concat(parts, " ") .. " >}}"
end

local function registered(handlers)
  local out = {}
  for shortcode, handler in pairs(handlers) do
    out[shortcode] = function(args, kwargs, meta, raw_args, context)
      if context == "text" then
        return shortcode_source(shortcode, kwargs)
      end
      return handler(args, kwargs)
    end
  end
  return out
end

return registered({
  ["4d-image"]       = single_figure_handler("4d-image", "Figure"),
  ["4d-multi-image"] = single_figure_handler("4d-multi-image", "Figure"),
  ["4d-graph"]       = single_figure_handler("4d-graph", "Graph"),
  ["4d-video"]       = fourd_video,
  ["4d-panel"]       = fourd_panel,
  ["4d-timeseries"]  = fourd_timeseries,
  ["4d-subimages"]   = fourd_subimages,
  ["4d-graph-panel"] = fourd_graph_panel,
})
