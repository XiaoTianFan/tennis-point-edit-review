// Opportunity denominators stay distinct from the per-contact and score ledgers.
export const rate=(n,d)=>({n,d,pct:d?+(100*n/d).toFixed(1):null});
const count=(rows,test)=>rows.filter(test).length;
const review=(rows,k)=>rate(count(rows,p=>p[k]===true),count(rows,p=>typeof p[k]==='boolean'));
function tally(rows){
  const won=review(rows,'won'),broadcast=review(rows,'broadcast'),chart=review(rows,'chart');
  return {points:rows.length,won,unresolved:rows.length-won.d,broadcast,chart,
    disputed:count(rows,s=>s.disputed),withoutStrike:count(rows,s=>!s.struck),withoutReview:count(rows,s=>!s.reviewed)};
}
const scopes=new Set(['match','surface','opponent','partner','scope']);
// The side is local to one match. The same profile can be A in one and B
// in the next. Never require a reviewed hit to represent the return of an ace.
export function pointReport(matches,current,options,rows,opposition) {
  const {player,filters={},history=false}=options;
  const profile=current.profiles[player]?.id;
  const byShot=Object.keys(filters).some(k=>!scopes.has(k));
  const seen=new Set(rows.map(r=>r.point)),sessions=new Map(),all=[];
  let missing=0;
  for(const m of matches){
    const local=history?Object.keys(m.profiles).find(k=>m.profiles[k].id===profile):player;
    if(!local)continue;
    const rivals=opposition(m,profile);
    const context={match:m.id,surface:m.surface,scope:m.scope,opponent:rivals.id,partner:rivals.partner?.id};
    if(Object.entries(filters).some(([k,v])=>scopes.has(k)&&String(context[k]??'unknown')!==String(v)))continue;
    if(!Array.isArray(m.points)){missing++;continue;}
    const side=m.teams?.[local]??local;
    const observed=new Set(m.rows.map(s=>s.pointId));
    const points=[];
    for(const p of m.points){
      const struck=seen.has(JSON.stringify([m.id,p.pointId]));
      if(byShot&&!struck)continue;
      const entry={pointId:p.pointId,match:m.id,struck,reviewed:observed.has(p.pointId),
        role:p.server==null?'unknown':p.server===side?'serving':'returning'};
      if(p.winner!=null)entry.won=p.winner===side;
      if(p.broadcast!=null){entry.broadcast=p.broadcast===side;entry.method=p.method;}
      if(p.chart!=null)entry.chart=p.chart===side;
      if(p.disputed)entry.disputed=true;
      points.push(entry);
      all.push(entry);
    }
    if(points.length)sessions.set(m.id,pointSummary(points));
  }
  return {totals:{...pointSummary(all),byShot,missing,sessions:sessions.size},sessions,pointRows:all};
}
function pointSummary(points){
  const split=role=>tally(points.filter(p=>p.role===role));
  return {...tally(points),serving:split('serving'),returning:split('returning'),unknown:split('unknown')};
}

