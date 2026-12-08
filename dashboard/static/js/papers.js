/* The Papers panel: root-level .qmd files, one of which is the build target. */
(function () {
    'use strict';
    const { state } = window.FOURD;

    function loadPapersList() {
        const listEl = document.getElementById('papersList');
        if (!listEl) return;
        fetch('/api/files')
            .then(r => r.json())
            .then(data => {
                const files = data.files || data || [];
                // The API returns a flat list of files. Filter for main documents only (root level)
                const qmds = files.filter(f => !f.is_dir && f.path && f.path.endsWith('.qmd') && !f.path.includes('/'));
                if (qmds.length === 0) {
                    const empty = document.createElement('div');
                    empty.className = 'text-xs text-app-text p-4 text-center';
                    empty.textContent = 'No .qmd papers found in workspace.';
                    listEl.replaceChildren(empty);
                    return;
                }
                // Default the active paper to main.qmd (or the first paper) so Compile
                // has a clear target and the panel shows which one will build.
                if (!state.activePaper || !qmds.some(f => f.path === state.activePaper)) {
                    const def = qmds.find(f => f.path === 'main.qmd') || qmds[0];
                    state.activePaper = def.path;
                }
                listEl.replaceChildren();
                const hint = document.createElement('div');
                hint.className = 'text-[11px] text-app-text opacity-60 px-2 pb-2 leading-snug';
                hint.textContent = 'Click a paper to make it the Compile / Export target.';
                listEl.appendChild(hint);
                qmds.forEach(f => {
                    const path = f.path;
                    const name = path.split('/').pop();
                    const active = path === state.activePaper;
                    const item = document.createElement('div');
                    item.className = `flex items-center gap-2 px-2 py-1.5 rounded cursor-pointer hover:bg-app-tabBg group paper-item${active ? ' bg-app-tabBg ring-1 ring-app-accent' : ''}`;
                    item.dataset.path = path;
                    item.title = path;
                    const paperIcon = document.createElement('i');
                    paperIcon.className = 'ph-duotone ph-file-text text-app-accent flex-shrink-0';
                    const paperName = document.createElement('span');
                    paperName.className = 'text-xs text-app-textLight truncate flex-1';
                    paperName.textContent = name;
                    const activeMark = document.createElement('i');
                    activeMark.className = `ph-fill ph-check-circle text-app-accent text-xs paper-active-mark${active ? '' : ' hidden'}`;
                    item.append(paperIcon, paperName, activeMark);
                    listEl.appendChild(item);
                });
                // Click selects the paper as the Compile/Export target and opens it.
                listEl.querySelectorAll('.paper-item').forEach(item => {
                    item.addEventListener('click', () => {
                        const path = item.dataset.path;
                        state.activePaper = path;
                        listEl.querySelectorAll('.paper-item').forEach(p => {
                            const on = p.dataset.path === path;
                            p.classList.toggle('bg-app-tabBg', on);
                            p.classList.toggle('ring-1', on);
                            p.classList.toggle('ring-app-accent', on);
                            p.querySelector('.paper-active-mark')?.classList.toggle('hidden', !on);
                        });
                        window.FOURD.tabs.openFile(path);
                    });
                });
            })
            .catch(() => {
                const error = document.createElement('div');
                error.className = 'text-xs text-app-text p-4 text-center';
                error.textContent = 'Could not load papers.';
                listEl.replaceChildren(error);
            });
    }

    window.FOURD.papers = { loadPapersList };
})();
