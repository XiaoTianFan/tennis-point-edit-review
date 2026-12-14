import {el,row,box,button,small,select,stamp} from './coach-ui.js';

// Apply the same time palette as the CLI, with some of the paused source
// showing underneath. Each packed pair is [index into samples, strength].
function paint(data,faint){
  const {width,height,samples,gap,colours,thresholds,bytes}=data;
  const canvas=el('canvas');
  canvas.width=width;canvas.height=height;
  const c=canvas.getContext('2d'),image=c.createImageData(width,height);
  const start=samples[gap].t,stop=samples.at(-gap-1).t;
  const lut=samples.map(({t})=>{
    const u=Math.min(2,Math.max(0,2*(t-start)/Math.max(1e-9,stop-start)));
    const i=u>1?1:0;
    return colours[i].map((a,k)=>a+(u-i)*(colours[i+1][k]-a));
  });
  const min=thresholds[+faint];
  for(let i=0;i<width*height;i++){
    const peak=bytes[2*i+1];
    if(peak<min)continue;
    const rgb=lut[bytes[2*i]];
    image.data[i*4]=rgb[0];image.data[i*4+1]=rgb[1];image.data[i*4+2]=rgb[2];
    image.data[i*4+3]=255*Math.min(1,.36+(peak-min)/52);
  }
  c.putImageData(image,0,0);
  return canvas;
}

function pick(data,faint,u,v){
  const {bytes,width:w,height:h,radius,penalty,thresholds,samples}=data;
  const x=Math.floor(u*w),y=Math.floor(v*h);
  const votes=new Map();
  let mass=0;
  for(let j=Math.max(0,y-radius);j<=Math.min(h-1,y+radius);j++){
    for(let i=Math.max(0,x-radius);i<=Math.min(w-1,x+radius);i++){
      const d=(x-i)**2+(y-j)**2,k=2*(w*j+i),signal=bytes[k+1];
      if(d>radius**2||signal<thresholds[+faint])continue;
      const value=signal/(1+penalty*d),time=bytes[k];
      votes.set(time,(votes.get(time)||0)+value);
      mass+=value;
    }
  }
  // A moving shoe can be brighter than the trail. Seek the weighted
  // median of the observed times and keep the evidence to the reviewer.
  let tally=0;
  for(const [time,weight] of [...votes].sort((a,b)=>a[0]-b[0])){
    tally+=weight;
    if(tally>=mass/2)return samples[time];
  }
}


// A seek helper, local to the open form. A click cannot write a mark.
// Keep one map for revisiting a trail, discard it if the draft changes.
export function motionMap(ctx,{item,view,step,asset,overlay,now,video,seek,tick,magnify,following}){
  const {l,project}=ctx;
  let request=0,show=false,loading=false,anchor=null,cached=null,layer=null,check=null;
  const tip=small(''),range=row(),bar=box('c-streak');
  tip.setAttribute('role','status');
  const faint=el('input');faint.type='checkbox';
  const low=el('label','c-faint',faint,l('Faint','微弱变化'));
  faint.onchange=()=>{if(show){layer=paint(cached,faint.checked);tick();}};
  const open=l('Motion map','运动图');
  const toggle=button(open,()=>show||loading?reset():ctx.run(load));
  const span=select(l('Motion interval','运动图时段'),[
    ['.7',l('0.7 s here','当前 0.7 秒')],['1.5',l('1.5 s here','当前 1.5 秒')],['shot',l('From contact','自触拍起')]
  ],'.7',()=>reset());
  bar.append(row(toggle,span,low),range,tip);

  function reset(drop=false,repaint=true){
    request++;show=loading=false;anchor=check=null;layer=null;
    if(drop)cached=null;
    tip.textContent='';
    display();if(repaint)tick();
  }
  function display(){
    toggle.textContent=loading?l('Dismiss','收起'):show?l('Back to video','返回视频'):open;
    toggle.classList.toggle('primary',show);
    low.hidden=range.hidden=!show;span.hidden=show||loading;
  }
  function interval(){
    const clip=project.clips.find(c=>c.assetId===asset.id&&c.pointId===item.pointId&&c.kind!=='hold'&&
      c.inFrame*step<=item.t+1e-7&&item.t<c.outFrame*step);
    if(!clip)throw Error(l('Check the point clip at contact.','请核对触拍所在的剪辑片段。'));
    const lo=Math.max(clip.inFrame*step,view.start),hi=Math.min(clip.outFrame*step,view.stop);
    const whole=span.value==='shot';
    const from=whole?item.t:now();
    const start=Math.max(lo,from-(whole ? .14 : +span.value/2));
    const stop=Math.min(hi,whole?Math.min(start+3,from+2.86,(following()?.t??Infinity)+.14):from+span.value/2);
    if(!(start<stop&&lo<=from+1e-7&&from<hi))
      throw Error(l('Choose a time in this clip.','请选同一片段内的时间。'));
    return {viewId:item.viewId,pointId:item.pointId,start,stop};
  }
  const instruction=l('All motion · click a trail to seek only.','显示所有运动，点击轨迹只定位。');
  async function load(){
    video.pause();
    const draft=interval(),id=++request,key=JSON.stringify(draft);
    loading=true;anchor=now();display();
    tip.textContent=l('Reading original…','正在读取原片…');
    try{
      if(cached?.key!==key){
        const response=await ctx.api('/api/coach/streak',{draft,revision:project.revision,coachRevision:ctx.data.revision});
        if(!bar.isConnected||id!==request)return;
        const {map,...data}=response;
        cached={...data,key,bytes:Uint8Array.from(atob(map),c=>c.charCodeAt(0))};
      }
      if(!bar.isConnected||id!==request)return;
      const {samples,gap}=cached;
      layer=paint(cached,faint.checked);
      range.replaceChildren(small(stamp(samples[gap].t)),box('grow c-spectrum'),small(stamp(samples.at(-gap-1).t)));
      show=true;check=null;tip.textContent=instruction;
    }finally{
      if(request===id){
        loading=false;
        if(!show)tip.textContent='';
        display();tick();
      }
    }
  }

  function draw(c,t){
    if((loading||show||check)&&(!video.paused||t!==anchor)){
      reset(false,false);return false;
    }
    if(check)magnify(check);
    if(!show)return false;
    const w=overlay.clientWidth,h=overlay.clientHeight;
    c.save();
    c.clearRect(0,0,w,h);
    c.fillStyle='rgba(17,21,23,.83)';c.fillRect(0,0,w,h);
    c.drawImage(layer,0,0,w,h);c.restore();
    return true;
  }
  function click(e){
    if(loading||(e.detail>1&&check))return true;
    if(!show){
      if(check)reset();
      return false;
    }
    const r=overlay.getBoundingClientRect();
    const u=(e.clientX-r.left)/r.width,v=(e.clientY-r.top)/r.height;
    const found=pick(cached,faint.checked,u,v);
    if(!found){
      tip.textContent=l('No change here. Try a brighter spot.','此处无明显变化，请点亮处。');return true;
    }
    // Source PTS can fall between or share proxy frames after resampling.
    // Seek the nearest presentation on the editor grid and inspect again.
    const nearest=Math.round(found.t/step)*step;
    const t=nearest>=cached.start&&nearest<cached.stop?nearest:found.t;
    show=false;display();anchor=t;check=[u*asset.width,v*asset.height];
    tip.textContent=l('Source ','原片 ')+stamp(found.t)+l(' · verify on video before marking.',' · 请先核对视频，再点击标记。');
    seek(t);return true;
  }
  display();
  return {bar,draw,click,reset};
}
