import { rate, layout } from './model.js';
import { storage } from './storage.js';
import { stills } from './frames.js';
import { labUI } from './lab.js';

const fragment=new URLSearchParams(location.hash.slice(1));
const jobs=new Map();
let worker,serial=0;
const pending=new Map();
function ask(request){
  if(!worker){
    worker=new Worker('./worker.js');
    worker.onmessage=e=>{
      const {id,...reply}=e.data, target=pending.get(id);
      if(!target)return;
      pending.delete(id);
      if(reply.error)target.reject(Error(reply.error));
      else target.resolve(reply);
    };
    worker.onerror=e=>{
      for(const task of pending.values())task.reject(Error(e.message||'Reload the editor.'));
      pending.clear();
      worker.terminate();worker=null;
    };
  }
  const id=++serial;
  return new Promise((resolve,reject)=>{
    pending.set(id,{resolve,reject});
    worker.postMessage({...request,id});
  });
}

async function read(file){
  const result=await fetch(file);
  if(!result.ok)throw Error('Could not load the study. Reload the page.');
  return result.json();
}

export async function connect(){
  const {projects,version}=await read('matches.json');
  const initial=projects.find(p=>p.id===fragment.get('project'))?.id??projects[0].id;
  const store=await storage(version);
  const active=new Map();
  const ui=labUI(projects,async()=>{
    await store.reset();
    for(const project of projects){
      const {project:p}=await read(project.file);
      sessionStorage.removeItem('courtside-selection:'+p.projectId);
      localStorage.removeItem('courtside-draft:'+p.projectId);
    }
    location.reload();
  },id=>active.get(id)('/api/project-file'));
  const requested=fragment.get('view');
  const where=requested==='edit'?null:{page:requested==='court'?'analysis':requested||'replay',
    section:requested==='court'?'court':undefined};
  // Prefetch in the background after playback and controls have priority.
  // Opening, replaying and switching untouched sessions need no interpreter.
  if(!navigator.connection?.saveData)setTimeout(()=>ask({url:'/warm'}).catch(()=>{}),3000);

  async function open(id){
    const item=projects.find(p=>p.id===id);
    if(!item)throw Error('Unknown match');
    const frames=stills(item);
    const {media}=item;
    const seed=await read(item.file);
    const current=async()=>{
      const saved=await store.read(id);
      // The editor stages input locally, including the current textarea.
      // Its mutable view must never become the base for undo or persistence.
      saved.state??=structuredClone(seed);
      return saved;
    };
    let revision,coachRevision;
    const note=state=>{
      revision=state.project.revision;
      coachRevision=state.coach.revision;
    };
    const first=await current();
    note(first.state);
    let local=Promise.resolve();
    async function perform(path,data=null){
      const address=new URL(path,location.origin),url=address.pathname;
      if(url==='/api/job')return jobs.get(id)?.job??{state:'idle'};
      const saved=await current(),{project,coach}=saved.state;
      if(url==='/api/project'){note(saved.state);return project;}
      if(url==='/api/export-settings'){
        return {directory:'Downloads',filename:'Courtside-'+id+'.mp4',
          audio:project.audio,width:Math.min(1280,media.width),height:Math.min(720,media.height)};
      }
      if(url==='/api/pick-directory')return {directory:'Downloads'};
      if(revision!==project.revision||coachRevision!==coach.revision)
        throw Error('This match was edited in another tab. Reload before continuing.');
      if(url==='/api/render'){
        if(data.revision!==project.revision||!data.userRequested)throw Error('Check the current revision before export.');
        if(jobs.get(id)?.job.state==='running')throw Error('An export is already running.');
        const {render}=await import('./export.js');
        const job=render(item,saved.state,data.options);
        const previous=jobs.get(id);
        if(previous?.url)URL.revokeObjectURL(previous.url);
        jobs.set(id,job);
        return job.job;
      }
      if(!data&&url==='/api/coach'&&!saved.db)return coach;
      const result=await ui.during(url,()=>ask({url,data,state:saved.state,db:saved.db,media}));
      if(result.state||result.db){
        await store.write(id,saved.rev,result.state,result.db);
        if(result.state)note(result.state);
      }
      return result.result;
    }
    function api(...args){
      // Keep requests for this project in order, including parallel form checks.
      const result=local.then(()=>perform(...args));
      local=result.catch(()=>{});
      return result;
    }
    function url(path,role){
      if(path.startsWith('/media/'))return media.file;
      if(path==='/api/export')return jobs.get(id)?.url||'';
      if(path.startsWith('/api/frame?')){
        const frame=Number(new URL(path,location.origin).searchParams.get('frame'));
        return frames.get(frame,role==='thumbnail');
      }
      throw Error('Unknown study resource');
    }
    const project=first.state.project;
    const frame=Math.round((item.first??0)*rate(project));
    const clip=layout(project,'full').find(c=>frame>=c.inFrame&&frame<c.outFrame);
    active.set(id,api);
    return {id,project,api,url,release:()=>{if(active.get(id)===api)active.delete(id);frames.dispose();},
      start:clip?{clipId:clip.id,frame:frame-clip.inFrame+clip.startFrame}:null};
  }

  function select(id){
    const hash=new URLSearchParams(location.hash.slice(1));
    hash.set('project',id);
    history.replaceState(null,'','#'+hash);
    ui.select(id);
  }
  return {projects,where,initial,open,select,accessory:ui.accessory};
}
