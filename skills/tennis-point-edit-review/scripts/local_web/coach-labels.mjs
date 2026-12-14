// Shared vocabulary for the dashboard, offline replay and printable reports.
export function stamp(t) {
  const n=Math.round(t*100);
  return String(Math.floor(n/6000)).padStart(2,'0')+':'+(n%6000/100).toFixed(2).padStart(5,'0');
}
export const ratio=r=>r.d?r.n+'/'+r.d+' · '+r.pct+'%':'—';
export const measure=(x,unit=' m')=>Number.isFinite(x)?x.toFixed(2)+unit:'—';
export const position=p=>p?p.slice(0,2).map(n=>n.toFixed(1)).join(', ')+' m':'—';
const labels={
  impactSource:'触拍高度依据',netSource:'过网余量依据',localTrace:'局部球心时段',impactRay:'触拍视线',fittedArc:'拟合球路',
  opponentAtHit:'触拍时对方状态',opponentAction:'对方随后动作',ownAtHit:'对方触拍时本人状态',ownAction:'本人随后动作',
  supportChange:'横移方向对照',sameSide:'两段同向',oppositeSide:'两段反向',returnX:'回位横向位移',chaseX:'来球横向位移',
  actionToContactSeconds:'本人动作至触拍',wideMarkSeconds:'首个可见横移超一米的支撑',
  waiting:'站定',adjusting:'小步调整',splitAir:'分腿腾空',travelling:'移动中',forward:'向前',backward:'后退',
  starts:'起动',continues:'继续移动',turns:'改变方向',brakes:'制动',
  feetZone:'站位区域',contactZone:'触拍区域',bounceZone:'落地区域',
  feetCell:'站位格',contactCell:'触拍格',bounceCell:'落地格',
  feetLane:'站位方向',contactLane:'触拍方向',bounceLane:'落地方向',
  pressureChange:'本人局面变化',gainedGround:'转主动',lostGround:'转被动',heldGround:'不变',
  support:'支撑',split:'分腿落地',brake:'制动支撑',push:'蹬地',noError:'像素误差未知',
  splitSeconds:'来球触拍到本人分腿落地',splitLanding:'来球后本人分腿落地位置',
  secondSeconds:'触拍至二次落地',secondPostSeconds:'首跳至二次落地',
  windowExit:'下一拍局面或提前结束',finished:'本拍制胜',replyError:'回击失误',missed:'本拍失误',replyWinner:'回击制胜',
  deflection:'疑似擦网',unseen:'不足以判断',faultOrLet:'发球失误或重发',
  arrival:'到位状态',spacing:'挥拍空间',set:'已站定',braking:'制动中',running:'持续跑动',jammed:'被挤压',free:'有空间',reaching:'够球',
  responseArrival:'对方回击到位状态',responseSpacing:'对方回击挥拍空间',followArrival:'本人再击到位状态',followSpacing:'本人再击挥拍空间',
  incomingPreSeconds:'来球至落地',incomingPostSeconds:'来球落地至触拍',responsePreSeconds:'本拍至落地',responsePostSeconds:'落地至对方回击',followSeconds:'对方回击至本人再击',
  responseLane:'回击横区',responseForm:'回击打法',followState:'连续三拍状态',followPhase:'本人再击阶段',followStroke:'本人再击动作',
  followResult:'本人再击结果',followBalance:'本人再击状态',followPressure:'本人再击局面',
  notLive:'起始拍未确认有效',endedOnShot:'起始拍结束',replyMissing:'回击缺失或未判',endedOnReply:'对手回击结束',
  followMissing:'下一拍缺失',partnerTook:'搭档接手',netChanged:'前两拍可能擦网',continued:'本人再次击球',
  unmapped:'此帧未标定',
  partner:'搭档',thirdHitter:'第三拍击球者',serverPartner:'发球者的搭档',server:'发球者',
  readyBaselineGap:'准备站位偏移 · 底线目标 ≈',readyServiceGap:'准备站位偏移 · 发球线目标 ≈',readyBand:'准备位置与角平分线',between:'中间或不确定',
  linked:'已关联前拍',incomingSeconds:'来球两拍间隔',movementToContact:'来球期间位移',startDepth:'接发起点距底线后方',returnStart:'接发起始站位',farBack:'底线后超过两米',
  landingX:'有效落点横向',contactX:'估计触拍横向',contactY:'估计触拍纵向',contactAhead:'触拍相对脚下前后',
  target:'起始发球区',previousDepth:'上一拍深度',previousDirection:'上一拍横区',incomingPressure:'来球局面',responseStroke:'对方回球动作',responseBalance:'对方回球状态',
  endResult:'复核结果',won:'得分',lost:'失分',scipy:'缺拟合依赖',
  flightMeanKph:'拟合段平均速度',setupZone:'前序发球区',serveAttempt:'前序发次',responseDepth:'回击深度',flightStatus:'三维状态',estimated:'已估算',off:'未启用',camera:'缺机位标定',unstable:'不稳定',residual:'误差较大',span:'时间不足',samples:'样本不足',placement:'落点检查',mapped:'已映射',edge:'近线',conflict:'有冲突',display:'场内显示屏',status:'状态',candidate:'候选',reviewed:'已核',excluded:'不纳入',end:'场地端',near:'近端',far:'远端',
  phase:'阶段',serve:'发球',return:'接发',plusOne:'发球后第一拍',rally:'相持',net:'网前',unknown:'未判',
  stroke:'击球',forehand:'正手',backhand:'反手',overhead:'高压',tweener:'胯下击球',spin:'旋转',flat:'平击',slice:'切削',kick:'上旋侧跳发球',topspin:'上旋',
  spinBasis:'旋转来源',incomingSpinBasis:'来球旋转来源',tentative:'待核（不计）',inferred:'推断',reported:'另有说明',measured:'仪器测量',
  depthSource:'触拍纵深依据',serveDepth:'发球纵深假设',feet:'支撑脚',
  form:'打法',drive:'抽击',volley:'截击',halfVolley:'半截击',drop:'放短',lob:'挑高',smash:'高压',
  result:'结果',in:'有效',winner:'制胜',ace:'ACE',forced:'受迫失误',unforced:'非受迫失误',error:'失误未分类',fault:'发球失误',let:'重发',
  miss:'失误方向',long:'出底线',wide:'外角',pressure:'击球局面',attacking:'主动',neutral:'均势',defending:'被动',
  netTouch:'触网情况',incomingNet:'来球触网情况',possibleCord:'疑似擦网',cord:'擦网',clear:'未碰网',interrupted:'可能碰网',
  balance:'击球状态',stable:'稳定',stretched:'伸展救球',moving:'移动中',side:'发球区',deuce:'平分区',ad:'占先区',
  confidence:'把握',low:'低',medium:'中',high:'高',attempt:'发次',serveZone:'发球落区',middle:'中间',outside:'边界外',
  depth:'落点深度',deep:'深区',short:'浅区',lane:'落点横区',left:'左',right:'右',centre:'中间',direction:'线路',cross:'斜线',line:'直线',
  contactBand:'触拍高度',waist:'中等',incoming:'来球动作',incomingSpin:'来球旋转',incomingDepth:'来球深度',incomingLane:'来球横区',
  incomingHeight:'来球反弹高度',incomingServe:'来球发球区',previousOwn:'上一拍动作',response:'对方回球结果',responsePressure:'对方回球局面',
  incomingStage:'来球反弹阶段',incomingMethod:'来球反弹依据',reboundStage:'本拍反弹阶段',reboundMethod:'本拍反弹依据',
  afterPeak:'过顶点后',apex:'可见区间有顶点',rising:'上升期',documented:'另有记录',
  position:'站位',behind:'底线后',inside:'底线内',opponent:'对手',match:'比赛',scope:'覆盖范围',surface:'场地',speedMethod:'球速依据',
  full:'全场',sample:'选段',fragment:'片段',practice:'练习',hard:'硬地',grass:'草地',clay:'红土',carpet:'地毯',other:'其他',
  height:'估计触拍高度',rebound:'反弹顶点',clearance:'估计过网余量',speed:'发球初速',baseline:'距底线后方',receiverDepth:'接发站位距底线后方',
  landingDepth:'有效落点距网',responseSeconds:'至回球触拍',recoveryDistance:'两次触拍间位移',
  shoes:'鞋声',hit:'触拍声',bounce:'落地',voice:'人声',crowd:'观众',commentary:'解说',endpoint:'端点',joint:'联合模型',partial:'部分轨迹',radar:'雷达',
  nearL:'近底线左',nearR:'近底线右',nearC:'近底线中点',farL:'远底线左',farR:'远底线右',farC:'远底线中点',
  nearDL:'近双打左',nearDR:'近双打右',farDL:'远双打左',farDR:'远双打右',
  nearSL:'近发球线左',nearSR:'近发球线右',nearT:'近发球线中点',farSL:'远发球线左',farSR:'远发球线右',farT:'远发球线中点',
  leftTop:'左柱顶',leftFoot:'左柱底',strapTop:'网带顶',strapFoot:'网带底',rightTop:'右柱顶',rightFoot:'右柱底'
};
const english={flightMeanKph:'Mean flight speed ≈',setupZone:'Serve before return',serveAttempt:'Incoming serve number',responseDepth:'Reply depth',plusOne:'Serve +1',in:'In play',forced:'Forced error',unforced:'Unforced error',error:'Error · unclassified',
  thirdHitter:'Third-ball hitter',serverPartner:'Server’s partner',
  impactSource:'Height source',netSource:'Margin source',localTrace:'Local track',impactRay:'Contact ray',fittedArc:'Fitted flight',
  opponentAtHit:'Opponent at contact',opponentAction:'Opponent action',ownAtHit:'Me at their contact',ownAction:'My action',
  supportChange:'Lateral pattern',sameSide:'Same direction',oppositeSide:'Opposite directions',
  returnX:'Lateral recovery',chaseX:'Lateral move to contact',
  actionToContactSeconds:'My action to contact',wideMarkSeconds:'First marked support over 1 m across',
  waiting:'Set',adjusting:'Adjusting',splitAir:'Split in air',travelling:'Moving',forward:'Forward',backward:'Backward',
  starts:'Starts',continues:'Continues',turns:'Changes direction',brakes:'Brakes',
  feetZone:'Stance zone',contactZone:'Contact zone',bounceZone:'Landing zone',
  feetCell:'Stance cell',contactCell:'Contact cell',bounceCell:'Landing cell',
  feetLane:'Stance lane',contactLane:'Contact lane',bounceLane:'Landing lane',
  pressureChange:'Pressure change',gainedGround:'Improved',lostGround:'Worsened',heldGround:'Unchanged',
  support:'Support',split:'Split landing',brake:'Braking plant',push:'Push off',noError:'Missing pixel error',
  splitSeconds:'Incoming hit to own split landing',splitLanding:'Own split landing after incoming hit',
  secondSeconds:'Hit to second bounce',secondPostSeconds:'Between bounces',
  windowExit:'Next situation or earlier ending',finished:'Winner on opening shot',replyError:'Reply error',missed:'Opening miss',
  replyWinner:'Reply winner',deflection:'Possible net cord',unseen:'Incomplete or unclear',faultOrLet:'Fault or let',
  arrival:'Footwork at impact',spacing:'Swing space',set:'Set',braking:'Braking',running:'Still running',free:'Room to swing',
  responseArrival:'Replier footwork',responseSpacing:'Reply swing space',followArrival:'Next own footwork',followSpacing:'Next own swing space',
  incomingPreSeconds:'Previous contact to bounce',incomingPostSeconds:'Bounce to contact',responsePreSeconds:'Contact to bounce',responsePostSeconds:'Bounce to reply',followSeconds:'Reply to next own shot',
  responseLane:'Reply lane',responseForm:'Reply technique',followState:'Sequence status',followPhase:'Next own phase',
  followStroke:'Next own stroke',followPressure:'Next own pressure',followBalance:'Next own balance',followResult:'Next own result',
  notLive:'Opening shot unconfirmed or invalid',endedOnShot:'Ended on opening shot',replyMissing:'Reply missing or unjudged',
  endedOnReply:'Ended on reply',followMissing:'Third contact missing',partnerTook:'Partner took over',
  netChanged:'Possible net cord in first two',continued:'Same hitter continued',
  spinBasis:'Spin source',incomingSpinBasis:'Incoming spin source',tentative:'Tentative (excluded)',inferred:'Inferred',reported:'Reported',measured:'Instrumented',
  depthSource:'Contact depth source',serveDepth:'Serve depth assumption',feet:'Planted feet',
  readyBaselineGap:'Ready offset · deep targets ≈',readyServiceGap:'Ready offset · short targets ≈',
  readyBand:'Ready position vs angles',between:'Between or close',
  netTouch:'Net contact',incomingNet:'Incoming net contact',possibleCord:'Possible net cord',cord:'Net cord',clear:'Clear of net',interrupted:'Possible net contact',
  incomingSeconds:'Time from previous hit',movementToContact:'Displacement before impact',startDepth:'Return start behind baseline',returnStart:'Return start',farBack:'Over 2 m back',
  ace:'Ace',receiverDepth:'Returner behind baseline',baseline:'Behind baseline',clearance:'Net margin ≈',height:'Contact height ≈',
  speed:'Serve launch',rebound:'Rebound apex',responseSeconds:'Time to reply',recoveryDistance:'Recovery displacement',
  landingDepth:'In-play depth from net',previousOwn:'Previous own stroke',incomingHeight:'Incoming rebound',
  incomingStage:'Taken on rise / after peak',incomingMethod:'Incoming rebound source',
  reboundStage:'Rebound phase',reboundMethod:'Rebound source',afterPeak:'After peak',apex:'Peak in view',rising:'On the rise',documented:'Documented',
  nearL:'Near singles left',nearR:'Near singles right',farL:'Far singles left',farR:'Far singles right',
  nearC:'Near centre mark',farC:'Far centre mark',nearSL:'Near service left',nearSR:'Near service right',
  farSL:'Far service left',farSR:'Far service right',nearDL:'Near doubles left',nearDR:'Near doubles right',
  farDL:'Far doubles left',farDR:'Far doubles right',nearT:'Near service T',farT:'Far service T',
  strapFoot:'Strap foot',strapTop:'Strap top',leftFoot:'Left post foot',leftTop:'Left post top',rightFoot:'Right post foot',rightTop:'Right post top',
  position:'Position',contactBand:'Contact band',attempt:'Serve number',responsePressure:'Reply pressure',miss:'Miss direction',
  target:'Original service side',previousDirection:'Previous own lane',previousDepth:'Previous own depth',
  contactAhead:'Contact ahead of feet ≈',landingX:'Landing x',contactX:'Contact x ≈',contactY:'Contact y ≈',
  endResult:'Point result',flightStatus:'Flight status',responseStroke:'Reply stroke',responseBalance:'Reply balance',
  waist:'Mid',cross:'Crosscourt',line:'Down the line',net:'Net',unknown:'Unknown'};
