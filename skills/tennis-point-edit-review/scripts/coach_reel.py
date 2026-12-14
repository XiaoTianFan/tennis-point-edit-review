"""Optional split-screen composition for the original-backed local encoder."""
import bisect
import math
import os
from fractions import Fraction
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from coach import snapshot
from coach_record import event_error, participants
from local_media import export_video
from local_model import keyed, write
from output_language import resolve_language

INK, MUTED, RULE = '#e5e9e8', '#a9b2b3', '#343d40'
BG, LIME, BLUE, PEACH = '#111517', '#d7ef64', '#79d8ed', '#f9b891'
VIOLET = '#d8baff'
TEXT = {'forehand':'正手', 'backhand':'反手', 'serve':'发球', 'overhead':'高压', 'tweener':'胯下击球', 'unknown':'未判',
        'volley':'截击', 'halfVolley':'半截击', 'lob':'挑高', 'drive':'抽击', 'drop':'放短', 'smash':'扣杀',
        'return':'接发', 'plusOne':'发后第一拍', 'net':'网前', 'rally':'相持',
        'flat':'平击', 'slice':'切削', 'kick':'上旋跳发', 'topspin':'上旋',
        'in':'有效', 'winner':'制胜', 'forced':'受迫失误', 'unforced':'非受迫失误', 'ace':'ACE',
        'fault':'发球失误', 'error':'失误', 'let':'重发'}
EN = {'plusOne':'Serve +1','halfVolley':'Half volley','in':'In play',
      'forced':'Forced error','unforced':'Unforced error','ace':'Ace'}


def typeface(font, zh):
    choices = [font] if font else ([
        'NotoSansCJK-Regular.ttc', '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
        '/System/Library/Fonts/PingFang.ttc', Path(os.getenv('WINDIR','C:/Windows'))/'Fonts/msyh.ttc'
    ] if zh else ['NotoSans-Regular.ttf','DejaVuSans.ttf','Arial.ttf','/System/Library/Fonts/Helvetica.ttc'])
    for path in choices:
        try:
            return ImageFont.truetype(str(path), 24)
        except OSError:
            pass
    raise ValueError('Provide --font with a font supporting the output language')


def stamp(t):
    value = round(t*100)
    return f'{value//6000:02}:{value%6000/100:05.2f}'


def lines(text, font, width, count=2):
    """Fit a measured caption, respecting word boundaries where possible."""
    text = ' '.join(text.split())
    result = []
    while text and len(result) < count:
        if font.getlength(text) <= width:
            result.append(text)
            break
        last = len(result) == count-1
        suffix = '…' if last else ''
        lo,hi = 0,len(text)
        while lo<hi:
            n = (lo+hi+1)//2
            if font.getlength(text[:n].rstrip()+suffix)<=width:
                lo = n
            else:
                hi = n-1
        k = text.rfind(' ',0,lo+1)
        if k>=.65*lo:
            lo = k
        if not last:
            while lo>1 and text[lo:lo+1] in '。，！：、？）》”':
                lo-=1
        result.append(text[:lo].rstrip()+suffix)
        text = text[lo:].lstrip()
    return result


def point(path, t):
    if not path or t < path[0][0]:
        return None
    for a,b in zip(path, path[1:]):
        if t <= b[0]:
            return [x+(y-x)*(t-a[0])/(b[0]-a[0]) for x,y in zip(a[1:],b[1:])]
    return path[-1][1:]


def mark(draw, xy, size, color, outline=BG):
    x,y = xy
    draw.ellipse((x-size,y-size,x+size,y+size), fill=color, outline=outline, width=2)


def surface(d, plan):
    def panel(x1,y1,x2,y2,fill):
        d.rectangle((*plan((x1,y2)),*plan((x2,y1))),fill=fill,outline=INK,width=2)
    panel(-5.485,-11.885,5.485,11.885,'#183f43')
    panel(-4.115,-11.885,4.115,11.885,'#23575a')
    panel(-4.115,-6.4,4.115,6.4,None)
    for a,b in [((0,-6.4),(0,6.4)),((-6.4,0),(6.4,0))]:
        d.line([plan(a),plan(b)],fill=INK,width=3)


