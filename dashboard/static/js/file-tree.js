/* The Explorer panel: the workspace file tree. */
(function () {
    'use strict';

    // Load file tree from backend
    async function loadFileTree() {
        try {
            const response = await fetch('/api/files');
            if (!response.ok) throw new Error('Failed to load files');
            const data = await response.json();
            const files = data.files || data;
            renderFileTree(files);
        } catch (error) {
            console.error('Error loading file tree:', error);
            document.getElementById('fileTreeContent').innerHTML =
                '<div class="text-xs text-red-400 p-4">Error loading files</div>';
        }
    }

    // Render file tree - hierarchical with folders
    function renderFileTree(files) {
        const container = document.getElementById('fileTreeContent');
        container.innerHTML = '';

        if (!files || files.length === 0) {
            container.innerHTML = '<div class="text-xs text-gray-500 p-4">No files found</div>';
            return;
        }

        // Build tree structure from flat list
        const tree = {};

        files.forEach(item => {
            const fullPath = item.path || item;  // Support both old format and new
            const parts = fullPath.split('/');
            let current = tree;

            for (let i = 0; i < parts.length; i++) {
                const part = parts[i];
                if (!current[part]) {
                    const isDir = typeof item === 'string' ?
                        (i < parts.length - 1) :
                        item.is_dir;
                    current[part] = {
                        isDir: isDir,
                        children: {},
                        path: parts.slice(0, i + 1).join('/'),
                        ext: isDir ? '' : part.split('.').pop()
                    };
                }
                if (i < parts.length - 1) {
                    current = current[part].children = current[part].children || {};
                }
            }
        });

        // Render tree recursively
        function renderNode(node, name, depth = 0) {
            const item = document.createElement('div');
            item.style.paddingLeft = (depth * 16) + 'px';
            item.className = 'file-tree-item';

            if (node.isDir) {
                // Folder
                item.classList.add('folder');
                const toggleEl = document.createElement('span');
                toggleEl.style.cursor = 'pointer';
                toggleEl.style.marginRight = '6px';
                const toggleIcon = document.createElement('i');
                toggleIcon.className = 'ph-duotone ph-caret-right';
                toggleEl.appendChild(toggleIcon);

                const labelEl = document.createElement('span');
                labelEl.style.cursor = 'pointer';
                const folderIcon = document.createElement('i');
                folderIcon.className = 'ph-duotone ph-folder';
                folderIcon.style.marginRight = '6px';
                labelEl.append(folderIcon, document.createTextNode(name));

                item.appendChild(toggleEl);
                item.appendChild(labelEl);

                const childrenDiv = document.createElement('div');
                childrenDiv.className = 'file-tree-children';
                childrenDiv.style.display = 'none';
                childrenDiv.setAttribute('data-path', node.path);

                // Render children
                const childPaths = Object.keys(node.children).sort((a, b) => {
                    const aIsDir = node.children[a].isDir;
                    const bIsDir = node.children[b].isDir;
                    if (aIsDir !== bIsDir) return bIsDir ? 1 : -1;  // Dirs first
                    return a.localeCompare(b);
                });

                childPaths.forEach(childName => {
                    renderNode(node.children[childName], childName, depth + 1);
                    const child = container.lastChild;
                    if (child) childrenDiv.appendChild(child);
                });

                // Toggle folder
                const toggleFolder = () => {
                    const isOpen = childrenDiv.style.display !== 'none';
                    childrenDiv.style.display = isOpen ? 'none' : 'block';
                    toggleIcon.className = isOpen ?
                        'ph-duotone ph-caret-right' :
                        'ph-duotone ph-caret-down';
                    item.classList.toggle('expanded', !isOpen);
                };

                toggleEl.addEventListener('click', (e) => {
                    e.stopPropagation();
                    toggleFolder();
                });
                labelEl.addEventListener('click', (e) => {
                    e.stopPropagation();
                    toggleFolder();
                });

                item.appendChild(childrenDiv);
            } else {
                // File
                item.classList.add('file');
                const safeExtension = String(node.ext || '').replace(/[^A-Za-z0-9_-]/g, '');
                if (safeExtension) item.classList.add(safeExtension);
                const fileIcon = document.createElement('i');
                fileIcon.className = 'ph-duotone ph-file';
                fileIcon.style.marginRight = '6px';
                item.append(fileIcon, document.createTextNode(name));
                item.addEventListener('click', () => window.FOURD.tabs.openFile(node.path));
            }

            container.appendChild(item);
        }

        // Render root level items, sorted
        const rootKeys = Object.keys(tree).sort((a, b) => {
            const aIsDir = tree[a].isDir;
            const bIsDir = tree[b].isDir;
            if (aIsDir !== bIsDir) return bIsDir ? 1 : -1;  // Dirs first
            return a.localeCompare(b);
        });

        rootKeys.forEach(name => renderNode(tree[name], name, 0));
    }

    window.FOURD.fileTree = { loadFileTree };
})();
