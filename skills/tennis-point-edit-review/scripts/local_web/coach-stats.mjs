// The dashboard and agent CLI use the same denominators and same reply links.
import {rate,pointReport,tempo,windowExit,windows} from './coach-tactics.mjs';
import {notation,regionReport,pressureChange,transfers} from './coach-zones.mjs';
import {movement} from './coach-movement.mjs';
const misses = new Set(['forced','unforced','error']);
const good = new Set(['in','winner','ace']);
const key = (r) => r.point ?? JSON.stringify([r.match,r.pointId]);
const uniq = rows => new Set(rows.map(key)).size;
const finite = Number.isFinite;
const count = (rows,fn) => rows.filter(fn).length;
function group(rows,by) {
  const map = new Map();
  for (const row of rows) {
    const k = by(row) ?? 'unknown';
    if (!map.has(k)) map.set(k,[]);
    map.get(k).push(row);
  }
  return map;
}
function distribution(rows,field) {
  const a = [];
  for(const s of rows)if(finite(s[field]))a.push(s[field]);
  a.sort((x,y)=>x-y);
  function percentile(q) {
    if (!a.length) return null;
    const x=q*(a.length-1),i=Math.floor(x);
    return +(a[i]+(a[Math.ceil(x)]-a[i])*(x-i)).toFixed(3);
  }
  return {n:a.length, p10:percentile(.1),p50:percentile(.5),p90:percentile(.9)};
}
// Keep numeric estimates and use only labels stable under the input shifts.
// A previously recorded legal call constrains the ball to the legal court.
// Do not infer a call from a close landing. Sensitivities are not probabilities.
function band(x,spread,label) {
  if(!finite(x))return 'unknown';
  const raw=label(x);
  if(!spread)return raw;
  const [lo,hi]=finite(spread)?[x-spread,x+spread]:spread;
  return label(lo)===raw&&label(hi)===raw?raw:'unknown';
}
const heightBand=(x,range)=>band(x,range,z=>z<.8?'low':z>1.4?'high':'waist');
const width=(s,pairs)=>pairs&&s.phase!=='serve'?5.485:4.115;
function courtStatus(s,pairs){
  const [x,y]=s.bounce,[dx,dy]=s.bounceShift||[0,0],w=width(s,pairs),end=s.phase==='serve'?6.4:11.885;
  if(Math.abs(x)-dx>w||y+dy<0||y-dy>end)return 'outside';
  if(!good.has(s.result)&&(Math.abs(x)+dx>w||y-dy<0||y+dy>end))return 'unknown';
  return 'inside';
}
function depthOf(s,pairs,question='zone'){
  if(!s?.bounce)return 'unknown';
  const state=courtStatus(s,pairs);
  if(state!=='inside')return state;
  if(s.phase==='serve')return 'short';
  return band(s.bounce[1],s.bounceShift?.[1],y=>question==='deep'?(y>=9.14?'deep':'other'):
    question==='short'?(y<6.4?'short':'other'):y>=9.14?'deep':y>=6.4?'middle':'short');
}
function laneOf(s,pairs,flip=false){
  if(!s?.bounce)return 'unknown';
  const third=width(s,pairs)/3;
  return band(s.bounce[0]*(flip?-1:1),s.bounceShift?.[0],
    x=>x < -third ? 'left' : x > third ? 'right' : 'centre');
}
function zoneOf(s){
  if(s?.phase!=='serve'||!s.bounce)return 'unknown';
  const state=courtStatus(s,false);
  return state==='inside'?band(Math.abs(s.bounce[0]),s.bounceShift?.[0],
    x=>x<4.115/3?'T':x>8.23/3?'wide':'middle'):state;
}
// A drawing aid for back-court drives. Two hypothetical target corners,
// bisected at the hitter's *foot position*, evaluated at receiver depth.
// This is distinct from the observed ball path or an empirical shot cone.
export function courtOptions(feet,receiver,phase,form,depth=11.885) {
  if(!['rally','plusOne'].includes(phase)||form!=='drive'||
    ![11.885,6.4].includes(depth)||!feet||!receiver||
    ![...feet,...receiver].every(finite)||feet[1]*receiver[1]>=0||
    Math.min(Math.abs(feet[1]),Math.abs(receiver[1]))<6.4)return null;
  const z=Math.sign(receiver[1]);
  const targets=[[-4.115,z*depth],[4.115,z*depth]];
  // Sum two unit directions to get the interior angular bisector.
  const dirs=targets.map(([x,y])=>{
    const dx=x-feet[0],dy=y-feet[1],len=Math.hypot(dx,dy);
    return [dx/len,dy/len];
  });
  const slope=(dirs[0][0]+dirs[1][0])/(dirs[0][1]+dirs[1][1]);
  const lateral=feet[0]+(receiver[1]-feet[1])*slope;
  return {feet,targets,receiver,mid:[lateral,receiver[1]],
    // Positive points to the waiting player's right from either end.
    offset:-z*(receiver[0]-lateral)};
}
const spinOf=s=>s?.spinBasis==='tentative'?'unknown':s?.spin??'unknown';
const spinSource=s=>s?.spinBasis??(spinOf(s)==='unknown'?'unknown':'inferred');
// A reply link already requires one continuous source clip. This also
// disallows slow motion, unchecked clocks and overlapping time brackets.
function interval(a,b) {
  if(![a?.contactErrorSeconds,b?.contactErrorSeconds].every(x=>finite(x)&&x>0))return null;
  const bound=a.contactErrorSeconds+b.contactErrorSeconds,dt=b.t-a.t;
  return dt>bound+1e-9?{dt,bound}:null;
}
const cord=s=>['cord','possibleCord'].includes(s?.netTouch);
// Count the next decision only when it belonged to the original hitter.
// Neither a winner nor a missed reply becomes a phantom third contact.
function followState(s,reply,third) {
  if(!good.has(s.result))return 'notLive';
  if(s.result!=='in')return 'endedOnShot';
  if(!reply||reply.result==='unknown')return 'replyMissing';
  if(reply.result!=='in')return 'endedOnReply';
  if(!third)return 'followMissing';
  if(third.player!==s.player)return 'partnerTook';
  if(cord(s)||cord(reply))return 'netChanged';
  return 'continued';
}
function enrich(match,include) {
  const doubles=!!match.teams;
  const contacts=new Map(match.rows.map(s=>[s.id,s]));
  const replies=new Map(match.rows.filter(s=>s.replyTo).map(s=>[s.replyTo,s]));
  const firstFaults=new Set(match.rows.filter(s=>s.phase==='serve'&&s.attempt===1&&s.result==='fault')
    .map(s=>JSON.stringify([s.pointId,s.player])));
  return match.rows.filter(include).map(s=>{
    const incoming=contacts.get(s.replyTo),next=replies.get(s.id);
    const third=replies.get(next?.id);
    const state=followState(s,next,third);
    const follow=state==='continued'?third:null;
    const teamPrev=contacts.get(incoming?.replyTo);
    const prev=!doubles||teamPrev?.player===s.player?teamPrev:null;
    // Only link the same person's feet. At either adjacent contact the axes are reversed.
    const at=shot=>{
      const q=doubles?shot?.positions?.[s.player]:shot?.receiver;
      return q?[-q[0],-q[1]]:null;
    };
    const readyAtReply=at(next),recovery=s.feet?readyAtReply:null,waiting=at(incoming);
    const recoveryShift=doubles?next?.positionShifts?.[s.player]:next?.receiverShift;
    const waitingShift=doubles?incoming?.positionShifts?.[s.player]:incoming?.receiverShift;
    const receiver=doubles?(next?s.positions?.[next.player]:undefined):s.receiver;
    const receiverShift=doubles?(next?s.positionShifts?.[next.player]:undefined):s.receiverShift;
    const startDepth=incoming?.phase==='serve'&&waiting?-waiting[1]-11.885:null;
    const ready=depth=>!doubles&&incoming?courtOptions(incoming.feet,incoming.receiver,incoming.phase,incoming.form,depth):null;
    const deepGap=ready(11.885)?.offset??null,shortGap=ready(6.4)?.offset??null;
    const elapsed=interval(incoming,s),replyTime=interval(s,next);
    // One receiver observation per linked incoming ball. The event-level
    // file retains other players and unreturned shots as well.
    const split=incoming?.footwork?.find(m=>m.player===s.player&&m.kind==='split');
    const b=s.bounce;
    const isServe=s.phase==='serve';
    const valid=good.has(s.result);
    const point=JSON.stringify([match.id,s.pointId]);
    const launch=s.contact;
    const wing=x=>x<-.8?'left':x>.8?'right':'unknown';
    const origin=band(launch?.[0],s.contactXRange,wing),end=band(b?.[0],s.bounceShift?.[0],wing);
    const direction=origin==='unknown'||end==='unknown'?'unknown':origin===end?'line':'cross';
    const row={...s,...notation(s),point,valid,isServe,scope:match.scope,date:match.date,
      ...movement(s,prev,incoming,waiting,waitingShift,elapsed,interval(prev,incoming)),
      cardT:finite(s.cardOffset)?s.t+s.cardOffset:null,
      missingFirst:isServe&&s.attempt===2&&!firstFaults.has(JSON.stringify([s.pointId,s.player])),
      bounceT:finite(s.bounceOffset)?s.t+s.bounceOffset:null,
      secondT:finite(s.secondOffset)?s.t+s.secondOffset:null,
      incomingBounceT:finite(incoming?.bounceOffset)?incoming.t+incoming.bounceOffset:null,
      responseBounceT:finite(next?.bounceOffset)?next.t+next.bounceOffset:null,
      incomingBounce:incoming?.bounce?incoming.bounce.map(x=>-x):null,
      incomingSteps:incoming?.footwork?.filter(m=>m.player===s.player&&m.xy)
        .map(m=>m.xy.map(x=>-x)),
      landingX:b&&valid?b[0]:null, contactX:launch?.[0]??null, contactY:launch?.[1]??null,
      contactAhead:launch&&s.feet?launch[1]-s.feet[1]:null,
      endResult:typeof s.won==='boolean'?s.won?'won':'lost':'unknown',
      depth:depthOf(s,doubles),lane:laneOf(s,doubles),deepBand:depthOf(s,doubles,'deep'),
      serveZone:zoneOf(s),direction,
      spin:spinOf(s),spinBasis:spinSource(s),incomingSpinBasis:spinSource(incoming),
      linked:!!incoming,incoming:incoming?.stroke??'unknown',incomingSpin:spinOf(incoming),
      netTouch:s.netTouch??'unknown',incomingNet:incoming?.netTouch??'unknown',
      deflected:cord(incoming),
      ...tempo(incoming,s,elapsed,'incoming'),...tempo(s,next,replyTime,'response'),
      arrival:s.arrival??'unknown',spacing:s.spacing??'unknown',
      responseArrival:next?.arrival??'unknown',responseSpacing:next?.spacing??'unknown',
      responseNet:next?.netTouch??'unknown',
      incomingSeconds:elapsed?.dt??null,incomingErrorSeconds:elapsed?.bound??null,waiting,waitingShift,startDepth,
      splitSeen:!!split,splitSeconds:split?.elapsed??null,splitErrorSeconds:split?.bound??null,
      splitLanding:split?.xy?.map(v=>-v),splitLandingShift:split?.shift,
      readyBaselineGap:deepGap,readyServiceGap:shortGap,
      readyBand:!finite(deepGap)||!finite(shortGap)?'unknown':
        Math.min(deepGap,shortGap)>1?'right':Math.max(deepGap,shortGap)<-1?'left':'between',
      returnStart:band(startDepth,waitingShift?.[1],d=>d<0?'inside':d<=2?'behind':'farBack'),
      movementToContact:waiting&&s.feet?Math.hypot(waiting[0]-s.feet[0],waiting[1]-s.feet[1]):null,
      incomingDepth:depthOf(incoming,doubles),incomingLane:laneOf(incoming,doubles,true),
      incomingServe:zoneOf(incoming),incomingHeight:heightBand(incoming?.rebound,incoming?.reboundRange),
      incomingStage:incoming?.reboundStage==='apex'?'afterPeak':incoming?.reboundStage??'unknown',
      incomingMethod:incoming?.reboundMethod??'unknown',
      previousOwn:prev?.stroke??'unknown',response:next?.result??'unknown',
      responseStroke:next?.stroke??'unknown',responseBalance:next?.balance??'unknown',
      target:incoming?.phase==='serve'&&incoming.side?incoming.side:teamPrev?.phase==='serve'?teamPrev.side:undefined,
      previousDepth:depthOf(prev,doubles),previousDirection:laneOf(prev,doubles),
      incomingPressure:incoming?.pressure??'unknown',
      responsePressure:next?.pressure??'unknown',
      responseDepth:depthOf(next,doubles),responseLane:laneOf(next,doubles,true),
      responseDeep:depthOf(next,doubles,'deep'),responseShort:depthOf(next,doubles,'short'),
      responseForm:next?.form??'unknown',
      responseId:next?.id,responseT:next?.t,
      followState:state,followId:follow?.id,followT:follow?.t,
      followPhase:follow?.phase??'unknown',followStroke:follow?.stroke??'unknown',
      followPressure:follow?.pressure??'unknown',followBalance:follow?.balance??'unknown',
      followArrival:follow?.arrival??'unknown',followSpacing:follow?.spacing??'unknown',
      readyAtReply,followFeet:follow?.feet,followDepth:depthOf(follow,doubles),followForm:follow?.form??'unknown',
      replyFeet:next?.feet?next.feet.map(x=>-x):null,replyBounce:next?.bounce?next.bounce.map(x=>-x):null,
      previousContact:incoming?.t,previousResult:incoming?.result??'unknown',
      followSeconds:follow?interval(next,follow)?.dt??null:null,
      followErrorSeconds:follow?interval(next,follow)?.bound??null:null,
      ...tempo(next,follow,follow?interval(next,follow):null,'follow'),
      followResult:follow?.result??'unknown',
      // Missing returns in cut footage are not return misses. A reviewed ace
      // or serve winner and a linked, judged return are distinct observations.
      returned:isServe&&valid?(s.result==='ace'||s.result==='winner'?false:
        next?.phase==='return'&&good.has(next.result)?true:next?.phase==='return'&&misses.has(next.result)?false:null):null,
      serveAttempt:teamPrev?.phase==='serve'?teamPrev.attempt:incoming?.phase==='serve'?incoming.attempt:undefined,
      setupZone:zoneOf(teamPrev),
      thirdHitter:s.phase==='plusOne'&&teamPrev?.phase==='serve'?(prev?'server':'serverPartner'):'unknown',
      responseSeconds:replyTime?.dt??null,responseErrorSeconds:replyTime?.bound??null,
      recovery,recoveryShift:recovery?recoveryShift:null,
      recoveryDistance:recovery&&s.feet?Math.hypot(recovery[0]-s.feet[0],recovery[1]-s.feet[1]):null,
      receiver,receiverShift,receiverDepth:isServe&&receiver?receiver[1]-11.885:null,
      baseline:s.feet?-s.feet[1]-11.885:null,
      landingDepth:b&&valid?b[1]:null,
      position:band(s.feet?.[1],s.feetShift?.[1],y=>y<-11.885?'behind':y<-6.4?'inside':'net'),
      contactBand:heightBand(s.height,s.heightRange),
      impactSource:finite(s.height)?'fittedArc':s.impactInterval?'impactRay':'unknown',
      netSource:finite(s.clearance)?'fittedArc':s.netInterval?'localTrace':'unknown',
      missed:misses.has(s.result),decided:valid||misses.has(s.result)};
    row.windowExit=windowExit(row);
    row.pressureChange=pressureChange(row);
    return row;
  });
}

