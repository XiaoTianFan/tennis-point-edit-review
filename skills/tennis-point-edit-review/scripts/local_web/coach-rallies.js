import {el,box,row,small,line,button,select,heading,stamp,table,ratio,measure} from './coach-ui.js';
import {population} from './coach-stats.mjs';
import {conditions,situations,peers,rallyStarts,bounceContrast,windows,windowTable} from './coach-tactics.mjs';
import {transport} from './coach-compare.js';
import {exchangeCourt} from './coach-plots.js';
import {rally,transfers} from './coach-zones.mjs';
import {actionLabel} from './coach-movement.mjs';

const key=x=>JSON.stringify([x.match,x.id]);
const decided=x=>x!=null&&x!=='unknown';
const names=(name,...values)=>[...new Set(values.filter(decided).map(name))].join(' · ')||name('unknown');
const slots=s=>[[s.id,s.t],[s.responseId,s.responseT],[s.followId,s.followT],
  [s.id,s.bounceT],[s.id,s.secondT],[s.replyTo,s.previousContact],
  [s.replyTo,s.incomingBounceT],[s.responseId,s.responseBounceT]];
const prefixes=['incoming','response','follow','second'];
const times=s=>prefixes.map(k=>s[k+'Seconds']).filter(Number.isFinite);
const ceiling=x=>(Math.ceil(100*x-1e-7)/100).toFixed(2);

function timingGap(a,b,at,l){
  const changes=bounceContrast(a,b,at);
  if(!changes)return null;
  const labels=[l('Before','落地前'),at===4?l('To second','至二跳'):l('After','落地后')];
  const note=el('details','c-peer c-gap',el('summary','',
    el('b','','A − B'),...changes.map(({delta,bound,overlap},i)=>
      el('span',overlap?'':'c-highlight',labels[i]+' '+(delta>=.005?'+':'')+
        (Math.abs(delta)<.005?'0.00':delta.toFixed(2))+' ± '+ceiling(bound)+' s'))));
  note.append(line(l('Aligned at a bounce. Differences use both timing limits. Colour marks gaps larger than those limits. Other shot conditions can differ.',
    '以落地对齐。差值误差合并两组计时边界，超出边界时高亮。其他击球条件也可能不同。')));
  return note;
}

function tempoBars(s,max,{l}){
  const second=Number.isFinite(s.secondT);
  const title=second?l('Intervals','间隔'):l('Contact intervals','触拍间隔');
  const labels=[l('Into 1','至 1'),l('1 → 2','1 → 2'),l('2 → 3','2 → 3'),l('1 → B2','1 → 二跳')];
  const rows=[];
  for(const [i,prefix] of prefixes.entries()){
    if(![s.replyTo,s.responseId,s.followId,second][i])continue;
    const time=k=>s[prefix+k+'Seconds'];
    const range=k=>Number.isFinite(time(k))?time(k).toFixed(2)+' ± '+ceiling(time(k+'Error'))+' s':'—';
    const duration=time(''),split=Number.isFinite(time('Pre'));
    const bar=box('c-tempo-bar');
    for(const part of split?['Pre','Post']:['']){
      if(!Number.isFinite(time(part)))continue;
      const band=el('i',part);
      band.style.width=100*time(part)/max+'%';
      bar.append(band);
    }
    const pair=split?time('Pre').toFixed(2)+' + '+time('Post').toFixed(2):'';
    const text=duration?duration.toFixed(2)+' s':'—';
    rows.push(box('c-tempo-row',small(labels[i]),bar,el('strong','',text),
      split?small(pair):small('—')));
    if(split)rows.at(-1).title=range('Pre')+' / '+range('Post');
  }
  if(!rows.length)return null;
  const help=el('details','c-audit',el('summary','',l('Timing limits','计时边界')),
    line(l('Time includes the ball’s flight and where you choose to take it. It cannot tell when you saw the cue. Unsplit bars still have two verified contacts.',
      '间隔受球路和选择在哪里击球影响，无法判断何时看懂来球。单色条只确认了两次触球。')));
  const legend=[l('Before bounce','落地前'),l('After bounce','落地后')];
  for(const [i,prefix] of prefixes.entries()){
    if(!Number.isFinite(s[prefix+'Seconds']))continue;
    const pair=(Number.isFinite(s[prefix+'PreSeconds'])?['Pre','Post']:[]).map((k,j)=>legend[j]+' '+s[prefix+k+'Seconds'].toFixed(2)+' ± '+
      ceiling(s[prefix+k+'ErrorSeconds'])+' s');
    pair.push(s[prefix+'Seconds'].toFixed(2)+' ± '+ceiling(s[prefix+'ErrorSeconds'])+' s');
    help.append(line(labels[i]+' · '+pair.join(' / ')));
  }
  return box('c-tempo',row(heading(title),box('grow'),small('● '+legend[0]),small('● '+legend[1])),...rows,
    second?small(l('B2 · Visible second bounce','二跳为可见的二次落地')):null,help);
}