// Seconds before and after a visible first bounce are a paired measurement.
// Both use the same verified timing error on contact and bounce of the first
// shot. Do not add the two bounds when quoting the full interval.
export function tempo(a,b,elapsed,prefix) {
  const t=a?.toBounceSeconds,error=a?.contactErrorSeconds;
  if(!elapsed||!Number.isFinite(t)||t<=2*error+1e-9||elapsed.dt-t<=elapsed.bound+1e-9)return {};
  return {[prefix+'PreSeconds']:t,[prefix+'PreErrorSeconds']:error*2,
    [prefix+'PostSeconds']:elapsed.dt-t,[prefix+'PostErrorSeconds']:elapsed.bound};
}
const wins=new Set(['ace','winner']),errors=new Set(['forced','unforced','error']);
const cord=s=>['cord','possibleCord'].includes(s);
// A window closes at the next contact by the same player. An opponent error
// can end the window earlier. This is an exchange outcome, never a point call.
export function windowExit(r) {
  if(r.result==='let'||r.result==='fault')return 'faultOrLet';
  if(r.result==='unknown')return 'unseen';
  if(cord(r.netTouch))return 'deflection';
  if(errors.has(r.result))return 'missed';
  if(wins.has(r.result))return 'finished';
  if(cord(r.responseNet))return 'deflection';
  if(errors.has(r.response))return 'replyError';
  if(wins.has(r.response))return 'replyWinner';
  if(r.followState==='partnerTook')return 'partnerTook';
  if(r.followState==='continued'&&['attacking','neutral','defending'].includes(r.followPressure))return r.followPressure;
  return 'unseen';
}
export const conditions=[
  ['all',()=>true],
  ['attack',r=>r.pressure==='attacking'&&!r.isServe],
  ['defence',r=>r.pressure==='defending'&&!r.isServe],
  ['pressuredReply',r=>r.result==='in'&&r.responsePressure==='defending'],
  ['openReply',r=>r.result==='in'&&r.responsePressure==='attacking']
];
const unique=rows=>new Set(rows.map(s=>s.point)).size;
const choices=['finished','replyError','missed','replyWinner','attacking','neutral','defending','partnerTook','deflection','unseen','faultOrLet'];
export function windows(rows) {
  const tracked=[];
  for(const [context,test] of conditions) {
    const a=context==='all'?rows:rows.filter(test);
    if(!a.length)continue;
    const exits=Object.fromEntries(choices.map(k=>[k,count(a,r=>r.windowExit===k)]));
    const {attacking,defending,neutral}=exits,n=attacking+defending+neutral;
    const ready=a.filter(r=>r.windowExit==='attacking'&&r.followBalance!=='unknown');
    const next=a.filter(r=>['attacking','neutral','defending'].includes(r.windowExit));
    tracked.push({context,shots:a.length,points:unique(a),exits,judged:n,judgedPoints:unique(next),
      attack:rate(attacking,n),escape:rate(attacking+neutral,n),pushedBack:rate(defending,n),
      stableAttack:rate(count(ready,r=>r.followBalance==='stable'),ready.length)});
  }
  return tracked;
}

// Identical headings, exclusions and denominators in the UI and the brief.
export function scoreboard(p,l,ratio) {
  const bands=[[l('All','全部'),p],[l('Serving','发球分'),p.serving],[l('Returning','接发分'),p.returning],
    [l('Role unknown','发接未判'),p.unknown]].filter(([,b])=>b.points);
  const headers=[l('Role','发接'),l('Points','分数'),l('Won · review','得分 · 复核'),l('Open','未决')];
  const rows=bands.map(([label,b])=>[label,b.points,ratio(b.won),b.unresolved]);
  for(const [k,text] of [['broadcast',l('Won · broadcast','得分 · 转播')],['chart',l('Won · chart','得分 · 独立记录')]]){
    if(!p[k].d)continue;
    headers.push(text);bands.forEach(([,b],i)=>rows[i].push(ratio(b[k])));
  }
  const title=p.byShot?l('Points with a matching shot','含筛选拍的分'):l('Points won · all recorded opportunities','得分率 · 全部记录的机会');
  const summary=!p.byShot&&p.withoutStrike?
    l('Points without a reviewed hit by this player','本人没有已核触拍的分')+' × '+p.withoutStrike:'';
  const caveat=[summary,p.unresolved?l('Open = awaiting review.','未决为待复核。'):'',
    p.broadcast.d||p.chart.d?l('Sources may overlap. Keep columns separate.','来源可重叠，各列不能相加。'):'',
    p.disputed?l('Check disagreements before using these figures','结果有冲突，请先回查')+' × '+p.disputed:'',
    p.missing?l('Sessions without a point ledger','无逐分记录的场次')+' × '+p.missing:''].filter(Boolean).join(' ');
  return {headers,rows,title,caveat};
}