function nextTurn(rows) {
  const decided=rows.filter(s=>good.has(s.followResult)||misses.has(s.followResult));
  const rated=rows.filter(s=>labelled(s.followPressure));
  return {
    followMiss:rate(count(decided,s=>misses.has(s.followResult)),decided.length),
    followAttack:rate(count(rated,s=>s.followPressure==='attacking'),rated.length),
    followDefending:rate(count(rated,s=>s.followPressure==='defending'),rated.length)
  };
}
function summary(rows) {
  const serves=rows.filter(s=>s.isServe);
  const play=rows.filter(s=>!s.isServe);
  const cases=new Map(rows.filter(s=>typeof s.won==='boolean').map(s=>[s.point,s.won]));
  const known=play.filter(s=>s.decided);
  const replies=rows.filter(s=>s.valid&&classified(s.response));
  const returns=known.filter(s=>s.phase==='return');
  const handled=serves.filter(s=>s.returned!=null);
  const pressured=rows.filter(s=>s.valid&&['attacking','neutral','defending'].includes(s.responsePressure));
  const recovering=known.filter(s=>s.pressure==='defending');
  const deepReturns=handled.filter(s=>s.returned&&s.responseDeep!=='unknown');
  const plusOne=known.filter(s=>s.phase==='plusOne');
  const continued=rows.filter(s=>s.followState==='continued');
  const legal=serves.filter(s=>s.valid);
  const placed=legal.filter(s=>s.bounce);
  const zoned=placed.filter(s=>s.serveZone!=='unknown');
  const rallyLandings=play.filter(s=>s.valid && s.bounce);
  const depthKnown=rallyLandings.filter(s=>s.deepBand!=='unknown');
  const attempts=serves.filter(s=>s.valid||s.result==='fault');
  const byAttempt=n=>attempts.filter(s=>s.attempt===n);
  const legalByAttempt=n=>rate(count(byAttempt(n),s=>s.valid),byAttempt(n).length);
  const servePoints=n=>new Map(byAttempt(n).filter(s=>typeof s.won==='boolean'&&
    (s.valid||n===2&&s.result==='fault')).map(s=>[s.point,s.won]));
  const success=n=>rate([...servePoints(n).values()].filter(Boolean).length,servePoints(n).size);
  const endings=Object.fromEntries([...group(rows,s=>s.result)].map(([k,v])=>[k,v.length]));
  return {shots:rows.length,points:uniq(rows),won:rate([...cases.values()].filter(Boolean).length,cases.size),
    endings,miss:rate(count(known,s=>s.missed),known.length),
    cordReplies:count(rows,s=>s.deflected),
    winners:count(play,s=>s.result==='winner'),forced:count(play,s=>s.result==='forced'),
    unforced:count(play,s=>s.result==='unforced'),unknown:count(rows,s=>s.result==='unknown'),
    forcedReply:rate(count(replies,s=>s.response==='forced'),replies.length),
    returnIn:rate(count(returns,s=>s.valid),returns.length),
    playable:rate(count(known,s=>s.valid),known.length),
    linked:rate(count(play,s=>s.linked),play.length),
    timed:rate(count(play,s=>finite(s.incomingSeconds)),count(play,s=>s.linked)),
    timedBounce:rate(count(play,s=>finite(s.incomingPostSeconds)),count(play,s=>s.linked)),
    labelledStroke:rate(count(rows,s=>s.stroke!=='unknown'),rows.length),
    labelledSpin:rate(count(rows,s=>s.spin!=null&&s.spin!=='unknown'),rows.length),
    spinSources:Object.fromEntries([...group(rows,spinSource)].map(([k,v])=>[k,rate(v.length,rows.length)])),
    classifiedErrors:rate(count(known,s=>s.result==='forced'||s.result==='unforced'),count(known,s=>s.missed)),
    defensiveReplies:rate(count(pressured,s=>s.responsePressure==='defending'),pressured.length),
    ...nextTurn(continued),
    defendedIn:rate(count(recovering,s=>s.valid),recovering.length),
    trajectory:rate(count(rows,s=>finite(s.clearance)),rows.length),
    netIntervals:rate(count(rows,s=>s.netSource==='localTrace'),rows.length),
    impactIntervals:rate(count(rows,s=>s.impactSource==='impactRay'),rows.length),
    peakCoverage:rate(count(rows,s=>finite(s.rebound)),rows.length),
    onRise:count(rows,s=>s.incomingStage==='rising'),
    afterPeak:count(rows,s=>s.incomingStage==='afterPeak'),
    peakSources:Object.fromEntries([...group(rows.filter(s=>finite(s.rebound)),s=>s.reboundMethod)].map(([k,v])=>[k,v.length])),
    movement:rate(count(rows,s=>finite(s.recoveryDistance)),rows.length),
    observedSteps:rate(count(rows,s=>s.footwork?.length),rows.length),
    opponentPreparation:rate(count(rows,s=>s.responseMove),rows.length),
    movingAtHit:rate(count(rows,s=>s.responseMove?.state==='travelling'),count(rows,s=>s.responseMove)),
    markedAction:rate(count(rows,s=>s.responseMove?.action),count(rows,s=>s.responseMove)),
    timedAction:rate(count(rows,s=>finite(s.actionSeconds)),count(rows,s=>s.responseMove?.action)),
    lateralComparison:rate(count(rows,s=>s.supportChange==='oppositeSide'),count(rows,s=>s.supportChange!=='unknown')),
    timedSecondBounce:rate(count(rows,s=>finite(s.secondSeconds)),count(rows,s=>finite(s.secondOffset))),
    splitSeen:rate(count(rows,s=>s.splitSeen),count(rows,s=>s.linked)),
    splitTimed:rate(count(rows,s=>finite(s.splitSeconds)),count(rows,s=>s.splitSeen)),
    returned:rate(count(handled,s=>s.returned),handled.length),
    returnCoverage:rate(handled.length,legal.length),
    deepReplies:rate(count(deepReturns,s=>s.responseDeep==='deep'),deepReturns.length),
    plusOneMiss:rate(count(plusOne,s=>s.missed),plusOne.length),
    deep:rate(count(depthKnown,s=>s.deepBand==='deep'),depthKnown.length),
    deepCoverage:rate(depthKnown.length,rallyLandings.length),zoneCoverage:rate(zoned.length,placed.length),
    laneCoverage:rate(count(rows,s=>s.lane!=='unknown'),count(rows,s=>!!s.bounce)),
    bandCoverage:rate(count(rows,s=>s.contactBand!=='unknown'),count(rows,s=>finite(s.height))),
    serveIn:rate(legal.length,attempts.length),lets:count(serves,s=>s.result==='let'),
    firstServeIn:legalByAttempt(1),secondServeIn:legalByAttempt(2),
    unmatchedSeconds:uniq(serves.filter(s=>s.missingFirst)),
    firstWon:success(1),secondWon:success(2),
    classifiedAttempts:rate(byAttempt(1).length+byAttempt(2).length,attempts.length),
    aces:count(serves,s=>s.result==='ace'),faults:count(serves,s=>s.result==='fault'),
    placements:Object.fromEntries(['wide','middle','T','outside'].map(zone=>[zone,rate(count(zoned,s=>s.serveZone===zone),zoned.length)])),
    mappedServes:rate(placed.length,legal.length), landings:rate(count(rows,s=>!!s.bounce),rows.length),
    metrics:Object.fromEntries(['height','rebound','clearance','speed','flightMeanKph','baseline','receiverDepth','startDepth','landingDepth','landingX','contactX','contactY','contactAhead','incomingSeconds','incomingPreSeconds','incomingPostSeconds','responseSeconds','responsePreSeconds','responsePostSeconds','followSeconds','secondSeconds','secondPostSeconds','movementToContact','recoveryDistance','splitSeconds','wideMarkSeconds','returnX','chaseX','readyBaselineGap','readyServiceGap'].map(k=>[k,distribution(k==='receiverDepth'?serves:rows,k)])),
    disputes:count(rows,s=>s.placement==='conflict'), nearLines:count(rows,s=>s.placement==='edge'),
    speedSources:Object.fromEntries([...group(legal.filter(s=>finite(s.speed)),s=>s.speedMethod)].map(([k,v])=>[k,v.length]))};
}

