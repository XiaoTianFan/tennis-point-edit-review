// Keep coordinates hitter-relative. No line calls. A coarse band can survive
// a mark perturbation that straddles a finer boundary, or only one axis may.
import {rate} from './coach-tactics.mjs';

const cutX=[-4.115,-4.115/3,4.115/3,4.115];
const cutY=[-11.885,-9.14,-6.4,-3.2,0,3.2,6.4,9.14,11.885];
const sides=['L','M','R'],files=['A','B','C','D','E'];
const id=r=>r.point??JSON.stringify([r.match,r.pointId]);
const live=new Set(['in','ace','winner']);
const errors=new Set(['forced','unforced','error','fault']);
const levels=['defending','neutral','attacking'];
const axes=['feet','contact','bounce'];
const inRange=axis=>Array.isArray(axis)&&axis.length===2&&axis.every(Number.isFinite)&&axis[0]<=axis[1];
function band(axis,edges,names){
  if(!inRange(axis))return '?';
  const at=x=>names[edges.reduce((i,t)=>i+(x>=t),0)];
  return at(axis[0])===at(axis[1])?at(axis[0]):'?';
}

// Use this check both for chart labels and for the highlighted source area.
// Leave an actual mark untouched. The sensitivity rectangle has no centre dot.
export function zoneBounds(s,field){
  const mark=s?.regions?.[field];
  const target=field==='bounce';
  if(!Array.isArray(mark)||mark.length!==2||!axes.includes(field)||!inRange(mark[0])||!inRange(mark[1])||
    (target&&(s.placement==='conflict'||s.miss==='net'||mark[1][0]<=0))||
    (!target&&mark[1][1]>=0))return null;
  return mark;
}

export function boundsText(bounds){
  const axis=([a,b])=>(Math.floor(a*10)/10).toFixed(1)+'…'+(Math.ceil(b*10)/10).toFixed(1);
  return bounds?'x '+axis(bounds[0])+'   y '+axis(bounds[1])+' m':'—';
}

export function intervalText(pair,unit=' m'){
  if(!inRange(pair))return '—';
  return (Math.floor(pair[0]*100)/100).toFixed(2)+'–'+(Math.ceil(pair[1]*100)/100).toFixed(2)+unit;
}

// The replay receives derived camera coordinates. Charts instead receive
// hitter-relative rows. Do not rotate that match export a second time.
export function replayBounds(d,all=false){
  const result=[];
  for(const field of ['feet','contact','bounce']){
    const hit=field==='contact';
    if(!all&&(hit?d?.flight?.path:d?.[field]))continue;
    if(d?.[field+'Status']==='conflict')continue;
    const band=d?.regions?.[field];
    if(!Array.isArray(band)||band.length!==2||!band.every(inRange))continue;
    if(band[0].some(v=>Math.abs(v)>13)||band[1].some(v=>Math.abs(v)>25))continue;
    result.push({field,band});
  }
  return result;
}

// Run on the original reviewed rows. Even a lane label is suppressed if
// the recorded placement was disputed.
export function address(s,field,flip=false){
  const mark=zoneBounds(s,field);
  if(!mark)return {code:'??',broad:'??',lane:'?',file:'?',rank:'?'};
  const [x,y]=flip?mark.map(([a,b])=>[-b,-a]):mark;
  const file=band(x,cutX,files),rank=band(y,cutY,'0123456789');
  const lane=band(x,cutX.slice(1,-1),sides);
  const depth=band(y,[-6.4,0,6.4],['B','F','F','B']);
  return {code:file+rank,broad:lane+depth,lane,file,rank};
}

export function notation(s){
  const result={};
  for(const axis of axes){
    const {code,broad,lane}=address(s,axis);
    result[axis+'Cell']=code;
    result[axis+'Zone']=broad;
    result[axis+'Lane']=lane;
  }
  return result;
}

