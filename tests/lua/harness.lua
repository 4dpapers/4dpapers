--[[
Runs the real shortcode handlers outside Quarto.

  quarto pandoc lua harness.lua <shortcodes.lua> <html|latex> <cases.json>

Run from a directory laid out like a paper workspace (state/figures/...).
The app / paper-view switches come from the environment, exactly as in a
real render (FOURD_APP_MODE, FOURD_PAPER_VIEW).

cases.json is a list of { name, calls = [ { shortcode, kwargs, in_code } ] }.
Every case gets a freshly loaded filter, so a case is one document. The
result, on stdout, is a JSON list of { name, ok, error, output } where output
is what pandoc writes for the blocks the handlers returned. A call with
in_code is made the way Quarto makes it for a shortcode inside a code block.

Only `quarto` is faked; `pandoc` is the real module.
--]]

local filter_path, format, cases_path = arg[1], arg[2], arg[3]
local extension_dir = filter_path:match("^(.*)/[^/]*$") or "."

local FORMAT_FAMILIES = {
  html = { html = true },
  latex = { latex = true, pdf = true },
}

quarto = {
  doc = {
    isFormat = function(name)
      return FORMAT_FAMILIES[format][name] == true
    end,
  },
  utils = {
    resolve_path = function(path)
      return extension_dir .. "/" .. path
    end,
  },
}

local function read_file(path)
  local fh = assert(io.open(path, "rb"))
  local data = fh:read("*all")
  fh:close()
  return data
end

-- Quarto gives handlers pandoc Inlines, and an empty one for absent keys.
local function quarto_kwargs(values)
  local kwargs = {}
  for key, value in pairs(values or {}) do
    kwargs[key] = pandoc.Inlines(value)
  end
  return setmetatable(kwargs, {
    __index = function() return pandoc.Inlines({}) end,
  })
end

-- Inside code, Quarto passes the values as written (quotes included) and
-- puts the stringified result back into the code.
local function code_kwargs(values)
  local kwargs = {}
  for key, value in pairs(values or {}) do
    kwargs[key] = '"' .. value .. '"'
  end
  return setmetatable(kwargs, {
    __index = function() return pandoc.Inlines({}) end,
  })
end

-- The conversions Quarto applies to what a shortcode returns in block context.
local function as_blocks(result)
  local kind = pandoc.utils.type(result)
  if kind == "Blocks" then return result end
  if kind == "Block" then return pandoc.Blocks({ result }) end
  if kind == "Inlines" then return pandoc.Blocks({ pandoc.Para(result) }) end
  error("handler returned a " .. kind)
end

local function run_case(case)
  local handlers = dofile(filter_path)
  local blocks = pandoc.Blocks({})
  for _, call in ipairs(case.calls) do
    local handler = handlers[call.shortcode]
    if not handler then
      error("no handler registered for " .. call.shortcode)
    end
    if call.in_code then
      local text = handler({}, code_kwargs(call.kwargs), {}, {}, "text")
      blocks:insert(pandoc.CodeBlock(pandoc.utils.stringify(text)))
    else
      blocks:extend(as_blocks(handler({}, quarto_kwargs(call.kwargs), {}, {}, "block")))
    end
  end
  return pandoc.write(pandoc.Pandoc(blocks), format)
end

local results = {}
for _, case in ipairs(pandoc.json.decode(read_file(cases_path), false)) do
  local ok, output = pcall(run_case, case)
  table.insert(results, {
    name = case.name,
    ok = ok,
    error = (not ok) and tostring(output) or nil,
    output = ok and output or nil,
  })
end
io.write(pandoc.json.encode(results))
