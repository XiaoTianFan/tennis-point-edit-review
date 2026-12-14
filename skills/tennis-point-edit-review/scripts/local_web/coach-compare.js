// Only the current project and explicitly linked clips in an offline file
// can provide media. The persistent library holds summaries only.
import {box,row,el,small,line,button,select,heading,table,stamp,ratio,downloadReport} from './coach-ui.js';
import {population,phases,outcomes,contrastFields,compare,report,onThird} from './coach-stats.mjs';

import {questions,questionNote} from './coach-labels.mjs';
import {drawOverlay} from './coach-plots.js';
const signed=n=>n==null?'—':(n>0?'+':'')+n;
const known=v=>v!=null&&v!=='unknown';
const values=(rows,k)=>[...new Set(rows.map(s=>s[k]).filter(known).map(String))];

export function matchLine(l,w) {
  const note=line(w.matched?
    l('Within-session gap ','同场内比较 ')+signed(w.gapPP)+l(' pp · Both groups in ',' 个百分点 · ')+
      w.matched+'/'+w.total+l(w.total===1?' session.':' sessions.',' 场同时具备两种情境。'):
    l('No session includes both conditions with known outcomes.','没有同场的两组可判机会。'));
  if(w.reversed)note.prepend(el('strong','',l('Direction reverses within sessions. ','同场比较后方向逆转。')));
  if(w.reversed||!w.matched)note.classList.add('c-caution');
  return note;
}

function figures(ctx,q,display) {
  const {l,name}=ctx;
  const pp=l(' pp',' 个百分点');
  function side(letter,label,group){
    const meter=box('c-meter',box(''));
    meter.firstChild.style.width=(group.rate.pct||0)+'%';
    return box('c-rate',row(el('b','',letter),heading(label),box('grow'),el('strong','',ratio(group.rate))),
      meter,small(group.points+l(group.points===1?' point  ·  ':' points  ·  ',' 分  ·  ')+group.missing+
        l(' excluded',' 拍无可判结果或不适用')));
  }
  const w=q.withinMatch;
  const msg=q.sparse?l('Few distinct points. Use the clips as examples.','独立分过少，只做个案对照。'):
    q.selective?l('Selected footage. Rates apply only to the recorded opportunities.','选段数据，仅描述已记录的机会。'):
    l('Descriptive only. Recheck against the next comparable session.','仅作描述，请在下一场同类机会复测。');
  const details=el('details','c-audit',
    el('summary','',l('Check the comparison','检查对照依据')+'  ·  '+q.eligible+l(' shots',' 拍')),
    line(questionNote(l,q.outcome)),
    line(q.unknownContext+l(' missing context  ·  ',' 拍缺少情境  ·  ')+q.other+l(' other conditions  ·  ',' 拍其他情境  ·  ')+
      q.sharedPoints+l(' points in both groups',' 分两组共有')),
    line(q.scopes.map(name).join(' / ')+'  ·  '+q.surfaces.map(name).join(' / ')),
    q.omitPoint?line(l('Gap after dropping one whole point at a time ','逐分剔除后的差值区间 ')+
      signed(q.omitPoint.minPP)+' … '+signed(q.omitPoint.maxPP)+pp):null,
    w.matched?line(w.shots+l(' comparable shots. The within-session gap weights each session by A × B / (A + B), using each side’s shot count.',' 拍同场可比。按同一场的两组拍数 A × B / (A + B) 加权计算同场差。')):null,
    w.total?table([l('Session','场次'),'A','B',l('Gap · pp','差值 · 百分点')],w.byMatch.map(s=>({
      values:[display('match',s.match),ratio(s.a),ratio(s.b),signed(s.gapPP)]}))):null);
  return box('c-comparison',box('c-dual',
      side('A',display(q.field,q.value),q.a),
      side('B',q.against?display(q.field,q.against):l('Other known cases','其他已知情境'),q.b)),
    row(el('strong','',l('A − B  ','A − B  ')+signed(q.gapPP)+pp),matchLine(l,w),box('grow'),small(msg)),details);
}

