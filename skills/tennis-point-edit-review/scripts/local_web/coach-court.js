import {el,box,row,small,line,button,heading,tabs,stamp,ratio} from './coach-ui.js';
import {spatial,zoneBounds,boundsText} from './coach-zones.mjs';

const ink={feet:'#79d8ed',contact:'#79d8ed',bounce:'#d7ef64',route:'#d7ef64',miss:'#ffaf8a'};
const pitch={x:7.3,y:15.75};
const edges={cell:[[-pitch.x,-4.115,-4.115/3,4.115/3,4.115,pitch.x],[0,3.2,6.4,9.14,11.885,pitch.y]],
  zone:[[-pitch.x,-4.115/3,4.115/3,pitch.x],[0,6.4,pitch.y]]};

function textFor(cell,metric){
  if(!cell.shots)return '·';
  if(metric==='shots')return String(cell.shots);
  const q=cell[metric];
  return q.d?Math.round(q.pct)+'%':'—';
}
function intensity(cell,axis,metric){
  if(!cell.shots)return 0;
  if(metric==='shots')return Math.sqrt(cell.shots/Math.max(axis.peak,1));
  return (cell[metric].pct??0)/100;
}
function info(cell,metric,l){
  if(!cell.shots)return '';
  if(metric==='shots')return cell.points+l(" pt"," 分");
  const q=cell[metric];return q.n+'/'+q.d;
}
function viewLabel(key,l){
  return {feet:l('Stance','站位'),contact:l('Contact ≈','触拍 ≈'),bounce:l('Landing','落地'),
    route:l('Lane to lane','横区走向')}[key];
}
function keyLabel(field,key,l){
  return viewLabel(field,l)+' · '+(key==='?'?l('Unplaced','未分区'):
    field==='route'?key[1]+' → '+key[0]:key);
}
function hint(cell,field,l){
  return [keyLabel(field,cell.key,l),cell.shots+l(' shots',' 拍'),
    l('Points won ','得分 ')+ratio(cell.won),l('Misses ','失误 ')+ratio(cell.miss)].join(' · ');
}

function grid(field,axis,state,pick,l,metric) {
  const root=box('c-matrix');
  const route=field==='route';
  root.style.setProperty('--n',axis.cols.length);
  root.append(small(route?'→':''));
  for(const k of axis.cols)root.append(small(k));
  for(const rank of axis.ranks){
    root.append(small(rank));
    for(const col of axis.cols){
      const k=col+rank,c=axis.lookup.get(k),label=hint(c,field,l);
      const b=button('',()=>pick(field,k),'c-bin',label);
      b.setAttribute('aria-pressed',String(state.field===field&&state.cell===k));
      b.dataset.zone=k;
      b.disabled=!c.shots;
      const pct=intensity(c,axis,metric);
      b.style.setProperty('--level',Math.round(81*pct)+(c.shots?11:0)+'%');
      b.style.setProperty('--tint',metric==='miss'?ink.miss:ink[field]);
      if(pct>=.47)b.dataset.strong='true';
      b.append(el('b','',textFor(c,metric)),small(info(c,metric,l)));
      root.append(b);
    }
  }
  const coverage=button((axis.total-axis.seen)+' '+l('unplaced','未分区'),()=>pick(field,'?'),'link');
  coverage.disabled=axis.total===axis.seen;
  coverage.setAttribute('aria-pressed',String(state.field===field&&state.cell==='?'));
  const header=box('c-zone-head',heading(viewLabel(field,l)),small(axis.seen+' / '+axis.total),coverage);
  const help=route?small(l('Rows · origin   /   Columns · landing','行 · 出手方向   /   列 · 落地方向')):null;
  const wrap=box('c-zone-grid',header,root,help);
  wrap.dataset.field=field;
  return wrap;
}

