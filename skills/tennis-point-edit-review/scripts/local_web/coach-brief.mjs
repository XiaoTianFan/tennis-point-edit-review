// Pure exports. Both Node and browser receive the same reviewed report.
// The allowlists exclude private IDs, locations, evidence text and raw tracks.
import {drillsFor,strings,questions,questionNote,ratio,stamp} from './coach-labels.mjs';
import {scoreboard,windowTable,paceTables,missingServes} from './coach-tactics.mjs';
import {movementColumns} from './coach-movement.mjs';
const safe=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const num=x=>Number.isFinite(x)?+x.toFixed(3):null;
const pp=x=>x==null?'—':(x>0?'+':'')+x;
const empty='—';
function refs(result) {
  const sessions=new Map(result.timeline.map((m,i)=>[m.value,{...m,index:i+1}]));
  const media=new Map();
  for(const s of result.rows) {
    if(!media.has(s.match))media.set(s.match,new Map());
    const table=media.get(s.match);
    if(!table.has(s.assetId))table.set(s.assetId,table.size+1);
  }
  const clip=(s,sequence)=>'S'+sessions.get(s.match).index+' · V'+media.get(s.match).get(s.assetId)+
    ' · '+s.pointId+' / '+s.id+' · '+stamp(s.t)+(sequence&&s.followId?
      ' → '+s.responseId+' · '+stamp(s.responseT)+' → '+s.followId+' · '+stamp(s.followT):'');
  return {sessions,media,clip};
}
function cell(x) {
  // Guard formula-looking *strings* even after control/space stripping by a spreadsheet.
  let s=typeof x==='number'?String(num(x)??''):String(x??'');
  if(typeof x==='string'&&/^(?:[\p{Z}\p{C}\s]*[=+\-@＝＋－＠]|[\t\r\n])/u.test(s))s="'"+s;
  return '"'+s.replaceAll('"','""')+'"';
}
const coords=['bounce','contact','feet','receiver','waiting','recovery','splitLanding','secondBounce'];
const bounds={heightRange:'contactHeightM',marginRange:'netMarginM',reboundRange:'reboundApexM',
  speedRange:'serveLaunchKph',contactXRange:'contactXM',trialRange:'trialKph',
  impactInterval:'contactRayHeightM',netInterval:'localMarginM',netWindow:'crossingAfterImpactSeconds'};
const shifts=coords.filter(k=>k!=='contact');
const columns=[
  'pointId','id','replyTo','t','contactErrorSeconds','phase','stroke','form','spin','spinBasis','result','miss','endResult',
  'pressureChange','feetCell','contactCell','bounceCell','feetZone','contactZone','bounceZone',
  'feetLane','contactLane','bounceLane','impactSource','netSource',
  'pressure','balance','side','attempt','serveZone','speed','speedMethod','placement','depth','lane','direction',
  'missingFirst','cardT','cardValue','cardUnit','cardTiming','cardKph','trialKph','paceGapKph',
  ...movementColumns,
  'netTouch','height','depthSource','clearance','flightMeanKph','flightStatus','rebound','reboundStage','reboundMethod',
  'incoming','incomingSpin','incomingSpinBasis','incomingNet','incomingDepth','incomingLane','incomingHeight',
  'incomingStage','incomingMethod','incomingPressure','incomingSeconds','incomingErrorSeconds','incomingServe','setupZone','serveAttempt',
  'previousOwn','previousDepth','previousDirection','thirdHitter','response','responseStroke','responseBalance',
  'responsePressure','responseDepth','responseSeconds','responseErrorSeconds','returned','baseline','startDepth','contactAhead',
  'responseId','responseT','responseLane','responseForm','followState','followId','followT',
  'followPhase','followStroke','followResult','followBalance','followPressure',
  'movementToContact','recoveryDistance','readyBaselineGap','readyServiceGap','confidence',
  'contactBand','position','returnStart','deepBand','responseDeep','responseShort','windowExit',
  'arrival','spacing','responseArrival','responseSpacing','followArrival','followSpacing','responseNet',
  'followSeconds','followErrorSeconds','splitSeen','splitSeconds','splitErrorSeconds',
  'bounceT','secondT','secondPosition','secondSeconds','secondErrorSeconds','secondPostSeconds','secondPostErrorSeconds',
  ...['incoming','response','follow'].flatMap(k=>['PreSeconds','PreErrorSeconds','PostSeconds','PostErrorSeconds'].map(s=>k+s))
];
const rename={id:'shotId',t:'contactSeconds',responseT:'replyContactSeconds',followT:'nextOwnContactSeconds',
  cardT:'graphicVideoSeconds',paceGapKph:'modelMinusGraphicKph',missingFirst:'secondWithoutReviewedFirstFault',
  returnX:'recoveryLateralM',returnXShift:'recoveryLateralShiftM',chaseX:'lateralToImpactM',chaseXShift:'lateralToImpactShiftM',
  preBounceX:'lateralByLastSupportBeforeBounceM',preBounceXShift:'lateralByLastSupportBeforeBounceShiftM',
  movingPlayer:'observedOpponentSlot',actionDirection:'opponentActionDirection',
  actionT:'opponentActionVideoSeconds',ownActionT:'ownActionVideoSeconds',preBounceMarkT:'supportBeforeBounceVideoSeconds',
  wideMarkT:'supportOverOneMetreVideoSeconds',
  bounceT:'firstBounceVideoSeconds',secondT:'secondBounceVideoSeconds',secondSeconds:'hitToSecondBounceSeconds',
  secondErrorSeconds:'hitToSecondBounceErrorSeconds',secondPostSeconds:'bounceToBounceSeconds',
  secondPostErrorSeconds:'bounceToBounceErrorSeconds',
  height:'contactHeightM',clearance:'netMarginM',speed:'serveLaunchKph',
  rebound:'reboundApexM',baseline:'behindBaselineM',startDepth:'returnStartBehindBaselineM',contactAhead:'contactAheadM',
  movementToContact:'movementToContactM',recoveryDistance:'recoveryDisplacementM',readyBaselineGap:'readyBaselineGapM',
  readyServiceGap:'readyServiceGapM'};
