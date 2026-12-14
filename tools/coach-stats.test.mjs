import test from 'node:test';
import assert from 'node:assert/strict';
import { report, dimensions, courtOptions } from '../skills/tennis-point-edit-review/scripts/local_web/coach-stats.mjs';

function fixture(id='one',side='A',date='2026-01-01'){
  const match={id,date,scope:'full',title:'Synthetic '+id,profiles:{[side]:{id:'alpha'}},rows:[]};
  const other=side==='A'?'B':'A';
  const shot=(i,n,phase,stroke,result,extras={})=>{
    const striker=phase==='return'?other:side;
    match.rows.push({id:i+'-'+n,match:id,pointId:'P'+i,t:i*10+n,viewId:'a',assetId:'a',side:'deuce',
      player:striker,opponent:striker===side?'beta':'alpha',profile:striker===side?'alpha':'beta',
      phase,stroke,result,surface:'hard',contactErrorSeconds:.02,...extras});
  };
  // Service attempts on six points. One let, a first fault, an ace and a
  // missing return. Keep a few deliberate blanks to test denominators.
  shot(1,1,'serve','serve','let',{attempt:1});
  shot(1,2,'serve','serve','fault',{attempt:1,won:true});
  shot(1,3,'serve','serve','ace',{attempt:2,bounce:[-.4,6],speed:130,speedMethod:'display',won:true});
  shot(2,1,'serve','serve','in',{attempt:1,bounce:[-3,5],speed:178,speedMethod:'radar',won:false});
  shot(2,2,'return','forehand','in',{replyTo:'2-1',bounce:[-2,10.5],feet:[1,-12.5],receiver:[-1,12],won:true});
  shot(2,3,'plusOne','backhand','forced',{replyTo:'2-2',height:1.5,feet:[2,-12.5],receiver:[-1,12],won:false});
  shot(3,1,'serve','serve','in',{attempt:1,bounce:[-2,6]});  // camera stops
  shot(4,1,'serve','serve','in',{attempt:1,won:true});
  shot(4,2,'return','backhand','unforced',{replyTo:'4-1',won:false});
  shot(5,1,'serve','serve','fault',{attempt:1,won:false});
  shot(5,2,'serve','serve','fault',{attempt:2,won:false});
  shot(6,1,'serve','serve','unknown',{});
  return match;
}
const run=(current,player='A',options={})=>report({current,options:{player,...options}});

test('graphics use replay offsets and serve coverage follows the source even with attempt filters',()=>{
  const m=fixture();
  const other=m.rows.find(s=>s.id==='2-1');
  Object.assign(other,{attempt:2,cardOffset:1.6,cardValue:81,cardKph:130.36,cardUnit:'mph',cardTiming:'flight',
    trialKph:124.5,paceGapKph:-5.86});
  const data=run(m,'A',{filters:{attempt:2}});
  assert.equal(data.summary.unmatchedSeconds,1);
  assert.equal(data.rows.find(s=>s.id==='2-1').cardT,22.6);
  const html=brief(data,{playerName:'Test'});
  assert.match(html,/without a reviewed first fault/);
  assert.match(html,/81 mph · 130.4/);
  assert.match(html,/-5.9/);
  assert.match(csv(data,{playerName:'Test'}),/modelMinusGraphicKph/);
  assert.equal(run(fixture()).summary.unmatchedSeconds,0);
});

test('tentative spin stays out of shot and reply classes, including linked history',()=>{
  const m=fixture();
  Object.assign(m.rows.find(s=>s.id==='2-1'),{spin:'flat',spinBasis:'tentative'});
  Object.assign(m.rows.find(s=>s.id==='4-1'),{spin:'slice',spinBasis:'reported'});
  Object.assign(m.rows.find(s=>s.id==='2-2'),{spin:'topspin'});
  const a=run(m),b=run(m,'B');
  assert.equal(a.summary.labelledSpin.n,1);
  assert.equal(a.summary.spinSources.tentative.n,1);
  assert.equal(a.rows.find(s=>s.id==='2-1').spin,'unknown');
  assert.equal(b.summary.spinSources.inferred.n,1);
  assert.equal(b.rows.find(s=>s.id==='2-2').incomingSpin,'unknown');
  assert.equal(run(m,'B',{filters:{incomingSpinBasis:'reported',incomingSpin:'slice'}}).summary.shots,1);
  assert.equal(run(m,'B',{filters:{incomingSpin:'flat'}}).summary.shots,0);
  const other=fixture('second','B','2026-01-02');
  assert.equal(report({current:other,history:[m],options:{player:'B',history:true,filters:{spin:'flat'}}}).summary.shots,0);
});

test('rebound numbers, methods and early replies use different denominators',()=>{
  const data=fixture();
  const mark=(id,fields)=>Object.assign(data.rows.find(r=>r.id===id),fields);
  mark('2-1',{rebound:1.55,reboundStage:'apex',reboundMethod:'estimated'});
  mark('2-2',{reboundStage:'rising',reboundMethod:'estimated'});
  mark('4-1',{rebound:.6,reboundStage:'apex',reboundMethod:'documented'});
  const s=run(data).summary;
  assert.equal(s.peakCoverage.n,2);
  assert.equal(s.metrics.rebound.n,2);
  assert.deepEqual(s.peakSources,{estimated:1,documented:1});
  assert.equal(s.onRise,1);
  assert.equal(run(data,'B').summary.afterPeak,2);
  const filtered=run(data,'B',{filters:{incomingStage:'afterPeak',incomingHeight:'high',incomingMethod:'estimated'}});
  assert.equal(filtered.summary.shots,1);
  assert.equal(filtered.summary.metrics.rebound.n,0);
  assert.equal(run(data,'A',{filters:{reboundMethod:'documented'}}).summary.metrics.rebound.p50,.6);
});

test('legal serves, known attempts, unknown and skipped returns use different denominators',()=>{
  const {summary:s}=run(fixture());
  assert.deepEqual(s.serveIn,{n:4,d:7,pct:57.1});
  assert.deepEqual(s.firstServeIn,{n:3,d:5,pct:60});
  assert.deepEqual(s.secondServeIn,{n:1,d:2,pct:50});
  assert.deepEqual(s.firstWon,{n:1,d:2,pct:50});
  assert.deepEqual(s.secondWon,{n:1,d:2,pct:50});
  assert.equal(s.lets,1);assert.equal(s.unknown,1);assert.equal(s.aces,1);
  assert.deepEqual(s.returned,{n:1,d:3,pct:33.3});
  assert.deepEqual(s.returnCoverage,{n:3,d:4,pct:75});
  assert.deepEqual(s.deepReplies,{n:1,d:1,pct:100});
  assert.deepEqual(s.mappedServes,{n:3,d:4,pct:75});
  for(const k of ['T','middle','wide'])assert.deepEqual(s.placements[k],{n:1,d:3,pct:33.3});
  assert.equal(s.miss.d,1);
  assert.deepEqual(s.won,{n:2,d:4,pct:50});
  assert.deepEqual(s.metrics.speed,{n:2,p10:134.8,p50:154,p90:173.2});
  assert.deepEqual(s.speedSources,{display:1,radar:1});
  assert.equal(s.metrics.flightMeanKph.n,0);
  assert.equal(s.metrics.clearance.p50,null);
});

test('linked context is computed before filtering and uses the current hitter axes',()=>{
  const shot=run(fixture(),'A',{filters:{phase:'plusOne'}}).rows[0];
  assert.equal(shot.incoming,'forehand');assert.equal(shot.incomingLane,'right');
  assert.equal(shot.incomingDepth,'deep');assert.equal(shot.serveAttempt,1);
  assert.equal(shot.setupZone,'wide');assert.equal(shot.contactBand,'high');
  const {summary,rows,patterns}=run(fixture(),'B',{filters:{incomingServe:'wide'}});
  assert.equal(summary.shots,1);assert.equal(summary.returnIn.n,1);
  assert.equal(summary.forcedReply.n,1);assert.deepEqual(rows[0].recovery,[1,-12]);
  assert.equal(rows[0].recoveryDistance,.5);assert.equal(rows[0].responseSeconds,1);
  assert.equal(patterns.length,0);
});

test('timed exchanges need two separate, checked time brackets and preserve the link otherwise',()=>{
  const m=fixture(),incoming=m.rows.find(s=>s.id==='2-2');
  const get=()=>run(m,'A',{filters:{phase:'plusOne'}});
  assert.equal(get().rows[0].incomingErrorSeconds,.04);
  assert.equal(get().rows[0].receiverDepth,null);
  assert.deepEqual(get().summary.timed,{n:1,d:1,pct:100});
  for(const x of [undefined,0,NaN,.98,1]){
    incoming.contactErrorSeconds=x;
    const a=get(),b=run(m,'B',{filters:{phase:'return'}});
    assert.equal(a.rows[0].incomingSeconds,null);
    assert.equal(b.rows[0].responseSeconds,null);
    assert.equal(a.summary.metrics.incomingSeconds.n,0);
    assert.deepEqual(a.summary.timed,{n:0,d:1,pct:0});
    assert.equal(a.rows[0].incomingDepth,'deep');
  }
});