function preparation(s,{name,l,openShot},available) {
  const lines=[];
  const span=(x,e,unit=' s')=>x.toFixed(2)+' ± '+ceiling(e)+unit;
  const jump=(id,t,label)=>available&&Number.isFinite(t)?
    button('▸ '+label,()=>openShot(id,s.match,t),'link',label+' · '+stamp(t)):small(label);
  if(s.responseMove){
    const who=ctxName(s.responseMove.player);
    lines.push(row(small(l('Opponent','对手')+who),jump(s.id,s.actionT,actionLabel(s.responseMove,name)),
      s.actionSeconds?small(span(s.actionSeconds,s.actionErrorSeconds)):null));
  }
  function ctxName(id){return s.team?' · '+id:'';}
  if(s.ownAtHit!=='unknown'){
    lines.push(row(small(l('You at their hit','来球时本人状态')),
      jump(s.replyTo,s.ownActionT,names(name,s.ownAtHit,s.ownAction,s.ownActionDirection)),
      s.actionToContactSeconds?small(l('To impact ','距触拍 ')+span(s.actionToContactSeconds,s.actionToContactErrorSeconds)):null));
  }
  const delta=k=>span(s[k],s[k+'Shift'],' m');
  if(Number.isFinite(s.returnX)&&Number.isFinite(s.chaseX)){
    lines.push(row(small(l('Recovery / chase','回位 / 来球')),small(delta('returnX')+' / '+delta('chaseX')),
      decided(s.supportChange)?el('b','',name(s.supportChange)):null));
  }
  if(s.preBounceMarkSeconds)lines.push(row(small(l('Last support before bounce','落地前末次支撑')),
    jump(s.replyTo,s.preBounceMarkT,delta('preBounceX')),small(span(s.preBounceMarkSeconds,s.preBounceMarkErrorSeconds))));
  if(s.wideMarkSeconds)lines.push(row(small(l('First marked shift > 1 m','首次记录横移超一米')),
    jump(s.replyTo,s.wideMarkT,span(s.wideMarkSeconds,s.wideMarkErrorSeconds))));
  if(!lines.length)return null;
  return box('c-prepare',row(heading(l('Movement','移动'))),...lines,
    el('details','c-audit',el('summary','',l('Reading the marks','如何理解标记')),
      line(l('Times run from the strike to the visible action unless labelled. Horizontal displacement is between visible supports, positive to that player’s right. A continuation may have started before the strike.',
        '未特别说明时，计时从击球至可见动作。横向位移比较可见支撑点，向该球员右侧为正。已在移动的球员可能在击球前就开始了动作。'))));
}