export function csv(result,{playerName,edited=false}) {
  const {sessions,media}=refs(result);
  const lines=[];
  const push=line=>lines.push(line.map(cell).join(','));
  push(['session','date','scope','surface','player','partner','opponent','video','clock',
    ...columns.map(k=>rename[k]||k),...coords.flatMap(k=>[k+'XM',k+'YM']),
    ...shifts.flatMap(k=>[k+'ShiftXM',k+'ShiftYM']),
    ...Object.values(bounds).flatMap(k=>[k+'Low',k+'High'])]);
  for(const s of result.rows){
    const m=sessions.get(s.match);
    push(['S'+m.index,m.date,m.scope,m.surface,playerName,m.partner,m.opponent,
      'V'+media.get(s.match).get(s.assetId),edited?'edited':'source',
      ...columns.map(k=>s[k]),...coords.flatMap(k=>[s[k]?.[0],s[k]?.[1]]),
      ...shifts.flatMap(k=>[s[k+'Shift']?.[0],s[k+'Shift']?.[1]]),
      ...Object.keys(bounds).flatMap(k=>[s[k]?.[0],s[k]?.[1]])]);
  }
  return '\ufeff'+lines.join('\r\n')+'\r\n';
}

export function stepCsv(result,{playerName,edited=false}){
  const {sessions,media}=refs(result);
  const lines=[['session','date','scope','surface','hitter','video','clock','pointId','shotId','contactSeconds',
    'phase','stroke','supportPlayer','localPlayer','event','stepSeconds','verifiedOffsetSeconds','errorSeconds',
    'map','supportXM','supportYM','shiftXM','shiftYM']];
  for(const s of result.rows){
    const m=sessions.get(s.match);
    for(const q of s.footwork||[]){
      const who=q.player===s.player?'hitter':q.sameTeam?'partner':'opponent';
      lines.push(['S'+m.index,m.date,m.scope,m.surface,playerName,
        'V'+media.get(s.match).get(s.assetId),edited?'edited':'source',
        s.pointId,s.id,s.t,s.phase,s.stroke,who,q.player,q.kind,s.t+q.offset,q.elapsed,q.bound,
        q.status,q.xy?.[0],q.xy?.[1],q.shift?.[0],q.shift?.[1]]);
    }
  }
  return '\ufeff'+lines.map(a=>a.map(cell).join(',')).join('\r\n')+'\r\n';
}

export function pointCsv(result,{playerName}){
  const {sessions}=refs(result);
  const lines=[['session','date','scope','surface','player','partner','opponent','pointId','role','playerHitReviewed',
    'anyHitReviewed','wonReview','wonBroadcast','wonChart','broadcastMethod','disputed','requiresMatchingShot']];
  for(const p of result.pointRows){
    const m=sessions.get(p.match);
    lines.push(['S'+m.index,m.date,m.scope,m.surface,playerName,m.partner,m.opponent,p.pointId,p.role,p.struck,p.reviewed,
      p.won,p.broadcast,p.chart,p.method,!!p.disputed,result.points.byShot]);
  }
  return '\ufeff'+lines.map(row=>row.map(cell).join(',')).join('\r\n')+'\r\n';
}