test('across matches, use stable profiles and distinct point IDs, sorted by date',()=>{
  const cur=fixture('game2','B','2026-01-08'),previous=fixture('game1');
  const data=report({current:cur,history:[previous],options:{player:'B',history:true,filters:{opponent:'beta'}}});
  assert.deepEqual(data.timeline.map(m=>m.value),['game1','game2']);
  assert.equal(data.summary.points,12);
  assert.equal(data.summary.miss.d,2);
  assert.equal(data.summary.returnIn.d,0);
  assert.equal(data.summary.won.d,8);
  assert.throws(()=>report({current:cur,history:[cur],options:{player:'B',history:true}}),/Duplicate/);
  assert.throws(()=>report({current:cur,history:[],options:{player:'A',history:true}}),/library/);
});

test('errors across distinct points, same-scope comparisons, missing values and counterexamples',()=>{
  const current=fixture();current.rows=[];
  for(let i=0;i<10;i++){
    const deep=i<=3,bad=i<3||i===8;
    current.rows.push({match:current.id,id:'r'+i,pointId:'P'+i,player:'B',phase:'return',stroke:'forehand',
      result:'in',t:i*2,surface:'clay',bounce:i===9?null:[deep?-2:2,deep?10:7]});
    current.rows.push({match:current.id,id:'p'+i,pointId:'P'+i,player:'A',profile:'alpha',
      replyTo:'r'+i,phase:'plusOne',t:i*2+1,stroke:'backhand',result:bad?'error':'in',surface:'clay'});
  }
  const data=run(current);
  const p=data.patterns[0];
  assert.equal(p.value,'deep');assert.equal(p.points,4);assert.equal(p.missPoints,3);
  assert.equal(p.comparisonPoints,5);assert.equal(p.comparison.n,1);assert.equal(p.unknown,1);
  assert.equal(p.gapPP,55);
  assert.deepEqual(p.coincides,[{field:'incomingLane',value:'right'}]);
  assert.equal(p.counterexamples[0].pointId,'P3');
  assert.equal(p.examples.length,3);
  assert.equal(data.patterns.length,1);
  const cord=structuredClone(current);
  cord.rows[0].netTouch='possibleCord';
  cord.rows[2].netTouch='cord';
  const changed=run(cord);
  assert.equal(changed.summary.cordReplies,2);
  assert.equal(changed.patterns.length,0);
  assert.deepEqual(changed.summary.miss,data.summary.miss);
  const mixed=structuredClone(current);
  mixed.rows.forEach(s=>s.partner=s.t<8?'friend_1':'friend_2');
  assert.equal(run(mixed).patterns.length,0);
  mixed.rows.forEach(s=>s.partner='friend_1');
  assert.equal(run(mixed).patterns[0].partner,'friend_1');
  assert.equal(run(cord,'A',{filters:{incomingNet:'possibleCord'}}).rows[0].id,'p0');
  assert.equal(run(cord,'B',{filters:{netTouch:'cord'}}).rows[0].id,'r1');
  current.rows.forEach(s=>{if(s.t>7)s.surface='grass';});
  assert.equal(run(current).patterns.length,0);
  current.rows.forEach(s=>{s.surface='clay';s.pointId='P1';});
  assert.equal(run(current).patterns.length,0);
});

test('selection and filtering do not turn lack of evidence into zero percent',()=>{
  const cur=fixture();cur.scope='sample';
  assert.equal(run(cur).selective,true);
  const data=run(cur,'A',{filters:{stroke:'forehand'}});
  assert.equal(data.summary.shots,0);assert.equal(data.summary.miss.pct,null);
  assert.equal(data.summary.metrics.height.p90,null);assert.deepEqual(data.timeline,[]);
  assert.equal(new Set(dimensions).size,dimensions.length);
  for(const split of dimensions)assert.doesNotThrow(()=>run(cur,'A',{split}));
  for(const filters of [null,[],{x:'y'}]) assert.throws(()=>run(cur,'A',{filters}));
});

test('only current, cited, in-date coaching recommendations are shown',()=>{
  const current=fixture();
  const lessons=[{id:'one',player:'A',shots:['2-3'],comparisons:['4-1']},
    {id:'bad',player:'A',shots:['nonexistent']},{id:'other',player:'B',shots:['2-2']}];
  const opts={current,lessons,options:{player:'A'}};
  const out=report(opts);
  assert.equal(out.feedback.length,1);
  assert.equal(out.feedback[0].examples[0].t,23);
  assert.equal(out.feedback[0].contrast[0].pointId,'P4');
  assert.equal(report({...opts,outdated:['one']}).feedback.length,0);
});

test('a known link survives a missing stroke label and reports coverage separately',()=>{
  const m=fixture();
  const incoming=m.rows.find(s=>s.id==='2-2');
  incoming.stroke='unknown';
  const data=run(m,'A',{filters:{phase:'plusOne'}});
  assert.deepEqual(data.summary.linked,{n:1,d:1,pct:100});
  assert.equal(data.chains[0].sequence[0],'unknown');
  assert.equal(data.summary.metrics.incomingSeconds.p50,1);
  assert.deepEqual(data.summary.classifiedErrors,{n:1,d:1,pct:100});
  assert.equal(run(m,'B').summary.labelledStroke.n,1);
  assert.equal(run(m,'B').summary.labelledSpin.n,0);
  assert.equal(data.summary.defendedIn.pct,null);
});

test('serve-time return stance and contact stance use different clocks and relative axes',()=>{
  const m=fixture();
  Object.assign(m.rows.find(s=>s.id==='2-1'),{receiver:[-1,14.1]});
  Object.assign(m.rows.find(s=>s.id==='2-2'),{pressure:'defending'});
  const b=run(m,'B',{filters:{returnStart:'farBack'}});
  assert.equal(b.rows.length,1);
  assert.deepEqual(b.rows[0].waiting,[1,-14.1]);
  assert.equal(b.summary.metrics.startDepth.p50,2.215);
  assert.equal(b.summary.metrics.baseline.p50,.615);
  assert.equal(b.summary.metrics.movementToContact.p50,1.6);
  assert.equal(b.summary.defendedIn.pct,100);
  assert.deepEqual(run(m).summary.defensiveReplies,{n:1,d:1,pct:100});
});

test('removing a point drops all shots in both groups together',()=>{
  const m=fixture();
  m.rows=[];
  const add=(i,stroke,result)=>m.rows.push({match:m.id,id:'s'+m.rows.length,pointId:'P'+i,phase:'rally',
    player:'A',stroke,result,surface:'clay'});
  for(let i=1;i<=3;i++){
    add(i,'backhand',i===3?'in':'forced');
    add(i,'forehand',i===3?'unforced':'in');
  }
  add(1,'backhand','in');
  const p=run(m).patterns[0];
  assert.equal(p.sharedPoints,3);
  assert.equal(p.omitPoint.points,3);
  assert.equal(p.omitPoint.minPP,-16.7);
  assert.equal(p.omitPoint.maxPP,66.7);
});

test('a pooled contrast can reverse in every comparable match',()=>{
  function build(id,n1,x1,n0,x0){
    const m=fixture(id);m.rows=[];
    for(const [stroke,n,x] of [['forehand',n1,x1],['backhand',n0,x0]]){
      for(let i=0;i<n;i++){
        const tag=stroke+i;
        m.rows.push({match:id,pointId:tag,id:tag,phase:'rally',surface:'hard',t:m.rows.length,
          player:'A',profile:'alpha',stroke,result:i<x?'unforced':'in'});
      }
    }
    return m;
  }
  const cur=build('one',8,6,2,2), prev=build('two',2,0,8,2);
  const options={player:'A',history:true,compare:{phase:'rally',field:'stroke',
    value:'forehand',against:'backhand',outcome:'miss'}};
  const {comparison:q,patterns}=report({current:cur,history:[prev],options});
  assert.equal(q.gapPP,20);
  assert.equal(q.eligible,20);assert.equal(q.points,20);assert.equal(q.sparse,false);
  assert.equal(q.withinMatch.gapPP,-25);assert.equal(q.withinMatch.negative,2);
  assert.equal(q.withinMatch.reversed,true);
  assert.equal(patterns[0].withinMatch.reversed,true);
  assert.equal(q.a.examples.length,3);assert.equal(q.b.counterexamples.length,3);
  assert.ok(!('cases' in q.a));
  const one=build('three',10,10,0,0),two=build('four',0,0,10,0);
  const {comparison:q2}=report({current:one,history:[two],options});
  assert.equal(q2.withinMatch.matched,0);
  assert.equal(q2.gapPP,100);assert.equal(q2.withinMatch.gapPP,null);
  const {comparison:q3}=report({current:cur,history:[prev,one],options});
  assert.equal(q3.withinMatch.gapPP,-25);
  assert.equal(q3.withinMatch.shots,20);
  assert.equal(q3.withinMatch.total,3);
  assert.equal(q3.withinMatch.byMatch.find(m=>m.match==='three').gapPP,null);
});

