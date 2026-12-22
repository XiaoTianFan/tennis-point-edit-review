// Proposal controls own no saved data. Only an individual "Use point" edits the draft.
import {box,row,button,line,small,heading,stamp,measure,select} from './coach-ui.js';

export function mapChecks({view,revision,checks,l,name,api,run,media,seek,time,show,apply,single=false}) {
  const scope=JSON.stringify([view.id,view.assetId,view.start,view.stop]);
  const scan=box('c-scan'),guide=box('c-guide');
  scan.setAttribute('role','status');
  guide.setAttribute('role','status');
  let queue=[],instant,limited,reviewing=0,automatic=false,validated=false;
  const marks=()=>JSON.stringify(view.marks);
  const warn=()=>Boolean(checks.get(scope)?.movement);
  function describeMotion(){
    if(single)return;
    const entry=checks.get(scope);
    const response=entry?.movement||(entry?.marks===marks()?entry.latest:null);
    scan.dataset.alert=String(warn());
    if(!response){
      scan.replaceChildren(small(l('Movement unchecked. Check a steady view before confirming.',
        '机位移动未检查。确认标定前请核对机位是否固定。')));
      return;
    }
    const {start,stop,status,samples,compared,reference,worst}=response;
    const jump=samples.find(s=>s.status==='movement');
    const label=status==='movement'?l('Movement detected. Split or recheck the view.','检测到移动。请切分或复查机位。'):
      status==='quiet'?l('No clear movement in this sample.','本次采样未见明显移动。'):
      l('Too few reliable comparisons. Check for cuts or occlusion.','可靠对照不足。检查切镜或遮挡。');
    scan.replaceChildren(line(label),small(stamp(start)+' – '+stamp(stop)+' · '+
      compared+'/'+samples.length+' '+l('samples','次对照')+(worst?' · '+l('peak shift ','最大偏移 ')+measure(worst.shiftPx,' px'):'')));
    if(entry.latest!==response)scan.append(line(l('Showing an earlier shift in this view.','此处显示本机位之前检测到的移动。')));
    if(reference!=null&&worst)scan.append(row(
      button(l('Reference','参照时刻'),()=>seek(reference),'link'),
      button(jump?l('First shift','首次移动'):l('Largest shift','最大偏移'),()=>seek((jump||worst).t),'link')));
  }
  const inspect=button(l('Check movement','检查机位移动'),()=>run(async()=>{
    media.pause();
    const start=Math.max(view.start,Math.min(time()-6,view.stop-12));
    const stop=Math.min(view.stop,start+12);
    const saved=marks();
    scan.textContent=l('Checking the original…','正在核对原片…');
    try{
      const latest=await api('/api/coach/motion',{view,start,stop,revision});
      if(saved!==marks()||!media.isConnected)return;
      const movement=latest.status==='movement'?latest:checks.get(scope)?.movement;
      checks.set(scope,{marks:saved,latest,movement});
    }finally{describeMotion();}
  }));
  inspect.title=l('Inspect up to 12 seconds around this moment. Requires OpenCV.','检查当前时刻附近最多 12 秒，需 OpenCV。');

  function reset(){
    reviewing++;queue=[];guide.replaceChildren();
  }
  function advance(){
    if(!queue.length){reset();show(null);return;}
    const [key,{xy}]=queue[0],before=view.marks[key];
    const distance=before?Math.hypot(xy[0]-before[0],xy[1]-before[1]):null;
    function next(keep){
      if(keep){
        if(Math.abs(time()-instant)>.001||!media.paused){seek(instant);return;}
        apply(key,xy);
      }
      queue.shift();advance();
    }
    const use=button(l('Use point','采用此点'),()=>next(true),'primary');
    use.dataset.use='true';
    const hint=before?l('Move by ','移动 ')+measure(distance,' px'):l('New mark','新增标记');
    const independent=automatic&&!validated;
    guide.replaceChildren(row(heading(name(key)),small(hint+' · '+queue.length+' '+l('left','项待核'))),
      line(l('Gold marks the stripe centre. Check thick edges by hand. Skip hidden corners.',
        '金圈标记白线中心。粗线外沿请手动核准。遮挡处跳过。')),
      ...independent?[line(l('Preview only. Mark six or more spread-out intersections by hand and check again.',
        '当前仅预览。请手动标记至少六个分散的交点，再次核对。'))]:[],
      row(independent?null:use,button(independent?l('Next','下一个'):l('Skip','跳过'),()=>next(false)),button(l('Finish','结束'),()=>{reset();show(null);},'link')));
    if(limited)guide.append(line(l('Far lines overlap in the search area. Only missing near marks are suggested.',
      '远端线条过密，仅提示近端缺失点。')));
    show({key,xy});
  }
  const checkLines=auto=>run(async()=>{
    media.pause();reset();show(null);
    const seq=reviewing,saved=marks();
    const at=time();
    guide.textContent=l('Checking paint at ','核对场线 ')+stamp(at);
    let result;
    try{result=await api('/api/coach/paint',{view,at,revision,auto});}
    finally{if(seq===reviewing)guide.replaceChildren();}
    if(!media.isConnected||seq!==reviewing||time()!==at||saved!==marks())return;
    automatic=auto;validated=result.comparison==='agree';
    if(auto&&result.status==='conflict'){
      const entries=Object.entries(result.differencePx).sort((a,b)=>b[1]-a[1]);
      const worst=entries[0];
      guide.textContent=l('Court maps disagree. Check the frame and manual marks. ',
        '自动标定与手动标定不一致。请核对画面和手工标记。')+(worst?name(worst[0])+' · '+measure(worst[1],' px'):'');
      return;
    }
    if(auto&&result.status==='ambiguous'){
      guide.textContent=l('Multiple courts fit. Use the manual map.','可能有多个场地。请使用手动标定。');return;
    }
    instant=result.t;limited=result.nearOnly;
    queue=Object.entries(result.candidates).sort(([a],[b])=>Number(!!view.marks[a])-Number(!!view.marks[b]));
    if(!queue.length){
      if(validated){
        guide.textContent=l('Maps agree. Largest difference ','两次标定一致。最大偏差 ')+
          measure(Math.max(...Object.values(result.differencePx)),' px');return;
      }
      guide.textContent=l('No clear intersections. Try a clearer frame or mark by hand.',
        '未找到清晰交点。请换一个时刻或手动标记。');
      if(limited)guide.append(line(l('Far lines too close. Check existing marks by hand.','远端过密。请手动核对已有标记。')));
      return;
    }
    if(single&&Math.abs(instant-at)>.0001){
      reset();guide.textContent=l('Working and source frames differ. Check the paint by hand.',
        '工作帧与原片时钟不一致，请手动核对场线。');return;
    }
    seek(instant);advance();
  });
  const find=button(l('Find painted lines','查找场线'),()=>checkLines(false));
  const auto=button(l('Check court automatically','自动核对场地'),()=>checkLines(true));
  auto.title=l('Checks an end-court view independently of your marks. Requires OpenCV.',
    '独立识别底线视角的场地，并与手动标记对照。需 OpenCV。');
  find.title=l('After four rough corners, check the original at this moment.','粗标四个角点后，在当前原片画面核对场线。');
  function refresh(preview){
    find.disabled=!preview?.preview;
    inspect.disabled=Object.keys(view.marks).length<4||view.stop-view.start<.25;
    describeMotion();
  }
  function onFrame(){
    if(!queue.length)return true;
    const visible=media.paused&&Math.abs(time()-instant)<=.001;
    const use=guide.querySelector('[data-use]');
    const label=visible?l('Use point','采用此点'):l('Return to frame','返回原帧');
    if(use&&use.textContent!==label)use.textContent=label;
    return visible;
  }
  return {node:box('c-mapchecks',row(auto,find,single?null:inspect),guide,single?null:scan),refresh,onFrame,warn,reset};
}

