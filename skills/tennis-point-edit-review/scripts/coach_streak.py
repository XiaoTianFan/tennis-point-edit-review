"""Short exposure of source changes for seeking. Never a ball or bounce label."""
import base64
from collections import deque
from fractions import Fraction

import numpy as np

from coach_measure import _frames
from coach_record import check, identifier, number
from local_model import keyed
from source_binding import unchanged, verify_original


def window(project, record, request):
    """Authorize one interval, on an existing camera view in a single continuous clip."""
    check(isinstance(request, dict) and identifier(request.get('viewId')), 'Select a source interval')
    view = keyed(record['views'], 'view')[request['viewId']]
    asset = keyed(project['assets'], 'asset')[view['assetId']]
    start, stop = request.get('start'), request.get('stop')
    check(number(start) and number(stop) and view['start'] <= start < stop <= view['stop'] and
          stop - start <= 3.0000001, 'Choose up to three seconds in one view')
    fps = Fraction(str(project['fps']))
    check(any(c['assetId'] == asset['id'] and c.get('kind') != 'hold' and
              request.get('pointId', c.get('pointId')) == c.get('pointId') and
              float(c['inFrame'] / fps) <= start + 1e-7 and stop <= float(c['outFrame'] / fps) + 1e-7
              for c in project['clips']), 'Choose one continuous source clip')
    return asset, start, stop


def bounded(asset):
    w, h = asset['width'], asset['height']
    scale = min(1, 1280 / max(w, h), 720 / min(w, h))
    return max(1, round(w * scale)), max(1, round(h * scale))


def pixels(f, k, size):
    w, h = size[::-1] if k % 2 else size
    rgb = f.to_ndarray(format='rgb24', width=w, height=h)
    return np.rot90(rgb, k)


def original(asset, start, stop, samples):
    origin = Fraction(asset['sourceMapping']['originSeconds'])
    size = bounded(asset)
    for t, f, display in _frames(asset, origin, start, stop):
        if t >= stop:
            break
        check(len(samples) < 250, 'Shorten the interval to 250 source frames or less')
        samples.append(dict(t=t, pts=f.pts, timeBase=str(f.time_base)))
        yield pixels(f, display[0], size)



GAP = 3
RADIUS = 3
PENALTY = .16
THRESHOLDS = [20, 6]
COLOURS = [(215, 239, 100), (121, 216, 237), (199, 153, 255)]


def project_changes(rows, times):
    """Peak positive change at each pixel. Keep only seven planes and the maxima.

    At index i, require both neighbours to exist and reject large display
    gaps instead of making a long jump look continuous. Preserve real PTS.
    """
    history = deque(maxlen=2 * GAP + 1)
    peak = None
    for i, rgb in enumerate(rows):
        check(i < 250, 'Shorten the interval to 250 source frames or less')
        if peak is None:
            peak = np.zeros(rgb.shape[:2], np.float32)
            index = np.zeros_like(peak, np.uint8)
        check(rgb.shape == (*peak.shape, 3), 'Source size changed')
        r, g, b = rgb.transpose(2, 0, 1)
        history.append(g.astype(np.float32) - np.float32(.53) * b + np.float32(.18) * r)
        if len(history) < history.maxlen:
            continue
        first = i - 2 * GAP
        if any(times[j]['t'] - times[j - 1]['t'] > .2 for j in range(first + 1, i + 1)):
            continue
        delta = history[GAP] - .5 * (history[0] + history[-1])
        index[delta > peak] = i - GAP
        np.maximum(peak, delta, out=peak)
    check(len(history) == history.maxlen, 'Need at least seven source frames')
    return index, np.rint(peak.clip(max=255)).astype(np.uint8)



def palette(samples, index, peak, minimum):
    t = np.array([row['t'] for row in samples])
    u = 2 * (t - t[GAP]) / max(1e-9, t[-1-GAP] - t[GAP])
    rgb = np.array([np.interp(u, [0, 1, 2], channel) for channel in zip(*COLOURS)]).T
    light = np.where(peak >= minimum, np.minimum(1., .36 + (peak.astype(float)-minimum)/52), 0)
    return np.rint(np.array([17, 21, 23])*(1-light[..., None]) + rgb[index]*light[..., None]).astype(np.uint8)


def streak(project, record, request, output=None, faint=False):
    """Map pixels to presentation timestamps. Optional PNG output has no source frames."""
    if output is not None:
        check(output.suffix.lower() == '.png', 'Choose a new .png path')
    asset, start, stop = window(project, record, request)
    fingerprint = verify_original(asset)
    samples = []
    index, peak = project_changes(original(asset, start, stop, samples), samples)
    unchanged(fingerprint)
    h, w = peak.shape
    result = dict(status='seek_only', viewId=request['viewId'], start=start, stop=stop,
                  sourceSha256=fingerprint['sha256'], samples=samples, width=w, height=h,
                  radius=RADIUS, penalty=PENALTY, gap=GAP, thresholds=THRESHOLDS, colours=COLOURS)
    if output is not None:
        from PIL import Image
        image = palette(samples, index, peak, THRESHOLDS[int(faint)])
        with output.open('xb') as f:
            Image.fromarray(image).save(f, format='PNG')
        result.update(output=str(output), minimum=THRESHOLDS[int(faint)])
    else:
        result['map'] = base64.b64encode(np.stack([index, peak], axis=2).tobytes()).decode('ascii')
    return result

