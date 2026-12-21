'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const RELAY_SOURCE = fs.readFileSync(
  path.join(__dirname, '..', '..', '_extensions', '4dpaper', 'assets', 'relay.js'),
  'utf8'
);

const ORIGIN = 'http://localhost:5006';
const CAMERA = {
  position: [1, 2, 3],
  focal_point: [0, 0, 0],
  view_up: [0, 0, 1],
  parallel_scale: 0.5,
  parallel_projection: 1,
};

// Messages cross from the vm realm the relay runs in; a JSON round trip
// (close to what structured clone does) gives them this realm's prototypes.
const clone = (value) => JSON.parse(JSON.stringify(value));

function makeFrame(attrs) {
  const received = [];
  return {
    attrs,
    received,
    contentWindow: { postMessage: (message, origin) => received.push({ message: clone(message), origin }) },
    getAttribute: (name) => (name in attrs ? attrs[name] : null),
    setAttribute: (name, value) => { attrs[name] = value; },
  };
}

function makeToolbar(attrs, buttons) {
  return {
    getAttribute: (name) => (name in attrs ? attrs[name] : null),
    querySelector: (selector) => buttons[selector] || null,
  };
}

function makeButton() {
  const listeners = {};
  return {
    textContent: '',
    addEventListener: (type, fn) => { listeners[type] = fn; },
    click: () => listeners.click(),
  };
}

/** Load relay.js into a fake page and return handles to drive it. */
function loadRelay(options = {}) {
  const frames = options.frames || [];
  const toolbars = options.toolbars || [];
  const requests = [];
  const upward = [];
  const listeners = {};
  const respond = options.respond || (() => ({ ok: true, json: async () => ({}) }));

  const parent = options.framed === false ? null : {
    postMessage: (message, origin) => upward.push({ message: clone(message), origin }),
  };
  const window = {
    location: {
      pathname: options.pathname || '/output/main.html',
      origin: options.origin || ORIGIN,
      href: (options.origin === 'null' ? 'file://' : ORIGIN) + (options.pathname || '/output/main.html'),
    },
    addEventListener: (type, fn) => { listeners[type] = fn; },
    fetch: (url, init) => {
      requests.push({ url, method: init.method, body: init.body ? JSON.parse(init.body) : undefined });
      try {
        return Promise.resolve(respond(url, init));
      } catch (error) {
        return Promise.reject(error);
      }
    },
    setInterval: () => 1,
    clearInterval: () => {},
  };
  window.parent = parent || window;
  if (options.stateBackend) window.FOURD_STATE_BACKEND = true;

  // Elements the relay creates itself (the camera overlay). An iframe among
  // them is found by later frame lookups, as it would be in a real document.
  const created = [];
  function createElement(tag) {
    const attrs = {};
    const element = {
      tag,
      style: {},
      children: [],
      textContent: '',
      src: '',
      getAttribute: (name) => (name in attrs ? attrs[name] : null),
      setAttribute: (name, value) => { attrs[name] = value; },
      appendChild: (child) => { element.children.push(child); },
      addEventListener: () => {},
    };
    if (tag === 'iframe') {
      element.received = [];
      element.contentWindow = {
        postMessage: (message, origin) => element.received.push({ message: clone(message), origin }),
      };
    }
    created.push(element);
    return element;
  }

  const document = {
    readyState: 'complete',
    body: { appendChild: () => {} },
    createElement,
    addEventListener: (type, fn) => { listeners['document:' + type] = fn; },
    querySelectorAll: (selector) => {
      if (selector === 'iframe[data-fourd-fig]') {
        return frames.concat(created.filter((e) => e.tag === 'iframe' && e.getAttribute('data-fourd-fig') !== null));
      }
      if (selector === '[data-fourd-panel]') return toolbars;
      throw new Error('unexpected selector ' + selector);
    },
  };

  vm.runInNewContext(RELAY_SOURCE, { window, document, URL });

  return {
    requests,
    upward,
    created,
    post: (source, data, origin = ORIGIN) => listeners.message({ data, source, origin }),
    // Click an element carrying the given attributes, as event delegation sees it.
    click: (attrs) => listeners['document:click']({
      target: { closest: () => ({ getAttribute: (name) => (name in attrs ? attrs[name] : null) }) },
    }),
    settle: () => new Promise((resolve) => setImmediate(resolve)),
  };
}