function heading(x) {return '<h2>'+safe(x)+'</h2>';}
const note=x=>x?'<p class="note">'+safe(x)+'</p>':'';
const title=x=>'<h3>'+safe(x)+'</h3>';
const prose=x=>'<p>'+safe(x)+'</p>';
function table(headers,rows) {
  function cells(row,tag) {
    return '<tr>'+row.map(v=>'<'+tag+'>'+safe(v??empty)+'</'+tag+'>').join('')+'</tr>';
  }
  return '<div class="table"><table><thead>'+cells(headers,'th')+'</thead><tbody>'+
    rows.map(r=>cells(r,'td')).join('')+'</tbody></table></div>';
}
function tiles(items) {
  return '<div class="tiles">'+items.map(([k,v])=>'<div><span>'+safe(k)+'</span><b>'+safe(v)+'</b></div>').join('')+'</div>';
}
// Fixed coordinates and bounded cell count, regardless of the size of a history.
function halfCourt(rows,field,label,l) {
  const data=rows.filter(r=>r[field]);
  if(!data.length)return '';
  const cells=new Map();
  let outside=0;
  for(const r of data){
    let [x,y]=r[field];
    if(field!=='bounce')y=-y;
    if(Math.abs(x)>=8||y<0||y>=18){outside++;continue;}
    const i=Math.floor(x),j=Math.floor(y),id=i+16*j;
    const c=cells.get(id)||{x:i+.5,y:j+.5,n:0};
    c.n++;cells.set(id,c);
  }
  const max=Math.max(1,...[...cells.values()].map(c=>c.n));
  const marks=[...cells.values()].map(c=>'<circle cx="'+c.x+'" cy="'+(-c.y)+'" r="'+
    (.43*Math.sqrt(c.n/max)).toFixed(3)+'" fill="var(--dot)"><title>'+c.n+'</title></circle>').join('');
  const drawing='<svg viewBox="-8.2 -18.2 16.4 18.4" role="img" aria-label="'+safe(label)+'">'+
    '<rect x="-5.485" y="-11.885" width="10.97" height="11.885" fill="var(--court)"/>'+
    '<path d="M-5.485 0V-11.885H5.485V0 M-4.115 0V-11.885 M4.115 0V-11.885 M-4.115 -6.4H4.115 M0 -6.4V0" stroke="var(--paint)" stroke-width=".086" fill="none"/>'+
    '<path d="M-6.4 0H6.4" stroke="var(--net)" stroke-width=".2"/>'+marks+'</svg>';
  const caption=label+' · '+data.length+'/'+rows.length+(outside?' · '+outside+l(' off plot',' 图外'):'');
  return '<figure>'+(field==='bounce'?drawing:drawing.replace('<svg ','<svg class="flip" '))+
    '<figcaption>'+safe(caption)+'</figcaption></figure>';
}