export function strings(lang) {
  const l=(en,zh)=>lang==='zh'?zh:en;
  function name(k) {
    if(k==null) return '—';
    const raw=String(k);
    const en=Object.hasOwn(english,k)?english[k]:raw.replace(/([a-z])([A-Z])/g,(_,a,b)=>a+' '+b.toLowerCase()).replace(/^./,s=>s.toUpperCase());
    return l(en,Object.hasOwn(labels,k)?labels[k]:raw);
  }
  return {l,name};
}

export function drillsFor(l) {
    return {
      return:l('Alternate two return positions against the same serve. Aim deep through the middle. Compare playable returns out of ten from each start.',
        '同类发球下交替测试两种接发站位，回深中路。每种站位各十次，比能进入相持的次数。'),
      plusOne:l('Have a partner return deep. Play the next ball crosscourt with margin. Count how often you reach a fourth shot across ten points.',
        '让对方回深，发后第一拍留出余量打斜线。十次中记录能否进入第四拍。'),
      rally:l('Recreate the incoming ball ten times. Try a higher crosscourt reply and recover toward the available angles. Compare errors with ten usual replies.',
        '重现这种来球十次，试更高的斜线回球并按对手可用角度回位，与十次习惯回球比较失误。'),
      net:l('Repeat ten approach and first-volley pairs to a large target. Compare first-volley misses with your normal target.',
        '重复十组随球上网与第一截击，扩大目标区。与原目标比较第一截击失误。'),
      serve:l('Alternate a larger service-box target and the usual target on the same side and attempt. Count legal serves out of ten each.',
        '在同一区、同一发次交替瞄准较大落区和习惯落区，各十次记录合法发球。')
    };
}