test('a camera message from a figure frame is saved to /camera/<id>', async () => {
  const frame = makeFrame({ 'data-fourd-fig': 'fig-a' });
  const page = loadRelay({ frames: [frame] });

  page.post(frame.contentWindow, { type: '4dpaper-camera', fig_id: 'fig-a', camera: CAMERA });
  await page.settle();

  assert.deepEqual(page.requests, [{ url: '/camera/fig-a', method: 'POST', body: CAMERA }]);
});

test('only whitelisted camera keys reach the backend', async () => {
  const frame = makeFrame({ 'data-fourd-fig': 'fig-a' });
  const page = loadRelay({ frames: [frame] });

  page.post(frame.contentWindow, {
    type: '4dpaper-camera',
    fig_id: 'fig-a',
    camera: { ...CAMERA, path: 'main.qmd', content: 'pwned', __proto__: { evil: 1 } },
  });
  await page.settle();

  assert.deepEqual(Object.keys(page.requests[0].body).sort(), [
    'focal_point', 'parallel_projection', 'parallel_scale', 'position', 'view_up',
  ]);
});

test('a message whose source is not one of the page figure frames is ignored', async () => {
  const frame = makeFrame({ 'data-fourd-fig': 'fig-a' });
  const page = loadRelay({ frames: [frame] });
  const foreign = { postMessage: () => { throw new Error('must not reply to a foreign window'); } };

  page.post(foreign, { type: '4dpaper-camera', fig_id: 'fig-a', camera: CAMERA }, 'https://evil.example');
  page.post(foreign, { type: '4dpaper-field-update', fig_id: 'fig-a', data: { field: 'U' } }, ORIGIN);
  page.post(foreign, { type: '4dpaper-lock-toggle', fig_id: 'fig-a', locked: true }, ORIGIN);
  page.post(foreign, { type: '4dpaper-lock-query', fig_id: 'fig-a' }, ORIGIN);
  page.post(null, { type: '4dpaper-camera', fig_id: 'fig-a', camera: CAMERA }, ORIGIN);
  await page.settle();

  assert.deepEqual(page.requests, []);
  assert.deepEqual(frame.received, []);
});

test('a fig_id that is not a plain identifier never becomes a URL', async () => {
  const frame = makeFrame({ 'data-fourd-fig': 'fig-a' });
  const page = loadRelay({ frames: [frame] });
  const badIds = ['../api/file', 'a/b', 'a?b', '', 'a b', '%2e%2e', null, 7, { toString: () => 'x' }];

  for (const figId of badIds) {
    page.post(frame.contentWindow, { type: '4dpaper-camera', fig_id: figId, camera: CAMERA });
    page.post(frame.contentWindow, { type: '4dpaper-field-update', fig_id: figId, data: { field: 'U' } });
    page.post(frame.contentWindow, { type: '4dpaper-lock-toggle', fig_id: figId, locked: true });
    page.post(frame.contentWindow, { type: '4dpaper-lock-query', fig_id: figId });
  }
  await page.settle();

  assert.deepEqual(page.requests, []);
});

test('the reported attack (field-update aimed at /api/file) issues no request', async () => {
  const frame = makeFrame({ 'data-fourd-fig': 'fig-a' });
  const page = loadRelay({ frames: [frame] });
  const attack = {
    type: '4dpaper-field-update',
    fig_id: '../api/file',
    data: { path: 'main.qmd', content: 'overwritten' },
  };

  page.post({ postMessage: () => {} }, attack, 'https://evil.example');
  page.post(frame.contentWindow, attack);
  await page.settle();

  assert.deepEqual(page.requests, []);
});