function worksheet(r,settings,labels) {
  const {l,name,display,examples}=labels, {comparison:q}=r;
  const drill=phase=>drillsFor(l)[phase]||l('Follow the ball into the next decision. Mark the next ten comparable contacts.',
    '追踪来球与下一拍选择，再标十个可比触拍。');
  function checks(a) {
    const w=a.withinMatch,o=a.omitPoint;
    return note([
      w.matched?l('Within sessions ','同场差异 ')+pp(w.gapPP)+l(' pp',' 个百分点')+' · '+w.matched+'/'+w.total+
        l(' sessions with both groups.',' 场有两组可判机会。'):l('No session covers both conditions.','没有同场可比机会。'),
      w.reversed?l('Direction reverses within sessions.','同场比较后方向逆转。'):'',
      o?l('Drop one point at a time. Remaining gaps span ','逐分剔除后差值范围 ')+
        pp(o.minPP)+' … '+pp(o.maxPP)+l(' pp when both groups remain.',' 个百分点（仍有两组时）。'):'',
      a.sharedPoints?l('Points in both groups ','两组共有分数 ')+a.sharedPoints:''
    ].filter(Boolean).join(' '));
  }
  const plan=x=>'<div class="plan">'+title(l('Next practice','下一次练习'))+prose(x)+'</div>';
  if(q){
    const condition=x=>x==null?l('Other known cases','其他已知情境'):display(q.field,x);
    return heading(l('Compare two situations','情境对照'))+
      title([name(q.phase),questions(l)[q.outcome],name(q.field)].join('  /  '))+
      table([name(q.field),l('Observed','出现比例'),l('Points','分数'),l('Excluded','结果缺失或不适用')],
        [['A · '+condition(q.value),ratio(q.a.rate),q.a.points,q.a.missing],['B · '+condition(q.against),ratio(q.b.rate),q.b.points,q.b.missing]])+
      note(questionNote(l,q.outcome))+
      note(l('A minus B ','A 减 B ')+pp(q.gapPP)+l(' pp · Eligible ',' 个百分点 · 该阶段 ')+q.eligible+
        l(' · Unknown condition ',' · 情境未知 ')+q.unknownContext+l(' · Other conditions ',' · 其他情境 ')+q.other)+
      checks(q)+(q.sparse?note(l('Fewer than three points on at least one side. Review individual examples.','至少一组少于三分，限个案对照。')):'')+
      [q.a,q.b].map((g,i)=>examples((i?'B':'A')+l(' · observed',' · 出现'),g.examples)+
          examples((i?'B':'A')+l(' · counterexample',' · 反例'),g.counterexamples)).join('')+
      plan(l('Recreate both conditions in alternating order with the same partner. Aim for ten opportunities each. Log unknowns and count “',
        '与同伴交替重现两种情境，各十次。记录未知项，复测“')+questions(l)[q.outcome]+l('” in each group.','”在每组的出现次数。'));
  }
  if(settings.lessons&&r.feedback.length){
    return heading(l('Coach review','教练复盘'))+r.feedback.map(a=>
      title(a.title)+prose(a.observed)+examples(l('Review','例子'),a.examples)+examples(l('Compare','对照'),a.contrast)+
      (a.pair?note(a.pair.a+' / '+a.pair.b+' · '+a.pair.watch):'')+
      prose(a.interpretation)+note(a.alternative)+plan(a.practice+' '+a.test)).join('');
  }
  const a=r.patterns.find(x=>x.withinMatch.gapPP>0&&x.omitPoint?.minPP>0)||r.patterns[0];
  if(a){
    const scope=[name(a.phase),name(a.scope),name(a.surface),a.partner?display('partner',a.partner):''].filter(Boolean);
    return heading(l('One pattern to check','待检验的模式'))+
      title([name(a.field),display(a.field,a.value)].join(' · '))+
      note(scope.join(' / '))+table([l('Context','情境'),l('Misses or faults','失误率'),l('Points','分数')],
        [[display(a.field,a.value),ratio(a.misses),a.points],[l('Other known cases','其他已知情境'),ratio(a.comparison),a.comparisonPoints]])+
      note(l('Exploratory screen across multiple contexts. Inbound net deflections excluded. Unclassified context ',
        '多情境探索，跳过疑似擦网来球。未分类情境 ')+a.unknown)+checks(a)+
      (a.coincides.length?note(l('Same shots also match ','同一组拍还符合 ')+a.coincides.map(c=>name(c.field)+' · '+display(c.field,c.value)).join(' / ')):'')+
      examples(l('Misses','失误'),a.examples)+examples(l('Made from this situation','同情境成功'),a.counterexamples)+
      examples(l('Other situations made','其他情境成功'),a.comparisonClips)+
      plan(a.withinMatch.gapPP>0?drill(a.phase):l('Collect both conditions in a single session before choosing a change.',
        '在同场采集两种情境后再选择调整。'));
  }
  const sample=r.rows.find(s=>!s.deflected&&(s.missed||s.result==='fault'))||r.rows.find(s=>!s.deflected)||r.rows[0];
  if(!sample)return note(l('No matching reviewed shots.','没有符合条件的已核拍。'));
  const match=r.rows.find(s=>s.valid&&!s.deflected&&s.phase===sample.phase&&s.point!==sample.point);
  const label=s=>(s.linked&&s.incoming!=='unknown'?name(s.incoming)+' → ':'')+
    [name(s.phase),s.stroke!==s.phase?name(s.stroke):null,name(s.result)].filter(Boolean).join(' · ');
  return heading(l('One sequence to review','回看一个片段'))+
    note(l('No repeated error pattern passed the screen. Check the incoming ball and the response in context.',
      '筛查未发现符合条件的重复失误。结合来球与回击看实际情境。'))+
    examples(label(sample),[sample])+(match?examples(label(match),[match]):'')+
    plan(sample.deflected?l('Collect comparable shots without a net deflection before changing the target.','先观察同类未触网的球，再考虑调整目标。'):drill(sample.phase));
}
function rates(s,l) {
  const rows=[
    [l('First serves in','一发成功'),s.firstServeIn],[l('Second serves in','二发成功'),s.secondServeIn],
    [l('First serve points won','一发得分'),s.firstWon],[l('Second serve points won','二发得分'),s.secondWon],
    [l('Legal serves mapped','合法发球可定位'),s.mappedServes],[l('Legal serves returned in play','发球被有效回击'),s.returned],
    [l('Returns made on contact','触球接发成功'),s.returnIn],[l('Deep returns faced','面对深接发'),s.deepReplies],
    [l('Serve +1 misses','发后第一拍失误'),s.plusOneMiss],[l('In play from defence','被动回击有效'),s.defendedIn],
    [l('Opponent defending','对手被动'),s.defensiveReplies],[l('Forced errors on replies','对手受迫失误'),s.forcedReply],
    [l('Deep in play · non-serve','非发球有效球深区'),s.deep],[l('Spin classified','旋转已判'),s.labelledSpin],
    [l('Errors classified','失误已分类'),s.classifiedErrors],[l('Recovery mapped','回位已记录'),s.movement],
    [l('Timed incoming links','关联来球有计时'),s.timed],
    ...(s.opponentPreparation.n?[[l('Opponent preparation seen','对手准备可判'),s.opponentPreparation],
      [l('Opponent in motion · seen','对手已移动 / 状态可判'),s.movingAtHit]]:[]),
    ...(s.timedSecondBounce.d?[[l('Timed / visible second bounces','二次落地已计时 / 已标'),s.timedSecondBounce]]:[]),
    ...(s.splitSeen.n?[[l('Own split landings on linked replies','有前拍时本人分腿落地已记录'),s.splitSeen],
      [l('Separate time brackets','分腿落地时间窗可分辨'),s.splitTimed]]:[]),
    [l('Depth known · deep or not','可判深区与否'),s.deepCoverage],
    [l('Lane known · mapped landings','已定位落点可判横区'),s.laneCoverage],
    [l('Height band known · estimates','估计高度可分档'),s.bandCoverage],
    [l('Target known · mapped legal serves','已定位合法发球可判落区'),s.zoneCoverage]
  ].filter(([,r])=>r.d);
  if(!rows.length)return '';
  return heading(l('Serve, return and pressure','发球、接发与压力'))+
    '<dl>'+rows.map(([k,v])=>'<div><dt>'+safe(k)+'</dt><dd>'+safe(ratio(v))+'</dd></div>').join('')+'</dl>'+
    (s.zoneCoverage.n?note(l('Legal serves with a known target','已知落区的合法发球')+'  /  '+
      [[l('Wide','外角'),'wide'],[l('Middle','中路'),'middle'],['T','T'],[l('Outside','边界外'),'outside']].map(([k,f])=>k+' '+ratio(s.placements[f])).join(' · ')):'')+
    note(l('Each rate uses known opportunities only. Deep begins 9.14 m from the net. Reply measures require a linked, judged reply or a confirmed service winner for return rate.',
      '各指标只计可判断的机会。深区距网至少 9.14 米。回击指标要求有可判的相邻拍，接回率也计入确认的发球直得。'));
}

