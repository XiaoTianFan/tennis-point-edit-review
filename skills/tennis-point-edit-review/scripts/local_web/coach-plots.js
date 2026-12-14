// Court in metres. Render every view from a shared playback clock.
import {intervalText} from './coach-zones.mjs';
const face=()=>getComputedStyle(document.documentElement).getPropertyValue('--font').trim()||'sans-serif';
const green='#d7ef64',cyan='#7de0ed',light='#d7eded',violet='#d8baff',base=11.885,half=4.115;
export function surface(canvas) {
  const scale=Math.min(devicePixelRatio||1,2);
  const w=canvas.clientWidth,h=canvas.clientHeight;
  if (!w||!h) return null;
  if(canvas.width!==Math.round(w*scale)||canvas.height!==Math.round(h*scale)){
    canvas.width=Math.round(w*scale);canvas.height=Math.round(h*scale);
  }
  const c=canvas.getContext('2d');
  c.setTransform(scale,0,0,scale,0,0);c.clearRect(0,0,w,h);
  c.lineJoin='bevel';c.lineCap='butt';c.textAlign='center';c.textBaseline='middle';
  return {c,w,h};
}
function line(c,pts,color,width=1,fill=null) {
  if (!pts.length) return;
  c.beginPath(); c.moveTo(...pts[0]);for(let i=1;i<pts.length;i++)c.lineTo(...pts[i]);
  if(fill){c.fillStyle=fill;c.fill();}
  if(width){c.lineWidth=width;c.strokeStyle=color;c.stroke();}
}
function dot(c,[x,y],r,color,outline='#0a1d23') {
  c.beginPath();c.arc(x,y,r,0,Math.PI*2);c.fillStyle=color;c.fill();
  if(outline){c.lineWidth=1.3;c.strokeStyle=outline;c.stroke();}
}
function rect(x1,y1,x2,y2){return [[x1,y1],[x2,y1],[x2,y2],[x1,y2],[x1,y1]];}
function surfaceLines(c,p,perspective,post=6.399) {
  const pen=(points,color=light,width=1.15,fill)=>line(c,points.map(p),color,width,fill);
  pen(rect(-5.485,-base,5.485,base),'#9fc6c9',1.2,'#1b494b');
  pen(rect(-half,-base,half,base),light,1.25,'#245b5c');
  for (const y of [-6.4,6.4])pen([[-half,y],[half,y]]);
  for (const y of [-base,base])pen([[0,y],[0,y-Math.sign(y)*.28]]);
  pen([[0,-6.4],[0,6.4]]);
  if (perspective) {
    const cord=x=>[x,0,.914+.156*(x/post)**2];
    const top=Array.from({length:33},(_,i)=>cord(post*(i/16-1)));
    pen([[-post,0],...top,[post,0]],'#749797',1,'#08161acf');
    for (let i=0;i<=32;i++)pen([[top[i][0],0],top[i]],'#86a4a65a',.6);
    for(const x of [-post,0,post])pen([[x,0],cord(x)],light,1.7);
    pen(top,'white',1.7);
  } else pen([[-post,0],[post,0]],'white',1.8);
}
function projection(w,h,yaw,pitch,overhead,scope=16,width=6.45) {
  const co=Math.cos(yaw),si=Math.sin(yaw),a=Math.sin(pitch),b=Math.cos(pitch);
  function raw([x,y,z=0]) {
    if (overhead) return [x,-y];
    const along=x*si+y*co,depth=48+along*b-z*a;
    return [48*(x*co-y*si)/depth,-48*(a*along+b*z)/depth];
  }
  const corners=rect(-width,-scope,width,scope).map(raw);
  const axis=i=>corners.map(p=>p[i]);
  const ox=(Math.max(...axis(0))+Math.min(...axis(0)))/2,oy=(Math.max(...axis(1))+Math.min(...axis(1)))/2;
  const scale=Math.max(.1,Math.min((w-14)/(Math.max(...axis(0))-Math.min(...axis(0))),
    (h-14)/(Math.max(...axis(1))-Math.min(...axis(1)))));
  return q=>{const [x,y]=raw(q);return [w/2+(x-ox)*scale,h/2+(y-oy)*scale];};
}
function interpolate(path,t) {
  const i=path.findIndex(q=>q[0]>t);
  if(i===0) return [];
  if(i===-1) return path.map(q=>q.slice(1));
  const a=path[i-1],b=path[i];
  return [...path.slice(0,i).map(q=>q.slice(1)),a.slice(1).map((x,k)=>x+(b[k+1]-x)*(t-a[0])/(b[0]-a[0]))];
}
export function drawCourt(canvas,d,t,orbit,overhead=false,post=6.399,next=null,options=null,pair=null,frameDuration=0,bands=[]) {
  const view=surface(canvas);if(!view)return;
  const {c,w,h}=view;
  const places=[d?.feet,d?.opponent,next?.feet,next?.opponent,d?.bounce,d?.flight?.contact,d?.rise?.path?.at(-1).slice(1),options?.mid,
    d?.secondBounce,...(d?.footwork||[]).map(m=>m.xy),
    ...Object.values(d?.positions||{}),...Object.values(next?.positions||{}),
    ...bands.flatMap(({band:[[x0,x1],[y0,y1]]})=>[[x0,y0],[x1,y1]])].filter(Boolean);
  const scope=(i,min)=>Math.max(min,...places.map(xy=>Math.abs(xy[i])+.6));
  const p=projection(w,h,orbit.yaw,orbit.pitch,overhead,scope(1,16),scope(0,6.45));
  surfaceLines(c,p,!overhead,post);
  if(!d) return;
  const f=d.flight;
  // These are possible floor projections. No centre, flight, change of
  // direction or interpolation can be inferred inside either rectangle.
  if(bands.length){
    c.save();c.setLineDash([4,2]);
    for(const {field,band:[[x0,x1],[y0,y1]]} of bands){
      const tint=field==='feet'?cyan:green;
      line(c,rect(x0,y0,x1,y1).map(p),tint,1.5,tint+'33');
    }
    c.restore();
  }
  if(options&&overhead) {
    const {feet,targets,mid,receiver}=options;
    const tint='#f9cb83';
    line(c,[feet,...targets,feet].map(p),'#f9cb83ab',1.3,'#ffc76818');
    c.setLineDash([7,3,2,3]);
    line(c,[feet,mid].map(p),tint,1.5);c.setLineDash([]);
    line(c,[mid,receiver].map(p),tint,2.5);
    for(const t of targets)dot(c,p(t),3,tint);
    dot(c,p(mid),5,'#152325',tint);
  }
  const team=pair?.primaryTeam??pair?.players.find(u=>u.id===pair.hitter)?.team;
  const people=pair?pair.players.map(u=>[d.positions?.[u.id],next?.positions?.[u.id],team===u.team?cyan:'#f8bc99',u.id]):
    [[d.feet,next?.opponent,cyan],[d.opponent,next?.feet,'#f8bc99']];
  for (const [a,b,color,id] of people) {
    if (!a)continue;
    // A schematic arrow between contacts is unnecessary when there are
    // actual timed supports. Do not join discrete steps into a player path.
    const steps=d.footwork?.some(m=>pair?m.player===id:m.sameTeam===(color===cyan));
    if (b&&!steps) {
      const start=p(a),end=p(b),dx=end[0]-start[0],dy=end[1]-start[1];
      c.setLineDash([3,3]);line(c,[start,end],color,1.5);c.setLineDash([]);
      if(Math.hypot(dx,dy)>15){
        const angle=Math.atan2(dy,dx);
        const wing=s=>[end[0]-Math.cos(angle+.46*s)*7,end[1]-Math.sin(angle+.46*s)*7];
        line(c,[wing(-1),end,wing(1)],color,1.6);
      }else dot(c,end,3,'#172729',color);
    }
    const centre=p(a),size=w>180?5:3.5;
    if(pair&&id===pair.hitter)dot(c,centre,size+3,'#0c2527','white');
    dot(c,centre,size,color);
    if(pair&&!pair.singles&&w>240){
      c.save();c.font='600 11px '+face();c.textAlign='center';
      c.lineWidth=3;c.strokeStyle='#0b1a20';c.fillStyle='white';
      c.strokeText(id,centre[0],centre[1]-10,40);c.fillText(id,centre[0],centre[1]-10,40);c.restore();
    }
  }
  const frame=u=>frameDuration?Math.floor(u/frameDuration+1e-7):u;
  for(const [i,m] of (d.footwork||[]).entries()){
    if(!m.xy||frame(m.t)>frame(t))continue;
    const [x,y]=p(m.xy),large=w>236,s=large?8:3.5,active=frame(t)===frame(m.t);
    const home=pair?.primaryTeam!=null?pair.players.find(u=>u.id===m.player)?.team===team:m.sameTeam;
    c.fillStyle=home?cyan:'#f8bc99';c.fillRect(x-s,y-s,2*s,2*s);
    c.strokeStyle=active?'white':'#0a1d23';c.lineWidth=active?2:1;
    c.strokeRect(x-s,y-s,2*s,2*s);
    if(large){
      c.fillStyle='#071714';c.font='600 11px '+face();
      c.fillText(String(i+1),x,y,2*s-1);
    }
  }
  if(d.bounce) dot(c,p(d.bounce),4,green);
  if(d.secondBounce&&frame(t)>=frame(d.secondTime))dot(c,p(d.secondBounce),5,'#0c2527',violet);
  const postBounce=d.rise?.path;
  for(const [trace,color] of [[f?.path,green],[postBounce,violet]]){
    if(!trace)continue;
    const path=trace.map(q=>q.slice(1));
    const done=trace!==postBounce&&t>=postBounce?.[0][0];
    const played=done?path:interpolate(trace,t);
    line(c,path.map(q=>p(q.slice(0,2))),'#0a2828bb',2);
    line(c,path.map(p),color+'80',2);
    line(c,played.map(p),color,2.8);
    const at=played.at(-1);
    if(at&&!done){
      if(!overhead)line(c,[p(at.slice(0,2)),p(at)],color+'55');
      dot(c,p(at),5.5,color);
    }
  }
  if(postBounce&&!overhead)dot(c,p(d.rise.point),3.5,'#221b30',violet);
  if(!overhead&&f?.path){
    const net=interpolate(f.path,f.crossing).at(-1);
    if(net)line(c,[p([net[0],0,net[2]-.0335]),p([net[0],0,net[2]-.0335-f.clearance])],'#fff',1.7);
  }
}
// Longitudinal projection. The horizontal axis is distance along the court
// (not elapsed time). The net slice is taken at this shot's crossing x.
export function drawElevation(canvas,f,t,post,l,rise,local) {
  const view=surface(canvas);if(!view)return;
  const {c,w,h}=view;
  c.font='12px '+face();c.fillStyle=light;
  if(!f?.path&&!rise?.path&&(local?.netInterval||local?.impactInterval)){
    // Height and clearance have different baselines. Never join their
    // intervals with a line or animate a centre we didn't observe.
    const items=[
      [l('Impact','触拍'),l('Above court','距地面'),cyan,local.impactInterval],
      [l('Net margin','过网余量'),l('Above cord','高出网带'),green,local.netInterval?.margin]
    ].filter(item=>item[3]);
    const scale=Math.max(1.5,Math.ceil(Math.max(...items.map(k=>k[3][1]))*2+0.5)/2);
    const y=a=>h-36-(h-95)*a/scale;
    const gap=scale<=3?.5:1;
    for(let m=0;m<=scale;m+=gap){
      c.fillStyle='#a6bab9';c.fillText(m.toFixed(1),18,y(m));
      line(c,[[39,y(m)],[w-12,y(m)]],m?'#384245':'#8c9c9c',1);
    }
    items.forEach(([caption,base,tint,pair],i)=>{
      const x=39+(w-51)*(i+.5)/items.length,lo=y(pair[0]),hi=y(pair[1]);
      c.fillStyle=tint+'28';c.fillRect(x-19,hi,38,lo-hi);
      for(const h of [hi,lo])line(c,[[x-19,h],[x+19,h]],tint,2);
      c.setLineDash([3,3]);line(c,[[x,hi],[x,lo]],tint,2);c.setLineDash([]);
      c.fillStyle=light;c.font='12px '+face();
      c.fillText(caption,x,16);c.fillText(base,x,y(0)+18);
      c.fillStyle=tint;c.font='600 14px '+face();
      c.fillText(intervalText(pair),x,37,(w-51)/items.length-2);
    });
    return;
  }
  if(!f?.path&&!rise?.path){
    c.fillText(rise?.stage==='rising'?l('Taken on the rise · no peak','上升期回击 · 未达顶点'):
      l('No supported flight for this contact','此拍缺乏可用的轨迹数据'),w/2,h/2);
    return;
  }
  const path=[...(f?.path||[]),...(rise?.path||[])].map(q=>q.slice(1));
  const net=f?.path?interpolate(f.path,f.crossing).at(-1):null;
  const sag=net ? .914+.156*(net[0]/post)**2 : .914;
  const sign=f?.path?Math.sign(path[0][1]):-Math.sign(path.at(-1)[1]);
  const front=Math.max(base,...path.map(p=>p[1]*sign))+.6,end=Math.max(base,...path.map(p=>-p[1]*sign))+.6;
  const max=Math.max(2,Math.ceil(Math.max(...path.map(p=>p[2]))+.32));
  const y=z=>h-37-z/max*(h-84),x=depth=>40+(front-depth*sign)*(w-55)/(front+end);
  const p=([,depth,z])=>[x(depth),y(z)];
  for(let z=0;z<=max;z+=max<=5?.5:Math.ceil(max/6)){
    c.fillStyle='#b1bfc0';c.fillText(z+' m',17,y(z));
    line(c,[[37,y(z)],[w-10,y(z)]],z?'#2d3b3d':'#789093');
  }
  for(const d of [-base,-6.4,6.4,base]){
    line(c,[[x(d),y(0)],[x(d),y(0)+6]],light);
    c.fillText(Math.abs(d)===base?'BL':'SL',x(d),y(0)+19);
  }
  c.fillStyle=light;c.fillText(l('Net','网'),x(0),y(0)+19);
  line(c,[[x(0),y(0)],[x(0),y(sag)]],light,3);
  line(c,[[x(0)-6,y(sag)],[x(0)+6,y(sag)]],light,2);
  for(const [trace,color] of [[f?.path,green],[rise?.path,violet]]){
    if(!trace)continue;
    const done=trace!==rise?.path&&t>=rise?.path?.[0][0];
    const played=interpolate(trace,done?Infinity:t);
    line(c,trace.map(q=>p(q.slice(1))),color+'80',2);
    line(c,played.map(p),color,2.7);
    if(played.length&&!done)dot(c,p(played.at(-1)),5,color);
  }
  c.font='bold 13px '+face();
  if(net){
    dot(c,p(path[0]),4,cyan);
    const bottom=y(sag+f.clearance);
    line(c,[[x(0),y(sag)],[x(0),bottom]],'#f8bc99',2);
    line(c,[[x(0)-5,bottom],[x(0)+5,bottom]],'#f8bc99');
    c.fillStyle='#f8bc99';
    c.fillText(l('Net margin','过网余量')+' ≈ '+f.clearance.toFixed(2)+' m',rise?.stage?w*.26:x(0),19);
  }
  if(rise?.stage){
    if(rise.path)dot(c,p(rise.point),4,'#221b30',violet);
    c.fillStyle=violet;
    c.fillText(rise.path?l('Peak','顶点')+' ≈ '+rise.m.toFixed(2)+' m':l('On the rise','上升期'),net?w*.76:w/2,19);
  }
}
export function drawOverlay(canvas,asset,shot,time,view,active,show,preview,landmarks,proposal,step,moving) {
  const s=surface(canvas);if(!s)return;
  const {c,w,h}=s,p=([x,y])=>[x*w/asset.width,y*h/asset.height];
  if(view) {
    const marks=view.marks;
    if(preview?.preview&&landmarks){
      const project=([x,y])=>{
        const [u,v,z]=preview.preview.map(([a,b,c])=>a*x+b*y+c);
        return p([u/z,v/z]);
      };
      c.setLineDash([5,4]);
      for(const pair of [['nearDL','nearDR'],['farDL','farDR'],['nearDL','farDL'],['nearDR','farDR'],
        ['nearL','farL'],['nearR','farR'],['nearT','farT'],['nearSL','nearSR'],['farSL','farSR'],['leftFoot','rightFoot']]){
        line(c,pair.map(k=>project(landmarks[k])),cyan,2);
      }
      c.setLineDash([]);
    }
    for(const keys of [['nearDL','nearL','nearC','nearR','nearDR'],['farDL','farL','farC','farR','farDR'],
      ['nearSL','nearT','nearSR'],['farSL','farT','farSR'],['nearT','strapFoot','farT'],
      ['leftTop','strapTop','rightTop'],['leftFoot','strapFoot','rightFoot'],
      ['nearL','nearSL','farSL','farL'],['nearR','nearSR','farSR','farR'],['nearDL','farDL'],['nearDR','farDR'],
      ['leftFoot','leftTop'],['strapFoot','strapTop'],['rightFoot','rightTop']]) {
      const pts=keys.filter(k=>marks[k]).map(k=>p(marks[k]));
      line(c,pts,'#0717148c',3.6);line(c,pts,green,1.6);
    }
    for(const [k,xy] of Object.entries(marks)) {
      dot(c,p(xy),active===k?8:5.5,active===k?green:'#13232ae6',active===k?'white':green);
    }
    if(proposal){
      const [x,y]=p(proposal);
      dot(c,[x,y],11,'transparent','#0b1619');
      dot(c,[x,y],10,'transparent','#ffd380');
      dot(c,[x,y],2.5,'#ffd380');
    }
    return;
  }
  if(!shot||!show)return;
  const frame=t=>Math.floor(t/step+1e-7);
  const here=t=>frame(t)===frame(time);
  for(const [i,m] of (shot.footwork||[]).entries()){
    if(!here(m.t)&&(moving||time<m.t||time-m.t>.16))continue;
    const [x,y]=p(m.xy);
    c.fillStyle='#111517';c.fillRect(x-11,y+4,22,15);
    c.fillStyle='#e5e9e8';c.font='600 11px '+face();c.fillText(String(i+1),x,y+12,19);
    line(c,[[x-11,y],[x+11,y]],'#111517',6);
    line(c,[[x-10,y],[x+10,y]],'#fbc392',3);
  }
  if(moving){
    // Screen positions from another frame drift under a camera pan.
    for(const [list,color] of [[shot.track,green],[shot.afterBounce,violet]]){
      const sample=list?.find(q=>here(q[0]));
      if(sample)dot(c,p(sample.slice(1)),4,color);
    }
    if(shot.contactPx&&here(shot.t))dot(c,p(shot.contactPx),6,'#d7ef6440',green);
    if(shot.bounce&&here(shot.bounce[0]))dot(c,p(shot.bounce.slice(1)),6,'#7de0ed55',cyan);
    if(shot.secondBounce&&here(shot.secondBounce[0]))dot(c,p(shot.secondBounce.slice(1)),6,'#c799ff44',violet);
    return;
  }
  if(frame(time)<frame(shot.t))return;
  const postBounce=shot.bounce&&frame(time)>=frame(shot.bounce[0]),ink=postBounce?violet:green;
  const samples=(postBounce?shot.afterBounce:shot.track)||[],after=samples.findIndex(q=>frame(q[0])>frame(time)),end=after<0?samples.length:after;
  // Interpolate only between neighbouring observed samples in the same run.
  if(end&&time-samples[end-1][0]<=.13){
    let start=end-1;
    while(start>0&&end-start<16&&samples[start][0]-samples[start-1][0]<=.13)start--;
    const more=after>=0&&samples[end][0]-samples[end-1][0]<=.13;
    const visible=interpolate(samples.slice(start,more?end+1:end),Math.max(time,samples[end-1][0])).map(p);
    line(c,visible,'#131d25a6',4);line(c,visible,ink,2.3);dot(c,visible.at(-1),4,ink);
  }
  if(shot.contactPx&&time-shot.t<.18)dot(c,p(shot.contactPx),6,'#d7ef6440',green);
  if(postBounce)dot(c,p(shot.bounce.slice(1)),6,'#7de0ed55',cyan);
  if(shot.secondBounce&&frame(time)>=frame(shot.secondBounce[0]))dot(c,p(shot.secondBounce.slice(1)),6,'#c799ff44',violet);
}
// Show unannotated pixels near the active handle in a corner away from the
// cursor. The video stays local and no still image is created or saved.
export function loupe(canvas,media,asset,point) {
  if(!point||!media.paused||media.seeking||media.readyState<2)return;
  const [u,v]=point,w=canvas.clientWidth,h=canvas.clientHeight,c=canvas.getContext('2d');
  const size=Math.floor(Math.min(152,w*.36,h*.58)),d=size/2;
  if(size<55)return;
  const x=u>asset.width/2?12:w-12-size,y=12;
  c.save();c.translate(x+d,y+d);
  c.fillStyle='#101618';c.fillRect(-d,-d,size,size);
  const zoom=Math.max(2,w/asset.width*5),dx=size/zoom,dy=dx*asset.height/asset.width*(w/h);
  const scaleX=media.videoWidth/asset.width,scaleY=media.videoHeight/asset.height;
  c.imageSmoothingEnabled=false;
  c.drawImage(media,(u-dx/2)*scaleX,(v-dy/2)*scaleY,dx*scaleX,dy*scaleY,-d,-d,size,size);
  c.strokeStyle=green;c.lineWidth=1.5;c.strokeRect(-d,-d,size,size);
  for(const i of [-1,1]){
    line(c,[[0,4*i],[0,17*i]],'#0b1414',3);line(c,[[4*i,0],[17*i,0]],'#0b1414',3);
    line(c,[[0,4*i],[0,17*i]],green,1.2);line(c,[[4*i,0],[17*i,0]],green,1.2);
  }
  c.restore();
}
export function heat(canvas,rows,field) {
  const view=surface(canvas);if(!view)return;
  const points=rows.map(r=>r[field]).filter(Boolean);
  const extent=(i,min)=>points.reduce((m,xy)=>Math.max(m,Math.abs(xy[i])+.5),min);
  const {c,w,h}=view,p=projection(w,h,0,0,true,extent(1,16),extent(0,6.45));
  surfaceLines(c,p,false);
  // Use fixed 1-metre bins so intensity does not change with screen resolution.
  const bins=new Map();
  for(const [x,y] of points) {
    const k=[Math.floor(x),Math.floor(y)].join(',');
    bins.set(k,(bins.get(k)||0)+1);
  }
  const peak=Math.max(1,...bins.values()),radius=Math.max(9,(p([1,0])[0]-w/2)*1.65);
  for(const [k,n] of bins) {
    const [x,y]=p(k.split(',').map(i=>Number(i)+.5));
    const g=c.createRadialGradient(x,y,0,x,y,radius);
    const v=n/peak;
    g.addColorStop(0,v>.7?'#ffac4ac2':v>.3?'#e3f563a8':'#43d9ca99');
    g.addColorStop(1,'#58e2a200');
    c.fillStyle=g;c.fillRect(x-radius,y-radius,radius*2,radius*2);
  }
  for(const xy of points) dot(c,p(xy),3,'#f5ffc5','#203839');
  return rows.filter(r=>r[field]).map(r=>({row:r,xy:p(r[field])}));
}
export function trend(canvas,series,keys,unit) {
  const view=surface(canvas);if(!view)return;
  const {c,w,h}=view;
  const x=i=>52+(w-98)*(series.length===1?.5:i/(series.length-1));
  const value=(s,k)=>unit==='%'?s[k].pct:s.metrics[k].p50;
  const values=series.flatMap(s=>keys.map(k=>value(s,k))).filter(Number.isFinite);
  let min=0,max=100;
  if(unit!=='%'){
    min=values.reduce((a,v)=>Math.min(a,v),0);
    max=values.reduce((a,v)=>Math.max(a,v),0);
    if(max===min)max++;
    const multiple=unit==='km/h'?20:max-min>5?1:.5;
    min=Math.floor(min/multiple)*multiple;max=Math.ceil(max/multiple)*multiple;
  }
  const y=n=>15+(h-48)*(max-n)/(max-min);
  c.font='11px '+face();
  for(let i=0;i<5;i++) {
    const n=min+(max-min)*i/4;
    line(c,[[47,y(n)],[w-23,y(n)]],'#314042');c.fillStyle='#a3b3b6';
    c.fillText(String(+n.toFixed(2))+(unit==='%'?'%':''),22,y(n));
  }
  series.forEach((s,i)=>{
    if(i%Math.max(1,Math.ceil(85*series.length/(w-80)))===0)c.fillText(s.date||'—',x(i),h-12);
  });
  keys.forEach((field,j)=>{
    const color=j?cyan:green;
    let prev;
    series.forEach((s,i)=>{
      const n=value(s,field);
      if(!Number.isFinite(n)){prev=null;return;}
      const point=[x(i),y(n)];
      if(prev)line(c,[prev,point],color,2);
      dot(c,point,4.5,color);prev=point;
    });
  });
}

