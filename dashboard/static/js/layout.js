/* Pane resizing, the activity bar and its side panels, and the view-mode toggle. */
(function () {
    'use strict';
    const { state } = window.FOURD;

    function initSplitPanes() {
        // Split pane resizing
        const handles = document.querySelectorAll('.split-handle');
        handles.forEach(handle => {
            let isResizing = false;
            const splitType = handle.dataset.split;

            handle.addEventListener('mousedown', (e) => {
                isResizing = true;
                document.body.style.cursor = 'col-resize';
                e.preventDefault();
            });

            document.addEventListener('mousemove', (e) => {
                if (!isResizing) return;

                if (splitType === 'filetree') {
                    // File tree vs editor/preview split
                    const fileTree = document.querySelector('#fileTreePanel');
                    const workspace = document.querySelector('.workspace');
                    const mainContainer = handle.parentElement;

                    if (fileTree && workspace && mainContainer) {
                        const containerRect = mainContainer.getBoundingClientRect();
                        const newWidth = e.clientX - containerRect.left - 56; // 56 = activity bar width

                        if (newWidth > 150 && newWidth < containerRect.width - 400) {
                            fileTree.style.width = newWidth + 'px';
                            workspace.style.flex = '1';
                        }
                    }
                } else if (splitType === 'editor') {
                    // Editor vs preview split
                    const editorPane = document.querySelector('.editor-pane');
                    const previewPane = document.querySelector('.preview-pane');
                    const workspace = document.querySelector('.workspace');

                    if (editorPane && previewPane && workspace) {
                        const workspaceRect = workspace.getBoundingClientRect();
                        const newLeftWidth = e.clientX - workspaceRect.left;

                        if (newLeftWidth > 250 && newLeftWidth < workspaceRect.width - 250) {
                            editorPane.style.flex = `0 0 ${newLeftWidth}px`;
                            previewPane.style.flex = '1';
                        }
                    }
                }
            });

            document.addEventListener('mouseup', () => {
                if (isResizing) {
                    isResizing = false;
                    document.body.style.cursor = 'default';
                }
            });
        });
    }

    function initActivityBar() {
        // Activity bar — with collapse toggle
        let currentActivity = 'explorer'; // track the currently active panel

        function setActivityPanel(activity, forceOpen) {
            const panel = document.getElementById('fileTreePanel');
            const splitHandle = document.querySelector('.split-handle[data-split="filetree"]');

            const activityChanged = (activity !== currentActivity);

            // If clicking the already-active icon, toggle collapse
            if (!activityChanged && !forceOpen) {
                const isCollapsed = panel.style.display === 'none' || panel.dataset.collapsed === '1';
                if (isCollapsed) {
                    // Expand
                    panel.style.display = 'flex';
                    panel.dataset.collapsed = '0';
                    if (splitHandle) splitHandle.style.display = '';
                } else {
                    // Collapse
                    panel.style.display = 'none';
                    panel.dataset.collapsed = '1';
                    if (splitHandle) splitHandle.style.display = 'none';
                }
            } else {
                // Switching to a different activity — always open panel
                currentActivity = activity;
                panel.style.display = 'flex';
                panel.dataset.collapsed = '0';
                if (splitHandle) splitHandle.style.display = '';
            }

            const currentIsCollapsed = panel.style.display === 'none' || panel.dataset.collapsed === '1';

            // Update active indicator on buttons
            document.querySelectorAll('[data-activity]').forEach(b => {
                const iconContainer = b.querySelector('div[class*="p-2.5"]');
                const activeBar = b.querySelector('.absolute.left-0.bg-app-accent');

                if (b.dataset.activity === currentActivity && !currentIsCollapsed) {
                    if (iconContainer) iconContainer.classList.add('bg-app-tabBg', 'text-app-textLight');
                    if (!activeBar) {
                        const bar = document.createElement('div');
                        bar.className = 'absolute left-0 top-1/2 -translate-y-1/2 w-0.5 h-8 bg-app-accent rounded-r';
                        b.classList.add('relative');
                        b.insertBefore(bar, b.firstChild);
                    }
                } else {
                    if (iconContainer) iconContainer.classList.remove('bg-app-tabBg', 'text-app-textLight');
                    if (activeBar) activeBar.remove();
                }
            });

            // Update views
            document.querySelectorAll('[data-view]').forEach(view => {
                if (view.dataset.view === currentActivity) {
                    view.classList.remove('hidden');
                } else {
                    view.classList.add('hidden');
                }
            });

            // Show/hide insert toolbar
            const insertToolbar = document.getElementById('insertToolbar');
            if (insertToolbar) {
                insertToolbar.style.display = currentActivity === 'explorer' ? 'flex' : 'none';
            }

            // Update panel title
            const sidebarTitle = document.querySelector('#fileTreePanel .text-xs.font-semibold.uppercase');
            if (sidebarTitle) {
                const titles = { explorer: 'Explorer', chat: 'AI Agent', papers: 'Papers', settings: 'Settings' };
                sidebarTitle.textContent = titles[currentActivity] || currentActivity;
            }

            // If switching to papers panel, load the paper list
            if (activityChanged && activity === 'papers') {
                window.FOURD.papers.loadPapersList();
            }
        }

        document.querySelectorAll('[data-activity]').forEach(btn => {
            btn.addEventListener('click', () => {
                setActivityPanel(btn.dataset.activity);
            });
        });
    }

    function initViewModeToggle() {
        // View Mode Toggle
        const btnInteractive = document.getElementById('view-mode-interactive');
        const btnPdf = document.getElementById('view-mode-pdf');

        const updateViewUI = () => {
            if (state.viewMode === 'interactive') {
                btnInteractive.className = 'px-3 py-1 text-[10px] font-bold uppercase tracking-wider rounded-md transition-all bg-app-accent text-white shadow-sm';
                btnPdf.className = 'px-3 py-1 text-[10px] font-bold uppercase tracking-wider rounded-md transition-all text-app-text hover:text-app-textLight';
            } else {
                btnPdf.className = 'px-3 py-1 text-[10px] font-bold uppercase tracking-wider rounded-md transition-all bg-app-accent text-white shadow-sm';
                btnInteractive.className = 'px-3 py-1 text-[10px] font-bold uppercase tracking-wider rounded-md transition-all text-app-text hover:text-app-textLight';
            }
        };

        const switchView = async (mode) => {
            if (state.viewMode === mode) return;
            state.viewMode = mode;
            updateViewUI();

            const previewPane = document.querySelector('.preview-pane');
            previewPane.classList.toggle('pdf-mode', mode === 'pdf');
            // A paperview build regenerates the figure assets, so the other
            // mode's preview may need a fresh compile rather than a reload.
            if (!(await window.FOURD.preview.loadCachedPreview(mode))) {
                window.FOURD.compile.run();
            }
        };

        btnInteractive?.addEventListener('click', () => { void switchView('interactive'); });
        btnPdf?.addEventListener('click', () => { void switchView('pdf'); });
    }

    function init() {
        initSplitPanes();
        initActivityBar();
        initViewModeToggle();
    }

    window.FOURD.layout = { init };
})();
