"""HTML and JavaScript injected into generated figures."""
from __future__ import annotations

import json

# The controls IIFE of a vtk.js figure. `__FIGSAFE__` is replaced by the
# figure id made safe for DOM ids; the data header (FIG_ID, FIELD_DATA,
# TIME_DATA, …) is prepended by `controls_strip_snippet`.
#
# The frame shown on load is applied silently: a figure that merely opens must
# not save a timestep selection or push its step to its panel siblings, or
# viewing a paper would override the `time` attributes written in it.
_TOPBAR_JS = '''  function _b64ToF32(b64){if(!b64)return null;var bin=atob(b64),len=bin.length,bytes=new Uint8Array(len);for(var i=0;i<len;i++)bytes[i]=bin.charCodeAt(i);return new Float32Array(bytes.buffer);}
  function _getDecodedField(name){if(!_decodedFieldData[name]&&FIELD_DATA[name])_decodedFieldData[name]=_b64ToF32(FIELD_DATA[name]);return _decodedFieldData[name]||null;}
  function _getDecodedTime(name){if(!_decodedTimeData[name]){var src=TIME_DATA[name]||[];_decodedTimeData[name]=src.map(_b64ToF32);}return _decodedTimeData[name]||[];}
  function _getTimeRange(name){return TIME_GLOBAL_RANGE[name]||[0.0,1.0];}
  function _getRenderer(){if(_renderer&&_renderer.getActors)return _renderer;var rw=window.renderWindow;if(rw&&rw.getRenderers){var rs=rw.getRenderers();for(var i=0;i<rs.length;i++){var r=rs[i];if(r&&r.getActors&&r.getActors().length>0){_renderer=r;return r;}}for(var j=0;j<rs.length;j++){if(rs[j]){_renderer=rs[j];return _renderer;}}}return null;}
  function _findMeshActor(){if(!window.__4dp_global_probe){window.__4dp_global_probe=true;var hits=Object.keys(window).filter(function(k){return /vtk|render|view|trame|scene|loca/i.test(k);});hits.forEach(function(k){try{var v=window[k];}catch(_){}});var canvases=document.querySelectorAll("canvas");canvases.forEach(function(c,ci){var keys=Object.keys(c).filter(function(k){return /vtk|render/i.test(k);});});try{var pIfr=parent&&parent.window;}catch(_){}try{var olv=window.OfflineLocalView;if(olv){["getRenderer","getRenderWindow","getRenderers","getViewer","getView","render","scene","viewer"].forEach(function(m){});}}catch(e){}try{var cs=document.querySelectorAll("canvas");if(cs&&cs[0]){var c=cs[0];var ck=[];for(var key in c){if(/vtk|render/i.test(key))ck.push(key);}}}catch(_){}}var r=_getRenderer();if(!r){if(!window.__4dp_no_r){window.__4dp_no_r=true;}return null;}if(!window.__4dp_probed){window.__4dp_probed=true;var rw=window.renderWindow;var rs=rw&&rw.getRenderers?rw.getRenderers():[];rs.forEach(function(rr,ri){var acts=rr.getActors?rr.getActors():[];var props=rr.getViewProps?rr.getViewProps():[];var all=[].concat(acts).concat(props);all.forEach(function(a,ai){var m=a&&a.getMapper&&a.getMapper();var d=m&&m.getInputData&&m.getInputData();var pd=d&&d.getPointData&&d.getPointData();var arrs=[];if(pd&&pd.getNumberOfArrays){for(var k=0;k<pd.getNumberOfArrays();k++){var arr=pd.getArrayByIndex&&pd.getArrayByIndex(k);arrs.push(arr&&arr.getName&&arr.getName());}}});});}var acts=r.getActors?r.getActors():[];var props=r.getViewProps?r.getViewProps():[];var all=[].concat(acts).concat(props);for(var i=0;i<all.length;i++){var a=all[i],m=a&&a.getMapper&&a.getMapper(),d=m&&m.getInputData&&m.getInputData();if(d&&d.getPointData&&d.getPointData())return a;}return null;}
  function _getScalarTarget(){_meshActor=_meshActor||_findMeshActor();if(!_meshActor){return null;}var mapper=_meshActor.getMapper&&_meshActor.getMapper();var input=mapper&&mapper.getInputData&&mapper.getInputData();var pd=input&&input.getPointData&&input.getPointData();var scalars=pd&&pd.getScalars&&pd.getScalars();if(!mapper||!input||!pd||!scalars){return null;}return {mapper:mapper,input:input,pd:pd,scalars:scalars};}
  function _applyScalarArray(arr,range,name){var t=_getScalarTarget();if(!t||!arr){return false;}var next=t.pd&&t.pd.getArrayByName?t.pd.getArrayByName(_displayScalarName):null;if(next&&next.setData){next.setData(arr,1);}else if(t.pd&&t.pd.getScalars&&t.pd.getScalars()&&t.pd.getScalars().setData){next=t.pd.getScalars();next.setData(arr,1);}else if(t.scalars&&t.scalars.newClone){next=t.scalars.newClone();if(next.setNumberOfComponents)next.setNumberOfComponents(1);if(next.setData)next.setData(arr,1);}else if(t.scalars&&t.scalars.newInstance){next=t.scalars.newInstance({numberOfComponents:1,values:arr});}else {return false;}if(next&&next.setName)next.setName(_displayScalarName);if(next&&t.pd.addArray)t.pd.addArray(next);if(_displayScalarName&&t.pd.setActiveScalars)t.pd.setActiveScalars(_displayScalarName);if(next&&t.pd.setScalars)t.pd.setScalars(next);if(next&&next.modified)next.modified();if(t.pd.modified)t.pd.modified();if(t.input.modified)t.input.modified();if(t.mapper.setColorByArrayName)t.mapper.setColorByArrayName(_displayScalarName);if(t.mapper.setScalarModeToUsePointData)t.mapper.setScalarModeToUsePointData();if(t.mapper.setScalarVisibility)t.mapper.setScalarVisibility(true);if(range&&t.mapper.setScalarRange)t.mapper.setScalarRange(range[0],range[1]);if(t.mapper.mapScalars)t.mapper.mapScalars(t.input,1.0);if(t.mapper.modified)t.mapper.modified();if(_meshActor.modified)_meshActor.modified();var _sbrw=window.renderWindow;if(_sbrw&&_sbrw.getRenderers){var _sbrs=_sbrw.getRenderers();for(var _sbi=0;_sbi<_sbrs.length;_sbi++){var _sbp=[].concat(_sbrs[_sbi].getActors?_sbrs[_sbi].getActors():[]).concat(_sbrs[_sbi].getViewProps?_sbrs[_sbi].getViewProps():[]);for(var _sbj=0;_sbj<_sbp.length;_sbj++){var _sba=_sbp[_sbj];if(_sba.getClassName&&_sba.getClassName().indexOf('ScalarBar')>=0){if(name&&_sba.setAxisLabel)_sba.setAxisLabel(name);var _sbl=_sba.getScalarsToColors&&_sba.getScalarsToColors();if(_sbl&&range&&_sbl.setMappingRange){_sbl.setMappingRange(range[0],range[1]);if(_sbl.updateRange)_sbl.updateRange();}if(_sba.modified)_sba.modified();}}}}if(window.renderWindow){window.renderWindow.render();}return true;}
  function _emitTimeSync(){if(TIME_DATA[ACTIVE_FIELD]&&TIME_DATA[ACTIVE_FIELD].length>1)parent.postMessage({type:"4dpaper-time",fig_id:FIG_ID,idx:_timeIdx,source_idx:(typeof TIME_INDICES!=="undefined"?TIME_INDICES[_timeIdx]:_timeIdx),playing:_timePlaying},"*");}
  function _setTimeFrame(idx,silent){var frames=_getDecodedTime(ACTIVE_FIELD);if(!frames||idx<0||idx>=frames.length){return;}_timeIdx=idx;var slider=document.getElementById("cs-time-slider-__FIGSAFE__");if(slider)slider.value=String(idx);var label=document.getElementById("cs-time-val-__FIGSAFE__");if(label)label.textContent=(TIME_LABELS[idx]||String(idx));var arr=frames[idx];if(arr)_applyScalarArray(arr,_getTimeRange(ACTIVE_FIELD),ACTIVE_FIELD);if(!silent){_emitTimeSync();parent.postMessage({type:"4dpaper-field-update",fig_id:FIG_ID,data:{time:(typeof TIME_INDICES!=="undefined"?TIME_INDICES[idx]:idx)}},"*");}if(window['__4dp_onframe___FIGSAFE__'])window['__4dp_onframe___FIGSAFE__'](idx);}
  function _setPlaying(v,silent){_timePlaying=!!v;var btn=document.getElementById("cs-play-__FIGSAFE__");if(btn)btn.innerHTML=_timePlaying?"&#x23F8;":"&#x25B6;";if(!_timePlaying&&_timeRaf){cancelAnimationFrame(_timeRaf);_timeRaf=0;}if(!silent)_emitTimeSync();}
  function _tickTime(ts){if(!_timePlaying)return;if(!_timeLastTs)_timeLastTs=ts;if(ts-_timeLastTs>=180){var frames=_getDecodedTime(ACTIVE_FIELD);if(frames&&frames.length){_setTimeFrame((_timeIdx+1)%frames.length);} _timeLastTs=ts;}_timeRaf=requestAnimationFrame(_tickTime);}
  function _bindControls(){if(_controlsBound)return;_controlsBound=true;var slider=document.getElementById("cs-time-slider-__FIGSAFE__");if(slider)slider.addEventListener("input",function(){_setPlaying(false,true);_setTimeFrame(parseInt(this.value||"0",10)||0);});var play=document.getElementById("cs-play-__FIGSAFE__");if(play)play.addEventListener("click",function(){if(_locked){if(typeof _showLockedBadge==="function")_showLockedBadge();return;}var nv=!_timePlaying;_setPlaying(nv);_timeLastTs=0;if(nv)_timeRaf=requestAnimationFrame(_tickTime);});var fieldSel=document.getElementById("cs-field-sel-__FIGSAFE__");if(fieldSel)fieldSel.addEventListener("change",function(){var f=this.value,arr=_getDecodedField(f),range=FIELD_RANGES[f];if(arr&&_applyScalarArray(arr,range,f)){ACTIVE_FIELD=f;var badge=document.getElementById("cs-field-badge-__FIGSAFE__");if(badge){badge.textContent=f;badge.style.display="inline-block";badge.style.background="rgba(74,158,255,0.18)";badge.style.color="#9ecbff";setTimeout(function(){badge.style.display="none";},900);}if(TIME_DATA[f]&&TIME_DATA[f].length>_timeIdx){_setTimeFrame(_timeIdx);}parent.postMessage({type:"4dpaper-field-update",fig_id:FIG_ID,data:{field:f}},"*");}});if(TIME_DATA[ACTIVE_FIELD]&&TIME_DATA[ACTIVE_FIELD].length>1){var label=document.getElementById("cs-time-val-__FIGSAFE__");if(label)label.textContent=(TIME_LABELS[_timeIdx]||String(_timeIdx));}}
  function _setLocked(v){
    _locked=v;if(v){_setPlaying(false);}
    var w=document.getElementById("cs-lock-widget-__FIGSAFE__");
    if(w)w.innerHTML=v?"&#x1F512;":"&#x1F513;";
    var s=document.getElementById("cs-lock-shield-__FIGSAFE__");
    if(s)s.style.display=v?"block":"none";
    var rw=window.renderWindow;
    var i=(rw&&rw.getInteractor?rw.getInteractor():null);
    if(i&&i.setEnabled)i.setEnabled(v?0:1);
    var c=_cont||(i&&i.getContainer?i.getContainer():null);
    if(c&&c.style){c.style.pointerEvents=v?"none":"";c.style.touchAction=v?"none":"";}
    if(v&&i&&i.stopAnimating)i.stopAnimating();
  }
  function _n3(v){var l=Math.sqrt(v[0]*v[0]+v[1]*v[1]+v[2]*v[2]);return l<1e-10?[0,0,1]:[v[0]/l,v[1]/l,v[2]/l];}
  function _cr(a,b){return[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];}
  function _dt(a,b){return a[0]*b[0]+a[1]*b[1]+a[2]*b[2];}
  function _rot(v,ax,deg){var a=_n3(ax),x=v[0],y=v[1],z=v[2],c=Math.cos(deg*Math.PI/180),s=Math.sin(deg*Math.PI/180),d=a[0]*x+a[1]*y+a[2]*z;return[x*c+(a[1]*z-a[2]*y)*s+a[0]*d*(1-c),y*c+(a[2]*x-a[0]*z)*s+a[1]*d*(1-c),z*c+(a[0]*y-a[1]*x)*s+a[2]*d*(1-c)];}
  window.csSetView___FIGSAFE__=function(dir,vup){if(!_renderer || _locked)return;var cam=_renderer.getActiveCamera(),fp=cam.getFocalPoint(),dist=cam.getDistance(),pn=_n3(dir),up=vup?_n3(vup):((Math.abs(pn[2])>0.9)?[0,1,0]:[0,0,1]);cam.setPosition(fp[0]+pn[0]*dist,fp[1]+pn[1]*dist,fp[2]+pn[2]*dist);cam.setViewUp(up[0],up[1],up[2]);cam.setFocalPoint(fp[0],fp[1],fp[2]);_renderer.resetCameraClippingRange();if(window.renderWindow)window.renderWindow.render();_sendCam(_renderer);};
  window.csRotate___FIGSAFE__=function(dx,dy){if(!_renderer || _locked)return;var cam=_renderer.getActiveCamera(),pos=cam.getPosition(),fp=cam.getFocalPoint(),vup=cam.getViewUp(),rel=[pos[0]-fp[0],pos[1]-fp[1],pos[2]-fp[2]],right=_n3(_cr(rel,vup)),pitch=_rot(rel,right,dy),yawAxis=_n3(vup),yaw=_rot(pitch,yawAxis,dx);cam.setPosition(fp[0]+yaw[0],fp[1]+yaw[1],fp[2]+yaw[2]);cam.setViewUp(vup[0],vup[1],vup[2]);_renderer.resetCameraClippingRange();if(window.renderWindow)window.renderWindow.render();_sendCam(_renderer);};
  var _camLastSent=0,_camWatchSig="",_camSuppressUntil=0;
  function _camData(r){var c=r.getActiveCamera();return{position:c.getPosition(),focal_point:c.getFocalPoint(),view_up:c.getViewUp(),parallel_scale:c.getParallelScale(),parallel_projection:c.getParallelProjection()?1:0};}
  function _camSigFromData(d){return JSON.stringify([d.position,d.focal_point,d.view_up,d.parallel_scale,d.parallel_projection]);}
  function _camSig(r){return _camSigFromData(_camData(r));}
  function _markCamApplied(d){_camSuppressUntil=Date.now()+160;_camWatchSig=_camSigFromData(d);}
  function _postCam(r){var d=_camData(r);_camWatchSig=_camSigFromData(d);parent.postMessage({type:"4dpaper-camera",fig_id:FIG_ID,camera:d},"*");}
  function _sendCam(r){if(_locked)return;var now=Date.now();if(now<_camSuppressUntil)return;if(now-_camLastSent<40)return;_camLastSent=now;_postCam(r);}
  function _watchCam(){if(_renderer&&!_locked&&Date.now()>=_camSuppressUntil){var sig=_camSig(_renderer);if(_camWatchSig&&sig!==_camWatchSig)_sendCam(_renderer);_camWatchSig=sig;}requestAnimationFrame(_watchCam);}
  var _svg=null;
  function _drawAxes(){if(!_renderer||!_svg)return;var cam=_renderer.getActiveCamera(),pos=cam.getPosition(),fp=cam.getFocalPoint(),vup=cam.getViewUp(),vd=_n3([fp[0]-pos[0],fp[1]-pos[1],fp[2]-pos[2]]),right=_n3(_cr(vd,vup)),up=_cr(right,vd),cx=28,cy=28,R=22;function proj(v){return[cx+R*_dt(v,right),cy-R*_dt(v,up)];}var axes=[{w:[1,0,0],col:"#ff6666",lcol:"#ff9999",lbl:"X",hpd:'data-dir="1,0,0"'},{w:[0,1,0],col:"#66cc66",lcol:"#99cc99",lbl:"Y",hpd:'data-dir="0,1,0"'},{w:[0,0,1],col:"#6699ff",lcol:"#99aaff",lbl:"Z",hpd:'data-dir="0,0,1"'}];var h="";axes.forEach(function(ax){var tip=proj(ax.w),tx=tip[0].toFixed(1),ty=tip[1].toFixed(1),dx=tip[0]-cx,dy=tip[1]-cy,len=Math.sqrt(dx*dx+dy*dy)||1,nx=-dy/len*3.5,ny=dx/len*3.5,bx1=(tip[0]-dx/len*7+nx).toFixed(1),by1=(tip[1]-dy/len*7+ny).toFixed(1),bx2=(tip[0]-dx/len*7-nx).toFixed(1),by2=(tip[1]-dy/len*7-ny).toFixed(1);h+='<line x1="'+cx+'" y1="'+cy+'" x2="'+tx+'" y2="'+ty+'" '+ax.hpd+' stroke="'+ax.col+'" stroke-width="2.5"/>';h+='<polygon points="'+tx+","+ty+" "+bx1+","+by1+" "+bx2+","+by2+'" '+ax.hpd+' fill="'+ax.col+'"/>';h+='<text x="'+(tip[0]+dx/len*5).toFixed(1)+'" y="'+(tip[1]+dy/len*5+3).toFixed(1)+'" '+ax.hpd+' font-size="9" fill="'+ax.lcol+'" font-family="monospace">'+ax.lbl+'</text>';});_svg.innerHTML=h;}
  function _axLoop(){_drawAxes();requestAnimationFrame(_axLoop);}
  (function _wR(){
    var rw=window.renderWindow;
    var r=_getRenderer();
    if(r){
          var i=rw&&rw.getInteractor?rw.getInteractor():null;_cont=i?i.getContainer():null;
          if(_cont){
            _cont.addEventListener("mouseenter",function(){_isHovered=true;window.focus();});
            _cont.addEventListener("mouseleave",function(){_isHovered=false;});
            _cont.addEventListener("wheel",function(e){e.preventDefault();},{passive:false});
          }
          _bindControls();
          _svg=document.getElementById("cs-svg-axes-__FIGSAFE__");if(_svg){_svg.addEventListener("click",function(e){var dv=e.target.getAttribute("data-dir");if(!dv)return;if(_locked){if(typeof _showLockedBadge==="function")_showLockedBadge();return;}csSetView___FIGSAFE__(dv.split(",").map(Number));});_axLoop();}
          if(TIME_DATA[ACTIVE_FIELD]&&TIME_DATA[ACTIVE_FIELD].length>1)_setTimeFrame(_timeIdx,true);
          document.addEventListener("pointerup",function(){_sendCam(_renderer);});
          document.addEventListener("mouseup",function(){_sendCam(_renderer);});
          document.addEventListener("touchend",function(){_sendCam(_renderer);});
          _camWatchSig=_camSig(r);_watchCam();
          if(_locked)_setLocked(true);
          if(_pendingCam&&!_locked){var _pc=_pendingCam;_pendingCam=null;var _pcc=r.getActiveCamera();if(_pc.position)_pcc.setPosition(_pc.position[0],_pc.position[1],_pc.position[2]);if(_pc.focal_point)_pcc.setFocalPoint(_pc.focal_point[0],_pc.focal_point[1],_pc.focal_point[2]);if(_pc.view_up)_pcc.setViewUp(_pc.view_up[0],_pc.view_up[1],_pc.view_up[2]);if(_pc.parallel_scale!=null)_pcc.setParallelScale(_pc.parallel_scale);if(_pc.parallel_projection!=null)_pcc.setParallelProjection(!!_pc.parallel_projection);r.resetCameraClippingRange();window.renderWindow.render();_markCamApplied(_pc);}
          return;
    }
    setTimeout(_wR,200);
  })();
  _bindControls();
  window.addEventListener("message",function(e){
    if(!e.data)return;var d=e.data;
    if(d.type==="4dpaper-camera-apply"){if(_locked)return;var r=_getRenderer();if(!r){_pendingCam=d.camera;return;}var cam=d.camera,c=r.getActiveCamera();if(cam.position)c.setPosition(cam.position[0],cam.position[1],cam.position[2]);if(cam.focal_point)c.setFocalPoint(cam.focal_point[0],cam.focal_point[1],cam.focal_point[2]);if(cam.view_up)c.setViewUp(cam.view_up[0],cam.view_up[1],cam.view_up[2]);if(cam.parallel_scale!=null)c.setParallelScale(cam.parallel_scale);if(cam.parallel_projection!=null)c.setParallelProjection(!!cam.parallel_projection);r.resetCameraClippingRange();window.renderWindow.render();_markCamApplied(cam);}
    else if(d.type==="4dpaper-time-apply"&&d.fig_id!==FIG_ID){_setPlaying(!!d.playing,true);_timeLastTs=0;var _ti=parseInt(d.idx||"0",10)||0;if(d.source_idx!=null&&typeof TIME_INDICES!=="undefined"&&TIME_INDICES.length){var _src=parseInt(d.source_idx||"0",10)||0,_best=0,_bd=Math.abs(TIME_INDICES[0]-_src);for(var _i=1;_i<TIME_INDICES.length;_i++){var _dd=Math.abs(TIME_INDICES[_i]-_src);if(_dd<_bd){_best=_i;_bd=_dd;}}_ti=_best;}_setTimeFrame(_ti,true);}
    else if(d.type==="4dpaper-lock-state"&&d.fig_id===FIG_ID)_setLocked(!!d.locked);
    else if(d.type==="4dpaper-lock-ack"&&d.fig_id===FIG_ID){if(d.status!=="ok")_setLocked(!_locked);}
    else if(d.type==="4dpaper-lock-all")_setLocked(!!d.locked);
    else if(d.type==="4dpaper-hide-lock-btn"){var w=document.getElementById("cs-lock-widget-__FIGSAFE__");if(w)w.style.display="none";var s=document.getElementById("cs-lock-sep-__FIGSAFE__");if(s)s.style.display="none";}
  });
  window.addEventListener("keydown",function(e){if(!_renderer||!_isHovered||_locked)return;var k=e.key.toLowerCase();if(k==="x")csSetView___FIGSAFE__([1,0,0],[0,0,1]);else if(k==="y")csSetView___FIGSAFE__([0,1,0],[0,0,1]);else if(k==="z")csSetView___FIGSAFE__([0,0,1],[0,1,0]);else if(k==="i")csSetView___FIGSAFE__([1,1,1],[0,0,1]);else if(e.key==="ArrowUp")csRotate___FIGSAFE__(0,-90);else if(e.key==="ArrowDown")csRotate___FIGSAFE__(0,90);else if(e.key==="ArrowLeft")csRotate___FIGSAFE__(-90,0);else if(e.key==="ArrowRight")csRotate___FIGSAFE__(90,0);if(e.key.startsWith("Arrow"))e.preventDefault();});'''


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
        "_cont=null, _meshActor=null, _controlsBound=false, _timeIdx=" + str(int(time_idx))
        + ", _timePlaying=false, _timeRaf=0, _timeLastTs=0, _pendingCam=null, "
        '_displayScalarName="__4dpaper_display__";\n'
        "  var ACTIVE_FIELD=" + _js(active_field) + ", FIELD_DATA=" + _js(field_data_b64 or {})
        + ", FIELD_RANGES=" + _js(field_ranges or {}) + ", TIME_DATA=" + _js(time_data)
        + ", TIME_LABELS=" + _js(list(time_labels)) + ", TIME_GLOBAL_RANGE=" + _js(time_ranges or {})
        + ", _decodedFieldData={}, _decodedTimeData={};\n"
    )

    lock_js = ""
    if show_lock_btn:
        lock_js = (
            '\n  function _setCamSyncStatus(state){var _cs=document.getElementById("cs-cam-sync-' + fig_id_safe + '");'
            'if(!_cs)return;'
            'if(state==="saving"){_cs.style.display="inline-block";_cs.textContent="Saving camera";_cs.style.background="rgba(74,158,255,0.18)";_cs.style.color="#9ecbff";return;}'
            'if(state==="ok"){_cs.style.display="inline-block";_cs.textContent="Camera synced";_cs.style.background="rgba(76,175,80,0.18)";_cs.style.color="#9be7a1";setTimeout(function(){_cs.style.display="none";},1200);return;}'
            'if(state==="error"){_cs.style.display="inline-block";_cs.textContent="Camera save failed";_cs.style.background="rgba(244,67,54,0.18)";_cs.style.color="#ffb3ad";setTimeout(function(){_cs.style.display="none";},1800);return;}'
            '_cs.style.display="none";}'
            '\n  var _origSendCam=_sendCam;'
            '_sendCam=function(r){_setCamSyncStatus("saving");_origSendCam(r);};'
            '\n  window.addEventListener("message",function(e){'
            'if(!e.data)return;var d=e.data;'
            'if(d.type==="4dpaper-camera-ack"&&(d.fig_id===FIG_ID||d.fig_id==="*")){'
            '_setCamSyncStatus(d.status==="ok"?"ok":"error");}});'
            '\n  (function(){var _lw=document.getElementById("cs-lock-widget-' + fig_id_safe + '");'
            'if(_lw)_lw.addEventListener("click",function(){var nv=!_locked;_setLocked(nv);'
            'parent.postMessage({type:"4dpaper-lock-toggle",fig_id:FIG_ID,locked:nv},"*");});'
            'parent.postMessage({type:"4dpaper-lock-query",fig_id:FIG_ID},"*");})();'
        )
    script = (
        f"<script>var TIME_INDICES = {_js(list(time_indices))};</script>\n"
        "<script>\n(function(){\n" + header + _TOPBAR_JS.replace("__FIGSAFE__", fig_id_safe)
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
