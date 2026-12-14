import {$,el} from './model.js';
import {getLocale,messages} from './i18n.js';

Object.assign(messages,{
  title:['Courtside · Review','Courtside · 复盘'],
  projectStatus:['{count} points · revision {revision} · in this browser','{count} 分 · 版本 {revision} · 此浏览器'],
  handoff:['Review JSON','复核 JSON'],
  handoffTitle:['Review for your agent','供助手参考的复核'],
  handoffText:['Continue “{title}” using the review below (revision {revision}). I am at {point}, {mode} frame {frame}. Reconcile the answers and cuts against the project.','基于下方的复核继续“{title}”（版本 {revision}）。当前在 {point}，{mode}第 {frame} 帧。请对照工程整合答案和剪辑。'],
  handoffInfo:['Copy the review or download it for your agent. Changes stay in this browser.','复制复核或下载后交给助手。修改只保存在此浏览器。'],
  exportSettings:['Export with shot analysis','导出带逐拍分析的影片'],
  bitrateQuality:['Auto · size and frame rate','自动 · 根据分辨率和帧率'],
  decodedFrame:['Review frame {frame}','复盘第 {frame} 帧'],
  decodedImage:['Decoded review frame','已解码复盘帧'],
  labSources:['Sources','片源'],
  labBackup:['Save project JSON','下载工程 JSON'],
  labExport:['Includes the shot sequence, source credit and visible observations up to each frame.','画面包含拍序、片源和当时已见的观察。'],
  labDisclaimer:['Local to this browser','仅存于此浏览器'],
  labReset:['Reset both studies','还原演示工程']
});

const l=(a,b)=>getLocale()==='zh'?b:a;

export function labUI(projects,reset,backup){
  const credits=el('dialog',null,{id:'sources','aria-labelledby':'study-title'});
  document.body.append(credits);
  let current;
  const copy=()=>{
    const link=el('button',l(...messages.labBackup),{class:'lab-backup','data-i18n':'labBackup'});
    link.onclick=async()=>{
      const match=current;
      link.disabled=true;
      try{
        const data=await backup(match);
        const a=el('a',null,{download:'Courtside-'+match+'.json'});
        a.href=URL.createObjectURL(new Blob([data],{type:'application/json'}));
        a.click();
        setTimeout(()=>URL.revokeObjectURL(a.href),30000);
      }catch(e){
        if(getLocale()==='zh'&&/reconcile the changed edit/.test(e.message))alert('请在教练页面核对更改并更新分析，再保存副本。');
        else alert(e.message);
      }finally{link.disabled=false;}
    };
    return link;
  };
  $('download-review').after(copy());
  function open(){
    const close=el('button',l('Close','关闭'));
    close.onclick=()=>credits.close();
    const header=el('div',null,{class:'section-bar'});
    header.append(el('h2',l('Study sources','影片与数据来源'),{id:'study-title'}),close);
    const body=el('div',null,{class:'lab-credits'});
    for(const p of projects){
      const h=el('h3',p.title);
      if(p.id===current){
        h.className='lab-active';
        h.append(copy());
      }
      const info=el('p');
      for(const part of p.credit.split(/(https:\/\/\S+)/g)){
        if(part.startsWith('https://')){
          const url=new URL(part);
          info.append(el('a',url.host.replace(/^www\./,''),{href:url.href,rel:'noopener noreferrer',target:'_blank'}));
        } else info.append(part);
      }
      body.append(h,info);
    }
    const wipe=el('button',l('Reset studies','还原演示'));
    wipe.onclick=async()=>{
      if(!confirm(l('Clear all edits, training cards and history from this browser for these studies?',
        '要清除这些演示工程在此浏览器中的全部编辑、训练卡和历史记录吗？')))return;
      try{await reset();}catch(e){alert(e.message);}
    };
    const actions=el('div',null,{class:'dialog-actions'});
    actions.append(el('a',l('Software credits','软件许可'),{href:'/notices.txt',target:'_blank',rel:'noopener'}),
      el('a','MPL-2.0',{href:'/MPL-2.0.txt',target:'_blank',rel:'noopener'}),el('span','',{class:'spacer'}),wipe);
    body.append(el('p',l('Private review. Edits and history stay in this browser. Playback and search use review copies. Camera readings and their uncertainty refer to the original charted sources.',
      '仅供私人复盘。编辑和历史只存于此浏览器。播放及查找使用复盘副本，已标定的测量值与误差以原始录像为准。')));
    body.append(el('small',l('Project JSON contains saved edits, profiles and notes. To reopen it locally, use the original MP4.',
      '工程 JSON 包含已保存的编辑、球员档案及笔记。本地恢复需要原始 MP4。')));
    credits.replaceChildren(header,body,actions);
    credits.showModal();
  }
  const make=()=>{
    const link=el('button',l('Sources','片源'),{class:'lab-source','data-i18n':'labSources'});
    link.onclick=open;
    return link;
  };
  $('project-status').before(make());
  $('export-directory').value='Downloads';
  $('export-size').value='1280x720';
  for(const id of ['export-size','export-fps']){
    for(const opt of Array.from($(id).options))
      if(['2560x1440','3840x2160','120','240'].includes(opt.value))opt.remove();
  }
  $('export-width').max='1920';$('export-height').max='1080';
  $('export-filename').closest('label').after(el('div',l(...messages.labExport),
    {class:'export-destination lab-hint','data-i18n':'labExport'}));
  function select(id){
    current=id;
    const item=projects.find(p=>p.id===id);
    $('export-size').value=item.media.height<720?'project':'1280x720';
  }
  async function during(route,fn){
    let note;
    const wait=setTimeout(()=>{
      const parent=document.querySelector('dialog[open]')??document.body;
      note=el('div',/\/(motion|paint|transfer|trace|streak)$/.test(route)?
        l('Checking review copy…','核对复盘副本…'):l('Processing in this browser…','正在浏览器内处理…'),
        {class:'lab-progress',role:'status'});
      parent.append(note);
    },800);
    try{return await fn();}finally{clearTimeout(wait);note?.remove();}
  }
  return {select,during,accessory:make};
}
