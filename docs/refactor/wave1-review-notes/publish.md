# Review: publish / signing / uploads / chat / Docker (behind the gate) — CHECKPOINT (in progress)

Scratch: /private/tmp/claude-501/s/983309169958/scratchpad/review-publish/ (ws1..ws5 = copies of examples/niederer, servers on random ports)

## Findings so far (all CONFIRMED by execution unless marked READ)

### CRITICAL (for the signing feature)
C1. Signature comment is not itself authenticated: active content can be injected and /api/verify still says valid.
  dashboard/document_signing.py:17-23,168-187. `_TAIL_RE` accepts any JSON payload; extra keys allowed. A JSON string value containing `-->` ends the HTML comment in a browser.
  Repro: take a signed export, replace trailing comment by
  `<!-- 4DPAPERS_SIGNATURE_V1 {"x":"--><script>document.body.innerHTML='<h1>FORGED</h1>'</script><!--","version":1,...original fields...} -->`
  POST to /api/verify -> `{"valid": true, "reason": "signature valid"}` (file t6_inject_in_comment.html). html.parser shows `<script>` start tag outside the comment.
  Also: `kid` and `created_at` are unsigned (changed to "Nature-Editorial-Office"/1999 -> valid, echoed in `metadata`); `public_key_sha256` can be deleted -> valid; trailing whitespace after the comment -> valid.
  Fix: sign `unsigned_html || canonical(metadata without signature)`; on verify require the comment to equal exactly the re-serialised canonical payload (fixed key set, base64/hex charset only, no `-->`/`<`), reject unknown keys.

### HIGH
H1. Any build of one format deletes assets another served output depends on (`clear_stale_render_state`, fourdpapers/publish/quarto.py:41-53 removes `_output/<stem>_files` before every render).
  Repro: compile interactive -> export pdf -> `GET /output/main_files/libs/bootstrap/bootstrap.min.js` = 404, `_output/main.html` still served and references 12 missing files. Interactive -> paperview: main.html has 6 missing refs (bootstrap); paperview -> interactive: main-paperview.html has 3 missing refs.
  Fix: do not delete `_output/<stem>_files` (delete only the source-side `<stem>_files`), or give every format its own lib dir / embed resources, or unlink sibling outputs that share the dir.

H2. Provider key and signing private key are readable by any client that can compile, without code execution features.
  fourdpapers/publish/quarto.py:29-38 passes the whole server environment to Quarto.
  Repro: POST /api/compile with files {"leak.qmd": "KEY=[{{< env ANTHROPIC_API_KEY >}}] {{< env FOURD_SIGNING_PRIVATE_KEY_PATH >}} {{< include ../keys/private_a.pem >}}"}, target leak.qmd -> /output/leak.html contains the Anthropic key, the key path, and the PEM private key body.
  Within the documented "API key = shell" model, but contradicts "provider keys never reach the browser" and means a signature only proves "someone with compile access".
  Fix: strip *_API_KEY / FOURD_API_KEY / FOURD_SIGNING_* from `render_environment`; sign only in the server process (drop sign_rendered_html.py hook + figure signing in the hook); document the residual (same uid can read the key file).

### MEDIUM
M1. embed-resources (claim 8), exact characterisation:
  - Export html of unmodified niederer: file references 12 relative assets: main_files/libs/bootstrap/{bootstrap-<hash>.min.css,bootstrap-icons.css,bootstrap.min.js}, clipboard/clipboard.min.js, quarto-html/{anchor.min.js,axe/axe-check.js,popper.min.js,quarto-syntax-highlighting-<hash>.css,quarto.js,tabsets/tabsets.js,tippy.css,tippy.umd.min.js}. Figures are inlined (8 iframes, all srcdoc).
  - With `format: html: embed-resources: true` in main.qmd: export is fully self-contained (0 non-data refs). Preview fails: `pandoc: /state/figures/niederer-slab.html: withBinaryFile: does not exist` (paperview: `/state/figures/niederer-slab.png`). Cause: document front matter outranks the apphtml/paperview profile's `embed-resources: false`; pandoc's embed pass inlines every `src` attribute incl. the app-served `<iframe src="/state/figures/..">`, which it resolves as a filesystem path.
  - Tested fix: (a) pipeline.py `_FORMATS["html"]` add CLI flag `--embed-resources` (verified: wins even over document-level `embed-resources: false`; 0 non-data refs; ~3 s). `-M embed-resources:false` does NOT override a format-level key, so it cannot fix preview. (b) shortcodes.lua: add `data-external="1"` to app-mode figure `<iframe src=..>` / `<img src="/state/figures/..">` so pandoc skips them (verified for iframes on a patched copy: preview builds with document-level embed-resources: true, iframes still `/state/figures/...`). (c) validate_standalone_html: reject any non-data, non-fragment src/href.
M2. Upload: a re-sent file with the same upload_id+path that aborts deletes the earlier completed file (upload_plugin.py:322,357-366: opens final path "wb", `_discard_partial` unlinks it). Repro: A completes (200, 1000 bytes); B same path, close socket mid-body -> file ABSENT. Fix: write to unique temp, os.replace on completion.
M3. /upload/finish while a file of that upload is still streaming: 200, installs truncated file (data/slow.csv 0 bytes of 100000), late upload also gets 200. Fix: track in-flight uploads per id; refuse finish (409) while any is open.

### LOW
L1. /api/export-with-template {"template":["academic"]} -> 500 (compile_plugin.py:186, unhashable).
L2. Figure upload where `*.foam` is a directory -> 500, leaves empty data/<case>, retry gets 409 (upload_plugin.py:440,188-191).
L3. Upload path that is file-then-dir or dir-then-file -> 500 + traceback in write_error (upload_plugin.py:320-322,366).
L4. /api/compile/status reports `format: "preview"` where /api/compile says "interactive"; job id is only known after the build ends, so `?job=` cannot be used while waiting; unscoped status shows other clients' jobs.
L5. No total cap per upload_id (5 x 0.9 MB accepted with cap 1 MB); staging lives 24 h.
L6. Every render's post-render hook re-signs every *.html in _output (rglob): `created_at` of unrelated older outputs is rewritten on each build.
L7. READ: install_case/install_files copy synchronously on the IO loop (upload_plugin.py:456,430) -> multi-GB copy blocks all requests incl. /api/health.

## Could not break
- Failed build of main.qmd: 422 with useful log; `_output/main.html` removed (GET -> 404), status `failed`.
- Double signing: preview, paperview, html export, templated export all verify (one marker).
- Body tamper, prefix, appended markup after signature -> invalid.
- Upload traversal (`../`, encoded, absolute, backslash, NUL, drive), size cap (Content-Length and chunked), `.env` name in file mode, dangling/outside symlink at data/<name> (refused: "file name not permitted").
- publish() runs with no server (direct call).
- Concurrent compile/paperview/export serialise; each gets its own job/log.
- Error shape `{"error": ...}`; 409 + conflicts + replace:true; /api/verify takes text/html (415 for JSON).

## Not yet checked
- Docker/entrypoint/compose read-through and entrypoint dry run (claim 7)
- Signing with unreadable/misconfigured key; marker string inside a document
- AI chat request shape / SSRF / rate limit (claim 6)
- FigureState single reader/writer claim (claim 1), targeted tests
