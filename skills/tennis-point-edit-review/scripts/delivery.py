"""Color and file checks shared by the local encoder and replay client."""

import errno
from fractions import Fraction
import os
from pathlib import Path
import shutil
import subprocess

from media_probe import identity, metadata

SDR = dict(color_space='bt709', color_transfer='bt709', color_primaries='bt709', color_range='tv')
HDR = ('smpte2084', 'arib-std-b67')


def tone_map(video):
    """Identify the supported backward-compatible HDR base layer, with no guessing."""
    trc = video.get('color_transfer')
    wide = video.get('color_primaries') == 'bt2020' or video.get('color_space') in ('bt2020c', 'bt2020nc')
    dovi = next((s for s in video.get('side_data_list', []) if 'dv_profile' in s), None)
    if dovi and dovi.get('dv_bl_signal_compatibility_id') not in (1, 4):
        raise ValueError('Unsupported Dolby Vision base layer. Supply a verified SDR original.')
    if trc not in HDR and not wide and not dovi:
        return None
    if (
        trc not in HDR
        or video.get('color_primaries') != 'bt2020'
        or video.get('color_space') != 'bt2020nc'
        or video.get('color_range') not in ('tv', 'pc')
    ):
        raise ValueError(
            'Ambiguous HDR color. Check PQ/HLG, BT.2020 non-constant matrix, primaries and range before preparing media.'
        )
    return dict(
        schema='hdr-base-to-sdr/v1',
        transfer=trc,
        inputRange=video['color_range'],
        nominalWhiteNits=100,
        assumedPeakNits=1000,
        curve='mobius',
        output=dict(SDR),
    )


def color_filter(transform):
    # No free-form filter strings from project data. Let zscale read the decoded
    # frame metadata, convert to linear RGB, then compress and encode to SDR.
    if not transform:
        return ''
    return (
        'zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,'
        'tonemap=mobius:param=0.3:desat=2:peak=10,'
        'zscale=t=bt709:m=bt709:r=limited:d=error_diffusion,format=yuv420p,'
        'sidedata=mode=delete:type=MASTERING_DISPLAY_METADATA,'
        'sidedata=mode=delete:type=CONTENT_LIGHT_LEVEL,'
    )


def verify_sdr(video):
    if any(video.get(k) != v for k, v in SDR.items()) or video.get('pix_fmt') != 'yuv420p':
        raise ValueError('Expected limited-range BT.709 SDR video in 8-bit 4:2:0')


def verify_movie(path, *, frames, fps, width, height, audio, sdr=True):
    """Verify presentation duration, tracks and a full error-fatal decode before publication."""
    info = metadata(path)
    video = [s for s in info['streams'] if s['codec_type'] == 'video']
    sound = [s for s in info['streams'] if s['codec_type'] == 'audio']
    if len(video) != 1 or len(sound) != int(bool(audio)):
        raise ValueError('Unexpected video or audio stream count')
    v = video[0]
    rate = Fraction(str(fps))
    seconds = Fraction(frames) / rate
    if (
        'mp4' not in info['format']['format_name'].split(',')
        or v['codec_name'] != 'h264'
        or v.get('pix_fmt') != 'yuv420p'
        or (v.get('width'), v.get('height')) != (width, height)
    ):
        raise ValueError('Expected H.264 MP4 with requested dimensions and pixel format')
    if sdr:
        verify_sdr(v)
    if int(v.get('nb_frames', -1)) != frames:
        raise ValueError('Export frame count mismatch')
    if abs(Fraction(v['duration']) - seconds) > max(Fraction(v['time_base']), Fraction(1, 1000)) or abs(
        Fraction(v.get('start_time', '0'))
    ) > Fraction(1, 1000):
        raise ValueError('Export video clock mismatch')
    if sound:
        a = sound[0]
        sr = int(a['sample_rate'])
        if (
            a.get('codec_name') != 'aac'
            or isinstance(audio, dict)
            and (sr, a['channels']) != (audio['sampleRate'], audio['channels'])
        ):
            raise ValueError('Export audio format mismatch')
        if abs(Fraction(a.get('start_time', '0'))) > Fraction(1024, sr) or abs(
            Fraction(a['duration']) - seconds
        ) > Fraction(1024, sr) + Fraction(1, 1000):
            raise ValueError('Export audio clock mismatch')
    check = subprocess.run(
        [
            'ffmpeg',
            '-nostdin',
            '-v',
            'error',
            '-xerror',
            '-threads',
            '2',
            '-i',
            str(path),
            '-map',
            '0:v:0',
            '-map',
            '0:a:0?',
            '-fps_mode',
            'passthrough',
            '-progress',
            'pipe:1',
            '-stats_period',
            '3600',
            '-f',
            'null',
            '-',
        ],
        capture_output=True,
        text=True,
        errors='replace',
    )
    progress = dict(line.split('=', 1) for line in check.stdout.splitlines() if '=' in line)
    if (
        check.returncode
        or check.stderr.strip()
        or progress.get('progress') != 'end'
        or int(progress.get('frame', -1)) != frames
    ):
        raise ValueError('Full decode failed. ' + check.stderr[-700:])
    return info


def publish_movie(source, target):
    """Publish without overwriting. Prefer a same-volume link over a second long movie."""
    source, target = Path(source), Path(target)
    expected = identity(source)
    try:
        os.link(source, target)
    except FileExistsError:
        raise ValueError('Output file already exists. Choose another filename.') from None
    except OSError as error:
        if error.errno not in (errno.EXDEV, errno.EPERM, errno.EACCES, errno.EOPNOTSUPP, errno.ENOSYS):
            raise
        # Cross-volume or a filesystem without hard links. Only remove a partial
        # file when it is still the one created exclusively by this invocation.
        with target.open('xb') as dest:
            created = os.fstat(dest.fileno())
            try:
                with source.open('rb') as src:
                    shutil.copyfileobj(src, dest, 1024 * 1024)
                dest.flush()
                os.fsync(dest.fileno())
                if identity(target)['sha256'] != expected['sha256']:
                    raise ValueError('Delivered file checksum mismatch')
            except BaseException:
                dest.close()
                if target.exists() and os.path.samestat(created, target.stat()):
                    target.unlink()
                raise
    return dict(sha256=expected['sha256'], bytes=expected['size'])
