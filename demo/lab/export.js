// Annotated private study exports. Draw the same court and observations as Replay.
// No remote renderer. The normal editor still uses the original media and FFmpeg.
import {AudioBufferSource,BufferTarget,CanvasSource,Mp4OutputFormat,Output,canEncodeAudio,canEncodeVideo} from './media.mjs';
import {exportSummary,rate} from './model.js';
import {drawCourt,drawOverlay} from './coach-plots.js';
import {stamp,strings} from './coach-labels.mjs';
import {getLocale} from './i18n.js';
import {verified} from './pixels.js';

const ink='#e5e9e8',accent='#d7ef64',muted='#a5b2b5',cyan='#7de0ed',card='#191e21',bg='#101416';
const font='Bahnschrift, "Aptos Narrow", "Segoe UI", "Microsoft YaHei UI", sans-serif';

// A fixed logical surface avoids layout reads and display-dependent sizing.
function layer(w,h){
  const use=document.createElement('canvas');
  Object.defineProperties(use,{clientWidth:{value:w},clientHeight:{value:h}});
  return use;
}

function painter(canvas,item,{project,coach}){
  const {name,l}=strings(getLocale());
  const c=canvas.getContext('2d',{alpha:false});
  const {record,derived}=coach,a=project.assets[0],fps=rate(project);
  const players=record.lineup||project.players.map(({id,name})=>({id,team:id,name}));
  const primaryTeam=project.players[0].id;
  const byId=new Map(players.map(p=>[p.id,p]));
  const player=id=>record.profiles[id]?.name||byId.get(id)?.name||id;
  const color=id=>byId.get(id)?.team===primaryTeam?cyan:'#f8bc99';
  const number=new Map([...new Set(project.clips.map(q=>q.pointId))].map((p,i)=>[p,i+1]));
  const events=new Map();
  const allowed=new Set(coach.current?.rows.map(s=>s.id));
  const frame=t=>Math.floor(t*fps+1e-7);
  for(const shot of record.shots.filter(s=>allowed.has(s.id)).sort((a,b)=>a.t-b.t)){
    if(!events.has(shot.pointId))events.set(shot.pointId,[]);
    events.get(shot.pointId).push(shot);
  }
  const leftW=1440,leftH=810;
  const scale=Math.min(leftW/a.width,leftH/a.height),w=a.width*scale,h=a.height*scale;
  const x=(leftW-w)/2,y=80+(leftH-h)/2;
  const map=layer(410,635),overlay=layer(Math.round(w),Math.round(h));
  const fill=(x,y,w,h,b)=>{c.fillStyle=b;c.fillRect(x,y,w,h);};
  function text(title,x,y,size,color=ink,width=470,bold=false){
    c.font=(bold?'600 ':'400 ')+size+'px '+font;
    c.fillStyle=color;c.fillText(String(title),x,y,width);
  }
  const leading=t=>t===0?'00':String(t).padStart(2,'0');
  return (sample,clip,n)=>{
    const t=n/fps;
    c.setTransform(1,0,0,1,0,0);fill(0,0,canvas.width,canvas.height,bg);
    const s=Math.min(canvas.width/1920,canvas.height/1080);
    c.setTransform(s,0,0,s,(canvas.width-1920*s)/2,(canvas.height-1080*s)/2);
    const shots=(events.get(clip.pointId)||[]).filter(q=>frame(q.t)>=clip.inFrame&&frame(q.t)<=n);
    const shot=shots.at(-1),row=derived[shot?.id],v=record.views.find(v=>v.start<=t&&t<v.stop);
    const current=shot&&shot.viewId===v?.id&&t<=shot.t+3;
    const bounced=current&&shot.bounce&&frame(shot.bounce[0])<=n;
    const clock=v?.referenceStart!=null?v.referenceStart+t-v.start:t;
    const before=q=>frame(q.t)<=n;
    c.textBaseline='middle';
    fill(0,0,1920,78,card);
    text('COURTSIDE',24,40,35,ink,210,true);text('/ '+l('STUDY','复盘'),238,40,32,accent,190);
    text(project.players.map(q=>q.name||q.id).join('   /   '),455,40,29,ink,700);
    text(l('POINT ','分 ')+leading(number.get(clip.pointId)),1240,40,29,accent,205,true);
    text(stamp(clock),1480,40,28,muted,185);
    text(l('CONTACT ','触拍 ')+(shots.length?leading(shots.length):'—'),1690,40,26,ink,208,true);
    sample.draw(c,x,y,w,h);
    if(current){
      // Limit the guide to samples available by the current presentation frame.
      const seen=q=>q?.filter(k=>frame(k[0])<=n);
      const partial={...shot,track:seen(shot.track),afterBounce:seen(shot.afterBounce)};
      drawOverlay(overlay,a,partial,t,null,null,true,null,null,null,1/fps,v.keyframes||v.moving);
      c.drawImage(overlay,x,y,w,h);
    }
    fill(1450,80,470,1000,card);
    text(l('COURT','球场'),1480,128,24,muted,220,true);
    text(l('GROUND','俯视'),1740,128,23,ink,153);
    // A full fitted path and its landing are only available after the bounce.
    const present=current?{...row,secondBounce:frame(row?.secondTime)<=n?row.secondBounce:null,
      footwork:row?.footwork?.filter(before),bounce:bounced?row?.bounce:null,flight:bounced?row?.flight:null,rise:null}:null;
    const pair=current?{players,hitter:shot.player,primaryTeam,singles:!record.lineup}:null;
    if(pair?.singles){
      const other=players.find(q=>q.id!==shot.player).id;
      present.positions={[shot.player]:row.feet,[other]:row.opponent};
    }
    drawCourt(map,present,t,{},true,v?.supports==='singles'?5.029:6.399,null,null,pair,1/fps);
    c.drawImage(map,1480,151,410,635);
    for(const [i,p] of project.players.entries()){
      const left=1478+208*i;
      fill(left,821,15,15,i?'#f8bc99':cyan);text(p.name||p.id,left+24,829,22,ink,176);
    }
    fill(1478,882,409,2,'#374246');
    const label=current&&bounced&&row?.bounce?row.bounce.map(q=>q.toFixed(1)).join(', ')+' m':'—';
    const margin=bounced&&row?.flight?.path?row.flight.clearance.toFixed(2)+' m':'—';
    text(l('Landing · x,y','落点 · x,y'),1480,935,24,muted,184);text(label,1672,935,26,ink,215,true);
    text(l('Net margin ≈','过网余量 ≈'),1480,1005,24,muted,184);text(margin,1672,1005,26,ink,215,true);
    fill(0,900,1440,180,card);
    if(current){
      text(player(shot.player),27,948,35,color(shot.player),365,true);
      text(name(shot.stroke),430,948,32,ink,320,true);
      const move=shot.responseMove;
      if(move){
        const action=before(move)?[move.action,move.toward]:[];
        const state=[move.direction||move.state,...action].filter((k,i,a)=>k&&i===a.indexOf(k)).map(name);
        text(player(move.player),974,985,22,color(move.player),435,true);
        text(state.join(' · '),974,1014,24,ink,435);
      }
      const motion=[shot.balance,shot.spacing].filter(k=>k&&k!=='unknown').map(name);
      text(motion.join('   ·   '),990,948,28,cyan,415);
      // Elapsed contact count is local to the retained part of this point.
      const band=shots.slice(-12);
      for(const [i,q] of band.entries()){
        const width=77,left=28+i*width;
        fill(left,985,width-5,8,color(q.player));
        text(name(q.stroke),left,1013,20,q===shot?ink:muted,width-10,q===shot);
      }
    }else{
      text(l('Between contacts','观察准备'),26,945,33,ink,1160,true);
    }
    text(item.credit.split(' · ')[0]+'   /   '+l('Private tactical study','私人战术复盘')+'   ·   '+
      l('Positions and net heights are estimates','站位与过网高度为估计值'),26,1055,22,muted,1384);
  };
}

