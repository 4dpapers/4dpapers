/* The Compile button: build a preview of the active paper and show it. */
(function () {
    'use strict';
    const { state, app, tabs, preview, previewMessage, buildLog, buildSession, statusBar } = window.FOURD;

    // The server reports this exit code when the Quarto executable is not installed.
    const QUARTO_MISSING_EXIT_CODE = 127;

    function compileButton() {
        return document.querySelector('[data-purpose="compile-button"]');
    }

    function busyContent(label) {
        const icon = document.createElement('i');
        icon.className = 'ph-fill ph-spinner text-white animate-spin';
        const text = document.createElement('span');
        text.textContent = label;
        return [icon, text];
    }

    // Disable a button and show a spinner in it; returns the function that restores it.
    function setBusy(button, label) {
        const original = Array.from(button.childNodes);
        button.disabled = true;
        button.replaceChildren(...busyContent(label));
        return () => {
            button.disabled = false;
            button.replaceChildren(...original);
        };
    }

    async function run() {
        if (state.isBuilding) return;
        state.isBuilding = true;

        // The view can be switched while the build runs, so everything about
        // this build goes by the mode it was started in.
        const mode = state.viewMode;
        const readyLabel = mode === 'pdf' ? 'Paper preview ready' : 'Interactive preview ready';
        const fingerprint = app.buildFingerprint();
        const unsaved = tabs.unsavedFiles();
        const activeSource = tabs.activeTab() ? tabs.activeTab().doc.getValue() : '';
        const restoreButton = setBusy(compileButton(), 'Compiling...');
        const session = buildSession.start({ action: 'compile', viewMode: mode }, 'Compiling');

        try {
            const response = await fetch('/api/compile', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    files: unsaved.files,
                    format: mode === 'pdf' ? 'paperview' : 'interactive',
                    target: state.activePaper,
                    csl: state.citationStyle
                })
            });
            const result = await buildSession.readJson(response);
            session.showLog(result.log || '');

            if (response.ok && result.status === 'success') {
                unsaved.markSaved();
                state.mainFilename = result.filename ? result.filename.replace(/(-paperview)?\.html$/, '') : 'main';
                state.buildCache[mode] = { filename: result.filename, fingerprint };
                if (mode === 'pdf') {
                    // Paperview rebuilds static assets; force a fresh interactive compile next time.
                    state.buildCache.interactive = null;
                }
                session.succeed(mode === 'pdf' ? 'Paper Preview Ready' : 'Interactive Preview Ready', readyLabel);
                if (state.viewMode === mode) preview.setPreviewIframe(result.filename);
            } else if (result.exit_code === QUARTO_MISSING_EXIT_CODE) {
                session.abandon();
                preview.showDocument(previewMessage.sourceDocument(
                    activeSource,
                    'Preview mode - Quarto not installed. Install Quarto to enable full compilation.'
                ));
                statusBar.setStatusBarState('Preview only (Quarto not found)', '#f59e0b', 'ph-fill ph-warning-circle');
            } else {
                session.fail('Build failed', failureDetail(result, 'Compilation failed'));
            }
        } catch (error) {
            console.error('Compilation error:', error);
            session.fail('Build failed', error.message || 'Compilation failed');
        } finally {
            state.isBuilding = false;
            restoreButton();
        }

        // The view was switched during the build: show that view instead.
        if (state.viewMode !== mode && !(await preview.loadCachedPreview(state.viewMode))) {
            void run();
        }
    }

    // What to show in the log panel for a failed build: the server's message
    // and the unabridged tail of the log, which is where the actual error is.
    function failureDetail(result, fallback) {
        return [result.error, buildLog.stripAnsi(result.log)].filter(Boolean).join('\n\n') || fallback;
    }

    function initCompile() {
        compileButton()?.addEventListener('click', () => { void run(); });
    }

    window.FOURD.compile = { initCompile, run, setBusy, failureDetail };
})();
