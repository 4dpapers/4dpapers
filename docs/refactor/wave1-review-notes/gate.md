# Gate review (raw reviewer report, condensed)

HIGH
- H1 settings.py:209 FOURD_PUBLISH loopback spec lets keyless start on any bind; prod overlay (compose + compose.prod with Caddy) always passes FOURD_PUBLISH=127.0.0.1:5006:5006 so blank FOURD_API_KEY => open to internet via Caddy. `localhost:1:2:3:4` also accepted. Fix: refuse keyless when FOURD_ALLOWED_ORIGIN/HOSTS/TRUSTED_PROXIES set; prod overlay overrides FOURD_PUBLISH to empty; strict spec validation.

MEDIUM
- M1 http.py WorkspaceFileHandler: no file policy, follows symlinks. Repro A: POST /api/compile with main.qmd front matter `resources: [.env, _shortcuts.yml, secret.pem, CLAUDE.md, state/camera_x.json]` -> GET /output/.env 200. Repro B: _output/link.txt -> outside, state/figures/envlink.txt -> ../../.env served. Fix: validate_absolute_path -> workspace.check_read + realpath inside served root.
- M2 gate runs after body buffered (100MB default) + parsed; unauth 90MB x4 => RSS 45->492MB. No body_timeout. multipart on JSON route => tornado 400 not 415. Fix: stream_request_body on ApiHandler or at least max_body_size/body_timeout on HTTPServer.
- M3 server.py make_app checks inheritance only; Gate has no prepare; `class X(Gate)` or ApiHandler subclass with `prepare(): pass` passes and route_table says "key". Fix: Gate.prepare runs gate; make_app rejects handler.prepare is not Gate.prepare; subclass hook after_gate().

LOW
- L1 upload_plugin.py:244,257 /upload/finish writes through symlink under data/ (data/qlink.txt -> ../_quarto.yml, replace:true) and only read policy checked. Fix: check_write on destination, refuse symlink destinations.
- L2 workspace.py write-protection only _quarto*.yml/_extension.yml; _metadata.yml, _environment, _brand.yml, *.js filters writable. Design (key is shell-equivalent).
- L3 http.py:175-194 rate-limit bucket spoofable when peer in trusted proxies: non-IP hops accepted as bucket, v4-mapped distinct, IPv6 /64 rotation; .env.production.example trusts all RFC1918. Fix: reject non-IP hops, normalise v4-mapped, bucket v6 by /64, doc.
- L4 auth.js:39 preview.js:27 key cookie JS-set not HttpOnly; JS writes encodeURIComponent(key) but server compares raw cookie => keys with + / = fail cookie auth (CONFIRMED 401).
- L5 shortcuts_plugin.py:27 YAML error returns a line of hidden _shortcuts.yml in 500 body.
- L6 upload_plugin.py:284-291,360 TRACE /upload/file => AttributeError in on_finish (_complete unset).
- L7 workspace.py:239 POST /api/file {"path":"sections"} (existing dir) => 500 IsADirectoryError.
- L8 test_server_gate snapshot doesn't pin quick routes, OPTIONS, default 404, body_types.
- L9 http.py:142 origin compare ignores scheme, accepts `evil://host:port`, `http://host:port/evil`; split_host passes `[127.0.0.1]evil.com`, `127.0.0.1:evil.com`. Fix: urlsplit, scheme in {http,https}, empty path, compare host+port.

Debatable: no-Origin allowed; empty-body POST skips content-type; OPTIONS 204 before key; *.localhost + IP literal hosts; POST /api/shortcuts registers any abs path (existence oracle); no 401 throttle; no staging quota; /upload/finish preview not rate-limited; health reveals version; .env.production.example placeholder key accepted.

Could not break: origin variants, host variants, key on every route/method, method override, content-type variants, file API traversal/case/symlink/unicode, static traversal, upload rel_path/X-Upload-Id traversal, compile target/csl.

Not checked: Windows 8.3 names/ADS, real browsers/Caddy, quick export runtime, AI chat real provider, upload 413 drain, XSS from dataset content into figure HTML, timing.
Scratch: /private/tmp/claude-501/s/983309169958/scratchpad/review-gate/ (t_*.py)