test('defending, stretching and opponent reply questions isolate their own unknowns',()=>{
  const m=fixture();m.rows=[];
  for(let i=0;i<6;i++){
    const pointId='P'+i;
    m.rows.push({match:m.id,id:'r'+i,pointId,t:i*3,player:'B',phase:'return',stroke:'forehand',
      result:'in',bounce:i===5?null:[1,i<=1?10:i===2?7:4]});
    m.rows.push({match:m.id,id:'p'+i,pointId,player:'A',profile:'alpha',phase:'plusOne',stroke:'forehand',
      replyTo:'r'+i,t:i*3+1,pressure:['defending','neutral','neutral','neutral','unknown','defending'][i],
      balance:i===3?'stretched':'stable',result:['unknown','error','unforced','in','in','in'][i]});
    if(i===3||i===4)m.rows.push({match:m.id,id:'s'+i,pointId,t:i*3+2,player:'B',phase:'rally',
      stroke:'forehand',replyTo:'p'+i,pressure:i===3?'defending':'neutral',balance:i===3?'stretched':'stable',
      result:i===3?'forced':'in',bounce:i===4?[1,10]:null});
  }
  const query={phase:'plusOne',field:'incomingDepth',value:'deep',against:'short'};
  const ask=outcome=>run(m,'A',{compare:{...query,outcome}}).comparison;
  const d=ask('defending');
  assert.equal(d.eligible,6);assert.equal(d.other,1);assert.equal(d.unknownContext,1);
  assert.equal(d.a.rate.n,1);assert.equal(d.a.rate.d,2);assert.equal(d.b.rate.n,0);
  assert.equal(d.b.missing,1);assert.equal(d.gapPP,50);assert.equal(d.sparse,true);
  assert.equal(ask('stretched').b.rate.n,1);
  assert.equal(ask('miss').a.rate.d,1);
  assert.equal(ask('defensiveReply').a.rate.pct,null);
  assert.equal(ask('defensiveReply').b.rate.n,1);
  assert.equal(ask('stretchedReply').b.rate.n,1);
  assert.equal(ask('deepReply').b.rate.d,1);
  assert.equal(ask('shortReply').b.rate.n,0);
  const f=ask('forcedReply');
  assert.equal(f.gapPP,null);assert.equal(f.a.missing,2);assert.equal(f.b.rate.n,1);
  assert.equal(run(m,'B').summary.forcedReply.d,4);
  assert.equal(run(m,'B').summary.forcedReply.n,0);
});

test('known serve sides count faults and exclude lets, unsupported comparisons are rejected',()=>{
  const m=fixture();
  const query={phase:'serve',outcome:'miss',field:'attempt',value:1,against:'2'};
  const q=run(m,'A',{compare:query}).comparison;
  assert.equal(q.a.rate.n,2);assert.equal(q.a.rate.d,5);assert.equal(q.b.rate.n,1);
  assert.equal(q.unknownContext,1);assert.equal(q.a.missing,1);
  for(const extra of [{against:'1'},{value:'unknown'},{field:'serveZone'},{field:'result'},
    {field:'pressure',phase:'rally',outcome:'defending'},{phase:'constructor'},{outcome:'invalid'},
    {field:'attempt',outcome:'stretched'},{something:'typo'},{value:null}])
    assert.throws(()=>run(m,'A',{compare:{...query,...extra}}));
});

test('the angle guide bisects hypothetical target lines, mirrors both players and uses receiver axes',()=>{
  const hint=(f,r,depth=11.885)=>courtOptions(f,r,'rally','drive',depth);
  const a=hint([3,-13],[2,14]),b=hint([-3,13],[-2,-14]);
  assert.ok(a.offset<0&&Math.abs(a.offset-b.offset)<1e-7);
  assert.ok(Math.abs(a.mid[0]+b.mid[0])<1e-7);
  assert.equal(a.mid[1],14);
  const angle=p=>Math.atan2(p[0]-3,p[1]+13);
  assert.ok(Math.abs(angle(a.mid)-(angle(a.targets[0])+angle(a.targets[1]))/2)<1e-7);
  assert.ok(hint([3,-13],[2,14],6.4).mid[0]<a.mid[0]);
  assert.equal(hint([0,-11],[1,12]).offset,-1);
  for(const [f,r,ph,form] of [[[0,-11],[0,10],'serve','drive'],[[0,-10],[0,10],'rally','volley'],
    [[1,5],[2,-10],'rally','drive'],[[0,-12],[0,-11],'plusOne','drive'],[null,[0,-11],'rally','drive']])
    assert.equal(courtOptions(f,r,ph,form),null);
  const m=fixture();
  Object.assign(m.rows.find(s=>s.id==='2-3'),{form:'drive',feet:[0,-12],receiver:[-2,10],result:'in'});
  m.rows.push({match:m.id,id:'2-4',pointId:'P2',t:24,player:'B',phase:'rally',
    stroke:'forehand',replyTo:'2-3',result:'error',feet:[-1,-12]});
  const data=run(m,'B',{filters:{readyBand:'right'}});
  assert.equal(data.rows.length,1);
  assert.equal(data.rows[0].id,'2-4');
  assert.equal(data.summary.metrics.readyBaselineGap.p50,2);
  assert.equal(data.summary.metrics.readyServiceGap.p50,2);
});

test('a saved question compares later comparable dates, including missing outcomes without pooling opponents',()=>{
  function session(id,date,side='A') {
    const m=fixture(id,side,date),other=side==='A'?'B':'A';
    m.profiles[other]={id:'beta'};m.surface='hard';m.baselineKey=id;
    return m;
  }
  const first=session('first','2026-01-01'),second=session('second','2026-01-08','B');
  const question={phase:'plusOne',field:'incomingDepth',value:'deep',against:'middle',outcome:'miss'};
  const pin={player:'alpha',baseline:'first',key:'first',question};
  second.profiles.B.followUp=pin;
  second.rows.find(s=>s.phase==='plusOne').result='in';
  const previous=session('prev','2025-12-29'),sameDay=session('same','2026-01-01');
  const clay=session('clay','2026-01-31');clay.surface='clay';
  const practice=session('other','2026-02-14');practice.scope='practice';
  const undated=session('undated',null);
  const opponent=session('opponent','2026-01-14');opponent.profiles.B.id='gamma';
  const unknown=session('unknown','2026-02-15');unknown.rows.find(s=>s.phase==='plusOne').result='unknown';
  const all=[clay,previous,sameDay,practice,opponent,undated,first,unknown];
  const check=()=>report({current:second,history:all,options:{player:'B',history:true,
    filters:{phase:'serve'}}}).followUp;
  const x=check();
  assert.equal(x.status,'ready');assert.equal(x.eligibleSessions,2);
  assert.deepEqual(x.sessions.map(s=>s.reason),['earlier','sameDay',null,'opponent','surface','scope',null,'date']);
  assert.deepEqual(x.before.a.rate,{n:1,d:1,pct:100});
  assert.deepEqual(x.later.a.rate,{n:0,d:1,pct:0});assert.equal(x.later.a.missing,1);
  assert.equal(x.changeAPP,-100);assert.equal(x.changeBPP,null);
  assert.equal(run(second,'B').followUp.status,'missing');
  first.baselineKey='edited';
  assert.equal(check().status,'changed');
  first.baselineKey='first';pin.question.field='arbitrary';
  assert.equal(check().status,'question');
});

test('compact reports can seed a retest while browser cache honours filters, player switches and new data',()=>{
  const m=fixture();
  m.profiles.B={id:'beta'};m.surface='hard';m.baselineKey='a'.repeat(64);
  const cache={};
  const compare={phase:'serve',outcome:'miss',field:'attempt',value:1};
  const options={player:'A',compare,compact:true};
  const result=report({current:m,cache,options});
  const q={...compare,value:'1',against:null};
  assert.deepEqual(result.retestProposal,{question:q,player:'alpha',baseline:'one',key:m.baselineKey});
  assert.equal(result.rows,undefined);
  assert.deepEqual(result.summary,run(m).summary);
  const filtered=report({current:m,cache,options:{...options,filters:{attempt:'1'}}});
  assert.equal(filtered.retestProposal,undefined);
  assert.equal(filtered.summary.shots,6);
  assert.equal(report({current:m,cache,options:{player:'B'}}).summary.shots,2);
  assert.equal(report({current:fixture('new'),cache,options}).timeline[0].value,'new');
});

