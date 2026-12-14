import {box,row,line,el,small,button,select,heading,table} from './coach-ui.js';

// Practice plans live in the explicitly selected local library, outside edited matches.
export function practiceEntry(ctx,player) {
  if(ctx.readOnly)return null;
  const {l}=ctx,profile=ctx.data.current.profiles[player];
  return box('c-box c-practice-entry',box('',heading(l('On-court practice','实战训练')),
    line(!ctx.data.history?l('Choose a private library to run a two-action test.','选择私人历史库后可比较两种处理。'):
      !profile?l('Save a player ID to compare two tactics.','先保存球员 ID，再比较两种处理。'):
      l('Try one change. Track failed attempts, costs and points won.','试一处调整，记录执行、代价和最终得失。'))),
    ctx.data.history&&profile?button(l('Practice cards','训练卡'),()=>ctx.navigate('practice')):null);
}
const ratio=r=>r.d?r.n+'/'+r.d+' · '+(100*r.n/r.d).toFixed(1).replace(/\.0$/,'')+'%':'—';
const keyOf=c=>c.card.slice(0,8);
const details=(label,...nodes)=>el('details','c-box',el('summary','',label),...nodes);
function file(name,body,type){
  const anchor=el('a');
  anchor.download=name;
  anchor.href=URL.createObjectURL(new Blob([body],{type}));
  anchor.click();
  setTimeout(()=>URL.revokeObjectURL(anchor.href),30000);
}

