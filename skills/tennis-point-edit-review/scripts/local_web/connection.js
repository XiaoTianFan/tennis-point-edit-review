// One immutable set of request builders per open project. A slow response
// or a second tab can never redirect a write to a different project.
const fragment = new URLSearchParams(location.hash.slice(1));
const key = 'courtside:' + location.port;
const token = fragment.get('token') || sessionStorage.getItem(key) || '';
if (token) sessionStorage.setItem(key, token);

const withQuery = (path, params) => path + (path.includes('?') ? '&' : '?') + new URLSearchParams(params);
async function request(path, data) {
  const r = await fetch(path, {
    headers: {'X-Session-Token':token, ...(data?{'Content-Type':'application/json'}:{})},
    ...(data?{method:'POST',body:JSON.stringify(data)}:{})
  });
  if(r.ok && r.headers?.get?.('X-Match-SHA256')){
    const file=await r.blob();
    const digest=await crypto.subtle.digest('SHA-256',await file.arrayBuffer());
    const hex=Array.from(new Uint8Array(digest),b=>b.toString(16).padStart(2,'0')).join('');
    if(hex!==r.headers.get('X-Match-SHA256'))throw Error('Match download changed');
    return {file,checks:Number(r.headers.get('X-Match-Checks'))};
  }
  const value = await r.json();
  if (!r.ok) throw Error(value.error || 'Request failed');
  return value;
}

export async function connect(){
  const projects = await request('/api/projects');
  const many = projects.length > 1;
  const initial = projects.find(p=>p.id===fragment.get('project'))?.id ?? projects[0].id;
  async function open(id) {
    if (!projects.some(p=>p.id===id)) throw Error('Select one open project');
    const path = route => many ? withQuery(route,{project:id}) : route;
    const url = route => withQuery(path(route),{token});
    const api = (route,data) => request(path(route),data);
    const project = await api('/api/project');
    return {id, project, url, api};
  }
  function select(id) {
    if (!many) return;
    const hash = new URLSearchParams(location.hash.slice(1));
    hash.set('project',id);
    history.replaceState(null,'','#'+hash);
  }
  return {projects, initial, open, select};
}
