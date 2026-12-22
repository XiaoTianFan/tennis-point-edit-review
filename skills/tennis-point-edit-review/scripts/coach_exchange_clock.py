"""Original presentation clock for a single-source analysis exchange."""

import json
import subprocess
from bisect import bisect_left
from fractions import Fraction
from itertools import pairwise
from pathlib import Path

from coach_record import check
from source_binding import unchanged, verify_original


def ms(seconds):
    """Round once on the original clock, including fractional-rate offsets."""
    return round(Fraction(str(seconds)) * 1000)


class Clock:
    """Index presentation timestamps, never edit positions or packet decode order."""

    def __init__(self, identity, fps, offset, base, zero, stamps, end):
        self.fps = Fraction(str(fps))
        self.offset = Fraction(str(offset))
        self.base = Fraction(base)
        self.zero = Fraction(zero)
        self.stamps = stamps
        self.end = end
        self.origin_us = float(self.zero + self.offset) / 1e-6
        check(1 <= self.fps <= 240 and self.base > 0, 'Check frame rate and time base')
        check(0 <= self.offset < end and 0 < ms(end) <= 86_400_000, 'Check recording duration and origin')
        check(0 < identity['size'] <= 2**53 - 1, 'Check recording size')
        self.recording = dict(sha256=identity['sha256'], size=identity['size'], durationMs=ms(end))

    def _output_frame(self, stamp):
        # Mirror local_render.grid_filter: settb=AVTB rounds the input to
        # microseconds, then setpts truncates the shifted double to integer
        # PTS. The intermediate rounding matters on 60 -> 30 half-tick ties.
        ticks = stamp * self.base.numerator * 1_000_000
        scale = self.base.denominator
        micros = (2 * abs(ticks) + scale) // (2 * scale)
        shifted = int((-micros if ticks < 0 else micros) - self.origin_us)
        n, d = self.fps.numerator, self.fps.denominator * 1_000_000
        return (2 * shifted * n + d) // (2 * d)

    def boundary(self, frame):
        # fps round=near selects the last sample whose rounded output
        # timestamp is <= frame. Seek by PTS instead of decoding new pictures.
        t = self.offset + frame / self.fps
        if t > self.end - Fraction(1, 2) / self.fps:
            check(t <= self.end + 1 / self.fps, 'Cut outside original recording')
            return self.recording['durationMs']
        i = bisect_left(self.stamps, frame + 1, key=self._output_frame) - 1
        check(i >= 0, 'Cut before the first original picture')
        return ms(self.stamps[i] * self.base - self.zero)

    def event(self, seconds, verified):
        # A verified original event can be between camera frames. A review
        # playhead without subframe evidence identifies only a displayed frame.
        t = Fraction(str(seconds))
        if not verified:
            return self.boundary(int(t * self.fps + Fraction(1, 10**7)))
        when = self.offset + t
        check(0 <= when < self.end, 'Event outside original recording')
        return ms(when)


def final_picture(path, last, base, zero):
    """Some B-frame containers report a decode duration ending on the last PTS.

    A packet's duration in decode order can belong to a different picture.
    Recover just the last displayed duration with the editor's FFmpeg tools.
    """
    start = max(float(zero), float(last * base) - 2)
    probe = subprocess.run(
        [
            'ffprobe',
            '-v',
            'error',
            '-select_streams',
            'v:0',
            '-read_intervals',
            f'{start:.9f}%',
            '-show_entries',
            'frame=pts,duration,pkt_duration',
            '-of',
            'json',
            path,
        ],
        capture_output=True,
        check=True,
    )
    frames = json.loads(probe.stdout)['frames']
    check(frames and frames[-1].get('pts') == last, 'Check last displayed frame')
    duration = frames[-1].get('duration') or frames[-1].get('pkt_duration')
    check(duration and duration > 0, 'Missing final picture duration')
    return last + duration


def original_clock(asset, fps):
    """Verify the original, then read just its video packet timestamps with PyAV."""
    import av

    identity = verify_original(asset)
    mapping = asset['sourceMapping']
    zero = Fraction(mapping['containerStartSeconds'])
    offset = Fraction(mapping['originSeconds']) - zero
    check(
        asset.get('timing') in ('cfr-proxy', 'cfr-original')
        and Fraction(str(asset['fps'])) == Fraction(str(fps)),
        'Check working clock',
    )
    with av.open(identity['path']) as media:
        check(len(media.streams.video) == 1, 'Use one original video stream')
        video = media.streams.video[0]
        base = video.time_base
        check(base == Fraction(mapping['timeBase']) and base > 0, 'Unexpected video time base')
        stamps = []
        for packet in media.demux(video):
            if not packet.size:
                continue
            check(packet.pts is not None and packet.time_base == base, 'Missing original presentation time')
            stamps.append(packet.pts)
        stamps.sort()
        check(
            stamps
            and (not video.frames or len(stamps) == video.frames)
            and all(a < b for a, b in pairwise(stamps)),
            'Ambiguous video presentation index',
        )
        if asset['timing'] == 'cfr-original':
            check(
                Path(identity['path']).samefile(asset['path'])
                and offset == 0
                and len(stamps) == asset['frames'],
                'Direct source and working timeline disagree',
            )
        end = (
            video.start_time + video.duration
            if video.duration is not None and video.start_time is not None
            else None
        )
        if end is None or end <= stamps[-1]:
            end = final_picture(identity['path'], stamps[-1], base, zero)
    unchanged(identity)
    return Clock(identity, fps, offset, base, zero, stamps, end * base - zero), identity
