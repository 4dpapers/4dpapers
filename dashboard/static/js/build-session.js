/*
 * One compile or export from the UI's point of view: the progress bar, the
 * build-log panel and the status line, from start to a single definite end.
 */
(function () {
    'use strict';
    const { buildLog, buildLogPanel, buildProgress, statusBar } = window.FOURD;

    const POLL_INTERVAL_MS = 1000;
    const COLOR_RUNNING = '#3b82f6';
    const COLOR_OK = '#22c55e';
    const COLOR_FAILED = '#ef4444';

    // context: { action: 'compile' | 'export', viewMode?, format? } as understood by build-log.js.
    function start(context, startingLabel) {
        const logOutput = document.getElementById('build-log-output');
        const logTitle = document.getElementById('build-log-title');
        let finished = false;

        logTitle.style.color = COLOR_RUNNING;
        logTitle.textContent = `Build Log — ${buildLog.buildModeLabel(context)}`;
        logOutput.textContent = buildLog.buildStartMessage(context);
        buildLogPanel.setBuildLogPanelVisible(false);
        statusBar.setStatusBarState(startingLabel, COLOR_RUNNING, 'ph-fill ph-spinner-gap', true);
        buildProgress.start();

        const poll = setInterval(async () => {
            try {
                const statusRes = await fetch('/api/compile/status');
                if (!statusRes.ok || finished) return;
                const statusData = await statusRes.json();
                // Between builds the endpoint still reports the previous job.
                if (finished || !statusData.log || statusData.state !== 'running') return;
                const cleanLog = buildLog.stripAnsi(statusData.log);
                const status = buildLog.deriveBuildStatus(cleanLog, context);
                logOutput.textContent = buildLog.formatBuildLogDisplay(cleanLog, context);
                logTitle.textContent = status.title;
                logTitle.style.color = status.color;
                buildProgress.setLabel(status.progressLabel);
            } catch (e) {
                // A failed poll only means one missed progress update.
            }
        }, POLL_INTERVAL_MS);

        function finish(ok) {
            if (finished) return false;
            finished = true;
            clearInterval(poll);
            buildProgress.finish(ok);
            return true;
        }

        return {
            showLog(rawLog) {
                const cleanLog = buildLog.stripAnsi(rawLog);
                if (cleanLog) logOutput.textContent = buildLog.formatBuildLogDisplay(cleanLog, context);
            },
            succeed(title, statusLabel) {
                if (!finish(true)) return;
                logTitle.style.color = COLOR_OK;
                logTitle.textContent = `Build Log — ${title}`;
                buildLogPanel.setBuildLogPanelVisible(false);
                statusBar.setStatusBarState(statusLabel, COLOR_OK, 'ph-fill ph-check-circle');
            },
            // `detail` is shown as-is when the server sent no build log.
            fail(statusLabel, detail) {
                if (!finish(false)) return;
                logTitle.style.color = COLOR_FAILED;
                logTitle.textContent = `Build Log — ${statusLabel}`;
                if (detail) logOutput.textContent = String(detail);
                buildLogPanel.setBuildLogPanelVisible(true);
                statusBar.setStatusBarState(statusLabel, COLOR_FAILED, 'ph-fill ph-x-circle');
            },
            // Ends the session without a verdict of its own (the caller sets the status).
            abandon() {
                finish(false);
            },
        };
    }

    // The JSON body of a response, or {} when it is not JSON (a proxy error page).
    async function readJson(response) {
        try {
            const data = await response.json();
            return data && typeof data === 'object' ? data : {};
        } catch (error) {
            return {};
        }
    }

    window.FOURD.buildSession = { start, readJson };
})();