test('a field update is saved with only the field and time keys', async () => {
  const frame = makeFrame({ 'data-fourd-fig': 'fig-a' });
  const page = loadRelay({ frames: [frame] });

  page.post(frame.contentWindow, {
    type: '4dpaper-field-update',
    fig_id: 'fig-a',
    data: { field: 'Vm', time: 3, path: 'main.qmd', content: 'x' },
  });
  await page.settle();

  assert.deepEqual(page.requests, [{ url: '/field/fig-a', method: 'POST', body: { field: 'Vm', time: '3' } }]);
  assert.deepEqual(frame.received, [{
    message: { type: '4dpaper-field-ack', fig_id: 'fig-a', status: 'ok' },
    origin: ORIGIN,
  }]);
});

test('a field update with nothing usable in it is dropped', async () => {
  const frame = makeFrame({ 'data-fourd-fig': 'fig-a' });
  const page = loadRelay({ frames: [frame] });

  page.post(frame.contentWindow, { type: '4dpaper-field-update', fig_id: 'fig-a', data: { path: 'x' } });
  page.post(frame.contentWindow, { type: '4dpaper-field-update', fig_id: 'fig-a', data: { time: '../../x' } });
  page.post(frame.contentWindow, { type: '4dpaper-field-update', fig_id: 'fig-a' });
  await page.settle();

  assert.deepEqual(page.requests, []);
});

test('a camera with a malformed vector is dropped', async () => {
  const frame = makeFrame({ 'data-fourd-fig': 'fig-a' });
  const page = loadRelay({ frames: [frame] });

  page.post(frame.contentWindow, { type: '4dpaper-camera', fig_id: 'fig-a', camera: { ...CAMERA, position: [1, 2] } });
  page.post(frame.contentWindow, { type: '4dpaper-camera', fig_id: 'fig-a', camera: { ...CAMERA, view_up: [0, 'x', 1] } });
  page.post(frame.contentWindow, { type: '4dpaper-camera', fig_id: 'fig-a' });
  await page.settle();

  assert.deepEqual(page.requests, []);
});

test('the camera ack reports ok only after the backend accepted the save', async () => {
  const frame = makeFrame({ 'data-fourd-fig': 'fig-a' });
  const page = loadRelay({ frames: [frame] });

  page.post(frame.contentWindow, { type: '4dpaper-camera', fig_id: 'fig-a', camera: CAMERA });
  assert.deepEqual(frame.received, [], 'no ack before the request settles');
  await page.settle();

  assert.deepEqual(frame.received, [{
    message: { type: '4dpaper-camera-ack', fig_id: 'fig-a', status: 'ok' },
    origin: ORIGIN,
  }]);
});

for (const [label, respond] of [
  ['a 401', () => ({ ok: false, status: 401 })],
  ['a 500', () => ({ ok: false, status: 500 })],
  ['a network failure', () => { throw new Error('offline'); }],
]) {
  test(`the camera ack reports error after ${label}`, async () => {
    const frame = makeFrame({ 'data-fourd-fig': 'fig-a' });
    const page = loadRelay({ frames: [frame], respond });

    page.post(frame.contentWindow, { type: '4dpaper-camera', fig_id: 'fig-a', camera: CAMERA });
    await page.settle();

    assert.equal(frame.received.length, 1);
    assert.equal(frame.received[0].message.type, '4dpaper-camera-ack');
    assert.equal(frame.received[0].message.status, 'error');
    assert.deepEqual(page.upward, [], 'a failed save must not tell the dashboard state changed');
  });
}