function graphic(data,state,pick,l,focus=null) {
  // Shared world coordinates. A cell on the mini court and its matrix
  // counterpart both select the exact same bucket.
  const ns='http://www.w3.org/2000/svg';
  function shape(kind,attrs={},text){
    const node=document.createElementNS(ns,kind);
    for(const [key,value] of Object.entries(attrs))node.setAttribute(key,value);
    if(text!=null)node.textContent=text;
    return node;
  }
  const {detail,metric,source}=state;
  const [xs,ys]=edges[detail];
  const fields=[source,'bounce'];
  const bounds=fields.map(k=>zoneBounds(focus,k));
  const limit=(k,min,max)=>Math.min(max,Math.max(min,...bounds.flatMap(b=>b?b[k].map(Math.abs):[])));
  const view=[limit(0,8.35,13)+.15,limit(1,16.5,25)+.15];
  const svg=shape('svg',{viewBox:[-20*view[0],-20*view[1],40*view[0],40*view[1]].join(' '),role:'img',
    'aria-label':l('Court zones. Use the adjacent grid to select.','球场分区。可通过旁边的矩阵选择。')});
  const rect=(x,y,w,h,attrs)=>shape('rect',{x:20*x,y:-20*(y+h),width:20*w,height:20*h,...attrs});
  const line=(x1,y1,x2,y2,attrs={})=>shape('line',{x1:20*x1,x2:20*x2,y1:-20*y1,y2:-20*y2,...attrs});
  const paint=shape('g',{stroke:'#b5ccce','stroke-width':'1.3',fill:'none','pointer-events':'none'});
  const top=shape('g',{'pointer-events':'none'});
  const text=(x,y,s,attrs={})=>shape('text',{x:x*20,y:-20*y,'text-anchor':'middle',
    'dominant-baseline':'central',fill:'#f5faf9','font-size':13,...attrs},s);
  svg.append(rect(-5.485,-11.885,10.97,23.77,{fill:'#16363a'}));
  paint.append(rect(-5.485,-11.885,10.97,23.77,{}),rect(-4.115,-11.885,8.23,23.77,{}),
    rect(-4.115,-6.4,8.23,12.8,{}),line(0,-6.4,0,6.4),line(-6.4,0,6.4,0,{stroke:'#f3fcff','stroke-width':3}));
  const axes=[[source,data.origin,-1],['bounce',data.landing,1]];
  const selected=state.cell&&state.cell!=='?';
  for(const [field,axis,side] of axes){
    const lane=state.field==='route'&&selected?state.cell[field==='bounce'?0:1]:null;
    for(let j=0;j<axis.ranks.length;j++)for(let i=0;i<axis.cols.length;i++){
      const key=axis.cols[i]+axis.ranks[j],cell=axis.lookup.get(key);
      const h=side===1?ys.length-j-2:j;
      const x=xs[i],w=xs[i+1]-x,y=side===1?ys[h]:-ys[h+1],height=ys[h+1]-ys[h];
      const color=metric==='miss'?ink.miss:ink[field];
      const active=state.field===field&&state.cell===key;
      const opacity=intensity(cell,axis,metric);
      const area=rect(x,y,w,height,{fill:color,'fill-opacity':focus?0:cell.shots?.14+.58*opacity:0,
        stroke:color,'stroke-opacity':'.2','data-field':field,'data-zone':key});
      if(cell.shots){
        area.classList.add('z-live');area.append(shape('title',{},hint(cell,field,l)));
        area.onclick=()=>pick(field,key);
      }
      svg.append(area);
      if(active)top.append(rect(x,y,w,height,{fill:'none',stroke:'white','stroke-width':3}));
      if(!focus&&!state.marks&&cell.shots){
        const show=textFor(cell,metric);
        // Offset text crossing the service T and interior lines.
        const cx=x+w/2,cy=side*(h===1&&detail==='zone'?9.4:(ys[h]+ys[h+1])/2);
        const N=detail==='cell'?15:21;
        top.append(text(cx,cy,show,{'font-size':N,'font-weight':'700','paint-order':'stroke',stroke:'#111517','stroke-width':'4'}));
      }
      if(i===0)top.append(text(-7.92,y+height/2,axis.ranks[j],{fill:'#b1bcbc'}));
      if((j===0&&side===1)||(j===axis.ranks.length-1&&side===-1))top.append(
        text(x+w/2,side*16.1,axis.cols[i],{fill:ink[field]}));
    }
    if(lane){
      const n=['L','M','R'].indexOf(lane);
      top.append(rect(edges.zone[0][n],side===1?0:-pitch.y,edges.zone[0][n+1]-edges.zone[0][n],pitch.y,
        {fill:'none',stroke:'white','stroke-width':3}));
    }
  }
  const valid=p=>p?.length>=2&&Math.abs(p[0])<view[0]&&Math.abs(p[1])<view[1];
  if(focus) {
    const clip=(x,i)=>Math.max(-view[i],Math.min(view[i],x));
    for(const [i,field] of fields.entries()){
      const band=bounds[i],color=ink[field];
      if(band){
        const [[x1,x2],[y1,y2]]=band.map((a,j)=>a.map(n=>clip(n,j)));
        if(x1<x2&&y1<y2){
          top.append(rect(x1,y1,x2-x1,y2-y1,{fill:color,'fill-opacity':'.29',stroke:color,
            'stroke-width':2.6,'stroke-dasharray':'5 3','data-range':field}));
        }
      }
      const p=focus[field];
      if(valid(p))top.append(shape('circle',{cx:20*p[0],cy:-20*p[1],r:5,fill:color,stroke:'#0c1717','stroke-width':2}));
    }
  }else if(state.marks){
    const onCourt=p=>valid(p)&&Math.abs(p[0])<pitch.x&&Math.abs(p[1])<pitch.y;
    const chosen=state.field==='route'?data.route:state.field==='bounce'?data.landing:data.origin;
    const marked=selected?chosen.lookup.get(state.cell)?.list??[]:state.cell==='?'?chosen.unplaced:data.selected;
    for(const r of marked){
      const a=r[source],b=r.bounce;
      if(onCourt(a)&&onCourt(b)&&marked.length<50)top.append(line(...a,...b,{stroke:'#eeeeee','stroke-opacity':.4,
        'stroke-width':1.4,'stroke-dasharray':'5 4'}));
      for(const field of [source,'bounce']){
        const p=r[field];
        if(onCourt(p))
          top.append(shape('circle',{cx:20*p[0],cy:-20*p[1],r:4.3,fill:ink[field],stroke:'#0f1c1b','stroke-width':2}));
      }
    }
  }
  svg.append(paint,top);
  return svg;
}