// Align marks with the decoded pictures. Raw pixels stay inside the open
// project or the explicitly linked export. A history row has no video marks.
function overlayFor(m,anchor,art,paint){
  const {video,shot,rate}=m;
  const asset=anchor.project.assets.find(a=>a.id===shot.assetId);
  if(!asset||!anchor.record)return null;
  const views=new Map(anchor.record.views.filter(v=>v.assetId===asset.id).map(v=>[v.id,v]));
  const events=anchor.record.shots.filter(s=>s.pointId===shot.pointId&&s.status==='reviewed'&&views.has(s.viewId))
    .sort((a,b)=>a.t-b.t);
  if(!events.some(s=>s.contactPx||s.bounce||s.footwork?.length||s.track?.length))return null;
  const frame=t=>Math.floor(t*rate+1e-7);
  const canvas=el('canvas','c-observed');
  canvas.setAttribute('aria-hidden','true');
  const display=video.parentElement;
  display.append(canvas);
  let ticket=null,shown=null,closed=false;
  function resize(){
    const scale=Math.min(display.clientWidth/asset.width,display.clientHeight/asset.height);
    canvas.style.width=asset.width*scale+'px';canvas.style.height=asset.height*scale+'px';
    render();
  }
  function render(fallback=false){
    if(closed)return;
    canvas.hidden=!paint()||video.seeking||video.readyState<2;
    if(canvas.hidden)return;
    const now=fallback||shown==null?frame(video.currentTime):shown;
    const current=events.findLast(s=>frame(s.t)<=now);
    const view=views.get(current?.viewId);
    const active=view&&now<frame(view.stop)&&now<=frame(Math.max(current.t+3,
      (current.secondBounce?.[0]||current.bounce?.[0]||0)+.5,(current.footwork?.at(-1)?.t||0)+.18));
    drawOverlay(canvas,asset,active?current:null,now/rate,null,null,true,null,null,null,1/rate,
      !!(view?.moving||view?.keyframes));
  }
  function schedule(){
    if(ticket!=null||!video.requestVideoFrameCallback||closed)return;
    ticket=video.requestVideoFrameCallback((_,metadata)=>{
      ticket=null;
      shown=Math.round(metadata.mediaTime*rate);
      render(video.paused);
      if(!video.paused)schedule();
    });
  }
  const begin=()=>{shown=null;render(true);schedule();};
  const seek=()=>{shown=null;canvas.hidden=true;};
  const pause=()=>render(true);
  const listeners={loadeddata:begin,seeked:begin,seeking:seek,play:begin,pause,
    ...(!video.requestVideoFrameCallback?{timeupdate:pause}:{})};
  for(const [event,fn] of Object.entries(listeners))video.addEventListener(event,fn);
  const observer=new ResizeObserver(resize);observer.observe(display);
  resize();
  art.push(()=>render(video.paused));
  return ()=>{
    closed=true;observer.disconnect();canvas.remove();
    if(ticket!=null)video.cancelVideoFrameCallback(ticket);
    for(const [event,fn] of Object.entries(listeners))video.removeEventListener(event,fn);
  };
}