def grouped(record, data, project):
    allowed = {s['id'] for s in snapshot(data,project)['rows']}
    result = {}
    views = keyed(record['views'],'view')
    for s in sorted(record['shots'], key=lambda x:x['t']):
        if s['id'] in allowed:
            pair = views[s['viewId']]['assetId'], s['pointId']
            result.setdefault(pair, []).append(s)
    return result


class Layout:
    viewport = dict(width=1440,height=810)
    progressive = False

    def __init__(self,project,data,font):
        self.project = project
        self.fps = float(Fraction(str(project['fps'])))
        self.record = data['record']
        self.shots = grouped(self.record,data,project)
        self.numbers = {s['id']: (i+1,len(events)) for events in self.shots.values() for i,s in enumerate(events)}
        self.replies = {s['replyTo']:s for events in self.shots.values() for s in events if s.get('replyTo')}
        self.derived = data['derived']
        self.view = keyed(self.record['views'], 'view')
        self.people = participants(self.record,project)
        self.players = {k:p['name'] for k,p in self.people.items()}
        self.zh = resolve_language(project.get('outputLanguage')) == 'zh-CN'
        self.face = typeface(font,self.zh)
        self.fonts = {}
        self.cache = self.key = None
        if self.progressive:
            # Never resize a diagram to suit a future landing or later contact.
            self.plan = lambda p: (1694+p[0]*19.5, 447-p[1]*19.5)
            self.profile = lambda p: (1694+p[1]*9.5, 996-p[2]*9.5)
            self.sequence = {}
            for c in project['clips']:
                if c.get('pointId'):
                    self.sequence.setdefault(c['pointId'], len(self.sequence)+1)
            return
        points = [d[k] for d in self.derived.values() for k in ('feet','opponent','bounce','secondBounce') if k in d]
        points.extend(xy for d in self.derived.values() for xy in d.get('positions',{}).values())
        points.extend(m['xy'] for d in self.derived.values() for m in d.get('footwork',[]) if m.get('xy'))
        arcs = [q[1:] for d in self.derived.values() for k in ('flight','rise')
                for q in d.get(k,{}).get('path',[])]
        points.extend(arcs)
        extent = lambda i, bound: max([bound]+[abs(p[i]) for p in points])
        scale = min(356/extent(1,15.3), 187/extent(0,6.4))
        self.plan = lambda p: (1694+p[0]*scale, 447-p[1]*scale)
        # Common scale for depth and height. Keep every trajectory in frame.
        side = min(12, 187/extent(1,15.3), 51/max([1]+[q[2] for q in arcs]))
        self.profile = lambda p: (1694+p[1]*side, 993-p[2]*side)

    def l(self,en,zh):
        return zh if self.zh else en

    def word(self,k):
        return TEXT.get(k,k) if self.zh else EN.get(k,k.capitalize())

    def font(self,size):
        if size not in self.fonts:
            self.fonts[size] = self.face.font_variant(size=size)
        return self.fonts[size]

    def text(self,d,x,y,text,size=21,color=INK,width=None,anchor='lm',bold=False):
        f = self.font(size)
        value = ' '.join(text.split())
        if width and f.getlength(value)>width:
            value = lines(value,f,width,1)[0]
        d.text((x,y),value,anchor=anchor,font=f,fill=color,stroke_width=int(bold),stroke_fill=color)

    def background(self,clip,shot):
        image = Image.new('RGB',(1920,1080),BG)
        d = ImageDraw.Draw(image)
        txt = lambda *args,**kwargs:self.text(d,*args,**kwargs)
        txt(26,43,'COURTSIDE',26,bold=True)
        txt(191,43,'/',26,LIME,bold=True)
        txt(217,43,'COACH',26)
        txt(364,43,self.project['title'],26,INK,760)
        txt(1488,43,self.l('COURT VIEW','球场位置'),19,MUTED)
        d.line((1468,88,1468,1050),fill=RULE,width=2)
        d.line((1488,880,1896,880),fill=RULE,width=2)
        d.line((26,979,1442,979),fill=RULE,width=2)
        plan = self.plan
        surface(d,plan)
        caption = self.record.get('pointNotes',{}).get(clip['pointId'],'')
        if shot:
            n,total = self.numbers[shot['id']]
            txt(1890,43,f'{n:02d} / {total:02d}',23,LIME,anchor='rm')
            row = self.derived[shot['id']]
            f = row['flight']
            txt(26,937,self.players[shot['player']],36,LIME,330,bold=True)
            labels = [self.word(shot['stroke'])]
            for k in [shot.get('form','unknown'),shot['phase']]:
                if k not in ('unknown','drive','rally','net') and self.word(k) not in labels:
                    labels.append(self.word(k))
            if shot['spin']!='unknown':
                basis = shot.get('spinBasis','inferred')
                prefix = {'tentative':'? ', 'inferred':'~ '}.get(basis,'')
                labels.append(prefix+self.word(shot['spin']))
            result = self.word(shot['result'])
            space = 1006-min(455,self.font(29).getlength(result))
            label = ' · '.join(labels)
            size = next((k for k in (32,29,26) if self.font(k).getlength(label)<=space),23)
            txt(395,938,label,size,INK,space)
            txt(1440,938,result,29,INK,455,anchor='rm')
            speed = shot.get('serveSpeed')
            speed_label = ''
            if speed:
                method = {'display':self.l('Display','场内显示'),'radar':self.l('Radar','雷达')}.get(
                    speed['method'],self.l('Launch ~','初速约'))
                band = speed.get('range')
                limits = f" ({math.floor(band[0])}–{math.ceil(band[1])})" if band else ''
                speed_label = f"{method} {speed['kph']:.0f}{limits} km/h"
            reply = self.replies.get(shot['id'])
            after = self.derived.get(reply['id'],{}) if reply else {}
            if 'lineup' in self.record:
                home = self.people[shot['player']]['team']
                who = [(k,k,BLUE if person['team']==home else PEACH) for k,person in self.people.items()]
                here, there = (r.get('positions',{}) for r in (row,after))
            else:
                who = [('feet','opponent',BLUE),('opponent','feet',PEACH)]
                here, there = row, after
            for field,target,color in who:
                if field not in here:
                    continue
                start = plan(here[field])
                steps = any((m['player'] == field if 'lineup' in self.record else m['sameTeam'] == (field=='feet'))
                            for m in row.get('footwork',[]))
                if not steps and reply and reply['player'] != shot['player'] and reply['viewId']==shot['viewId'] and target in there:
                    end = plan(there[target])
                    steps = max(1,int(math.dist(start,end)/9))
                    for step in range(steps):
                        segment = [tuple(a+(b-a)*j/steps for a,b in zip(start,end))
                                   for j in (step,step+.4)]
                        d.line(segment,fill=color,width=2)
                    mark(d,end,6,BG,color)
                if 'lineup' in self.record:
                    txt(start[0],start[1]-24,field,16,INK,48,anchor='mm')
                    if field==shot['player']:
                        mark(d,start,14,BG,INK)
                mark(d,start,10,color)
            if 'bounce' in row:
                mark(d,plan(row['bounce']),9,LIME)
            rise = row.get('rise',{})
            peak = shot.get('rebound') if row.get('bounceStatus') != 'conflict' else None
            rebound = ''
            if peak or rise.get('m'):
                rebound = self.l('Rebound peak ~','反弹顶点约')+f" {(peak or rise)['m']:.2f} m"
            elif rise.get('stage') == 'rising':
                rebound = self.l('Likely taken on the rise','估计上升期回击')
            if 'path' in f or 'path' in rise:
                d.line([(1503,993),(1884,993)],fill=MUTED,width=2)
            if 'path' in rise:
                d.line([plan(p[1:]) for p in rise['path']],fill=VIOLET,width=3)
                d.line([self.profile(p[1:]) for p in rise['path']],fill=VIOLET,width=2)
            if 'path' in f:
                path = f['path']
                d.line([plan(p[1:]) for p in path],fill='#a0b354',width=3)
                mark(d,plan(f['contact']),6,BG,LIME)
                inferred = f.get('depthSource')=='serveDepth'
                title = self.l('Assumed depth','纵深采用假设') if inferred else self.l('Contact ~','触拍高度约')
                txt(1488,921,title+('' if inferred else f" {f['contact'][2]:.2f} m"),19)
                txt(1896,921,self.l('Net ~','过网余量约')+f" {f['clearance']:.2f} m",19,anchor='rm')
                net = point(path,f['crossing'])
                d.line([(1694,993),self.profile([0,0,net[2]-.0335-f['clearance']])],fill=INK,width=4)
                d.line([self.profile(p[1:]) for p in path],fill=LIME,width=2)
                if inferred:
                    contact = self.l('Contact ~','触拍高度约')+f" {f['contact'][2]:.2f} m"
                    rebound = (contact+'  ·  '+rebound) if rebound else contact
                footer = rebound or self.l('Modelled flight to first bounce','条件估计 · 仅至首次落地')
                if rebound and speed_label:
                    txt(1694,1016,speed_label,18,LIME,385,anchor='mm')
                    txt(1694,1045,rebound,18,VIOLET,385,anchor='mm')
                else:
                    txt(1694,1034,speed_label or footer,19,LIME if speed else VIOLET if rebound else MUTED,385,anchor='mm')
            elif rebound:
                status = (self.l('Possible net contact','可能触网') if f.get('reason')=='interrupted'
                          else self.l('No net estimate','过网余量未判'))
                txt(1694,921,speed_label or status,19,LIME if speed else MUTED,385,anchor='mm')
                txt(1694,1034,rebound,21,VIOLET,385,anchor='mm')
            elif f.get('reason') == 'interrupted':
                status = (self.l('Hit the net','下网') if shot.get('miss') == 'net' else
                          self.l('Net cord','擦网') if shot.get('netTouch') == 'cord' else
                          self.l('Possible net cord','疑似擦网'))
                txt(1694,953,status,25,INK,397,anchor='mm')
                txt(1694,1006,speed_label or self.l('Flight estimate withheld','飞行估计留空'),
                    19,LIME if speed else MUTED,385,anchor='mm')
            elif speed:
                txt(1694,953,f"{speed['kph']:.0f}{limits} km/h",28 if limits else 40,LIME,385,anchor='mm')
                txt(1694,1017,method if not limits else method.rstrip(' ~')+' · '+speed['method'],
                    21,MUTED,360,anchor='mm')
            else:
                no_map = not self.view[shot['viewId']]['confirmed']
                status = self.l('Moving view · floor only','移动镜头 · 仅标地面') if row.get('moving') else (
                    self.l('Camera moving or unmapped','机位移动或未标定') if no_map else
                    self.l('Check landing against video','落点冲突，请复核') if row.get('bounceStatus')=='conflict'
                    else self.l('Flight estimate withheld','飞行估计留空'))
                txt(1694,953,status,23,INK,397,anchor='mm')
                txt(1694,1006,self.l('No height or clearance claimed','触拍高度和过网余量未判'),19,MUTED,385,anchor='mm')
        else:
            txt(26,939,self.l('Watch the setup','观察准备过程'),32,INK)
        txt(26,1026,clip['pointId'],23,LIME,132)
        caption = caption or self.l('Positions are estimates. Missing measurements are left blank.',
                                    '位置为估计，缺少依据的测量留空。')
        for size in (25,23,21):
            note = lines(caption,self.font(size),1262)
            if not note[-1].endswith('…'):
                break
        for i,line in enumerate(note):
            txt(180,1026+(2*i+1-len(note))*18,line,size,INK,1262)
        hitter = self.l('Pair','击球方') if 'lineup' in self.record else self.l('Hitter','击球者')
        for x,color,label in [(1513,BLUE,hitter),(1630,PEACH,self.l('Opponent','对手')),(1807,LIME,self.l('Ball','球'))]:
            mark(d,(x,839),7,color)
            txt(x+14,839,label,17)
        return image

    def frame(self, source, asset, clip, t):
        import av
        events = self.shots.get((asset['id'],clip['pointId']),[])
        view = next((v for v in self.view.values() if v['assetId']==asset['id'] and v['start']<=t<v['stop']),None)
        moving = view is not None and 'keyframes' in view
        # A sampled frame covers [PTS, PTS + frame duration). A contact
        # inside that interval belongs to this image even on a fixed camera.
        def frame_at(time):
            return math.floor(time*self.fps+1e-7)
        current = frame_at(t)
        if self.progressive:
            events = [s for s in events if frame_at(s['t'])>=clip['inFrame']]
        pos = bisect.bisect_right([frame_at(s['t']) for s in events], current)
        s = events[pos-1] if pos else None
        if s:
            expires = s['t']+3
            if not self.progressive:
                last_step = s['footwork'][-1]['t'] if s.get('footwork') else 0
                expires = max(expires, s.get('bounce',[0])[0]+.5, s.get('secondBounce',[0])[0]+.5, last_step+.18)
            if self.view[s['viewId']]!=view or t>expires:
                s = None
        if self.progressive:
            self.update(clip, events[:pos], s, current)
        else:
            key = (clip['id'],s and s['id'])
            if key != self.key:
                self.cache, self.key = self.background(clip,s),key
        canvas = self.cache.copy()
        source_rgb = source.to_ndarray(format='rgb24',src_colorspace='ITU709')
        image = Image.fromarray(source_rgb)
        d = ImageDraw.Draw(canvas)
        ref = view.get('referenceStart') if view else None
        label = self.l('Source','源片') if ref is not None else self.l('Clip','片段')
        clock = t if ref is None else ref+t-view['start']
        self.text(d,1440,43,label+'   '+stamp(clock),23,MUTED,245,'rm')
        if s:
            # Screen trail comes exclusively from the observed track. No
            # projection of inferred positions back over the original picture.
            trail = []
            bounced = bool(s.get('bounce') and current>=frame_at(s['bounce'][0]))
            clock = max(t,s['bounce'][0] if bounced else s['t'])
            ink = VIOLET if bounced else LIME
            for q in s.get('afterBounce' if bounced else 'track',[]):
                if frame_at(q[0]) > current:
                    break
                if t-q[0] <= .38:
                    if trail and q[0]-trail[-1][0]>.13:
                        trail=[]
                    trail.append(q)
            draw = ImageDraw.Draw(image)
            def visible(at, duration):
                return current==frame_at(at) or (not moving and 0 <= t-at <= duration)
            ratio = min(image.width/asset['width'],image.height/asset['height'])
            def pixel(pair):
                return tuple((v-size/2)*ratio+extent/2 for v,size,extent in
                             zip(pair,(asset['width'],asset['height']),image.size))
            for j,m in enumerate(self.derived[s['id']].get('footwork',[])):
                if current < frame_at(m['t']):
                    break
                color = self.ink(m['player']) if self.progressive else (BLUE if m['sameTeam'] else PEACH)
                if m.get('xy') and (not self.progressive or self.in_plan(m['xy'])):
                    x,y = self.plan(m['xy'])
                    d.rectangle((x-10,y-10,x+10,y+10),fill=color,
                                outline=INK if visible(m['t'],.16) else BG,width=2)
                    self.text(d,x,y,str(j+1),14,BG,16,'mm')
                if visible(m['t'],.16):
                    x,y = pixel(s['footwork'][j]['xy'])
                    draw.rectangle((x-16,y-2,x+16,y+23),fill=BG)
                    draw.line([(x-15,y),(x+15,y)],fill=color,width=4)
                    self.text(draw,x,y+12,str(j+1),16,INK,28,'mm')
            if not moving and len(trail)>1 and t-trail[-1][0]<=.09:
                pts=[pixel(q[1:]) for q in trail]
                draw.line(pts,fill='#253220',width=5)
                draw.line(pts,fill=ink,width=3)
            if moving:
                for q in s.get('track',[])+s.get('afterBounce',[]):
                    if visible(q[0],0):
                        mark(draw,pixel(q[1:]),7,None,ink)
            if s.get('bounce') and visible(s['bounce'][0],.5):
                mark(draw,pixel(s['bounce'][1:]),10,None,BLUE)
            if s.get('secondBounce') and current >= frame_at(s['secondBounce'][0]):
                again = self.derived[s['id']].get('secondBounce')
                if again and (not self.progressive or self.in_plan(again)):
                    mark(d,self.plan(again),10,BG,VIOLET)
                if visible(s['secondBounce'][0],.5):
                    x,y = pixel(s['secondBounce'][1:])
                    mark(draw,(x,y),11,None,VIOLET)
                    self.text(draw,x,y+28,'2',21,INK,28,'mm')
            if s.get('contactPx') and visible(s['t'],.13):
                mark(draw,pixel(s['contactPx']),12,None,LIME)
            if not self.progressive:
                flight = self.derived[s['id']].get('rise' if bounced else 'flight',{})
                xyz = point(flight.get('path'),clock)
                if xyz:
                    mark(d,self.plan(xyz),9,ink)
                    mark(d,self.profile(xyz),5,ink)
        canvas.paste(image,(18,88))
        return av.VideoFrame.from_image(canvas).reformat(format='yuv420p',dst_colorspace='ITU709')