// Describe the change in situation on the same starting population. The
// player is already selected. Repeated windows in a point are dependent.
export function situations(l){
  return {
    all:l('All starts','全部起始拍'),attack:l('Attacking · non-serve','主动 · 非发球'),
    defence:l('Defending · non-serve','被动 · 非发球'),
    pressuredReply:l('Opponent defends','对手被动'),openReply:l('Opponent attacks','对手主动')
  };
}
export function windowTable(rows,l,ratio){
  const labels=situations(l);
  const headers=[l('Starting situation','起始局面'),l('Starts / points','拍数 / 分'),
    l('Winner / reply miss','制胜 / 对手失误'),l('Miss / reply winner','失误 / 对手制胜'),
    l('Attack next','再击主动'),l('Defend next','再击被动'),l('Other¹','其余¹')];
  const body=rows.map(({context,shots,points,exits:e,attack,pushedBack})=>[
    labels[context],shots+' / '+points,e.finished+' / '+e.replyError,e.missed+' / '+e.replyWinner,
    ratio(attack),ratio(pushedBack),e.faultOrLet+e.unseen+e.deflection+e.partnerTook]);
  const caption=l('Only judged next contacts by the original hitter enter the two rates. The rest of that denominator is neutral. Starts can overlap. ¹ Faults, lets, possible cords, partner takeovers or unclear sequences.',
    '两项比例仅按起始击球者下一拍局面已判的机会计算，余下为均势。各行可以重叠。¹ 含发球失误、重发、疑似擦网、搭档接手和缺失。');
  return {headers,body,caption};
}

// Match on information visible before or at the opening contact. Results,
// actual placement and subsequent contacts never enter the match distance.
// For a contrast require a different point and the same session or an
// identified opponent, surface and partner. Report which cues are missing.
export function peers(s,rows){
  const known=v=>v!=null&&v!=='unknown'&&v!=='';
  const serve=s.isServe,receive=s.phase==='return';
  // For a drop shot the same tactical choice can be made off either
  // wing. Require the same form and disclose the wing as a difference.
  const drop=!serve&&!receive&&s.form==='drop';
  const required=serve?['side','attempt']:receive?['target','serveAttempt']:[drop?'form':'stroke'];
  const fields=serve?['spin']:receive?['incomingServe','incomingSpin','returnStart','stroke','balance']:
    ['incoming','incomingLane','incomingDepth','incomingSpin','contactBand','pressure','position','arrival','balance'];
  if(drop)fields.push('stroke');
  if(!known(s.phase)||required.some(k=>!known(s[k])))return {pool:[],required,fields};
  const pool=[];
  for(const x of rows){
    if(s.point===x.point||s.phase!==x.phase||required.some(k=>s[k]!==x[k]))continue;
    if(x.match!==s.match&&(!known(s.opponent)||!known(s.surface)||s.opponent!==x.opponent||
        s.surface!==x.surface||s.scope!==x.scope||s.partner!==x.partner||
        (s.team!=null&&!known(s.partner))))continue;
    const equal=[],different=[],missing=[];
    for(const k of fields){
      if(!known(s[k])||!known(x[k]))missing.push(k);
      else if(s[k]===x[k])equal.push(k);
      else different.push(k);
    }
    if(!serve&&!equal.some(k=>!drop||k!=='stroke'))continue;
    pool.push({row:x,equal,different,missing});
  }
  pool.sort((a,b)=>a.different.length-b.different.length||b.equal.length-a.equal.length||
    Number(b.row.match===s.match)-Number(a.row.match===s.match));
  return {pool,required,fields};
}

