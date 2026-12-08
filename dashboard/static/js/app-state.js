/* Shared application state, and the helpers that describe what a build was made from. */
(function () {
    'use strict';

    const state = {
        openTabs: [],             // see tabs.js
        activeTab: null,
        contentRevision: 0,
        figureStateRevision: 0,
        isBuilding: false,
        showBuildDetails: false,
        codeEditor: null,
        viewMode: 'interactive', // 'interactive' or 'pdf'
        mainFilename: 'main',
        activePaper: null,       // root .qmd selected in Papers panel (null = backend default)
        citationStyle: (localStorage.getItem('4dpapers_citation_style') || 'author-date'),
        templateSettings: {
            preset:    localStorage.getItem('4dpapers_template_preset') || 'academic',
            addIndex:  localStorage.getItem('4dpapers_template_index') === 'true',
            customCSS: localStorage.getItem('4dpapers_template_custom_css') || '',
        },
        buildCache: {
            interactive: null,
            pdf: null,
        },
    };

    // Citation-style setting (Settings panel) — persists across sessions.
    function initCitationStyle() {
        const sel = document.getElementById('citationStyle');
        if (!sel) return;
        sel.value = state.citationStyle;
        sel.addEventListener('change', () => {
            state.citationStyle = sel.value;
            localStorage.setItem('4dpapers_citation_style', sel.value);
        });
    }

    function bumpContentRevision() {
        state.contentRevision += 1;
    }

    // A camera, field or timestep saved from the preview changes what the next
    // build renders, most visibly the static figures of the paper view.
    function bumpFigureStateRevision() {
        state.figureStateRevision += 1;
        state.buildCache.pdf = null;
    }

    function currentTargetStem() {
        const active = state.activePaper || `${state.mainFilename}.qmd`;
        return String(active).replace(/\.qmd$/i, '') || 'main';
    }

    function buildFingerprint() {
        return {
            revision: state.contentRevision,
            figureStateRevision: state.figureStateRevision,
            target: state.activePaper || null,
            csl: state.citationStyle || 'author-date',
        };
    }

    function fingerprintsMatch(a, b) {
        return !!a && !!b
            && a.revision === b.revision
            && a.figureStateRevision === b.figureStateRevision
            && a.target === b.target
            && a.csl === b.csl;
    }

    function outputFilenameForMode(mode) {
        const stem = currentTargetStem();
        return mode === 'pdf' ? `${stem}-paperview.html` : `${stem}.html`;
    }

    window.FOURD = window.FOURD || {};
    window.FOURD.state = state;
    window.FOURD.app = {
        initCitationStyle,
        bumpContentRevision,
        bumpFigureStateRevision,
        currentTargetStem,
        buildFingerprint,
        fingerprintsMatch,
        outputFilenameForMode,
    };
})();