function coverage(r,{l,name}) {
  const regions=r.regions;
  if(!regions?.shots)return '';
  const moves=r.transfers;
  const origin=[['feet',l('Stance','站位')],['contact',l('Ball at impact ≈','触拍时球 ≈')],['bounce',l('Landing','落点')]];
  const cells=origin.flatMap(([k,label])=>regions[k].zones
    .filter(z=>!z.key.includes('?')).sort((a,b)=>a.key.localeCompare(b.key))
    .map(z=>[label+' · '+z.key,z.shots+' / '+z.points,ratio(z.won),ratio(z.miss),ratio(z.press)]));
  const placed=origin.map(([k,label])=>label+' '+regions[k].broad+' / '+regions.shots).join(' · ');
  const body=cells.length?heading(l('Court zones','球场分区'))+note(placed)+
    table([l('Zone','区域'),l('Shots / points','拍 / 分'),l('Points won','得分'),
      l('Misses','失误'),l('Defensive replies','对手被动')],cells)+
    note(l('Hitter below. L, M, R are thirds, with the outer thirds extended. F is inside the service line, B beyond it. Only stable zones are shown. Excludes lets. Misses include faults. Points count once per cell. A point may visit several cells. The reply rate uses rated replies.',
      '击球者在下。横向三等分 L、M、R，两翼向外延伸。F 在发球线前，B 在其后。仅计分区稳定的拍，排除重发。失误含发失。各格内按分去重，同一分可进入多格。对手被动率只用有判定的回应。')):'';
  if(!moves?.rated)return body;
  return heading(l('Change in pressure','局面变化'))+note(moves.rated+' / '+moves.starts+
    l(' starts · ',' 组 · ')+moves.points+l(' distinct points',' 分'))+
    table([l('Opening → same player','起始 → 本人再击'),l('Starts / points','组 / 分'),l('Points won','得分')],
      moves.moves.map(m=>[m.key.split('→').map(name).join(' → '),m.shots+' / '+m.points,ratio(m.won)]))+
    note(l('Only two rated contacts with a continuous reply between. Endings and missing returns remain in the exchange table.',
      '只纳入本人两次局面已判的触球，中间有一次连续回击。提前结束和缺失仍计入回合表。'))+body;
}
function mapsAndMeasures(r,{l,name}) {
  const rows=r.rows,s=r.summary;
  const maps=[['bounce',l('Landing','落点')],['feet',l('Hitter','脚下')],['contact',l('Contact ≈','估计触拍')]]
    .map(([k,label])=>halfCourt(rows,k,label,l)).join('');
  const metrics=Object.entries(s.metrics).filter(([,m])=>m.n).map(([k,m])=>{
    const unit=['speed','flightMeanKph'].includes(k)?'km/h':k.endsWith('Seconds')?'s':'m';
    return [name(k)+' · '+unit,m.n,...[m.p10,m.p50,m.p90].map(v=>v.toFixed(unit==='km/h'?0:2))];
  });
  const sources=(k,counts)=>Object.keys(counts).length?note(name(k)+'  /  '+
    Object.entries(counts).map(([key,v])=>name(key)+' × '+v).join(' · ')):'';
  return (maps?heading(l('Court position','球场位置'))+'<div class="maps">'+maps+'</div>'+
    note(l('From the hitter’s end. Circle area shows counts in 1 m cells, scaled within each map. Counts include misses. Edge calls ',
      '击球者视角。一米网格内按拍数绘制圆面积，每图独立缩放，含失误。近线 ')+s.nearLines+
      l(' · Conflicts withheld ',' · 已排除冲突 ')+s.disputes):'')+
    (metrics.length?heading(l('Measurements in this selection','当前筛选分位数'))+
      table([l('Measure','指标'),'n','P10','P50','P90'],metrics)+
      (s.splitTimed.n?note(l('Split timing uses the first marked landing after the incoming hit, only on linked replies. This excludes balls never reached and cannot show when a player read the shot.',
        '分腿计时只取关联来球后本人的首次已标分腿落地。未碰到球的机会不在分母内，无法推断读懂来球的时刻。')):'')+
      note(l('Coverage varies by shot. Tested shifts can leave a category unknown while the estimate stays in the distribution. Heights, net margins and mean flight speeds depend on the fitted path. Launch speed uses audited legal serves. A rising bounce has no measured peak.',
        '不同球的可见程度不同。测试扰动改变分类时，该分类记为未知，数值保留在分位数中。触拍高度、过网余量和飞行均速依赖拟合。初速只用已审合法发球，仍在上升的反弹不计顶点。'))+
      sources('speed',s.speedSources)+sources('rebound',s.peakSources):'');
}