export function charts(ctx,rows,state,trace,playerLabel,display) {
  const {l,name,openShot}=ctx;
  const panel=box('c-stack c-zone');
  const metrics=[['shots',l('Count','频次')],['won',l('Points won','得分率')],['miss',l('Miss rate','失误率')],
    ['press',l('Defensive reply','令对手被动')]];
  const detail=[['zone',l('Zones','区域')],['cell',l('Cells','细格')]];
  const sources=[['feet',l('Stance','站位')],['contact',l('Ball contact ≈','触拍 ≈')]];
  state.source??='feet';
  state.detail??='zone';
  state.metric??='shots';
  function change(part,clear=true){
    if(clear)Object.assign(state,{field:null,cell:null});
    if(!part.source&&!part.detail)state.range=null;
    Object.assign(state,part);
    draw();
  }
  function choose(field,cell){
    if(field===state.field&&cell===state.cell)change({});
    else change({field,cell});
    panel.querySelector('.c-zone-evidence')?.scrollTo(0,0);
  }
  function draw(){
    const {source,metric,detail:scale,field,cell}=state;
    const data=spatial(rows,source,scale);
    const count=data.selected.length;
    const title=playerLabel+' · '+l('hitting up','向上出球');
    const bar=row(tabs(sources,source,v=>change({source:v})),tabs(detail,scale,v=>change({detail:v})),
      box('grow'),tabs(metrics,metric,v=>change({metric:v},false)));
    bar.classList.add('c-zone-controls');
    if(!count){
      panel.replaceChildren(bar,line(l('No matching contacts. Lets are excluded.','没有匹配的击球，重发除外。')));return;
    }
    const marks=button(state.marks?l('Show values','显示数值'):l('Plot dots','显示坐标'),
      ()=>change({marks:!state.marks},false));
    const drawing=box('c-box c-zone-chart');
    const cells=[['bounce',data.landing],[source,data.origin],['route',data.route]];
    const axis=cells.find(([k])=>k===field)?.[1];
    const selected=axis?.lookup.get(cell);
    const picked=cell==='?'&&axis?axis.unplaced:(selected?.list??data.selected);
    const headingText=axis?keyLabel(field,cell,l):l('All shots','全部击球');
    const metricHelp={
      shots:l('Shots · distinct points','拍数 · 去重分数'),
      won:l('Distinct reviewed points won / known','复核得分 / 结果已知的不同分'),
      miss:l('Misses and faults / known outcomes','失误含发失 / 已判击球'),
      press:l('Defensive replies / rated replies','对手被动 / 可判的回击')
    };
    const grids=box('c-box c-grids',row(small(metricHelp[metric]),box('grow'),small(
      l('Shots · ','拍数 · ')+count)),...cells.map(([k,v])=>grid(k,v,state,choose,l,metric)));
    const notice=el('details','c-audit',el('summary','',l('Reading the grid','分区依据')),
      line(l('Hitter below. End changes rotate both axes. Repeated shots count once per point in each win rate. One point can enter several cells. Use small groups as examples.',
        '击球者在下，换边时横纵坐标都翻转。每格得分率按分去重，同一分可出现在多个格。小样本只看作例子。')),
      line(l('L / M / R split the singles width into thirds, including wider balls at each side. B is beyond the service line, F is closer to the net. A / E lie outside the singles sidelines. 0 / 9 are behind the baselines.',
        'L、M、R 按单打场宽三等分，左右向外延伸。B 在发球线后，F 靠网。A、E 表示单打边线外，0、9 为底线后。')),
      line(l('A ? means that axis is uncertain. A lane can survive a depth boundary. Impact bands test possible depths along the contact ray. Dots require stricter position checks. No dot is inferred from a region.',
        '问号表示该轴未判。横区可判时纵深仍可能不明。触拍区域按球心视线测试不同纵深。仅定位通过的点可画坐标。')),
      line(l('Range tests shifts in the marks and calibration. Distances from net centre increase to the right and up. Read the numbers for areas beyond the drawing. These tests can miss the true position.',
        '范围表示标记与标定偏移测试，坐标以网中心为原点，向右、向上为正。超出图面的范围请看数字。测试可能未覆盖实际位置。')),
      line(l('All reviewed strokes except lets. Misses include faults. Balls in the net have no landing here. A volley interception is not a bounce. The reply rate excludes unjudged, missing or deflected sequences.',
        '含已核击球，重发除外。失误含发失。下网与截击拦截无落点。被动回击率排除局面不明、缺回击及擦网变向。')));
    const tally=selected||(!axis&&data.origin.all);
    const intro=row(heading(headingText),box('grow'),axis?button(l('Show all','全部'),()=>change({}),'link'):null);
    const above=tally?
      box('c-zone-kpis',
        ...[[l('Shots','拍数'),tally.shots],[l('Points won','得分'),ratio(tally.won)],
          [l('Misses','失误'),ratio(tally.miss)],[l('Defensive replies','对手被动'),ratio(tally.press)]]
          .map(([k,v])=>box('',small(k),el('strong','',v)))):small(picked.length+l(' shots',' 拍'));
    const links=box('c-zone-evidence');
    const identity=s=>JSON.stringify([s.match,s.id]);
    const availableFor=s=>!!zoneBounds(s,'contact')||!!zoneBounds(s,'feet')||!!zoneBounds(s,'bounce');
    const refs=new Map();
    const ranges=picked.filter(availableFor);
    function inspect(s,guide=false){
      refs.get(state.range)?.setAttribute('aria-pressed','false');
      if(!s){
        state.range=null;
        drawing.replaceChildren(row(heading(title),box('grow'),marks),graphic(data,state,choose,l),
          small(state.marks?l('Mapped dots only · dashed links show endpoints','仅显示可定位坐标 · 虚线连接端点'):
            l('Origin below  /  Landing above','下方为出手 · 上方为落地')));
        return;
      }
      const index=ranges.indexOf(s);
      const step=(label,n,aux)=>{
        const b=button(label,()=>{
          inspect(ranges[index+n]);
          (drawing.querySelector('button[data-step="'+n+'"]:enabled')||drawing.querySelector('button:enabled'))?.focus({preventScroll:true});
        },'',aux);
        b.disabled=!ranges[index+n];b.dataset.step=n;return b;
      };
      state.range=identity(s);
      while(!refs.has(state.range)&&last<picked.length)more();
      const ref=refs.get(state.range);
      if(ref){
        ref.setAttribute('aria-pressed','true');
        if(!guide){
          const item=ref.closest('.c-zone-item'),delta=item.getBoundingClientRect().top-links.getBoundingClientRect().top;
          if(delta<0||delta+item.offsetHeight>links.clientHeight)links.scrollBy(0,delta);
        }
      }
      const exit=button(l('Grid','网格'),()=>{inspect(null);ref?.focus();});
      const caption=box('c-ranges',...['bounce',source].map(k=>box('',el('b','',viewLabel(k,l)),small(boundsText(zoneBounds(s,k))))));
      caption.setAttribute('aria-live','polite');
      drawing.replaceChildren(row(heading(s.id),box('grow'),
        step('‹',-1,l('Previous range','上一拍范围')),step('›',1,l('Following range','后一拍范围')),exit),
        graphic(data,state,choose,l,s),caption);
      if(guide)drawing.scrollIntoView({block:'nearest'});
    }
    let last=0,load;
    function more(){
      load?.remove();
      const pack=picked.slice(last,last+40);
      for(const s of pack){
        const available=s.match===ctx.data.current.id||!!ctx.collection;
        const term=scale==='cell'?'Cell':'Zone';
        const start=s[source+term]??'??',end=s.bounce?.length||s.regions?.bounce?s['bounce'+term]:s.miss==='net'?name('net'):'—';
        const addr=start+' → '+end;
        const tag=(s.match===ctx.data.current.id?'':display('match',s.match)+' · ')+s.pointId+' / '+s.id;
        const open=available?button('▷ '+stamp(s.t),()=>openShot(s.id,s.match),'link',
          l('Replay','回放')+' '+tag):small(stamp(s.t));
        let inspectShot=null;
        if(availableFor(s)){
          inspectShot=button(l('Range','范围'),()=>inspect(state.range===identity(s)?null:s,true),'link c-inspect',
            l('Range','范围')+' '+tag);
          inspectShot.setAttribute('aria-pressed','false');
          refs.set(identity(s),inspectShot);
        }
        const main=box('c-zone-item',row(el('b','',tag),box('grow'),small(name(s.endResult))),
          row(el('strong','',addr),small([name(s.phase),name(s.stroke),name(s.result)].join(' · '))),
          row(open,inspectShot,box('grow'),button(l('Rally →','回合 →'),()=>trace(s),'link',
            l('Rally','回合')+' '+tag)));
        links.append(main);
      }
      last+=pack.length;
      if(last<picked.length){
        load=button(l('More','更多')+' · '+(picked.length-last),more);
        links.append(load);
      }
    }
    more();
    inspect(ranges.find(s=>identity(s)===state.range));
    if(!picked.length)links.append(line(l('No matching shots. Clear the selected cell.','筛选后没有匹配的拍，请清除格子选择。')));
    const audit=box('c-box c-zone-list',intro,above,links);
    panel.replaceChildren(bar,box('c-zone-columns',drawing,grids,audit),notice);
  }
  draw();return panel;
}
