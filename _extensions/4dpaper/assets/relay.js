/*
 * Paper-side runtime. shortcodes.lua inlines this file once into every
 * rendered paper that contains a figure.
 *
 * Figures live in child iframes and talk to this page with postMessage. This
 * script saves their camera / field / lock state to the dashboard backend,
 * keeps the frames of a sync panel in step, drives the panel toolbars, and
 * tells the dashboard (when the paper is shown inside it) that saved figure
 * state changed.
 */
(function () {
  'use strict';

  var FIG_ID = /^[A-Za-z0-9_-]+$/;
  var MAX_FIELD_NAME = 200;
  var FRAME_SELECTOR = 'iframe[data-fourd-fig]';

  // The backend only exists when the dashboard serves the paper. An exported
  // standalone file keeps working (panel sync, local lock) but saves nothing.
  // Quick Export is not served under output/, so its page declares the backend.
  var CAN_PERSIST = window.FOURD_STATE_BACKEND === true || /(^|\/)output\//.test(window.location.pathname);

  // Figure frames share this page's origin (same-origin src or srcdoc). A
  // file:// page has an opaque origin that cannot be named, hence the wildcard.
  var PAGE_ORIGIN = /^https?:\/\//.test(window.location.origin) ? window.location.origin : null;
  var FRAME_ORIGIN = PAGE_ORIGIN || '*';

  function isFigId(value) {
    return typeof value === 'string' && FIG_ID.test(value);
  }

  function frameOf(source) {
    if (!source) return null;
    var frames = document.querySelectorAll(FRAME_SELECTOR);
    for (var i = 0; i < frames.length; i++) {
      if (frames[i].contentWindow === source) return frames[i];
    }
    return null;
  }

  function panelFrames(panelId) {
    var frames = document.querySelectorAll(FRAME_SELECTOR);
    var matches = [];
    for (var i = 0; i < frames.length; i++) {
      if (frames[i].getAttribute('data-panel') === panelId) matches.push(frames[i]);
    }
    return matches;
  }

  function send(frame, message) {
    if (frame && frame.contentWindow) frame.contentWindow.postMessage(message, FRAME_ORIGIN);
  }

  function request(method, path, body) {
    var options = { method: method };
    if (body !== undefined) {
      options.headers = { 'Content-Type': 'application/json' };
      options.body = JSON.stringify(body);
    }
    return window.fetch(path, options);
  }

  // Resolves to true when the write reached the backend, or when there is no
  // backend to write to.
  function save(path, body) {
    if (!CAN_PERSIST) return Promise.resolve(true);
    return request('POST', path, body).then(
      function (response) { return !!response.ok; },
      function () { return false; }
    );
  }

  function loadLock(id) {
    if (!CAN_PERSIST) return Promise.resolve(false);
    return request('GET', '/camera-lock/' + id)
      .then(function (response) { return response.ok ? response.json() : {}; })
      .then(
        function (state) { return !!(state && state.locked); },
        function () { return false; }
      );
  }

  function notifyDashboard(kind, id) {
    if (!CAN_PERSIST || !PAGE_ORIGIN || window.parent === window) return;
    window.parent.postMessage({ type: '4dpaper-state-saved', kind: kind, fig_id: id }, PAGE_ORIGIN);
  }

  function vec3(value) {
    if (!value || value.length !== 3) return null;
    var out = [Number(value[0]), Number(value[1]), Number(value[2])];
    return out.every(isFinite) ? out : null;
  }

  function cleanCamera(camera) {
    if (!camera || typeof camera !== 'object') return null;
    var position = vec3(camera.position);
    var focalPoint = vec3(camera.focal_point);
    var viewUp = vec3(camera.view_up);
    if (!position || !focalPoint || !viewUp) return null;
    var clean = { position: position, focal_point: focalPoint, view_up: viewUp };
    if (typeof camera.parallel_scale === 'number' && isFinite(camera.parallel_scale)) {
      clean.parallel_scale = camera.parallel_scale;
    }
    if (camera.parallel_projection != null) {
      clean.parallel_projection = camera.parallel_projection ? 1 : 0;
    }
    return clean;
  }

  function cleanFieldUpdate(update) {
    if (!update || typeof update !== 'object') return null;
    var clean = {};
    if (typeof update.field === 'string' && update.field.length <= MAX_FIELD_NAME) {
      clean.field = update.field;
    }
    if (typeof update.time === 'number' && isFinite(update.time)) {
      clean.time = String(update.time);
    } else if (typeof update.time === 'string' && /^[A-Za-z0-9_.-]{1,32}$/.test(update.time)) {
      clean.time = update.time;
    }
    return ('field' in clean || 'time' in clean) ? clean : null;
  }

  /* ── Camera-setup overlay (opened by "Camera View" buttons) ─────────── */

  var overlay = null;

  function el(tag, css, text) {
    var node = document.createElement(tag);
    if (css) node.style.cssText = css;
    if (text) node.textContent = text;
    return node;
  }

  function buildOverlay() {
    var root = el('div',
      'display:none;position:fixed;top:0;left:0;width:100%;height:100%;' +
      'z-index:2147483647;background:rgba(0,0,0,0.85);' +
      'align-items:center;justify-content:center;padding:24px;box-sizing:border-box;');
    var box = el('div',
      'width:100%;max-width:1200px;height:100%;display:flex;flex-direction:column;' +
      'background:#1a1a2e;border-radius:8px;padding:12px;' +
      'box-sizing:border-box;box-shadow:0 8px 32px rgba(0,0,0,0.6);');
    var header = el('div',
      'display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;flex-shrink:0;');
    var close = el('button',
      'background:none;border:none;color:#999;font-size:20px;cursor:pointer;padding:0 4px;flex-shrink:0;',
      '✕');
    close.type = 'button';
    close.addEventListener('click', function () { root.style.display = 'none'; });
    header.appendChild(el('span', 'color:#aaa;font-size:12px;font-family:monospace;',
      'Camera setup — rotate the figure to your desired viewpoint'));
    header.appendChild(close);
    var status = el('div',
      'margin-bottom:6px;flex-shrink:0;padding:6px 10px;background:#0d1117;border-radius:4px;' +
      'color:#888;font-size:11px;font-family:monospace;');
    var frame = el('iframe', 'flex:1;min-height:0;width:100%;border:none;border-radius:4px;display:block;');
    frame.setAttribute('data-fourd-fig', '');
    var label = el('p',
      'color:#555;font-size:10px;margin:4px 0 0;text-align:right;font-family:monospace;flex-shrink:0;');
    box.appendChild(header);
    box.appendChild(status);
    box.appendChild(frame);
    box.appendChild(label);
    root.appendChild(box);
    document.body.appendChild(root);
    return { root: root, frame: frame, status: status, label: label };
  }

  function setOverlayStatus(text, color) {
    overlay.status.textContent = text;
    overlay.status.style.color = color;
  }

  function isOwnUrl(src) {
    try {
      return !!PAGE_ORIGIN && new URL(src, window.location.href).origin === PAGE_ORIGIN;
    } catch (error) {
      return false;
    }
  }

  // `src` is the interactive preview of the figure, as written by shortcodes.lua.
  function openCameraOverlay(id, src) {
    if (!isFigId(id) || !isOwnUrl(src)) return;
    if (!overlay) overlay = buildOverlay();
    overlay.label.textContent = 'fig id: ' + id;
    overlay.frame.setAttribute('data-fourd-fig', id);
    overlay.frame.src = src;
    setOverlayStatus('Rotate then release — the camera saves automatically', '#888');
    overlay.root.style.display = 'flex';
  }

  document.addEventListener('click', function (event) {
    var target = event.target;
    var button = target && target.closest ? target.closest('[data-fourd-camera-preview]') : null;
    if (!button) return;
    openCameraOverlay(
      button.getAttribute('data-fourd-camera-preview'),
      button.getAttribute('data-fourd-preview-src'));
  });

  /* ── Messages from figure frames ────────────────────────────────────── */

  function onCamera(frame, data) {
    var panelId = frame.getAttribute('data-panel');
    var id = panelId || data.fig_id;
    var camera = cleanCamera(data.camera);
    if (!isFigId(id) || !camera) return;

    var peers = panelId ? panelFrames(panelId) : [frame];
    peers.forEach(function (peer) {
      if (peer !== frame) send(peer, { type: '4dpaper-camera-apply', camera: camera });
    });

    save('/camera/' + id, camera).then(function (ok) {
      var ack = { type: '4dpaper-camera-ack', fig_id: panelId ? '*' : id, status: ok ? 'ok' : 'error' };
      peers.forEach(function (peer) { send(peer, ack); });
      if (overlay && frame === overlay.frame) {
        if (ok) setOverlayStatus('✓ Camera saved — compile again to apply it', '#4caf50');
        else setOverlayStatus('✗ Camera could not be saved', '#f44336');
      }
      if (ok) notifyDashboard('camera', id);
    });
  }

  function onFieldUpdate(frame, data) {
    var id = data.fig_id;
    var update = cleanFieldUpdate(data.data);
    if (!isFigId(id) || !update) return;
    save('/field/' + id, update).then(function (ok) {
      send(frame, { type: '4dpaper-field-ack', fig_id: id, status: ok ? 'ok' : 'error' });
      if (ok) notifyDashboard('field', id);
    });
  }

  function onLockQuery(frame, data) {
    var id = data.fig_id;
    if (!isFigId(id)) return;
    loadLock(id).then(function (locked) {
      send(frame, { type: '4dpaper-lock-state', fig_id: id, locked: locked, persist: CAN_PERSIST });
    });
  }

  function onLockToggle(frame, data) {
    var id = data.fig_id;
    if (!isFigId(id)) return;
    save('/camera-lock/' + id, { locked: !!data.locked }).then(function (ok) {
      send(frame, { type: '4dpaper-lock-ack', fig_id: id, status: ok ? 'ok' : 'error' });
    });
  }

  var HANDLERS = {
    '4dpaper-camera': onCamera,
    '4dpaper-field-update': onFieldUpdate,
    '4dpaper-lock-query': onLockQuery,
    '4dpaper-lock-toggle': onLockToggle,
    '4dpaper-time': onTime
  };

  window.addEventListener('message', function (event) {
    var data = event.data;
    if (!data || typeof data !== 'object' || typeof data.type !== 'string') return;
    if (!Object.prototype.hasOwnProperty.call(HANDLERS, data.type)) return;
    // Only this page's own figure frames may drive the relay: anything else
    // (a page framing the paper, another tab, an extension) is ignored.
    var frame = frameOf(event.source);
    if (!frame) return;
    HANDLERS[data.type](frame, data);
  });

  /* ── Panel toolbars: shared lock, and play for multi-timestep panels ── */

  var PLAY_INTERVAL_MS = 180;
  var HIDE_LOCK_RETRY_MS = 500;
  var HIDE_LOCK_RETRIES = 16;
  var toolbars = {};

  function onTime(frame, data) {
    var toolbar = toolbars[frame.getAttribute('data-panel')];
    if (toolbar) toolbar.seekLocal(data.source_idx != null ? data.source_idx : data.idx);
  }

  function initToolbar(root) {
    var panelId = root.getAttribute('data-fourd-panel');
    if (!isFigId(panelId) || toolbars[panelId]) return;

    var frameCount = parseInt(root.getAttribute('data-frame-count') || '0', 10) || 0;
    var playButton = root.querySelector('.plb-play');
    var lockButton = root.querySelector('.plb-lock');
    var index = 0;
    var timer = 0;
    var locked = false;

    function broadcast(message) {
      panelFrames(panelId).forEach(function (frame) { send(frame, message); });
    }

    function clampIndex(value) {
      var n = parseInt(value, 10) || 0;
      return Math.max(0, Math.min(n, frameCount - 1));
    }

    function seek(value) {
      index = clampIndex(value);
      broadcast({ type: '4dpaper-time-apply', fig_id: panelId, idx: index, source_idx: index, playing: false });
    }

    function setPlaying(playing) {
      if (timer) {
        window.clearInterval(timer);
        timer = 0;
      }
      if (playButton) playButton.textContent = playing ? '⏸' : '▶';
      if (!playing) return;
      seek(index);
      timer = window.setInterval(function () { seek((index + 1) % frameCount); }, PLAY_INTERVAL_MS);
    }

    function setLocked(value) {
      locked = !!value;
      if (lockButton) lockButton.textContent = locked ? '🔒' : '🔓';
      broadcast({ type: '4dpaper-lock-all', locked: locked });
    }

    if (playButton && frameCount > 1) {
      playButton.addEventListener('click', function () { setPlaying(!timer); });
    }
    if (lockButton) {
      lockButton.addEventListener('click', function () {
        var next = !locked;
        setLocked(next);
        save('/camera-lock/' + panelId, { locked: next }).then(function (ok) {
          if (!ok) setLocked(!next);
        });
      });
    }

    // The panel owns the lock, so each frame's own lock button is hidden.
    // Frames load at their own pace and miss messages sent before their
    // listener exists, so this and the lock state are repeated for a few seconds.
    var retries = 0;
    var hideTimer = window.setInterval(function () {
      broadcast({ type: '4dpaper-hide-lock-btn' });
      if (locked) broadcast({ type: '4dpaper-lock-all', locked: true });
      if (++retries >= HIDE_LOCK_RETRIES) window.clearInterval(hideTimer);
    }, HIDE_LOCK_RETRY_MS);

    loadLock(panelId).then(setLocked);

    toolbars[panelId] = {
      seekLocal: function (value) { if (frameCount > 1) index = clampIndex(value); }
    };
  }

  function initToolbars() {
    var roots = document.querySelectorAll('[data-fourd-panel]');
    for (var i = 0; i < roots.length; i++) initToolbar(roots[i]);
  }

  // The script is emitted with the first figure, before later panels exist.
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initToolbars);
  } else {
    initToolbars();
  }
})();