export function brief(result,settings={}) {
  const {playerName,language,filters={},split='phase',edited=false,doubles=false}=settings;
  if(settings.lessons&&(Object.keys(filters).length||settings.history||result.comparison))
    throw Error('Include coach notes only on a single unfiltered session');
  const zh=language?.startsWith('zh');
  const {l,name}=strings(zh?'zh':'en');
  const {sessions,clip}=refs(result);
  const s=result.summary;
  const aliases={opponent:new Map(),partner:new Map(),match:new Map()};
  for(const m of sessions.values()){
    aliases.match.set(m.value,'S'+m.index);
    if(m.opponentId)aliases.opponent.set(m.opponentId,m.opponent);
    if(m.partnerId)aliases.partner.set(m.partnerId,m.partner);
  }
  function display(k,v) {
    if(Object.hasOwn(aliases,k))return aliases[k].get(v)||name('unknown');
    if(k==='returnStart'&&v==='behind')return l('0–2 m back','底线后 0–2 米');
    if(k==='miss'&&v==='wide')return l('Wide miss','出边线');
    return name(v);
  }
  const examples=(label,items)=>items.length?'<div class="clips"><b>'+safe(label)+'</b>'+
    items.map(s=>'<span>'+safe(clip(s,result.comparison?.outcome.startsWith('follow')))+'</span>').join('')+'</div>':'';
  const labels={l,name,display,examples};
  const tags=[doubles?l('Doubles','双打'):l('Singles','单打'),
    ...result.scopes.map(k=>name(k.value)+' × '+k.shots),
    ...Object.entries(filters).map(([k,v])=>name(k)+' · '+display(k,v))];
  const tag=l('Practice brief','训练简报');
  const headingName=playerName||l('Player','球员');
  const times=edited?l('Edited clip times.','成片时间。'):l('Source video times.','原片时间。');
  const format=l('S = session, V = video in this selection. Point / shot · mm:ss.','S 为场次，V 为本次筛选内的视频编号。分 / 拍 · 分秒。');
  const legend=note(times+' '+format+' '+l('Check the original clip before changing a technique.','改变动作前请核对原片。'));
  const summary=tiles([
    [l('Shots / available','筛选 / 可用拍'),s.shots+' / '+result.baseCount],
    [l('Points with shots','含本人击球的分'),s.points],
    [l('Non-serve misses','非发球失误'),ratio(s.miss)],
    [l('Shown serves in','画面发球成功'),ratio(s.serveIn)]
  ])+note([l('Winners · non-serve','非发球制胜')+' '+s.winners,l('Forced errors','受迫失误')+' '+s.forced,
    l('Unforced errors','非受迫失误')+' '+s.unforced,l('Unknown results','结果未知')+' '+s.unknown,
    l('Replies to possible net cords','疑似擦网后回击')+' '+s.cordReplies].join('  /  '));
  const stats=x=>[x.shots,x.points,ratio(x.miss),ratio(x.serveIn),ratio(x.won)];
  const headers=[l('Shots','拍'),l('Points','分'),l('Misses','失误'),l('Serves in','发球成功'),l('Points won','得分')];
  const sessionsTable=sessions.size?heading(l('Sessions','场次'))+
    table([l('Session · opponent','场次 · 对手'),...headers],
      [...sessions.values()].map(m=>[['S'+m.index,m.date,name(m.surface),name(m.scope),m.opponent,
        m.partner?l('Partner ','搭档 ')+m.partner:''].filter(Boolean).join(' · '),...stats(m)])):'';
  const splits=result.split.length&&split!=='match'?heading(l('Breakdown','分组统计'))+
    table([name(split),...headers],result.split.map(x=>[display(split,x.value),...stats(x)])):'';
  const trends=sessionsTable+splits+note(l('Misses exclude serves and unknown results. Point wins use resolved points with a selected shot. One point may occur in more than one group.',
    '失误率排除发球与未知结果。得分仅含有选中击球且已解决的分，双打按组合计。同一分可以跨组。'));
  const cover=worksheet(result,settings,labels);
  const score=scoreboard(result.points,l,ratio);
  const pace=paceTables(result.rows,l,t=>clip({...t,t:t.cardT??t.t})).map(b=>
    heading(l('Speed checks · ','球速核对 · ')+b.title)+table(b.header,b.body)+note(b.caption)).join('');
  const outcomes=result.points.points?heading(score.title)+table(score.headers,score.rows)+note(score.caveat):'';
  const windows=windowTable(result.windows,l,ratio);
  const exits=windows.body.length?heading(l('How the exchange changed','回合中的局面变化'))+
    table(windows.headers,windows.body)+note(windows.caption):'';
  const seq=result.continuations;
  const next=seq.shots?heading(l('Opening shot → reply → next own shot','起始拍 → 回击 → 本人再击'))+
    table([l('Phase · reply pressure','阶段 · 回击局面'),l('Shots / points','序列 / 分'),
      l('Next miss','再击失误'),l('Attacking','再击主动'),l('Defending','再击被动')],
      seq.groups.map(g=>[name(g.phase)+' · '+name(g.responsePressure),g.shots+' / '+g.points,
        ratio(g.followMiss),ratio(g.followAttack),ratio(g.followDefending)]))+
    note(l('Filters apply to the opening shot. The first two shots must stay in play. Net changes and partner takeovers are excluded.',
      '按起始拍筛选。前两拍有效且连续，排除疑似擦网和搭档接手。'))+
    note(Object.entries(seq.states).map(([k,n])=>name(k)+' × '+n).join(' · ')):'';
  return '<!doctype html><html lang="'+(zh?'zh-CN':'en')+'"><head><meta charset="utf-8">'+
    '<meta name="viewport" content="width=device-width,initial-scale=1">'+
    '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'">'+
    '<title>'+safe(headingName)+' · '+safe(tag)+'</title><style>'+style+'</style></head><body>'+
    '<main><header><strong>COURTSIDE <em>/ COACH</em></strong><span>'+safe(tag)+'</span></header>'+
    '<h1>'+safe(headingName)+'</h1><div class="tags">'+safe(tags.join('   /   '))+'</div>'+
    (result.selective?note(l('Includes selected footage or practice. Rates describe only the recorded shots.',
      '含选段或练习，比例仅适用于记录的拍。')):'')+summary+outcomes+cover+legend+
    (s.shots?(s.unmatchedSeconds?note(missingServes(s,l)):'')+rates(s,l)+exits+next+pace+coverage(result,labels)+trends+mapsAndMeasures(result,labels):'')+
    '<footer>COURTSIDE  /  '+safe(l('Private review · Names and clip markers included','私人复盘 · 含显示名和回放标记'))+'</footer></main></body></html>';
}