class Progressive(Layout):
    """A presentation clock for review. Keep a fixed scale and only draw past marks.

    The original video and its soundtrack can provide other cues. Use a
    physically truncated prompt for a blinded prediction experiment.
    """
    progressive = True

    def ink(self, player):
        return BLUE if self.people[player]['team']==self.project['players'][0]['id'] else PEACH

    @staticmethod
    def in_plan(xy):
        return xy and abs(xy[0]) <= 9.4 and abs(xy[1]) <= 17.9

    def _court(self,d,shot,bounced):
        row = self.derived[shot['id']]
        who = shot['player']
        def position(player,xy):
            if not self.in_plan(xy):
                return
            target = self.plan(xy)
            color = self.ink(player)
            if 'lineup' in self.record:
                self.text(d,target[0],target[1]-21,player,16,INK,48,anchor='mm')
            if player==who:
                mark(d,target,14,BG,INK)
            mark(d,target,10,color)
        if 'lineup' in self.record:
            for player,xy in row.get('positions',{}).items():
                position(player,xy)
        else:
            position(who,row.get('feet'))
            other = next(k for k in self.people if k!=who)
            position(other,row.get('opponent'))
        status = self.l('At contact','触拍时')
        footer = (self.l('Planted feet','地面支撑') if any(row.get(k) for k in ('feet','opponent','positions'))
                  else self.l('No clear support','支撑未判'))
        if bounced:
            bounce = row.get('bounce')
            status = self.l('First bounce','首跳')
            footer = self.l('Position unclear','落点未判')
            if self.in_plan(bounce):
                mark(d,self.plan(bounce),10,LIME)
                footer = f"x {bounce[0]:+.1f} m   /   y {bounce[1]:+.1f} m"
            f = row['flight']
            if f.get('path'):
                path = [q[1:] for q in f['path']]
                if all(self.in_plan(q) for q in path):
                    d.line([self.plan(q) for q in path],fill='#a0b354',width=3)
                    mark(d,self.plan(f['contact']),6,BG,LIME)
                if all(0<=q[2]<=6.0 and abs(q[1])<19 for q in path):
                    d.line([(1510,996),(1880,996)],fill=MUTED,width=2)
                    net = point(f['path'],f['crossing'])
                    d.line([(1694,996),self.profile([0,0,net[2]-.0335-f['clearance']])],fill=INK,width=4)
                    d.line([self.profile(q) for q in path],fill=LIME,width=3)
                label = self.l('Net margin ≈','过网余量约')+f" {f['clearance']:.2f} m"
                self.text(d,1488,914,label,21,LIME,258)
                if f.get('depthSource')=='serveDepth':
                    self.text(d,1895,914,self.l('Depth assumed','假设纵深'),17,MUTED,156,anchor='rm')
                self.text(d,1694,1037,footer,21,INK,388,anchor='mm')
                return
        self.text(d,1694,940,status,24,INK,391,anchor='mm')
        self.text(d,1694,1008,footer,21,MUTED,382,anchor='mm')

    def _caption(self,d,events,s,acted):
        name=self.players[s['player']]
        # A judgement of spin, a drop or a winner can depend on later frames.
        self.text(d,26,938,name,32,self.ink(s['player']),400,bold=True)
        self.text(d,452,938,self.word(s['stroke']),30,INK,325)
        at_hit={'stable':self.l('Stable','稳定'),'moving':self.l('Moving','移动'),
                'stretched':self.l('Stretched','伸展')}
        if s.get('balance') in at_hit:
            self.text(d,754,938,at_hit[s['balance']],23,MUTED,192)
        timing=self.l('Contact','触拍')
        color=MUTED
        if len(events)>1:
            prev=events[-2]
            if prev['id']==s.get('replyTo'):
                widths=[event_error(q,1/self.fps) for q in (prev,s)]
                elapsed=s['t']-prev['t']
                if all(widths) and elapsed>sum(widths):
                    timing=self.l('Hit to hit','触拍间隔')+f"   {elapsed:.2f} ± {math.ceil(100*sum(widths))/100:.2f} s"
                    color=INK
        self.text(d,1442,938,timing,24,color,572,anchor='rm')
        # Show only the tail of the observed sequence. Never allocate space
        # or recolor earlier marks based on the eventual number of contacts.
        labels={'serve':'S','forehand':'FH','backhand':'BH','overhead':'OH','tweener':'TW'}
        for j,q in enumerate(events[-14:]):
            x=26+j*58
            color=self.ink(q['player'])
            d.rectangle((x,998,x+51,1006),fill=color)
            self.text(d,x,1035,labels.get(q['stroke'],'?'),21,INK if q is s else MUTED,52)
        movement = s.get('responseMove')
        if movement:
            who=self.players[movement['player']]
            state=movement.get('direction',movement['state'])
            words={
                'waiting':('Set','站稳'), 'adjusting':('Adjusting','调整中'), 'splitAir':('In air','腾空'),
                'travelling':('Moving','移动中'), 'left':('Left','左'), 'right':('Right','右'),
                'forward':('Forward','前'), 'backward':('Back','后'), 'turns':('Turns','变向'),
                'starts':('Starts','启动'), 'brakes':('Brakes','制动'), 'continues':('Continues','继续')}
            phrase=[self.l(*words[state])]
            if acted:
                phrase.append(self.l(*words[movement['action']]))
                if movement.get('toward') and movement['toward']!=state:
                    phrase.append(self.l(*words[movement['toward']]))
            self.text(d,1442,1007,who,19,self.ink(movement['player']),548,anchor='rm')
            self.text(d,1442,1042,' · '.join(phrase),24,INK,548,anchor='rm')
        else:
            self.text(d,1442,1024,self.l('Observed contacts','已观察触拍'),21,MUTED,425,anchor='rm')

    def update(self,clip,events,shot,frame):
        def seen(t):
            return t is not None and math.floor(t*self.fps+1e-7)<=frame
        bounced = bool(shot and 'bounce' in shot and seen(shot['bounce'][0]))
        acted = bool(shot and seen(shot.get('responseMove',{}).get('t')))
        key=(clip['id'],len(events),shot and shot['id'],bounced,acted)
        if self.key==key:
            return
        self.key=key
        image=Image.new('RGB',(1920,1080),BG)
        self.cache=image
        d=ImageDraw.Draw(image)
        self.text(d,26,43,'COURTSIDE',26,bold=True)
        self.text(d,191,43,'/',26,LIME,bold=True)
        self.text(d,217,43,self.l('PLAY','实况'),26)
        self.text(d,378,43,self.l('Point','分')+f"   {self.sequence[clip['pointId']]:02d}",23,INK,325)
        self.text(d,1488,43,self.l('COURT VIEW','球场位置'),19,MUTED)
        if events:
            self.text(d,1895,43,self.l('Contact','触拍')+f"   {len(events):02d}",22,LIME,198,anchor='rm')
        d.line((1468,88,1468,1050),fill=RULE,width=2)
        d.line((1488,880,1896,880),fill=RULE,width=2)
        d.line((26,979,1442,979),fill=RULE,width=2)
        surface(d,self.plan)
        if shot:
            self._court(d,shot,bounced)
            self._caption(d,events,shot,acted)
        else:
            self.text(d,26,938,self.l('Between contacts','观察准备'),29,MUTED,750)
            self.text(d,26,1024,self.l('Court positions are estimates','球场位置为估计'),21,MUTED,1100)
        for x,color,side in zip((1498,1657),(BLUE,PEACH),self.project['players']):
            mark(d,(x,839),7,color)
            self.text(d,x+14,839,side.get('name') or side['id'],17,INK,132)
        mark(d,(1816,839),7,LIME)
        self.text(d,1830,839,self.l('Ball','球'),17)


def reel(project, data, clips, target, font=None, requested=False, *, progressive=False):
    if progressive:
        # Burned-in graphics in the original remain. Do not add edited
        # overlays, scores, future summaries, or a final point description.
        project = dict(project, overlays=[])
    layout = (Progressive if progressive else Layout)(project,data,font)
    options = dict(scope='selected',clipIds=[c['id'] for c in clips],width=1920,height=1080,filename='coach.mp4')
    report = export_video(project,target,options=options,user_requested=requested,compositor=layout)
    write(Path(target)/'coach-snapshot.json',data)
    write(Path(target)/'presentation.json',dict(progressive=progressive,
          originalGraphicsPreserved=True,editOverlaysOmitted=progressive))
    return report
