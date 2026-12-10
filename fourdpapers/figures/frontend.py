"""HTML and JavaScript injected into generated figures."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

_ASSETS = Path(__file__).resolve().parent / "assets"


@lru_cache(maxsize=1)
def _controls_script() -> str:
    """The body of the figure controls, with its leading comment removed."""
    text = (_ASSETS / "figure-controls.js").read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    first = next(i for i, line in enumerate(lines) if not line.startswith("//"))
    return "".join(lines[first:]).rstrip("\n")




def _dom_safe(fig_id: str) -> str:
    return fig_id.replace("</", "").replace('"', "").replace("-", "_")


def _js(value) -> str:
    """JSON for embedding in a <script>: no NaN, and no way to close the tag."""
    return json.dumps(value, allow_nan=False).replace("</", "<\\/")


def controls_strip_snippet(
    fig_id: str,
    show_lock_btn: bool = True,
    show_orientation: bool = True,
    fields: list[str] | tuple[str, ...] = (),
    active_field: str = "",
    field_data_b64: dict[str, str] | None = None,
    field_ranges: dict[str, list[float]] | None = None,
    time_indices: list[int] | tuple[int, ...] = (),
    time_labels: list[str] | tuple[str, ...] = (),
    time_data_b64: dict[str, list[str]] | None = None,
    time_ranges: dict[str, list[float]] | None = None,
    time_idx: int = 0,
    time_points_b64: list[str] | tuple[str, ...] = (),
    design_aspect: float = 1.5,
) -> str:
    """The top bar, orientation widget and controls script of one vtk.js figure.

    `field_data_b64` holds each switchable field at the shown step;
    `time_data_b64` holds every field at every timeline step (base64 float32,
    "" where a step lacks the field); `time_indices` are the source steps
    behind the timeline frames and `time_idx` the frame shown on load.
    """
    fig_id_safe = _dom_safe(fig_id)
    fields = list(fields or ([active_field] if active_field else []))
    has_fields = len(fields) > 1

    time_data = time_data_b64 or {}
    active_frames = time_data.get(active_field) or []
    has_time = len(time_labels) > 1 and len(active_frames) > 1

    topbar = ""
    if has_fields or has_time or show_lock_btn:
        inner = ""
        if has_fields:
            opts = "".join(
                f'<option value="{f}"{" selected" if f == active_field else ""}'
                ' style="background:#1c1c28;color:#ddd;">' + f + '</option>'
                for f in fields
            )
            inner += (
                '<label style="display:flex;align-items:center;gap:2px;flex-shrink:0;">'
                f'<select id="cs-field-sel-{fig_id_safe}" style="background:transparent;'
                'border:none;color:#ddd;font-family:system-ui,sans-serif;font-size:10px;'
                'cursor:pointer;outline:none;max-width:90px;padding:0 2px 0 0;'
                '-webkit-appearance:none;-moz-appearance:none;appearance:none;">'
                f'{opts}</select>'
                '<span style="color:#777;font-size:8px;flex-shrink:0;'
                'pointer-events:none;margin-left:-3px;">&#9662;</span></label>'
                '<span style="width:1px;height:14px;background:rgba(255,255,255,0.15);'
                'flex-shrink:0;display:inline-block;"></span>'
            )
        if has_time:
            init_label = time_labels[time_idx] if time_idx < len(time_labels) else str(time_idx)
            inner += (
                f'<button id="cs-play-{fig_id_safe}" title="Play / pause animation" '
                'style="background:none;border:none;cursor:pointer;color:#ccc;font-size:11px;'
                'flex-shrink:0;padding:0 1px;line-height:1;">&#x25B6;</button>'
                '<span style="color:#777;font-size:9px;flex-shrink:0;">t</span>'
                f'<input type="range" id="cs-time-slider-{fig_id_safe}" min="0" '
                f'max="{len(active_frames) - 1}" value="{time_idx}" style="flex:1;min-width:30px;'
                'max-width:110px;cursor:pointer;accent-color:#4a9eff;margin:0;">'
                f'<span id="cs-time-val-{fig_id_safe}" style="color:#aaa;font-size:9px;'
                'flex-shrink:0;white-space:nowrap;font-family:monospace;">'
                f'{init_label}</span>'
            )
        inner += (
            f'<span id="cs-field-badge-{fig_id_safe}" style="display:none;padding:1px 4px;'
            'border-radius:2px;font-size:9px;flex-shrink:0;"></span>'
        )
        if show_lock_btn:
            inner += (
                f'<span id="cs-lock-cluster-{fig_id_safe}" style="margin-left:auto;display:flex;'
                'align-items:center;gap:6px;flex-shrink:0;">'
                f'<span id="cs-cam-sync-{fig_id_safe}" title="The saved camera is used for static PDF screenshots." '
                'style="display:none;padding:1px 6px;border-radius:999px;font-size:9px;'
                'line-height:1.4;font-family:system-ui,sans-serif;"></span>'
                f'<button id="cs-lock-widget-{fig_id_safe}" title="Lock / unlock camera" '
                'style="background:none;border:none;cursor:pointer;'
                'color:#ccc;font-size:12px;flex-shrink:0;padding:0 2px;line-height:1;">'
                '&#x1F513;</button>'
                '</span>'
            )
        topbar = (
            f'<div id="cs-topbar-{fig_id_safe}" style="position:fixed;top:0;left:0;right:0;'
            'z-index:9999;display:flex;align-items:center;gap:5px;'
            'background:rgba(18,18,26,0.82);border-bottom:1px solid rgba(255,255,255,0.09);'
            f'padding:0 6px;height:26px;box-sizing:border-box;">{inner}</div>'
        )

    corner = ""
    if show_orientation:
        corner = (
            f'<div id="cs-corner-{fig_id_safe}" style="position:fixed;bottom:4px;left:4px;'
            'z-index:9999;display:flex;align-items:center;gap:6px;">'
            f'<svg id="cs-svg-axes-{fig_id_safe}" width="56" height="56" '
            'style="background:transparent;border:none;border-radius:0;display:block;'
            'cursor:pointer;overflow:visible;" '
            'title="Click axis tip: ortho view \u00b7 Click axis tail: opposite view"></svg>'
            f'<span id="cs-iso-flash-{fig_id_safe}" style="font-size:9px;color:#ffe033;'
            'font-family:monospace;min-width:60px;"></span></div>'
        )

    # The shield is emitted even without a lock button: a panel toolbar locks
    # its sub-figures from outside.
    lock_shield = (
        f'<div id="cs-lock-shield-{fig_id_safe}" style="display:none;position:fixed;'
        'inset:0;z-index:9998;cursor:not-allowed;"></div>'
    )

    header = (
        "  var FIG_ID=" + _js(fig_id) + ", _locked=false, _renderer=null, _isHovered=false, "
        "_cont=null, _meshActor=null, _controlsBound=false, DESIGN_ASPECT=" + _js(float(design_aspect))
        + ", _timeIdx=" + str(int(time_idx))
        + ", _timePlaying=false, _timeRaf=0, _timeLastTs=0, _pendingCam=null, "
        '_displayScalarName="__4dpaper_display__";\n'
        "  var ACTIVE_FIELD=" + _js(active_field) + ", FIELD_DATA=" + _js(field_data_b64 or {})
        + ", FIELD_RANGES=" + _js(field_ranges or {}) + ", TIME_DATA=" + _js(time_data)
        + ", TIME_LABELS=" + _js(list(time_labels)) + ", TIME_GLOBAL_RANGE=" + _js(time_ranges or {})
        + ", TIME_POINTS=" + _js(list(time_points_b64)) + ", _decodedPoints=[]"
        + ", _decodedFieldData={}, _decodedTimeData={};\n"
    )

    lock_js = ""
    if show_lock_btn:
        lock_js = (
            # Only a page that saves cameras (the dashboard preview) says so: the
            # relay reports that with the lock state. A downloaded paper saves nothing.
            '\n  var _canSave=false;'
            '\n  function _setCamSyncStatus(state){var _cs=document.getElementById("cs-cam-sync-' + fig_id_safe + '");'
            'if(!_cs||!_canSave)return;'
            'if(state==="saving"){_cs.style.display="inline-block";_cs.textContent="Saving camera";_cs.style.background="rgba(74,158,255,0.18)";_cs.style.color="#9ecbff";return;}'
            'if(state==="ok"){_cs.style.display="inline-block";_cs.textContent="Camera synced";_cs.style.background="rgba(76,175,80,0.18)";_cs.style.color="#9be7a1";setTimeout(function(){_cs.style.display="none";},1200);return;}'
            'if(state==="error"){_cs.style.display="inline-block";_cs.textContent="Camera save failed";_cs.style.background="rgba(244,67,54,0.18)";_cs.style.color="#ffb3ad";setTimeout(function(){_cs.style.display="none";},1800);return;}'
            '_cs.style.display="none";}'
            '\n  var _origSendCam=_sendCam;'
            '_sendCam=function(r){_setCamSyncStatus("saving");_origSendCam(r);};'
            '\n  window.addEventListener("message",function(e){'
            'if(!e.data)return;var d=e.data;'
            'if(d.type==="4dpaper-lock-state"&&d.fig_id===FIG_ID)_canSave=d.persist===true;'
            'if(d.type==="4dpaper-camera-ack"&&(d.fig_id===FIG_ID||d.fig_id==="*")){'
            '_setCamSyncStatus(d.status==="ok"?"ok":"error");}});'
            '\n  (function(){var _lw=document.getElementById("cs-lock-widget-' + fig_id_safe + '");'
            'if(_lw)_lw.addEventListener("click",function(){var nv=!_locked;_setLocked(nv);'
            'parent.postMessage({type:"4dpaper-lock-toggle",fig_id:FIG_ID,locked:nv},"*");});'
            'parent.postMessage({type:"4dpaper-lock-query",fig_id:FIG_ID},"*");})();'
        )
    script = (
        f"<script>var TIME_INDICES = {_js(list(time_indices))};</script>\n"
        "<script>\n(function(){\n" + header + _controls_script().replace("__FIGSAFE__", fig_id_safe)
        + lock_js + "\n})();\n</script>\n"
    )
    return topbar + corner + lock_shield + script


def multi_actor_extension_snippet(
    fig_id: str,
    overlay_fields: list[str],
    overlay_time_data_b64: list[list[str]],
    overlay_ranges: list[list[float]],
) -> str:
    """A <script> that recolours overlay actors in step with the primary source.

    Entry i of each list belongs to overlay i, which is actor i + 1 of the
    scene (actors are in source order). The controls script calls
    `window.__4dp_onframe_<id>` on every frame change, on load included.
    """
    if not overlay_fields:
        return ""
    hook_key = f"__4dp_onframe_{_dom_safe(fig_id)}"
    return (
        "<script>\n(function(){\n"
        f"  var OV_TD={_js(overlay_time_data_b64)};\n"
        f"  var OV_RANGE={_js(overlay_ranges)};\n"
        f"  var OV_FIELDS={_js(overlay_fields)};\n"
        "  var _ovDec={}; var _ovActs=null;\n"
        "  function _b64F32(b64){if(!b64)return null;"
        "var bin=atob(b64),len=bin.length,bytes=new Uint8Array(len);"
        "for(var i=0;i<len;i++)bytes[i]=bin.charCodeAt(i);"
        "return new Float32Array(bytes.buffer);}\n"
        "  function _getR(){var rw=window.renderWindow;if(!rw||!rw.getRenderers)return null;"
        "var rs=rw.getRenderers();"
        "for(var i=0;i<rs.length;i++){if(rs[i]&&rs[i].getActors&&rs[i].getActors().length>0)return rs[i];}"
        "return rs[0]||null;}\n"
        "  function _getOvActs(){\n"
        "    if(_ovActs)return _ovActs;\n"
        "    var r=_getR(); if(!r)return null;\n"
        "    var all=[].concat(r.getActors?r.getActors():[]).concat(r.getViewProps?r.getViewProps():[]);\n"
        "    _ovActs=all.filter(function(a){var m=a&&a.getMapper&&a.getMapper();"
        "var d=m&&m.getInputData&&m.getInputData();return!!(d&&d.getPointData&&d.getPointData());}).slice(1);\n"
        "    return _ovActs;\n  }\n"
        "  function _applyOv(actor,arr,range,name){\n"
        "    if(!actor||!arr)return;\n"
        "    var m=actor.getMapper&&actor.getMapper(),"
        "inp=m&&m.getInputData&&m.getInputData(),"
        "pd=inp&&inp.getPointData&&inp.getPointData();\n"
        "    if(!pd)return;\n"
        "    var next=pd.getArrayByName?pd.getArrayByName(name):null;\n"
        "    if(next&&next.setData){next.setData(arr,1);}\n"
        "    else{var sc=pd.getScalars&&pd.getScalars();"
        "if(sc&&sc.setData){sc.setData(arr,1);next=sc;}else return;}\n"
        "    if(next.setName)next.setName(name);\n"
        "    if(pd.addArray)pd.addArray(next);\n"
        "    if(pd.setActiveScalars)pd.setActiveScalars(name);\n"
        "    if(pd.setScalars)pd.setScalars(next);\n"
        "    if(next.modified)next.modified();\n"
        "    if(pd.modified)pd.modified();\n"
        "    if(inp.modified)inp.modified();\n"
        "    if(m.setColorByArrayName)m.setColorByArrayName(name);\n"
        "    if(m.setScalarModeToUsePointData)m.setScalarModeToUsePointData();\n"
        "    if(m.setScalarVisibility)m.setScalarVisibility(true);\n"
        "    if(range&&m.setScalarRange)m.setScalarRange(range[0],range[1]);\n"
        "    if(m.modified)m.modified();\n"
        "    if(actor.modified)actor.modified();\n"
        "    if(window.renderWindow)window.renderWindow.render();\n  }\n"
        "  function _updateOv(idx){\n"
        "    var acts=_getOvActs(); if(!acts||!acts.length)return;\n"
        "    for(var i=0;i<OV_FIELDS.length;i++){\n"
        "      var a=acts[i];\n"
        "      if(!a||!OV_FIELDS[i]||!OV_TD[i])continue;\n"
        "      if(!_ovDec[i])_ovDec[i]=OV_TD[i].map(_b64F32);\n"
        "      var fr=_ovDec[i];\n"
        "      if(fr&&idx<fr.length&&fr[idx])_applyOv(a,fr[idx],OV_RANGE[i],OV_FIELDS[i]);\n"
        "    }\n  }\n"
        f"  window[{_js(hook_key)}]=_updateOv;\n"
        "})();\n</script>"
    )


def plotly_camera_sync_snippet(fig_id: str) -> str:
    """A <script> relaying the 3D camera of a Plotly graph to and from the page."""
    return (
        "<script>\n(function(){\n"
        f"  var FIG_ID={_js(fig_id)},_graph=null,_applying=false;\n"
        "  function _sceneKeys(src){var out=[];if(!src)return out;for(var k in src){if(/^scene\\d*$/.test(k))out.push(k);}return out;}\n"
        "  function _graphDiv(){if(_graph&&_graph.on)return _graph;_graph=document.querySelector('.plotly-graph-div');return _graph;}\n"
        "  function _num(v,d){var n=Number(v);return Number.isFinite(n)?n:d;}\n"
        "  function _currentCamera(gd){\n"
        "    if(!gd)return null;\n"
        "    var layout=gd.layout||{},full=gd._fullLayout||{},keys=_sceneKeys(layout);\n"
        "    if(!keys.length)keys=_sceneKeys(full);\n"
        "    if(!keys.length&&full.scene)keys=['scene'];\n"
        "    for(var i=0;i<keys.length;i++){\n"
        "      var key=keys[i],scene=(layout&&layout[key])||(full&&full[key]);\n"
        "      if(scene&&scene.camera&&scene.camera.eye)return scene.camera;\n"
        "    }\n"
        "    return null;\n"
        "  }\n"
        "  function _payload(cam){\n"
        "    if(!cam||!cam.eye)return null;\n"
        "    var eye=cam.eye||{},center=cam.center||{},up=cam.up||{};\n"
        "    return {\n"
        "      position:[_num(eye.x,0),_num(eye.y,0),_num(eye.z,0)],\n"
        "      focal_point:[_num(center.x,0),_num(center.y,0),_num(center.z,0)],\n"
        "      view_up:[_num(up.x,0),_num(up.y,1),_num(up.z,0)],\n"
        "      parallel_projection:cam.projection&&cam.projection.type==='orthographic'?1:0\n"
        "    };\n"
        "  }\n"
        "  function _plotlyCamera(saved){\n"
        "    if(!saved||!saved.position||!saved.view_up)return null;\n"
        "    var center=saved.focal_point||[0,0,0];\n"
        "    return {\n"
        "      eye:{x:_num(saved.position[0],0),y:_num(saved.position[1],0),z:_num(saved.position[2],1)},\n"
        "      center:{x:_num(center[0],0),y:_num(center[1],0),z:_num(center[2],0)},\n"
        "      up:{x:_num(saved.view_up[0],0),y:_num(saved.view_up[1],1),z:_num(saved.view_up[2],0)},\n"
        "      projection:{type:saved.parallel_projection===1?'orthographic':'perspective'}\n"
        "    };\n"
        "  }\n"
        "  function _sendCurrent(){\n"
        "    var gd=_graphDiv(),cam=_currentCamera(gd),payload=_payload(cam);\n"
        "    if(payload)parent.postMessage({type:'4dpaper-camera',fig_id:FIG_ID,camera:payload},'*');\n"
        "  }\n"
        "  function _bind(){\n"
        "    var gd=_graphDiv();\n"
        "    if(!gd||!gd.on||gd.__4dpCamBound)return !!gd;\n"
        "    gd.__4dpCamBound=true;\n"
        "    gd.on('plotly_relayout',function(){if(_applying)return;setTimeout(_sendCurrent,0);});\n"
        "    return true;\n"
        "  }\n"
        "  (function _wait(){if(_bind())return;setTimeout(_wait,120);})();\n"
        "  window.addEventListener('message',function(e){\n"
        "    if(!e.data||e.data.type!=='4dpaper-camera-apply')return;\n"
        "    var gd=_graphDiv(),cam=_plotlyCamera(e.data.camera);\n"
        "    if(!gd||!cam||!window.Plotly||!Plotly.relayout)return;\n"
        "    var layout=gd.layout||{},full=gd._fullLayout||{},keys=_sceneKeys(layout);\n"
        "    if(!keys.length)keys=_sceneKeys(full);\n"
        "    if(!keys.length&&full.scene)keys=['scene'];\n"
        "    if(!keys.length)return;\n"
        "    var updates={};\n"
        "    for(var i=0;i<keys.length;i++)updates[keys[i]+'.camera']=cam;\n"
        "    _applying=true;\n"
        "    Promise.resolve(Plotly.relayout(gd,updates)).finally(function(){_applying=false;});\n"
        "  });\n"
        "})();\n</script>"
    )


def video_html_document(mp4_b64: str) -> str:
    """A standalone page playing a base64-embedded MP4."""
    return (
        '<!DOCTYPE html>\n'
        '<html style="height:100%;margin:0;padding:0;">\n'
        '<head><meta charset="utf-8">'
        '<style>html,body{margin:0;padding:0;overflow:hidden;height:100%;width:100%;}</style>'
        '</head>\n'
        '<body>\n'
        '<div style="position:relative;width:100%;height:100%;">\n'
        f'  <video src="data:video/mp4;base64,{mp4_b64}"\n'
        '    controls loop autoplay muted playsinline\n'
        '    style="width:100%;height:100%;border-radius:4px;display:block;object-fit:contain;">\n'
        '  </video>\n'
        '</div>\n'
        '</body>\n'
        '</html>'
    )