// A moving camera has one editing frame at a time. Moving the playhead only
// inspects other frames until the reviewer explicitly changes the target.
export function frameMaps({ctx,view,events,at,number,step,seek,leave,load,commit,dirty,apply,ready,stable}){
  const {l,api,project,run}=ctx;
  const node=box('c-mapchecks');
  const original=ctx.data.record.views.find(v=>v.id===view.id);
  const list=original.keyframes,limited=!!list;
  const info=line('');
  const frameTitle=n=>'#'+n+'  ·  '+stamp(n*step);
  const toggle=button(limited?l('Use one fixed map','改用固定标定'):l('Map individual frames','按帧标定'),()=>run(async()=>{
    if(dirty())throw Error(l('Save the current map first.','请先保存当前标定。'));
    if(!ready())return seek(number*step);
    const message=limited?l('Reset to one unconfirmed map using the current frame? Other frame maps will leave the active record.',
      '将当前帧作为待确认的固定标定？其他帧的标定将退出当前记录。'):
      l('Restrict this view to individual frames? Check the current frame before confirming. Unmapped frames will lose coordinates and 3D fits.',
        '改为逐帧标定？请重新核对当前帧。其他未标定帧不再提供坐标和三维估计。');
    if(!confirm(message))return;
    const next={...view,confirmed:false};
    if(!limited){
      next.keyframes=[{frame:at(),marks:next.marks,confirmed:false}];next.marks={};
    }
    await commit(next);
  }),'link');
  if(!limited){
    node.append(row(toggle));
    return {node,refresh:()=>{toggle.disabled=!ready();},save:confirmed=>commit({...view,confirmed})};
  }
  const visit=k=>{
    if(k===''||!leave())return;
    load(Number(k));
  };
  const frames=new Map(list.map(k=>[k.frame,[]]));
  for(const s of events)for(const [t,label] of [[s.t,l('Contact','触拍')],[s.bounce?.[0],l('Bounce','落地')],
    [s.secondBounce?.[0],l('Second bounce','二次落地')],
    ...(s.footwork||[]).map(m=>[m.t,l('Footwork','脚步')+' '+m.player])]){
    if(t==null)continue;
    const k=Math.floor(t/step+1e-7);
    if(!frames.has(k))frames.set(k,[]);
    frames.get(k).push(s.id+' '+label);
  }
  const jump=select(l('Map frame','选择标定帧'),[['',l('Contacts, bounces & maps','触拍、落地和标定')],...
    [...frames].sort((a,b)=>a[0]-b[0]).map(([n,labels])=>{
      const map=list.find(k=>k.frame===n);
      return [n,[frameTitle(n),...labels,map?.confirmed?'✓':map?l('Draft','草稿'):''].filter(Boolean).join(' · ')];
    })],'',v=>{jump.value='';visit(v);});
  const home=button(l('Return to map','回标定帧'),()=>seek(number*step));
  const edit=button(l('Map this frame','标定当前帧'),()=>visit(at()));
  const choices=list.filter(k=>k.confirmed&&k.frame!==number).sort((a,b)=>Math.abs(a.frame-number)-Math.abs(b.frame-number));
  const source=select(l('From confirmed frame','已确认参考帧'),choices.map(k=>[k.frame,frameTitle(k.frame)]),choices[0]?.frame,()=>{});
  const area=select(l('Image matching area','画面匹配区域'),[
    ['normal',l('Standard view','常规视图')],
    ['high',l('Ignore lower scoreboard','避开下方记分牌')]
  ],'normal',()=>{info.textContent='';});
  const suggest=button(l('Suggest from frame','转移参考点'),()=>run(async()=>{
    if(suggest.disabled)return;
    const reference=+source.value,lowerGraphics=area.value==='high';
    info.textContent=l('Matching the original views…','正在匹配原片画面…');
    const result=await api('/api/coach/transfer',{revision:project.revision,coachRevision:ctx.data.revision,
      viewId:view.id,reference,target:number,lowerGraphics});
    if(!node.isConnected||!ready()||dirty()||Object.keys(view.marks).length||
       reference!==+source.value||lowerGraphics!==(area.value==='high')){
      info.textContent=l('Frame changed. Retry on a blank frame.','画面已变化，请在空白帧重试。');return;
    }
    if(result.status!=='draft'){
      info.textContent=result.reason==='sensitivity'?
        l('A single region moves the draft too much. Use a closer frame or mark by hand.',
          '少数区域影响过大，标定不稳。请换用临近参考帧或手动标记。'):
        l('No reliable match. Mark visible lines manually.','缺少可靠匹配，请手动标记可见场线。');
      return;
    }
    info.textContent=l('Draft from ','待核草稿来自 ')+frameTitle(reference)+' · '+result.inliers+l(' matches · held-out P75 ',' 个匹配 · 留出误差 P75 ')+
      measure(result.heldPx,' px')+l(' · leave-out shift ',' · 分区复算偏移 ')+measure(result.shiftPx,' px')+
      l('. Verify against paint. Remove hidden marks.','。请比对实际场线并移除被遮挡的标记。');
    apply(result.marks);
  }));
  const copy=row(source,area,suggest),message=small('');
  node.append(row(heading(l('One frame','逐帧标定')),message),jump,row(home,edit),copy,info,
    small(l('Ground only. Use the same continuous pan. Never carry marks across cuts.',
      '仅估地面。限同一连续移动镜头，禁止跨剪口转移。')),toggle);
  function refresh(){
    const away=number!==at();
    message.textContent=frameTitle(number);
    home.hidden=edit.hidden=!away;
    edit.disabled=!stable();
    toggle.disabled=!ready();
    copy.hidden=!choices.length||!!Object.keys(view.marks).length;
    suggest.disabled=!ready()||dirty()||copy.hidden;
  }
  function save(confirmed){
    const other=list.filter(k=>k.frame!==number);
    if(Object.keys(view.marks).length)other.push({frame:number,marks:view.marks,confirmed});
    return commit({...original,keyframes:other.sort((a,b)=>a.frame-b.frame)});
  }
  return {node,refresh,save};
}