// A second look inside one rally is a comparison of moments. It must
// never supply another point to peers() or imply a separate opportunity.
// Use the unfiltered contact list to traverse opponents and partners.
export function rallyStarts(s,rows,match){
  if(!match||match.id!==s.match)return [];
  const contacts=match.rows.filter(x=>x.pointId===s.pointId&&x.assetId===s.assetId);
  const byId=new Map(contacts.map(x=>[x.id,x]));
  if(!byId.has(s.id))return [];
  const replies=new Map(contacts.filter(x=>x.replyTo).map(x=>[x.replyTo,x]));
  const linked=new Set([s.id]);
  function visit(next){
    let x=byId.get(s.id);
    while((x=next(x))&&!linked.has(x.id))linked.add(x.id);
  }
  visit(x=>byId.get(x.replyTo));
  visit(x=>replies.get(x.id));
  return rows.filter(x=>x.match===s.match&&x.player===s.player&&x.point===s.point&&
    x.assetId===s.assetId&&x.id!==s.id&&linked.has(x.id)).sort((a,b)=>a.t-b.t);
}

// Compare only like endpoints. A second bounce closes a different interval
// from a return. Sum the two error brackets, without assuming independence.
export function bounceContrast(a,b,at){
  const prefix=({3:'response',4:'second',6:'incoming',7:'follow'})[at];
  if(!prefix)return null;
  const pair=[];
  for(const phase of ['Pre','Post']){
    const k=prefix+phase,t=k+'Seconds',e=k+'ErrorSeconds';
    if(![a[t],a[e],b[t],b[e]].every(n=>Number.isFinite(n)&&n>0))return null;
    const delta=a[t]-b[t],bound=a[e]+b[e];
    pair.push({delta,bound,overlap:Math.abs(delta)<=bound+1e-9});
  }
  return pair;
}

export function missingServes(s,l){
  return s.unmatchedSeconds?l('Second serves without a reviewed first fault · ','可见二发且未核一发失误 · ')+
    s.unmatchedSeconds+l('. Rates use only attempts shown.',' 分。成功率仅含已记录发球。'):'';
}

export function paceTables(rows,l,ref){
  const names={launch:l('Launch','初速'),flight:l('Flight average','飞行均速'),unknown:l('Timing unknown','口径未知')};
  const phase={serve:l('Serve','发球'),return:l('Return','接发'),plusOne:l('Serve +1','发后第一拍'),rally:l('Rally','相持'),net:l('Net','网前')};
  return Object.entries(names).flatMap(([kind,title])=>{
    const shots=rows.filter(s=>s.cardTiming===kind);
    if(!shots.length)return [];
    const diff=x=>!Number.isFinite(x)?'—':(x>=.05?'+':'')+x.toFixed(1);
    const body=shots.map(s=>{
      const display=s.cardValue+' '+s.cardUnit+(s.cardUnit==='mph'?' · '+s.cardKph.toFixed(1):'');
      const model=s.trialKph?.toFixed(1)??'—';
      return [ref(s),phase[s.phase]??'—',display,model+(s.trialRange?' ('+Math.floor(s.trialRange[0])+'–'+Math.ceil(s.trialRange[1])+')':''),
        diff(s.paceGapKph)];
    });
    return [{title,body,header:[l('Shot','拍'),l('Phase','阶段'),l('Graphic','画面'),l('Test ≈','试算 ≈'),l('Δ','差值')],
      checks:shots.filter(s=>Number.isFinite(s.paceGapKph)).length,
      caption:kind==='flight'?l('km/h · Fitted mean to first bounce minus screen. The app’s flight window may differ.',
        '千米/时 · 触拍至落地的拟合均速减去画面均速。应用的计时区间可能不同。'):
      kind==='launch'?l('km/h · First-bounce test minus screen. Brackets show sensitivity. Tests stay out of serve averages.',
        '千米/时 · 首跳试算初速减去屏显。括号为敏感性范围。试算不计入平均初速。'):
      l('Keep readings separate until the source describes what it times.','测速口径待核，读数暂不比较。')}];
  });
}

