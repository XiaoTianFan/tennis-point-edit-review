// Browser equivalent of the local editor's paused-frame endpoint.
// The video itself stays visible while seeking. Without WebCodecs use that
// seek only and never label it a verified decode.
import {rate} from './model.js';
export function stills({thumbs,media}){
  let engine,disposed=false,latest=0;
  const fps=rate(media),urls=new Map();
  function dispose(){
    disposed=true;
    for(const v of urls.values())URL.revokeObjectURL(v);
    urls.clear();
    engine?.then(e=>e.input.dispose(),()=>{});
  }
  async function init(){
    const {Input,MP4,UrlSource,VideoSampleSink}=await import('./media.mjs');
    const source=new UrlSource(new URL(media.file,location.href),{maxCacheSize:12*2**20,
      getRetryDelay:attempt=>attempt<2?.3:null});
    const input=new Input({source,formats:[MP4]});
    const track=await input.getPrimaryVideoTrack();
    if(!track||!await track.canDecode()) {input.dispose();throw Error('Native seek');}
    return {input,sink:new VideoSampleSink(track)};
  }
  async function get(n,thumbnail){
    if(thumbnail&&thumbs[n])return thumbs[n];
    const id=thumbnail?'mini'+n:'full'+n;
    if(!thumbnail)latest=n;
    const usable=()=>!disposed&&(thumbnail||latest===n);
    if(urls.has(id))return urls.get(id);
    if(!window.VideoDecoder)return null;
    let sample;
    try{
      const {sink}=await(engine??=init());
      if(!usable())return null;
      sample=await sink.getSample((n+.1)/fps);
      if(!sample||!usable()||Math.abs(sample.timestamp-n/fps)>.0001)return null;
      const canvas=document.createElement('canvas');
      canvas.width=thumbnail?224:media.width;
      canvas.height=Math.round(media.height*canvas.width/media.width);
      sample.draw(canvas.getContext('2d'),0,0,canvas.width,canvas.height);
      const image=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',.95));
      if(!image||!usable())return null;
      if(urls.has(id))return urls.get(id);
      const ref=URL.createObjectURL(image);
      urls.set(id,ref);
      if(urls.size>48){
        const key=urls.keys().next().value;
        URL.revokeObjectURL(urls.get(key));urls.delete(key);
      }
      return ref;
    }catch{return null;}
    finally{sample?.close();}
  }
  return {get,dispose};
}
