'use strict';

// The .log files in fixtures/ are logs of real builds of a two-figure paper,
// captured from GET /api/compile/status, with machine paths shortened and the
// repeated interpreter-shutdown traceback kept once.

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const buildLog = require('../../dashboard/static/js/build-log.js');

const fixture = (name) => fs.readFileSync(path.join(__dirname, 'fixtures', name + '.log'), 'utf8');
const progress = (text) => text.split('\n').filter((line) => line.startsWith('- '));

test('a finished interactive build reports the preview as ready', () => {
  const status = buildLog.deriveBuildStatus(fixture('interactive'), { action: 'compile', viewMode: 'interactive' });
  assert.deepEqual(status, {
    title: 'Build Log — Interactive preview ready',
    statusLabel: 'Interactive preview ready',
    progressLabel: 'Interactive preview ready',
    color: '#22c55e',
  });
});

test('each kind of output is named for what it is', () => {
  const label = (name) => buildLog.deriveBuildStatus(fixture(name)).statusLabel;
  assert.equal(label('paperview'), 'Paper preview ready');
  assert.equal(label('html-export'), 'Standalone HTML ready');
  assert.equal(label('pdf-export'), 'PDF ready');
});

test('the status follows the build line by line', () => {
  const lines = fixture('interactive').split('\n');
  const statusAfter = (needle) => {
    const upTo = lines.findIndex((line) => line.includes(needle));
    assert.notEqual(upTo, -1, needle);
    return buildLog.deriveBuildStatus(lines.slice(0, upTo + 1).join('\n'));
  };

  assert.equal(statusAfter('Scanning 2 .qmd').statusLabel, 'Scanning manuscript figures');
  assert.equal(statusAfter('fig-slab: generating').statusLabel, 'Building figure: fig slab');
  assert.equal(statusAfter('fig-slab: embedded').statusLabel, 'Embedding 8 timesteps: fig slab');
  assert.equal(statusAfter('figures/fig-slab.html').statusLabel, 'Figure ready: fig slab');
  assert.equal(statusAfter('figures/fig-slab.png').statusLabel, 'Print figure ready: fig slab');
  assert.equal(statusAfter('Generated panel: pan').statusLabel, 'Panel ready: pan');
  // The traceback pyvista prints at interpreter shutdown says nothing about progress.
  assert.equal(statusAfter('AttributeError').statusLabel, 'Panel ready: pan');
  assert.equal(statusAfter('pandoc').statusLabel, 'Assembling interactive preview');

  const running = statusAfter('pandoc');
  assert.equal(running.spinning, true);
  assert.equal(running.color, '#3b82f6');
});

test('a PDF export is followed through its LaTeX passes', () => {
  const lines = fixture('pdf-export').split('\n');
  const upTo = (needle) => lines.slice(0, lines.findIndex((line) => line.includes(needle)) + 1).join('\n');

  assert.equal(buildLog.deriveBuildStatus(upTo('pandoc --output main.tex')).statusLabel, 'Typesetting PDF');
  assert.equal(buildLog.deriveBuildStatus(upTo('running lualatex - 2')).statusLabel, 'Typesetting PDF: lualatex pass 2');
});

test('an HTML export shows the figures being embedded', () => {
  const text = buildLog.formatBuildLogDisplay(fixture('html-export'), { action: 'export', format: 'html-export' });
  assert.deepEqual(progress(text), [
    '- Scanning manuscript figures',
    '- Reusing figure: fig slab',
    '- Reusing figure: pan',
    '- Assembling standalone HTML',
    '- Embedding interactive figures',
    '- Interactive figures embedded',
    '- Standalone HTML ready',
  ]);
});

test('the panel text keeps the latest eight steps and drops Quarto option dumps', () => {
  const text = buildLog.formatBuildLogDisplay(fixture('interactive'), { action: 'compile', viewMode: 'interactive' });
  assert.equal(text.split('\n')[0], 'Interactive preview ready');
  assert.deepEqual(progress(text), [
    '- Figure ready: pan a',
    '- Print figure ready: pan a',
    '- Embedding 8 timesteps: pan b',
    '- Figure ready: pan b',
    '- Print figure ready: pan b',
    '- Panel ready: pan',
    '- Assembling interactive preview',
    '- Interactive preview ready',
  ]);
  assert.ok(!text.includes('html-math-method'));
  assert.ok(!text.includes('Traceback'));
  assert.ok(!text.includes('Problems'));
});

test('a failed build surfaces the error Quarto printed, without colour codes', () => {
  const raw = fixture('compile-failed');
  assert.ok(raw.includes('\u001b['), 'the fixture should still carry ANSI colour codes');

  const text = buildLog.formatBuildLogDisplay(raw, { action: 'compile', viewMode: 'interactive' });
  assert.ok(text.includes(
    'Problems\n- Error: YAMLException: unexpected end of the stream within a double quoted scalar (4:1)'));
  assert.ok(!text.includes('\u001b'));
  // Nothing was built, so the status is still the generic one for this kind of build.
  assert.equal(buildLog.deriveBuildStatus(raw, { action: 'compile', viewMode: 'interactive' }).statusLabel,
    'Interactive Preview');
});

test('figure failures reported by the pre-render hook are listed as problems', () => {
  const log = [
    'Scanning 1 .qmd file(s) in /workspace',
    'fig-a: generating …',
    'ERROR: fig-a: source data/missing.vtu does not exist',
    'WARNING: could not load /workspace/_4dpaper_styles.yml: bad indent — ignoring styles.',
    '',
    '1 of 1 figure(s) failed:',
    '  - fig-a: source data/missing.vtu does not exist',
  ].join('\n');

  const text = buildLog.formatBuildLogDisplay(log);
  assert.deepEqual(text.split('\n').slice(text.split('\n').indexOf('Problems')), [
    'Problems',
    '- Error: fig-a: source data/missing.vtu does not exist',
    '- Warning: could not load /workspace/_4dpaper_styles.yml: bad indent — ignoring styles.',
    '- Error: 1 of 1 figures failed',
  ]);
});

test('an empty log shows what the build is about to do', () => {
  for (const [context, label, fragment] of [
    [{ action: 'compile', viewMode: 'interactive' }, 'Interactive Preview', 'Preparing interactive preview.'],
    [{ action: 'compile', viewMode: 'pdf' }, 'Paper Preview', 'Preparing paper preview.'],
    [{ action: 'export', format: 'pdf' }, 'PDF Export', 'Preparing PDF export.'],
    [{ action: 'export', format: 'html-export' }, 'HTML Export', 'Preparing standalone HTML export.'],
  ]) {
    const text = buildLog.formatBuildLogDisplay('', context);
    assert.equal(text.split('\n')[0], label);
    assert.ok(text.includes(fragment), text);
    assert.equal(buildLog.deriveBuildStatus(undefined, context).spinning, true);
  }
});

test('repeated lines are summarised once, and Windows line endings are accepted', () => {
  const log = 'fig-a: up to date — skipping.\r\nfig-a: up to date — skipping.\r\nOutput created: _output/main.html\r\n';
  assert.deepEqual(progress(buildLog.formatBuildLogDisplay(log)), [
    '- Reusing figure: fig a',
    '- Interactive preview ready',
  ]);
});
