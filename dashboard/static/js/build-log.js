/*
 * Turns the output of a build (the pre-render hook, Quarto, the post-render
 * hooks) into the short status lines the dashboard shows while it runs.
 *
 * Pure functions: no DOM, no state, so the same file is loaded by the page
 * and by tests/js/build-log.test.js, which runs it on logs captured from real
 * builds. The patterns below are the whole contract with the hooks' wording;
 * a line that matches none of them is simply not summarised.
 */
(function (root) {
    'use strict';

    const RUNNING = '#3b82f6';
    const DONE = '#22c55e';

    function stripAnsi(text) {
        return String(text || '').replace(/\u001b\[[0-9;]*m/g, '');
    }

    function buildModeLabel(context = {}) {
        if (context.action === 'export' && context.format === 'pdf') return 'PDF Export';
        if (context.action === 'export' && context.format === 'html-export') return 'HTML Export';
        return context.viewMode === 'pdf' ? 'Paper Preview' : 'Interactive Preview';
    }

    function buildStartMessage(context = {}) {
        const label = buildModeLabel(context);
        if (label === 'PDF Export') {
            return 'Preparing PDF export.\n\nRendering print-safe figures, then typesetting the paper as a PDF.';
        }
        if (label === 'HTML Export') {
            return 'Preparing standalone HTML export.\n\nPackaging the paper and embedding interactive figures for download.';
        }
        if (label === 'Paper Preview') {
            return 'Preparing paper preview.\n\nRendering saved-camera figures and assembling the static paper view.';
        }
        return 'Preparing interactive preview.\n\nRendering live figures and assembling the browser preview.';
    }

    function formatFigureLabel(figId) {
        return String(figId || '').replace(/[-_]+/g, ' ').trim();
    }

    function outputKind(name) {
        if (/-paperview\.html$/.test(name)) return 'paper preview';
        if (/-standalone\.html$/.test(name)) return 'standalone HTML';
        if (/\.(pdf|tex)$/.test(name)) return 'PDF';
        return 'interactive preview';
    }

    function capitalize(text) {
        return text.charAt(0).toUpperCase() + text.slice(1);
    }

    // [pattern, (match) => text]. The text is both the progress line and,
    // for the latest matching line of a log, the status.
    const STEPS = [
        [/^Scanning \d+ \.qmd file\(s\)/, () => 'Scanning manuscript figures'],
        [/^([\w-]+): up to date — skipping\.$/, (m) => `Reusing figure: ${formatFigureLabel(m[1])}`],
        [/^([\w-]+): generating …$/, (m) => `Building figure: ${formatFigureLabel(m[1])}`],
        [/^([\w-]+): embedded (\d+) timesteps/, (m) => `Embedding ${m[2]} timesteps: ${formatFigureLabel(m[1])}`],
        [/^([\w-]+): rendering (\d+) frames/, (m) => `Rendering ${m[2]} video frames: ${formatFigureLabel(m[1])}`],
        [/^Generated(?: \(multi-image\))?: .*\/([\w-]+)\.html$/, (m) => `Figure ready: ${formatFigureLabel(m[1])}`],
        [/^Generated \((?:multi-image )?PNG\): .*\/([\w-]+)\.png$/, (m) => `Print figure ready: ${formatFigureLabel(m[1])}`],
        [/^Generated \(graph\): .*\/([\w-]+)\.html$/, (m) => `Graph ready: ${formatFigureLabel(m[1])}`],
        [/^Generated \(video HTML\): .*\/([\w-]+)-video\.html$/, (m) => `Video ready: ${formatFigureLabel(m[1])}`],
        [/^Generated panel: ([\w-]+) /, (m) => `Panel ready: ${formatFigureLabel(m[1])}`],
        [/^pandoc(?: --output (\S+))?\s*$/, (m) => (
            outputKind(m[1] || '') === 'PDF' ? 'Typesetting PDF' : `Assembling ${outputKind(m[1] || '')}`
        )],
        [/^running (\w+) - (\d+)$/, (m) => `Typesetting PDF: ${m[1]} pass ${m[2]}`],
        [/^Injecting \d+ 4D figures into /, () => 'Embedding interactive figures'],
        [/^Successfully injected figures into /, () => 'Interactive figures embedded'],
    ];

    const OUTPUT_CREATED = /^Output created: _output\/(.+)$/;
    const PROBLEM = /^(ERROR|WARNING|WARN):?\s+(.*)$/;
    const FIGURES_FAILED = /^(\d+) of (\d+) figure\(s\) failed:$/;

    function stepText(line) {
        for (const [pattern, describe] of STEPS) {
            const match = line.match(pattern);
            if (match) return describe(match);
        }
        return null;
    }

    function cleanLines(rawLogText) {
        return stripAnsi(rawLogText).split(/\r?\n/).map((line) => line.trim());
    }

    // What the build is doing right now: decided by the last line that says so.
    function deriveBuildStatus(rawLogText, context = {}) {
        const lines = cleanLines(rawLogText);
        for (let i = lines.length - 1; i >= 0; i--) {
            const created = lines[i].match(OUTPUT_CREATED);
            if (created) {
                const ready = `${capitalize(outputKind(created[1]))} ready`;
                return { title: `Build Log — ${ready}`, statusLabel: ready, progressLabel: ready, color: DONE };
            }
            const step = stepText(lines[i]);
            if (step) {
                return { title: `Build Log — ${step}`, statusLabel: step, progressLabel: step, color: RUNNING, spinning: true };
            }
        }
        const label = buildModeLabel(context);
        return { title: `Build Log — ${label}`, statusLabel: label, progressLabel: label, color: RUNNING, spinning: true };
    }

    // The text of the build-log panel while a build runs: status, the latest
    // steps, and any warnings or errors the tools printed.
    function formatBuildLogDisplay(rawLogText, context = {}) {
        const steps = [];
        const problems = [];

        function add(list, text) {
            if (!list.includes(text)) list.push(text);
        }

        cleanLines(rawLogText).forEach((line) => {
            const created = line.match(OUTPUT_CREATED);
            if (created) return add(steps, `${capitalize(outputKind(created[1]))} ready`);
            const problem = line.match(PROBLEM);
            if (problem) return add(problems, `${problem[1] === 'ERROR' ? 'Error' : 'Warning'}: ${problem[2]}`);
            const failed = line.match(FIGURES_FAILED);
            if (failed) return add(problems, `Error: ${failed[1]} of ${failed[2]} figures failed`);
            const step = stepText(line);
            if (step) add(steps, step);
        });

        const output = [deriveBuildStatus(rawLogText, context).statusLabel, '', 'Recent progress'];
        const recent = steps.slice(-8);
        recent.forEach((line) => output.push(`- ${line}`));
        if (recent.length === 0) {
            output.push(`- ${buildStartMessage(context).replace(/\n+/g, ' ')}`);
        }
        if (problems.length > 0) {
            output.push('', 'Problems');
            problems.forEach((line) => output.push(`- ${line}`));
        }
        return output.join('\n');
    }

    const api = {
        stripAnsi,
        buildModeLabel,
        buildStartMessage,
        deriveBuildStatus,
        formatBuildLogDisplay,
    };
    if (typeof module === 'object' && module.exports) {
        module.exports = api;
    } else {
        root.FOURD = root.FOURD || {};
        root.FOURD.buildLog = api;
    }
})(typeof window !== 'undefined' ? window : globalThis);