function story(s,ctx,focus,available) {
  const {l,name,openShot}=ctx;
  const cards=box('c-chain');
  const steps=[
    [l('Start','起始'),s.stroke,s.form,s.pressure,s.balance,s.arrival,s.spacing,s.result,s.depth,s.lane],
    [l('Reply','回击'),s.responseStroke,s.responseForm,s.responsePressure,s.responseBalance,s.responseArrival,s.responseSpacing,s.response,s.responseDepth,s.responseLane],
    [l('Next','再击'),s.followStroke,s.followForm,s.followPressure,s.followBalance,s.followArrival,s.followSpacing,s.followResult,s.followDepth]
  ];
  for(const [i,[title,stroke,form,pressure,balance,arrival,spacing,result,depth,lane]] of steps.entries()){
    const [id,t]=slots(s)[i];
    const short=i===2?name(s.followState):name(s.windowExit);
    const jump=id&&available?button(id,()=>openShot(id,s.match),'link',l('Open shot ','打开击球 ')+id+' · '+stamp(t)):small(id||'');
    cards.append(box('c-stage'+(i===focus?' here':''),row(el('b','',i+1+'  '+title),box('grow'),jump),
      id?el('strong','',names(name,stroke,form)):line(short),
      id?small(names(name,pressure,balance)):null,
      id&&(decided(arrival)||decided(spacing))?small(names(name,arrival,spacing)):null,
      id?line(names(name,result,depth,lane)):null));
  }
  return cards;
}

function diagram(s,ctx,canvases,incoming) {
  const {l}=ctx;
  const canvas=el('canvas','c-exchange');
  canvas.setAttribute('aria-label',l('Positions by contact, opening hitter below','按触拍顺序显示站位，起始击球者在下方'));
  canvases.push(()=>exchangeCourt(canvas,s,incoming));
  const steps=s.footwork?.some(m=>m.xy);
  const prior=incoming&&(s.incomingBounce||s.waiting||s.incomingSteps?.length);
  const present=[s.feet,s.readyAtReply,s.followFeet,s.bounce,s.replyFeet,s.replyBounce,s.secondBounce,steps,prior].some(Boolean);
  if(!present)return line(l('No positions mapped for this sequence.','本组尚无可用站位或落点。'));
  const move=s.readyAtReply&&s.followFeet?Math.hypot(s.readyAtReply[0]-s.followFeet[0],s.readyAtReply[1]-s.followFeet[1]):null;
  return box('c-pos',canvas,box('c-pos-key',
    heading(l('Court positions','球场位置')),
    el('span','c-hit',l('●  Opening side below','●  下方为起始击球方')),
    el('span','c-other',l('●  Receiving side','●  接球方')),
    prior&&s.incomingBounce?el('span','c-incoming',l('◎  Incoming bounce','◎  来球落地')):null,
    prior&&(s.waiting||s.incomingSteps?.length)?small(l('□  Feet before 1','□  第 1 拍前脚下')):null,
    s.bounce||s.replyBounce?el('span','c-highlight',l('●  First bounce','●  首落地')):null,
    s.secondBounce?el('span','c-second',l('○  Second bounce','○  二次落地')):null,
    steps?small(l('■  Planted feet after 1','■  第 1 拍后脚下支撑')):null,
    s.recoveryDistance!=null?small(l('Displacement 1 → 2','位移 1 → 2')+'  '+measure(s.recoveryDistance)):null,
    move!=null?small(l('Displacement 2 → 3','位移 2 → 3')+'  '+measure(move)):null));
}