// Start in the frame containing each marked event. Step on the slower clock
// and choose the closest presentation frame on each source clock.
export function transport(ctx,slots,controls,state) {
  const {l,url}=ctx;
  const solo=slots.length===1;
  const bounce=slots[0].anchorLabel;
  const sources=slots.map(({shot})=>{
    const input=ctx.collection?.lookup(shot.match)??{project:ctx.project,record:ctx.data.record,
      src:url('/media/'+encodeURIComponent(shot.assetId))};
    return {...input,rate:String(input.project.fps).split('/').map(Number).reduce((a,b)=>a/b)};
  });
  const fps=Math.min(...sources.map(s=>s.rate));
  const seconds=Math.max(2,...slots.map(m=>m.sequenceLength?m.sequenceLength+.5:0));
  const whole=solo&&slots[0].whole;
  let start=whole?-Infinity:-Math.ceil(fps*seconds),stop=whole?Infinity:Math.ceil(fps*seconds),offset=0;
  let raf=0,running=false,disposed=false,pending=0,atContact=true;
  const clamp=k=>Math.min(stop,Math.max(start,k));
  const media=slots.map(({shot,video},i)=>{
    const {project,rate,src}=sources[i];
    const anchor=Math.floor(shot.t*rate+1e-7);
    const clip=project.clips.find(c=>c.pointId===shot.pointId&&c.assetId===shot.assetId&&
      c.kind!=='hold'&&anchor>=c.inFrame&&anchor<c.outFrame);
    if(!clip)return null;
    start=Math.max(start,Math.ceil((clip.inFrame-anchor)*fps/rate-1e-7));
    stop=Math.min(stop,Math.floor((clip.outFrame-1-anchor)*fps/rate+1e-7));
    return {anchor,shot,video,src,rate};
  });
  if(media.some(o=>!o)) {
    controls.append(line(l('A mark falls outside the current clips. Recheck the edit.','标记超出当前片段，请复查。')));
    return ()=>ctx.collection?.trim();
  }
  const range=el('input'),clock=el('output','c-time'),errors=line();
  range.type='range';range.step=1;range.min=start;range.max=stop;
  range.setAttribute('aria-label',bounce?l('Frames from bounce','相对落地帧'):l('Frames from contact','相对触拍帧'));
  const play=button('',()=>running?freeze():run(),'primary');
  const back=button('−1',()=>seek(offset-1),'',l('Back one frame','后退一帧'));
  const next=button('+1',()=>seek(offset+1),'',l('Advance one frame','前进一帧'));
  const rate=select(l('Compare speed','对照速度'),[.25,.5,1].map(v=>[v,v+'×']),state.speed||.5,k=>{
    state.speed=Number(k);for(const {video} of media)video.playbackRate=state.speed;
  });
  const repeat=el('input');repeat.type='checkbox';repeat.checked=!!state.loop;
  repeat.onchange=()=>{state.loop=repeat.checked;};
  const art=[],ink=el('input');ink.type='checkbox';ink.checked=state.marks??true;
  const clean=media.map((m,i)=>overlayFor(m,sources[i],art,()=>ink.checked)).filter(Boolean);
  ink.onchange=()=>{state.marks=ink.checked;for(const refresh of art)refresh();};
  controls.append(row(play,back,button(bounce||l('Contact','触拍帧'),()=>seek(0)),next,range,clock,rate,
    el('label','',repeat,l('Loop','循环')),art.length?el('label','',ink,l('Marks','标记')):null),errors);
  if(whole){
    const sound=el('input');sound.type='checkbox';sound.checked=!!state.sound;
    sound.onchange=()=>{state.sound=sound.checked;media[0].video.muted=!sound.checked;};
    controls.firstChild.append(el('label','',sound,l('Sound','声音')));
  }
  errors.hidden=true;
  function update(){
    range.value=offset;
    clock.textContent=(offset>=0?'+':'')+(offset/fps).toFixed(2)+' s';
    play.textContent=running?solo?l('Pause','暂停'):l('Pause pair','同步暂停'):
      solo?l('Play sequence','播放序列'):l('Play pair','同步播放');
    play.disabled=stop===start;
    next.disabled=offset===stop;back.disabled=offset===start;
    if(whole)slots[0].onPosition?.(media[0].anchor+offset,fps);
  }
  function pause(){
    running=false;pending++;cancelAnimationFrame(raf);
    for(const {video} of media)video.pause();
  }
  function position({anchor,video,rate}) {
    if(video.readyState>0)video.currentTime=(anchor+Math.round(offset*rate/fps)+.5)/rate;
  }
  function seek(k){
    pause();offset=clamp(k);atContact=offset===0;
    for(const m of media)position(m);
    update();
  }
  function freeze(){seek(offset);}
  function fail(){
    if(disposed)return;
    pause();update();errors.hidden=false;
    errors.textContent=l('Playback unavailable. Open the source in Replay.','无法同步播放，请打开单拍回放。');
  }
  function tick(){
    if(!running||disposed)return;
    const frames=media.map(m=>(m.video.currentTime*m.rate-m.anchor-.5)*fps/m.rate+.5);
    offset=clamp(Math.floor(Math.min(...frames)));
    if(Math.max(...frames)>=stop+.45||media.some(m=>m.video.ended)){
      seek(stop);
      if(state.loop)run();
      return;
    }
    // A slow decoder must not drift away. Resynchronize to the lagging video
    // after buffering. Scrubbing and single-stepping always seek both afresh.
    if(!solo&&Math.abs(frames[0]-frames[1])>1.25){
      freeze();run(true);return;
    }
    update();raf=requestAnimationFrame(tick);
  }
  function run(resume=false){
    if(running||disposed||stop===start)return;
    if(!resume&&(atContact||offset>=stop))seek(start);
    const token=++pending;
    running=true;update();
    function ready(){
      if(disposed||token!==pending)return;
      if(media.some(m=>m.video.readyState<2||m.video.seeking)){
        raf=requestAnimationFrame(ready);return;
      }
      Promise.all(media.map(m=>m.video.play())).then(()=>{
        if(!disposed&&token===pending)tick();
      },()=>{if(token===pending)fail();});
    }
    ready();
  }
  range.oninput=()=>seek(+range.value);
  for(const m of media){
    const v=m.video;
    v.muted=!whole||!state.sound;v.playsInline=true;v.preload='auto';
    v.onloadedmetadata=()=>position(m);v.onerror=fail;
    v.src=m.src;
    v.playbackRate=+rate.value;
  }
  update();
  const hide=()=>{if(document.hidden&&running)freeze();};
  document.addEventListener('visibilitychange',hide);
  const release=()=>{
    disposed=true;pause();
    for(const close of clean)close();
    document.removeEventListener('visibilitychange',hide);
    for(const {video} of media){
      video.onerror=video.onloadedmetadata=null;
      video.removeAttribute('src');video.load();
    }
    ctx.collection?.trim();
  };
  if(whole)release.seekContact=t=>{
    const k=Math.floor(t*fps+1e-7)-media[0].anchor;
    if(disposed||k<start||k>stop)return false;
    seek(k);
    return true;
  };
  return release;
}