function pairSession(id,date){
  const profiles={A1:{id:'alpha',name:'A'},A2:{id:'mate',name:'X'},
    B1:{id:'foe2',name:'Y'},B2:{id:'foe1',name:'Z'}};
  const shot=(player,index,phase,values)=>({match:id,id:String(index),pointId:'P1',date,t:index,
    replyTo:index>1?String(index-1):undefined,team:player[0],player,profile:profiles[player].id,
    surface:'hard',phase,result:'in',won:player[0]==='A',...values});
  const rows=[
    shot('A1',1,'serve',{stroke:'serve',side:'ad',attempt:1,bounce:[3.5,5],feet:[-2,-12],
      positions:{A1:[-2,-12],A2:[3,-2],B1:[3,14],B2:[-2,4]}}),
    shot('B1',2,'return',{stroke:'forehand',feet:[-3,-12],bounce:[4.8,10],
      positions:{A1:[1,11],A2:[-2,3],B1:[-3,-12],B2:[2,-4]}}),
    shot('A2',3,'plusOne',{stroke:'forehand',feet:[2,-9],form:'drive',bounce:[-5,9.5],
      positions:{A1:[-1,-11],B1:[1,12],B2:[-3,4],A2:[2,-9]}}),
    shot('B2',4,'rally',{stroke:'backhand',feet:[2,-3],result:'forced',positions:{A1:[1,7]}})
  ];
  return {id,date,profiles,rows,surface:'hard',scope:'full',baselineKey:id,
    teams:{A1:'A',A2:'A',B1:'B',B2:'B'}};
}

test('partner poach retains serve context, actual hitter and independent movement anchors',()=>{
  const m=pairSession('first','2026-01-03');
  const x=run(m,'A2');
  assert.equal(x.summary.shots,1);
  assert.equal(x.summary.won.pct,100);
  assert.equal(x.rows[0].previousOwn,'unknown');
  assert.equal(x.rows[0].previousDepth,'unknown');
  assert.equal(x.rows[0].setupZone,'wide');
  assert.equal(x.rows[0].thirdHitter,'serverPartner');
  assert.equal(x.rows[0].incomingDepth,'deep');
  assert.equal(x.rows[0].depth,'deep');
  assert.equal(x.rows[0].movementToContact,6);
  assert.equal(x.rows[0].recoveryDistance,null);
  assert.deepEqual(x.rows[0].receiver,[-3,4]);
  assert.equal(x.timeline[0].opponentId,'foe1+foe2');
  assert.equal(x.timeline[0].partnerId,'alpha');
  assert.equal(run(m,'B1').rows[0].startDepth,14-11.885);
  assert.deepEqual(run(m,'A1').rows[0].recovery,[-1,-11]);
  assert.equal(run(m,'B2').rows[0].readyBaselineGap,null);
  assert.equal(run(m,'B2').rows[0].previousOwn,'unknown');
  m.rows[2].player='A1';
  assert.equal(run(m,'A1').rows[1].thirdHitter,'server');
  assert.equal(run(m,'A1').rows[1].previousOwn,'serve');
});

test('a retest requires the same partner and opposing pair, regardless of order',()=>{
  const ref=pairSession('first','2026-01-01');
  const current=pairSession('later','2026-01-08');
  const change=pairSession('change','2026-01-17');
  change.profiles.A2.id='other';
  [current.profiles.B1,current.profiles.B2]=[current.profiles.B2,current.profiles.B1];
  const question={phase:'serve',field:'side',value:'ad',outcome:'miss',against:null};
  const pin=run(ref,'A1',{compare:question}).retestProposal;
  assert.deepEqual(pin,{player:'alpha',baseline:ref.id,key:ref.id,question});
  current.profiles.A1.followUp=pin;
  const output=report({current,history:[fixture(),ref,change],options:{player:'A1',history:true}});
  assert.equal(output.summary.shots,3);
  assert.equal(output.followUp.eligibleSessions,1);
  assert.deepEqual(output.followUp.sessions.map(s=>s.reason),[null,'partner']);
  assert.equal(report({current:fixture(),history:[ref],options:{player:'A',history:true}}).timeline.length,1);
});

import {brief,csv} from '../skills/tennis-point-edit-review/scripts/local_web/coach-brief.mjs';

test('print and CSV use the filtered population and local aliases, even when players swap ends',()=>{
  const current=fixture('private-1'),older=fixture('private-2','B','2025-02-01');
  current.profiles.B={id:'beta',name:'<Rival> "one"'};
  older.profiles.A={id:'beta',name:'=HYPERLINK("unsafe")'};
  const options={player:'A',filters:{phase:'plusOne'},history:true,split:'opponent'};
  const data=report({current,history:[older],options});
  const settings={...options,playerName:'\t =1+2,<script>bad</script>',edited:true};
  const page=brief(data,settings);
  const file=csv(data,settings);
  assert.equal(data.summary.shots,2);
  assert.equal(data.baseCount,20);
  assert.match(page,/2 \/ 20/);
  assert.match(page,/&lt;script&gt;/);
  assert.match(page,/&lt;Rival&gt; &quot;one&quot;/);
  assert.match(page,/S1 · V1 · P2 \/ 2-3/);
  assert.match(page,/Edited clip times/);
  assert.doesNotMatch(page,/<script/i);
  assert.equal(file.charCodeAt(0),0xfeff);
  const [header,a,b,end]=file.slice(1).split('\r\n');
  assert.equal(end,'');
  assert.match(header,/"serveLaunchKph","speedMethod"/);
  assert.match(header,/"flightMeanKph"/);
  assert.match(a,/^"S1","2025-02-01"/);
  assert.match(a,/"'\t =1\+2,<script>bad<\/script>"/);
  assert.match(a,/"'=HYPERLINK\(""unsafe""\)"/);
  assert.match(a,/"2","-12\.5"/);
  assert.match(b,/"edited","P2","2-3","2-2"/);
  assert.doesNotMatch(file+page,/private-|alpha|beta|Synthetic/);
  assert.throws(()=>brief(data,{...settings,lessons:true}),/unfiltered/);
  assert.match(brief(data,{...settings,language:'zh-CN'}),/触拍高度/);
});

test('comparison brief keeps exclusions, names, cases and counterexamples without private notes',()=>{
  const current=fixture('private');
  const options={player:'A',compare:{phase:'serve',outcome:'miss',field:'attempt',value:1,against:2}};
  const data=report({current,options});
  data.feedback.push({title:'private thoughts'});
  const page=brief(data,{...options,playerName:'Player'});
  assert.match(page,/A · observed/);
  assert.match(page,/B · counterexample/);
  assert.match(page,/S1 · V1 · P1 \/ 1-3 · 00:13.00/);
  assert.match(page,/Eligible 9/);
  assert.match(page,/Unknown condition 1/);
  assert.match(page,/Fewer than three/);
  assert.doesNotMatch(page,/private/);
  const filtered=run(current,'A',{filters:{phase:'net'}});
  assert.match(brief(filtered),/No matching reviewed shots/);
  assert.equal(csv(filtered,{}).split('\r\n').length,2);
});

