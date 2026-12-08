'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const AUTH_SOURCE = fs.readFileSync(
  path.join(__dirname, '..', '..', 'dashboard', 'static', 'js', 'auth.js'), 'utf8');

const ORIGIN = 'http://localhost:5006';

/** Load auth.js into a fake page. `respond(url, headers)` plays the server. */
function loadAuth({ storedKey = '', promptAnswers = [], respond } = {}) {
  const calls = [];
  const prompts = [];
  const storage = new Map(storedKey ? [['4dpapers_api_key', storedKey]] : []);
  const cookies = new Map();

  const window = {
    location: { href: ORIGIN + '/', origin: ORIGIN, protocol: 'http:' },
    fetch: async (input, init = {}) => {
      const headers = Object.fromEntries(new Headers(init.headers).entries());
      calls.push({ url: String(input), headers });
      return respond ? respond(String(input), headers) : { status: 200 };
    },
    prompt: (message) => {
      prompts.push(message);
      return promptAnswers.length ? promptAnswers.shift() : null;
    },
  };
  const document = {
    addEventListener: () => {},
    dispatchEvent: () => {},
    getElementById: () => null,
    get cookie() {
      return [...cookies].map(([name, value]) => `${name}=${value}`).join('; ');
    },
    set cookie(text) {
      const [pair, ...attributes] = text.split(';').map((part) => part.trim());
      const [name, value] = pair.split('=');
      if (attributes.includes('Max-Age=0')) cookies.delete(name);
      else cookies.set(name, value);
    },
  };
  const localStorage = {
    getItem: (key) => (storage.has(key) ? storage.get(key) : null),
    setItem: (key, value) => storage.set(key, String(value)),
    removeItem: (key) => storage.delete(key),
  };

  vm.runInNewContext(AUTH_SOURCE, { window, document, localStorage, Headers, Request, URL, CustomEvent });
  return { window, calls, prompts, storage, cookies };
}

test('same-origin requests carry the stored key and keep their own headers', async () => {
  const page = loadAuth({ storedKey: 'secret' });

  await page.window.fetch('/api/file', { method: 'POST', headers: { 'Content-Type': 'application/json' } });
  await page.window.fetch(ORIGIN + '/api/files');

  assert.deepEqual(page.calls.map((call) => call.headers), [
    { 'content-type': 'application/json', 'x-api-key': 'secret' },
    { 'x-api-key': 'secret' },
  ]);
});

test('the key is never sent to another origin', async () => {
  const page = loadAuth({ storedKey: 'secret' });

  await page.window.fetch('https://api.example.org/v1/chat', { headers: { Accept: 'application/json' } });

  assert.deepEqual(page.calls, [{ url: 'https://api.example.org/v1/chat', headers: { accept: 'application/json' } }]);
});

test('without a key no header is added', async () => {
  const page = loadAuth();
  await page.window.fetch('/api/files');
  assert.deepEqual(page.calls[0].headers, {});
});

test('a stored key is mirrored into the cookie that iframes and downloads rely on', () => {
  const page = loadAuth({ storedKey: 'secret' });
  assert.equal(page.cookies.get('fourd_api_key'), 'secret');
});

test('a 401 asks for the key once, saves it, and retries the request with it', async () => {
  const page = loadAuth({
    promptAnswers: ['  entered-key  '],
    respond: (url, headers) => ({ status: headers['x-api-key'] === 'entered-key' ? 200 : 401 }),
  });

  const response = await page.window.fetch('/api/files');

  assert.equal(response.status, 200);
  assert.equal(page.prompts.length, 1);
  assert.deepEqual(page.calls.map((call) => call.headers['x-api-key']), [undefined, 'entered-key']);
  assert.equal(page.storage.get('4dpapers_api_key'), 'entered-key');
  assert.equal(page.cookies.get('fourd_api_key'), 'entered-key');
});

test('a key the server still rejects is not asked for in a loop', async () => {
  const page = loadAuth({
    storedKey: 'stale',
    promptAnswers: ['also-wrong', 'never-used'],
    respond: () => ({ status: 401 }),
  });

  const response = await page.window.fetch('/api/files');

  assert.equal(response.status, 401);
  assert.equal(page.prompts.length, 1);
  assert.equal(page.calls.length, 2);
});

test('dismissing the prompt returns the 401 without retrying', async () => {
  const page = loadAuth({ promptAnswers: [null], respond: () => ({ status: 401 }) });

  const response = await page.window.fetch('/api/files');

  assert.equal(response.status, 401);
  assert.equal(page.calls.length, 1);
});

test('clearing the key removes it from storage and from the cookie', () => {
  const page = loadAuth({ storedKey: 'secret' });
  page.window.FOURD_AUTH.clearApiKey();
  assert.equal(page.storage.has('4dpapers_api_key'), false);
  assert.equal(page.cookies.has('fourd_api_key'), false);
  assert.equal(page.window.FOURD_AUTH.getApiKey(), '');
});