function footage(ctx,state,rows,q,display) {
  const {root,l,data,openShot,name}=ctx;
  const available=s=>s.match===data.current.id||!!ctx.collection;
  const here=rows.filter(available);
  const local=g=>g?.cases.filter(v=>available(v.row))||[];
  const a=local(q?.a),b=local(q?.b);
  const all=here.map(row=>({row}));
  const pairs=[];
  if(a.length&&b.length)pairs.push(['ab',l('A vs B','两组对照'),a,b]);
  const same=(label,list)=>{
    const pos=list.filter(s=>s.positive),neg=list.filter(s=>!s.positive);
    if(pos.length&&neg.length)pairs.push([label,l('Within ','组内 ')+label+l(' · yes vs no',' · 是与否'),pos,neg]);
  };
  same('A',a);same('B',b);
  if(onThird(q?.outcome)) {
    for(const [key,list] of [['A',a],['B',b]]) {
      if(list.length>=2)pairs.push([key+'-all',l('Any two in ','任选两组 · ')+key,list,list]);
    }
  }
  if(here.length>=2)pairs.push(['free',l('Any two local shots','任意两拍'),all,all]);
  if(!pairs.length){
    root.append(line(l('Two local shots are needed for paired video. History contains observations only.',
      '需本工程两拍才可对照视频。历史记录只保留观察。')));
    if(here.length)root.append(button(l('View shot','打开单拍'),()=>openShot(here[0].id,here[0].match)));
    return ()=>{};
  }
  let dispose=()=>{};
  const section=box('c-pair');
  root.append(section);
  function draw() {
    dispose();
    const [mode,,left,right]=pairs.find(p=>p[0]===state.pair)||pairs[0];
    const choices=select(l('Examples','对照片段'),pairs,mode,v=>{
      state.pair=v;state.picks=[];draw();
    });
    const cross=ctx.collection&&state.history;
    const key=s=>cross?JSON.stringify([s.match,s.id]):s.id;
    const label=s=>[cross?display('match',s.match):'',s.pointId,s.id,stamp(s.t),name(s.phase),name(s.stroke),name(s.result)].filter(Boolean).join(' · ');
    const one=left.find(s=>key(s.row)===state.picks?.[0])||left.find(s=>s.positive)||left[0];
    const rest=right.filter(s=>key(s.row)!==key(one.row));
    const other=s=>s.row.match!==one.row.match||s.row.pointId!==one.row.pointId;
    const two=rest.find(s=>key(s.row)===state.picks?.[1])||rest.find(s=>!s.positive&&other(s))||
      rest.find(other)||rest[0];
    state.picks=[key(one.row),key(two.row)];
    const videos=box('c-dual');
    const triple=mode!=='free'&&onThird(q?.outcome);
    const align=triple?state.align||'opening':'opening';
    const labels=[['opening',l('Opening shot','起始拍')],['reply',l('Reply','对手回击')],
      ['follow',l('Next own shot','本人下一拍')]];
    const sync=triple?select(l('Align at','对齐到'),labels,align,k=>{state.align=k;draw();}):null;
    const slots=[one,two].map(({row:shot,positive},i)=>{
      const focus=align==='opening'?shot:{...shot,id:align==='reply'?shot.responseId:shot.followId,
        t:align==='reply'?shot.responseT:shot.followT};
      const video=el('video');
      const title=i?l('Right clip','右侧片段'):l('Left clip','左侧片段');
      video.setAttribute('aria-label',title+' · '+stamp(focus.t));
      const menu=select(title,(i?rest:left).map(({row:s})=>[key(s),label(s)]),key(shot),id=>{
        state.picks[i]=id;draw();
      });
      const info=mode==='free'?name(shot.phase):[display(q.field,shot[q.field]),questions(l)[q.outcome],
        positive?l('Yes','是'):l('No','否')].join(' · ');
      const side=mode==='ab'?i?'B':'A':mode==='free'?i?'2':'1':mode[0];
      const sequence=[shot.id,shot.responseId,shot.followId].map(id=>id===focus.id?'['+id+']':id).join(' → ');
      videos.append(box('c-film',row(el('b','',side),menu),box('c-display',video),
        triple?small(sequence+' · '+name(shot.followStroke)+' · '+name(shot.followResult)):null,
        row(small(info),box('grow'),button(l('Replay shot','打开单拍'),()=>openShot(focus.id,shot.match),'link'))));
      return {video,shot:focus,sequenceLength:triple?shot.followT-shot.t:0};
    });
    const controls=box('c-sync');
    section.replaceChildren(row(heading(l('Contact comparison','触拍对照')),choices,
      sync?el('label','',l('Align at','对齐到'),sync):null,box('grow'),
      small(cross?l('Linked sessions · muted · step at the slower rate','已关联场次 · 静音 · 按较低帧率步进'):
        l('Current project  ·  muted  ·  common clip window','当前工程  ·  静音  ·  两段共有时窗'))),videos,controls);
    dispose=transport(ctx,slots,controls,state);
  }
  draw();
  return ()=>dispose();
}

