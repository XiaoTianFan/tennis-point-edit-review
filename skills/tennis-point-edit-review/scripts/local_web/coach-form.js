import {el,box,row,line,button,small,select,heading,stamp} from './coach-ui.js';
import {motionMap} from './coach-streak.js';

const options={
  status:['candidate','reviewed','excluded'],phase:['serve','return','plusOne','rally','net','unknown'],
  stroke:['forehand','backhand','serve','overhead','tweener','unknown'],spin:['flat','slice','kick','topspin','unknown'],
  form:['drive','volley','halfVolley','drop','lob','smash','unknown'],
  netTouch:['unknown','clear','possibleCord','cord'],
  result:['in','winner','ace','forced','unforced','error','fault','let','unknown'],
  pressure:['attacking','neutral','defending','unknown'],balance:['stable','stretched','moving','unknown'],
  arrival:['set','braking','running','unknown'],spacing:['jammed','free','reaching','unknown'],
  miss:['net','wide','long','unknown'],confidence:['high','medium','low','unknown']
};

export function splitAt(record,id,time,l,dt) {
  const draft=structuredClone(record),i=draft.views.findIndex(v=>v.id===id);
  const view=draft.views[i];
  if(!(view.start<time&&time<view.stop))throw Error(l('Choose a frame inside this view.','请在机位范围内选择一帧。'));
  const next={...view,id:'view-'+Date.now(),marks:{},confirmed:false,start:time};
  if(view.keyframes){
    const frame=Math.round(time/dt);
    if(!Number.isInteger(frame))throw Error(l('Missing frame rate.','缺少帧率。'));
    next.keyframes=view.keyframes.filter(k=>k.frame>=frame);
    view.keyframes=view.keyframes.filter(k=>k.frame<frame);
  }
  if(next.referenceStart!=null)next.referenceStart+=time-view.start;
  view.stop=time;
  draft.views.splice(i+1,0,next);
  const ids=new Set(draft.shots.filter(s=>s.viewId===id&&s.t<time).map(s=>s.id));
  for(const event of [...draft.shots,...draft.cues]){
    if(event.viewId!==id)continue;
    if(event.t<time){
      if(event.secondBounce?.[0]>=time||event.footwork?.at(-1)?.t>=time)
        throw Error(l('A second bounce or step spans the cut.','切点跨过了二次落地或脚步。'));
      if(event.bounce?.[0]>=time||event.rebound?.t>=time||event.track?.at(-1)?.[0]>=time||event.afterBounce?.at(-1)?.[0]>=time)
        throw Error(l('A flight spans this cut. Review its marks before splitting.','存在跨切点的飞行样本，请先核对。'));
      continue;
    }
    event.viewId=next.id;
    if(ids.has(event.replyTo)){
      delete event.replyTo;
      event.gap=l('Camera split. Check reply continuity.','机位变化。请核对前后拍。');
    }
  }
  return {draft,next};
}

