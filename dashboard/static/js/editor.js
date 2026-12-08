/* The CodeMirror editor. Each open tab owns a CodeMirror document (see tabs.js). */
(function () {
    'use strict';
    const { state, app, snippets, statusBar } = window.FOURD;

    // Initialize CodeMirror editor
    function initCodeEditor() {
        const textarea = document.getElementById('code-editor');
        if (!textarea) return;

        state.codeEditor = CodeMirror.fromTextArea(textarea, {
            mode: 'markdown',
            theme: 'material-darker',
            lineNumbers: true,
            lineWrapping: true,
            tabSize: 2,
            indentUnit: 2,
            indentWithTabs: false,
            // Nothing can be typed until a file is open (tabs.js lifts this).
            readOnly: 'nocursor',
        });

        state.codeEditor.setSize('100%', '100%');

        // Cmd+S / Ctrl+S → save active file
        // Tab → snippet completion or indent
        // Ctrl+Space → force show all snippets
        state.codeEditor.addKeyMap({
            'Ctrl-S': () => { void saveActiveFile(); },
            'Cmd-S': () => { void saveActiveFile(); },
            'Ctrl-Space': (cm) => {
                cm.showHint({ hint: snippets.getSnippetHints, completeSingle: false });
            },
            'Tab': (cm) => {
                const hints = snippets.getSnippetHints(cm);
                if (hints && hints.list.length === 1) {
                    // Single match — complete immediately
                    hints.list[0].hint(cm, hints, hints.list[0]);
                } else if (hints && hints.list.length > 1) {
                    // Multiple matches — show dropdown
                    cm.showHint({ hint: snippets.getSnippetHints, completeSingle: false });
                } else {
                    // No snippet — default indent
                    cm.execCommand('indentMore');
                }
            }
        });

        state.codeEditor.on('changes', function() {
            if (!state.activeTab) return;
            app.bumpContentRevision();
            window.FOURD.tabs.refreshDirtyMarker();
        });
    }

    // Save active file to backend
    async function saveActiveFile() {
        const tabs = window.FOURD.tabs;
        const tab = tabs.activeTab();
        if (!tab || tab.readOnly) return;
        // Taken before the request: the user may keep typing, or switch tab,
        // while it is in flight.
        const content = tab.doc.getValue();
        const generation = tab.doc.changeGeneration(true);
        let status = 0;
        try {
            const res = await fetch('/api/file', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ path: tab.path, content })
            });
            status = res.status;
        } catch (e) {
            console.error('Save error:', e);
        }
        if (status >= 200 && status < 300) {
            tabs.markSaved(tab, generation);
            statusBar.setStatusBarState(`Saved ${tab.name}`, '#22c55e', 'ph-fill ph-floppy-disk');
        } else if (status === 403) {
            // The server does not allow writing this file through the dashboard.
            tabs.markReadOnly(tab);
            statusBar.setStatusBarState(`${tab.name} is read-only and was not saved`, '#ef4444', 'ph-fill ph-x-circle');
        } else {
            statusBar.setStatusBarState(`Could not save ${tab.name}`, '#ef4444', 'ph-fill ph-x-circle');
        }
    }

    // Append a block (an inserted shortcode) to the end of the active file.
    function appendToActiveFile(text) {
        const editor = state.codeEditor;
        if (!editor || !state.activeTab) {
            throw new Error('Open a file in the editor first');
        }
        const last = editor.lastLine();
        const end = { line: last, ch: editor.getLine(last).length };
        editor.replaceRange((end.ch > 0 ? '\n' : '') + text + '\n', end);
        editor.setCursor({ line: editor.lastLine(), ch: 0 });
        editor.focus();
    }

    window.FOURD.editor = { initCodeEditor, saveActiveFile, appendToActiveFile };
})();