test('a saved camera is announced to the dashboard hosting the paper', async () => {
  const frame = makeFrame({ 'data-fourd-fig': 'fig-a' });
  const page = loadRelay({ frames: [frame] });

  page.post(frame.contentWindow, { type: '4dpaper-camera', fig_id: 'fig-a', camera: CAMERA });
  await page.settle();

  assert.deepEqual(page.upward, [{
    message: { type: '4dpaper-state-saved', kind: 'camera', fig_id: 'fig-a' },
    origin: ORIGIN,
  }]);
});

test('a paper opened on its own has no dashboard to notify', async () => {
  const frame = makeFrame({ 'data-fourd-fig': 'fig-a' });
  const page = loadRelay({ frames: [frame], framed: false });

  page.post(frame.contentWindow, { type: '4dpaper-camera', fig_id: 'fig-a', camera: CAMERA });
  await page.settle();

  assert.equal(page.requests.length, 1);
  assert.deepEqual(page.upward, []);
});

test('a sync panel saves under the panel id and mirrors the camera to its other frames', async () => {
  const first = makeFrame({ 'data-fourd-fig': 'sub-1', 'data-panel': 'panel-x' });
  const second = makeFrame({ 'data-fourd-fig': 'sub-2', 'data-panel': 'panel-x' });
  const outsider = makeFrame({ 'data-fourd-fig': 'fig-a' });
  const page = loadRelay({ frames: [first, second, outsider] });

  page.post(first.contentWindow, { type: '4dpaper-camera', fig_id: 'sub-1', camera: CAMERA });
  await page.settle();

  assert.equal(page.requests[0].url, '/camera/panel-x');
  assert.deepEqual(second.received.map((r) => r.message.type), ['4dpaper-camera-apply', '4dpaper-camera-ack']);
  assert.deepEqual(second.received[0].message.camera, CAMERA);
  assert.deepEqual(first.received.map((r) => r.message), [
    { type: '4dpaper-camera-ack', fig_id: '*', status: 'ok' },
  ]);
  assert.deepEqual(outsider.received, []);
});

test('lock query answers with the stored state', async () => {
  const frame = makeFrame({ 'data-fourd-fig': 'fig-a' });
  const page = loadRelay({ frames: [frame], respond: () => ({ ok: true, json: async () => ({ locked: true }) }) });

  page.post(frame.contentWindow, { type: '4dpaper-lock-query', fig_id: 'fig-a' });
  await page.settle();

  assert.deepEqual(page.requests, [{ url: '/camera-lock/fig-a', method: 'GET', body: undefined }]);
  assert.deepEqual(frame.received[0].message, { type: '4dpaper-lock-state', fig_id: 'fig-a', locked: true, persist: true });
});

test('lock query falls back to unlocked when the backend refuses', async () => {
  const frame = makeFrame({ 'data-fourd-fig': 'fig-a' });
  const page = loadRelay({ frames: [frame], respond: () => ({ ok: false, status: 401 }) });

  page.post(frame.contentWindow, { type: '4dpaper-lock-query', fig_id: 'fig-a' });
  await page.settle();

  assert.deepEqual(frame.received[0].message, { type: '4dpaper-lock-state', fig_id: 'fig-a', locked: false, persist: true });
});

test('lock toggle posts a boolean and its ack reflects the result', async () => {
  const frame = makeFrame({ 'data-fourd-fig': 'fig-a' });
  let ok = true;
  const page = loadRelay({ frames: [frame], respond: () => ({ ok }) });

  page.post(frame.contentWindow, { type: '4dpaper-lock-toggle', fig_id: 'fig-a', locked: 'yes', extra: 1 });
  await page.settle();
  ok = false;
  page.post(frame.contentWindow, { type: '4dpaper-lock-toggle', fig_id: 'fig-a', locked: false });
  await page.settle();

  assert.deepEqual(page.requests[0], { url: '/camera-lock/fig-a', method: 'POST', body: { locked: true } });
  assert.deepEqual(frame.received.map((r) => r.message.status), ['ok', 'error']);
});