export function comparisonPage(ctx,state,display,setPlayer) {
  const {root,project,l,name,playerName}=ctx;
  const menus=questions(l);
  let dispose=()=>{};
  function changed(update={},reset=true){
    if(reset)Object.assign(state,{pair:null,picks:[],align:null});
    Object.assign(state,update);draw();
  }
  function draw(){
    dispose();dispose=()=>{};root.replaceChildren();
    const {data}=ctx;
    const player=state.player;
    const library=!!data.history&&!!data.current.profiles[player]?.id;
    if(!library)state.history=false;
    state.filters??={};
    const {rows,choices}=population({...data,cache:ctx.cache,options:{player,history:state.history,filters:state.filters}});
    const source=select(l('Comparison data','对照数据'),[['',l('This match','本场')],['all',ctx.collection?l('All selected sessions','全部所选场次'):l('Player history','跨场')]],
      state.history?'all':'',v=>changed({history:!!v,filters:{}}));
    source.disabled=!library;
    const players=ctx.players.map(p=>button(playerName(p.id),()=>{
      setPlayer(p.id);changed({player:p.id,filters:{},field:null,phase:null});
    },p.id===player?'primary':''));
    const top=row(...players,source,box('grow'));
    const extra=data.current.teams?['partner','opponent','surface','scope','match']:['opponent','surface','scope','match'];
    const remove=k=>{delete state.filters[k];changed();};
    for(const k of extra){
      if(choices[k].length<2&&!(k in state.filters))continue;
      top.append(select(name(k),[['',name(k)],...choices[k].map(v=>[v,display(k,v)])],state.filters[k],
        v=>{if(!v)remove(k);else{state.filters[k]=v;changed();}}));
    }
    for(const [k,v] of Object.entries(state.filters))if(!extra.includes(k))
      top.append(button(name(k)+' · '+display(k,v)+' ×',()=>remove(k),'link'));
    if(Object.keys(state.filters).length)top.append(button(l('Clear filters','清除筛选'),()=>changed({filters:{}})));
    root.append(top);
    const available=phases.filter(k=>rows.some(s=>s.phase===k));
    if(!available.length){
      root.append(line(l('No reviewed shots with a known phase in this selection.','当前选择中没有已标阶段的复核拍。')));
      dispose=footage(ctx,state,rows,null,display);return;
    }
    if(!available.includes(state.phase)){
      const possible=k=>contrastFields(k,'miss').some(f=>values(rows.filter(s=>s.phase===k),f).length>=2);
      state.phase=['plusOne','rally','return','net','serve'].find(k=>available.includes(k)&&possible(k))||available[0];
    }
    const phase=state.phase;
    const allowed=outcomes.filter(o=>contrastFields(phase,o).length>0);
    if(!allowed.includes(state.outcome))state.outcome='miss';
    const outcome=state.outcome;
    const current=rows.filter(s=>s.phase===phase);
    const fields=contrastFields(phase,outcome).map(k=>[k,values(current,k)]).filter(([,v])=>v.length);
    const bar=box('c-question');
    function add(label,options,value,fn){
      bar.append(el('label','',small(label),select(label,options,value,fn)));
    }
    add(l('Phase','阶段'),available.map(k=>[k,name(k)]),phase,v=>changed({phase:v,field:null}));
    add(l('Measure','问题'),allowed.map(k=>[k,menus[k]]),outcome,v=>changed({outcome:v}));
    root.append(bar);
    if(!fields.length){
      root.append(line(l('This phase has no classified context for that question. Inspect two shots or choose another measure.',
        '当前问题缺乏情境标签，请直接对照片段或选择其他问题。')));
      dispose=footage(ctx,state,rows,null,display);return;
    }
    const [field,all]=fields.find(([k])=>k===state.field)||fields.find(([,v])=>v.length>1)||fields[0];
    state.field=field;
    if(!all.includes(state.value))state.value=all.includes('deep')?'deep':all[0];
    if(!all.includes(state.against)||state.against===state.value)state.against='';
    const opts=all.map(v=>[v,display(field,v)]);
    add(l('Condition','条件'),fields.map(([k,v])=>[k,name(k)+' · '+v.length]),field,
      v=>changed({field:v,value:null,against:''}));
    add(l('Group A','A 组'),opts,state.value,v=>changed({value:v}));
    add(l('Group B','B 组'),[['',l('Other known cases','其他已知情境')],...opts.filter(([k])=>k!==state.value)],
      state.against,v=>changed({against:v}));
    const question={phase,outcome,field,value:state.value,against:state.against||null};
    const q=compare(rows,question,true);
    top.append(button(l('Comparison brief','对照简报'),()=>{
      const options={player,history:state.history,filters:{...state.filters,phase},compare:question};
      downloadReport(ctx,report({...data,cache:ctx.cache,options}),options,'html');
    }));
    root.append(figures(ctx,q,display));
    if(!ctx.readOnly&&data.history&&q.a.rate.d){
      const m=data.current,p=m.profiles[player];
      if(state.history||Object.keys(state.filters).length)
        root.append(small(l('Use this match without filters to pin a retest.','选择本场并清空筛选，可固定复测问题。')));
      else if(!p||!m.date||!m.surface||m.surface==='unknown'||!['full','practice'].includes(m.scope)||
              Object.keys(m.profiles).length!==ctx.players.length)
        root.append(small(l('To track this question, save all profiles, date and surface for a full match or practice session in Players.',
          '复测需完整比赛或练习，请在球员页保存所有球员档案、日期和场地。')));
      else{
        const pin=button(l('Pin for retest','固定复测问题'),()=>ctx.run(async()=>{
          if(p.followUp&&!confirm(l('Replace the current retest question?','替换当前复测问题？')))return;
          const r=structuredClone(data.record);
          r.profiles[player].followUp={player:p.id,baseline:m.id,key:m.baselineKey,question};
          await ctx.save(r);
          ctx.flash(l('Pinned locally. Save to history in Players.','已固定至本场，请在球员页存入历史。'));
          draw();
        }),'link');
        root.append(row(pin,small(l('Compare group A on later dates with the same players, surface and session type.',
          '在后续同球员组合、同场地类型、同类场次中复测 A 组。'))));
      }
    }
    dispose=footage(ctx,state,rows,q,display);
  }
  draw();
  return ()=>dispose();
}