export function questions(l) {
  return {
    miss:l('Miss / service fault','回球失误或发球失误'),
    defending:l('Playing in defence','己方被动'),
    stretched:l('Reaching at contact','己方伸展救球'),
    defensiveReply:l('Opponent defending','对手被动'),
    stretchedReply:l('Opponent reaching','对手伸展救球'),
    forcedReply:l('Opponent forced error','对手受迫失误'),
    followMiss:l('Miss on next own shot','本人下一拍失误'),
    followAttack:l('Attacking on next own shot','本人下一拍主动'),
    followDefending:l('Defending on next own shot','本人下一拍被动'),
    deepReply:l('Deep reply','对手回深'),
    shortReply:l('Short reply','对手回短')
  };
}
export function questionNote(l,k) {
  if(k.startsWith('follow'))return l('Both opening shots must stay in play and link to the same first and third hitter. Possible cords on either are excluded. Only known third-shot ',
    '前两拍有效且连续，排除这两拍可能擦网。首尾须同一人。只计第三拍已判的')+
    (k==='followMiss'?l('results count.','结果。'):l('pressure labels count.','局面。'));
  if(k==='miss')return l('Judged shots only. Serves use faults per known attempt, excluding lets.',
    '只计结果可判的拍，发球按可判尝试计失误，排除重发。');
  if(k==='stretched'||k==='defending')
    return l('Requires an observed contact state, even when the result is unknown.',
      '按触拍时已知状态计算，允许结果未知。');
  if(k==='forcedReply')return l('Valid shots with a linked, classified reply. Unclassified misses stay out.',
    '有效球后有关联且可判的回击，排除未分类失误。');
  if(k==='deepReply'||k==='shortReply')return l('Valid shots with a linked, in-play reply and a mapped landing. Short is inside the service line. Deep is the last 2.75 m.',
    '要求有效球后有可定位的有效回击。短球在发球线内，深球在底线内最后 2.75 米。');
  return l('Valid shots with a linked reply and a known opponent state.','按有效球后有关联且状态可判的对手回击计算。');
}
