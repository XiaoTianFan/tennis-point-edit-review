"""Build private, synthetic practice sessions through the production editor and coach.

Run from the checkout: python demo/coach_demo.py outputs/practice
Everything goes in a new directory. The animation is a diagram, not detector truth.
"""
import argparse
import math
import sys
import subprocess
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'skills/tennis-point-edit-review/scripts'
sys.path[:0] = [str(SCRIPTS), str(ROOT)]
from tools.coach_benchmark import camera
from coach_geometry import landmarks, project, _arc, BASE, HALF, SERVICE
from coach_record import blank, save
from coach import bundle
from local_editor import initialize
from local_media import prepare_media
from local_model import Store, SCHEMA

W, H, FPS, SPAN = 1280, 720, 30, 4.8
P = camera((.5, -28, 7), W, H)


def px(xyz):
    return np.round(project(P, [xyz])[0], 4).tolist()


def synthetic(session=0, count=8):
    """Return the same generated data for unit tests and the animated demo."""
    alpha, beta = ('A', 'B') if session % 2 == 0 else ('B', 'A')
    profiles = {alpha: dict(id='player-river', name='River', hand='right'),
                beta: dict(id='player-sky' if session != 1 else 'player-vale',
                           name='Sky' if session != 1 else 'Vale', hand='left')}
    p = dict(schema=SCHEMA, revision=0, projectId=f'practice-{session}', title=f'Practice {session+1}',
             fps=str(FPS), width=W, height=H, players=[dict(id=k, name=profiles[k]['name']) for k in 'AB'],
             assets=[dict(id='source', path='synthetic.mp4', width=W, height=H,
                          frames=round(SPAN*FPS*count), hasAudio=True, timing='cfr-proxy')],
             clips=[], review=dict(source='synthetic practice', ledgerRevision='practice-1', rows=[]),
             outputLanguage='en', overlays=[], answers={}, needsRebuild=[], undo=[], redo=[], events=[])
    r = blank(p)
    r.update(surface='hard', date=f'2026-01-{session*7+1:02}', scope='practice', profiles=profiles)
    r['views'][0].update(marks={k:px(xyz) for k,xyz in landmarks().items()}, confirmed=True)

    for i in range(count):
        pid, t = f'P{i+1:03}', SPAN*i
        sign = -1 if (i//2 + session) % 2 else 1
        direction = 1 if i % 2 == 0 else -1
        deep = i % 4 in (0, 1)
        # Scripted outcomes to exercise misses, counterexamples and different denominators.
        miss = (deep and i not in (5,)) or (session == 0 and i == 3)
        if session == 1 and i == 1:
            miss = False
        p['clips'].append(dict(id=f'c{i}', pointId=pid, assetId='source',
                               inFrame=round(t*FPS), outFrame=round((t+SPAN)*FPS)))
        p['review']['rows'].append(dict(reviewId=f'r{i}', pointId=pid, serverId=alpha))
        # Only synthetic answers are authored here. No real player approvals.
        p['answers'][pid] = dict(scoringPlayerId=beta if miss else alpha,
                                  deadBallType='out' if miss else 'winner', reviewConfirmed=True)
        dest = .85 + .71*((i+session) % 4)
        targets = [[-direction*dest, 5.5], [direction*2.1, -10.6 if deep else -7.15],
                   [-direction*(2.2 + .12*i), 12.7 if miss else 10.3]]
        starts = [[direction*.8, -11.92, 2.76],
                  [-direction*(dest+.45), 11.8, 1.06],
                  [direction*2.5, -12.35 if deep else -10.55, 1.25 if deep else .93]]
        foot = [[direction*.6, -12], [-direction*dest, 12], [direction*1.83, starts[2][1]-.2]]
        other = [foot[1], [.4, -12.2], [-.5, 12.35]]
        for j,(source,target) in enumerate(zip(starts,targets)):
            contact = t+[.4,1.47,2.91][j]
            duration = [.53, .97 if deep else .84, .98][j]
            start = np.array(source)*[sign,sign,1]
            end = np.asarray(target)*sign
            sample_times = np.arange(1/FPS,duration-.035,1/FPS)
            flight = _arc(start,end,duration,sample_times/duration,.02,9.81)
            shoot = dict(id=pid+'-'+str(j+1), pointId=pid, viewId='source', player=beta if j==1 else alpha,
                         t=round(contact,5), end='near' if start[1]<0 else 'far',
                         phase=['serve','return','plusOne'][j], status='reviewed',
                         stroke='serve' if j==0 else 'forehand' if direction==1 else 'backhand',
                         form='unknown' if j==0 else 'drive',
                         spin='flat' if j==0 else 'topspin', confidence='high',
                         spinEvidence='Scripted class in the synthetic training set.',
                         balance='moving' if j==2 and deep else 'stable',
                         pressure='defending' if j==2 and deep else 'neutral',
                         result='in' if j!=2 else 'forced' if miss and deep else 'unforced' if miss else 'winner',
                         evidence='Synthetic coaching drill. Locations and outcomes are scripted.',
                         contactPx=px(start), feet=px([*(np.asarray(foot[j])*sign),0]),
                         opponent=px([*(np.asarray(other[j])*sign),0]),
                         bounce=[round(contact+duration,5),*px([*end,0])], pixelError=1.2, timingError=.015,
                         track=[[round(contact+float(a),5),*px(b)] for a,b in zip(sample_times,flight)],
                         fit=True, clock='source',clockEvidence='Synthetic 30 fps display clock.')
            if j:
                shoot.update(replyTo=pid+'-'+str(j))
                # An independent post-bounce trace, ending at this contact.
                # Include only actual sample times well inside both ends.
                prev = r['shots'][-1]
                t0 = prev['bounce'][0]
                clock = np.arange(np.ceil((t0+.02)*FPS), np.ceil((contact-.02)*FPS))/FPS
                path = _arc(start, np.asarray(targets[j-1])*sign, contact-t0,
                            (contact-clock)/(contact-t0), -.02, 13 if j == 1 else 9.81)
                prev['afterBounce'] = [[round(float(x),5),*px(y)] for x,y in zip(clock,path)]
            else:
                shoot.update(side='deuce' if direction==1 else 'ad',attempt=1)
            if j==2:
                shoot.update(note='Compare the first decision after deep returns with the shorter feed.')
                if miss:
                    shoot.update(miss='long',pressureEvidence='Scripted deep return while moving.' if deep else 'Scripted short feed with time.')
            r['shots'].append(shoot)
            for kind,when in [('hit',contact),('bounce',contact+duration)]:
                r['cues'].append(dict(id=shoot['id']+kind,kind=kind,viewId='source',t=round(when,5),
                                      evidence='Generated tone for timing tests.'))
    r['binding']=blank(p)['binding']
    return p,r


def picture(width=W,height=H):
    im=Image.new('RGB',(width,height),'#15363b')
    draw=ImageDraw.Draw(im)
    def line(x1,y1,x2,y2):
        draw.line([tuple(px([x1,y1,0])),tuple(px([x2,y2,0]))],fill='#d3ebe9',width=2)
    draw.polygon([tuple(px([x,y,0])) for x,y in [(-5.485,BASE),(5.485,BASE),(5.485,-BASE),(-5.485,-BASE)]],fill='#246071')
    for x in [-5.485,-HALF,HALF,5.485]:
        line(x,-BASE,x,BASE)
    for y in [-BASE,BASE]:
        line(-5.485,y,5.485,y)
    for y in [-SERVICE,SERVICE]:
        line(-HALF,y,HALF,y)
    line(0,-SERVICE,0,SERVICE)
    top=[]
    for x in np.linspace(-6.399,6.399,51):
        q=tuple(px([x,0,.914+.156*(x/6.399)**2]))
        top.append(q)
        draw.line([q,tuple(px([x,0,0]))],fill='#a8c4c3')
    draw.line(top,fill='white',width=3)
    for x in [-6.399,0,6.399]:
        draw.line([tuple(px([x,0,.914+(.156 if x else 0)])),tuple(px([x,0,0]))],fill='white',width=3)
    return im


def render(p,record,folder):
    """Write a synthetic AV diagram for map, timeline and export tests."""
    audio=folder/'cues.wav'
    path=folder/'diagram.mp4'
    rate=24000
    samples=np.zeros(round(p['assets'][0]['frames']*rate/FPS))
    for mark in record['cues']:
        i=round(mark['t']*rate)
        t=np.arange(int(rate*.08))/rate
        hz=1280 if mark['kind']=='hit' else 330
        samples[i:i+len(t)]+=.24*np.sin(2*np.pi*hz*t)*np.exp(-50*t)
    with wave.open(str(audio),'wb') as fd:
        fd.setparams((1,2,rate,0,'NONE',''))
        fd.writeframes((32767*samples).astype('<i2').tobytes())
    background=picture()
    args=['ffmpeg','-v','error','-nostdin','-f','rawvideo','-pix_fmt','rgb24','-s',f'{W}x{H}',
          '-r',str(FPS),'-i','pipe:0','-i',str(audio),'-c:v','libx264','-threads','2','-pix_fmt','yuv420p',
          '-preset','veryfast','-crf','16','-c:a','aac',str(path)]
    try:
        font=ImageFont.truetype('DejaVuSans.ttf',22)
    except OSError:
        font=ImageFont.load_default()
    with subprocess.Popen(args,stdin=subprocess.PIPE) as proc:
        for frame in range(p['assets'][0]['frames']):
            time=frame/FPS
            im=background.copy()
            draw=ImageDraw.Draw(im)
            n=frame//round(FPS*SPAN)*3
            shots=record['shots'][n:n+3]
            # Label a contact on the frame containing it, even between timestamps.
            s=next((s for s in reversed(shots) if s['t']<(frame+1)/FPS),shots[0])
            draw.text((35,30),f"SYNTHETIC PRACTICE    /    {s['pointId']}    /    {record['profiles'][s['player']]['name']}    ·    {s['phase']}",font=font,fill='white')
            for position,color in [('feet','#7de0ed'),('opponent','#ffb98f')]:
                x,y=s[position]
                draw.ellipse((x-13,y-6,x+13,y+6),fill=color)
            times=np.array([[s['t'],*s['contactPx']],*s['track'],s['bounce']])
            if time>=s['bounce'][0] and s.get('afterBounce'):
                following=shots[shots.index(s)+1]
                times=np.array([s['bounce'],*s['afterBounce'],[following['t'],*following['contactPx']]])
            if s['t']<(frame+1)/FPS and time<=times[-1,0]:
                x,y=(np.interp(time,times[:,0],times[:,axis]) for axis in (1,2))
                draw.ellipse((x-6,y-6,x+6,y+6),fill='#efff50')
            if time>=s['bounce'][0]:
                _,x,y=s['bounce']
                draw.ellipse((x-8,y-4,x+8,y+4),outline='#d7ef64',width=2)
            proc.stdin.write(im.tobytes())
        proc.stdin.close()
        if proc.wait():
            raise ValueError('Could not render synthetic diagram')
    audio.unlink()
    prepare_media(path,folder/'proxy.mp4')


def build(directory, session=0, count=8):
    directory.mkdir(parents=True)
    p,r=synthetic(session,count)
    render(p,r,directory)
    editor=directory/'editor'
    plan={k:p[k] for k in ('title','players','clips','review','outputLanguage')}
    plan.update(assets=[dict(id='source',metadata='proxy.media.json')])
    project=initialize(plan,editor,directory)
    store=Store(editor)
    for pid,answer in p['answers'].items():
        project=store.apply(store.get()['revision'],dict(type='review',pointId=pid,answer=answer))
    project=store.get()
    r['binding']=blank(project)['binding']
    save(store,r,0)
    return store


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    args=parser.parse_args()
    root=args.output
    root.mkdir(parents=True)
    library=root/'practice.sqlite3'
    for number in range(3):
        store=build(root/f'practice-{number+1}',number)
        bundle(store,library,dict(action='publish',revision=1))
    others=' '.join(f'--also "{root / name / "editor"}"' for name in ['practice-1','practice-2'])
    print(f'python "{SCRIPTS / "local_editor.py"}" serve "{store.directory}" {others} --library "{library}"')


if __name__=='__main__':
    main()
