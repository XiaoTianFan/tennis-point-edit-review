import {el,box,row,line,button,small,select,tabs,list,table,heading,stamp,strings,measure,position} from './coach-ui.js';
import {actionLabel} from './coach-movement.mjs';
import {drawOverlay,drawCourt,drawElevation,loupe} from './coach-plots.js';
import {panels} from './coach-panel.js';
import {courtOptions} from './coach-stats.mjs';
import {boundsText,intervalText,replayBounds} from './coach-zones.mjs';
import {mapChecks,frameMaps} from './coach-map.js';
import {shotForm,splitAt} from './coach-form.js';

const get=id=>document.getElementById(id);
const clamp=(x,min,max)=>Math.min(max,Math.max(min,x));
function explanation(l,reason,rebound=false){
  const messages={
    camera:['Confirm court and net controls for 3D.','三维需确认球场和球网。'],
    moving:['Moving view · ground positions only on confirmed frames.','移动镜头 · 仅已确认帧可用地面位置。'],
    samples:['Need a bounce, 8+ flight samples and error bounds.','需落地、至少八个飞行样本及误差。'],
    depth:['Check feet or an independent airborne serve depth.','核对脚下位置或独立的腾空发球纵深依据。'],
    span:['Insufficient timing coverage.','时间覆盖不足。'],
    unstable:['Fit too sensitive to assumptions.','拟合对假设过于敏感。'],
    residual:['Projection error too large.','投影误差过大。'],
    contact:['Fitted path disagrees with the impact mark.','拟合轨迹与触拍标记冲突。'],
    edge:['No clear peak between samples.','样本之间没有明确顶点。'],
    reply:['Check an in-play bounce and link a reviewed reply with feet and contact in this view.','核对有效落地并关联同机位的已核回击，标出回击者脚下和触拍位置。'],
    clock:['Check both clocks and error bounds.','核对两拍时间与误差。'],
    scipy:['Install SciPy for flight fits.','三维拟合需要 SciPy。'],
    conflict:['Projection conflicts with the call or player end. Check the mark and map.','投影与判定或场地端冲突。请复查标记和标定。'],
    bounce:['Check the landing mark.','检查落点。'],
    off:['No fitted flight.','无飞行拟合。'],
    interrupted:['Net contact possible. No continuous flight estimate.','可能碰网，不做连续飞行估计。'],
    ground:['Mark at least four corners to preview.','标出四个角点预览。'],
    geometry:['Check left, right, near and far landmarks.','检查左右和近远端标记。'],
    coverage:['Add distributed floor marks on both sides.','两侧补充分散的地面标记。'],
    vertical:['Ground map only. Check both posts and centre strap.','仅可定位地面。检查两柱及网带。'],
    review:['Check all landmarks before confirming.','确认前检查所有标记。']
  };
  if(rebound&&reason==='samples')return l('Mark 7+ centres between bounce and next strike.','请在落地与回击之间标出至少七个球心。');
  if(rebound&&reason==='depth')return l('Too sensitive to distance from the feet.','对触拍离脚下位置的距离过于敏感。');
  return reason?l(...(messages[reason]||messages.off)):l('Conditional estimate · see sensitivity','条件估计 · 查看敏感性');
}
export async function openCoach({project,api,url,lang,time=0,assetId,readOnly=false,onExit,collection=null,
  chooser=null,where=null,ready=null,accessory=null}) {
  const dialog=get('coach'),{l,name}=strings(lang);
  const data=ready??await api('/api/coach');
  if(data.projectRevision!==project.revision)throw Error(l('Reload the changed project','请刷新已更改的工程'));
  const root=box('c-page'),nav=box('c-nav'),error=box('c-error'),status=box('c-flash');
  status.setAttribute('role','status');error.setAttribute('role','alert');error.hidden=true;
  const orbit={yaw:-.48,pitch:.59},checks=new Map();
  let targets='';
  let page='replay',mode='perspective',show=true,busy=false,dirty=false,stop,video,frame,overlay,active,side;
  let rangeMode='auto';
  let viewId=data.record.views.find(v=>v.assetId===assetId&&v.start<=time&&v.stop>time)?.id||data.record.views[0].id;
  let now=Number.isFinite(time)?time:0,unmount=()=>{};
  const getView=()=>ctx.data.record.views.find(v=>v.id===viewId);
  const asset=()=>project.assets.find(a=>a.id===getView().assetId);
  const players=data.record.lineup||project.players,doubles=!!data.record.lineup;
  const playerName=id=>ctx.data.record.profiles[id]?.name||players.find(p=>p.id===id)?.name||id;
  const flash=text=>{status.textContent=text;};
  function fail(e){error.textContent=e.message||String(e);error.hidden=false;}
  async function run(fn){
    if(busy)return;
    busy=true;error.hidden=true;
    const controls=[...nav.querySelectorAll('button:enabled,select:enabled')];
    for(const item of controls)item.disabled=true;
    try {await fn();}catch(e){fail(e);}finally{
      for(const item of controls)item.disabled=false;
      busy=false;
    }
  }
  async function save(record,publish=false){
    if(readOnly)throw Error(l('Read-only replay','只读回放'));
    flash(l('Saving…','保存中…'));
    // Do not lose edits or confirmations while the previous revision is being written.
    root.inert=true;
    try{
      ctx.data=await api('/api/coach',{action:'save',record,revision:ctx.data.revision});
      ctx.cache={};
      const recheck=ctx.data.record.shots.filter(s=>s.speedReview||s.cardReview||s.launchReview).length;
      dirty=false;
      if(!publish)flash(recheck?l('Saved · recheck speeds ','已保存 · 待核球速 ')+recheck:l('Saved','已保存'));
      if(publish){
        flash(l('Saving history…','正在存入历史…'));
        try{ctx.data=await api('/api/coach',{action:'publish',revision:ctx.data.revision});}
        catch(e){flash(l('Saved project only','仅保存至工程'));throw e;}
      }
    }finally{root.inert=false;}
  }
  function leave(){
    if(busy)return false;
    if(dirty&&!confirm(l('Discard unsaved changes?','放弃未保存的更改？')))return false;
    dirty=false;panel.clearDraft();flash('');return true;
  }
  function openShot(id,match=data.current?.id,at=null){
    if(collection&&match!==data.current.id){
      if(leave())collection.open(match,id);
      return;
    }
    const s=ctx.data.record.shots.find(k=>k.id===id);if(!s||!leave())return;
    viewId=s.viewId;now=Number.isFinite(at)?at:s.t;mode='perspective';render('replay');
  }
  const ctx={root,project,players,data,l,name,openShot,playerName,save,flash,run,readOnly,url,api,collection,
    navigate:target=>{if(leave())render(target);},
    saved:()=>{dirty=false;flash(l('Saved locally','已本地保存'));},
    changed:()=>{dirty=true;flash(l('Unsaved','未保存'));}};
  ctx.cache={};
  const panel=panels(ctx);
  if(where?.section)panel.section(where.section);
  const pages=[['replay',l('Replay','回放')],['map',l('Court map','球场标定')],['analysis',l('Analysis','分析')],
    ['compare',l('Compare','对照')],['profiles',collection?l('Trends','趋势'):l('Players','球员')]]
    .filter(([k])=>!readOnly||['replay','analysis','compare'].includes(k)||(collection&&k==='profiles'));
  function close(){if(!dialog.inert&&leave()&&(!readOnly||onExit))dialog.close();}
  function menu(){
    const node=el('select','project-menu');
    chooser.menu(node,id=>{
      if(busy)return;
      if(dirty&&!confirm(l('Discard unsaved changes?','放弃未保存的更改？')))return;
      chooser.open(id,{release,fail,flash,where:{page:page==='practice'?'profiles':page,section:panel.section()}});
    });
    return node;
  }
  function refreshReview(){
    const q=ctx.data.changes;
    const block=box('c-box c-stack c-review',heading(l('Review changed','复核发生变化')));
    root.append(block);
    if(!q||q.blocked==='identity'){
      block.append(line(l('Check players, source video and point IDs with your agent. Use a reconciled draft to continue.',
        '请与助手核对球员、原片和分号，使用核对后的草稿继续。')));
      return;
    }
    const describe=v=>v.map(k=>k==null?'—':project.players.find(p=>p.id===k)?.name||name(k)).join(' · ');
    const rows=q.differences.map(d=>{
      const order=d.kind==='order',clip=d.kind==='clip';
      const action=order?l('Order','顺序'):clip?l('Clip','片段')+' '+d.clip:
        d.fields.map(k=>({note:l('Note','备注'),counts:l('Counting','计分'),cause:l('Finish','结束'),
          player:l('Winner','得分方'),status:l('Review','复核')})[k]).join(' · ')||l('Review','复核');
      const detail=v=>order?'—':clip?[v[0],v[1]??'+'+v[2]].join(' → '):describe(v);
      return {values:[d.pointId||'—',action,detail(d.before),detail(d.now)]};
    });
    if(rows.length)block.append(table([l('Point','分'),l('Change','变化'),l('Before','原来'),l('Now','现在')],rows));
    else block.append(line(l('The saved review changed. Point labels agree.','复核记录有变，逐分标签一致。')));
    if(q.blocked){
      block.append(line(q.detail),line(l('Correct the edit, undo the last change or ask the agent to check the affected shots.',
        '请修正或撤销剪辑，也可以让助手检查相关击球。')));
      return;
    }
    const mark=el('input');mark.type='checkbox';
    const commit=button(l('Refresh analysis','更新分析'),()=>run(async()=>{
      if(!mark.checked)return;
      root.inert=true;
      try{
        ctx.data=await api('/api/coach',{action:'reconcile',projectRevision:project.revision,
          binding:q.binding,checked:true,revision:ctx.data.revision});
        ctx.cache={};dirty=false;
        flash(l('Analysis updated','已更新分析'));
        render(page);
      }finally{root.inert=false;}
    }),'primary');
    mark.onchange=()=>{commit.disabled=!mark.checked;};commit.disabled=true;
    block.append(small(l('Source and player IDs agree. Linked contacts fit within the new cuts. Recheck coaching notes after a change.',
      '原片与球员编号一致，关联拍仍在剪口内。更新后请复查建议。')),
      row(el('label','',mark,l('I checked these edits against the video','我已对照原片核对这些改动')),commit));
  }
  function render(next) {
    unmount();unmount=()=>{};ctx.resize=null;page=next;error.hidden=true;
    nav.replaceChildren(box('c-brand','COURTSIDE ',el('span','','/ COACH'),accessory?.()),
      tabs(pages,page,k=>{
        if(k!==page&&leave()){if(k==='analysis')panel.overview();render(k);}
      }),...(chooser?[menu()]:[]),status,
      readOnly&&!onExit?small(l('Offline replay','离线回放')):button(readOnly?l('← Sessions','← 返回列表'):l('← Back to edit','← 返回剪辑'),close));
    if(readOnly)nav.append(small(project.title));
    root.replaceChildren();dialog.scrollTop=0;
    if(ctx.data.stale) {
      refreshReview();
    }else if(page==='compare'||page==='analysis')unmount=panel[page]()||(()=>{});
    else if(page==='profiles'||page==='practice')panel[page]();
    else replay();
  }
  function replay(){
    const map=page==='map',a=asset(),derived=ctx.data.derived;
    const step=()=>1/Number(String(project.fps).split('/').reduce((x,y)=>Number(x)/Number(y)));
    // Playback follows one source clock across pans. Map editing stays inside
    // a single camera window. The timing editor owns the actual clip cuts.
    const windows=ctx.data.record.views.filter(v=>v.assetId===a.id).sort((a,b)=>a.start-b.start);
    const view=map?structuredClone(getView()):{start:0,stop:a.frames*step()};
    const single=map&&!!view.keyframes;
    const at=(t=now)=>Math.floor(t/step()+1e-7);
    now=clamp(now,view.start,view.stop-.001);
    const number=Math.max(at(),Math.ceil(view.start/step()-1e-7));
    let frameUpdate=()=>{};
    if(single){
      const saved=view.keyframes.find(k=>k.frame===number);
      view.marks=saved?.marks||{};view.confirmed=saved?.confirmed||false;
      delete view.keyframes;now=number*step();
    }
    const enabled=new Set(map?[view.id]:windows.map(v=>v.id));
    const inView=s=>enabled.has(s.viewId);
    const events=ctx.data.record.shots.filter(s=>inView(s)&&s.status!=='excluded').sort((a,b)=>a.t-b.t);
    const cues=ctx.data.record.cues.filter(inView);
    const left=box('c-left'),display=box('c-display'),tag=box('c-flag'),clock=el('span','c-time'),lanes=box('c-lanes'),body=box('c-replay');
    side=box('c-side');frame=box('c-frame');video=el('video');overlay=el('canvas');
    const media=video;
    media.src=url('/media/'+encodeURIComponent(a.id));media.playsInline=true;media.preload='auto';
    const pendingFrame=box('c-seek',small(l('Loading frame…','正在定位画面…')));
    frame.append(media,overlay,pendingFrame);display.append(frame);left.append(display);
    let assist,proposal=null;
    let activeMark='nearL',preview=ctx.data.maps[viewId],selected=null,updateSide=()=>{},updateCourt=()=>{},magnify=true;
    let timelineStart=-1,timelineEnd=0,cursors=[],editing=false,form=null,sourceView=getView(),seconds=20;
    if(single)preview=preview?.samples?.[number];
    stop=null;active=null;
    // Some decoders truncate seeks to integer microseconds. A nominal f/30
    // can then show frame f-1. Seek just inside the intended CFR frame while
    // retaining the original event time for edits, measurements and labels.
    function presentationTime(t){
      const dt=step(),n=Math.floor(t/dt+1e-7),pad=Math.min(.0001,.1*dt);
      return clamp(t,n*dt+pad,(n+1)*dt-pad);
    }
    function seek(t,play=false,until=null) {
      if(!play)media.pause();
      now=clamp(t,view.start,view.stop-.001);stop=until;
      media.currentTime=presentationTime(now);
      tick();
      if(play)media.play().catch(e=>{if(media===video&&e.name!=='AbortError')fail(e);});
    }
    const play=button('▷',()=>media.paused?seek(now>=view.stop-.025?view.start:now,true):media.pause(),'primary',l('Play / pause','播放 / 暂停'));play.classList.add('c-play');
    const slider=el('input');slider.type='range';slider.min=view.start;slider.max=view.stop;slider.step=.001;
    slider.setAttribute('aria-label',l('Source time','源片时间'));slider.oninput=()=>seek(+slider.value);
    const rate=select(l('Playback rate','倍速'),[.25,.5,.75,1,1.5,2].map(n=>[n,n+'×']),1,n=>media.playbackRate=+n);
    const sound=button(l('Audio on','原声开'),()=>{media.muted=!media.muted;sound.textContent=media.muted?l('Muted','静音'):l('Audio on','原声开');});
    const controls=row(button('−1',()=>seek(now-step()),'',l('Previous frame','上一帧')),play,
      button('+1',()=>seek(now+step()),'',l('Next frame','下一帧')),clock,slider,rate,sound);
    controls.classList.add('c-controls');left.append(controls,lanes);
    const viewMenu=select(l('Camera view','机位'),ctx.data.record.views.map(v=>[v.id,v.id]),viewId,k=>{
      if(!leave()){viewMenu.value=viewId;return;}
      viewId=k; now=getView().start;render(page);
    });
    const path=button('',()=>{show=!show;updatePath();tick();});
    function updatePath(){path.textContent=show?l('Hide trail','隐藏轨迹'):l('Show trail','显示轨迹');}
    updatePath();
    const zoom=select(l('Timeline span','时间轴范围'),[8,20,60].map(n=>[n,l('Timeline ','时间轴 ')+n+'s']),seconds,n=>{
      seconds=Number(n);timeline();tick();
    });
    const replayPoint=button(l('Replay point','回放本分'),()=>{},'primary');
    replayPoint.hidden=true;
    const additional=row(!map?replayPoint:null,viewMenu,zoom,box('grow'),tag,!map?path:null);
    additional.classList.add('c-block');left.append(additional);
    const pointIds=[...new Set(events.map(s=>s.pointId))];
    if(!map&&pointIds.length){
      const pointMenu=select(l('Jump to point','跳到本分'),[['',l('Jump to point','跳到本分')],...pointIds.map(k=>[k,k])],'',k=>{
        pointMenu.value='';if(k&&(!editing||leave())){form?.cancel();const first=events.find(s=>s.pointId===k);seek(first.t);}
      });
      additional.insertBefore(pointMenu,viewMenu);
    }
    const coachNote=box('c-note c-block');if(!map)left.append(coachNote);
    body.append(left,side);root.append(body);
    const rows=table([l('Time','时间'),l('Point','分'),l('Player','球员'),l('Shot','击球'),l('Result','结果'),l('Evidence','证据')],
      events.map(s=>({id:s.id,action:()=>{if(!editing||leave()){form?.cancel();seek(s.t);updateSide();dialog.scrollTop=0;}},
        values:[stamp(s.t),s.pointId,playerName(s.player),[...new Set([name(s.stroke),name(s.phase)])].join(' · '),s.status==='reviewed'?name(s.result):name(s.status),s.evidence],wrap:5})));
    if(!map)root.append(events.length?rows:line(l('No shots recorded. Ask the agent to chart a point or mark a contact here.','暂无击球记录。请让助手逐拍标注，或在此手动记录。')));
    rows.style.position="relative";
    const tr=Array.from(rows.querySelectorAll('tbody tr'));
    const byId=new Map(events.map((s,i)=>[s.id,i]));
    const replies=new Map(events.filter(s=>s.replyTo).map(s=>[s.replyTo,s]));
    const steps=events.flatMap(s=>(s.footwork||[]).map(m=>[m.t,playerName(m.player)+' · '+name(m.kind)]));
    const moves=events.map(s=>s.responseMove).filter(m=>m?.t!=null)
      .map(m=>[m.t,playerName(m.player)+' · '+actionLabel(m,name)]);
    function timeline() {
      const span=Math.min(view.stop-view.start,seconds);
      timelineStart=clamp(now-span/2,view.start,view.stop-span);timelineEnd=timelineStart+span;
      const percent=t=>100*(t-timelineStart)/span+'%';
      const lane=(title,color,items,pause=false)=>{
        const rail=box('');rail.style.setProperty('--mark',color);
        for(const [t,description] of items)if(t>=timelineStart&&t<=timelineEnd){
          const b=button('',()=>pause?seek(t):seek(Math.max(view.start,t-.28),true,t+.55),'',stamp(t)+' · '+description);
          b.style.left=percent(t);rail.append(b);
        }
        const cursor=el('i');rail.append(cursor);cursors.push(cursor);
        return box('c-lane',title,rail);
      };
      cursors=[];
      const rails=[lane(l('Contacts','触拍'),'#d7ef64',events.map(s=>[s.t,playerName(s.player)+' · '+name(s.stroke)])),
        lane(l('Bounces','落地'),'#79d8ed',events.filter(s=>s.bounce).map(s=>[s.bounce[0],s.pointId]))];
      const laterBounces=events.filter(s=>s.secondBounce).map(s=>[s.secondBounce[0],s.pointId+' · '+l('Second bounce','二次落地')]);
      if(laterBounces.length)rails.push(lane(l('Bounce 2','二次落地'),'#c799ff',laterBounces,true));
      if(steps.length)rails.push(lane(l('Footwork','脚步'),'#fbc392',steps,true));
      if(moves.length)rails.push(lane(l('Movement','移动'),'#89dfd5',moves,true));
      for(const kind of ['hit','bounce','shoes','voice','net','crowd','commentary','other']){
        const marks=cues.filter(s=>s.kind===kind).map(s=>[s.t,s.evidence]);
        if(marks.length)rails.push(lane('♪ '+name(kind),'#c799ff',marks));
      }
      lanes.replaceChildren(...rails);
    }
    function tick(){
      if(media!==video)return;
      // A browser can change currentTime while still showing the old image.
      // Mask it and block placement until the requested picture is available.
      const pending=media.seeking||media.readyState<2;
      if(frame.getAttribute('aria-busy')!==String(pending)){
        frame.setAttribute('aria-busy',String(pending));
        pendingFrame.hidden=!pending;
      }
      if(!map){
        sourceView=windows.find(v=>v.start<=now&&v.stop>now);
        if(sourceView&&sourceView.id!==viewId){viewId=sourceView.id;viewMenu.value=viewId;}
      }
      clock.textContent=stamp(now);slider.value=now;
      if(timelineStart<0||now<timelineStart||now>timelineEnd)timeline();
      for(const cursor of cursors)cursor.style.left=100*(now-timelineStart)/(timelineEnd-timelineStart)+'%';
      let lo=0,hi=events.length;
      const moving=sourceView?.moving||!!sourceView?.keyframes;
      const numberNow=at();
      while(lo<hi){const mid=(lo+hi)>>1;if(at(events[mid].t)<=numberNow)lo=mid+1;else hi=mid;}
      let current=events[lo-1];
      if(current?.viewId!==sourceView?.id)current=null;
      if(current&&now>Math.max(current.t+3,(current.secondBounce?.[0]||current.bounce?.[0]||0)+.5,
        (current.footwork?.at(-1)?.t||0)+.18)&&!replies.has(current.id))current=null;
      if(current!==active) {
        tr[byId.get(active?.id)]?.classList.remove('active');
        active=current;
        const node=tr[byId.get(active?.id)];
        if(node){
          node.classList.add('active');
          if(node.offsetTop<rows.scrollTop+36||node.offsetTop+node.offsetHeight>rows.scrollTop+rows.clientHeight)
            rows.scrollTop=node.offsetTop-rows.clientHeight/2;
        }
        if(!editing&&!map)updateSide();
      }
      const reference=sourceView?.referenceStart;
      const point=active?active.pointId+' · '+playerName(active.player):sourceView?.id||a.id;
      tag.textContent=point+(reference!=null?'  /  '+l('Source ','源片 ')+stamp(reference+now-sourceView.start):'');
      tag.title=tag.textContent;
      tag.hidden=map;
      const offer=map&&assist?.onFrame()?proposal?.xy:null;
      const atMap=!single||at()===number;
      drawOverlay(overlay,a,map?null:form?.item||active,now,map&&atMap?view:null,activeMark,show,preview,
        ctx.data.landmarks[view.supports],offer,step(),moving);
      form?.draw(now);
      if(map&&magnify&&atMap)loupe(overlay,media,a,offer||view.marks[activeMark]);
      if(map)frameUpdate();
      updateCourt();
    }
    const frames=typeof media.requestVideoFrameCallback==='function';
    let frameHandle=null;
    function cancelFrame(){
      if(frameHandle==null)return;
      if(frames)media.cancelVideoFrameCallback(frameHandle);
      else cancelAnimationFrame(frameHandle);
      frameHandle=null;
    }
    function schedule(){
      cancelFrame();
      if(media===video&&!media.paused)
        frameHandle=frames?media.requestVideoFrameCallback(loop):requestAnimationFrame(loop);
    }
    function loop(_,metadata){
      frameHandle=null;
      if(media!==video||media.paused)return;
      if(media.seeking){schedule();return;}
      // Use the presentation timestamp of the rendered video frame. Reading
      // the separate audio clock can move the overlay ahead under load.
      // The browser rounds PTS to microseconds. Normalise playback only,
      // leaving the event clock and manual seeks at their original precision.
      now=metadata?Math.round(metadata.mediaTime/step())*step():media.currentTime;
      if(now>=Math.min(view.stop,stop??Infinity)){seek(Math.min(view.stop,stop??Infinity)-.001);return;}
      tick();schedule();
    }
    media.onplay=()=>{play.textContent='Ⅱ';tick();schedule();};
    media.onpause=()=>{play.textContent='▷';cancelFrame();tick();};
    media.onended=()=>{now=view.stop-.001;tick();};
    media.onloadedmetadata=()=>{media.currentTime=presentationTime(now);resize();};
    media.onseeking=media.onloadeddata=media.oncanplay=()=>tick();
    media.onseeked=()=>{tick();schedule();};
    media.onerror=()=>fail(Error(l('Source video unavailable','无法读取源视频')));
    function resize(){
      if(media!==video)return;
      const ratio=a.width/a.height;
      display.style.aspectRatio=ratio;
      frame.style.width=Math.min(display.clientWidth,display.clientHeight*ratio)+'px';
      tick();
    }
    ctx.resize=resize;
    unmount=()=>{cancelFrame();media.pause();media.onerror=null;
      media.onplay=media.onpause=media.onended=media.onseeking=media.onloadeddata=media.oncanplay=null;
      media.onloadedmetadata=null;media.onseeked=null;media.removeAttribute('src');media.load();video=null;};
    if(map)mapping();else viewer();
    resize();
    function viewer(){
      overlay.onclick=()=>play.click();
      const chart=el('canvas','c-court'),mini=el('canvas'),detail=box('c-info'),hint=line(''),info=box('c-mini',mini,detail);
      const elevation=el('canvas','c-elevation');
      const crossing=button(l('Seek to net','跳至过网'),()=>{const f=derived[active?.id]?.flight;if(f?.path)seek(f.crossing);},'link');
      const peak=button(l('Seek to peak','跳至顶点'),()=>{const mark=derived[active?.id]?.rise||active?.rebound;if(mark?.t)seek(mark.t);},'link');
      const scaleLabel=small('');
      const interval=button(l('Watch net window','回看过网时段'),()=>{
        const mark=derived[active?.id]?.netInterval;
        if(mark)seek(Math.max(active.t,active.t+mark.window[0]-.18),true,
          Math.min(active.bounce[0],active.t+mark.window[1]+.16));
      },'link c-watch-net');
      const scale=row(scaleLabel,box('grow'),crossing,interval,peak);
      const buttons=box(''),dataPanel=box('c-detail'),actions=row();
      const reset=()=>{orbit.yaw=-.48;orbit.pitch=.59;tick();};
      chart.tabIndex=0;
      chart.setAttribute('aria-label',l('Rotate court with arrow keys or drag. Home resets.','拖动或方向键旋转，Home 复位。'));
      chart.onkeydown=e=>{
        if(e.key==='Home')reset();
        else if(e.key.startsWith('Arrow')){
          e.preventDefault();e.stopPropagation();
          orbit.yaw+=(e.key==='ArrowLeft'?-1:e.key==='ArrowRight'?1:0)*.13;
          orbit.pitch=clamp(orbit.pitch+(e.key==='ArrowUp'?.09:e.key==='ArrowDown'?-.09:0),.15,1.56);
          tick();
        }
      };
      let start;
      chart.onpointerdown=e=>{if(mode==='top')return;chart.setPointerCapture(e.pointerId);start=[e.clientX,e.clientY,orbit.yaw,orbit.pitch];};
      chart.onpointermove=e=>{
        if(!chart.hasPointerCapture(e.pointerId))return;
        orbit.yaw=start[2]+(e.clientX-start[0])*.01;
        orbit.pitch=clamp(start[3]+(start[1]-e.clientY)*.008,.15,1.56);tick();
      };
      chart.ondblclick=reset;
      const rotate=row(small(l('Drag to rotate','拖动旋转')),box('grow'),button(l('Reset view','复位'),reset,'link'));
      const optionsFor=(s,d)=>s&&targets?courtOptions(d?.feet,d?.opponent,s.phase,s.form,+targets):null;
      const targetMenu=select(l('Angle guide','角度参考'),[['',l('Off','关闭')],
        ['11.885',l('Baseline corners','两侧底角')],['6.4',l('Service line corners','两侧发球线角')]],
        targets,v=>{targets=v;updateSide();tick();});
      const angleNote=small('');
      const anglePanel=box('c-options',row(small(l('Angle guide','角度参考')),targetMenu,box('grow')),angleNote);
      const rangeTool=button('',()=>{
        rangeMode=({auto:'all',all:'off',off:'auto'})[rangeMode];updateSide();tick();
      },'link c-range-tool');
      rangeTool.title=l('Tested floor areas · auto shows missing dots only','地面敏感范围 · 自动仅显示无坐标的标记');
      const legend=row(el('span','c-hit','● '+(doubles?l('Hitting pair','击球方'):l('Hitter','击球者'))),
        el('span','c-other','● '+l('Opponent','对方')),el('span','c-highlight','● '+l('Ball','球')),
        small(doubles?l('Ring on hitter · dashes by player','圈出击球者 · 虚线按人关联'):l('Dashes to next positions','虚线到下一站位')),rangeTool);
      legend.classList.add('c-legend');
      const footwork=box('c-supports');
      const tools=[buttons,chart,rotate,elevation,scale,legend,footwork,anglePanel,info,hint,actions,dataPanel];
      side.append(...tools);
      function edit(s){
        media.pause();
        try{
          form=shotForm(ctx,{s,now:()=>now,overlay,asset:a,step:step(),view:sourceView,events,seek,tick,
            magnify:xy=>loupe(overlay,media,a,xy),
            cancel:()=>{
              editing=dirty=false;flash('');error.hidden=true;form=null;overlay.style.cursor='';overlay.onclick=()=>play.click();
              side.replaceChildren(...tools);updateSide();tick();
            },
            submit:draft=>run(async()=>{await save(draft);render('replay');})
          });
          editing=true;replayPoint.hidden=true;side.replaceChildren(form.editor);tick();
        }catch(e){fail(e);}
      }
      updateSide=()=>{
        const s=active,d=derived[s?.id],f=d?.flight,rise=d?.rise;
        const bands=replayBounds(d,true);
        rangeTool.hidden=mode==='height'||!bands.length;
        rangeTool.textContent='▱ '+l('Areas','区域')+' · '+({auto:l('auto','自动'),all:l('all','全部'),off:l('off','关闭')})[rangeMode];
        const areaName={contact:l('Contact area','触拍范围'),feet:l('Stance area','站位范围'),bounce:l('Landing area','落地范围')};
        const measured=s?.status==='reviewed'&&d?.bounceStatus!=='conflict'?s?.rebound:null;
        const rebound=measured||rise;
        peak.hidden=!rebound?.t;
        const marks=s?.footwork||[],details=mode==='detail';
        footwork.hidden=!marks.length;
        footwork.replaceChildren();
        if(marks.length){
          const strip=row(small(l('Footwork','脚步')));
          const values=marks.map((m,i)=>{
            const sample=d?.footwork?.[i],number=i+1;
            const label=number+' · '+playerName(m.player)+' · '+name(m.kind);
            const seekStep=()=>seek(m.t);
            const b=button(number+' '+name(m.kind),seekStep,'',label+' · '+stamp(m.t));
            b.dataset.frame=at(m.t);
            strip.append(b);
            const elapsed=sample?.elapsed!=null?'+'+sample.elapsed.toFixed(2)+' ± '+(Math.ceil(sample.bound*100-1e-7)/100).toFixed(2)+' s':
              sample?.bound?l('Overlap','时间窗重叠'):'—';
            const where=sample?.xy?position(sample.xy):name(sample?.status??'unknown');
            const btn=button('',seekStep,'c-plant',label+' · '+stamp(m.t));
            btn.dataset.frame=at(m.t);
            btn.append(el('span','',number+' · '+m.player+'  '+name(m.kind)),el('span','',stamp(m.t)),el('span','',elapsed));
            const shift=sample?.shift?'   ±   '+sample.shift.map(x=>x.toFixed(2)).join(', ')+' m':'';
            return box('c-step-data',btn,small(where+shift));
          });
          if(details)footwork.append(box('c-step-data',
            box('c-plant',small(l('Player · Step','球员 · 脚步')),small(l('Time','时间')),small(l('After hit','触拍后'))),
            ...values),small(l('Visible supports · position ± tested shift','可见支撑点 · 站位 ± 测试偏移')));
          else footwork.append(strip);
        }
        buttons.replaceChildren(tabs([['perspective',l('3D court','三维球场')],['top',l('Overhead','俯视')],['height',l('Height','高度')],['detail',l('Shot data','击球数据')]],
          mode,k=>{mode=k;updateSide();tick();}));
        chart.hidden=mode==='height'||mode==='detail';legend.hidden=info.hidden=mode==='detail';
        rotate.hidden=mode!=='perspective';dataPanel.hidden=mode!=='detail';
        anglePanel.hidden=mode!=='top'||doubles;angleNote.hidden=!targets;
        const opt=optionsFor(s,d);
        angleNote.textContent=opt?l('Receiver vs bisector ','接球者相对角平分线 ')+(opt.offset>0?'+':'')+measure(opt.offset)+
          l(' · + right from their view. Gold lines start at the hitter’s feet. Change the target depth to see how the guide moves.',
            ' · 正为接球者自己的右侧。金色参考线从击球者脚下出发，可更改目标深度观察位置变化。'):
          l('Choose a ground drive in a rally or serve +1 with both players marked behind their service lines.',
            '选择相持或发球后第一拍的落地抽击。两人须在各自发球线后且有站位标记。');
        chart.tabIndex=mode==='top'?-1:0;
        chart.setAttribute('aria-label',mode==='top'?l('Court from above','球场俯视')+(targets?' · '+angleNote.textContent:''):
          l('Rotate court with arrow keys or drag. Home resets.','拖动或方向键旋转，Home 复位。'));
        elevation.hidden=scale.hidden=mode!=='height';crossing.disabled=!f?.path;
        const net=d?.netInterval,impact=d?.impactInterval;
        interval.hidden=!net;crossing.hidden=!f?.path;
        scaleLabel.textContent=(net||impact)&&!rise?.path?
          l('Tested ranges · separate baselines','测试范围 · 各自基准'):
          l('Height vs depth · BL baseline · SL service','高度与纵深 · BL 底线 · SL 发球线');
        elevation.setAttribute('aria-label',(net||impact?
          l('Impact range ','触拍范围 ')+intervalText(impact)+l(' · Net margin ',' · 过网余量 ')+intervalText(net?.margin):
          l('Flight height, approximate margin ','轨迹高度，估计过网余量 ')+measure(f?.clearance))+
          (rise?.m?' · '+name('rebound')+' ≈ '+measure(rise.m):rise?.stage?(' · '+name(rise.stage)):''));
        mini.hidden=mode==='top';info.style.gridTemplateColumns=mode==='top'?'1fr':'40% 1fr';
        const spin=s?.spin&&s.spin!=='unknown'?name(s.spin)+(s.spinBasis==='tentative'?' ?':''):null;
        const fields=s?[[l('Hitter','击球者'),playerName(s.player)],[name('stroke'),[name(s.stroke),name(s.form),spin].filter(x=>x&&x!==name('unknown')&&x!=='—').join(' · ')||name('unknown')],
          impact?[l('Height range','触拍范围'),intervalText(impact)]:[l('Height ≈','触拍高度 ≈'),measure(f?.contact?.[2])],
          net?[l('Margin range','余量范围'),intervalText(net.margin)]:[l('Net margin ≈','过网余量 ≈'),measure(f?.clearance)],
          [l('Landing x, y','落点 x, y'),position(d?.bounce)],s.phase==='serve'?[
            s.serveSpeed?.method==='display'?l('Launch · board','初速 · 屏显'):
            !s.serveSpeed||s.serveSpeed.method==='radar'?l('Launch','发球初速'):l('Launch ≈','发球初速 ≈'),
            s.serveSpeed?Math.round(s.serveSpeed.kph)+' km/h':'—']:
            [l('Flight avg ≈','飞行均速 ≈'),f?.flightMeanKph?Math.round(f.flightMeanKph)+' km/h':'—']]:[];
        const card=s?.card,trial=s?.launchCheck;
        if(card&&s.serveSpeed?.method!=='display')fields.push([
          card.timing==='flight'?l('Avg · screen','均速 · 屏显'):card.timing==='launch'?l('Launch · screen','初速 · 屏显'):l('Screen','屏显'),
          card.value+' '+card.unit]);
        if(rebound?.m)fields.push([name('rebound')+(measured?'':' ≈'),measure(rebound.m)]);
        if(rise?.stage==='rising')fields.push([name('reboundStage'),name('rising')+' ≈']);
        if(s?.secondBounce){
          const span=d?.secondInterval;
          fields.push([l('Bounce 2','二次落地'),span?(span.before+span.after).toFixed(2)+' ± '+
            (Math.ceil(span.bound*100-1e-7)/100).toFixed(2)+' s':stamp(s.secondBounce[0])+' · '+l('video','视频')]);
        }
        detail.replaceChildren(heading(l('Shot data','击球数据')),s?list(fields):line(l('Select a contact below.','选择下方触拍。')));
        hint.textContent=s?(f?.depthSource==='serveDepth'&&f?.path?name('serveDepth')+' · ':'')+
          explanation(l,d?.bounceStatus==='conflict'?'conflict':f?.reason)+' · '+name(s.status):l('Play or seek to a contact.','播放或定位至触拍。');
        const range=x=>x?x.map(v=>v.toFixed(2)).join(' – ')+' m':'—';
        const shapeBand=([low,mid,high])=>{
          const cm=x=>(x>0.005?'+':'')+Math.round(100*x);
          return cm(mid)+' cm ('+cm(low)+' … '+cm(high)+')';
        };
        dataPanel.replaceChildren(...s?[heading(s.id),list([...fields,
          [name('spinBasis'),spin?name(s.spinBasis??'inferred'):name('unknown')],
          [name('netTouch'),name(s.netTouch??'unknown')],[name('side'),name(s.side)],[name('attempt'),s.attempt],[l('Contact x, y ≈','触拍 x, y ≈'),position(f?.contact)],
          [l('Landing check','落点检查'),name(d?.bounceStatus)],
          [l('Ground sensitivity','落地敏感性'),measure(d?.bounceSensitivity)],
          ...bands.map(({field,band})=>[areaName[field],boundsText(band)]),
          ...(s.secondBounce?[[l('Second bounce x, y','二次落地 x, y'),position(d?.secondBounce)],
            [l('Second bounce check','二次落地检查'),name(d?.secondBounceStatus)],
            [l('Second bounce sensitivity','二次落地敏感性'),measure(d?.secondBounceSensitivity)]]:[]),
          ...(d?.bounceShift?[[l('Landing shifts · x, y','落点偏移 · 横、纵'),d.bounceShift.map(x=>measure(x)).join(', ')]]:[]),
          ...(d?.feetShift?[[l('Foot shifts · x, y','站位偏移 · 横、纵'),d.feetShift.map(x=>measure(x)).join(', ')]]:[]),
          ...(f?.contactXRange?[[l('Contact x range','触拍横向范围'),range(f.contactXRange)]]:[]),
          ...(s.phase==='serve'?[[l('Serve source','发球依据'),name(s.serveSpeed?.method)],
          [l('Launch range','初速范围'),s.serveSpeed?.range?
            Math.floor(s.serveSpeed.range[0])+' – '+Math.ceil(s.serveSpeed.range[1])+' km/h':'—'],
          [name('flightMeanKph'),f?.flightMeanKph?Math.round(f.flightMeanKph)+' km/h':'—']]:[]),
          ...(card?[[card.source,card.value+' '+card.unit+(card.t==null?'':' · '+stamp(card.t))]]:[]),
          ...(s.responseMove?[[playerName(s.responseMove.player),actionLabel(s.responseMove,name)]]:[]),
          ...(trial?[[l('Test only ≈','仅供核对 ≈'),Math.round(trial.kph)+' ('+Math.floor(trial.range[0])+
            ' – '+Math.ceil(trial.range[1])+') km/h']]:[]),
          ...(net?[[l('Net window after hit','触拍后过网时段'),intervalText(net.window,' s')],
            [l('Window samples','局部样本数'),net.samples],[l('Largest gap','最大间隔'),measure(net.gap,' s')],
            [l('Local holdout P80','局部留出误差 P80'),measure(net.heldP80Px,' px')]]:[]),
          ...(f?.path?[[l('Contact sensitivity','触拍高度敏感性'),range(f.heightRange)],[l('Margin sensitivity','过网余量敏感性'),range(f.marginRange)]]:[]),
          [name('depthSource'),name(f?.depthSource)],[l('Flight samples used','采用的球心'),f?.samplesUsed!=null?
            f.samplesUsed+' / '+s.track.length:'—'],
          ...(s.serveDepth?[[name('serveDepth'),measure(s.serveDepth.m)],[l('Depth scenarios','纵深范围'),range(s.serveDepth.range)]]:[]),
          [l('Held-out RMS','留出均方根'),measure(f?.holdoutPx,' px')],[l('Hitter feet','脚下位置'),position(d?.feet)],
          [l('Contact residual','触拍残差'),measure(d?.contactResidualPx,' px')],
          ...(rebound?[[name('reboundMethod'),measured?name('documented'):rise.stage?name('estimated'):'—'],
            [l('Peak sensitivity','顶点敏感性'),range(rise?.heightRange)],
            [l('Rebound held-out RMS','反弹留出均方根'),measure(rise?.holdoutPx,' px')]]:[]),
          ...(doubles?players.filter(p=>p.id!==s.player).map(p=>[playerName(p.id),
            d?.positionIssues?.[p.id]?name(d.positionIssues[p.id]):position(d?.positions?.[p.id])]):
            [[l('Opponent','对手'),position(d?.opponent)]]),[name('result'),name(s.result)],[name('confidence'),name(s.confidence)],
          [name('balance'),name(s.balance)],[name('pressure'),name(s.pressure)]]),
          s.speedReview||s.cardReview||s.launchReview?el('p','c-note',l('Inputs changed. A speed reading needs review.',
            '依据已变化。原球速需重新核对。')):null,
          line(l('Metres from net centre. Ranges show sensitivity to assumptions.','坐标以网中心为原点。区间表示假设敏感性。')),
          impact?line(l('Impact uses the ball pixel and alternative depths.','触拍高度由球心标记与不同纵深假设推得。')):null,
          net?line(l('Margin tests observed ball motion at possible net crossings. The range can miss the true value.',
            '余量用可能过网时段附近的实测球心估算，实际值可能超出所示范围。')):null,
          f?.shape?el('details','',el('summary','',l('How much does the path curve?','球路弯曲多少？')),
            list([[l('Above reference ≈','高于参照 ≈'),shapeBand(f.shape.liftM)],
              [l('Left of reference ≈','偏向左侧 ≈'),shapeBand(f.shape.bowM)]]),
            line(l('Halfway along the ground distance, facing the target. Compare a flight with the same endpoints, time and drag under gravity alone. A range spanning zero leaves the direction unsettled. Check swing and rebound before judging spin.',
              '沿球路面向目标，在水平路程中点比较。参照轨迹保留端点、时间、重力与阻力。敏感区间跨零时方向不确定。判断旋转还需核对挥拍与弹跳。'))):null,
          rise?.reason?line(l('Rebound · ','反弹 · ')+explanation(l,rise.reason,true)):null,
          el('p','',s.evidence),line([s.pressureEvidence,s.movementEvidence,s.responseMove?.evidence,s.spinEvidence,s.continuity,s.gap,s.serveDepth?.basis,s.serveSpeed?.audit,trial?.audit,measured?.basis].filter(Boolean).join(' ')),s.note?el('p','c-note',s.note):null].filter(Boolean):[]);
        const caption=s?.note||s?.evidence;
        coachNote.replaceChildren(...(caption?[small(s.id+' · '+name(s.phase)+' · '+name(s.stroke)+' · '+name(s.result)),
          el('p','',caption),small(ctx.data.record.pointNotes?.[s.pointId]||'')]:[line(l('Pick a contact below or play a sound marker to review it.','点击下方触拍或声音标记回看。'))]));
        const controls=[];
        if(card?.t!=null)controls.push(button(l('Speed graphic','球速显示')+' · '+stamp(card.t),()=>seek(card.t),'link'));
        const move=s?.responseMove;
        if(move?.t!=null)controls.push(button(playerName(move.player)+' · '+name(move.action)+' · '+stamp(move.t),()=>seek(move.t),'link'));
        if(s?.secondBounce)controls.push(button(l('Bounce 2','二次落地')+' · '+stamp(s.secondBounce[0]),
          ()=>seek(s.secondBounce[0]),'link'));
        if(s&&s.status==='reviewed'&&ctx.data.current.rows.some(r=>r.id===s.id))
          controls.push(button(l('Trace rally','查看回合'),()=>{if(leave()){panel.trace(s);render('analysis');}},'link'));
        if(!readOnly){
          if(s)controls.push(button(l('Edit shot','修改击球'),()=>edit(s)));
          controls.push(button(l('+ Mark contact','＋ 标记触拍'),()=>edit(null)));
        }
        replayPoint.hidden=!s;
        if(s)replayPoint.onclick=()=>{
          const point=events.filter(q=>q.pointId===s.pointId);
          const clips=project.clips.filter(c=>c.kind!=='hold'&&c.assetId===a.id&&c.pointId===s.pointId).sort((a,b)=>a.inFrame-b.inFrame);
          const clip=project.clips.find(c=>c.kind!=='hold'&&c.assetId===a.id&&c.pointId===s.pointId&&c.inFrame*step()<=s.t&&s.t<c.outFrame*step());
          // Never include unassigned gaps inside the source.
          if(clip){
            let lo=clip.inFrame,hi=clip.outFrame;
            for(let i=clips.length-1;i>=0;i--)if(clips[i].outFrame===lo)lo=clips[i].inFrame;
            for(const c of clips)if(c.inFrame===hi)hi=c.outFrame;
            seek(lo*step(),true,hi*step());
          }else seek(point[0].t-1,true,(point.at(-1).secondBounce?.[0]||point.at(-1).bounce?.[0]||point.at(-1).t)+1.6);
        };
        actions.replaceChildren(...controls);
      };
      updateCourt=()=>{
        if(!footwork.hidden)for(const b of footwork.querySelectorAll('button[data-frame]')){
          const on=Number(b.dataset.frame)===at();
          if(b.classList.contains('active')!==on)b.classList.toggle('active',on);
        }
        if(editing||mode==='detail')return;
        const d=derived[active?.id],post=sourceView?.supports==='singles'?5.029:6.399,reply=replies.get(active?.id);
        // Motion arrows require two observations in the same camera coordinates.
        const next=reply&&reply.viewId===active.viewId&&reply.player!==active.player?derived[reply.id]:null;
        const pair=doubles&&active?{players,hitter:active.player}:null;
        let t=Math.max(now,active?.t??0);
        if(active?.bounce&&at(active.bounce[0])===at())t=Math.max(t,active.bounce[0]);
        const bands=rangeMode==='off'?[]:replayBounds(d,rangeMode==='all');
        if(mode==='height')drawElevation(elevation,d?.flight,t,post,l,d?.rise,d);
        else drawCourt(chart,d,t,orbit,mode==='top',post,next,mode==='top'?optionsFor(active,d):null,pair,step(),bands);
        if(mode!=='top')drawCourt(mini,d,t,orbit,true,post,next,null,pair,step(),bands);
      };
      updateSide();
    }
    function mapping(){
      overlay.style.cursor='crosshair';overlay.tabIndex=0;
      overlay.setAttribute('aria-label',l('Court anchors. Arrow keys nudge selected point.','球场锚点，方向键微调。'));
      const keys=['nearL','nearR','farL','farR','nearSL','nearSR','farSL','farSR','nearT','farT',
        'nearC','farC','leftTop','leftFoot','strapTop','strapFoot','rightTop','rightFoot','nearDL','nearDR','farDL','farDR'];
      const area=box('c-maplist'),quality=box(''),summary=small(''),title=heading(''),undo=[];
      const glass=button(l('Loupe','放大镜'),()=>{magnify=!magnify;glass.setAttribute('aria-pressed',String(magnify));tick();});
      glass.setAttribute('aria-pressed','true');additional.append(glass);
      const support=select(l('Supports','支柱'),[['doubles',l('Doubles posts','双打网柱')],['singles',l('Singles sticks','单打支柱')]],
        view.supports,k=>{remember();view.supports=k;changed();});
      support.disabled=doubles||single;
      function clearProposal(){assist.reset();proposal=null;}
      assist=mapChecks({view,revision:project.revision,checks,l,name,api,run,media,seek,time:()=>now,single,
        show(item){proposal=item;if(item)activeMark=item.key;draw();},
        apply(key,xy){remember();view.marks[key]=xy;changed(true);}
      });
      const stable=()=>media.paused&&!media.seeking&&media.readyState>=2;
      const ready=()=>(!single||at()===number)&&stable();
      const commit=async next=>{
        const draft=structuredClone(ctx.data.record);
        draft.views[draft.views.findIndex(v=>v.id===viewId)]=next;
        await save(draft);render('map');
      };
      const pan=frameMaps({ctx,view,events,at,number,step:step(),leave,seek,commit,ready,stable,dirty:()=>dirty,
        load:n=>{now=n*step();render('map');},
        apply:marks=>{remember();view.marks=marks;changed();}
      });
      const persist=confirmed=>run(async()=>{
        if(!ready())return;
        if(confirmed&&!single&&assist.warn()&&!confirm(l('The court moved in this view. A fixed map can misplace shots. Confirm anyway?',
          '本机位出现移动，固定标定可能导致落点错误。仍要确认吗？')))return;
        await pan.save(confirmed);
      });
      const saveMap=button(l('Save draft','保存草稿'),()=>persist(false));
      const confirmMap=button(l('Confirm map','确认标定'),()=>persist(true),'primary');
      const remove=button(l('Remove point','移除标记'),()=>{remember();delete view.marks[activeMark];changed();});
      const back=button(l('Undo','撤销'),()=>{if(undo.length){Object.assign(view,undo.pop());support.value=view.supports;changed();}});
      function remember(){undo.push(structuredClone(view));if(undo.length>60)undo.shift();}
      frameUpdate=()=>{
        pan.refresh();
        saveMap.disabled=!ready();
        confirmMap.disabled=!ready()||!['review','vertical',null,'moving'].includes(preview?.reason)||!preview?.preview;
        if(single){
          assist.node.hidden=area.hidden=quality.hidden=!ready();
          remove.disabled=!ready()||!view.marks[activeMark];back.disabled=!ready()||!undo.length;
          overlay.style.cursor=ready()?'crosshair':'default';
        }
      };
      function draw(){
        title.textContent=name(activeMark);
        remove.disabled=!view.marks[activeMark];back.disabled=!undo.length;
        assist.refresh(preview);
        const offset=area.scrollTop;
        area.replaceChildren(...keys.map(k=>{
          const p=view.marks[k],err=preview?.errors?.[k];
          const b=button(name(k),()=>{clearProposal();activeMark=k;draw();overlay.focus({preventScroll:true});});
          b.append(small(p?p.map(Math.round).join(', ')+(err!=null?'   · '+err.toFixed(1)+' px':''):'＋'));
          b.setAttribute('aria-pressed',String(k===activeMark));return b;
        }));area.scrollTop=offset;
        const ok=preview?.status==='spatial';
        summary.textContent=ok?l('3D confirmed','三维已确认'):preview?.status==='floor'?l('Ground confirmed','地面已确认'):l('Draft','草稿');
        quality.replaceChildren(list([['RMS',measure(preview?.rmsPx,' px')],[l('Max held out','留出最大误差'),measure(preview?.holdoutPx,' px')]]),
          line(ok?l('Fixed camera only. Recheck after any movement.','仅适用于固定机位。移动后重新标定。'):explanation(l,preview?.reason||'ground')));
        tick();
      }
      let serial=0;
      async function changed(keep=false){
        ctx.changed();view.confirmed=false;
        if(!keep)clearProposal();
        const seq=++serial;preview=null;draw();
        try{
          const fit=await api('/api/coach/map',view);
          if(seq===serial&&media===video){preview=fit;draw();}
        }catch(e){fail(e);}
      }
      function point(e){
        const r=overlay.getBoundingClientRect();
        return [clamp((e.clientX-r.left)*a.width/r.width,0,a.width),clamp((e.clientY-r.top)*a.height/r.height,0,a.height)];
      }
      overlay.onpointerdown=e=>{
        if(!ready()||busy)return;
        media.pause();clearProposal();remember();
        const [x,y]=point(e);
        const distance=k=>Math.hypot(view.marks[k][0]-x,view.marks[k][1]-y);
        const nearest=Object.keys(view.marks).sort((a,b)=>distance(a)-distance(b))[0];
        if(!e.shiftKey&&nearest&&distance(nearest)<11*a.width/overlay.clientWidth)activeMark=nearest;
        selected=activeMark;overlay.setPointerCapture(e.pointerId);view.marks[selected]=[x,y];draw();
      };
      overlay.onpointermove=e=>{if(selected&&ready()){view.marks[selected]=point(e);tick();}};
      overlay.onlostpointercapture=()=>{if(selected){selected=null;changed();}};
      overlay.onkeydown=e=>{
        if(!ready()||busy||!view.marks[activeMark]||!e.key.startsWith('Arrow'))return;
        e.preventDefault();e.stopPropagation();remember();
        const p=view.marks[activeMark],i=['ArrowUp','ArrowDown'].includes(e.key)?1:0;
        p[i]=clamp(p[i]+(e.shiftKey?5:1)*(['ArrowLeft','ArrowUp'].includes(e.key)?-1:1),0,i?a.height:a.width);
        changed();
      };
      side.append(row(title,box('grow'),summary),line(l('Click or drag. Shift-click places the selected mark near another. Arrows nudge. Start with four visible corners.',
        '点击或拖动，Shift 点击不切换附近标记，方向键微调。先标四个可见角点。')),row(support,back,remove),assist.node,quality,
        row(saveMap,confirmMap),
        area,
        row(button(l('Split view here','此处分机位'),()=>run(async()=>{
          if(dirty)throw Error(l('Save the current map first.','请先保存当前标定。'));
          media.pause();
          const split=splitAt(ctx.data.record,viewId,Math.round(now/step())*step(),l,step());
          if(!confirm(l('Start a blank map here? The previous map stays on the left. Check reply links across the split.',
            '从此处开始新的空白标定，之前保留原标定。请核对跨机位前后拍。')))return;
          await save(split.draft);viewId=split.next.id;now=split.next.start;render('map');
        }),'link'),small(l('After a cut or camera move','切镜或机位移动后'))));
      if(single)side.prepend(pan.node);else side.append(pan.node);
      draw();
    }
  }
  const resize=()=>ctx.resize?.();
  const unload=e=>{if(dirty||busy){e.preventDefault();e.returnValue='';}};
  window.addEventListener('resize',resize);window.addEventListener('beforeunload',unload);
  function release(){
    unmount();
    window.removeEventListener('resize',resize);window.removeEventListener('beforeunload',unload);
    dialog.onclose=dialog.oncancel=dialog.oninput=dialog.onkeydown=null;
    dialog.replaceChildren();
  }
  dialog.onclose=()=>{release();onExit?.();};
  dialog.oncancel=e=>{e.preventDefault();close();};
  dialog.oninput=e=>{if(page==='profiles'&&e.target.closest('.c-profile'))ctx.changed();};
  dialog.onkeydown=e=>{
    if(!video||e.target.matches('input,textarea,select,button,canvas'))return;
    if(e.code==='Space'){e.preventDefault();if(video.paused)video.play().catch(fail);else video.pause();}
  };
  dialog.replaceChildren(nav,error,root);
  if(!dialog.open)dialog.showModal();
  render(pages.some(([k])=>k===where?.page)?where.page:page);
}
