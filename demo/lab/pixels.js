import { Input, MP4, BufferSource, VideoSampleSink } from './media.mjs';
import { rate } from './model.js';

export async function verified(media) {
  const {file,sha256}=media;
  const res=await fetch(file);
  if(!res.ok)throw Error('Could not open the study video.');
  const bytes=await res.arrayBuffer();
  const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
  if(hash!==sha256)throw Error('Review file changed. Reload the project.');
  const input=new Input({source:new BufferSource(bytes),formats:[MP4]});
  const track=await input.getPrimaryVideoTrack();
  if(!track||!await track.canDecode())throw Error('Enable video decoding or use a recent Chrome or Edge.');
  const sink=new VideoSampleSink(track);
  const fps=rate(media);
  async function* frames(ids){
    let pos=0;
    const times=ids.map(n=>(n+.1)/fps);
    for await (const sample of sink.samplesAtTimestamps(times)){
      const index=ids[pos++];
      if(!sample||Math.abs(sample.timestamp-index/fps)>.0001||sample.displayWidth!==media.width||
        sample.displayHeight!==media.height){
        sample?.close();
        throw Error('Video and score grid do not match. Reopen the study.');
      }
      yield {sample,index};
    }
    if(pos!==ids.length)throw Error('Truncated frame sequence.');
  }
  return {input,track,sink,frames,media,bytes};
}
