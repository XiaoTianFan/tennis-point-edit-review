// Positions are visible supports. Two marks give net displacement, never distance run.
const finite=Number.isFinite;
const known=(v,d)=>[v?.[0],d?.[0]].every(finite)&&d[0]>=0;
const stable=(x,e)=>Math.abs(x)>1+e?Math.sign(x):0;
function describe(move){
  if(!move)return 'unknown';
  return move.state==='travelling'?move.direction??move.state:move.state;
}
function linkedAction(move,end){
  if(!end||!finite(move?.elapsed)||!finite(move.bound))return false;
  return end.dt-move.elapsed>move.bound+end.bound+1e-9;
}

// A→B→A. Keep the same person throughout, even across an end change in history.
// The waiting player's coordinates already have both axes facing the other end.
export function movement(shot,prior,incoming,waiting,shift,elapsed,recoveryTime){
  const move=shot.responseMove;
  const own=incoming?.responseMove?.player===shot.player?incoming.responseMove:null;
  const result={
    movingPlayer:move?.player,opponentAtHit:describe(move),opponentAction:move?.action??'unknown',
    actionDirection:move?.toward,actionT:finite(move?.offset)?shot.t+move.offset:null,
    actionSeconds:move?.elapsed,actionErrorSeconds:move?.bound,
    ownAtHit:describe(own),ownAction:own?.action??'unknown',ownActionDirection:own?.toward,
    ownActionT:finite(own?.offset)?incoming.t+own.offset:null,
    supportChange:'unknown'
  };
  if(linkedAction(own,elapsed)){
    result.actionToContactSeconds=elapsed.dt-own.elapsed;
    result.actionToContactErrorSeconds=elapsed.bound+own.bound;
  }
  if(!incoming||!known(waiting,shift))return result;
  let before,after;
  if(known(prior?.feet,prior?.feetShift)){
    const x=result.returnX=waiting[0]-prior.feet[0];
    const e=result.returnXShift=shift[0]+prior.feetShift[0];
    before=stable(x,e);
    result.returnSeconds=recoveryTime?.dt;
    result.returnErrorSeconds=recoveryTime?.bound;
  }
  if(known(shot.feet,shot.feetShift)){
    const x=result.chaseX=shot.feet[0]-waiting[0];
    const e=result.chaseXShift=shift[0]+shot.feetShift[0];
    after=stable(x,e);
    if(before&&after)result.supportChange=before===after?'sameSide':'oppositeSide';
  }
  // Use only explicitly timed support observations on the incoming ball.
  // Missing observations remain missing even if the player later hit the ball.
  for(const step of incoming.footwork||[]){
    if(step.player!==shot.player||!known(step.xy,step.shift)||!linkedAction(step,elapsed))continue;
    const dx=-step.xy[0]-waiting[0],err=shift[0]+step.shift[0];
    const first=incoming.toBounceSeconds,c=incoming.contactErrorSeconds;
    if(finite(first)&&finite(c)&&first>2*c&&first-step.elapsed>step.bound+2*c+1e-9){
      result.preBounceX=dx;result.preBounceXShift=err;
      result.preBounceMarkT=incoming.t+step.offset;
      result.preBounceMarkSeconds=step.elapsed;result.preBounceMarkErrorSeconds=step.bound;
    }
    if(!result.wideMarkSeconds&&stable(dx,err)){
      result.wideMarkSeconds=step.elapsed;
      result.wideMarkErrorSeconds=step.bound;
      result.wideMarkT=incoming.t+step.offset;
    }
  }
  return result;
}

export const movementColumns=['movingPlayer','opponentAtHit','opponentAction','actionDirection','actionT',
  'actionSeconds','actionErrorSeconds','ownAtHit','ownAction','ownActionDirection','ownActionT',
  'actionToContactSeconds','actionToContactErrorSeconds','returnX','returnXShift','returnSeconds',
  'returnErrorSeconds','chaseX','chaseXShift','supportChange','preBounceX','preBounceXShift',
  'preBounceMarkT','preBounceMarkSeconds','preBounceMarkErrorSeconds','wideMarkT',
  'wideMarkSeconds','wideMarkErrorSeconds'];

export function actionLabel(move,name){
  if(!move)return '';
  const initial=describe(move);
  const cue=move.toward&&move.toward!==initial?name(move.toward):null;
  return [name(initial),move.action?name(move.action):null,cue].filter(Boolean).join(' · ');
}
