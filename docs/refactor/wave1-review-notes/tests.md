# Test-deletion audit, c619fc2..HEAD (refactor/agent-ready-core) — CHECKPOINT (in progress)

Verdict so far: "nothing real was lost" does NOT hold. No security property has been found regressed,
but (a) two render behaviours changed with no test either way, (b) ~25 real behaviours lost their only
executing guard (all checked so far still work), (c) one env flag is now dead code.

Slices: render, readers, frontend/deploy were audited by sub-agents (their scripts under
/private/tmp/claude-501/s/983309169958/scratchpad/review-tests/{render,readers,frontend}/); server slice by me.
Items marked [re-verified] were re-run by me; others are as reported by the slice audit.

## 1. Classification table (old test functions removed or rewritten)

| Old file | COVERED | VACUOUS | REMOVED-FEATURE | LOST |
|---|---|---|---|---|
| test_extension.py (65 of 67) | 45 | 9 | 6 | 5 |
| test_timeseries.py (35) | 14 | 21 | 0 | 0 |
| test_panel_sync.py (40) | 4 | 35 | 1 | 0 |
| test_styles.py (21) | 17 | 4 | 0 | 0 |
| test_controls_strip.py (35) | 24 | 7 | 1 | 3 |
| test_figure_state.py (10) | 6 | 0 | 4 | 0 |
| test_graph_camera.py (6) | 3 | 3 | 0 | 0 |
| test_multi_image.py (3) | 0 | 0 | 0 | 3 |
| test_render_timeline_budget.py (3) | 3 | 0 | 0 | 0 |
| test_static_paper_behavior.py (3) | 0 | 3 | 0 | 0 |
| test_render_case_preview.py (3 of 7) | 0 | 1 | 0 | 2 |
| test_export_pipeline.py (4) | 4 | 0 | 0 | 0 |
| test_data_loader.py (57) | 39 | 10 | 7 | 1 |
| test_dashboard_offline_assets.py (5) | 4 | 0 | 0 | 1 partial |
| test_frontend_auth.py (3) | 2 | 0 | 0 | 1 |
| test_insert_figure_overlay.py (3) | 2 | 1 | 0 | 0 |
| test_panel_toolbar_theme.py (2) | 2 | 0 | 0 | 0 |
| e2e/test_dashboard_split.py (1) | 0 | 1 (always skipped at base) | 0 | 0 |
| test_deployment_smoke_script.py (2) | 0 | 2 | 0 | 0 |
| test_deployment_bundle.py (5 old) | 3 | 0 | 0 | 2 |
| test_cache_bust_assets.py (4) | 4 | 0 | 0 | 1 dropped assert |
| test_dashboard_security.py (1) | 0 | 0 | 0 | 1 |
| test_chat_security.py (2) | 1 | 0 | 0 | 1 |
| quick-export/test_quick_export_launcher.py (12 old) | 8 | 1 | 0 | 3 |
| test_camera_lock.py (15) | 5 | 10 | 0 | 0 |
| test_camera_plugin.py (5) | 4 | 1 | 0 | 0 |
| test_field_plugin.py (3) | 2 | 1 | 0 | 0 |
| test_color_plugin.py (3) | 0 | 1 | 2 (/color route gone) | 0 |
| test_health_plugin.py (2) | 2 | 0 | 0 | 0 |
| test_sync_plugin.py (10) | 0 | 0 | 10 (/api/sync websocket gone) | 0 |
| test_template_plugin.py (2) | 2 | 0 | 0 | 0 |
| test_compile_plugin.py (24) | 22 | 0 | 0 | 2 (allow-remote opt-in) |
| test_utils.py (15) | 9 | 1 | 1 (non-strict interactive render) | 4 — not yet fully checked |
| test_verify_plugin.py (3) | 1 | 1 | 1 (JSON/multipart body) | 0 |
| test_upload_plugin.py (12) | 12 | 0 | 0 | 0 |
| test_file_tree.py (12) | 11 | 0 | 0 | 1 partial — not yet checked |
| test_security_static.py (5) | 5 | 0 | 0 | 0 |
| test_agents_endpoint.py (2) | 2 | 0 | 0 | 0 |
| test_startup_guard.py (7) | 7 | 0 | 0 | 0 |

## 2. LOST / changed, ranked (verification status)

1. CHANGED, untested: cached figure no longer reused when its source is missing
   (old test_extension.py::TestIsCacheValid::test_returns_true_when_src_missing). HEAD
   _extensions/4dpaper/4dpaper.py:156-160 raises before the freshness check; hook exits 1. — re-verification: not yet checked
2. REGRESSION (no old test ran): 4d-video of a moving mesh freezes geometry at the reference step
   (_extensions/4dpaper/lib/render.py:392-396). — re-verification: not yet checked
3. CHANGED: any figure failure now exits the hook with 1 for every format; FOURD_STRICT_STATIC_EXPORT is still set
   by fourdpapers/publish/pipeline.py:54,66 but nothing reads it (old test_utils.py::test_html_render_does_not_arm_strict_static_export
   pinned "interactive HTML still renders when a figure fails"). — not yet checked by run
4. Server LOST candidates — not yet checked: FOURD_PDF_ALLOW_REMOTE opt-in for the source scan; stale .quarto/project-cache
   clearing; pdf env/args; secret suffixes .crt/.cert/.pfx/.key and the old hidden-file-name list.
5..n. See slice lists (render items 2-7, readers CGNS all-bases, frontend L1-L8): all reported STILL-WORKS.

## 3. Weak new tests — see final report (not yet consolidated)