export function practicePage(ctx,player) {
  const {root,l,api,run}=ctx;
  const profile=ctx.data.current.profiles[player];
  if(!ctx.data.history||!profile||ctx.readOnly)return;
  const labels={
    title:l('Test name','问题'),context:l('Practice conditions','练习情境'),trigger:l('Eligible before either action if…','两种行动开始前，什么情况算一次机会？'),
    A:l('A · Usual action','A · 常规处理'),B:l('B · One change','B · 单项调整'),
    benefit:l('Benefit to count','收益标准'),cost:l('Cost to count','代价标准'),
    expect:l('Prediction','预期'),rethink:l('When to reconsider','何时修订'),
    source:l('Prior example · kept off card','既有例子 · 不随卡导出'),slots:l('Planned feeds · even','计划次数 · 偶数')
  };
  const finishes={winner:l('Direct win','直接制胜'),replyMiss:l('Reply missed','对方失误'),
    ownMiss:l('Own miss','自己失误'),passed:l('Reply winner','对方制胜'),continued:l('Played on','继续相持'),'?':l('Unclear','不清楚')};
  const mark={yes:l('Yes','是'),no:l('No','否'),win:l('Won','得分'),loss:l('Lost','失分'),other:l('Other','其他'),'?':'?'};
  const difference={benefit:l('Benefit','收益'),cost:l('Cost','代价'),end:l('Point won','得分'),execution:l('As planned','按计划执行')};
  const title=s=>box('c-stack',row(button(l('← Players','← 球员'),()=>ctx.navigate('profiles'),'link'),
    small(profile.name+' · '+profile.id)),heading(s));
  const send=(action,params={})=>api('/api/coach/practice',{action,player,revision:ctx.data.revision,...params});
  function execute(fn){
    return run(async()=>{
      root.inert=true;
      try{await fn();}finally{root.inert=false;}
    });
  }
  function screen(...nodes){
    root.replaceChildren(box('c-stack c-practice',...nodes));
    root.closest('dialog').scrollTop=0;
  }
  async function list(){
    const {cards}=await send('list');
    screen(title(l('On-court practice','实战训练')),box('c-box c-stack',
      heading(l('One cue, two actions','一个线索，两种处理')),
      line(l('Set the trigger and trade-offs first. Each pair of feeds gets one A and one B in random order. Use one slot per point, including unclear attempts.',
        '先约定线索与代价。每两次喂球随机安排一次 A 和一次 B。每分只对应一个机会，模糊或错过的也保留。')),
      line(l('Download the offline card, log your practice, then bring the JSON results here. These records stay in your chosen library.',
        '下载离线卡，训练后把 JSON 记录导入这里。数据只保存在指定的本地历史库。')),
      row(button(l('New practice card','新建训练卡'),()=>form(),'primary'))),
      ...cards.map(c=>box('c-box c-practice-entry',
        box('',small(c.created.slice(0,10)+' · v'+c.version+' · '+keyOf(c)),heading(c.title),
          line(c.recorded+'/'+c.slots+l(' feeds recorded',' 次已记录'))),
        button(l('Open card','打开训练卡'),()=>execute(()=>get(c.card))))));
  }
  async function get(card){show(await send('show',{card}));}
  const cardsButton=()=>button(l('All practice cards','全部训练卡'),()=>execute(list),'link');
  function form(parent) {
    const draft=parent?{...parent.spec}:{slots:20},inputs={};
    const block=box('c-trial-form');
    function field(k,max){
      const control=el(k==='slots'||k==='title'?'input':'textarea');
      if(k==='slots'){control.type='number';control.min=2;control.max=200;control.step=2;}
      else control.maxLength=max;
      control.value=draft[k]??'';
      control.required=k!=='source';
      control.oninput=()=>ctx.changed();
      inputs[k]=control;block.append(el('label','',labels[k],control));
    }
    for(const [k,m] of Object.entries({title:80,slots:3,context:200,trigger:300,A:200,B:200,
      benefit:200,cost:200,expect:300,rethink:300,source:200}))field(k,m);
    function example(){
      const text={
        title:l('Return with more room','接发多留半步'),
        context:l('Same server, second serves to the ad side, play out the point.','同一发球者，二区二发，正常打完。'),
        trigger:l('A second serve is due on the ad side. Decide before the toss.','二区轮到接二发，在抛球前确定。'),
        A:l('Start at the usual return mark.','从平时的接发位置开始。'),
        B:l('Start half a step farther back.','往后退半步准备。'),
        benefit:l('Did the return land beyond the service line in court?','接发落在发球线后界内吗？'),
        cost:l('Could the server hit the next ball inside the baseline on balance?','对方是否能在底线内站稳打下一拍？'),
        expect:l('B creates more deep returns. An ace means no deep return. Leave a double fault unjudged for depth.','B 提高接深比例。被直接发穿算没接深，双误则深度未知。'),
        rethink:l('The server attacks more often from inside the baseline or aces increase.','对方更常进入底线内进攻或直接发穿。')
      };
      if(Object.keys(text).some(k=>inputs[k].value.trim())&&
          !confirm(l('Replace these fields with the return example?','使用接发示例替换现有内容？')))return;
      for(const [k,v] of Object.entries(text))inputs[k].value=v;
      ctx.changed();
    }
    const create=()=>execute(async()=>{
      const spec={};
      for(const [key,control] of Object.entries(inputs)){
        if(!control.checkValidity()||(control.required&&!control.value.trim()))throw Error(labels[key]);
        if(control.value.trim())spec[key]=key==='slots'?Number(control.value):control.value.trim();
      }
      const result=await send('create',{spec,parent:parent?.card});
      ctx.saved();show(result);
    });
    screen(title(parent?l('New version','创建新版本'):l('Plan a comparison','设计训练对照')),
      line(l('Use a cue you can judge before acting. Keep the opponent and drill fixed. Define early endings. Saving fixes the questions and order in your local library.',
        '用行动前能判断的线索。同一对手、同类练习，提前约定直接结束的球怎么算。保存后训练问题和顺序固定在本地库。')),
      row(button(l('Fill return example','填入接发示例'),example)),
      block,row(button(l('Save plan & assign feeds','保存计划并分配顺序'),create,'primary'),
        button(l('Cancel','取消'),()=>ctx.navigate('practice'))));
  }

  function score(stats){
    const arms=['A','B'];
    const tableRow=(text,fn)=>({values:[text,...arms.map(c=>fn(stats[c]))]});
    const whole=r=>ratio(r)+(r.missing?'  ['+r.low+'–'+r.high+'/'+r.total+']':'');
    const tally=table([l('By assignment','按计划分组'),'A','B'],[
      tableRow(l('Eligible / recorded','符合 / 记录'),s=>s.eligible+' / '+s.recorded),
      tableRow(l('Excluded / unclear','不符 / 资格未知'),s=>s.excluded+' / '+s.unclear),
      tableRow(difference.execution,s=>whole(s.execution)),
      tableRow(l('Switched actions','换组执行'),s=>s.switched),
      tableRow(difference.benefit,s=>whole(s.benefit)),tableRow(difference.cost,s=>whole(s.cost)),
      tableRow(difference.end,s=>whole(s.won)),
      tableRow(l('Direct win / reply miss','直接制胜 / 对方失误'),s=>s.finishes.winner+' / '+s.finishes.replyMiss),
      tableRow(l('Own miss / reply winner','自己失误 / 对方制胜'),s=>s.finishes.ownMiss+' / '+s.finishes.passed),
      tableRow(l('Played on / unclear','继续 / 不清楚'),s=>s.finishes.continued+' / '+s.finishes['?'])
    ]);
    const pairs=table([l('Event','事件'),l('A only','仅 A'),l('B only','仅 B'),l('Same','相同'),l('Unknown','未知')],
      Object.entries(stats.pairs).map(([k,p])=>({values:[difference[k],p.A,p.B,p.same,p.missing]})));
    return box('c-stack',box('c-box',heading(l('Benefits and costs','收益与代价')),tally,
      line(l('Each rate uses judged eligible feeds. Brackets show low–high counts over all eligible feeds if every unknown went one way. Early finishes are shown separately.',
        '比例按符合条件且可判的次数计算。方括号将所有未知分别按否和是计，显示次数范围与全部符合次数。直接结束另列。'))),
      details(l('Paired feeds','成对机会')+' · '+stats.eligiblePairs,pairs,
        line(l('Both planned slots must be eligible and in the same session. More costs on one side are a warning. Order is visible and players adapt.',
          '同一场内、原定的一对机会均符合条件才计。留意哪一侧的代价增加。次序可见，对手也会调整。'))),
      details(l('Session history','各次训练')+' · '+stats.sessions.length,
        table([l('Session','场次'),l('Plan','处理'),l('Eligible','符合'),difference.execution,difference.benefit,difference.cost,difference.end],
          stats.sessions.flatMap(s=>arms.map(c=>({values:[s.day+' · '+s.session,c,s[c].eligible,ratio(s[c].execution),ratio(s[c].benefit),ratio(s[c].cost),ratio(s[c].won)]}))))));
  }
  function ledger(result,archived){
    const {plan,answers,links,stats}=result;
    const current=ctx.data.current;
    const review=new Set([...stats.A.exceptions,...stats.B.exceptions]);
    const link=(action,ref)=>execute(async()=>{
      const updated=await send(action,{card:plan.card,answerRevision:answers.revision,link:ref});
      show(updated);ctx.flash(l('Film link updated','已更新录像链接'));
    });
    const side=box('c-stack');
    const body=box('');
    function detail(r){
      const q=links.find(x=>x.slot===r.slot);
      const film=box('c-stack');
      if(q)film.append(row(small(q.match+' / '+q.point+(q.shot?' / '+q.shot:'')),
        q.state==='current'&&q.shot?button(l('Open contact','打开触拍'),()=>ctx.openShot(q.shot)):
          q.state==='changed'?small(l('Review changed · verify link','复核有变动，请检查链接')):null,
        button(l('Unlink','移除链接'),()=>{
          if(confirm(l('Remove just this film link?','只移除这一条录像链接？')))link('unlink',q);
        },'link')));
      else if(!archived&&r.day===current.date&&current.points.length){
        const points=current.points.map(x=>[x.pointId,x.pointId]);
        const choices=box('c-row');
        function selectShot(point){
          const entries=current.rows.filter(x=>x.pointId===point);
          const shot=select(l('Link contact','关联触拍'),[['',l('Point only','仅关联这一分')],...entries.map(x=>[x.id,x.id])],'',()=>{});
          choices.replaceChildren(shot,button(l('Link to this feed','关联本次记录'),()=>{
            link('link',{slot:r.slot,point,shot:shot.value||null});
          }));
        }
        const picker=select(l('Link point','关联分'),points,points[0][0],selectShot);
        selectShot(picker.value);
        film.append(row(picker,choices));
      }else if(!archived)film.append(line(l('Open a project dated to this practice session to link film.',
        '请在同一天的训练工程中关联录像。')));
      side.replaceChildren(heading('#'+r.slot+' · '+r.day+' · '+r.session),
        line(r.note||l('No note','无备注')),film);
    }
    function fill(exceptions=false){
      const feeds=answers.entries.filter(r=>!exceptions||review.has(r.slot));
      body.replaceChildren(table(['#',l('Plan','计划'),l('Cue','符合'),l('Actual','执行'),difference.benefit,difference.cost,l('First','随后'),difference.end,l('Film','录像')],
        feeds.map(r=>({values:[r.slot,plan.schedule[r.slot-1],mark[r.eligible],mark[r.actual]||r.actual,mark[r.benefit],mark[r.cost],
          finishes[r.finish],mark[r.end],links.find(x=>x.slot===r.slot)?.point],action:()=>detail(r),id:String(r.slot)}))));
      if(feeds[0])detail(feeds[0]);else side.replaceChildren(line(l('No such feeds','没有对应记录')));
    }
    fill();
    const filter=select(l('Review entries','回查记录'),[['all',l('All feeds','所有机会')],['exceptions',
      l('Missed benefit, cost, loss or changed action','未达收益、出现代价、丢分或改变处理')+' · '+review.size]],'all',v=>fill(v==='exceptions'));
    return box('c-stack c-box',row(heading(l('Review a feed','逐次回查')),filter),body,side);
  }
  function show(result,archived=false){
    const {answers,plan,stats,versions}=result;
    const {spec,card}=plan;
    const code='practice-'+keyOf(plan)+'-r'+answers.revision;
    const download=()=>execute(async()=>{
      const {html}=await send('card',{card,language:l('en','zh-CN')});
      file(code+'.html',html,'text/html;charset=utf-8');
    });
    const choose=el('input');choose.type='file';choose.hidden=true;choose.accept='.json,application/json';
    const revise=el('input');revise.maxLength=300;revise.placeholder=l('Reason if correcting saved entries','更改已存记录时填写原因');
    revise.setAttribute('aria-label',revise.placeholder);
    choose.onchange=()=>execute(async()=>{
      const input=choose.files[0];choose.value='';if(!input)return;
      if(input.size>1800000)throw Error(l('Choose a practice JSON file','请选择训练卡 JSON 记录文件'));
      const value=JSON.parse(await input.text());
      const updated=await send('import',{card,answers:value,reason:revise.value.trim()});
      show(updated);ctx.flash(l('Results saved locally','记录已存入本地'));
    });
    const actions=archived?row(button(l('Back to latest results','返回最新记录'),()=>execute(()=>get(card)),'primary')):
      box('c-stack',row(button(l('Download practice card','下载训练卡'),download,'primary'),
        button(l('Import results','导入记录'),()=>choose.click()),choose,
        button(l('Create next version','创建下一版'),()=>form(plan)),answers.revision?revise:null),
        line(l('The offline card includes the plan and saved entries. Keep notes private. Download a fresh copy after each import.',
          '离线卡包含训练计划及已存记录。注意备注隐私，每次导入后请下载最新版。')));
    screen(row(cardsButton(),small('v'+plan.version+' · '+keyOf(plan)+' · '+plan.created.slice(0,10))),
      title(spec.title),actions,
      box('c-box c-stack',row(heading(answers.entries.length+' / '+spec.slots+l(' feeds recorded',' 次已记录')),
        small((archived?l('Earlier results','历史记录'):l('Results','训练记录'))+' · r'+answers.revision)),
        box('c-plan-pair',...['A','B'].map(k=>box('c-note',small(k),el('div','',spec[k])))),
        ...['context','trigger','benefit','cost','expect','rethink','source'].filter(k=>spec[k]).map(k=>row(small(labels[k]),el('span','',spec[k]))),
        plan.parent?row(button(l('Previous plan','前一版计划'),()=>execute(()=>get(plan.parent)),'link')):null),
      answers.entries.length?score(stats):null,
      answers.entries.length?ledger(result,archived):null,
      details(l('Revision history','修订记录'),...versions.map(v=>row(
        button('r'+v.revision,()=>execute(async()=>show(await send('audit',{card,number:v.revision}),true)),'link'),
        small(v.saved.slice(0,16).replace('T',' ')+' UTC · '+v.count),el('span','',v.reason)))),
      row(button(l('Download report JSON','下载 JSON 报告'),()=>file(code+'-report.json',JSON.stringify(result,null,2),'application/json'))));
  }
  execute(list);
}

