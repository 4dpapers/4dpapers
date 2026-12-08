/* Editor snippet completions (Tab / Ctrl-Space in the CodeMirror editor). */
(function () {
    'use strict';

    const SNIPPETS = [
        // 4Dpapers shortcodes
        { trigger: '4d-image',      label: '4d-image',      text: '{{< 4d-image src="data/" field="Vm" id="fig-" >}}',                          desc: '4D interactive figure' },
        { trigger: '4d-timeseries', label: '4d-timeseries', text: '{{< 4d-timeseries src="data/" fields="Vm" id="ts-" >}}',                     desc: '4D timeseries panel' },
        { trigger: '4d-panel',      label: '4d-panel',      text: '{{< 4d-panel id="panel-" >}}',                                               desc: '4D panel layout' },
        { trigger: 'include',       label: 'include',       text: '{{< include sections/ >}}',                                                   desc: 'Include a QMD file' },
        // Quarto callouts
        { trigger: 'callout-note',  label: 'callout-note',  text: '::: {.callout-note}\n## Note\n\n\n:::',                                       desc: 'Note callout block' },
        { trigger: 'callout-warn',  label: 'callout-warning', text: '::: {.callout-warning}\n## Warning\n\n\n:::',                               desc: 'Warning callout block' },
        { trigger: 'callout-tip',   label: 'callout-tip',   text: '::: {.callout-tip}\n## Tip\n\n\n:::',                                         desc: 'Tip callout block' },
        // Code blocks
        { trigger: '```python',     label: '```python',     text: '```{python}\n\n```',                                                          desc: 'Python code chunk' },
        { trigger: '```r',          label: '```r',          text: '```{r}\n\n```',                                                               desc: 'R code chunk' },
        // Cross-references
        { trigger: '@fig-',         label: '@fig-',         text: '@fig-',                                                                       desc: 'Figure cross-reference' },
        { trigger: '@sec-',         label: '@sec-',         text: '@sec-',                                                                       desc: 'Section cross-reference' },
        { trigger: '@tbl-',         label: '@tbl-',         text: '@tbl-',                                                                       desc: 'Table cross-reference' },
        { trigger: '[@',            label: '[@ref]',        text: '[@]',                                                                         desc: 'Citation' },
        // Headings
        { trigger: '# ',            label: '# H1',          text: '# ',                                                                         desc: 'Heading 1' },
        { trigger: '## ',           label: '## H2',         text: '## ',                                                                         desc: 'Heading 2' },
        { trigger: '### ',          label: '### H3',        text: '### ',                                                                         desc: 'Heading 3' },
        // YAML front matter
        { trigger: '---',           label: 'Front matter',  text: '---\ntitle: ""\nauthor:\n  - name: ""\ndate: today\nformat:\n  html:\n    toc: true\n---\n', desc: 'YAML front matter' },
        // Math
        { trigger: '$$',            label: '$$',            text: '$$\n\n$$',                                                                    desc: 'Display math block' },
    ];

    function getSnippetHints(cm) {
        const cur = cm.getCursor();
        const line = cm.getLine(cur.line);
        const textBefore = line.slice(0, cur.ch);

        // Find longest matching trigger suffix
        let match = null;
        let matchFrom = cur.ch;
        for (const s of SNIPPETS) {
            if (textBefore.endsWith(s.trigger)) {
                if (!match || s.trigger.length > match.trigger.length) {
                    match = s;
                    matchFrom = cur.ch - s.trigger.length;
                }
            }
        }

        // Also do prefix match for partial typing
        const word = textBefore.match(/[\w{<@#$`-]+$/)?.[0] || '';
        const prefixMatches = word.length >= 2
            ? SNIPPETS.filter(s => s.trigger.startsWith(word) || s.label.startsWith(word))
            : [];

        const candidates = match
            ? [match, ...prefixMatches.filter(s => s !== match)]
            : prefixMatches;

        if (!candidates.length) return null;

        const from = match ? { line: cur.line, ch: matchFrom } : { line: cur.line, ch: cur.ch - word.length };

        return {
            list: candidates.map(s => ({
                text: s.text,
                displayText: s.label,
                hint(cm, data, completion) {
                    const from = data.from;
                    const to = cm.getCursor();
                    cm.replaceRange(completion.text, from, to);
                    // Move cursor to first placeholder (empty quotes or end of first line)
                    const inserted = completion.text;
                    const firstEmpty = inserted.indexOf('""');
                    if (firstEmpty !== -1) {
                        const newPos = { line: from.line, ch: from.ch + firstEmpty + 1 };
                        cm.setCursor(newPos);
                    }
                },
                render(el) {
                    const label = document.createElement('span');
                    label.textContent = s.label;
                    label.style.fontFamily = 'JetBrains Mono, monospace';
                    label.style.fontSize = '12px';
                    el.appendChild(label);
                    if (s.desc) {
                        const desc = document.createElement('span');
                        desc.textContent = '  ' + s.desc;
                        desc.style.color = '#6B7280';
                        desc.style.fontSize = '11px';
                        el.appendChild(desc);
                    }
                }
            })),
            from,
            to: cur,
        };
    }

    window.FOURD.snippets = { getSnippetHints };
})();