// All positions are already in the opening hitter's coordinates. A dashed
// segment joins sightings of the same player's feet at consecutive contacts.
// No inferred travel through an occlusion. A second bounce uses a hollow ring.
export function exchangeCourt(canvas,s,incoming=false){
  const view=surface(canvas);if(!view)return;
  const {c,w,h}=view;
  const feet=[s.feet,s.readyAtReply,s.followFeet];
  const steps=(s.footwork||[]).filter(m=>m.xy);
  const prior=incoming?[s.waiting,...s.incomingSteps||[]].filter(Boolean):[];
  const locations=[...feet,s.replyFeet,s.bounce,s.replyBounce,s.secondBounce,...steps.map(m=>m.xy),
    ...prior,incoming&&s.incomingBounce].filter(Boolean);
  const scope=(i,min)=>Math.max(min,...locations.map(xy=>Math.abs(xy[i])+.85));
  const p=projection(w,h,0,0,true,scope(1,15),scope(0,6.45));
  surfaceLines(c,p,false);
  for(const xy of prior){
    const [x,y]=p(xy);
    c.strokeStyle=cyan;c.lineWidth=1.5;c.strokeRect(x-4,y-4,8,8);
  }
  if(incoming&&s.incomingBounce){
    const q=p(s.incomingBounce);
    dot(c,q,6,'#0c2527','#fff');
    dot(c,q,2,'#fff');
  }
  for(let i=1;i<3;i++)if(feet[i-1]&&feet[i]&&!(i===1&&steps.some(m=>m.player===s.player))){
    c.setLineDash([4,3]);line(c,[p(feet[i-1]),p(feet[i])],cyan,1.6);c.setLineDash([]);
  }
  for(const m of steps){
    const [x,y]=p(m.xy);
    c.fillStyle=m.sameTeam?cyan:'#ffbf8e';c.fillRect(x-3,y-3,6,6);
    c.strokeStyle='#0a1820';c.lineWidth=1;c.strokeRect(x-3,y-3,6,6);
  }
  if(s.secondBounce)dot(c,p(s.secondBounce),5,'#0c2527',violet);
  for(const [i,a] of [...feet,s.replyFeet].entries()){
    if(!a)continue;
    const centre=p(a);
    dot(c,centre,8,i===3?'#ffbf8e':cyan);
    c.fillStyle='#0a1820';c.font='bold 11px '+face();c.fillText(String(i===3?2:i+1),centre[0],centre[1]+.5);
  }
  for(const [i,a] of [s.bounce,s.replyBounce].entries())if(a){
    const q=p(a);
    dot(c,q,4,green);
    c.font='bold 11px '+face();c.lineWidth=3;c.strokeStyle='#163134';c.fillStyle=green;
    c.strokeText(String(i+1),q[0]+8,q[1]-7);c.fillText(String(i+1),q[0]+8,q[1]-7);
  }
}
