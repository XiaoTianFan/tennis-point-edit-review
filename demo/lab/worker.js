// Numeric work and the local project's own transaction model stay off the UI thread.
// Serialised by the origin tab and again by the browser's shared IndexedDB version check.
const base = new URL('runtime/', self.location.href).href;
let engine, invoke, load, stage;

async function boot(){
  importScripts(base+'pyodide.js');
  const archive=fetch(base+'courtside.zip').then(r=>r.arrayBuffer());
  const py=await loadPyodide({indexURL:base, packageBaseUrl:base,fullStdLib:false});
  const install=async packages=>py.loadPackage(packages,{checkIntegrity:true, messageCallback:()=>{}});
  await install(['sqlite3','numpy']);
  py.unpackArchive(await archive,'zip',{extractDir:'/skill'});
  invoke=py.runPython('import sys\nsys.path.insert(0,"/skill/scripts")\nfrom bridge import transact\ntransact');
  load=install;
  return py;
}

function prime(py,state,db){
  const fs=py.FS;
  fs.mkdirTree('/review');
  for(const ext of ['', '-journal', '-wal', '-shm']){
    const file='/history.sqlite3'+ext;
    if(fs.analyzePath(file).exists)fs.unlink(file);
  }
  if(db)fs.writeFile('/history.sqlite3',db);
  const {history,roster,landmarks,current,projectRevision,...saved}=state.coach;
  fs.writeFile('/review/project.json',JSON.stringify(state.project));
  fs.writeFile('/review/coach.json',JSON.stringify(saved));
  // Undo and redo are already part of the editor project. Do not leak
  // disk backup files between sessions in the worker's transient filesystem.
  for(const key of ['history','coach-history']){
    const folder='/review/'+key;
    if(fs.analyzePath(folder).exists)
      for(const f of fs.readdir(folder))if(f.endsWith('.json'))fs.unlink(folder+'/'+f);
  }
}

const requiresVideo=route=>/\/(motion|transfer|paint|trace|streak)$/.test(route);
let source,wait,frames,draw;
self.requestGrid=ids=>{wait=JSON.parse(ids);};
async function attach(media){
  if(source?.media.sha256===media.sha256)return;
  const {verified}=await import('./pixels.js');
  const ready=await verified(media);
  source?.input.dispose();
  source=ready;
}

self.browserFrame=async(n,w,h)=>{
  if(wait){
    await frames?.return();
    frames=source.frames(wait);
    wait=null;
  }
  const {value:frame}=await frames.next();
  if(!frame||frame.index!==n)throw Error('Frame mismatch. Use the original file to check timing.');
  try {
    if(!draw||draw.canvas.width!==w||draw.canvas.height!==h){
      draw=new OffscreenCanvas(w,h).getContext('2d',{willReadFrequently:true,alpha:false});
    }
    frame.sample.draw(draw,0,0,w,h);
    return new Uint8Array(draw.getImageData(0,0,w,h).data.buffer);
  }finally{frame.sample.close();}
};

async function handle(msg){
  const {url,data,db,state,media}=msg;
  stage='loading';
  const py=await (engine??=boot());
  if(url==='/warm')return {result:true};
  prime(py,state,db);
  const measurement=requiresVideo(url);
  if(measurement&&typeof WebAssembly.Suspending!=='function')
    throw Error('This browser cannot pass video samples to the worker. Use a recent Chrome or Edge, or mark them by hand.');
  const advanced=url==='/api/coach'&&['save','reconcile'].includes(data?.action);
  const extras=[];
  if(advanced||url.endsWith('/trace'))extras.push('scipy');
  if(/\/(motion|transfer)$/.test(url))extras.push('opencv-python');
  stage='modules';
  await Promise.all([extras.length&&load(extras),measurement&&attach(media)]);
  const input=JSON.stringify({url,data,media});
  stage='processing';
  let response;
  try{
    response=JSON.parse(measurement?await invoke.callPromising(input):invoke(input));
  }finally{
    await frames?.return();
    wait=frames=null;
  }
  if(response.error)return response;
  const writes=url==='/api/coach'&&data?.action==='publish'||url==='/api/coach/practice'&&
    ['create','import','link','unlink'].includes(data?.action);
  if(writes)response.db=py.FS.readFile('/history.sqlite3');
  return response;
}
let queue=Promise.resolve();
self.onmessage=e=>{
  queue=queue.then(async()=>{
    const id=e.data.id;
    try {self.postMessage({id,...await handle(e.data)});}
    catch(error){
      if(stage==='loading')engine=null;
      const message=error?.message||String(error);
      self.postMessage({id,error:message.trim().split('\n').slice(-1)[0]||'Reopen the review to continue.'});
    }
  });
};