const contextFields = {
  return:['incomingServe','incomingSpin','returnStart','position','balance','stroke','target','serveAttempt'],
  plusOne:['incomingDepth','incomingLane','setupZone','serveAttempt','pressure','balance','stroke',
    'position','incomingSpin','incomingHeight','contactBand','incoming','target'],
  rally:['incomingDepth','incomingLane','incomingSpin','contactBand','incomingHeight','pressure','balance','position','previousOwn','stroke','previousDepth','incoming','readyBand'],
  net:['incomingLane','balance','pressure','stroke','form'],
  serve:['side','spin','attempt']
};
// Context is available no later than the question being asked. For a question
// about the next player, placement is also allowed (on valid shots only).
const classified=x=>good.has(x)||x==='forced'||x==='unforced';
const labelled=x=>x!=null&&x!=='unknown';
export const onThird=k=>['followMiss','followAttack','followDefending'].includes(k);
const judged={
  miss:s=>s.isServe?s.result==='fault'?true:s.valid?false:null:s.decided?s.missed:null,
  defending:s=>labelled(s.pressure)?s.pressure==='defending':null,
  stretched:s=>labelled(s.balance)?s.balance==='stretched':null,
  defensiveReply:s=>s.valid&&labelled(s.responsePressure)?s.responsePressure==='defending':null,
  stretchedReply:s=>s.valid&&labelled(s.responseBalance)?s.responseBalance==='stretched':null,
  forcedReply:s=>s.valid&&classified(s.response)?s.response==='forced':null,
  followMiss:s=>good.has(s.followResult)?false:misses.has(s.followResult)?true:null,
  followAttack:s=>labelled(s.followPressure)?s.followPressure==='attacking':null,
  followDefending:s=>labelled(s.followPressure)?s.followPressure==='defending':null,
  deepReply:s=>s.valid&&good.has(s.response)&&labelled(s.responseDeep)?s.responseDeep==='deep':null,
  shortReply:s=>s.valid&&good.has(s.response)&&labelled(s.responseShort)?s.responseShort==='short':null
};
export const phases=Object.keys(contextFields);
export const outcomes=Object.keys(judged);
export function contrastFields(phase,outcome) {
  if(!phases.includes(phase)||!outcomes.includes(outcome))throw Error('Unsupported phase or question');
  const fields=[...contextFields[phase]];
  if(phase!=='serve')fields.push('ownAtHit','ownAction');
  if(phase!=='serve'&&!['defending','stretched'].includes(outcome))fields.push('arrival','spacing');
  if(outcome==='miss')return [...fields];
  if(outcome==='defending'||outcome==='stretched')
    return phase==='serve'?[]:fields.filter(k=>!['stroke','form','balance','pressure','contactBand'].includes(k));
  const extra=phase==='serve'?['serveZone']:['depth','lane','direction','spin'];
  extra.push('opponentAtHit');
  if(onThird(outcome))extra.push('responsePressure','responseBalance','responseArrival','responseSpacing','responseStroke','responseDepth','responseLane','responseForm');
  return [...fields,...extra];
}
function evidence(r) {
  return {match:r.match,pointId:r.pointId,assetId:r.assetId,viewId:r.viewId,id:r.id,t:r.t,replyTo:r.replyTo??null,
    ...(r.followId?{responseId:r.responseId,responseT:r.responseT,followId:r.followId,followT:r.followT}:{})};
}
function examples(rows,n=3) {
  const seen=new Set();
  return rows.filter(s=>!seen.has(s.point)&&seen.add(s.point)).slice(0,n).map(evidence);
}
// Filters apply to the initiating stroke. Keep all exits visible so that a
// winning first shot never looks worse than a ball which came back in play.
function continuations(rows) {
  const states=Object.fromEntries([...group(rows,s=>s.followState)].map(([k,a])=>[k,a.length]));
  const continued=rows.filter(s=>s.followState==='continued');
  const groups=[...group(continued,s=>JSON.stringify([s.phase,s.responsePressure]))].map(([,a])=>{
    const lost=a.filter(s=>misses.has(s.followResult));
    const kept=a.filter(s=>good.has(s.followResult));
    const sample=examples(lost,1);
    const other=kept.find(s=>!sample.length||s.match!==sample[0].match||s.pointId!==sample[0].pointId)||kept[0];
    if(other)sample.push(evidence(other));
    return {phase:a[0].phase,responsePressure:a[0].responsePressure,shots:a.length,points:uniq(a),
      ...nextTurn(a),examples:sample.length?sample:examples(a,1)};
  }).sort((a,b)=>b.shots-a.shots);
  return {states,shots:continued.length,points:uniq(continued),groups};
}
// Sensitivity to one long rally, or to one unusual point. Remove *all* of
// that point's exposures from both groups. This is descriptive, not a CI.
function leaveOnePointOut(cases,other,error) {
  const counts=new Map(),totals=[0,0,0,0];
  for(const [i,shots] of [[0,cases],[2,other]])for(const s of shots){
    if(!counts.has(s.point))counts.set(s.point,[0,0,0,0]);
    const q=counts.get(s.point);
    totals[i+1]++;q[i+1]++;
    if(error(s)){totals[i]++;q[i]++;}
  }
  let min=Infinity,max=-Infinity;
  for(const q of counts.values()){
    const [a,b,c,d]=totals.map((n,i)=>n-q[i]);
    if(!b||!d)continue;
    const gap=100*(a/b-c/d);
    min=Math.min(min,gap);max=Math.max(max,gap);
  }
  return finite(min)?{minPP:+min.toFixed(1),maxPP:+max.toFixed(1),points:counts.size}:null;
}
const pp=n=>+(100*n).toFixed(1);
const incidence=(a,test)=>rate(count(a,test),a.length);
// A stratum contributes only when both conditions occurred. Weight its risk
// difference by the harmonic mean of the group sizes (constant cancels).
// No independence assumption, inference, causal adjustment or extrapolation.
function withinMatch(a,b,test,detail=false) {
  const g=group(a,s=>s.match),h=group(b,s=>s.match);
  const strata=new Set([...g.keys(),...h.keys()]);
  let weighted=0,weight=0,positive=0,negative=0,tied=0,shots=0;
  const byMatch=[];
  for(const match of strata) {
    const left=g.get(match)||[],right=h.get(match)||[];
    const x=incidence(left,test),y=incidence(right,test);
    const w=x.d&&y.d?x.d*y.d/(x.d+y.d):0;
    const gap=w?x.n/x.d-y.n/y.d:null;
    if(w){
      weight+=w;weighted+=w*gap;shots+=x.d+y.d;
      if(gap>0)positive++;else if(gap<0)negative++;else tied++;
    }
    if(detail)byMatch.push({match,a:x,b:y,gapPP:w?pp(gap):null});
  }
  const pooled=a.length&&b.length?count(a,test)/a.length-count(b,test)/b.length:null;
  return {matched:positive+negative+tied,total:strata.size,shots,positive,negative,tied,
    gapPP:weight?pp(weighted/weight):null,reversed:!!weight&&pooled*weighted<0,
    ...(detail?{byMatch}:{})};
}
// Keep a browser's choice of examples independent of the numerical comparison.
// Only distinct match+point IDs count as distinct points. Missing context, other
// known contexts, and missing outcomes are disjoint exclusions.
export function compare(rows,question,includeRows=false) {
  if(!question||typeof question!=='object'||Array.isArray(question)||
    Object.keys(question).some(k=>!['phase','outcome','field','value','against'].includes(k)))
    throw Error('Supply one comparison with phase, outcome, field, value and optional against');
  const {phase,outcome,field,value,against=null}=question;
  if(!contrastFields(phase,outcome).includes(field))
    throw Error('Context unavailable for this phase or question');
  const valid=x=>labelled(x)&&['string','number'].includes(typeof x)&&String(x).trim().length;
  if(!valid(value)||against!==null&&(!valid(against)||String(against)===String(value)))
    throw Error('Choose two distinct known conditions or omit against');
  const eligible=rows.filter(s=>s.phase===phase);
  const known=eligible.filter(s=>labelled(s[field]));
  const test=judged[outcome];
  const sets=[[],[]],missing=[0,0];
  let other=0;
  for(const s of known){
    const k=String(s[field])===String(value)?0:against==null||String(s[field])===String(against)?1:-1;
    if(k===-1){other++;continue;}
    if(test(s)==null)missing[k]++;else sets[k].push(s);
  }
  const [a,b]=sets;
  const describe=(list,i)=>({
    rate:incidence(list,test),points:uniq(list),missing:missing[i],
    examples:examples(list.filter(test)),counterexamples:examples(list.filter(s=>!test(s))),
    ...(includeRows?{cases:list.map(s=>({row:s,positive:test(s)}))}:{})
  });
  const left=describe(a,0),right=describe(b,1),keys=new Set(a.map(key));
  const sharedPoints=uniq(b.filter(s=>keys.has(key(s))));
  const pair=withinMatch(a,b,test,true);
  const omitPoint=leaveOnePointOut(a,b,test);
  const gapPP=a.length&&b.length?pp(left.rate.n/a.length-right.rate.n/b.length):null;
  const scopes=[...new Set(eligible.map(s=>s.scope))];
  return {phase,outcome,field,value,against,a:left,b:right,
    eligible:eligible.length,unknownContext:eligible.length-known.length,other,
    surfaces:[...new Set(eligible.map(s=>s.surface))],scopes,selective:scopes.some(s=>s!=='full'),
    sharedPoints,points:left.points+right.points-sharedPoints,gapPP,
    sparse:Math.min(left.points,right.points)<3,withinMatch:pair,omitPoint};
}
function patterns(rows) {
  // Descriptive comparisons only. Require independent point IDs and keep the
  // comparison in the same phase. Never silently pool faults with rally errors.
  const out=[],partitions=new Map();
  for (const all of group(rows,s=>JSON.stringify([s.phase,s.surface,s.scope,s.partner])).values()) {
    const {phase,scope,surface,partner}=all[0];
    if (!contextFields[phase]) continue;
    // A reply after a net cord counts in the match, but a changed bounce
    // is weak evidence for a repeatable weakness against that placement.
    const eligible=all.filter(s=>!s.deflected&&(s.decided||s.result==='fault'));
    const error=s=>s.missed||s.result==='fault';
    for (const field of contextFields[phase]) {
      const observed=eligible.filter(s=>s[field]!=null&&s[field]!=='unknown');
      for (const [value,cases] of group(observed,s=>s[field])) {
        const other=observed.filter(s=>s[field]!==value);
        const bad=cases.filter(error), kept=cases.filter(s=>!error(s));
        if (uniq(cases)<3 || uniq(bad)<2 || uniq(other)<3) continue;
        const difference=bad.length/cases.length-count(other,error)/other.length;
        if (difference<=0) continue;
        // One set of shots can be described by several correlated labels.
        // Surface that dependence instead of offering three identical drills.
        const signature=JSON.stringify([cases,other].map(a=>a.map(r=>[r.match,r.id])));
        if(partitions.has(signature)){
          partitions.get(signature).coincides.push({field,value});
          continue;
        }
        const overlap=new Set(other.map(key));
        const sharedPoints=uniq(cases.filter(s=>overlap.has(key(s))));
        const candidate={phase,field,value,surface,scope,...partner?{partner}:{},points:uniq(cases),comparisonPoints:uniq(other),
          missPoints:uniq(bad),matches:new Set(observed.map(s=>s.match)).size,
          opponents:new Set(observed.map(s=>s.opponent).filter(Boolean)).size,
          sharedPoints,coincides:[],unknown:eligible.length-observed.length,
          misses:rate(bad.length,cases.length),comparison:rate(count(other,error),other.length),
          withinMatch:withinMatch(cases,other,error),
          omitPoint:leaveOnePointOut(cases,other,error),
          gapPP:+(100*difference).toFixed(1),examples:examples(bad),counterexamples:examples(kept,2),
          comparisonClips:examples(other.filter(s=>!error(s)),2)};
        out.push(candidate);partitions.set(signature,candidate);
      }
    }
  }
  return out.sort((a,b)=>b.misses.n-a.misses.n||b.gapPP-a.gapPP);
}

