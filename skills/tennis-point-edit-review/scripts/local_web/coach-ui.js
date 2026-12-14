// Build all user-provided names, IDs and notes as text, including imported profiles.
export function el(tag, cls='', ...children) {
  const n=document.createElement(tag);
  if(cls) n.className=cls;
  n.append(...children.filter(x=>x!==null&&x!==undefined));
  return n;
}
export const box=(cls,...kids)=>el('div',cls,...kids);
export const row=(...kids)=>box('c-row',...kids);
export const line=(...kids)=>el('p','muted',...kids);
export const small=x=>el('small','',x);
export const heading=x=>el('h3','',x);
export function button(label,fn,cls='',hint='') {
  const n=el('button',cls,label);
  n.type='button';n.onclick=fn;
  if(hint) {n.title=hint;n.setAttribute('aria-label',hint);}
  return n;
}
export function select(label,options,value,fn) {
  const n=el('select');
  n.setAttribute('aria-label',label);
  for(const [k,title] of options) n.add(new Option(title,k));
  n.value=value??'';
  n.onchange=()=>fn(n.value);
  return n;
}
export function tabs(list,value,fn) {
  return box('c-tabs',...list.map(([k,title])=>{
    const b=button(title,()=>fn(k));
    b.setAttribute('aria-pressed',String(k===value));return b;
  }));
}
export function table(labels,rows) {
  const header=el('thead','',el('tr','',...labels.map(s=>el('th','',s))));
  const body=el('tbody');
  for(const {values,action,active,id,wrap} of rows) {
    const tr=el('tr',active?'active':'',...values.map((s,i)=>el('td',i===wrap?'wrap':'',s??'—')));
    if(action) {tr.onclick=action;tr.dataset.link=id;tr.tabIndex=0;
      tr.onkeydown=e=>{if(e.key==='Enter') action();};}
    body.append(tr);
  }
  return box('c-table',el('table','',header,body));
}
export function list(items) {
  return el('dl','',...items.map(([k,v])=>box('',el('dt','',k),el('dd','',v??'—'))));
}
export {stamp,ratio,measure,position,strings} from './coach-labels.mjs';
import {brief,csv,pointCsv,stepCsv} from './coach-brief.mjs';
export function downloadReport(ctx,result,options,format,lessons=false){
  const html=format==='html';
  const settings={...options,lessons,playerName:ctx.playerName(options.player),
    doubles:ctx.players.length===4,edited:ctx.readOnly,language:ctx.l('en','zh')};
  const render={html:brief,points:pointCsv,steps:stepCsv,csv}[format];
  const file=new Blob([render(result,settings)],{type:'text/'+(html?'html':'csv')+';charset=utf-8'});
  const a=document.createElement('a');
  a.href=URL.createObjectURL(file);
  a.download='Courtside-'+{html:'brief.html',points:'points.csv',steps:'steps.csv',csv:'shots.csv'}[format];
  document.body.append(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(a.href),30000);
}
