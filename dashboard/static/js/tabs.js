/*
 * Open files. Every tab owns its own CodeMirror document, so the editor always
 * shows exactly the active tab's text and undo history never crosses files.
 */
(function () {
    'use strict';
    const { state, statusBar } = window.FOURD;

    const opening = new Map();

    function findTab(filePath) {
        return state.openTabs.find(t => t.path === filePath) || null;
    }

    function activeTab() {
        return state.activeTab ? findTab(state.activeTab) : null;
    }

    function isDirty(tab) {
        return !tab.doc.isClean(tab.savedGeneration);
    }

    function modeForPath(filePath) {
        return /\.ya?ml$/i.test(filePath) ? 'yaml' : 'markdown';
    }

    // Quarto project configuration can run commands at render time, so the
    // server refuses to write it; these files open read-only. The server stays
    // the authority: a save it refuses for any other file marks that tab too.
    function isProjectConfig(filePath) {
        return /(^|\/)(_quarto[^/]*|_extension)\.ya?ml$/i.test(filePath);
    }

    async function loadTab(filePath) {
        const response = await fetch(`/api/file?path=${encodeURIComponent(filePath)}`);
        if (!response.ok) throw new Error('Failed to load file');
        const doc = CodeMirror.Doc(await response.text(), modeForPath(filePath));
        const tab = {
            path: filePath,
            name: filePath.split('/').pop(),
            doc,
            savedGeneration: doc.changeGeneration(true),
            shownDirty: false,
            readOnly: isProjectConfig(filePath),
        };
        state.openTabs.push(tab);
        return tab;
    }

    // Open file in editor
    async function openFile(filePath) {
        let tab = findTab(filePath);
        if (!tab) {
            // A second click while the file is still loading must not open it twice.
            if (!opening.has(filePath)) {
                opening.set(filePath, loadTab(filePath).finally(() => opening.delete(filePath)));
            }
            try {
                tab = await opening.get(filePath);
            } catch (error) {
                console.error('Error loading file:', error);
                statusBar.setStatusBarState(`Could not open ${filePath}`, '#ef4444', 'ph-fill ph-x-circle');
                return;
            }
        }
        activateTab(tab.path);
    }

    // Show a tab's document in the editor; null shows an empty, read-only editor.
    function activateTab(filePath) {
        const tab = filePath ? findTab(filePath) : null;
        state.activeTab = tab ? tab.path : null;
        if (state.codeEditor) {
            state.codeEditor.swapDoc(tab ? tab.doc : CodeMirror.Doc('', 'markdown'));
            // 'nocursor' also blocks focus; a read-only file can still be selected and copied.
            state.codeEditor.setOption('readOnly', tab ? tab.readOnly : 'nocursor');
            if (tab) state.codeEditor.focus();
        }
        if (tab && tab.readOnly) {
            statusBar.setStatusBarState(`${tab.name} is read-only`, '#f59e0b', 'ph-fill ph-warning-circle');
        }
        updateTabBar();
    }

    function markReadOnly(tab) {
        tab.readOnly = true;
        if (state.activeTab === tab.path && state.codeEditor) {
            state.codeEditor.setOption('readOnly', true);
        }
        updateTabBar();
    }

    // Update tab bar
    function updateTabBar() {
        const tabBar = document.querySelector('.tab-bar');
        tabBar.replaceChildren();

        state.openTabs.forEach(tab => {
            const dirty = isDirty(tab);
            tab.shownDirty = dirty;

            const tabEl = document.createElement('div');
            tabEl.className = `tab ${state.activeTab === tab.path ? 'active' : ''}`;
            tabEl.dataset.path = tab.path;
            tabEl.title = tab.path;

            const fileIcon = document.createElement('i');
            fileIcon.className = tab.name.endsWith('.qmd')
                ? 'ph-duotone ph-file-code text-blue-400'
                : 'ph-duotone ph-file-text text-gray-400';
            const name = document.createElement('span');
            name.textContent = tab.name + (tab.readOnly ? ' (read-only)' : '') + (dirty ? ' ●' : '');
            const close = document.createElement('button');
            close.className = 'ml-2 hover:bg-gray-700 rounded p-0.5';
            close.type = 'button';
            close.setAttribute('aria-label', `Close ${tab.name}`);
            const closeIcon = document.createElement('i');
            closeIcon.className = 'ph-duotone ph-x text-xs';
            close.appendChild(closeIcon);
            close.addEventListener('click', (event) => {
                event.stopPropagation();
                closeTab(tab.path);
            });
            tabEl.append(fileIcon, name, close);
            tabEl.addEventListener('click', () => activateTab(tab.path));
            tabBar.appendChild(tabEl);
        });
    }

    // Called on every edit; redraws only when the active tab's unsaved marker flips.
    function refreshDirtyMarker() {
        const tab = activeTab();
        if (tab && isDirty(tab) !== tab.shownDirty) updateTabBar();
    }

    function markSaved(tab, generation) {
        tab.savedGeneration = generation;
        updateTabBar();
    }

    // Close tab
    function closeTab(filePath) {
        const index = state.openTabs.findIndex(t => t.path === filePath);
        if (index === -1) return;
        const tab = state.openTabs[index];
        if (isDirty(tab) && !window.confirm(`${tab.name} has unsaved changes. Close it and discard them?`)) {
            return;
        }
        state.openTabs.splice(index, 1);

        if (state.activeTab === filePath) {
            const next = state.openTabs[index] || state.openTabs[index - 1] || null;
            activateTab(next ? next.path : null);
        } else {
            updateTabBar();
        }
    }

    // The unsaved buffers a build must see: { path: text }, each with the
    // generation to record as saved once the server has written it.
    function unsavedFiles() {
        const files = {};
        const generations = new Map();
        state.openTabs.filter(tab => isDirty(tab) && !tab.readOnly).forEach(tab => {
            files[tab.path] = tab.doc.getValue();
            generations.set(tab, tab.doc.changeGeneration(true));
        });
        return {
            files,
            markSaved() {
                generations.forEach((generation, tab) => { tab.savedGeneration = generation; });
                updateTabBar();
            },
        };
    }

    window.FOURD.tabs = {
        openFile,
        activateTab,
        closeTab,
        activeTab,
        markSaved,
        markReadOnly,
        refreshDirtyMarker,
        unsavedFiles,
    };
})();