function opponentForm(ctx,item,video,step,now,update,hint,seek){
  const {l,name,players,playerName}=ctx;
  const menu=el('details','c-estimates',el('summary','',l('Opponent movement','对手移动')));
  const fields=box('c-columns'),m={...item.responseMove};
  const directions=['left','right','forward','backward'];
  const none=['',l('Unmarked','未标')];
  const person=select(l('Observed player','观察球员'),[],null,()=>{
    state.value=action.value=direction.value=toward.value=evidence.value=error.value='';
    refresh();
    hint.textContent=l('Mark movement for this opponent.','标记这位对手的移动。');
  });
  const state=select(l('At impact','触拍时'),[none,...['waiting','adjusting','splitAir','travelling'].map(k=>[k,name(k)])],
    m.state,()=>{action.value=direction.value=toward.value='';refresh();});
  const dirOptions=[none,...directions.map(k=>[k,name(k)])];
  const direction=select(l('Initial direction','起始方向'),dirOptions,m.direction,()=>refresh());
  const action=select(l('After impact','触拍后'),[none,...['starts','turns','continues','brakes'].map(k=>[k,name(k)])],
    m.action,()=>{delete m.t;toward.value='';refresh();});
  const toward=select(l('New direction','新方向'),dirOptions,m.toward,()=>refresh());
  const error=el('input'),evidence=el('textarea'),time=small('');
  error.type='number';error.min='0';error.max='1';error.step='any';error.value=m.timingError??'';
  evidence.value=m.evidence??'';evidence.oninput=error.oninput=()=>refresh();
  const go=button(l('Go to action','跳至动作'),()=>seek(m.t));
  const mark=button(l('Mark action here','在此标记动作'),()=>{
    if(video.seeking||video.readyState<2||!video.paused||Math.floor(now()/step+1e-7)<=Math.floor(item.t/step+1e-7)){
      hint.textContent=l('Pause after impact, before the reply.','请暂停在触拍后、回击前。');return;
    }
    m.t=now();refresh();
  });
  function refresh(write=true){
    const moving=state.value==='travelling';
    direction.disabled=!moving;
    action.disabled=!state.value;
    for(const opt of action.options)opt.disabled=!!opt.value&&(opt.value==='starts')===moving;
    toward.disabled=!['turns','starts'].includes(action.value);
    error.disabled=mark.disabled=!action.value;
    if(!action.value)delete m.t;
    go.disabled=m.t==null;
    time.textContent=m.t!=null?stamp(m.t):'—';
    if(!write)return;
    const value={player:person.value,state:state.value,evidence:evidence.value.trim()};
    if(moving&&direction.value)value.direction=direction.value;
    if(action.value){
      value.action=action.value;
      if(!toward.disabled&&toward.value)value.toward=toward.value;
      if(error.value)value.timingError=error.valueAsNumber;
      if(m.t!=null)value.t=m.t;
    }
    update('responseMove',state.value?value:null);
  }
  function roster(){
    const team=p=>p.team??p.id;
    const current=person.value||item.responseMove?.player;
    const hitter=players.find(p=>p.id===item.player);
    person.replaceChildren(...players.filter(p=>team(p)!==team(hitter)).map(p=>new Option(playerName(p.id),p.id)));
    if(current)person.value=current;
    if(!person.value&&item.responseMove){
      state.value=action.value=direction.value=toward.value=evidence.value=error.value='';refresh();
      hint.textContent=l('Recheck the opponent after changing the hitter.','更改击球者后请重核对手。');
    }
    if(!person.value)person.selectedIndex=0;
  }
  roster();refresh(false);
  for(const input of [person,state,direction,action,toward,error]){
    const title=input===error?l('Action error (s)','动作时间误差 (秒)'):input.getAttribute('aria-label');
    fields.append(el('label','',title,input));
  }
  menu.append(fields,row(mark,go,time),el('label','c-text',l('Visible action','可见动作'),evidence),
    small(l('Use the moving player’s left and right. Mark the first clear action. Leave the time error blank if unsure.',
      '左右以移动者为准。标最早能看清的动作。时间误差不明可留空。')));
  return {element:menu,roster};
}