function editedAudio(buffer,clips,fps,seconds) {
  const sampleRate=buffer.sampleRate, channels=buffer.numberOfChannels;
  const res=new AudioBuffer({length:Math.max(1,Math.round(seconds*sampleRate)),sampleRate,numberOfChannels:channels});
  for(let k=0;k<channels;k++){
    const output=res.getChannelData(k),source=buffer.getChannelData(k);
    let frames=0;
    for(const clip of clips){
      const t0=Math.round(frames*sampleRate/fps);
      frames+=clip.outFrame-clip.inFrame;
      const stop=Math.min(output.length,Math.round(frames*sampleRate/fps));
      const first=Math.round(clip.inFrame*sampleRate/fps);
      if(t0<stop)output.set(source.subarray(first,first+stop-t0),t0);
    }
  }
  return res;
}

export function render(item,state,options){
  const {project}=state, {media}=item;
  const chosen=new Set(options.clipIds);
  const clips=project.clips.filter(c=>options.scope!=='selected'||chosen.has(c.id));
  if(!clips.length)throw Error('Choose at least one point.');
  if(state.coach.stale)throw Error('Open Coach and check the changed cuts before exporting annotations.');
  const {width,height,seconds,frames}=exportSummary(project,options);
  const fps=rate(project),outRate=rate(options);
  if(width%2||height%2||width<320||height<180||width>1920||height>1080||
      !(outRate>=1&&outRate<=60))throw Error('Use even dimensions from 320×180 to 1920×1080 at up to 60 fps.');
  if(!window.VideoEncoder||!window.VideoDecoder)throw Error('Video export requires WebCodecs. Try recent Chrome or Edge.');
  const job={state:'running',stage:'compositing',progressPercent:0,revision:project.revision,
    settings:{...options,filename:options.filename.replace(/\.mp4$/i,'')+'.mp4'}};
  const task={job};
  async function encode(){
    const canvas=document.createElement('canvas');canvas.width=width;canvas.height=height;
    const draw=painter(canvas,item,state);
    const bitrate=options.bitrate==='quality'?Math.round(Math.min(16e6,width*height*Math.max(30,outRate)*.146)):Number(options.bitrate);
    if(!await canEncodeVideo('avc',{width,height,bitrate,frameRate:outRate}))throw Error('H.264 unavailable at this size. Try 720p or 30 fps.');
    const output=new Output({format:new Mp4OutputFormat({fastStart:'in-memory'}),target:new BufferTarget()});
    const video=new CanvasSource(canvas,{codec:'avc',bitrate,keyFrameInterval:1});
    output.addVideoTrack(video,{frameRate:outRate});
    output.setMetadataTags({title:project.title,artist:'Courtside',comment:item.credit,description:item.credit});
    const source=await verified(media);
    try{
      let audio,pcm;
      if(media.hasAudio){
        const config={numberOfChannels:project.audio.channels,sampleRate:project.audio.sampleRate,bitrate:128000};
        const codec='aac';
        if(!await canEncodeAudio(codec,config)){
          const {registerAacEncoder}=await import('./audio.mjs');
          registerAacEncoder();
        }
        if(!await canEncodeAudio(codec,config))throw Error('AAC unavailable at this sample rate.');
        const offline=new OfflineAudioContext(config.numberOfChannels,1,config.sampleRate);
        const sound=await offline.decodeAudioData(source.bytes.slice(0));
        pcm=editedAudio(sound,clips,fps,seconds);
        audio=new AudioBufferSource({codec,bitrate:config.bitrate});
        output.addAudioTrack(audio);
        job.audio=codec;
      }
      await output.start();
      job.stage='encoding';
      let seen=0,n=0;
      // Audio and video proceed concurrently. Encoders can back-pressure one another.
      const pictures=async()=>{
        for(const clip of clips){
          const span=clip.outFrame-clip.inFrame,limit=seen+span;
          const last=Math.min(frames,Math.round(limit*outRate/fps));
          const ids=[];
          for(let k=n;k<last;k++){
            const index=Math.floor((k+.5)*fps/outRate);
            ids.push(clip.inFrame+Math.max(0,Math.min(span-1,index-seen)));
          }
          seen=limit;
          if(!ids.length)continue;
          for await(const {sample,index} of source.frames(ids)){
            try{draw(sample,clip,index);}finally{sample.close();}
            await video.add(n/outRate,1/outRate);
            job.progressPercent=98*(++n)/frames;
          }
        }
        video.close();
      };
      await Promise.all([pictures(),audio?.add(pcm).then(()=>audio.close())]);
      if(n!==frames)throw Error('The render ended early.');
      job.stage='finalizing';
      await output.finalize();
      task.url=URL.createObjectURL(new Blob([output.target.buffer],{type:'video/mp4'}));
      Object.assign(job,{state:'complete',progressPercent:100});
    }catch(e){
      if(['pending','started'].includes(output.state))await output.cancel().catch(()=>{});
      throw e;
    }finally{source.input.dispose();}
  }
  encode().catch(e=>Object.assign(job,{state:'failed',error:e.message||String(e)}));
  return task;
}