test('a three-shot decision belongs to the first hitter and survives initiator filters',()=>{
  const m=fixture();
  const select=(filters,compare)=>run(m,'A',{filters,compare});
  const initial=select({phase:'serve'}),x=initial.continuations;
  assert.deepEqual(x.states,{notLive:5,endedOnShot:1,continued:1,replyMissing:1,endedOnReply:1});
  assert.equal(x.shots,1);
  assert.equal(x.points,1);
  assert.deepEqual(x.groups[0].followMiss,{n:1,d:1,pct:100});
  assert.equal(x.groups[0].followDefending.pct,null);
  const shot=id=>m.rows.find(s=>s.id===id);
  Object.assign(shot('2-2'),{pressure:'defending',form:'drive'});
  Object.assign(shot('2-3'),{pressure:'attacking'});
  const query={phase:'serve',field:'responsePressure',value:'defending',outcome:'followAttack'};
  const data=select({phase:'serve'},query);
  assert.equal(data.comparison.unknownContext,8);
  assert.deepEqual(data.comparison.a.rate,{n:1,d:1,pct:100});
  assert.equal(data.comparison.a.examples[0].followId,'2-3');
  assert.equal(data.comparison.a.examples[0].responseId,'2-2');
  const page=brief(data,{playerName:'Athlete',filters:{phase:'serve'}});
  assert.match(page,/2-1 · 00:21.00 → 2-2 · 00:22.00 → 2-3 · 00:23.00/);
  assert.equal(select({followPressure:'attacking'}).rows[0].responseLane,'right');
  let group=select({phase:'serve'},{...query,outcome:'followMiss'}).comparison.a;
  assert.deepEqual(group.rate,{n:1,d:1,pct:100});
  assert.throws(()=>select({},{...query,field:'followResult'}),/unavailable/);
  assert.throws(()=>select({},{...query,outcome:'defensiveReply'}),/unavailable/);
  // Terminal on reply stays separate. Third-shot result and pressure are independent.
  shot('2-3').result='unknown';
  assert.equal(select({phase:'serve'},query).comparison.a.rate.n,1);
  assert.equal(select({phase:'serve'},{...query,outcome:'followMiss'}).comparison.a.missing,1);
  m.rows=m.rows.filter(r=>r.id!=='2-3');
  assert.equal(select({phase:'serve'}).continuations.states.followMissing,1);
});

test('three-shot comparisons avoid net deflections and distinguish partner interventions',()=>{
  const m=pairSession('first','2026-01-03');
  assert.equal(run(m,'A1').continuations.states.partnerTook,1);
  const before=run(m,'B1').summary;
  assert.equal(before.followMiss.pct,null);
  m.rows[3].player='B1';m.rows[3].profile='foe2';
  const filter={filters:{phase:'return'}};
  const get=()=>run(m,'B1',filter);
  assert.equal(get().summary.followMiss.n,1);
  for(const i of [1,2]){
    m.rows[i].netTouch=i===1?'cord':'possibleCord';
    assert.equal(get().continuations.states.netChanged,1);
    assert.equal(get().rows[0].followId,undefined);
    assert.equal(get().summary.followMiss.d,0);
    delete m.rows[i].netTouch;
  }
  m.rows[2].result='unknown';
  assert.equal(get().continuations.states.replyMissing,1);
  assert.equal(get().rows[0].followResult,'unknown');
});

test('tested shifts withhold unstable groups while preserving observations and independent rates',()=>{
  const m=fixture(),q=k=>m.rows.find(s=>s.id===k);
  const serve=q('2-1'),ret=q('2-2'),third=q('2-3');
  Object.assign(serve,{bounce:[-2.7,6.35],bounceShift:[.12,.17],placement:'edge',
    receiver:[1,11.93],receiverShift:[.03,.2],rebound:1.42,reboundRange:[1.32,1.53]});
  Object.assign(ret,{bounce:[1.38,10.4],bounceShift:[.08,.36],contact:[-1, -12],contactXRange:[-1.2,-.7],
    feet:[1,-11.86],feetShift:[.05,.1]});
  Object.assign(third,{height:.61,heightRange:[.35,.84],marginRange:[.48,.6]});
  const filtered=(who,k)=>run(m,who,{filters:{phase:k}});
  const a=filtered('A','serve'),b=filtered('B','return'),c=filtered('A','plusOne');
  assert.equal(a.rows.find(s=>s.id==='2-1').serveZone,'unknown');
  assert.equal(a.summary.mappedServes.n,3);
  assert.equal(a.summary.zoneCoverage.n,2);
  assert.equal(a.summary.placements.wide.d,2);
  assert.equal(a.summary.nearLines,1);
  assert.equal(a.summary.deepReplies.n,1);
  const hit=b.rows.find(s=>s.id==='2-2');
  for(const field of ['incomingServe','incomingHeight','returnStart','lane','position','direction'])
    assert.equal(hit[field],'unknown',field);
  assert.equal(hit.depth,'deep');
  assert.equal(b.summary.deep.n,1);
  assert.equal(c.rows[0].incomingLane,'unknown');
  assert.equal(c.rows[0].incomingDepth,'deep');
  assert.equal(c.rows[0].setupZone,'unknown');
  assert.equal(c.summary.metrics.height.p50,.61);
  assert.equal(c.rows[0].contactBand,'unknown');
  assert.equal(c.summary.bandCoverage.d,1);
  assert.equal(c.summary.bandCoverage.n,0);
  const text=csv(c,{});
  assert.match(text,/"contactHeightMLow","contactHeightMHigh"/);
  assert.match(text,/"0.35","0.84","0.48","0.6"/);
  assert.match(brief(c,{}),/Height band known/);
  // Crossing the service line changes a three-way label. The binary
  // deep question is still settled and must keep this return.
  ret.bounce=[1,6.38];
  const d=filtered('A','serve');
  assert.equal(d.summary.deepReplies.d,1);
  assert.equal(d.summary.deepReplies.n,0);
  assert.equal(d.rows.find(s=>s.id==='2-1').responseDepth,'unknown');
  const compare=outcome=>run(m,'A',{compare:{phase:'serve',field:'attempt',value:1,outcome}}).comparison;
  assert.equal(compare('deepReply').a.rate.d,1);
  assert.equal(compare('shortReply').a.rate.d,0);
  ret.bounce=[1,9.1];
  assert.equal(compare('deepReply').a.rate.d,0);
  assert.equal(compare('shortReply').a.rate.d,1);
  assert.equal(filtered('B','return').summary.deep.d,0);
  assert.equal(filtered('B','return').summary.deepCoverage.d,1);
});

test('secure court thirds keep their own orientation across linked shots',()=>{
  const m=fixture(),q=k=>m.rows.find(s=>s.id===k);
  Object.assign(q('2-1'),{bounce:[-3.99,6.39],bounceShift:[.08,.5],placement:'edge',
    receiver:[1,14.4],receiverShift:[.05,.2],rebound:1.62,reboundRange:[1.51,1.79]});
  Object.assign(q('2-2'),{bounce:[1.98,9.8],bounceShift:[.25,.28],contact:[-1.3,-12],contactXRange:[-1.5,-1.1]});
  const rows=run(m).rows,ret=run(m,'B').rows[0];
  assert.equal(ret.incomingServe,'wide');
  assert.equal(ret.returnStart,'farBack');
  assert.equal(ret.incomingHeight,'high');
  assert.equal(ret.direction,'cross');
  assert.equal(ret.lane,'right');
  assert.equal(rows.find(s=>s.id==='2-1').responseLane,'left');
  assert.equal(rows.find(s=>s.id==='2-3').incomingLane,'left');
});

