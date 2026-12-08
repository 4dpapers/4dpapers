// Executes the control scripts of a generated 4Dpapers figure against a stub
// vtk.js scene and reports what they did. Usage:
//   node run_figure_js.js <figure.html> '<json actions>'
// Actions: {"event": {"id": <element id>, "type": <event>, "value": <optional>}}
//   (optional "attributes": attributes of the event target, e.g. {"data-dir": "1,0,0"})
//          {"message": <data delivered to window "message" listeners>}
'use strict';
const fs = require('fs');
const vm = require('vm');

const html = fs.readFileSync(process.argv[2], 'utf8');
const actions = JSON.parse(process.argv[3] || '[]');

const scripts = [];
const scriptRe = /<script>([\s\S]*?)<\/script>/g;
let found;
while ((found = scriptRe.exec(html)) !== null) {
  // The scene payload is the viewer's business, not the controls'.
  if (!found[1].includes('OfflineLocalView.load')) scripts.push(found[1]);
}

let phase = 'load';
const posted = [];
const applied = [];

function scalarArray(name) {
  const arr = {
    _name: name,
    _data: null,
    setData(data) { arr._data = data; },
    setName(n) { arr._name = n; },
    getName() { return arr._name; },
    modified() {},
  };
  return arr;
}

function makeActor(index) {
  const arrays = [scalarArray('exported')];
  let range = null;
  const pointData = {
    getScalars: () => arrays[0],
    getArrayByName: (n) => arrays.find((a) => a._name === n) || null,
    getNumberOfArrays: () => arrays.length,
    getArrayByIndex: (i) => arrays[i],
    addArray(a) { if (!arrays.includes(a)) arrays.push(a); },
    setActiveScalars() {},
    setScalars() {},
    modified() {},
  };
  const input = { getPointData: () => pointData, modified() {} };
  const mapper = {
    getInputData: () => input,
    setColorByArrayName() {},
    setScalarModeToUsePointData() {},
    setScalarVisibility() {},
    setScalarRange(lo, hi) {
      range = [lo, hi];
      const shown = arrays.find((a) => a._data) || arrays[0];
      applied.push({
        phase, actor: index, range,
        values_b64: Buffer.from(new Float32Array(shown._data || []).buffer).toString('base64'),
      });
    },
    mapScalars() {},
    modified() {},
  };
  return { getMapper: () => mapper, modified() {}, getClassName: () => 'vtkActor' };
}

const camera = {
  position: [1, 1, 1], focalPoint: [0, 0, 0], viewUp: [0, 0, 1],
  getPosition() { return this.position; },
  getFocalPoint() { return this.focalPoint; },
  getViewUp() { return this.viewUp; },
  getParallelScale: () => 1,
  getParallelProjection: () => false,
  getDistance: () => 1.7,
  setPosition(x, y, z) { this.position = [x, y, z]; },
  setFocalPoint(x, y, z) { this.focalPoint = [x, y, z]; },
  setViewUp(x, y, z) { this.viewUp = [x, y, z]; },
  setParallelScale() {},
  setParallelProjection() {},
};
const actors = [makeActor(0), makeActor(1), makeActor(2), makeActor(3)];
const renderer = {
  getActors: () => actors,
  getViewProps: () => [],
  getActiveCamera: () => camera,
  resetCameraClippingRange() {},
};

const elements = {};
function element(id) {
  if (!elements[id]) {
    elements[id] = {
      id, style: {}, value: '0', innerHTML: '', textContent: '', listeners: {},
      attributes: {},
      addEventListener(type, fn) { this.listeners[type] = fn; },
      getAttribute(name) { return name in this.attributes ? this.attributes[name] : null; },
    };
  }
  return elements[id];
}

const windowListeners = {};
const container = element('__container');
const sandbox = {
  console,
  atob: (s) => Buffer.from(s, 'base64').toString('latin1'),
  Float32Array, Uint8Array, JSON, Math, Date, Number, String, Object, Array, Promise,
  parseInt, parseFloat,
  // Timers and animation frames are recorded, never run: the controls poll
  // for the renderer, which this stub provides on the first look.
  setTimeout: () => 0,
  clearTimeout() {},
  setInterval: () => 0,
  clearInterval() {},
  requestAnimationFrame: () => 0,
  cancelAnimationFrame() {},
  Event: function Event(type) { this.type = type; },
  document: {
    getElementById: element,
    querySelectorAll: () => [],
    querySelector: () => null,
    addEventListener() {},
  },
  parent: { postMessage(data) { posted.push({ phase, data }); } },
};
sandbox.window = sandbox;
sandbox.renderWindow = {
  getRenderers: () => [renderer],
  getInteractor: () => ({ getContainer: () => container, setEnabled() {}, stopAnimating() {} }),
  render() {},
};
sandbox.addEventListener = (type, fn) => { (windowListeners[type] = windowListeners[type] || []).push(fn); };
sandbox.focus = () => {};
vm.createContext(sandbox);

scripts.forEach((code, i) => vm.runInContext(code, sandbox, { filename: `figure-script-${i}.js` }));

actions.forEach((action, index) => {
  phase = index;
  if (action.event) {
    const target = element(action.event.id);
    if (action.event.value !== undefined) target.value = String(action.event.value);
    Object.assign(target.attributes, action.event.attributes || {});
    const listener = target.listeners[action.event.type];
    if (!listener) throw new Error(`no ${action.event.type} listener on #${action.event.id}`);
    listener.call(target, { type: action.event.type, target, preventDefault() {} });
  } else if (action.message) {
    (windowListeners.message || []).forEach((fn) => fn({ data: action.message, source: null }));
  }
});

const badges = Object.values(elements)
  .filter((el) => el.id.startsWith('cs-cam-sync-'))
  .map((el) => ({ id: el.id, display: el.style.display || '', text: el.textContent }));
process.stdout.write(JSON.stringify({ posted, applied, scripts: scripts.length, camera: camera.position, badges }));