export const dimensions=['phase','stroke','spin','form','result','balance','pressure','position',
  'pressureChange','feetZone','contactZone','bounceZone','feetCell','contactCell','bounceCell',
  'feetLane','contactLane','bounceLane',
  'impactSource','netSource',
  'arrival','spacing','responseArrival','responseSpacing','followArrival','followSpacing','windowExit',
  'spinBasis','incomingSpinBasis','opponentAtHit','opponentAction','ownAtHit','ownAction','supportChange',
  'attempt','side','serveZone','depth','lane','direction','contactBand','incoming','incomingSpin','returnStart',
  'incomingDepth','incomingLane','incomingHeight','incomingStage','incomingMethod','reboundStage','reboundMethod',
  'incomingServe','previousOwn','response','responsePressure','responseDepth','setupZone','serveAttempt',
  'target','previousDepth','previousDirection','incomingPressure','responseStroke','responseBalance',
  'responseLane','responseForm','followState','followPhase','followStroke','followResult','followPressure','followBalance',
  'miss','netTouch','incomingNet','opponent','partner','thirdHitter','match','scope','surface','confidence','speedMethod','placement','flightStatus','depthSource','endResult','readyBand'];
export function population({current,history,options={},cache}) {
  const {player,filters={},history:include=false,split='phase'}=options;
  if(!filters||Array.isArray(filters)||typeof filters!=='object')throw Error('Supply filters as a JSON object');
  if(!dimensions.includes(split)||Object.keys(filters).some(k=>!dimensions.includes(k)))
    throw Error('Unsupported analysis dimension');
  const profile=current.profiles[player]?.id;
  if(include && (!profile || !history)) throw Error('Connect library and select a player ID');
  // Browser caches live only for the current immutable response. Keep the last
  // active player, not a second full history for every possible filter.
  const hit=cache&&cache.current===current&&cache.history===history&&cache.include===include&&cache.player===player;
  let {matches,base,choices}=hit?cache:{};
  if(!hit){
    // A person can compete in both formats without silently pooling opportunities.
    matches=include?[...history.filter(m=>!!m.teams===!!current.teams),current]:[current];
    if(new Set(matches.map(m=>m.id)).size!==matches.length)throw Error('Duplicate match ID');
    const select=include?s=>s.profile===profile:s=>s.player===player;
    base=matches.flatMap(m=>enrich(m,select));
    choices=Object.fromEntries(dimensions.map(k=>{
      const values=new Set();
      for(const s of base)values.add(String(s[k]??'unknown'));
      return [k,[...values].sort()];
    }));
    if(cache)Object.assign(cache,{current,history,include,player,matches,base,choices});
  }
  const entries=Object.entries(filters);
  const rows=entries.length?base.filter(s=>entries.every(([k,v])=>String(s[k]??'unknown')===String(v))):base;
  return {baseCount:base.length,base,rows,choices,matches,profile};
}
// An explicit baseline keeps training comparisons prospective. Never infer
// that a different opponent, a highlight reel or an undated session matches it.
function opposition(m,profile){
  const profiles=Object.entries(m.profiles);
  if(!profile)return {};
  const side=m.teams&&m.teams[profiles.find(([,p])=>p.id===profile)?.[0]];
  const rivals=profiles.filter(([k,p])=>m.teams?m.teams[k]!==side:p.id!==profile)
    .map(([,p])=>p).sort((a,b)=>a.id<b.id?-1:1);
  const mate=profiles.find(([k,p])=>m.teams&&m.teams[k]===side&&p.id!==profile)?.[1];
  return {id:rivals.length===(m.teams?2:1)?rivals.map(p=>p.id).join('+'):undefined,
    name:rivals.map(p=>p.name).join(' / ')||undefined,partner:mate};
}
export function followUp(plan,matches,rows) {
  if(!plan)return null;
  const {player,baseline,key:signature,question}=plan;
  const ref=matches.find(m=>m.id===baseline);
  const blocked=status=>({status,baseline,question});
  if(!ref)return blocked('missing');
  const players=m=>Object.values(m.profiles).map(p=>p.id);
  if(!signature||signature!==ref.baselineKey||!players(ref).includes(player))return blocked('changed');
  try{compare([],question);}catch{return blocked('question');}
  const opponent=m=>opposition(m,player);
  const original=opponent(ref);
  const context=m=>{
    if(!m.date||!ref.date)return 'date';
    if(!['full','practice'].includes(ref.scope)||m.scope!==ref.scope)return 'scope';
    if(!labelled(ref.surface)||ref.surface!==m.surface)return 'surface';
    const current=opponent(m);
    if(!original.id||current.id!==original.id)return 'opponent';
    if(ref.teams&&(!original.partner||current.partner?.id!==original.partner.id))return 'partner';
    return null;
  };
  const describe=list=>{
    const {a,b,eligible,unknownContext,other,points,sharedPoints,sparse,gapPP}=compare(list,question);
    return {a,b,eligible,unknownContext,other,points,sharedPoints,sparse,gapPP};
  };
  const games=group(rows.filter(s=>s.profile===player),s=>s.match);
  const before=describe(games.get(baseline)||[]),after=[];
  if(!before.a.rate.d)return blocked('baseline');
  const change=(x,y)=>x.d&&y.d?pp(x.n/x.d-y.n/y.d):null;
  const sessions=matches.filter(m=>m.id!==baseline&&players(m).includes(player)).map(m=>{
    const list=games.get(m.id)||[],result=describe(list);
    const reason=m.date&&ref.date&&m.date<=ref.date?(m.date===ref.date?'sameDay':'earlier'):
      context(m);
    if(!reason)after.push(...list);
    return {match:m.id,title:m.title,date:m.date,reason,...result};
  }).sort((a,b)=>(a.date||'9999').localeCompare(b.date||'9999'));
  const later=describe(after);
  const n=sessions.filter(s=>!s.reason).length;
  return {status:context(ref)||(!n?'pending':!later.a.rate.d?'coverage':'ready'),baseline,question,date:ref.date,title:ref.title,
    before,later,sessions,eligibleSessions:n,changeAPP:change(later.a.rate,before.a.rate),
    changeBPP:change(later.b.rate,before.b.rate)};
}