test('an exported standalone page never calls the backend but still syncs and acks', async () => {
  const first = makeFrame({ 'data-fourd-fig': 'sub-1', 'data-panel': 'panel-x' });
  const second = makeFrame({ 'data-fourd-fig': 'sub-2', 'data-panel': 'panel-x' });
  const page = loadRelay({ frames: [first, second], pathname: '/Users/me/paper-standalone.html', origin: 'null' });

  page.post(first.contentWindow, { type: '4dpaper-camera', fig_id: 'sub-1', camera: CAMERA }, 'null');
  page.post(first.contentWindow, { type: '4dpaper-lock-query', fig_id: 'sub-1' }, 'null');
  await page.settle();

  assert.deepEqual(page.requests, []);
  assert.deepEqual(page.upward, []);
  assert.deepEqual(second.received.map((r) => r.message.type), ['4dpaper-camera-apply', '4dpaper-camera-ack']);
  // An opaque file:// origin cannot be named as a postMessage target.
  assert.equal(second.received[0].origin, '*');
  assert.deepEqual(first.received.map((r) => r.message.type).sort(), ['4dpaper-camera-ack', '4dpaper-lock-state']);
});

test('a served page outside output/ saves only when it declares a state backend', async () => {
  const frame = makeFrame({ 'data-fourd-fig': 'fig-a' });
  const undeclared = loadRelay({ frames: [frame], pathname: '/quick.html' });
  undeclared.post(frame.contentWindow, { type: '4dpaper-camera', fig_id: 'fig-a', camera: CAMERA });
  await undeclared.settle();
  assert.deepEqual(undeclared.requests, []);

  const declared = loadRelay({ frames: [frame], pathname: '/quick.html', stateBackend: true });
  declared.post(frame.contentWindow, { type: '4dpaper-camera', fig_id: 'fig-a', camera: CAMERA });
  declared.post(frame.contentWindow, { type: '4dpaper-field-update', fig_id: 'fig-a', data: { field: 'U', time: 3 } });
  await declared.settle();
  assert.deepEqual(declared.requests, [
    { url: '/camera/fig-a', method: 'POST', body: CAMERA },
    { url: '/field/fig-a', method: 'POST', body: { field: 'U', time: '3' } },
  ]);
});

test('replies to frames of a served page name the page origin, never the wildcard', async () => {
  const first = makeFrame({ 'data-fourd-fig': 'sub-1', 'data-panel': 'panel-x' });
  const second = makeFrame({ 'data-fourd-fig': 'sub-2', 'data-panel': 'panel-x' });
  const page = loadRelay({ frames: [first, second] });

  page.post(first.contentWindow, { type: '4dpaper-camera', fig_id: 'sub-1', camera: CAMERA });
  page.post(first.contentWindow, { type: '4dpaper-lock-query', fig_id: 'sub-1' });
  page.post(first.contentWindow, { type: '4dpaper-lock-toggle', fig_id: 'sub-1', locked: true });
  page.post(first.contentWindow, { type: '4dpaper-field-update', fig_id: 'sub-1', data: { field: 'U' } });
  await page.settle();

  const origins = [...first.received, ...second.received].map((r) => r.origin);
  assert.ok(origins.length >= 5);
  assert.deepEqual([...new Set(origins)], [ORIGIN]);
});

test('the panel toolbar lock button locks every frame of its panel and saves the state', async () => {
  const first = makeFrame({ 'data-fourd-fig': 'sub-1', 'data-panel': 'panel-x' });
  const second = makeFrame({ 'data-fourd-fig': 'sub-2', 'data-panel': 'panel-x' });
  const lock = makeButton();
  const toolbar = makeToolbar({ 'data-fourd-panel': 'panel-x' }, { '.plb-lock': lock });
  const page = loadRelay({ frames: [first, second], toolbars: [toolbar] });
  await page.settle();
  first.received.length = 0;
  second.received.length = 0;
  page.requests.length = 0;

  lock.click();
  await page.settle();

  assert.deepEqual(page.requests, [{ url: '/camera-lock/panel-x', method: 'POST', body: { locked: true } }]);
  for (const frame of [first, second]) {
    assert.deepEqual(frame.received.map((r) => r.message), [{ type: '4dpaper-lock-all', locked: true }]);
  }
});

