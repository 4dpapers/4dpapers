/* The status line at the bottom of the window, and the build-log panel above the preview. */
(function () {
    'use strict';
    const { state } = window.FOURD;

    function setStatusBarState(label, color, iconClass = 'ph-fill ph-circle-notch', spinning = false) {
        const statusBar = document.querySelector('.status-bar .status-left');
        if (!statusBar) return;
        const spinClass = spinning ? ' animate-spin' : '';
        const wrapper = document.createElement('span');
        wrapper.append('Status: ');
        const value = document.createElement('span');
        value.textContent = String(label);
        value.style.color = color;
        wrapper.appendChild(value);
        statusBar.replaceChildren(wrapper);
        if (iconClass) {
            const icon = document.createElement('i');
            icon.className = `${iconClass}${spinClass}`;
            icon.style.color = color;
            statusBar.appendChild(icon);
        }
    }

    function refreshBuildLogToggle() {
        const toggle = document.getElementById('build-log-toggle');
        if (!toggle) return;
        toggle.style.display = 'inline-flex';
        toggle.textContent = state.showBuildDetails ? 'Hide Details' : 'Details';
        toggle.style.color = state.showBuildDetails ? '#E5E7EB' : '#9CA3AF';
        toggle.style.borderColor = state.showBuildDetails ? 'rgba(19,138,124,0.9)' : 'rgba(42,48,71,0.8)';
        toggle.style.background = state.showBuildDetails ? 'rgba(19,138,124,0.15)' : 'transparent';
    }

    function setBuildLogPanelVisible(visible) {
        state.showBuildDetails = !!visible;
        const panel = document.getElementById('build-log-panel');
        if (panel) panel.style.display = visible ? 'flex' : 'none';
        refreshBuildLogToggle();
    }

    function initBuildLogPanel() {
        document.getElementById('build-log-toggle')?.addEventListener('click', () => {
            setBuildLogPanelVisible(!state.showBuildDetails);
        });
        document.getElementById('build-log-close')?.addEventListener('click', () => {
            setBuildLogPanelVisible(false);
        });
        refreshBuildLogToggle();
    }

    window.FOURD.statusBar = { setStatusBarState };
    window.FOURD.buildLogPanel = { initBuildLogPanel, setBuildLogPanelVisible };
})();
