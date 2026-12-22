"""Opt-in registration of selected, reviewed observations for replay export.

Everything here is transient. Source pixels, PTS, annotations, decisions and
the ordinary manual map in the editable study remain unchanged.
"""
from bisect import bisect_left
from fractions import Fraction

import numpy as np

from coach_court import CameraCorrection, reviewed_camera, to_reference
from coach_measure import _frames, _gray
from coach_record import check
from local_model import keyed


def _picture(clock, seconds, original):
    """Address one existing original picture, including non-integer frame rates."""
    t = Fraction(str(seconds))
    if original:
        stamp = (t + clock.offset + clock.zero) / clock.base
        i = bisect_left(clock.stamps, stamp)
        if i and (i == len(clock.stamps) or stamp-clock.stamps[i-1] <= clock.stamps[i]-stamp):
            i -= 1
    else:
        # Same presentation grid as Clock.boundary, before ms rounding.
        index = int(t * clock.fps + Fraction(1, 10**7))
        i = bisect_left(clock.stamps, index+1, key=clock._output_frame) - 1
    check(0 <= i < len(clock.stamps), 'Observation outside source frames')
    selected = clock.stamps[i] * clock.base - clock.zero - clock.offset
    check(abs(t-selected) <= max(.08, 1/clock.fps), 'Missing source frames near a reviewed observation')
    return float(selected)


def _images(asset, clock, targets):
    """Share decodes across nearby observations. Seek past long dead time."""
    times = sorted(targets)
    cursor = 0
    while cursor < len(times):
        start = end = times[cursor]
        while cursor+1 < len(times) and times[cursor+1]-end < 1 and times[cursor+1]-start < 3:
            cursor += 1
            end = times[cursor]
        for t, frame, display in _frames(asset, clock.zero+clock.offset, start, end):
            if t in targets:
                yield t, _gray(asset, frame, display[0])
        cursor += 1


def _references(shot):
    for key in ('feet', 'opponent', 'contactPx'):
        if key in shot:
            yield shot['t'], shot[key]
    for key in ('bounce', 'secondBounce'):
        if key in shot:
            yield shot[key][0], shot[key]
    for key in ('track', 'afterBounce'):
        for triple in shot.get(key, ()):
            yield triple[0], triple
    for mark in shot.get('footwork', ()):
        if 'xy' in mark:
            yield mark['t'], mark['xy']


def stabilize(project, record, shots, maps, clock, ids):
    """Return copies derived only from mutually corroborated, locked views."""
    from copy import deepcopy
    views = keyed(record['views'], 'view')
    assets = keyed(project['assets'], 'asset')
    check(set(ids) <= views.keys() and len(set(ids)) == len(ids), 'Choose each existing view at most once')
    maps, shots = dict(maps), deepcopy(shots)
    counts = {}
    for name in ids:
        view = views[name]
        check(view.get('confirmed') and 'keyframes' not in view and maps[name]['H'] is not None,
              'Confirm independent reference marks at the start of each locked view first')
        asset = assets[view['assetId']]
        anchor = _picture(clock, view['start'], False)
        pending = {anchor: []}
        for shot in shots:
            if shot['viewId'] != name:
                continue
            verified = shot.get('clock') == 'source' and bool(shot.get('clockEvidence'))
            for when, mark in _references(shot):
                instant = _picture(clock, when, verified)
                check(instant >= anchor, 'A marked frame precedes this reference')
                pending.setdefault(instant, []).append((shot, mark))
        if len(pending) == 1 and not pending[anchor]:
            continue
        counts[name] = len(pending)
        tracker = None
        for t, image in _images(asset, clock, pending.copy()):
            if tracker is None:
                check(t == anchor, 'Missing reference frame')
                cal = reviewed_camera(image, view)
                tracker = CameraCorrection(image, view['marks'])
                # No increase in authority or precision from the automatic fit.
                previous = maps[name]
                if previous['camera'] is None:
                    cal['camera'] = None
                check(cal['camera'] is not None or previous['camera'] is None,
                      'Automatic vertical calibration disagrees. Check the net supports')
                maps[name] = {**previous, **cal}
            motion = tracker.estimate(image)
            check(motion.get('referenceToFrame') is not None,
                  f'Uncertain registration at {t:.4f} s. Review the view or use manual export')
            rows = pending.pop(t)
            if rows:
                original = [m[-2:] for _, m in rows]
                pixels = to_reference(original, motion, image.shape, cal['lensK'])
                check(np.isfinite(pixels).all(), 'Invalid camera correction')
                for (shot, mark), xy in zip(rows, pixels):
                    mark[-2:] = xy.tolist()
                    if 'pixelError' in shot:
                        shot['pixelError'] = max(shot['pixelError'], motion['medianPx'])
        check(not pending, 'Missing original frame for a reviewed mark. Keep the manual map')
    return shots, maps, counts