function prompts(s,l){
  if(s.followState==='netChanged'||s.windowExit==='deflection')
    return l('Was there a deflection? Check the net before studying the next movement.','先检查是否擦网变向，再解读脚步。');
  if(s.windowExit==='faultOrLet')
    return l('Keep faults and lets separate. Was the next serve shown?','发球失误与重发分开记。是否看得见下一次发球？');
  if(s.followState==='partnerTook')return l('Who covered the space when your partner took over?','搭档接手时，谁在补位？');
  if(s.form==='drop')return l('Pause at the swing. Which way is the receiver moving? Check the first plant and where they are at the bounce.',
    '停在放短时。接球人正往哪边移动？看第一次支撑和球落地时的站位。');
  if(s.responsePressure==='defending')return l('They are under pressure. Pause on 2. Can you still split and cover a low angle before moving in?',
    '对手被动。停在第 2 拍。前压前能否停稳并守住低角度球？');
  if(s.pressure==='defending')return l('Pause on 2. Where did the first reply let you recover? Try a higher target and check what comes back.',
    '停在第 2 拍。起始拍后回到哪里？试一次更高的目标，看对方回球如何。');
  if(s.phase==='serve')return l('Pause on the return. Check where the server lands and whether the first split leaves room for the next swing.',
    '停在接发触拍。观察发球者落地和第一次分腿，下一拍有挥拍空间吗？');
  if(!s.responseId)return l('Check the approach to contact and the result. Do not assume a finishing shot from a missing reply.',
    '看出手前的情况和结果。不能从缺失的回击推断已经制胜。');
  return l('Pause on 2. Name two replies still possible. Watch the first step, then check where the next ball was actually taken.',
    '停在第 2 拍。说出两种可能的回球。看第一步，再核对实际触球位置。');
}