function summarize(rows){
  const points=new Map();
  let attempts=0,misses=0,unknown=0,pressed=0,replies=0,winners=0;
  for(const s of rows){
    const key=id(s);
    // Duplicated observations count as actions but never as more point wins.
    if(!points.has(key))points.set(key,s.won);
    else if(points.get(key)!==s.won)points.set(key,null);
    if(live.has(s.result)||errors.has(s.result)){
      attempts++;
      if(errors.has(s.result))misses++;
      if(['winner','ace'].includes(s.result))winners++;
    }else unknown++;
    if(s.result==='in'&&levels.includes(s.responsePressure)&&
      !['possibleCord','cord'].includes(s.netTouch)){
      replies++;
      if(s.responsePressure==='defending')pressed++;
    }
  }
  let won=0,known=0;
  for(const w of points.values())if(typeof w==='boolean'){known++;if(w)won++;}
  return {shots:rows.length,points:points.size,won:rate(won,known),unresolved:points.size-known,
    miss:rate(misses,attempts),unknown,winners,press:rate(pressed,replies)};
}
function buckets(rows,get){
  const by=new Map();
  for(const s of rows){
    const key=get(s);
    if(!by.has(key))by.set(key,[]);
    by.get(key).push(s);
  }
  return by;
}
function matrix(rows,route,cols,ranks){
  const bins=buckets(rows,route);
  const lookup=new Map();
  let seen=0,peak=0;
  for(const rank of ranks)for(const col of cols){
    const key=col+rank,list=bins.get(key)||[];
    const values=summarize(list);
    lookup.set(key,{key,col,rank,list,...values});
    seen+=list.length;
    peak=Math.max(peak,list.length);
  }
  const unplaced=rows.filter(s=>!lookup.has(route(s)));
  return {cols,ranks,lookup,unplaced,seen,total:rows.length,peak,all:summarize(rows)};
}
export function spatial(rows,field='contact',detail='zone'){
  const source=field==='feet'?'feet':'contact';
  const keys=detail==='cell'?files:sides;
  const from=detail==='cell'?['4','3','2','1','0']:['F','B'];
  const to=detail==='cell'?['9','8','7','6','5']:['B','F'];
  const selected=rows.filter(s=>s.result!=='let');
  const get=axis=>s=>s[axis+(detail==='cell'?'Cell':'Zone')]??'??';
  const single=axis=>matrix(selected,get(axis),keys,axis==='bounce'?to:from);
  // The lane transition includes actions missing depth, regardless of scale.
  const route=matrix(selected,s=>(s.bounceLane||'?')+(s[source+'Lane']||'?'),sides,sides);
  return {source,origin:single(source),landing:single('bounce'),route,selected};
}

function table(rows,fn){
  const bins=buckets(rows,fn);
  return [...bins].map(([key,list])=>({key,...summarize(list)})).sort((a,b)=>b.shots-a.shots||a.key.localeCompare(b.key));
}
export function regionReport(rows){
  const eligible=rows.filter(s=>s.result!=='let');
  const summary={...summarize(eligible),lets:rows.length-eligible.length};
  for(const key of axes){
    const count=field=>eligible.filter(s=>s[key+field]&&!s[key+field].includes('?')).length;
    summary[key]={full:count('Cell'),broad:count('Zone'),lateral:count('Lane'),
      zones:table(eligible,s=>s[key+'Zone']??'??')};
    if(key!=='bounce'){
      summary[key].routes=table(eligible,s=>(s[key+'Lane']||'?')+'→'+(s.bounceLane||'?'));
    }
  }
  return summary;
}

// Direction of change between this contact and the same person's next
// continuous turn. This is qualitative pressure at impact, never odds.
export function pressureChange(s){
  if(s.followState!=='continued'||!levels.includes(s.pressure)||!levels.includes(s.followPressure))return 'unknown';
  return ['lostGround','heldGround','gainedGround'][1+Math.sign(levels.indexOf(s.followPressure)-levels.indexOf(s.pressure))];
}
export function transfers(rows){
  const rated=rows.filter(s=>pressureChange(s)!=='unknown');
  return {rated:rated.length,starts:rows.length,points:new Set(rated.map(id)).size,
    moves:table(rated,s=>s.pressure+'→'+s.followPressure),
    changes:table(rated,pressureChange)};
}

export function rally(match,shot){
  if(!shot||match?.id!==shot.match)return [];
  const team=match.teams?.[shot.player]??shot.player;
  const contacts=match.rows.filter(s=>s.pointId===shot.pointId&&s.assetId===shot.assetId)
    .sort((a,b)=>a.t-b.t);
  const home=s=>(match.teams?.[s.player]??s.player)===team;
  return contacts.map((s,i)=>{
    const prev=contacts[i-1],connected=!!prev&&prev.id===s.replyTo&&s.t>prev.t;
    const side=home(s),pressure=levels.indexOf(s.pressure);
    const view=pressure<0?'unknown':levels[side?pressure:2-pressure];
    const code=field=>address(s,field,!side).code;
    return {shot:s,side,connected,view,code:code('contact')+' → '+code('bounce'),stance:code('feet')};
  });
}