// No runtime dependencies in the exported report. Keep these screen tokens
// aligned with court.css. The printer gets the same hierarchy on white.
const style=`
:root{
  color-scheme:dark;--bg:#111517;--panel:#191e21;--ink:#e5e9e8;--muted:#afb9b9;
  --line:#343d40;--lime:#d7ef64;--warm:#ebc278;--dot:#d7ef64;--court:#245b5c;--paint:#d0dedc;--net:#fff;
  --font:"Bahnschrift","Aptos Narrow","IBM Plex Sans","Segoe UI","Microsoft YaHei UI","PingFang SC","Noto Sans SC",sans-serif;
  --mono:"Cascadia Code","Consolas",monospace
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:13px/1.4 var(--font);overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
main{max-width:1150px;margin:auto;padding:0 15px 22px}
header,footer{display:flex;align-items:center;justify-content:space-between;gap:6px 20px;flex-wrap:wrap;min-height:49px;color:var(--muted)}
header{border-bottom:1px solid var(--line);margin-bottom:12px}
header strong{font-weight:600;font-size:19px;letter-spacing:-.4px;color:var(--ink)}
header em{font-style:normal;font-weight:400;color:var(--lime)}
footer{font-size:12px;border-top:1px solid var(--line);margin-top:15px}
h1,h2,h3,p{margin:0}
h1{font-size:19px;line-height:1.25;margin:0 0 3px;font-weight:600}
h2{font-size:15px;font-weight:600;margin:14px 0 6px;border-left:3px solid var(--lime);padding-left:8px}
h3{margin-top:9px;font-size:14px}
p{margin:4px 0}
.note{font-size:12px;color:var(--muted)}
.tags,.plan h3{color:var(--warm);font-weight:600}
.plan{padding:9px 12px;margin:10px 0;background:var(--panel);border:1px solid var(--line)}
.plan h3{margin:0}
.tiles{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));margin:9px 0;background:var(--line);border:1px solid var(--line);gap:1px}
.tiles div,.clips{display:flex;flex-direction:column}
.tiles div{background:var(--panel);padding:8px 10px}
.tiles span{font-size:12px;color:var(--muted)}
.tiles b{font-size:17px;font-weight:600}
.clips{margin:8px 0;font:12px/1.45 var(--mono)}
.clips span{color:var(--muted)}
dl{display:grid;grid-template-columns:1fr 1fr;column-gap:21px;font-size:13px;margin:6px 0}
dl div{display:flex;justify-content:space-between;gap:6px;border-bottom:1px solid var(--line);padding:5px 0}
dd{margin:0;white-space:nowrap;font-weight:600}
.table{overflow:auto}
table{border-collapse:collapse;width:100%;font-size:13px}
td,th{text-align:right;border-bottom:1px solid var(--line);padding:6px 8px;white-space:nowrap}
th{background:var(--panel);font-weight:600}
:is(th,td):first-child{text-align:left;white-space:normal;min-width:8em}
.maps{display:flex;justify-content:center;gap:8px}
figure{margin:0;max-width:31%;text-align:center;font-size:12px;font-weight:600;flex:1;background:var(--panel)}
svg{display:block;width:100%;max-height:215px}
.flip{transform:scaleY(-1)}
figcaption{padding:5px 0}
@media screen and (max-width:720px){
  main{padding:0 8px 15px}dl{display:block}.tiles{grid-template-columns:1fr 1fr}
  .maps{flex-wrap:wrap}figure{flex-basis:45%;max-width:47%}
  header{padding:7px 0}header strong,h1{font-size:17px}footer{padding:6px 0}
}
@page{size:A4;margin:14mm}
@media print{
  :root{color-scheme:light;--ink:#152026;--muted:#44565a;--lime:#38533b;--warm:#9d391c;--line:#bdcccb;
    --bg:white;--panel:#edf3f2;--dot:#aa431e;--court:#e5f3ef;--paint:#58837c;--net:#163d39}
  body{font-size:10pt;line-height:1.32}main{padding:0;max-width:none}.table{overflow:visible}
  td,th,dl div{padding:4px;font-size:9pt}
  h2{margin-top:12px}svg{max-height:150px}.clips{margin:5px 0}footer{margin-top:1.8em}
  h1,h2,h3,header,thead{break-after:avoid}tr,dl div,p,figure,.maps,.plan,.tiles,.clips{break-inside:avoid}
  td,th{white-space:normal}footer{break-before:avoid}*{print-color-adjust:exact}
}
`;
