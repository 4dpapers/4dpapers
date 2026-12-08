/* Start the app once every module has loaded and the DOM is ready. */
(function () {
    'use strict';
    const FOURD = window.FOURD;

    async function initApp() {
        FOURD.editor.initCodeEditor();
        FOURD.buildLogPanel.initBuildLogPanel();
        FOURD.preview.initPreview();
        FOURD.layout.init();
        FOURD.compile.initCompile();
        FOURD.exporter.initExport();
        FOURD.insertOverlay.initInsertButtons();
        FOURD.app.initCitationStyle();
        // App starts with no open files. User clicks to open.
        await FOURD.fileTree.loadFileTree();
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', initApp);
    } else {
        void initApp();
    }
})();
