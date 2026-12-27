import {report,dimensions} from './coach-stats.mjs';
import {box,row,line,el,small,button,select,heading,table,ratio,stamp,downloadReport,tabs} from './coach-ui.js';
import {heat,trend} from './coach-plots.js';
import {comparisonPage,matchLine} from './coach-compare.js';
import {questions,drillsFor} from './coach-labels.mjs';
import {scoreboard,paceTables,missingServes} from './coach-tactics.mjs';
import {rallyPage} from './coach-rallies.js';
import {charts} from './coach-court.js';
import {intervalText} from './coach-zones.mjs';
import {practiceEntry,practicePage} from './coach-practice.js';
const metricUnit=k=>['speed','flightMeanKph'].includes(k)?'km/h':k.endsWith('Seconds')?'s':'m';

export function panels(ctx) {
  const {root,project,l,name,openShot,save,flash}=ctx;
  const players=ctx.players,doubles=players.length===4;
  let player=players[0].id,filters={},split='phase',field='bounce',include=false,by='stroke';
  let profileDraft=null,trendKey='overview',trendSurface='',trendScope='',trendOpponent='',trendPartner='';
  let compareState={},rallyState={},view='overview',zones={};
  function trace(s,fromMap=false){
    if(!fromMap){player=s.player;filters={};include=false;trendOpponent=trendPartner='';}
    view='rallies';
    rallyState={player,history:include,focus:JSON.stringify([s.match??ctx.data.current.id,s.id]),at:0};
    if(fromMap)ctx.navigate('analysis');
  }
  function lessonPair(a) {
    if(!a.pair)return null;
    const {current}=ctx.data;
    const anchor=k=>current.rows.find(s=>s.id===a.pair[k]);
    const first=anchor('a'),second=anchor('b');
    if(!first||!second||first.player!==second.player||first.pointId===second.pointId)return null;
    const open=()=>{
      const previous={player,filters,include};
      player=first.player;filters={};include=false;view='rallies';
      const key=s=>JSON.stringify([current.id,s.id]);
      rallyState={player,history:false,focus:key(first),other:key(second),at:0,paired:'lesson',
        lesson:{id:a.id,watch:a.pair.watch,back(){
          ({player,filters,include}=previous);view='overview';ctx.navigate('analysis');
          const card=Array.from(root.querySelectorAll('.c-note')).find(n=>n.dataset.lesson===a.id);
          card?.querySelector('.c-lesson-pair')?.focus({preventScroll:true});
          card?.scrollIntoView({block:'center'});
        }}};
      ctx.navigate('analysis');
    };
    return row(button(l('Compare plays','并排复盘'),open,'c-lesson-pair'),small(a.pair.watch));
  }
  function sections(){
    const section=tabs([['overview',l('Overview','概览')],['court',l('Court zones','球场分区')],
      ['rallies',l('Rallies','回合')]],view,k=>{
        if(view===k)return;
        if(k==='rallies')rallyState={player,history:include};
        view=k;ctx.navigate('analysis');
      });
    section.classList.add('c-sections');
    return section;
  }
  function compare(){
    if(compareState.player!==player)compareState={player,history:include};
    return comparisonPage(ctx,compareState,display,p=>{player=p;filters={};trendOpponent=trendPartner='';});
  }
  function selector(render) {
    return players.map(p=>button(ctx.playerName(p.id),()=>{
      player=p.id;filters={};trendOpponent=trendPartner='';render();
    },p.id===player?'primary':''));
  }
  const notesFor=(title,...items)=>el('details','c-notes',el('summary','',title),...items);
  const sessions=n=>n+l(n===1?' session':' sessions',' 场');
  const label=(text,input)=>el('label','',text,input);
  const matchName=id=>[ctx.data.current,...ctx.data.history||[]].find(m=>m.id===id)?.title||id;
  function display(key,value) {
    if(key==='match')return matchName(value);
    if(key==='opponent'||key==='partner'){
      return String(value??'unknown').split('+').map(id=>{
        for(const m of [ctx.data.current,...ctx.data.history||[]]){
          const p=Object.values(m.profiles).find(p=>p.id===id);
          if(p)return p.name+' · '+id;
        }
        return id==='unknown'?name(id):id;
      }).join(' / ');
    }
    if(key==='returnStart'&&value==='behind')return l('0–2 m back','底线后 0–2 米');
    if(key==='miss'&&value==='wide')return l('Wide miss','出边线');
    return name(value);
  }
  function clips(list) {
    return row(...list.map(s=>{
      const tag=s.pointId+' · '+s.id+' · '+stamp(s.t);
      const here=s.match===ctx.data.current.id;
      const text=here?tag:matchName(s.match)+' / '+tag;
      return here||ctx.collection?button('▸ '+text,()=>openShot(s.id,s.match),'link'):small(text);
    }));
  }
  function nextBall(result) {
    const {shots,points,groups,states}=result.continuations;
    if(!shots&&!result.summary.shots)return null;
    const detail=el('details','c-audit',el('summary','',l('What happened after the opening shot?','起始拍后如何发展？')),
      ...Object.entries(states).map(([k,v])=>line(name(k)+' · '+v)));
    if(!shots)return detail;
    const rates=questions(l);
    const rows=groups.map(g=>{
      const choices=g.responsePressure==='unknown'?null:button(l('Compare replies','对照回击'),()=>{
        compareState={player,history:include,phase:g.phase,field:'responsePressure',value:g.responsePressure,
          outcome:g.followMiss.d?'followMiss':'followDefending',filters:{...filters}};
        ctx.navigate('compare');
      },'link');
      const links=g.examples.map(s=>row(...[[s.id,s.t],[s.responseId,s.responseT],[s.followId,s.followT]].map(([id,t])=>{
        const label=id+' · '+stamp(t);
        return s.match===ctx.data.current.id||ctx.collection?
          button(label,()=>openShot(id,s.match),'link'):small(label);
      })));
      return {values:[box('',heading(name(g.phase)+' · '+name(g.responsePressure)),choices),
        g.shots+' / '+g.points,ratio(g.followMiss),ratio(g.followAttack),ratio(g.followDefending),
        box('',...g.examples.flatMap((s,i)=>[small(matchName(s.match)+' · '+s.pointId),links[i]]))]};
    });
    return box('c-box',row(heading(l('What came back?','对手如何回应？')),box('grow'),
      small(shots+l(' sequences · ',' 组连续三拍 · ')+points+l(' points',' 分'))),
      small(l('Filters apply to the opening shot.','按起始拍筛选。')),
      table([l('Phase · reply pressure','阶段 · 回击局面'),l('Sequences / points','序列 / 分'),
        rates.followMiss,rates.followAttack,rates.followDefending,l('Opening → reply → next','起始 → 回击 → 再击')],rows),detail);
  }
  function suggestions(report) {
    const panel=box('c-box',heading(l('Practice plan','训练计划')));
    if(report.outdated.length){
      panel.append(line(l('Evidence or player mapping changed. Saved advice is on hold. Review each cited shot before confirming it again.',
        '证据或球员映射变动，旧建议已暂停显示。请先逐拍复核，再重新确认。')));
      const index=new Map(ctx.data.current.rows.map(s=>[s.id,s]));
      for(const lesson of ctx.data.record.lessons.filter(a=>a.player===player&&report.outdated.includes(a.id))){
        const cited=[...lesson.shots,...lesson.comparisons||[]].map(k=>index.get(k));
        if(cited.some(s=>!s))continue;
        const verify=button(l('Confirm after review','复核后确认'),()=>ctx.run(async()=>{
          if(!confirm(l('Confirm that the cited footage still supports this advice?','确认当前引用片段仍支持此建议？')))return;
          const r=structuredClone(ctx.data.record);
          delete r.lessons.find(a=>a.id===lesson.id).basis;
          await save(r);analysis();
        }));
        panel.append(el('details','c-estimates',el('summary','',l('Recheck · ','待复核 · ')+lesson.title),
          clips(cited),...[lesson.observed,lesson.interpretation,lesson.alternative,lesson.practice,lesson.test].map(t=>line(t)),verify));
      }
    }
    for(const a of report.feedback) {
      const card=box('c-note',small(l('Coach review · this project, before filters','教练复盘 · 本工程未筛选片段')),
        heading(a.title),el('p','',a.observed),lessonPair(a),clips(a.examples),
        a.contrast.length?row(small(l('Compare','对照')),clips(a.contrast)):null,
        el('p','',a.interpretation),line(a.alternative),heading(l('On court','场上练习')),
        el('p','',a.practice),line(a.test));
      card.dataset.lesson=a.id;
      panel.append(card);
    }
    const drills=drillsFor(l);
    if(report.summary.cordReplies)panel.append(line(report.summary.cordReplies+
      l(' replies to possible net cords count in totals. Automatic weakness checks skip them.',
        ' 拍来球可能擦网，计入汇总，自动弱点筛查跳过。')));
    if(!report.patterns.length) {
      if(!report.feedback.length)panel.append(line(l('Too few comparable points to establish a pattern.','可比分不足，暂不能判定规律。')));
      const sample=report.rows.find(s=>!s.deflected&&(s.missed||s.result==='fault'))||report.rows.find(s=>!s.deflected);
      if(sample&&!report.feedback.length)panel.append(clips([sample]),el('p','',drills[sample.phase]||l('Check the incoming ball and the next decision.','检查来球和下一拍选择。')));
    } else {
      panel.append(line(l('Exploratory within-phase contrasts. Multiple contexts can describe the same points. Test one change at a time.',
        '同阶段内的探索性比较。多个情境可能重叠，每次只试一个变化。')));
      for(const a of report.patterns.slice(0,3)) {
        const card=box('c-note',heading(name(a.phase)+' · '+name(a.field)+' / '+display(a.field,a.value)),
          small([name(a.scope),name(a.surface),sessions(a.matches),
            ...a.partner?[name('partner')+' '+display('partner',a.partner)]:[],
            a.opponents+(doubles?l(' known opposing pairs',' 对已知对手'):l(' known opponents',' 位已知对手'))].join(' · ')),
          el('p','',l('Misses ','失误 ')+ratio(a.misses)+l(' across ','，涉及 ')+a.points+
            l(' points. Other known cases ',' 分。其他可判同阶段机会 ')+ratio(a.comparison)+
            l(' across ','，涉及 ')+a.comparisonPoints+l(' points.',' 分。')),
          a.coincides.length?line(l('Same shots also match ','同一组拍还符合 ')+a.coincides.map(c=>name(c.field)+' · '+display(c.field,c.value)).join(' / ')):null,
          a.sharedPoints||a.unknown?line(l('Points in both groups ','两组重叠分 ')+a.sharedPoints+l(' · unclassified shots ',' · 未分类拍 ')+a.unknown):null,
          matchLine(l,a.withinMatch),
          a.omitPoint?line(l('Miss gap after dropping any one point ','逐分剔除后的失误率差值 ')+a.omitPoint.minPP+' – '+a.omitPoint.maxPP+
            l(' percentage points.',' 个百分点。')+(a.omitPoint.minPP<=0?l(' One point can change the conclusion.',' 单分可能改变结论。'):'')):null,
          small(l('Misses','失误')),clips(a.examples),
          small(l('Successful comparisons','成功对照')),clips(a.counterexamples.length?a.counterexamples:a.comparisonClips),
          a.withinMatch.gapPP>0?el('p','',drills[a.phase]):line(l('Compare like situations before choosing a drill.','先找同场可比的机会，再选择训练内容。')),
          button(l('Compare examples','同步对照'),()=>{
            compareState={player,history:include,phase:a.phase,field:a.field,value:String(a.value),
              outcome:'miss',filters:{...filters,scope:a.scope,surface:a.surface,...a.partner?{partner:a.partner}:{}}};
            ctx.navigate('compare');
          }));
        panel.append(card);
      }
    }
    return panel;
  }

  function matchDownload(){
    if(ctx.readOnly||include||doubles||project.assets.length!==1||!ctx.data.revision)return null;
    const open=button(l('Match JSON','比赛 JSON'),()=>ctx.run(async()=>{
      const route='/api/coach/match';
      const {enabled,edited}=await ctx.api(route);
      if(!enabled){
        flash(l('Ask your agent to set TENNIS_MATCH_KIT and restart the editor.',
          '请让助手设置 TENNIS_MATCH_KIT 后重开编辑器。'));
        return;
      }
      const linked=el('input');linked.type='checkbox';linked.checked=!!edited;
      const send=button(l('Download match.json','下载 match.json'),()=>ctx.run(async()=>{
        send.disabled=true;
        flash(l('Checking recording…','正在核验录像…'));
        try{
          const {file,checks}=await ctx.api(route,{revision:project.revision,coachRevision:ctx.data.revision,
            edited:linked.checked});
          const a=el('a');a.download='match.json';a.href=URL.createObjectURL(file);
          document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(a.href),30000);
          flash(checks?l('Source checks · ','原片待核 · ')+checks:l('Match verified','比赛文件已核验'));
        }catch(error){flash('');throw error;}finally{send.disabled=false;}
      }),'primary');
      const site=el('a','','Tenmulate ↗');
      site.target='_blank';site.rel='noreferrer noopener';
      site.href='https://tenmulate.xiaotianfanx.com/match-replay';
      open.replaceWith(row(small(l('This match · both players · all reviewed points','本场 · 双方 · 全部已核分')),
        edited?el('label','',linked,l(' Link edit · ',' 关联精剪 · '),edited):null,send,site));
    }));
    return open;
  }

  function analysis() {
    ctx.resize=null;
    if(!ctx.data.history||!ctx.data.current.profiles[player])include=false;
    if(view==='rallies'){
      if(rallyState.player!==player||rallyState.history!==include)rallyState={player,history:include};
      rallyState.filters=filters;
      return rallyPage(ctx,rallyState,display,(p,history)=>{
        filters={};zones={};trendOpponent=trendPartner='';
        player=p;include=history;
      },sections);
    }
    const options={player,history:include,filters,split};
    const result=report({...ctx.data,cache:ctx.cache,options});
    const {summary:s,rows,choices}=result;
    const scope=select(l('Data','范围'),[['',l('This match','本场')],['all',ctx.collection?l('All selected sessions','全部所选场次'):l('Player history','跨场')]],
      include?'all':'',v=>{include=!!v;filters={};analysis();});
    scope.disabled=!ctx.data.history||!ctx.data.current.profiles[player];
    const dims=dimensions.filter(k=>doubles?k!=='readyBand':!['thirdHitter','partner'].includes(k));
    const bar=row(sections(),...selector(analysis),scope,box('grow'),view==='court'?null:label(l('Group by','分组'),
      select(l('Group by','分组'),dims.map(k=>[k,name(k)]),split,v=>{split=v;analysis();})));
    const controls=row(small(l('Filter','筛选')),select(l('Field','字段'),dims.map(k=>[k,name(k)]),by,v=>{by=v;analysis();}),
      select(l('Value','取值'),[['',l('Any','全部')],...choices[by].map(k=>[k,display(by,k)])],filters[by],
        v=>{if(v)filters[by]=v;else delete filters[by];analysis();}),
      ...Object.entries(filters).map(([k,v])=>button(name(k)+' · '+display(k,v)+' ×',()=>{delete filters[k];analysis();},'link')),
      Object.keys(filters).length?button(l('Reset','重置'),()=>{filters={};analysis();}):null);
    controls.classList.add('c-filters');
    if(view==='court'){
      const quick=['serve','return','plusOne','rally','net'].filter(k=>choices.phase.includes(k));
      const phases=tabs([['',l('All phases','全部阶段')],...quick.map(k=>[k,name(k)])],filters.phase||'',k=>{
        if(k)filters.phase=k;else delete filters.phase;
        analysis();
      });
      phases.classList.add('c-quick');
      bar.append(phases);
      root.replaceChildren(box('c-stack',bar,controls,
        charts(ctx,rows,zones,s=>trace(s,true),ctx.playerName(player),display)));
      return;
    }
    const notes=el('input','');
    notes.type='checkbox';
    const allowNotes=!include&&!Object.keys(filters).length&&result.feedback.length;
    const downloads=row(matchDownload(),small(l('Brief and CSV include names and times','简报和 CSV 含显示名和时间')),
      allowNotes?label(l('Include coach notes in brief','简报附教练评语'),notes):null,
      button(l('Download brief','下载简报'),()=>downloadReport(ctx,result,options,'html',!!allowNotes&&notes.checked)),
      result.points.points?button(l('Points CSV','逐分 CSV'),()=>downloadReport(ctx,result,options,'points')):null,
      s.observedSteps.n?button(l('Footwork CSV','脚步 CSV'),()=>downloadReport(ctx,result,options,'steps')):null,
      rows.length?button(l('Shots CSV','逐拍 CSV'),()=>downloadReport(ctx,result,options,'csv')):null);
    const board=scoreboard(result.points,l,ratio);
    const results=result.points.points?box('c-box c-points',row(heading(board.title),box('grow'),
      small(sessions(result.points.sessions)),box('grow'),downloads),
      table(board.headers,board.rows.map(values=>({values}))),board.caveat?small(board.caveat):null):null;
    const kpis=box('c-kpis');
    for(const [title,value] of [[l('Shots / eligible','已筛 / 可用'),s.shots+' / '+result.baseCount],
      [l('Points with shots','含本人击球的分'),s.points],[l('Rally misses','非发球失误'),ratio(s.miss)],
      [l('Winners · FE · UE','制胜 · 受迫 · 非受迫'),[s.winners,s.forced,s.unforced].join(' / ')],
      [l('Shown serves in','画面发球成功'),ratio(s.serveIn)],[l('Unknown results','结果未知'),s.unknown]]) {
      kpis.append(box('',small(title),el('strong','',value)));
    }
    const canvas=el('canvas','c-map');
    const fields=[['bounce',l('Landings','落点')],['contact',l('Contact estimates','估计触拍位置')],
      ['feet',l('Hitter','击球者站位')],['receiver',doubles?l('Next hitter','下一位击球者'):l('Opponent','对方站位')],['waiting',l('Before contact','对手触拍时')],
      ['recovery',l('At next reply','对手回击时的回位')]];
    if(s.splitSeen.n)fields.push(['splitLanding',name('splitLanding')]);
    else if(field==='splitLanding')field='bounce';
    const points=rows.filter(r=>r[field]);
    const picker=box('c-map-result');
    const map=box('c-box',row(heading(l('Shot map','位置图')),box('grow'),select(l('Map','地图'),fields,field,v=>{field=v;analysis();})),
      canvas,picker,s.disputes||s.nearLines?small(l('Landings · conflicts withheld ','落点 · 冲突已排除 ')+s.disputes+l(' · near lines ',' · 近线 ')+s.nearLines):null,line(points.length+' / '+rows.length+l(' mapped · Hitter below · Density per 1 m²',' 已定位 · 击球者在下方 · 每平方米密度')));
    const checks=paceTables(rows,l,r=>{
      const here=r.match===ctx.data.current.id;
      const text=(here?'':matchName(r.match)+' / ')+r.id;
      if(!here&&!ctx.collection)return text;
      const graphic=here&&r.cardT!=null;
      return button('▸ '+text,()=>openShot(r.id,r.match,graphic?r.cardT:null),'link',
        (graphic?l('Speed graphic · ','球速显示 · '):l('Contact · ','触拍 · '))+text+' · '+stamp(graphic?r.cardT:r.t));
    });
    const speeds=checks.length?box('c-box c-speed',heading(l('Speed checks','球速核对')),
      ...checks.map(b=>box('',row(el('b','',b.title),box('grow'),
        small(l('Paired tests ','可对比试算 ')+b.checks+' / '+b.body.length+' · km/h')),
        table(b.header,b.body.map(values=>({values}))),small(b.caption)))):null;
    const rates=box('c-box',heading(l('Placement and replies','落点与对手回击')),
      s.unmatchedSeconds?small(missingServes(s,l)):null,
      table([l('Measure','指标'),l('Count · rate','计数 · 比例')],[
        [l('Deep in-play balls ≥9.14 m','深区有效非发球 ≥9.14 米'),s.deep],
        [l('Serves with known attempt','已知发次'),s.classifiedAttempts],
        [l('First serves in','一发成功'),s.firstServeIn],
        [l('Second serves in','二发成功'),s.secondServeIn],
        [l('First serve points won','一发得分'),s.firstWon],
        [l('Second serve points won','二发得分'),s.secondWon],
        [l('Contacted returns made','触球接发成功'),s.returnIn],
        [l('Known replies to legal serves','合法发球已判接发'),s.returnCoverage],
        [l('Own serves returned in play','发球被有效回击'),s.returned],
        [l('Deep returns faced','面对深接发'),s.deepReplies],
        [l('Serve +1 misses','发后第一拍失误'),s.plusOneMiss],
        [l('Forced errors on replies','回击受迫失误'),s.forcedReply],
        [l('Defensive replies among judged replies','可判回复中被动比例'),s.defensiveReplies],
        [l('In play from defence','被动时有效回击'),s.defendedIn],
        [l('Non-serves with linked predecessor','已连前拍的非发球'),s.linked],
        [l('Linked contacts with verified timing','关联来球中已核计时'),s.timed],
        [l('Linked contacts with bounce timing','关联来球中可分段计时'),s.timedBounce],
        ...(s.timedSecondBounce.d?[[l('Timed / visible second bounces','二次落地已计时 / 已标'),s.timedSecondBounce]]:[]),
        ...(s.observedSteps.n?[[l('Shots with footwork marks','击球后有脚步记录'),s.observedSteps]]:[]),
        ...(s.opponentPreparation.n?[[l('Opponent preparation seen','对手准备可判'),s.opponentPreparation],
          [l('Opponent moving at contact · seen','触拍时对手已移动 / 可判状态'),s.movingAtHit],
          [l('Follow-up movement marked · seen','后续动作已标 / 可判状态'),s.markedAction],
          [l('Timed movements · marked','可计时动作 / 已标动作'),s.timedAction]]:[]),
        ...(s.lateralComparison.d?[[l('Opposite lateral shifts · two clear spans','横移反向 / 两段横移可判'),s.lateralComparison]]:[]),
        ...(s.splitSeen.n?[[l('Own split landings on linked replies','有前拍时本人分腿落地已记录'),s.splitSeen],
          [l('Separate time brackets','分腿落地时间窗可分辨'),s.splitTimed]]:[]),
        [l('Stroke identified','已判击球类型'),s.labelledStroke],
        [l('Spin classified','已判旋转'),s.labelledSpin],
        ...Object.entries(s.spinSources).filter(([k])=>k!=='unknown')
          .map(([k,v])=>[l('Spin · ','旋转 · ')+name(k),v]),
        [l('Misses judged forced or unforced','已区分受迫与非受迫的失误'),s.classifiedErrors],
        [l('Fitted flights','三维拟合覆盖'),s.trajectory],
        ...(s.impactIntervals.n?[[l('Height range only · contact ray','仅触拍范围 · 触拍视线'),s.impactIntervals]]:[]),
        ...(s.netIntervals.n?[[l('Margin range only · local track','仅余量范围 · 局部球心'),s.netIntervals]]:[]),
        [l('Shots with rebound height','反弹高度覆盖'),s.peakCoverage],
        [l('Recovery mapped','回位覆盖'),s.movement],
        [l('Deep or not · mapped in play','有效非发球落点可判深区与否'),s.deepCoverage],
        [l('Lane known · all mapped','落点可判横区'),s.laneCoverage],
        [l('Height band known · estimates','估计高度可分档'),s.bandCoverage],
        [l('Mapped legal serves','已定位合法发球'),s.mappedServes],
        [l('Target known · mapped legal serves','已定位合法发球可判落区'),s.zoneCoverage],
        ...Object.entries(s.placements).map(([k,r])=>[l('Serve · ','发球 · ')+name(k),r])].map(([k,r])=>({values:[k,ratio(r)]}))),
      small(l('Service box thirds · Unstable labels excluded · Check lines on video','发球区等分三带 · 跨档不分类 · 判线看原片')));
    const grouped=box('c-box',heading(l('Shot breakdown','分组统计')),
      table([name(split),l('Shots','拍数'),l('Miss','失误'),l('Serve in','发球成功'),l('W · FE · UE','制胜 · 受迫 · 非受迫'),l('Reviewed points won','复核得分')],
        result.split.map(a=>({values:[display(split,a.value),a.shots,ratio(a.miss),ratio(a.serveIn),
          [a.winners,a.forced,a.unforced].join(' / '),ratio(a.won)]}))),
      small(l('Misses exclude serves and unknowns. A point may appear in several groups.','失误率排除发球与未知。同一分可跨组。')));
    const local=rows.filter(s=>s.impactInterval||s.netInterval);
    const intervals=local.length?notesFor(l('Range only','仅测范围')+' · '+local.length,
      table([l('Play','回看'),l('Height · m','触拍高度 · m'),l('Margin · m','过网余量 · m')],
        local.slice(0,24).map(s=>({values:[clips([s]),intervalText(s.impactInterval,''),intervalText(s.netInterval,'')]}))),
      small(l('Tested scenarios outside the distributions. Filter by source to narrow the first 24.',
        '敏感范围不计入分位数。展示前 24 拍，可按依据筛选。'))):null;
    const metrics=box('c-box',heading(l('Distributions','分位数')),
      table([l('Measure','指标'),'n','P10','P50','P90'],Object.entries(s.metrics).filter(([,m])=>m.n).map(([k,m])=>({
        values:[name(k)+' · '+metricUnit(k),m.n,...[m.p10,m.p50,m.p90].map(x=>x?.toFixed(metricUnit(k)==='km/h'?0:2))]}))),
      intervals,notesFor(l('Measurement limits','量测边界'),
        line(l('Percentiles within this selection. Height, net margin and mean flight speed are conditional. Launch speed uses audited legal serves.','分位数按当前筛选计算。高度、过网与飞行均速为条件估计，初速仅含已审合法发球。')),
      s.timed.d?line(l('Intervals use linked, real-time source contacts with separate error brackets. Time between hits includes flight and bounce.',
        '间隔只计两拍都核实时钟且时间误差范围不重叠的关联触拍。包含飞行和反弹。')):null,
      s.splitSeen.n?line(l('Only linked replies with a marked split landing after the incoming shot. Unreached balls are excluded. Timing does not show when you read the shot.',
        '只计有前拍且在来球后标出分腿落地的回击，未触到球的机会不在内。无法推断读懂来球的时刻。')):null,
      s.metrics.returnX.n||s.metrics.chaseX.n?line(l('Lateral change between observed supports. Right is positive for the moving player. Each leg must clear 1 m plus uncertainty to compare directions.',
        '脚下支撑点之间的横向变化。向本人右侧为正。仅两段均超过一米且超出误差范围时比较方向。')):null,
      s.peakCoverage.n||s.onRise||s.afterPeak?line([
        l('Replies on rise / after peak','上升期 / 过顶点后回击')+' '+s.onRise+' / '+s.afterPeak,
        ...Object.entries(s.peakSources).map(([k,v])=>name('rebound')+' · '+name(k)+' × '+v),
        l('Peaks favour longer visible bounces. Filter by source before comparing.','顶点偏向可见时间较长的反弹。比较前请按依据筛选。')
      ].join(' · ')):null,
      s.metrics.readyBaselineGap.n?line(l('Ready offset at the previous impact relative to an angle guide. Positive is to the receiver’s right. See Overhead for both target depths.',
        '准备站位偏移以对手触拍时的角平分线为参考。接球者右侧为正。两种目标深度见俯视图。')):null,
      small(Object.entries(s.speedSources).map(([k,v])=>name(k)+' × '+v).join(' · '))));
    const chains=box('c-box',heading(l('Incoming ball → reply','来球 → 回击')),
      result.chains.length?table([l('Sequence','组合'),l('Shots','拍数'),l('Miss','失误'),l('Examples','例子')],
        result.chains.map(a=>({values:[a.sequence.map(name).join(' → '),a.shots,ratio(a.miss),clips(a.examples)]}))):
        line(l('No reviewed adjacent shots in this selection.','当前没有已核相邻拍。')));
    const scopeLine=result.scopes.map(k=>name(k.value)+' × '+k.shots).join(' · ');
    const drilldown=box('c-box',heading(l('Source examples','原片例子')),clips(rows.slice(0,24)));
    const caveat=result.selective?l('Selected sample only','仅限当前样本'):'';
    root.replaceChildren(box('c-stack',bar,controls,kpis,small([scopeLine||l('No matching reviewed shots','没有符合条件的已核拍'),caveat].filter(Boolean).join(' · ')),
      doubles?line(l('Doubles only. Shots belong to the hitter. Point results are for their pair.',
        '仅双打。只计本人击球。得分按所属组合计算。')):null,
      !results&&rows.length?downloads:null,results,
      box('c-split',box('c-stack',map,speeds,rates),box('c-stack',suggestions(result),grouped,metrics)),
      nextBall(result),chains,drilldown));
    let drawn=[];
    const help=l('Select a dot to find nearby shots.','点击圆点定位附近的拍。');
    if(points.length)picker.append(small(help));
    canvas.setAttribute('aria-label',fields.find(([k])=>k===field)[1]+' · '+points.length+' / '+rows.length);
    canvas.onclick=e=>{
      const nearby=drawn.map(({xy:[x,y],row})=>({distance:Math.hypot(e.offsetX-x,e.offsetY-y),row}))
        .filter(item=>item.distance<=13).sort((a,b)=>a.distance-b.distance);
      picker.replaceChildren(nearby.length?clips(nearby.slice(0,6).map(item=>item.row)):small(help));
    };
    ctx.resize=()=>{drawn=heat(canvas,rows,field)||[];};ctx.resize();
  }

  function retest(plan) {
    if(!plan)return null;
    const reasons={
      ready:l('Comparable opportunities recorded','已有同类机会'),
      pending:l('Waiting for a later date','待后续场次'),
      date:l('Date unknown','日期未知'),
      earlier:l('Before baseline','基准日前'),
      sameDay:l('Same date','同日'),
      opponent:l('Opponent changed or unknown','对手不同或未知'),
      partner:l('Partner changed or unknown','搭档不同或未知'),
      surface:l('Surface changed or unknown','场地不同或未知'),
      scope:l('Session type differs or footage is selected','场次类型不同或为选段'),
      coverage:l('No judged group A shots yet','尚无可判 A 组来球'),
      changed:l('The baseline changed. Review and pin it again.','基准数据有变，请复核后重新固定。'),
      missing:l('Baseline unavailable. Check the local history library.','找不到基准场次，请检查本地历史库。'),
      question:l('The question needs review.','请复核此问题。'),
      baseline:l('Check the original group A evidence.','请检查基准场 A 组证据。')
    };
    const q=plan.question;
    const panel=box('c-box c-retest',row(heading(l('Saved retest','复测记录')),box('grow'),small(reasons[plan.status])),
      el('strong','',name(q.phase)+' · '+questions(l)[q.outcome]),line(name(q.field)+' · A '+display(q.field,q.value)+
      ' / B '+(q.against?display(q.field,q.against):l('Other known cases','其他已知情境'))));
    if(!plan.before)return panel;
    const pp=n=>n==null?'—':(n>0?'+':'')+n+l(' pp',' 个百分点');
    const headers=[l('Period','时段'),'A','B',l('Points','分数'),l('Context missing','情境未知'),l('Excluded A / B','未判 A / B')];
    const counts=x=>[ratio(x.a.rate),ratio(x.b.rate),x.points,x.unknownContext,x.a.missing+' / '+x.b.missing];
    const first=l('Baseline','基准')+' · '+plan.date+' · '+plan.title;
    const after=l('Later sessions · ','后续场次 · ')+plan.eligibleSessions;
    panel.append(table(headers,[{values:[first,...counts(plan.before)]},{values:[after,...counts(plan.later)]}]),
      line(l('Change from baseline','相对基准')+' · A '+pp(plan.changeAPP)+' / B '+pp(plan.changeBPP)+
      l(' · Pooled counts. Same opponent, surface and session type. A rate change alone cannot show what caused it.',
        ' · 汇总后续同对手、同场地类型、同类场次的计数。比例变化不能说明原因。')),
      line(l('The retest uses the saved question before any trend filters. To revise it, pin a new comparison.',
        '复测按原问题独立计算，不受下方趋势筛选影响。需要修改时，可在对照页重新固定。')));
    if(plan.sessions.length)panel.append(el('details','c-audit',
      el('summary','',l('Check eligible sessions','查看入选场次')+' · '+plan.eligibleSessions+' / '+plan.sessions.length),
      table([l('Date','日期'),l('Session','场次'),l('Included','是否纳入'),...headers.slice(1)],
        plan.sessions.map(s=>({values:[s.date,s.title,s.reason?reasons[s.reason]:l('Yes','是'),...counts(s)]})))));
    const here=[...plan.sessions, {...plan.before,match:plan.baseline}].find(a=>a.match===ctx.data.current.id);
    if(here?.a.rate.d)panel.append(small(l('This project · group A, examples and exceptions','本工程 · A 组例子及反例')),
      clips([...here.a.examples,...here.a.counterexamples]));
    return panel;
  }

  function profiles() {
    const draft=profileDraft??=structuredClone(ctx.data.record),fields=box('c-profile');
    const ids=new Map((ctx.data.roster||[]).map(p=>[p.id,p]));
    function input(title,value,change,type='text') {
      const node=el('input');node.type=type;node.value=value||'';node.oninput=()=>change(node.value.trim());
      return label(title,node);
    }
    for(const p of players) {
      const data=draft.profiles[p.id]??={id:'',name:p.name,hand:'unknown'};
      const id=input(l('Player ID','球员 ID'),data.id,v=>data.id=v);
      const nm=input(l('Name','姓名'),data.name,v=>data.name=v);
      const optional=k=>v=>{if(v)data[k]=v;else delete data[k];};
      const focus=input(l('Focus','训练重点'),data.focus,optional('focus'));
      const test=input(l('Retest','复测指标'),data.test,optional('test'));
      const hand=select(l('Hand','持拍手'),['unknown','left','right'].map(k=>[k,name(k)]),data.hand||'unknown',v=>data.hand=v);
      const existing=select(l('Known profiles','已有档案'),[['',l('Choose saved player','选择已有球员')],...[...ids].map(([k,v])=>[k,v.name+' · '+k])],'',v=>{
        if(!v)return;
        delete data.test;delete data.focus;delete data.followUp;Object.assign(data,structuredClone(ids.get(v)));
        id.lastChild.value=data.id;nm.lastChild.value=data.name;hand.value=data.hand||'unknown';
        focus.lastChild.value=data.focus||'';test.lastChild.value=data.test||'';ctx.changed();profiles();
      });
      fields.append(box('c-box',heading(p.name+' · '+p.id),doubles?small(project.players.find(team=>team.id===p.team)?.name):null,ids.size?existing:null,id,nm,label(l('Hand','持拍手'),hand),focus,test,
        data.followUp?button(l('Unpin retest','取消固定复测'),()=>{
          delete data.followUp;ctx.changed();profiles();
        },'link'):null));
    }
    const date=input(l('Match date','比赛日期'),draft.date,v=>draft.date=v||null,'date');
    const saveDraft=async publish=>{
      const record=structuredClone(draft);
      for(const p of players)if(!record.profiles[p.id]?.id)delete record.profiles[p.id];
      await save(record,publish);
      profileDraft=null;filters={};profiles();flash(l('Saved locally','已本地保存'));
    };
    fields.append(box('c-box',heading(l('Match details','比赛信息')),date,
      input(l('Surface','场地'),draft.surface,v=>draft.surface=v),
      label(l('Coverage','覆盖'),select(l('Coverage','覆盖'),['fragment','sample','full','practice'].map(k=>[k,name(k)]),draft.scope,v=>draft.scope=v)),
      row(button(l('Save','保存'),()=>ctx.run(()=>saveDraft(false)),'primary'),
        ctx.data.history?button(l('Save to history','存入历史'),()=>ctx.run(()=>saveDraft(true))):null)));
    const enabled=!!(ctx.data.history&&ctx.data.current.profiles[player]);
    const cache=ctx.cache;
    const reportData=cache.trendPlayer===player&&cache.trendData||report({
      ...ctx.data,cache,options:{player,history:enabled,trendsOnly:true}
    });
    Object.assign(cache,{trendPlayer:player,trendData:reportData});
    const canvas=el('canvas','c-trend'),all=reportData.timeline;
    const rateLabels={serveIn:l('Serve in','发球成功率'),miss:l('Non-serve misses','非发球失误率'),
      firstServeIn:l('First serves in','一发成功率'),secondServeIn:l('Second serves in','二发成功率'),
      returnIn:l('Returns made after contact','触球后接发成功率'),plusOneMiss:l('Serve +1 misses','发后第一拍失误率'),
      deep:l('Deep in-play balls','有效深球比例'),won:l('Points won with own contact · review','有本方球员触球 · 复核得分率'),
      pointWon:l('All points won · review','全部得分率 · 复核'),servePointWon:l('Service points won · review','发球分得分率 · 复核'),
      returnPointWon:l('Return points won · review','接发分得分率 · 复核'),broadcastWon:l('Points won · broadcast','得分率 · 转播'),
      followMiss:l('Miss on next own shot','本人下一拍失误'),followAttack:l('Attack on next own shot','本人下一拍主动'),
      followDefending:l('Defend on next own shot','本人下一拍被动'),
      defensiveReplies:l('Defensive replies','对手被动比例'),defendedIn:l('In play from defence','被动时有效回击')};
    const measures=[['overview',l('Serve and rally','发球和相持')],...Object.entries(rateLabels),
      ...reportData.metricNames.map(k=>[k,name(k)+' · P50'])];
    const picker=select(l('Trend measure','趋势指标'),measures,trendKey,v=>{trendKey=v;profiles();});
    const options=k=>[...new Set(all.map(s=>s[k]).filter(Boolean))].map(v=>[v,display(k,v)]);
    const filter=(k,label,v,change)=>select(label,[['',label],...options(k)],v,x=>{change(x);profiles();});
    if(!all.some(s=>s.scope===trendScope))trendScope='';
    if(!all.some(s=>s.surface===trendSurface))trendSurface='';
    if(!all.some(s=>s.opponentId===trendOpponent))trendOpponent='';
    if(!all.some(s=>s.partnerId===trendPartner))trendPartner='';
    const partner=doubles?select(l('All partners','全部搭档'),[['',l('All partners','全部搭档')],
      ...options('partnerId').map(([id])=>[id,display('partner',id)])],trendPartner,v=>{trendPartner=v;profiles();}):null;
    const opponent=select(l('All opponents','全部对手'),[['',l('All opponents','全部对手')],
      ...options('opponentId').map(([id])=>[id,display('opponent',id)])],trendOpponent,v=>{trendOpponent=v;profiles();});
    const series=all.filter(a=>(!trendSurface||a.surface===trendSurface)&&(!trendScope||a.scope===trendScope)&&
      (!trendOpponent||a.opponentId===trendOpponent)&&(!trendPartner||a.partnerId===trendPartner));
    const unit=trendKey==='overview'||Object.hasOwn(rateLabels,trendKey)?'%':
      metricUnit(trendKey);
    const keys=trendKey==='overview'?['serveIn','miss']:[trendKey];
    const metricLabel=k=>rateLabels[k]||name(k)+' · P50 ('+unit+')';
    canvas.setAttribute('aria-label',keys.map(metricLabel).join(' · '));
    const legend=row(...keys.map((k,i)=>el('span',i?'c-hit':'c-highlight','● '+metricLabel(k))),
      box('grow'),small(series.length+' / '+sessions(all.length)));
    const cell=(s,k)=>unit==='%'?ratio(s[k]):s.metrics[k].n?
      s.metrics[k].p50.toFixed(unit==='km/h'?0:2)+' · n='+s.metrics[k].n:'—';
    const list=table([l('Date','日期'),l('Match','比赛'),...doubles?[name('partner')]:[],l('Opponent','对手'),name('surface'),l('Scope','范围'),l('Shots','拍数'),...keys.map(metricLabel)],
      series.map(a=>({values:[a.date,a.title,...doubles?[a.partner]:[],a.opponent,name(a.surface),name(a.scope),a.shots,...keys.map(k=>cell(a,k))]})));
    root.replaceChildren(box('c-stack',ctx.readOnly?null:fields,line(ctx.collection?
      l('Selected clips only. Highlights cannot establish a performance trend.',
        '仅含选中的片段。集锦可帮助比较个案，无法证明能力变化。'):ctx.data.history?
      l('Reuse player IDs. Saving updates this match in local history. Media stays out.',
        '跨场沿用 ID。保存更新本场摘要，不含媒体。'):
      l('Project only. To enable history, launch the editor with --library FILE.','仅本工程。启动编辑器时指定 --library 文件路径可启用历史。')),
      row(...selector(profiles)),practiceEntry(ctx,player),retest(reportData.followUp),box('c-box',heading(l('Match trends','跨场趋势')),
      row(picker,partner,opponent,filter('surface',l('All surfaces','全部场地'),trendSurface,x=>trendSurface=x),
        filter('scope',l('All coverage','全部覆盖'),trendScope,x=>trendScope=x)),legend,canvas,
      line(doubles?l('Doubles only. Check the partner and opposing pair before comparing.','仅双打，比较前请核对搭档和对方组合。'):
        l('Singles · Equal session spacing · Gaps lack eligible shots.','仅单打 · 每场等距 · 无合格拍时断开。')),list,
      ...[...series].reverse().flatMap(s=>{
        const match=[ctx.data.current,...ctx.data.history||[]].find(m=>m.id===s.value);
        const p=Object.values(match.profiles).find(o=>o.id===ctx.data.current.profiles[player]?.id);
        return p?.focus||p?.test?[box('c-note',small(s.title),el('p','',p.focus),line(p.test))]:[];
      }))));
    ctx.resize=()=>trend(canvas,series,keys,unit);ctx.resize();
  }
  function section(next){
    if(['overview','court','rallies'].includes(next))view=next;
    return view;
  }
  return {analysis,profiles,compare,trace,overview:()=>{view='overview';},section,
    practice:()=>practicePage(ctx,player),clearDraft:()=>{profileDraft=null;}};
}