export function rallyPage(ctx,state,display,setPlayer,sections){
  const {data,root,l,name}=ctx;
  const labels=situations(l);
  let dispose=()=>{};
  const available=s=>s.match===data.current.id||!!ctx.collection;
  const example=s=>[state.history?display('match',s.match):'',s.pointId,s.id,names(name,s.phase,s.stroke),stamp(s.t)].filter(Boolean).join(' · ');
  const label=(text,input)=>el('label','',text,input);
  state.speed??=1;
  function reset(update,focus=true) {
    if(focus)Object.assign(state,{focus:null,paired:false,other:null,at:null});
    Object.assign(state,update);draw();
  }
  function draw(){
    dispose();dispose=()=>{};ctx.resize=null;
    const {player}=state;
    const more=!!data.history&&!!data.current.profiles[player]?.id;
    if(!more)state.history=false;
    const options={player,history:state.history,filters:state.filters};
    const {rows,matches,base}=population({...data,cache:ctx.cache,options});
    const phases=[...new Set(rows.map(s=>s.phase))];
    const scope=select(l('Sequence data','序列数据'),[['',l('This match','本场')],['all',ctx.collection?
      l('All selected sessions','全部所选场次'):l('Player history','跨场')]],state.history?'all':'',v=>{
      setPlayer(player,!!v);reset({history:!!v,context:'all',filters:{}});
    });
    scope.disabled=!more;
    const picker=row(sections(),...ctx.players.map(p=>button(ctx.playerName(p.id),()=>{
      const include=state.history&&!!data.current.profiles[p.id]?.id;
      setPlayer(p.id,include);reset({player:p.id,history:include,phase:'',context:'all',filters:{}});
    },p.id===player?'primary':'')),scope,box('grow'));
    const node=box('c-stack c-next',picker);
    if(Object.keys(state.filters||{}).length){
      const clear=k=>{
        delete state.filters[k];reset({phase:'',context:'all'});
      };
      const applied=row(...Object.entries(state.filters).map(([k,v])=>
        button(name(k)+' · '+display(k,v)+' ×',()=>clear(k),'link')));
      applied.classList.add('c-filters');node.append(applied);
    }
    root.replaceChildren(node);
    if(!rows.length){
      node.append(line(l('No reviewed contacts for this player. Switch player or add a live shot in Replay.',
        '没有该球员的已核触球。请切换球员或在回放中标记。')));
      return;
    }
    if(!phases.includes(state.phase))state.phase='';
    const starts=state.phase?rows.filter(s=>s.phase===state.phase):rows;
    const grouped=windows(starts);
    if(!grouped.some(x=>x.context===state.context))state.context='all';
    const current=grouped.find(x=>x.context===state.context);
    const subset=starts.filter(conditions.find(([k])=>k===state.context)[1]);
    picker.append(state.filters?.phase?'':select(l('Opening phase','起始阶段'),[['',l('All phases','全部阶段')],...phases.map(k=>[k,name(k)])],
      state.phase,v=>reset({phase:v})),select(l('Situation','局面'),grouped.map(a=>[a.context,labels[a.context]+' · '+a.shots]),
        state.context,v=>reset({context:v})));
    const a=subset.find(s=>key(s)===state.focus)||subset.find(s=>available(s)&&s.followId&&s.responsePressure==='defending')||
      subset.find(s=>available(s)&&s.followId)||subset.find(available)||subset[0];
    state.focus=key(a);
    const {pool,required}=peers(a,base);
    const match=matches.find(m=>m.id===a.match);
    const same=rallyStarts(a,base,match);
    const choose=(k)=>reset({focus:k,other:key(a),at:state.paired?state.at:null},false);
    const index=subset.indexOf(a);
    const opening=select(l('Opening shot','起始拍'),subset.map(s=>[key(s),example(s)]),key(a),choose);
    const inputs=row(label(l('Start','起始'),opening),
      button('‹',()=>choose(key(subset[(index+subset.length-1)%subset.length])),'',l('Previous start','上一个起始拍')),
      small((index+1)+' / '+subset.length),
      button('›',()=>choose(key(subset[(index+1)%subset.length])),'',l('Next start','下一个起始拍')));
    inputs.classList.add('c-next-pick');
    const within=state.paired==='rally'&&same.length>0;
    // A coach-selected contrast does not imply the situations were matched.
    // Check both anchors again after edits. Never substitute another contact.
    const lesson=state.paired==='lesson'&&state.lesson;
    const pairRecord=lesson&&!data.outdated?.includes(lesson.id)&&data.record.lessons?.find(n=>n.id===lesson.id)?.pair;
    const cited=pairRecord&&a.id===pairRecord.a&&a.match===data.current.id&&
      rows.find(x=>key(x)===state.other&&x.id===pairRecord.b&&x.match===a.match&&x.pointId!==a.pointId);
    const paired=!!cited||within||state.paired==='peers'&&pool.length>0;
    const candidates=cited?[cited]:within?same:pool.map(p=>p.row);
    const other=candidates.find(r=>key(r)===state.other)||(within&&same.findLast(r=>r.t<a.t))||candidates[0];
    if(!paired)state.paired=false;
    const pair=mode=>reset({paired:mode,other:null,at:null},false);
    if(paired)picker.append(button(l('One sequence','只看本组'),()=>pair(false),'primary'));
    else{
      if(pool.length)inputs.append(button(l('Pair similar starts','配对相似起始拍'),()=>pair('peers')));
      if(same.length)inputs.append(button(l('Same rally','同一回合'),()=>pair('rally')));
    }
    if(!paired)node.append(inputs);
    let pairDetails=null;
    if(cited){
      const lead=el('b','c-highlight',l('Coach selection','教练选例'));
      pairDetails=row(button(l('← Practice plan','← 训练计划'),lesson.back),lead,el('span','',lesson.watch));
    }else if(within){
      pairDetails=small(l('Same rally · 1 point','同一回合 · 1 分'));
    }else if(paired){
      const {equal,different,missing}=pool.find(y=>y.row===other);
      const description=different.length?l('Different · ','不同 · ')+different.map(name).join(' / '):
        l('Same phase','同一阶段')+' · '+name(a.phase);
      pairDetails=el('details','c-peer',el('summary','',l('Pairing','配对依据')+'  /  '+description),
        line(l('Same phase and ','阶段相同，且相同项有 ')+[...required,...equal].map(name).join(' / ')),
        missing.length?line(l('Missing · ','缺失 · ')+missing.map(name).join(' / ')):null,
        small(l('Filters apply to A. Results do not affect pairing.',
          '筛选只作用于 A。结果不参与配对。')));
    }
    if(paired&&!cited){
      // Keep the choice of A and B directly above the respective films.
      // Re-check the available comparisons whenever the opening changes.
      node.append(box('c-dual c-peer-choice',label(el('b','c-opening','A'),opening),label(el('b','c-other-start','B'),
        select(l('Paired example','配对样本'),candidates.map(r=>[key(r),example(r)]),key(other),
          v=>reset({other:v},false)))));
    }
    const shown=paired?[a,other]:[a],films=shown.every(available),max=Math.max(.01,...shown.flatMap(times));
    const alignments=[l('1  Start','1 起始'),l('2  Reply','2 回击'),l('3  Next','3 再击'),
      l('First bounce','首次落地'),l('Second bounce','二次落地'),l('Previous hit','前拍触球'),
      l('Incoming bounce','来球落地'),l('Reply bounce','回击落地')].map((s,i)=>[i,s])
      .filter(([i])=>shown.every(s=>slots(s)[i][0]&&Number.isFinite(slots(s)[i][1])));
    const has=k=>alignments.some(([id])=>id===k);
    const at=has(state.at)?state.at:within?has(6)?6:0:has(1)?1:0;
    const align=select(l('Pause at','暂停位置'),alignments,at,v=>reset({at:+v},false));
    const prompt=row(pairDetails||small(l('Review · ','复盘 · ')+name(a.windowExit)),box('grow'),
      films&&paired?timingGap(a,other,at,l):null,
      films?label(l('Pause at','暂停位置'),align):null);
    prompt.classList.add('c-alignment');
    node.append(prompt);
    const canvases=[],players=[];
    const ribbon=paired?null:strip(ctx,match,a,s=>{
      if(dispose.seekContact?.(s.t))return true;
      if(available(s)){ctx.openShot(s.id,s.match);return true;}
      return false;
    });
    const clips=box(paired?'c-dual c-film-pair':'c-watch-start');
    const comparison=box('c-dual c-pair-stats');
    for(const [i,s] of shown.entries()){
      const [id,t]=slots(s)[at];
      const section=box('c-next-film');
      const video=el('video');
      video.setAttribute('aria-label',example(s));
      if(films){
        const anchorLabel=at===3||at===4?l('Bounce ','落地 ')+(at-2):
          at===6?l('Incoming','来球落地'):at===7?l('Reply','回击落地'):null;
        const end=Math.max(...slots(s).map(x=>x[1]).filter(Number.isFinite));
        players.push({video,shot:{...s,id,t},anchorLabel,whole:!paired,onPosition:ribbon?.update,
          sequenceLength:Math.max(end-t,t-(s.previousContact??s.t))});
        section.append(box('c-display',video));
      }
      const parts=box('c-next-details',story(s,ctx,at,available(s)),tempoBars(s,max,ctx),preparation(s,ctx,available(s)));
      const court=diagram(s,ctx,canvases,films&&(at===5||at===6));
      if(paired){
        const label=()=>row(el('b','',i?'B':'A'),small(s.pointId+' · '+s.id+' · '+name(s.stroke)+' · '+stamp(s.t)));
        if(films)section.prepend(label());
        const heading=label();if(films)heading.classList.add('c-pair-id');parts.prepend(heading);
        parts.append(court);
        comparison.append(parts);
      }else{
        section.append(ribbon.details,box('c-cue',small(l('Watch for','观察')),el('span','',prompts(s,l))));
        parts.append(court);
      }
      if(films||!paired)clips.append(section);
      if(!paired)clips.append(parts);
    }
    if(films||!paired)node.append(clips);
    if(paired)node.append(comparison);
    if(films){
      const controls=box('c-sync');
      if(paired)node.insertBefore(controls,clips);
      else clips.firstChild.insertBefore(controls,clips.firstChild.children[1]);
      dispose=transport(ctx,players,controls,state);
    }else node.append(line(l('Local history stores observations only. Use the original project to see this video.',
      '跨场库只保存观察数据。请打开原工程看录像。')));
    if(!pool.length&&!same.length)node.append(small(l('No comparable start in another point.',
      '没有第二分具备足够相似的起始条件。')));
    const {headers,body,caption}=windowTable(grouped,l,ratio);
    const exits=Object.entries(current.exits).filter(([,v])=>v).map(([k,n])=>small(name(k)+' × '+n));
    const spread=[labels[current.context],current.shots+l(' starts',' 组'),current.points+l(' points',' 分')];
    const status=current.judged?row(small(l('Next own · judged','本人下一拍 · 已判')+' '+current.judged+' / '+current.shots),
      small(current.judgedPoints+l(' points',' 分')),box('grow'),small(l('Attack','主动')+' '+ratio(current.attack)),
      small(l('Defend','被动')+' '+ratio(current.pushedBack)),small(l('Stable when attacking','主动时站稳')+' '+ratio(current.stableAttack))):
      line(l('No rated next contact. Earlier endings and gaps are counted below.','缺少可判的下一拍局面。提前结束和缺失见下方。'));
    node.append(box('c-box',row(heading(l('What carried over?','优势延续了吗？')),box('grow'),small(spread.join(' · '))),
      changes(subset,a,choose,ctx),status,row(...exits),table(headers,body.map(values=>({values}))),line(caption),
      line(starts.some(s=>s.scope!=='full')?l('Includes selected footage or practice. Use cases as examples.','含选段或练习，只作示例。'):
        l('Multiple starts in the same point are related. Compare across points.','同一分内的多个起始拍相互关联，需跨分对照。'))));
    ctx.resize=()=>canvases.forEach(f=>f());ctx.resize();
  }
  draw();
  return ()=>dispose();
}
// One column per reviewed contact. The marker records the hitter's
// pressure rating. Both sides use the same vertical court orientation.
function strip(ctx,match,a,seek) {
  const {l,name}=ctx;
  const frames=rally(match,a),track=box('c-pressure');
  const local=match.id===ctx.data.current.id;
  const label=id=>match.profiles?.[id]?.name||(local?ctx.playerName(id):id);
  const selected=label(a.player),readout=box('c-rally-readout');
  const codes={forehand:'FH',backhand:'BH',serve:'S',overhead:'OH',tweener:'TW'};
  const details=box('c-flow',row(heading(a.pointId+'  /  '+l('Pressure','局面')),
    small(selected+' ↑'),box('grow'),small(l('Opponent ↓','对手 ↓'))),track,readout);
  const buttons=[];
  let active=-2;
  function show(j){
    if(active===j)return;
    if(active>=0)buttons[active].removeAttribute('aria-current');
    active=j;
    const k=frames[j];
    if(!k){readout.replaceChildren(small(l('Before first contact','首次触拍前')));return;}
    const b=buttons[j];
    b.setAttribute('aria-current','step');
    const gap=b.offsetLeft-track.scrollLeft;
    if(gap<0||gap+b.offsetWidth>track.clientWidth)track.scrollLeft=b.offsetLeft-track.clientWidth/2;
    const s=k.shot;
    const title=label(s.player)+'  /  '+s.id;
    const jump=local||ctx.collection?button(title,()=>ctx.openShot(s.id,s.match),'link',
      l('Open replay · ','打开回放 · ')+title):el('b','',title);
    const note=local?ctx.data.record.shots.find(e=>e.id===s.id):null;
    const tip=note?.pressureEvidence||note?.note;
    const change=j&&!k.connected?small(l('Unlinked','未串联')):null;
    const addr=(k.code==='?? → ??'&&k.stance==='??')?null:
      small(l('Feet ','站位 ')+k.stance+'   /   '+l('Ball ','球 ')+k.code);
    readout.replaceChildren(row(jump,el('b','',names(name,s.stroke,s.form)),
      small(names(name,s.pressure,s.balance,s.result)),change,box('grow'),addr));
    if(tip)readout.append(el('p','',tip));
  }
  for(const [j,k] of frames.entries()){
    const s=k.shot;
    const title=(j+1)+' · '+label(s.player)+' · '+name(s.stroke)+' · '+name(s.pressure)+' · '+stamp(s.t);
    const b=button('',()=>{if(!seek(s))show(j);},'c-ball',title);
    b.dataset.side=k.side?'home':'away';
    b.dataset.pressure=k.view;
    b.dataset.hit=s.id;
    if(j&&!k.connected)b.dataset.gap='yes';
    const code=codes[s.stroke]??'?';
    b.append(small(j+1),box('c-tick',el('i')),el('b','',code));
    buttons.push(b);track.append(b);
  }
  details.append(el('details','c-audit',el('summary','',l('How to read','怎么看')),
    line(l('Each bar is a contact. Lime is the starting side, blue the other. High means our side attacks or theirs defends. Low is the reverse. Middle means neutral. A dash is unknown. A break marks a missing link.',
      '每列为一次触球。黄绿是起始方，蓝是对方。高表示己方主动或对手被动，低则相反。居中是均势，横线是未判，断点是没有关联。')),
    line(l('These are judgments at contact, not win probabilities. The names show the actual hitter’s rating. Codes keep the starting side at the bottom throughout. Tap a column to inspect it.',
      '局面以触拍时的观察为准，不能换算成胜率。姓名后的判定属于当拍击球者。全回合起始方固定在下。点击小列查看。'))));
  show(frames.findIndex(k=>k.shot.id===a.id));
  function update(frame,fps){
    show(frames.findLastIndex(k=>Math.floor(k.shot.t*fps+1e-7)<=frame));
  }
  return {details,update};
}

