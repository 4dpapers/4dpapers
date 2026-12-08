'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');

const { escapeHtml, errorDocument, sourceDocument } = require('../../dashboard/static/js/preview-message.js');

const PAYLOAD = '<img src=x onerror="alert(1)"><script>alert(2)</script>';

test('escapeHtml neutralises every character that can open markup or an attribute', () => {
  assert.equal(escapeHtml(`<a href="x" title='y'>&</a>`),
    '&lt;a href=&quot;x&quot; title=&#39;y&#39;&gt;&amp;&lt;/a&gt;');
  assert.equal(escapeHtml(null), '');
  assert.equal(escapeHtml(undefined), '');
  assert.equal(escapeHtml(42), '42');
});

test('an error document carries the server text only as text', () => {
  const html = errorDocument(PAYLOAD, PAYLOAD, PAYLOAD);
  assert.equal(html.split(escapeHtml(PAYLOAD)).length - 1, 3);
  assert.ok(!html.includes('<img'));
  assert.ok(!html.includes('<script'));
});

test('an error document without a message or note still reads sensibly', () => {
  const html = errorDocument('Export Failed', undefined);
  assert.ok(html.includes('<h2 style="margin-top:0;">Export Failed</h2>'));
  assert.ok(html.includes('Unknown error'));
  assert.equal(html.split('<p').length - 1, 1);
});

test('the source fallback escapes the file and the title taken from its front matter', () => {
  const source = `---\ntitle: "A <b>bold</b> title"\n---\n\n${PAYLOAD}\n`;
  const html = sourceDocument(source, 'Quarto <not> installed');
  assert.ok(html.includes('<h1>A &lt;b&gt;bold&lt;/b&gt; title</h1>'));
  assert.ok(html.includes(escapeHtml(PAYLOAD)));
  assert.ok(html.includes('Quarto &lt;not&gt; installed'));
  assert.ok(!html.includes('<img'));
  assert.ok(!html.includes('<script'));
  assert.ok(!html.includes('<b>'));
});

test('the source fallback titles a file without front matter "Untitled"', () => {
  assert.ok(sourceDocument('just text', '').includes('<h1>Untitled</h1>'));
});