export function report({current,history,options={},record,lessons=record?.lessons||[],outdated=[],cache}) {
  const {player,split='phase'}=options;
  const {baseCount,base,rows,choices,matches,profile}=population({current,history,options,cache});
  const groups=k=>[...group(rows,s=>s[k])].map(([value,a])=>({value,...summary(a)}));
  const lookup=new Map(matches.map(m=>[m.id,m]));
  const {totals:points,sessions,pointRows}=pointReport(matches,current,options,rows,opposition);
  const shotGroups=groups('match');
  const listed=new Set(shotGroups.map(g=>g.value));
  for(const id of sessions.keys())if(!listed.has(id))shotGroups.push({value:id,...summary([])});
  const timeline=shotGroups.map(x=>{
    const m=lookup.get(x.value);
    const opponent=opposition(m,profile);
    const block=sessions.get(x.value);
    return {...x,title:m.title,date:m.date,scope:m.scope,surface:m.surface,pointLedger:block,
      pointWon:block?.won??rate(0,0),servePointWon:block?.serving.won??rate(0,0),
      returnPointWon:block?.returning.won??rate(0,0),broadcastWon:block?.broadcast??rate(0,0),
      opponent:opponent.name,opponentId:opponent.id,partner:opponent.partner?.name,partnerId:opponent.partner?.id};
  }).sort((a,b)=>(a.date||'9999').localeCompare(b.date||'9999'));
  const saved=followUp(current.profiles[player]?.followUp,matches,base);
  if(options.trendsOnly)return {metricNames:Object.keys(summary([]).metrics),timeline,followUp:saved};
  const chains=[...group(rows.filter(s=>s.linked),s=>JSON.stringify([s.incoming,s.incomingDepth,s.stroke]))]
    .map(([sequence,a])=>({sequence:JSON.parse(sequence),...summary(a),examples:examples(a)}))
    .sort((a,b)=>b.shots-a.shots);
  const citations=new Map(current.rows.map(r=>[r.id,r]));
  const feedback=lessons.filter(a=>a.player===player&&!outdated.includes(a.id))
    .filter(a=>[...a.shots,...a.comparisons||[]].every(id=>citations.has(id)))
    .map(({basis,...a})=>({...a,examples:a.shots.map(id=>evidence(citations.get(id))),
      contrast:(a.comparisons||[]).map(id=>evidence(citations.get(id)))}));
  const scopes=[...group(rows,s=>s.scope)].map(([value,a])=>({value,shots:a.length}));
  const comparison=options.compare===undefined?null:compare(rows,options.compare);
  const proposal=comparison&&comparison.a.rate.d&&!options.history&&!Object.keys(options.filters||{}).length&&
    current.date&&labelled(current.surface)&&['practice','full'].includes(current.scope)&&
    profile&&Object.keys(current.profiles).length===(current.teams?4:2)&&current.baselineKey?
    {player:profile,baseline:current.id,key:current.baselineKey,question:{
      ...options.compare,value:String(comparison.value),against:comparison.against===null?null:String(comparison.against)}}:null;
  return {summary:summary(rows),...(options.compact?{}:{rows,pointRows}),choices,split:groups(split),timeline,chains,
    points,windows:windows(rows),continuations:continuations(rows),patterns:patterns(rows),
    regions:regionReport(rows),transfers:transfers(rows),
    scopes,selective:timeline.some(s=>s.scope!=='full'),feedback,outdated,
    followUp:saved,...(proposal?{retestProposal:proposal}:{}),
    ...(comparison?{comparison}:{}),baseCount};
}
