/* The preview pane: the rendered paper in an iframe, or a message in its place. */
(function () {
    'use strict';
    const { state, app, statusBar } = window.FOURD;

    function previewFrame() {
        return document.getElementById('preview-iframe');
    }

    // Whether a frame is sandboxed is fixed when it is created (browsers keep a
    // frame's sandbox after the attribute is removed), so switching between
    // the paper and a message means swapping in a new iframe.
    function replaceFrame(configure) {
        const old = previewFrame();
        if (!old) return;
        const frame = document.createElement('iframe');
        frame.id = old.id;
        frame.style.cssText = old.style.cssText;
        configure(frame);
        old.replaceWith(frame);
    }

    // The paper needs scripts and same-origin requests (figure state is saved
    // from inside it), so it is shown unsandboxed.
    function setPreviewIframe(filename) {
        replaceFrame((frame) => {
            frame.src = '/output/' + encodeURIComponent(filename) + '?t=' + Date.now();
        });
    }

    // Show a document built by preview-message.js. Sandboxed: nothing in it may run.
    function showDocument(html) {
        replaceFrame((frame) => {
            frame.setAttribute('sandbox', '');
            frame.srcdoc = html;
        });
    }

    async function outputFileExists(filename) {
        try {
            const res = await fetch('/output/' + encodeURIComponent(filename) + '?probe=' + Date.now(), {
                method: 'HEAD',
                cache: 'no-store',
            });
            return res.ok;
        } catch (error) {
            return false;
        }
    }

    async function loadCachedPreview(mode) {
        const cached = state.buildCache[mode];
        const fingerprint = app.buildFingerprint();

        if (cached && app.fingerprintsMatch(cached.fingerprint, fingerprint)) {
            setPreviewIframe(cached.filename);
            statusBar.setStatusBarState(
                mode === 'pdf' ? 'Paper preview ready' : 'Interactive preview ready',
                '#22c55e',
                'ph-fill ph-check-circle'
            );
            return true;
        }

        if (state.contentRevision !== 0 || state.figureStateRevision !== 0) return false;

        const filename = app.outputFilenameForMode(mode);
        if (!(await outputFileExists(filename))) return false;

        state.mainFilename = app.currentTargetStem();
        state.buildCache[mode] = { filename, fingerprint };
        setPreviewIframe(filename);
        statusBar.setStatusBarState(
            mode === 'pdf' ? 'Loaded existing paper preview' : 'Loaded existing interactive preview',
            '#22c55e',
            'ph-fill ph-check-circle'
        );
        return true;
    }

    function initPreview() {
        // The paper's relay reports figure state it saved (see assets/relay.js).
        window.addEventListener('message', (event) => {
            const iframe = previewFrame();
            if (!iframe || event.source !== iframe.contentWindow) return;
            if (event.origin !== window.location.origin) return;
            if (event.data && event.data.type === '4dpaper-state-saved') {
                app.bumpFigureStateRevision();
            }
        });
    }

    window.FOURD.preview = { initPreview, setPreviewIframe, showDocument, loadCachedPreview };
})();