// Off-ball outcomes and enders are kept in the opportunity table below.
// This comparison is specifically about a player's two rated turns.
function changes(rows,a,choose,ctx){
  const {l,name}=ctx,q=transfers(rows);
  if(!q.rated)return null;
  const levels=['attacking','neutral','defending'];
  const options=box('c-change-grid');
  options.append(small(l('From ↓  /  To →','从 ↓  /  到 →')),...levels.map(k=>small(name(k))));
  const example=(from,to)=>{
    const all=rows.filter(s=>s.pressure===from&&s.followPressure===to&&s.pressureChange!=='unknown');
    const i=all.indexOf(a);
    choose(key(all[(i+1)%all.length]));
  };
  for(const [j,from] of levels.entries()){
    options.append(small(name(from)));
    for(const [i,to] of levels.entries()){
      const match=q.moves.find(m=>m.key===from+'→'+to);
      const text=name(from)+' → '+name(to);
      const b=button(match?String(match.shots):'·',()=>example(from,to),'',
        text+(match?' · '+match.shots+l(' starts in ',' 组，共 ')+match.points+l(' points',' 分'):''));
      b.disabled=!match;
      if(match){
        b.dataset.direction=Math.sign(j-i);
        b.setAttribute('aria-pressed',String(a.pressureChange!=='unknown'&&a.pressure===from&&a.followPressure===to));
      }
      options.append(b);
    }
  }
  const count=k=>q.changes.find(v=>v.key===k)?.shots||0;
  const caption=row(...['gainedGround','heldGround','lostGround'].map(k=>small(name(k)+'  '+count(k))));
  const n=q.rated+' / '+q.starts+l(' starts · ',' 组 · ')+q.points+l(' points',' 分');
  const prompt=l('Step through a cell and watch the reply. Check the first recovery step before judging the initial choice.',
    '点击格子逐个看对手回击。评估起始选择前，先看回位的第一步。');
  return box('c-shifts',box('c-stack',row(heading(l('At your return to the ball','再次触球时的局面')),small(n)),
    caption,small(l('Two rated contacts by the same player with one reply between.','同一人两次局面已判的触球，中间有一次回击。')),small(prompt)),options);
}