import {pointCsv} from '../skills/tennis-point-edit-review/scripts/local_web/coach-brief.mjs';
test('roles include a returner with no hit, ledger calls are independent and filters never add points',()=>{
  const current=fixture();
  current.points=[
    {pointId:'P1',server:'A',winner:'A'},
    {pointId:'P2',server:'A',winner:'B',broadcast:'B',method:'announcement'},
    {pointId:'P3',server:'A',chart:'B'},
    {pointId:'P4'},
    {pointId:'P5',server:'B'},
    {pointId:'P6',server:'A'},
    {pointId:'=row',server:'B',winner:'B'}
  ];
  const a=run(current,'A'),b=run(current,'B');
  assert.equal(a.points.points,7);
  assert.equal(a.points.won.d,3);
  assert.equal(a.points.unresolved,4);
  assert.equal(a.points.byShot,false);
  assert.equal(a.points.broadcast.pct,0);
  assert.equal(a.points.chart.pct,0);
  assert.equal(a.points.withoutStrike,1);
  assert.equal(a.points.serving.won.pct,50);
  assert.equal(b.points.returning.won.pct,50);
  assert.equal(b.points.returning.points,4);
  assert.equal(b.points.chart.pct,100);
  assert.equal(b.points.broadcast.pct,100);
  assert.equal(b.points.unknown.points,1);
  assert.equal(b.timeline[0].pointWon.n,2);
  const b2=run(current,'B',{filters:{phase:'return'}});
  assert.equal(b2.points.byShot,true);
  assert.equal(b2.points.points,b2.summary.points);
  assert.equal(b2.points.returning.won.pct,100);
  const file=pointCsv(a,{playerName:'A'});
  assert.match(file,/wonReview","wonBroadcast","wonChart"/);
  assert.match(file,/"'=row"/);
  assert.equal(file.split('\r\n').length,9);
  assert.match(brief(b,{playerName:'Returner'}),/Won · chart/);
});

test('team role and session scope survive lineup changes, missing ledgers, and sessions with no stroke',()=>{
  const d=pairSession('doubles','2026-03-01');
  d.points=[{pointId:'only',server:'B',winner:'A'}];
  for(const side of ['A1','A2'])assert.equal(run(d,side).points.returning.won.pct,100);
  const old=fixture('old','B'),legacy=fixture('ancient'),current=fixture();
  old.rows=[];
  old.surface='clay';
  old.points=[{pointId:'x',server:'B',winner:'B'}];
  current.points=[{pointId:'x',server:'B',winner:'B'}];
  const select=filters=>report({current,history:[legacy,old,d],options:{history:true,player:'A',filters}});
  const all=select({});
  assert.equal(all.timeline.length,3);
  assert.equal(all.points.missing,1);
  assert.equal(all.points.won.pct,50);
  assert.equal(all.points.returning.won.n,0);
  assert.equal(all.points.serving.won.n,1);
  const clay=select({surface:'clay'});
  assert.equal(clay.timeline.length,1);
  assert.equal(clay.summary.shots,0);
  assert.equal(clay.points.points,1);
  assert.equal(clay.points.won.n,1);
  assert.equal(clay.points.missing,0);
  assert.equal(clay.points.byShot,false);
  assert.match(brief(clay),/Won · review/);
  assert.equal(select({surface:'clay',stroke:'forehand'}).points.points,0);
});

test('paired flight and bounce times respect overlapping error windows and incoming shots',()=>{
  const m=fixture();
  const serve=m.rows.find(s=>s.id==='2-1'),reply=m.rows.find(s=>s.id==='2-2');
  serve.toBounceSeconds=.65;
  reply.toBounceSeconds=.75;
  const get=()=>run(m,'A').rows.find(s=>s.id===serve.id);
  assert.equal(get().responsePostSeconds,.35);
  assert.equal(get().responsePostErrorSeconds,.04);
  assert.equal(get().responsePreErrorSeconds,.04);
  assert.equal(get().followPostSeconds,.25);
  assert.equal(get().followErrorSeconds,.04);
  assert.equal(run(m,'B').rows.find(s=>s.id===reply.id).incomingPreSeconds,.65);
  assert.equal(run(m,'B').rows.find(s=>s.id===reply.id).incomingPostSeconds,.35);
  for(const x of [null,.04,.03,.96,1.1]){
    serve.toBounceSeconds=x;
    assert.equal(get().responsePostSeconds,undefined);
    assert.equal(get().responsePreSeconds,undefined);
    assert.equal(get().responseSeconds,1);
  }
  serve.toBounceSeconds=.5;
  delete reply.contactErrorSeconds;
  assert.equal(get().responseSeconds,null);
  assert.equal(get().responsePostSeconds,undefined);
  assert.equal(get().followPostSeconds,undefined);
});

test('opening exits retain early endings and do not count a missing third shot as a lost opportunity',()=>{
  const m=fixture();
  const anchors=()=>run(m,'A',{filters:{phase:'serve'}}).windows;
  let a=anchors()[0];
  assert.equal(a.shots,9);
  assert.equal(Object.values(a.exits).reduce((x,y)=>x+y),9);
  assert.equal(a.exits.finished,1);
  assert.equal(a.exits.faultOrLet,4);
  assert.equal(a.exits.unseen,3);
  assert.equal(a.judged,0);
  const reply=m.rows.find(s=>s.id==='2-2'),third=m.rows.find(s=>s.id==='2-3');
  reply.pressure='defending';third.pressure='attacking';
  a=anchors().find(x=>x.context==='pressuredReply');
  assert.equal(a.attack.pct,100); // state at contact, even if the next ball was missed
  assert.equal(a.stableAttack.d,0);
  third.balance='stretched';
  assert.equal(anchors()[1].stableAttack.pct,0);
  reply.netTouch='possibleCord';
  assert.equal(anchors()[0].exits.deflection,1);
  assert.equal(anchors()[1].attack.d,0);
  const d=pairSession('d','2026-04-01');
  assert.equal(run(d,'A1').windows[0].exits.partnerTook,1);
});

import {peers} from '../skills/tennis-point-edit-review/scripts/local_web/coach-tactics.mjs';
test('comparison order depends on the start, never the reply or later outcomes',()=>{
  const one={match:'first',point:1,id:'a',isServe:false,phase:'rally',stroke:'forehand',
    pressure:'neutral',position:'inside',balance:'moving',incoming:'backhand',
    surface:'hard',scope:'practice',opponent:'alpha'};
  const rows=[{...one,id:'same-point'},{...one,point:2,stroke:'backhand'},
    {...one,point:3,match:'second',opponent:'other'},
    {...one,point:4,id:'b',incoming:'forehand',result:'winner'},
    {...one,point:5,id:'c',position:'unknown',result:'unforced'},
    {...one,point:6,id:'d',match:'second',result:'in',responsePressure:'defending'}];
  const eligible=()=>peers(one,rows).pool.map(x=>x.row.id);
  assert.deepEqual(eligible(),['d','c','b']);
  rows[5].responsePressure='attacking';
  rows[4].result='winner';
  rows[4].windowExit='finished';
  rows[3].result='unknown';
  assert.deepEqual(eligible(),['d','c','b']);
  assert.deepEqual(peers(one,rows).pool[2].different,['incoming']);
  assert.ok(peers(one,rows).pool[1].missing.includes('position'));
  rows[5].partner='new';
  assert.deepEqual(eligible(),['c','b']);
  const x=fixture();
  const serves=run(x,'A',{filters:{phase:'serve'}}).rows;
  assert.equal(peers(serves[0],serves).pool.every(p=>p.row.point!==serves[0].point&&
    p.row.attempt===serves[0].attempt&&p.row.side===serves[0].side),true);
  assert.deepEqual(peers(serves.at(-1),serves).pool,[]);
});

import {stepCsv} from '../skills/tennis-point-edit-review/scripts/local_web/coach-brief.mjs';

test('sparse supports distinguish time from navigation and never turn a miss into a reply',()=>{
  const m=fixture();
  const landing={player:'B',kind:'split',xy:[1.7,12],shift:[.05,.2],sameTeam:false,
    offset:.18,elapsed:.18,bound:.061,status:'mapped'};
  m.rows.find(s=>s.id==='1-3').footwork=[landing]; // ace
  m.rows.find(s=>s.id==='2-1').footwork=[landing,{...landing,kind:'push',offset:.41,elapsed:.41}];
  m.rows.find(s=>s.id==='4-1').footwork=[{...landing,offset:.03,elapsed:undefined,xy:undefined,shift:undefined,status:'unstable'}];
  const r=run(m,'B');
  assert.deepEqual(r.rows[0].splitLanding,[-1.7,-12]);
  assert.deepEqual(r.rows[0].splitLandingShift,[.05,.2]);
  assert.equal(r.rows[0].splitErrorSeconds,.061);
  assert.equal(r.rows[1].splitLanding,undefined);
  assert.equal(r.rows[1].splitSeconds,null);
  assert.equal(r.summary.metrics.splitSeconds.p50,.18);
  assert.equal(r.summary.splitSeen.n,2);
  assert.equal(r.summary.splitSeen.d,2);
  assert.equal(r.summary.splitTimed.n,1);
  const a=run(m,'A');
  assert.equal(a.summary.observedSteps.n,3);
  assert.equal(a.summary.splitSeen.n,0);
  const file=stepCsv(a,{playerName:'=River'});
  assert.equal(file.trim().split('\n').length,5);
  assert.match(file,/"'=[^"]+"/);
  assert.match(file,/"1-3","13","serve"/);
  assert.match(file,/"split","41.03","","0.061","unstable"/);
  assert.equal(stepCsv(r,{playerName:'Sky'}).trim().split('\n').length,1);
});

test('same receiver only on a doubles split, no inferred partner landing',()=>{
  const m=pairSession('test','2026-03-04');
  m.rows[0].footwork=[{player:'B2',kind:'split',offset:.15,elapsed:.15,xy:[0,4],sameTeam:false,status:'mapped'}];
  assert.equal(run(m,'B1').summary.splitSeen.n,0);
  assert.equal(run(m,'B2').summary.splitSeen.n,0);
  m.rows[0].footwork.push({player:'B1',kind:'split',offset:.24,elapsed:.24,xy:[3,14],sameTeam:false,status:'mapped'});
  assert.equal(run(m,'B1').summary.splitSeen.n,1);
  assert.equal(run(m,'B2').summary.splitSeen.n,0);
});

test('a second bounce is separate from a reply, placement and point result',()=>{
  const data=fixture();
  const before=run(data);
  const edited=data.rows.find(x=>x.id==='3-1');
  Object.assign(edited,{bounceOffset:.41,secondOffset:1.22,secondPosition:'mapped',secondBounce:[0,14.5],
    secondSeconds:1.22,secondErrorSeconds:.08,secondPostSeconds:.81,secondPostErrorSeconds:.08});
  const c=run(data),row=c.rows.find(x=>x.id==='3-1');
  assert.equal(row.secondT,32.22);
  assert.equal(row.bounceT,31.41);
  assert.equal(row.responseSeconds,null);
  assert.equal(row.windowExit,'unseen');
  assert.equal(row.returned,null);
  for(const k of ['linked','timed','timedBounce','returned','returnCoverage','points','won','nearLines','placements'])
    assert.deepEqual(c.summary[k],before.summary[k]);
  assert.equal(c.summary.metrics.responseSeconds.n,before.summary.metrics.responseSeconds.n);
  assert.equal(c.summary.metrics.secondSeconds.p50,1.22);
  assert.equal(c.summary.metrics.secondPostSeconds.p50,.81);
  assert.equal(c.summary.timedSecondBounce.n,1);
  const text=csv(c,{});
  assert.match(text,/secondBounceVideoSeconds/);
  assert.match(text,/hitToSecondBounceSeconds/);
  assert.match(brief(c,{}),/Timed \/ visible second bounces/);
  delete edited.secondSeconds;delete edited.secondPostSeconds;
  assert.deepEqual(run(data).summary.timedSecondBounce,{n:0,d:1,pct:0});
});

test('pair drop shots across wings by form and visible context',()=>{
  const a={phase:'rally',stroke:'forehand',form:'drop',point:'one',match:'same',pressure:'attacking'};
  const b={...a,point:'two',stroke:'backhand',secondOffset:1.9};
  const c={...b,point:'three',stroke:'forehand',form:'drive'};
  const shared=peers(a,[a,b,c,{...b,pressure:'unknown'}]);
  assert.deepEqual(shared.required,['form']);
  assert.equal(shared.pool.length,1);
  assert.equal(shared.pool[0].row,b);
  assert.deepEqual(shared.pool[0].different,['stroke']);
  assert.equal(peers({...b,secondOffset:null},[a]).pool.length,1);
});

import {rallyStarts,bounceContrast} from '../skills/tennis-point-edit-review/scripts/local_web/coach-tactics.mjs';

test('within-rally alignment includes other phases but only linked contacts by this player',()=>{
  const m=fixture();
  const noHit=m.rows.find(s=>s.id==='1-3');
  const start=m.rows.find(s=>s.id==='2-1');
  const prev=m.rows.find(s=>s.id==='2-2');
  const last=m.rows.find(s=>s.id==='2-3');
  const measure=()=>{
    const rows=run(m).rows;
    const a=rows.find(x=>x.id===start.id),b=rows.find(x=>x.id===last.id);
    return [rallyStarts(a,rows,m),rallyStarts(b,rows,m),b,a];
  };
  assert.deepEqual(measure()[0].map(x=>x.id),[last.id]);
  assert.deepEqual(measure()[1].map(x=>x.id),[start.id]);
  assert.deepEqual(rallyStarts(noHit,run(m).rows,m),[]);
  assert.deepEqual(rallyStarts(measure()[2],run(m).rows,{...m,id:'other'}),[]);
  const other={...measure()[2],match:'other'};
  assert.deepEqual(rallyStarts(measure()[3],[other],m),[]);
  prev.footwork=[{player:'B',xy:[3,-3]},{player:'A',xy:[-2,12]},{player:'A',status:'unstable'}];
  prev.bounceOffset=.62;
  const [,,b,a]=measure();
  assert.deepEqual(b.incomingBounce,[2,-10.5]);
  assert.deepEqual(b.incomingSteps,[[2,-12]]);
  assert.equal(b.incomingBounceT,22.62);
  assert.equal(a.responseBounceT,b.incomingBounceT);
  assert.equal(b.incomingPreSeconds,undefined); // navigation mark only
  prev.assetId='second';
  assert.deepEqual(measure()[0],[]);
  prev.assetId=start.assetId;
  delete last.replyTo;
  assert.deepEqual(measure()[0],[]);
  assert.deepEqual(measure()[1],[]);
  assert.equal(measure()[2].incomingBounceT,null);
});

test('follow chains through partners without comparing different players or separate points',()=>{
  const m=pairSession('pair','2026-04-01');
  const served=run(m,'A1').rows[0];
  assert.deepEqual(rallyStarts(served,run(m,'A2').rows,m),[]);
  const first=m.rows.find(x=>x.id===served.id);
  const longer=[first];
  for(const [i,player] of ['B2','A2','B1','A1'].entries())longer.push({...first,id:'extra'+i,
    player,phase:'rally',t:first.t+i+1,replyTo:longer.at(-1).id});
  m.rows=longer.reverse();
  const own=run(m,'A1').rows;
  assert.deepEqual(rallyStarts(served,own,m).map(x=>x.id),['extra3']);
});

test('bounce comparison uses matching endpoints and respects both uncertainty limits',()=>{
  const values=(prefix,a,b)=>({[prefix+'PreSeconds']:a,[prefix+'PreErrorSeconds']:.07,
    [prefix+'PostSeconds']:b,[prefix+'PostErrorSeconds']:.08});
  for(const [prefix,id] of [['response',3],['second',4],['incoming',6],['follow',7]]){
    const a=values(prefix,1.35,.44),b=values(prefix,.86,.46);
    const [before,after]=bounceContrast(a,b,id);
    assert.ok(Math.abs(before.delta-.49)<1e-7);
    assert.equal(before.bound,.14);
    assert.equal(before.overlap,false);
    assert.ok(Math.abs(after.delta+.02)<1e-7);
    assert.equal(after.overlap,true);
    assert.equal(bounceContrast(a,b,5),null);
    assert.equal(bounceContrast(a,{},id),null);
    assert.equal(bounceContrast(a,{...b,[prefix+'PreErrorSeconds']:null},id),null);
    assert.equal(bounceContrast(a,values(prefix,1.21,.6),id).every(v=>v.overlap),true);
  }
  assert.equal(bounceContrast(values('response',1,.7),values('second',1,.7),3),null);
});

import {address,notation,spatial,pressureChange,transfers,rally as playByPlay,boundsText,replayBounds}
  from '../skills/tennis-point-edit-review/scripts/local_web/coach-zones.mjs';

test('a band can retain one axis without inventing a depth or switching ends twice',()=>{
  const s={regions:{feet:[[-6,-4.2],[-13,-12]],contact:[[-4.4,-3.8],[-12,-9.8]],bounce:[[2,2.1],[5.95,6.48]]}};
  assert.deepEqual(notation(s),{
    feetCell:'A0',feetZone:'LB',feetLane:'L',
    contactCell:'??',contactZone:'LB',contactLane:'L',
    bounceCell:'D?',bounceZone:'R?',bounceLane:'R'
  });
  assert.equal(address(s,'feet',true).code,'E9');
  assert.equal(address(s,'bounce',true).code,'B?');
  for(const part of [{placement:'conflict'},{miss:'net'},{regions:{bounce:[[1,1],[0,2]]}},
    {regions:{bounce:[[NaN,1],[2,3]]}},{regions:{bounce:[[1,-2],[2,3]]}}]){
    assert.equal(address({...s,...part},'bounce').broad,'??');
  }
  assert.equal(notation({feet:[1,-8],contact:[1,-7],bounce:[3,9]}).feetCell,'??');
});

test('replay keeps camera coordinates, reports outward limits, and never recovers disputed dots',()=>{
  const contact=[[-2.13,-1.42],[10.29,14.18]],feet=[[-1,-.9],[11,13]],bounce=[[1,3],[-8,-6]];
  const d={regions:{feet,bounce,contact},feet:[-1,12],bounceStatus:'conflict'};
  assert.deepEqual(replayBounds(d),[{field:'contact',band:contact}]);
  assert.deepEqual(replayBounds(d,true),[{field:'feet',band:feet},{field:'contact',band:contact}]);
  assert.equal(boundsText(contact),'x -2.2…-1.4   y 10.2…14.2 m');
  assert.deepEqual(replayBounds({...d,flight:{path:[]}}),[]);
  assert.deepEqual(replayBounds({regions:{feet:[],contact:[[-2,1],[-8,-9]],bounce:[[0,1],[-31,-3]]}}),[]);
  assert.equal(boundsText(null),'—');
});

test('counts are shot-based, the score rate is de-duplicated by session and point in each cell',()=>{
  const s={pointId:'1',match:'m',result:'in',won:true,responsePressure:'defending',
    regions:{contact:[[1.8,2],[-12,-11.7]],bounce:[[-3,-2],[7,8]]}};
  const rows=[s,{...s,netTouch:'possibleCord'},{...s,result:'let'},
    {...s,result:'fault',match:'q',won:false},{...s,pointId:'2',won:undefined,result:'unknown'},
    {...s,pointId:'3',won:false,result:'error',miss:'net'}].map(r=>({...r,...notation(r)}));
  const {origin,landing,route}=spatial(rows,'contact','cell');
  assert.equal(origin.seen,0);
  assert.equal(origin.total,5);
  assert.equal(origin.unplaced.length,5);
  const lb=landing.lookup.get('B7');
  assert.equal(lb.shots,4);
  assert.equal(lb.points,3);
  assert.equal(lb.unresolved,1);
  assert.deepEqual(lb.won,{n:1,d:2,pct:50});
  assert.equal(lb.miss.n,1);
  assert.equal(lb.miss.d,3);
  assert.equal(lb.press.n,1);
  assert.equal(lb.press.d,1);
  assert.equal(route.seen,4);
  assert.deepEqual(route.lookup.get('LR').list,lb.list);
  assert.equal(landing.unplaced[0].miss,'net');
  assert.equal(spatial(rows).origin.lookup.get('RB').miss.n,2);
  const conflict=spatial([rows[0],{...rows[0],won:false}]);
  assert.equal(conflict.landing.all.won.d,0);
});

test('serves, ends, gaps and partners stay visible but do not create advantage shifts',()=>{
  const m=fixture();
  const s=m.rows.find(s=>s.id==='2-1');
  const t=m.rows.find(s=>s.id==='2-2');
  const u=m.rows.find(s=>s.id==='2-3');
  s.pressure='neutral';t.pressure='attacking';u.pressure='defending';
  t.regions={contact:[[-3,-2],[-14,-13]],bounce:[[0,.1],[9.4,10]]};
  const q=run(m);
  assert.equal(q.transfers.rated,1);
  assert.equal(q.transfers.moves[0].key,'neutral→defending');
  assert.equal(q.transfers.changes[0].key,'lostGround');
  const a=q.rows.find(r=>r.id==='2-1');
  assert.equal(pressureChange({...a,pressure:'unknown'}),'unknown');
  assert.equal(pressureChange({...a,followState:'partnerTook'}),'unknown');
  assert.equal(pressureChange({...a,followPressure:'attacking'}),'gainedGround');
  assert.equal(pressureChange({...a,followPressure:'neutral'}),'heldGround');
  assert.equal(transfers([...q.rows,a]).points,1);
  let chain=playByPlay(m,a);
  assert.deepEqual(chain.map(k=>k.connected),[false,true,true]);
  assert.deepEqual(chain.map(k=>k.view),['neutral','defending','defending']);
  assert.equal(chain[1].code,'D9 → C1');
  assert.deepEqual(playByPlay(fixture('other'),a),[]);
  delete u.replyTo;
  m.rows.reverse();
  chain=playByPlay(m,a);
  assert.deepEqual(chain.map(k=>k.connected),[false,true,false]);
  assert.equal(run(m).transfers.rated,0);
  m.teams={A:'A1',P:'A1',B:'B1'};u.player='P';
  assert.equal(playByPlay(m,a)[2].side,true);
  assert.deepEqual(playByPlay(m,m.rows.find(s=>s.id==='1-1')).map(c=>c.connected),[false,false,false]);
});

test('one moving player at a time and signs from that player’s own end',()=>{
  const m=fixture(), at=id=>m.rows.find(q=>q.id===id);
  const step=(player,x,offset)=>({player,kind:'support',offset,elapsed:offset,bound:.06,xy:[x,12],shift:[.2,.18]});
  const prepare={state:'travelling',player:'A',direction:'right',action:'turns',toward:'left',offset:.4,elapsed:.4,bound:.08};
  Object.assign(at('2-1'),{feet:[-2,-12],feetShift:[.15,.3]});
  Object.assign(at('2-2'),{responseMove:prepare,receiverShift:[.22,.31],toBounceSeconds:.61,
    footwork:[step('A',-.6,.29),step('A',.8,.47),step('A',1,.55),step('B',3,.57),step('A',2.7,.89)]});
  Object.assign(at('2-3'),{feet:[-2,-12.5],feetShift:[.17,.25]});
  const shot=()=>run(m,'A').rows.find(s=>s.id==='2-3');
  const a=shot();
  assert.equal(a.returnX,3);assert.equal(a.returnXShift,.37);
  assert.equal(a.chaseX,-3);assert.equal(a.chaseXShift,.39);
  assert.equal(a.returnSeconds,1);
  assert.equal(a.supportChange,'oppositeSide');
  assert.equal(a.ownAtHit,'right');assert.equal(a.ownAction,'turns');assert.equal(a.ownActionDirection,'left');
  assert.equal(a.actionToContactSeconds,.6);assert.equal(a.actionToContactErrorSeconds,.12);
  assert.equal(a.ownActionT,22.4);
  assert.equal(a.preBounceX,-1.8);
  assert.equal(a.preBounceMarkT,22.47);assert.equal(a.wideMarkT,22.47);
  const b=run(m,'B');
  assert.equal(b.summary.movingAtHit.n,1);assert.equal(b.summary.timedAction.n,1);
  assert.equal(b.rows[0].movingPlayer,'A');
  assert.equal(b.rows[0].actionT,22.4);assert.equal(b.rows[0].opponentAction,'turns');
  assert.equal(b.rows[0].actionDirection,'left');
  assert.match(csv(b,{playerName:'Sky'}),/observedOpponentSlot/);
  at('2-3').feet[0]=2.4;assert.equal(shot().supportChange,'sameSide');
  at('2-3').feet[0]=2.2;assert.equal(shot().supportChange,'unknown');
  delete at('2-2').receiverShift;
  assert.equal(shot().wideMarkT,undefined);assert.equal(shot().chaseX,undefined);
  assert.equal(shot().actionToContactSeconds,.6);
});

test('motion marker can survive a missing clock, an overlapping window or an unreturned serve',()=>{
  const m=fixture();
  const move={state:'waiting',player:'B',action:'starts',toward:'forward',offset:.94,elapsed:.94,bound:.08};
  for(const id of ['1-3','2-1'])m.rows.find(q=>q.id===id).responseMove=move;
  const r=()=>run(m,'B').rows[0];
  assert.equal(r().actionToContactSeconds,undefined);
  assert.equal(r().ownActionT,21.94);
  const stats=run(m,'A');
  assert.equal(stats.summary.opponentPreparation.n,2);
  assert.equal(stats.summary.movingAtHit.n,0);
  assert.equal(stats.summary.timedAction.n,2);
  assert.equal(stats.rows.find(q=>q.id==='1-3').responseSeconds,null);
  delete move.elapsed;
  assert.equal(run(m,'A').summary.timedAction.n,0);
  assert.equal(r().ownAction,'starts');
  assert.equal(r().actionToContactSeconds,undefined);
  delete m.rows.find(q=>q.id==='2-2').replyTo;
  assert.equal(r().ownAction,'unknown');
});

test('observing the other receiver in doubles cannot mark this returner’s state',()=>{
  const m=pairSession('test','2026-03-04');
  m.rows[0].responseMove={state:'adjusting',player:'B2',action:'starts',toward:'left',offset:.29,elapsed:.29,bound:.08};
  assert.equal(run(m,'B1').rows[0].ownAtHit,'unknown');
  m.rows[0].responseMove.player='B1';
  assert.equal(run(m,'B1').rows[0].ownAtHit,'adjusting');
});

test('range-only evidence remains filterable but cannot fill any metric or point estimate',()=>{
  const m=fixture(),s=m.rows.find(s=>s.id==='2-1');
  Object.assign(s,{netInterval:[.22,.78],impactInterval:[1.6,2.4],netWindow:[.27,.42],flightStatus:'span'});
  const data=run(m,'A',{filters:{netSource:'localTrace'}});
  assert.equal(data.rows.length,1);
  assert.equal(data.rows[0].impactSource,'impactRay');
  assert.equal(data.rows[0].contactBand,'unknown');
  for(const key of ['clearance','height','flightMeanKph'])assert.equal(data.summary.metrics[key].n,0);
  assert.equal(data.summary.trajectory.n,0);
  assert.equal(data.summary.netIntervals.n,1);
  assert.equal(data.summary.impactIntervals.n,1);
  assert.equal(run(m,'A',{filters:{impactSource:'fittedArc'}}).rows.length,1);
  const [header,line]=csv(data,{playerName:'Court'}).split('\r\n').map(q=>q.split(','));
  const value=k=>line[header.indexOf('"'+k+'"')];
  assert.equal(value('contactRayHeightMLow'),'"1.6"');
  assert.equal(value('crossingAfterImpactSecondsHigh'),'"0.42"');
  assert.equal(value('localMarginMHigh'),'"0.78"');
  assert.equal(value('netMarginM'),'""');
});
