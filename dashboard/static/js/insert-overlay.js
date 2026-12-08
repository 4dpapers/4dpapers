/*
 * The Explorer's "Figure" and "File" buttons: a drop zone that uploads files
 * to the workspace and appends the shortcode the server returns to the active
 * file. "Figure" takes an OpenFOAM case folder and renders a preview of it;
 * "File" takes any supported files.
 */
(function () {
    'use strict';

    const OVERLAYS = {
        figure: {
            id: 'insert-figure-overlay',
            title: 'Insert OpenFOAM Figure',
            mode: 'figure',
            pickerAttrs: 'webkitdirectory multiple',
            prompt:
                'Drop an OpenFOAM <strong>case folder</strong> here to insert a <code>4d-image</code> shortcode, or ' +
                '<button type="button" data-role="pick">choose folder…</button> ' +
                '<span style="color:#64748b;font-size:11px;">(other figure formats still require manual shortcodes)</span>',
            inserted: 'Inserted ✓ — rendered preview below',
        },
        file: {
            id: 'insert-file-overlay',
            title: 'Insert File',
            mode: 'file',
            pickerAttrs: 'multiple',
            prompt:
                'Drop files here, or ' +
                '<button type="button" data-role="pick">choose files…</button> ' +
                '<span style="color:#64748b;font-size:11px;">(.bib, .tex, .csv, etc.)</span>',
            inserted: 'Inserted ✓',
        },
    };

    const PICK_BUTTON_STYLE =
        'background:none;border:none;color:#93c5fd;text-decoration:underline;cursor:pointer;padding:0;font:inherit;';

    // The server's JSON error body, or {} when the response is not JSON.
    async function errorBody(response) {
        try {
            const body = await response.json();
            return body && typeof body === 'object' ? body : {};
        } catch (error) {
            return {};
        }
    }

    async function errorMessage(response, what) {
        return (await errorBody(response)).error || `${what} failed (${response.status})`;
    }

    async function finishUpload(uploadId, mode, replace) {
        return fetch('/upload/finish', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ upload_id: uploadId, mode, replace }),
        });
    }

    function build(config) {
        const ov = document.createElement('div');
        ov.id = config.id;
        ov.style.cssText = [
            'display:none',
            'position:fixed',
            'inset:0',
            'z-index:2000000',
            'background:rgba(0,0,0,0.55)',
            'align-items:center',
            'justify-content:center',
            'padding:16px',
            'box-sizing:border-box',
        ].join(';');

        ov.innerHTML =
            '<div data-role="backdrop" style="position:absolute;inset:0;z-index:0;cursor:default;"></div>' +
            '<div style="position:relative;z-index:1;width:min(400px,92vw);background:#0f172a;border:1px solid #263244;' +
            'border-radius:8px;padding:10px 12px;box-shadow:0 16px 48px rgba(0,0,0,0.55);pointer-events:auto;">' +
            '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">' +
            '<span style="color:#ddd;font-size:13px;font-weight:700;">' + config.title + '</span>' +
            '<button type="button" data-role="close" title="Close" ' +
            'style="font-size:11px;padding:4px 10px;border-radius:4px;border:1px solid #475569;background:#1e293b;color:#e2e8f0;cursor:pointer;">' +
            'Close</button></div>' +
            '<div data-role="dropzone" style="border:1px dashed #3b82f6;border-radius:8px;padding:10px 12px;margin:0;' +
            'background:rgba(2,6,23,0.45);cursor:default;">' +
            '<input type="file" data-role="picker" ' + config.pickerAttrs + ' ' +
            'style="position:absolute;width:0;height:0;opacity:0;pointer-events:none;" tabindex="-1" aria-hidden="true"/>' +
            '<div style="color:#e2e8f0;font-size:12px;line-height:1.4;">' + config.prompt + '</div>' +
            '<div data-role="status" style="margin-top:6px;color:#8ab4ff;font-size:10px;font-family:monospace;min-height:14px;"></div>' +
            '<div data-role="preview" style="display:none;margin-top:8px;">' +
            '<img alt="Rendered figure preview" ' +
            'style="width:100%;border-radius:6px;border:1px solid #263244;background:#fff;display:block;"/>' +
            '</div>' +
            '</div></div>';
        document.body.appendChild(ov);

        const part = (role) => ov.querySelector(`[data-role="${role}"]`);
        const dropzone = part('dropzone');
        const picker = part('picker');
        const status = part('status');
        const previewWrap = part('preview');
        const pick = part('pick');
        pick.style.cssText = PICK_BUTTON_STYLE;

        function setStatus(message) {
            status.textContent = message;
        }

        function hide() {
            ov.style.display = 'none';
        }

        function show() {
            previewWrap.style.display = 'none';
            setStatus('');
            ov.style.display = 'flex';
        }

        function showPreview(figId) {
            if (!figId) return;
            // Cache-bust: a reused fig_id keeps the same PNG URL across re-uploads.
            previewWrap.querySelector('img').src =
                '/state/figures/' + encodeURIComponent(figId) + '.png?t=' + Date.now();
            previewWrap.style.display = 'block';
        }

        async function uploadFiles(files) {
            if (!files.length) throw new Error('No files selected');
            // Checked before uploading: a case folder can take minutes to send.
            if (!window.FOURD.state.activeTab) throw new Error('Open a file in the editor first');

            const uploadId = config.mode + '_' + Date.now();
            previewWrap.style.display = 'none';
            setStatus('Uploading ' + files.length + ' file(s)...');

            for (let i = 0; i < files.length; i++) {
                const file = files[i];
                const resp = await fetch('/upload/file', {
                    method: 'POST',
                    headers: {
                        'X-Upload-Id': uploadId,
                        'X-Rel-Path': encodeURIComponent(file.webkitRelativePath || file.name),
                    },
                    body: file,
                });
                if (!resp.ok) {
                    throw new Error(await errorMessage(resp, 'Upload of ' + file.name));
                }
                setStatus('Uploading ' + (i + 1) + '/' + files.length + '...');
            }

            setStatus('Staging + generating shortcode...');
            let fin = await finishUpload(uploadId, config.mode, false);
            if (fin.status === 409) {
                // Nothing was changed; the upload is still staged for a retry.
                const conflicts = (await errorBody(fin)).conflicts;
                const names = Array.isArray(conflicts) && conflicts.length ? conflicts.join(', ') : 'some of these files';
                if (!window.confirm(`Already in the workspace: ${names}\n\nReplace the existing data?`)) {
                    throw new Error('Cancelled: existing data was kept');
                }
                fin = await finishUpload(uploadId, config.mode, true);
            }
            if (!fin.ok) throw new Error(await errorMessage(fin, 'Upload'));
            const data = await fin.json();

            window.FOURD.editor.appendToActiveFile(data.shortcode);
            if (config.mode === 'figure') showPreview(data.fig_id);
            setStatus(config.inserted);
        }

        function handle(files) {
            uploadFiles(Array.from(files || [])).catch((err) => {
                setStatus('Error: ' + (err && err.message ? err.message : String(err)));
            });
        }

        pick.addEventListener('click', (e) => {
            e.preventDefault();
            e.stopPropagation();
            picker.value = '';
            picker.click();
        });
        picker.addEventListener('change', () => {
            if (picker.files && picker.files.length) handle(picker.files);
            picker.value = '';
        });
        dropzone.addEventListener('dragover', (e) => {
            e.preventDefault();
            dropzone.style.background = 'rgba(37,99,235,0.15)';
        });
        dropzone.addEventListener('dragleave', () => {
            dropzone.style.background = 'rgba(2,6,23,0.45)';
        });
        dropzone.addEventListener('drop', (e) => {
            e.preventDefault();
            dropzone.style.background = 'rgba(2,6,23,0.45)';
            handle(e.dataTransfer && e.dataTransfer.files);
        });

        part('backdrop').addEventListener('click', hide);
        part('close').addEventListener('click', hide);
        document.addEventListener('keydown', (ev) => {
            if (ev.key === 'Escape' && ov.style.display !== 'none') hide();
        }, true);

        return { show };
    }

    const built = {};

    function open(kind) {
        if (!built[kind]) built[kind] = build(OVERLAYS[kind]);
        built[kind].show();
    }

    function initInsertButtons() {
        document.getElementById('btn-insert-figure')?.addEventListener('click', () => open('figure'));
        document.getElementById('btn-insert-file')?.addEventListener('click', () => open('file'));
    }

    window.FOURD.insertOverlay = { initInsertButtons };
})();