export function shotForm(ctx,{s,now,asset,overlay,view,step,events,seek,tick,cancel,submit,magnify}) {
  const {project,players,l,name,playerName}=ctx;
  if(!view)throw Error(l('Select a camera view first.','请先选择机位。'));
  const frame=Math.floor(now()/step+1e-7);
  const clips=project.clips.filter(c=>c.assetId===asset.id&&c.kind!=='hold'&&c.pointId&&c.inFrame<=frame&&c.outFrame>frame);
  if(!s&&!clips.length)throw Error(l('Move to a source clip with a point ID.','请移到有分号的源片。'));
  const draft=structuredClone(ctx.data.record);
  const item=s?draft.shots.find(q=>q.id===s.id):{id:'shot-'+Date.now(),pointId:clips[0].pointId,t:now(),
    viewId:view.id,player:players[0].id,end:'near',status:'candidate',stroke:'unknown',phase:'unknown',spin:'unknown',result:'unknown',evidence:''};
  if(!s)draft.shots.push(item);
  const editor=box('c-form'),title=heading(''),hint=line(''),tools=row(),fields=box('c-columns');
  const note=(key,label,container=editor)=>{
    const input=el('textarea');input.value=item[key]||'';input.placeholder=label;input.setAttribute('aria-label',label);
    input.oninput=()=>update(key,input.value.trim()?input.value:null);
    container.append(el('label','c-text',label,input));
    return input;
  };
  let target='contactPx';
  const feet=draft.lineup?players.map(p=>['at:'+p.id,l('Feet · ','站位 · ')+p.id+' '+playerName(p.id)]):
    [['feet',l('Hitter feet','脚下位置')],['opponent',l('Opponent feet','对手脚下')]];
  const stations=[['contactPx',l('Contact','触拍')],...feet,
    ['bounce',l('First bounce','首次落地')],['track',l('Flight sample','飞行样本')],['afterBounce',l('After bounce','反弹样本')],
    ['footwork',l('Footwork','脚步')],['secondBounce',l('Second bounce','二次落地')]];
  const value=k=>!k.startsWith('at:')?item[k]:k.slice(3)===item.player?item.feet:item.positions?.[k.slice(3)];
  const isTrack=k=>k==='track'||k==='afterBounce';
  const isBounce=k=>k==='bounce'||k==='secondBounce';
  const atMark=(a,b)=>view.keyframes?Math.floor(a/step+1e-7)===Math.floor(b/step+1e-7):Math.abs(a-b)<=step*1.1;
  const mark=select(l('Mark','标记'),stations,target,v=>{target=v;clearSuggestions();});
  const preview=box('c-suggestions'),status=small(''),pending=[];
  const video=overlay.parentElement.querySelector('video');
  const done=button(l('Stop','结束'),()=>clearSuggestions());
  const drop=button(l('Skip','跳过'),()=>advance());
  const keep=button(l('Keep centre','保留球心'),()=>{
    if(!visible())return;
    const {t,candidate}=pending[0];
    if(!item[target].some(q=>Math.abs(q[0]-t)<step*.45)){
      item[target].push([t,candidate.x,candidate.y]);
      item[target].sort((a,b)=>a[0]-b[0]);ctx.changed();
    }
    advance();
  },'primary');
  function visible(){
    return pending.length&&video.paused&&!video.seeking&&video.readyState>=2&&
      Math.abs(video.currentTime-pending[0].t)<step*.45;
  }
  const jump=button(l('Show centre','定位球心'),()=>seek(pending[0].t));
  function clearSuggestions(){
    motion.reset(true);
    pending.length=0;status.textContent='';refresh();tick();
  }
  function present(){
    refresh();
    if(!pending.length){status.textContent=l('No more suggestions.','无更多建议。');tick();return;}
    status.textContent=stamp(pending[0].t)+'  ·  '+pending.length+l(' left. Check the gold circle.',' 个待核，请核对金色圆圈。');
    seek(pending[0].t);
  }
  function advance(){pending.shift();present();}
  const following=()=>events.find(q=>q.id!==item.id&&q.t>item.t);
  const motion=motionMap(ctx,{item,view,step,asset,overlay,now,video,seek,tick,magnify,following});
  const indexAt=t=>Math.floor(t/step+1e-7);
  const supportList=box('c-row');
  const stepWho=select(l('Whose foot','球员脚步'),players.map(p=>[p.id,playerName(p.id)]),
    players.find(p=>!draft.lineup&&p.id!==item.player)?.id||item.player,()=>refresh());
  const stepKind=select(l('Support type','支撑类型'),['support','split','brake','push'].map(k=>[k,name(k)]),'support',()=>{});
  const errors=box('c-columns');
  const uncertainty={};
  for(const [k,text,max] of [['pixelError',l('Foot error · px','脚步误差 · 像素'),100],
    ['timingError',l('Step error · s','脚步误差 · 秒'),1]]){
    const input=el('input');input.type='number';input.min='0';input.max=max;input.step='any';
    input.placeholder=l('Unknown','未知');uncertainty[k]=input;
    errors.append(el('label','',text,input));
  }
  const stepTools=box('c-steps',row(stepWho,stepKind),errors,supportList,
    small(l('Set errors before marking. Leave blank for video only. Describe visible steps below.',
      '先填误差，留空只回看。在下方描述可见脚步。')));
  const footAt=(m,t)=>m.player===stepWho.value&&indexAt(m.t)===indexAt(t);
  function placeFoot(t,xy){
    const rest=(item.footwork||[]).filter(m=>!footAt(m,t));
    if(xy){
      const next=following();
      if(indexAt(t)<=indexAt(item.t)||next&&indexAt(t)>=indexAt(next.t)||
        !project.clips.some(c=>c.assetId===asset.id&&c.kind!=='hold'&&c.pointId===item.pointId&&
          c.inFrame<=indexAt(item.t)&&indexAt(t)<c.outFrame)){
        hint.textContent=l('Choose a frame after contact, inside this clip and before the next strike.',
          '请在同一剪辑片段的触拍帧后、下一触拍帧前标记。');return;
      }
      const m={t,xy,player:stepWho.value,kind:stepKind.value};
      for(const [k,input] of Object.entries(uncertainty)){
        if(!input.value&&!input.validity.badInput)continue;
        if(!input.validity.valid||!(input.valueAsNumber>0)){
          input.focus();hint.textContent=l('Enter a positive error or leave it empty.','误差需大于零，或留空。');return;
        }
        m[k]=input.valueAsNumber;
      }
      rest.push(m);rest.sort((a,b)=>a.t-b.t);
    }
    update('footwork',rest.length?rest:null);tick();
  }
  function reviewFoot(m){
    stepWho.value=m.player;stepKind.value=m.kind;
    for(const [k,input] of Object.entries(uncertainty))input.value=m[k]??'';
    seek(m.t);refresh();
  }
  function inside(t,guard=true){
    const next=following(),post=target==='afterBounce';
    const margin=guard?Math.max(item.timingError||0,post&&next?.timingError||0):0;
    const stop=Math.min(view.stop,next?.t??Infinity,item.secondBounce?.[0]??Infinity);
    return post?t>item.bounce?.[0]+margin&&t<stop-margin:
      (guard?t>item.t+margin:t>=item.t)&&t<Math.min(item.bounce?.[0]??Infinity,stop)-margin;
  }
  const search=select(l('Ball search','找球方式'),[
    ['colour',l('Ball colour','网球颜色')],['pale',l('Pale ball · motion','浅色球 · 相邻帧')]],'colour',clearSuggestions);
  const caution=small(l('Check each circle. Shoes, tape and lines can look like the ball.',
    '逐个核对金圈，注意球鞋、网带和白线可能误识别为球。'));
  const requestForMarks=()=>({viewId:item.viewId,id:item.id,t:item.t,pointId:item.pointId,track:item[target],search:search.value});
  const scan=button(l('Find ball between marks','标记间找球'),()=>ctx.run(async()=>{
    motion.reset();
    const key=target,request=requestForMarks(),{track}=request;
    const digest=JSON.stringify(request);
    status.textContent=l('Checking source pixels…','正在核对原片像素…');
    try{
      const result=await ctx.api('/api/coach/trace',{draft:request,revision:project.revision,coachRevision:ctx.data.revision});
      if(!editor.isConnected||target!==key||digest!==JSON.stringify(requestForMarks())){
        status.textContent=l('Marks changed. Search again.','标记已变动，请重新查找。');return;
      }
      pending.push(...result.samples.filter(a=>a.candidate&&inside(a.t)&&
        !track.some(q=>Math.abs(q[0]-a.t)<step*.45)));
      present();
    }finally{if(status.textContent===l('Checking source pixels…','正在核对原片像素…'))status.textContent='';}
  }));
  const boundary=button(l('Remove boundary samples','移除边界样本'),()=>{
    update(target,item[target].filter(q=>inside(q[0])));tick();
  });
  const warning=small('');
  const review=row(keep,drop,jump,done);
  preview.append(row(search,scan,boundary),caution,warning,status,review);
  function update(k,v){
    if(k.startsWith('at:')){
      const id=k.slice(3);
      if(id===item.player)k='feet';
      else{
        item.positions={...item.positions,[id]:v};
        if(!v)delete item.positions[id];
        ctx.changed();refresh();return;
      }
    }
    if(k==='player'&&draft.lineup&&v!==item.player){
      // A corrected attribution must not move a position from one person to another.
      const feet=item.positions?.[v];
      item.positions={...item.positions};
      delete item.positions[v];
      if(item.feet)item.positions[item.player]=item.feet;
      if(feet)item.feet=feet;else delete item.feet;
    }
    if(['t','track','afterBounce','bounce','secondBounce','timingError','pointId'].includes(k)){
      motion.reset(k==='t'||k==='pointId');
      pending.length=0;status.textContent='';
    }
    if(v==null||v==='')delete item[k];else item[k]=v;
    ctx.changed();refresh();
  }
  function refresh(){
    const list=isTrack(target)?item[target]||[]:[];
    preview.hidden=!isTrack(target);
    motion.bar.hidden=!!pending.length||!isTrack(target)&&!isBounce(target);
    search.hidden=!!pending.length;
    caution.hidden=search.value!=='pale'&&!pending.length;
    review.hidden=!pending.length;
    scan.hidden=!!pending.length;scan.disabled=list.length<3||list.some(q=>!inside(q[0],false));
    const edge=list.filter(q=>!inside(q[0])).length;
    boundary.hidden=!edge||!!pending.length;
    warning.textContent=edge?edge+l(' near a contact or bounce. Flight fitting ignores centres inside the event brackets.',
      ' 个样本位于事件时间误差范围内，前段飞行拟合会跳过这些标记。'):list.length<3?
      l('Mark 3+ visible centres to suggest intermediate ones.','标出至少三个可见球心后，可查找中间候选。'):'';
    title.textContent=item.pointId+' · '+stamp(item.t);
    depthPanel.hidden=item.phase!=='serve'&&!item.serveDepth;
    depthStatus.textContent=item.serveDepth&&(item.feet||!item.contactPx)?
      l('Mark the ball at contact and clear the hitter’s feet before using this assumption.',
        '采用此假设前需标触拍球心并清除击球者脚下位置。'):'';
    const q=value(target);
    stepTools.hidden=target!=='footwork';
    if(!stepTools.hidden){
      supportList.replaceChildren(...(q||[]).map(m=>button(stamp(m.t)+' · '+m.player+' '+name(m.kind),()=>reviewFoot(m),'link')));
      hint.textContent=l('Pause after the strike. Click the planted shoe.','触拍后暂停，点脚掌着地位置。');
      return;
    }
    hint.textContent=isTrack(target)?list.length+(target==='afterBounce'?
      l(' samples · mark ball centres between bounce and next strike',' 个样本 · 标出落地后到下次触球前的球心'):
      l(' samples · click to add at the playhead',' 个样本 · 点击标记当前时刻')):
      (q?(isBounce(target)?stamp(q[0])+' · ':'')+q.slice(-2).map(Math.round).join(', '):l('Not marked','未标记'))+
      ' · '+(target==='secondBounce'?l('Pause on a visible second bounce.','暂停在可见的二次落地。'):
        target==='bounce'?l('Pause on first bounce, then click.','暂停在落地帧点击。'):l('Pause on contact, then click.','暂停在触拍帧点击。'));
  }
  function draw(t) {
    const c=overlay.getContext('2d'),ratio=overlay.width/asset.width;
    if(!c||!ratio)return;
    if(motion.draw(c,t))return;
    if(target==='footwork'){
      for(const m of item.footwork||[]){
        if(indexAt(t)!==indexAt(m.t))continue;
        const [x,y]=m.xy;
        c.lineWidth=2;c.strokeStyle=footAt(m,t)?'white':'#d7ef64';
        c.strokeRect(x*overlay.clientWidth/asset.width-7,y*overlay.clientHeight/asset.height-7,14,14);
      }
    }
    if(isTrack(target)&&pending.length){
      keep.disabled=!visible();
      if(!keep.disabled){
        const {x,y}=pending[0].candidate;
        c.strokeStyle='#ffca6a';c.lineWidth=2;c.beginPath();
        c.arc(x*overlay.clientWidth/asset.width,y*overlay.clientHeight/asset.height,10,0,Math.PI*2);
        c.stroke();magnify([x,y]);
      }
    }
    for(const [k] of stations) {
      const point=value(k);
      if(!point||k==='footwork'||isTrack(k)||!atMark(t,isBounce(k)?point[0]:item.t))continue;
      const [x,y]=point.slice(-2),u=x*overlay.clientWidth/asset.width,v=y*overlay.clientHeight/asset.height;
      const rival=k==='opponent'||(k.startsWith('at:')&&players.find(p=>p.id===k.slice(3)).team!==players.find(p=>p.id===item.player).team);
      c.strokeStyle=k===target?'white':rival?'#f8bc99':'#79d8ed';c.lineWidth=1.7;
      c.beginPath();c.arc(u,v,8,0,Math.PI*2);c.moveTo(u-12,v);c.lineTo(u+12,v);c.moveTo(u,v-12);c.lineTo(u,v+12);c.stroke();
    }
  }
  overlay.style.cursor='crosshair';
  overlay.onclick=e=>{
    if(motion.click(e))return;
    if((target==='footwork'||isBounce(target)||isTrack(target))&&(!video.paused||video.seeking||video.readyState<2)){
      video.pause();hint.textContent=l('Check the paused frame, then click.','核对暂停画面后点击。');return;
    }
    const t=now();seek(t);
    if(t<view.start||t>=view.stop){hint.textContent=l('Outside this camera view.','超出本机位范围。');return;}
    const box=overlay.getBoundingClientRect();
    const xy=[(e.clientX-box.left)/box.width*asset.width,(e.clientY-box.top)/box.height*asset.height].map(x=>+x.toFixed(2));
    if(target==='footwork')return placeFoot(t,xy);
    if(isTrack(target)){
      if(!inside(t,false)){
        hint.textContent=target==='track'?l('Choose a time between contact and first bounce.','请选触拍到落地前的时刻。'):
          l('Mark the bounce first. Choose a frame after it and before the next contact.','请先标落地，再选落地后、下一次触拍前的一帧。');
        return;
      }
      update(target,[...item[target]||[]].filter(q=>Math.abs(q[0]-t)>step*.45).concat([[t,...xy]]).sort((a,b)=>a[0]-b[0]));
    }else if(target==='secondBounce'){
      const next=following();
      if(!item.bounce||indexAt(t)<=indexAt(item.bounce[0])||t<=item.afterBounce?.at(-1)?.[0]||t<=item.rebound?.t||
        next&&indexAt(t)>=indexAt(next.t)){
        hint.textContent=l('After the first rebound samples and before another hit.','选首跳反弹样本结束后、再触球前的画面。');return;
      }
      update(target,[t,...xy]);
    }else if(target==='bounce'){
      if(t<=item.t){hint.textContent=l('Move past contact to the bounce.','移至触拍后的落地时刻。');return;}
      if(t>=(following()?.t??view.stop)||t<=item.track?.at(-1)?.[0]||t>=item.afterBounce?.[0]?.[0]||t>=item.rebound?.t||
        item.secondBounce&&indexAt(t)>=indexAt(item.secondBounce[0])){
        hint.textContent=l('Keep the bounce between both tracks and before the next strike.','落地应在两段观测之间，且早于下一拍。');return;
      }
      update(target,[t,...xy]);
    }else{
      if(!atMark(t,item.t)){hint.textContent=l('Return to contact or update its time first.','请回到触拍或先更新触拍时间。');return;}
      update(target,xy);
    }
    tick();
  };
  const field=(k,label,values,change=x=>update(k,x))=>{
    const sel=select(label,values,item[k]??(values.some(q=>q[0]==='unknown')?'unknown':''),change);
    fields.append(el('label','',label,sel));return sel;
  };
  const none=l('None','无');
  if(!s&&clips.length>1)field('pointId',l('Point','分'),[...new Set(clips.map(c=>c.pointId))].map(v=>[v,v]));
  const opponent=opponentForm(ctx,item,video,step,now,update,hint,seek);
  field('player',l('Player','球员'),players.map(p=>[p.id,(draft.lineup?p.id+' · ':'')+playerName(p.id)]),
    v=>{update('player',v);opponent.roster();});
  field('end',l('End','场地端'),['near','far'].map(k=>[k,name(k)]));
  const menus={};
  for(const [k,values] of Object.entries(options)){
    menus[k]=field(k,name(k),values.map(v=>[v,k==='miss'&&v==='wide'?l('Wide','出边线'):name(v)]),v=>{
      update(k,v);
      if(k==='spin'){
        const unknown=v==='unknown';
        basis.disabled=unknown;
        basis.value=unknown?'unknown':'tentative';
        update('spinBasis',unknown?null:'tentative');
      }
      if((k==='phase'||k==='stroke')&&v==='serve'){
        for(const f of ['phase','stroke']){menus[f].value='serve';item[f]='serve';}
        refresh();
      }
    });
  }
  const basis=field('spinBasis',name('spinBasis'),['unknown','tentative','inferred','reported','measured'].map(k=>[k,name(k)]));
  basis.disabled=item.spin==='unknown';
  basis.value=basis.disabled?'unknown':item.spinBasis??'inferred';
  basis.options[0].disabled=true;
  field('side',name('side'),['unknown','deuce','ad'].map(k=>[k,name(k)]));
  field('attempt',name('attempt'),[['',name('unknown')],['1','1'],['2','2']],v=>update('attempt',v?Number(v):null));
  const prev=events.filter(q=>q.pointId===item.pointId&&q.t<item.t&&q.id!==item.id).at(-1);
  const links=[['',none]];
  if(prev)links.push([prev.id,stamp(prev.t)+' · '+playerName(prev.player)]);
  field('replyTo',l('Reply to','回击前拍'),links);
  tools.append(mark,button(l('Clear mark','清除标记'),()=>{
    if(target==='footwork')return placeFoot(now(),null);
    if(target==='bounce'&&(item.rebound||item.afterBounce?.length||item.secondBounce)){
      hint.textContent=l('Clear later bounces and samples first.','请先清除反弹依据和二次落地。');return;
    }
    update(target,isTrack(target)?(item[target]||[]).filter(q=>Math.abs(now()-q[0])>step*.45):null);
    tick();
  }),button(l('Go to contact','至触拍'),()=>seek(item.t)),button(l('Set time here','更新触拍时间'),()=>{
    const t=now();
    if(video.seeking||video.readyState<2||!video.paused){
      hint.textContent=l('Pause on the intended contact frame first.','请先暂停在触拍帧。');return;
    }
    if(t<view.start||t>=view.stop){hint.textContent=l('Outside this camera view.','超出本机位范围。');return;}
    if(item.footwork?.length&&indexAt(item.footwork[0].t)<=indexAt(t)){
      hint.textContent=l('Clear steps at or before the new contact first.','请先清除新触拍帧和之前的脚步。');return;
    }
    const anchors=['feet','opponent','positions','contactPx'];
    if(view.keyframes&&!atMark(t,item.t)&&anchors.some(k=>item[k])){
      if(!confirm(l('Changing frame in a moving view will clear the contact and player marks. Continue and remark them?',
        '移动镜头更换触拍帧后，需清除触拍及站位标记并重新标注。确定？')))return;
      for(const k of anchors)delete item[k];
    }
    update('t',t);tick();
  }));
  editor.append(title,tools,hint,motion.bar,stepTools,preview,fields);
  note('evidence',l('Evidence','证据'));note('note',l('Coaching note','教练建议'));
  if(prev?.secondBounce||item.twoBounceEvidence)
    note('twoBounceEvidence',l('Rule allowing a two-bounce reply','允许二跳回击的规则依据'));
  note('pressureEvidence',l('Incoming pressure evidence','来球压力依据'));
  const movementNote=note('movementEvidence',l('Footwork or room to swing · visible cues','脚步或挥拍空间的画面依据'));
  note('spinEvidence',l('Spin evidence','旋转依据'));
  editor.append(small(l('A new spin class starts as tentative. It stays unknown in statistics until you review its basis. Check swing, flight and rebound together.',
    '新旋转类别默认待核，统计中仍按未知处理。核对挥拍、飞行、弹跳并注明依据后再改来源。')));
  note('gap',l('Gap in play','缺失片段'));note('continuity',l('Continuity through camera move','机位变动中的连续性'));
  const estimates=el('details','c-estimates',el('summary','',l('Flight estimate','飞行估计')));
  const bounds=box('c-columns');
  for(const [k,label,max] of [['pixelError',l('Pixel error (px)','像素误差 (px)'),100],['timingError',l('Time error (s)','时间误差 (s)'),1]]){
    const input=el('input');input.type='number';input.min='0';input.max=String(max);input.step='any';input.value=item[k]??'';
    input.oninput=()=>update(k,input.value?input.valueAsNumber:null);
    bounds.append(el('label','',label,input));
  }
  const fit=el('input');fit.type='checkbox';fit.checked=!!item.fit;
  const clock=el('input');clock.type='checkbox';clock.checked=item.clock==='source';
  clock.onchange=()=>{
    if(!clock.checked){fit.checked=false;item.fit=false;}
    update('clock',clock.checked?'source':null);
  };
  fit.onchange=()=>{
    if(fit.checked){clock.checked=true;item.clock='source';}
    update('fit',fit.checked);
  };
  estimates.append(line(l('Check the source clock and court. Mark planted feet, first bounce and 8+ ball centres spanning the flight outside contact and bounce brackets. Enter credible errors.',
    '核实原片时间和场地。标出支撑脚、首次落地和覆盖飞行全程的至少八个球心。避开触拍与落地时间窗，填写可信误差。')),bounds);
  estimates.append(el('label','',clock,l('Verified real-time source clock','原片为正常速度，时钟已核')),
    small(l('For time between contacts, check both clocks, document them and enter timing errors. Leave off for slow motion.',
      '两拍间隔需核对两拍的时钟，填写依据和时间误差。慢动作不选。')));
  note('clockEvidence',l('Source timing evidence','原始时间依据'),estimates);
  const assumed=el('input'),depthStatus=line(''),depthFields=box('c-columns'),source=el('textarea');
  assumed.type='checkbox';assumed.checked=!!item.serveDepth;
  const depthPanel=box('c-info',el('label','',assumed,l('Airborne serve · assume a depth','腾空发球 · 指定纵深假设')));
  const values=[l('Depth (m)','纵深 (m)'),l('Minimum (m)','最小值 (m)'),l('Maximum (m)','最大值 (m)')].map((label,i)=>{
    const input=el('input');input.type='number';input.min='0';input.max='22';input.step='any';
    input.value=(i?item.serveDepth?.range[i-1]:item.serveDepth?.m)??'';
    depthFields.append(el('label','',label,input));return input;
  });
  source.value=item.serveDepth?.basis||'';
  const why=l('Independent depth evidence','独立纵深依据');
  source.setAttribute('aria-label',why);
  const depthBox=box('',small(l('Distance from net to the ball at impact, measured along the court. Use a separate view or a justified range from setup. Leave off if unsure. This never places a foot.',
    '触拍球心到球网的纵向距离。依据其他视角或起跳站位给出合理范围。无法判断则留空，不会生成脚下位置。')),
    depthFields,el('label','c-text',why,source),depthStatus);
  depthBox.hidden=!assumed.checked;
  function refreshDepth(){
    depthBox.hidden=!assumed.checked;
    const [m,lo,hi]=values.map(input=>input.value?input.valueAsNumber:null);
    update('serveDepth',assumed.checked?{m,range:[lo,hi],basis:source.value}:null);
  }
  assumed.onchange=refreshDepth;
  for(const input of [...values,source])input.oninput=refreshDepth;
  depthPanel.append(depthBox);estimates.append(depthPanel);
  estimates.append(el('label','',fit,l('I checked the clock. Try a 3D fit.','已核实时间，尝试三维拟合。')),
    small(l('Net contact stops the first fit. For a separate rebound estimate, add 7+ centres after the bounce. Review both contacts, link the reply and check its clock, feet and impact mark.',
      '碰网则停止前段拟合。独立估计反弹需落地后至少七个球心。核对两拍并关联，确认回击时间、脚下位置和触拍标记。')));
  if(item.rebound){
    const remove=button(l('Remove documented peak','删除已有顶点'),()=>{
      update('rebound',null);remove.remove();tick();
    });
    estimates.append(remove);
  }
  const graphic=el('details','c-estimates',el('summary','',l('Speed graphic','球速显示')));
  const reading=el('input'),credit=el('input'),shown=small('');
  const saved=item.card||item.cardReview;
  let at=saved?.t;
  reading.type='number';reading.step='any';reading.min='0';reading.value=saved?.value??'';
  credit.value=saved?.source??'';credit.maxLength=120;
  const units=select(l('Display unit','显示单位'),[['km/h','km/h'],['mph','mph']],saved?.unit||'km/h',revise);
  const timing=select(l('Speed basis','测速口径'),[['unknown',l('Unknown','未知')],['flight',l('Average','均速')],
    ['launch',l('Launch','初速')]],saved?.timing||'unknown',revise);
  function refreshReading(){
    shown.textContent=(item.cardReview&&!item.card?l('Recheck · ','待核 · '):'')+
      (at!=null?stamp(at):l('Time unmarked','未标记时间'));
  }
  function revise(){
    const entry={value:reading.valueAsNumber,unit:units.value,timing:timing.value,source:credit.value.trim()};
    if(at!=null)entry.t=at;
    update('card',reading.value?entry:null);refreshReading();
  }
  refreshReading();
  reading.oninput=credit.oninput=revise;
  graphic.append(box('c-columns',el('label','',l('Shown speed','显示读数'),reading),
    el('label','',l('Unit','单位'),units),el('label','',l('Source','来源'),credit),el('label','',l('Speed basis','测速口径'),timing)),
    row(shown,button(l('Mark here','在此标记'),()=>{
      if(video.seeking||video.readyState<2||!video.paused||now()<item.t){
        hint.textContent=l('Pause on a reading at or after contact.','请在触拍时或之后的读数画面暂停。');return;
      }
      at=now();revise();
    }),button(l('Clear reading','清除读数'),()=>{
      reading.value=credit.value='';at=undefined;
      delete item.cardReview;
      revise();
    })),small(l('Record the on-screen value only. Launch totals need their own audit.',
      '只记录画面读数。计入初速统计须单独核验。')));
  editor.append(opponent.element,graphic,estimates,
    row(button(l('Save shot','保存击球'),()=>{
      if(item.footwork?.length&&!item.movementEvidence){
        const label=l('Describe the visible footwork.','请描述可见脚步。');
        hint.textContent=label;
        movementNote.focus();movementNote.setCustomValidity(label);movementNote.reportValidity();movementNote.setCustomValidity('');return;
      }
      submit(draft);
    },'primary'),button(l('Cancel','取消'),cancel)));
  refresh();
  return {editor,item,draw,cancel};
}