test('the panel toolbar reverts the lock when the backend rejects it', async () => {
  const frame = makeFrame({ 'data-fourd-fig': 'sub-1', 'data-panel': 'panel-x' });
  const lock = makeButton();
  const toolbar = makeToolbar({ 'data-fourd-panel': 'panel-x' }, { '.plb-lock': lock });
  const page = loadRelay({
    frames: [frame],
    toolbars: [toolbar],
    respond: (url, init) => (init.method === 'POST' ? { ok: false } : { ok: true, json: async () => ({}) }),
  });
  await page.settle();
  frame.received.length = 0;

  lock.click();
  await page.settle();

  assert.deepEqual(frame.received.map((r) => r.message.locked), [true, false]);
});

test('the panel toolbar play button steps every frame of a multi-timestep panel', async () => {
  const frame = makeFrame({ 'data-fourd-fig': 'sub-1', 'data-panel': 'panel-x' });
  const play = makeButton();
  const toolbar = makeToolbar(
    { 'data-fourd-panel': 'panel-x', 'data-frame-count': '3' },
    { '.plb-play': play }
  );
  const page = loadRelay({ frames: [frame], toolbars: [toolbar] });
  await page.settle();
  frame.received.length = 0;

  page.post(frame.contentWindow, { type: '4dpaper-time', fig_id: 'sub-1', idx: 2, playing: false });
  play.click();

  assert.deepEqual(frame.received.map((r) => r.message), [
    { type: '4dpaper-time-apply', fig_id: 'panel-x', idx: 2, source_idx: 2, playing: false },
  ]);
});

test('a Camera View button opens the figure preview, whose camera is then saved', async () => {
  const page = loadRelay();

  page.click({
    'data-fourd-camera-preview': 'vid-a',
    'data-fourd-preview-src': '/state/figures/vid-a-preview.html?v=abc',
  });
  const [overlayFrame] = page.created.filter((e) => e.tag === 'iframe');
  assert.equal(overlayFrame.src, '/state/figures/vid-a-preview.html?v=abc');

  page.post(overlayFrame.contentWindow, { type: '4dpaper-camera', fig_id: 'vid-a', camera: CAMERA });
  await page.settle();

  assert.deepEqual(page.requests, [{ url: '/camera/vid-a', method: 'POST', body: CAMERA }]);
  assert.deepEqual(overlayFrame.received.map((r) => r.message), [
    { type: '4dpaper-camera-ack', fig_id: 'vid-a', status: 'ok' },
  ]);
});

test('a Camera View button cannot load a page from another origin or for a bad id', () => {
  const page = loadRelay();

  page.click({ 'data-fourd-camera-preview': 'vid-a', 'data-fourd-preview-src': 'https://evil.example/x.html' });
  page.click({ 'data-fourd-camera-preview': '../x', 'data-fourd-preview-src': '/state/figures/x-preview.html' });

  assert.deepEqual(page.created.filter((e) => e.tag === 'iframe'), []);
});

test('a page that cannot save tells its figures so, and they stop announcing saves', async () => {
  const frame = makeFrame({ 'data-fourd-fig': 'fig-a' });
  const page = loadRelay({ frames: [frame], pathname: '/Users/me/paper-standalone.html', origin: 'null' });

  page.post(frame.contentWindow, { type: '4dpaper-lock-query', fig_id: 'fig-a' }, 'null');
  await page.settle();

  assert.deepEqual(page.requests, []);
  assert.deepEqual(frame.received[0].message, { type: '4dpaper-lock-state', fig_id: 'fig-a', locked: false, persist: false });
});
