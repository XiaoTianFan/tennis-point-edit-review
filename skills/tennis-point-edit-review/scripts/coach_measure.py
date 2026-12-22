"""Optional, bounded measurements after audiovisual review. No stills or auto-labels."""
import math
from fractions import Fraction

import numpy as np
from coach_record import check, number
from local_model import keyed
from local_render import decoder, source_input
from source_binding import unchanged, verify_original


def impulses(samples, start=0, sample_rate=24000):
    """Local spectral surprise per 10 ms across six bands, in dB. Not a hit detector."""
    from scipy.ndimage import median_filter
    from scipy.signal import find_peaks
    n = sample_rate//100
    if len(samples) < 23*n:
        return []
    window = np.hanning(n)
    chunks = np.asarray(samples[:len(samples)//n*n]).reshape(-1,n)
    magnitudes = np.abs(np.fft.rfft(chunks*window,axis=1))
    edges = (1,3,7,14,24,52,90)
    bands = np.column_stack([np.sqrt(np.mean(magnitudes[:,a:b]**2,axis=1))
                             for a,b in zip(edges,edges[1:])])
    db = 20*np.log10(bands+.0001)
    diff = db-median_filter(db,size=(23,1),mode='nearest')
    score = np.maximum(0,diff).mean(axis=1)
    peaks = find_peaks(score,height=6,distance=12)[0]
    return [dict(t=round(start+(i+.5)/100,6),salienceDb=round(float(score[i]),2),
                 kind='other',status='candidate') for i in peaks if np.max(bands[i])>.002]


def sound(asset, start, stop):
    check(number(start) and number(stop) and 0<=start<stop and stop-start<=60,
          'Use a bounded audio window of up to one minute')
    fingerprint=verify_original(asset)
    if not asset['sourceSettings'].get('audio'):
        return dict(kind='audio',status='no_audio',candidates=[])
    t0=Fraction(asset['sourceMapping']['originSeconds'])+Fraction(str(start))
    count=round(24000*(stop-start))
    args=source_input(asset,t0)+['-vn','-map','0:a:0','-af',
          f'atrim=start={float(t0):.9f},asetpts=PTS-({t0})/TB,aresample=24000:async=1:first_pts=0,'
          f'atrim=end_sample={count}', '-ac','1','-ar','24000','-f','f32le','pipe:1']
    with decoder(args) as pipe:
        samples=np.frombuffer(pipe.read(count*4),dtype='<f4')
        if pipe.read(1):
            raise ValueError('Audio window overrun')
    unchanged(fingerprint)
    return dict(kind='audio',start=start,stop=stop,decodedSeconds=len(samples)/24000,
                status='review_required',binSeconds=.01,candidates=impulses(samples,start))


def centre(rgb, target, radius, neighbours=None):
    """Yellow-green, locally contrasting blob near the search centre or missing."""
    from scipy.ndimage import gaussian_filter, maximum_filter
    x,y=target
    xmin=max(0,round(x-radius-10))
    ymin=max(0,round(y-radius-10))
    roi=rgb[ymin:round(y+radius+10),xmin:round(x+radius+10)]
    if not roi.size:
        return None
    _,green,blue=roi.astype(np.float32).transpose(2,0,1)
    # The ball can be pale blue under stadium lighting. Test contrast
    # relative to its surroundings rather than requiring saturated yellow.
    strength=green-blue
    score=gaussian_filter(strength,1)-gaussian_filter(strength,5)
    iy,ix=np.where((score==maximum_filter(score,5))&(score>=20)&(green>90)&(strength>-25))
    distance=np.hypot(ix+xmin-x,iy+ymin-y)
    valid=np.flatnonzero(distance<=radius)
    if not valid.size:
        return None
    rank=score[iy,ix]-.6*distance
    i=valid[np.argmax(rank[valid])]
    return dict(x=int(xmin+ix[i]),y=int(ymin+iy[i]),contrast=round(float(score[iy[i],ix[i]]),2),
                fromGuidePx=round(float(distance[i]),2), neighbours=False)


def pale_centre(rgb, target, radius, neighbours=None):
    """Suggest a visible local peak. Never return a coordinate from interpolation alone."""
    from scipy.ndimage import gaussian_filter, maximum_filter

    x, y = target
    xmin = max(0, round(x - radius - 10))
    ymin = max(0, round(y - radius - 10))
    region = np.s_[ymin:round(y + radius + 10), xmin:round(x + radius + 10)]

    def plane(frame):
        red, green, blue = frame[region].astype(np.float32).transpose(2, 0, 1)
        # A pale ball can have very little green-blue contrast under floodlights.
        return green - blue + .35 * green, red, green, blue

    signal, red, green, blue = plane(rgb)
    if not signal.size:
        return None
    near = gaussian_filter(signal, 1.1)
    score = near - gaussian_filter(signal, 5.5)
    if neighbours is not None:
        before, after = neighbours
        change = signal - (plane(before)[0] + plane(after)[0]) * .5
        score += 1.1 * gaussian_filter(change, 1.1)

    v, u = np.indices(signal.shape)
    u += xmin
    v += ymin
    distance = np.hypot(u - x, v - y)
    colour = green - blue
    peaks = ((score == maximum_filter(score, 5)) & (distance <= radius)
             & (green > 104) & (colour > -13) & (green > .5*(red + blue) - 3) & (score >= 18))
    slots = np.flatnonzero(peaks)
    if not len(slots):
        return None
    rank = score + np.clip(.2 * colour, -4, 20) - distance
    i = slots[np.argmax(rank.flat[slots])]
    cy, cx = np.unravel_index(i, signal.shape)
    # A bright line may be strong relative to the background on only one side.
    r = np.hypot(u - u[cy, cx], v - v[cy, cx])
    surround = near[(r >= 7) & (r <= 10)]
    peak = float(score[cy, cx])
    if surround.size and near[cy, cx] - np.percentile(surround, 75) < min(18, peak * .35):
        return None
    # Refine around the selected local peak, including part of a blur streak.
    weight = np.where((r <= 8) & (score >= max(8.1, .55 * peak)), score, 0)
    norm = weight.sum()
    def refine(axis):
        return float(.75 * ((axis * weight).sum() / norm) + .25 * axis[cy, cx])
    px, py = refine(u), refine(v)
    offset = math.hypot(px - x, py - y)
    if offset > radius:
        return None
    return dict(x=round(px, 2), y=round(py, 2), contrast=round(peak, 2),
                fromGuidePx=round(offset, 2), neighbours=neighbours is not None)


def _orientation(frame):
    """Mirror or skew needs explicit analysis. A rotation tag alone cannot distinguish these."""
    turns = getattr(frame, 'rotation', 0)
    for data in frame.side_data:
        if 'DISPLAYMATRIX' not in str(data.type).replace('_', ''):
            continue
        matrix = np.frombuffer(data, dtype=np.int32).reshape(3, 3)
        # Rows of the fixed-point FFmpeg matrix are the transformed basis vectors.
        rotations = [(1, 0), (0, -1), (-1, 0), (0, 1)]
        pair = tuple(int(x) for x in matrix[0, :2])
        basis = [(x * 65536, y * 65536) for x, y in rotations]
        check(
            pair in basis
            and tuple(matrix[1, :2]) == (-pair[1], pair[0])
            and tuple(matrix[:, 2]) == (0, 0, 1 << 30),
            'Mirrored or non-orthogonal video requires explicit pixel conversion',
        )
        turns = 90 * basis.index(pair)
    check(turns % 90 == 0, 'Use an explicit ROI for non-right-angle rotation')
    return int(turns // 90) % 4


def _display(asset, frame):
    """Map working pixel centres to the coded image for an ordinary fit without padding."""
    from working_media import require_budget

    w, h = asset['width'], asset['height']
    require_budget(w, h)
    k = _orientation(frame)
    W, H = frame.width, frame.height
    dw, dh = (H, W) if k % 2 else (W, H)
    check(dw * h == dh * w, 'Padded or cropped video requires explicit pixel conversion')
    scale = dw / w
    # Unit vectors along the working x and y axes expressed in coded pixels.
    axes = np.array([[[1, 0], [0, 1]], [[0, 1], [-1, 0]], [[-1, 0], [0, -1]], [[0, -1], [1, 0]]])[k]
    offset = np.array([[0, 0], [W - 1, 0], [W - 1, H - 1], [0, H - 1]])[k]
    return k, scale, axes, offset


def _gray(asset, frame, k):
    # Court-line and movement suggestions use the bounded working image.
    w, h = asset['width'], asset['height']
    if k % 2:
        w, h = h, w
    return np.ascontiguousarray(np.rot90(frame.to_ndarray(format='gray', width=w, height=h), k))


def _ball_patch(frame, guide, radius, display, neighbours=None, detector=centre):
    """Search an unscaled coded ROI, then return the candidate in working pixels."""
    import av

    _, scale, axes, offset = display
    target = ((guide + 0.5) * scale - 0.5) @ axes + offset
    # Crop on an even grid before colour conversion, including filter support.
    x, y = np.maximum(0, np.floor((target - radius - 12) / 2) * 2).astype(int)
    w = min(2 * radius + 26, frame.width - x)
    h = min(2 * radius + 26, frame.height - y)
    def rgb(decoded):
        graph = av.filter.Graph()
        source = graph.add_buffer(template=decoded)
        crop = graph.add('crop', args=f'w={w}:h={h}:x={x}:y={y}:exact=1')
        sink = graph.add('buffersink')
        source.link_to(crop)
        crop.link_to(sink)
        graph.configure()
        graph.push(decoded)
        return graph.pull().to_ndarray(format='rgb24')

    adjacent = tuple(map(rgb, neighbours)) if neighbours else None
    item = detector(rgb(frame), target - [x, y], radius, adjacent)
    if item is None:
        return
    coded = np.array([item['x'] + x, item['y'] + y])
    u, v = ((coded - offset) @ axes.T + 0.5) / scale - 0.5
    dw, dh = (frame.height, frame.width) if display[0] % 2 else (frame.width, frame.height)
    if not (0 <= u <= dw / scale and 0 <= v <= dh / scale):
        return
    return dict(item, x=float(u), y=float(v), codedPx=coded.tolist())


def _frames(asset, origin, start, stop, interval=0):
    """Decode original display timestamps. Never export stills or sample a proxy clock."""
    import av

    with av.open(asset['originalPath']) as container:
        stream = container.streams.video[0]
        stream.thread_count = 2
        check(
            str(stream.sample_aspect_ratio) in ('1', 'None'),
            'Non-square pixels require explicit pixel conversion',
        )
        geometry = None
        pts = int((origin + Fraction(str(start))) / stream.time_base)
        container.seek(pts, stream=stream, backward=True)
        last = -math.inf
        next_time = start
        count = 0
        for f in container.decode(stream):
            check(f.pts is not None, 'Missing display timestamps')
            t = float(f.pts * f.time_base - origin)
            if t < start - 1e-7:
                continue
            if t > stop + 1e-7:
                break
            check(t > last and count < (12000 if interval else 900), 'Check cadence or shorten the interval')
            last = t
            count += 1
            if t + 1e-7 >= next_time:
                display = _display(asset, f)
                size = (f.width, f.height, display[0])
                check(geometry is None or geometry == size, 'Source dimensions or orientation changed')
                geometry = size
                yield t, f, display
                if interval:
                    next_time = start + (math.floor((t - start + 1e-7) / interval) + 1) * interval


def trace(asset, shot, radius=24, search="colour"):
    """Search actual display timestamps only, strictly inside a sparse observed track."""
    try:
        from scipy.interpolate import PchipInterpolator
    except ImportError as exc:
        raise ValueError('Install SciPy for optional ball suggestions') from exc
    anchors=shot.get('track',[])
    check(isinstance(anchors,list) and 3<=len(anchors)<=900 and
          all(isinstance(a,(list,tuple)) and len(a)==3 and all(map(number,a)) and
              0<=a[1]<=asset['width'] and 0<=a[2]<=asset['height'] for a in anchors) and
          all(a[0]<b[0] for a,b in zip(anchors,anchors[1:])) and
          0<anchors[-1][0]-anchors[0][0]<=3,
          'Provide at least three ordered, observed seeds covering at most three seconds')
    check(type(radius) is int and 5<=radius<=80,'Use a search radius between 5 and 80 source pixels')
    check(search in ('colour','pale'), 'Choose colour or pale search')
    detector = pale_centre if search == 'pale' else centre
    fingerprint=verify_original(asset)
    origin=Fraction(asset['sourceMapping']['originSeconds'])
    start,stop=anchors[0][0],anchors[-1][0]
    a=np.asarray(anchors,dtype=float)
    guide=PchipInterpolator(a[:,0],a[:,1:],axis=0)
    results=[]
    # Three-frame rolling window. Never read past a seed or bridge a time gap.
    frames = iter(_frames(asset,origin,start,stop))
    previous, current = None, next(frames, None)
    while current is not None:
        following = next(frames, None)
        t, f, display = current
        neighbours = None
        if search == 'pale' and previous and following:
            left, right = t - previous[0], following[0] - t
            if max(left, right) <= min(.1, 2*min(left, right)):
                neighbours = previous[1], following[1]
        xy = guide(max(start,min(stop,t)))
        item = _ball_patch(f,xy,radius,display,neighbours,detector=detector)
        results.append(dict(t=t,pts=f.pts,timeBase=str(f.time_base),candidate=item,
                            anchor=bool(min(abs(a[:,0]-t))<1e-6)))
        previous, current = current, following
    unchanged(fingerprint)
    return dict(kind='ball',search=search,shot=shot['id'],status='review_required',radiusPx=radius,
                sourceSha256=fingerprint['sha256'],samples=results)


def preview_track(project, record, draft):
    """Bound a review-only request to one view and point. No client paths."""
    check(isinstance(draft,dict),'Select a contact')
    view=keyed(record['views'],'view')[draft['viewId']]
    asset=keyed(project['assets'],'asset')[view['assetId']]
    points=draft.get('track')
    check(isinstance(points,list) and 3<=len(points)<=900 and
          all(isinstance(q,list) and len(q)==3 and number(q[0]) for q in points),
          'Mark at least three observed ball centres')
    lo,hi=points[0][0],points[-1][0]
    check(number(draft.get('t')) and view['start']<=draft['t']<=lo<hi<view['stop'],
          'Keep samples inside one camera view')
    fps=Fraction(str(project['fps']))
    check(any(c.get('kind')!='hold' and c.get('pointId')==draft.get('pointId') and
              c['assetId']==asset['id'] and float(c['inFrame']/fps)<=draft['t'] and
              hi<float(c['outFrame']/fps) for c in project['clips']),
          'Choose one continuous point clip')
    return trace(asset,dict(id=draft['id'],track=points),search=draft.get('search','colour'))


def displacement(reference, current, marks):
    """Check movement of marked regions, independent of the 3D fit.

    Reject ambiguous matches on long stripes and require spatially spread
    support. A cut or occlusion can leave too few usable regions.
    """
    try:
        import cv2 as cv
    except ImportError as exc:
        raise ValueError('Install opencv-python-headless for the optional camera check') from exc
    height,width=reference.shape
    check(current.shape==reference.shape,'Camera dimensions changed')
    scale=math.hypot(width,height)/2203
    r=max(10,min(44,round(31*scale)))
    search=max(10,min(72,round(46*scale)))
    pts=[]
    for u,v in marks.values():
        x,y=round(u),round(v)
        if min(x,y,width-x-1,height-y-1)<r:
            continue
        patch=reference[y-r:y+r+1,x-r:x+r+1]
        if patch.std()<5:
            continue
        x0,y0=max(0,x-r-search),max(0,y-r-search)
        region=current[y0:y+r+search+1,x0:x+r+search+1]
        scores=cv.matchTemplate(region,patch,cv.TM_CCOEFF_NORMED)
        _,peak,_,(a,b)=cv.minMaxLoc(scores)
        if peak<.72:
            continue
        scores[max(b-4,0):b+5,max(a-4,0):a+5]=-1
        if peak-scores.max()<.035:
            continue
        pts.append((u,v,math.hypot(a+x0+r-x,b+y0+r-y)))
    result=dict(matched=len(pts),shiftPx=None,status='uncertain')
    if len(pts)<max(4,len(marks)*.3):
        return result
    u,v,d=np.asarray(pts).T
    if np.ptp(u)<width*.18 or np.ptp(v)<height*.09:
        return result
    # The 75th percentile also catches zoom or rotation with little median translation.
    shift=float(np.percentile(d,75))
    return dict(result,shiftPx=shift,status='movement' if shift>max(1.5,2*scale) else 'quiet')


def motion(project, view, start, stop):
    """A short, opt-in camera diagnostic, never an automatic map confirmation."""
    from coach_record import check_view
    assets=keyed(project['assets'],'asset')
    check_view({**view,'confirmed':False},assets,Fraction(str(project['fps'])))
    check(number(start) and number(stop) and view['start']<=start<stop<=view['stop'] and
          .25<=stop-start<=45.00001,'Choose 0.25–45 seconds inside one view')
    check(len(view['marks'])>=4,'Mark four or more visible landmarks first')
    asset=assets[view['assetId']]
    fingerprint=verify_original(asset)
    origin=Fraction(asset['sourceMapping']['originSeconds'])
    step=min(.25,(stop-start)/6)
    rows=[]
    ref=first=None
    for t,frame,display in _frames(asset,origin,start,stop-1e-6,step):
        gray=_gray(asset,frame,display[0])
        if ref is None:
            first,ref=t,gray
            continue
        rows.append(dict(t=t,**displacement(ref,gray,view['marks'])))
    unchanged(fingerprint)
    tested=[r for r in rows if r['shiftPx'] is not None]
    worst=max(tested,key=lambda r:r['shiftPx'],default=None)
    enough=(len(tested)>=max(3,.75*len(rows)) and first-start<=step and
            stop-tested[-1]['t']<=step*1.6 and
            np.diff([first]+[r['t'] for r in tested]).max()<=step*3.1)
    status=('movement' if worst and worst['status']=='movement' else
            'quiet' if enough else 'uncertain')
    return dict(kind='camera',status=status,start=start,stop=stop,reference=first,
                compared=len(tested),worst=worst,samples=rows,sourceSha256=fingerprint['sha256'])


def _review_intersections(found, h, shape, marks):
    """Restrict suggestions where the two far search bands overlap."""
    from coach_geometry import BASE, HALF, SERVICE, project
    far = project(h, [[-HALF, BASE], [HALF, BASE], [-HALF, SERVICE], [HALF, SERVICE]])
    vx, vy = far[1]-far[0]
    gap = np.abs((far[2:]-far[0]) @ [-vy, vx])/math.hypot(vx, vy)
    radius = round(np.clip(math.hypot(*shape)*.011, 7, 40))
    limited = bool(min(gap) <= 2*radius)
    if limited:
        # Wide-angle views also magnify the gap between a thick near
        # stripe's centre and its outer edge. Keep the reviewer's anchors.
        found = {k:c for k,c in found.items() if k.startswith('near') and k not in marks}
    return found, limited


def paint(project, view, at, *, auto=False):
    """Search the original either independently or around a rough map."""
    from coach_lines import crossings
    from coach_record import check_view, event_map
    assets = keyed(project['assets'], 'asset')
    check(number(at) and view['start'] <= at < view['stop'], 'Choose a time in this view')
    fps = Fraction(str(project['fps']))
    cal = event_map(check_view({**view, 'confirmed':False}, assets, fps), at)
    check(auto or 'preview' in cal, 'Mark four distributed floor intersections on this view or frame first')
    marks = view['marks']
    if 'keyframes' in view:
        n = math.floor(at*float(fps)+1e-7)
        marks = next((item['marks'] for item in view['keyframes'] if item['frame'] == n), {})
        at = float(n/fps)
    asset = assets[view['assetId']]
    fingerprint = verify_original(asset)
    origin = Fraction(asset['sourceMapping']['originSeconds'])
    # Keep the last presented frame. A timestamp in a long gap, another
    # view or an incompatible display transform cannot seed an observation.
    selected = None
    for t, frame, display in _frames(asset, origin, max(view['start'], at-.35), at):
        selected = (t, frame, display)
    check(selected is not None, 'Choose a visible frame further inside this camera view')
    t, frame, display = selected
    if 'keyframes' in view:
        check(abs(t-at) < .0001, 'Working and source frames differ. Check the paint by hand.')
    gray = _gray(asset,frame,display[0])
    if auto:
        from coach_court import automatic
        report = automatic(gray, dict(marks=marks, supports=view['supports']))
        unchanged(fingerprint)
        return dict(kind='court', t=t, viewId=view['id'], sourceSha256=fingerprint['sha256'], **report)
    h = cal['preview']
    found, limited = _review_intersections(crossings(gray, h), h, gray.shape, marks)
    unchanged(fingerprint)
    return dict(kind='paint', status='review_required' if found else 'insufficient',
                t=t, viewId=view['id'], candidates=found, nearOnly=limited,
                sourceSha256=fingerprint['sha256'])


def measure(project, record, view_id, shot_id=None, start=None, stop=None, radius=24, search="colour"):
    if shot_id:
        shot=keyed(record['shots'],'shot')[shot_id]
        check(view_id in (None,shot['viewId']), 'Wrong camera view')
        view_id=shot['viewId']
    view=keyed(record['views'],'view')[view_id]
    asset=keyed(project['assets'],'asset')[view['assetId']]
    if shot_id:
        return trace(asset,shot,radius,search)
    check(number(start) and number(stop) and view['start']<=start<stop<=view['stop'],
          'Use --view, --start and --stop inside one view')
    return sound(asset,start,stop)


def transitions(project, record, view_id, observations):
    """Check a tracked window independently of the stored shot interpretations."""
    from coach_turns import turns
    view = keyed(record['views'], 'view')[view_id]
    asset = keyed(project['assets'], 'asset')[view['assetId']]
    check(observations.get('viewId') == view_id and
          observations.get('sourceSha256') == asset['sourceIdentity']['sha256'],
          'Use the bound original and the selected view')
    points = observations.get('samples')
    candidates = turns(points,asset['width'],asset['height'])
    check(view['start'] <= points[0][0] < points[-1][0] < view['stop'],
          'Use one continuous camera view for the whole track')
    return dict(kind='turns', status='review_required', viewId=view_id,
                candidates=candidates, sourceSha256=asset['sourceIdentity']['sha256'])

def corrections(project, view, start, stop):
    """Propose per-source-frame transforms with an independently checked first frame."""
    from coach_record import check_view
    from coach_court import CameraCorrection, reviewed_camera
    assets = keyed(project["assets"], "asset")
    check_view(view, assets, Fraction(str(project["fps"])))
    check(number(start) and number(stop) and view["start"] <= start < stop <= view["stop"]
          and stop-start <= 15, "Choose up to 15 seconds from the reviewed reference frame")
    asset = assets[view["assetId"]]
    fingerprint = verify_original(asset)
    origin = Fraction(asset["sourceMapping"]["originSeconds"])
    camera, rows = None, []
    for t, frame, display in _frames(asset, origin, start, stop - 1e-6):
        gray = _gray(asset, frame, display[0])
        if camera is None:
            camera = reviewed_camera(gray, view)
            tracker = CameraCorrection(gray, view["marks"])
        rows.append(dict(t=t, **tracker.estimate(gray)))
    unchanged(fingerprint)
    check(rows, "No visible source frames")
    return dict(kind="corrections", status="review_required", viewId=view["id"], reference=rows[0]["t"],
                sourceSha256=fingerprint["sha256"], calibration=camera, samples=rows)
