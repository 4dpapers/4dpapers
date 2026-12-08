/* The Export menu: PDF, or standalone HTML styled with the template chosen in Settings. */
(function () {
    'use strict';
    const { state, tabs, preview, previewMessage, buildSession, compile } = window.FOURD;

    function download(blob, filename) {
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = filename;
        document.body.appendChild(a); a.click(); a.remove();
        URL.revokeObjectURL(a.href);
    }

    function attachmentName(response, fallback) {
        const cd = response.headers.get('Content-Disposition') || '';
        const m = cd.match(/filename="([^"]+)"/);
        return m ? m[1] : fallback;
    }

    function initExport() {
        const wrap = document.querySelector('[data-purpose="export-wrap"]');
        const btn = document.querySelector('[data-purpose="export-button"]');
        const menu = document.querySelector('[data-purpose="export-menu"]');
        if (!wrap || !btn || !menu) return;

        btn.addEventListener('click', (e) => { e.stopPropagation(); menu.classList.toggle('hidden'); });
        document.addEventListener('click', (e) => { if (!wrap.contains(e.target)) menu.classList.add('hidden'); });

        async function doExport(fmt) {
            menu.classList.add('hidden');
            if (state.isBuilding) return;
            state.isBuilding = true;

            const isPdf = fmt === 'pdf';
            const failLabel = isPdf ? 'PDF export failed' : 'HTML export failed';
            const tmpl = state.templateSettings || {};
            const preset = tmpl.preset || 'academic';
            const stem = (state.activePaper || 'document').replace(/\.qmd$/, '');
            const unsaved = tabs.unsavedFiles();
            const restoreButton = compile.setBusy(btn, 'Exporting…');
            const session = buildSession.start(
                { action: 'export', format: isPdf ? 'pdf' : 'html-export' }, 'Exporting');

            try {
                const request = isPdf
                    ? ['/api/export', {
                        files: unsaved.files,
                        format: 'pdf',
                        target: state.activePaper,
                        csl: state.citationStyle
                    }]
                    : ['/api/export-with-template', {
                        files:      unsaved.files,
                        target:     state.activePaper,
                        csl:        state.citationStyle,
                        template:   preset,
                        custom_css: tmpl.customCSS || '',
                        add_index:  tmpl.addIndex  || false,
                    }];
                const response = await fetch(request[0], {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(request[1])
                });

                if (!response.ok) {
                    const err = await buildSession.readJson(response);
                    session.fail(failLabel, compile.failureDetail(err, failLabel));
                    preview.showDocument(previewMessage.errorDocument(
                        'Export Failed', err.error, 'Check the build logs for more details.'));
                    return;
                }

                unsaved.markSaved();
                download(
                    await response.blob(),
                    attachmentName(response, isPdf ? `${stem}.pdf` : `${stem}-${preset}.html`));
                if (isPdf) {
                    session.succeed('PDF Export Ready', 'PDF export ready');
                } else {
                    session.succeed('HTML Export Ready', `HTML export ready (${preset} template)`);
                }
            } catch (error) {
                console.error('Export error:', error);
                session.fail(failLabel, error.message || failLabel);
                preview.showDocument(previewMessage.errorDocument('Export Failed', error.message));
            } finally {
                state.isBuilding = false;
                restoreButton();
            }
        }

        menu.querySelectorAll('[data-export]').forEach((item) => {
            item.addEventListener('click', () => { void doExport(item.getAttribute('data-export')); });
        });
    }

    window.FOURD.exporter = { initExport };
})();
