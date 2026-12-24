"""CFR review media, canonical graphics and deterministic FFmpeg export."""
import hashlib
import json
import re
import subprocess
import tempfile
import time
from fractions import Fraction
from pathlib import Path
from local_model import read, write, duration, validate, check_export_request
from media_probe import identity, assess_timestamps
from delivery import color_filter, tone_map, verify_movie, publish_movie, verify_sdr
from source_binding import mapping, unchanged
from working_media import working_size, within_budget

HERE = Path(__file__).resolve().parent

def run(args):
    result = subprocess.run([str(a) for a in args], capture_output=True, text=True, encoding='utf-8', errors='replace')
    if result.returncode:
        raise ValueError(result.stderr[-3000:] or result.stdout[-3000:])
    return result.stdout

def probe(path):
    return json.loads(run(['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', path]))


def run_progress(args, fps, progress):
    """Read encoded video time without buffering stderr or counting clips."""
    with tempfile.TemporaryFile(mode='w+t', encoding='utf-8') as errors:
        with subprocess.Popen([str(a) for a in [args[0], '-progress', 'pipe:1', '-nostats', *args[1:]]],
                stdout=subprocess.PIPE, stderr=errors, text=True, encoding='utf-8', errors='replace') as process:
            batch = {}
            for line in process.stdout:
                key, sep, value = line.strip().partition('=')
                if sep: batch[key] = value
                if key == 'progress':
                    if batch.get('frame', '').isdigit():
                        progress(float(Fraction(int(batch['frame'])) / Fraction(str(fps))))
                    elif batch.get('out_time_us', '').lstrip('-').isdigit():
                        progress(max(0, int(batch['out_time_us']) / 1e6))
                    batch = {}
            if process.wait():
                errors.seek(0)
                raise ValueError(errors.read()[-3000:] or 'Video encoding failed')


def original_bitrate(project):
    """Duration-weighted original VIDEO bitrate; never substitute proxy/container rate."""
    assets = {a['id']: a for a in project['assets']}
    weights = {}
    for clip in project['clips']:
        key = clip['assetId']
        weights[key] = weights.get(key, 0) + duration(clip)
    total = 0
    for key, weight in weights.items():
        asset = assets[key]
        info = asset.get('sourceProbe')
        if not info and asset.get('originalPath'):
            try: info = probe(asset['originalPath'])
            except (ValueError, OSError): return None
        video = next((s for s in (info or {}).get('streams', []) if s.get('codec_type') == 'video'), {})
        try: bitrate = int(video.get('bit_rate', 0))
        except (TypeError, ValueError): return None
        if bitrate <= 0: return None
        total += weight * bitrate
    return round(total / sum(weights.values())) if weights else None

def source_settings(info):
    video = next(s for s in info['streams'] if s['codec_type'] == 'video')
    rates = [video.get('r_frame_rate'), video.get('avg_frame_rate')]
    rate = next((Fraction(r) for r in rates if r and r != '0/0' and 1 <= Fraction(r) <= 240), None)
    if rate is None:
        raise ValueError('Cannot determine source frame rate; specify a verified rate')
    sar = video.get('sample_aspect_ratio', '1:1')
    sar = Fraction(sar.replace(':', '/')) if sar not in ('N/A', '0:1') else Fraction(1)
    width, height = round(video['width'] * sar), video['height']
    rotation = next((int(s.get('rotation', 0)) for s in video.get('side_data_list', []) if 'rotation' in s), int(video.get('tags', {}).get('rotate', 0)))
    if abs(rotation) % 180 == 90:
        width, height = height, width
    audio = next((s for s in info['streams'] if s['codec_type'] == 'audio'), None)
    return dict(width=width, height=height, fps=str(rate),
                audio=dict(sampleRate=int(audio['sample_rate']), channels=int(audio['channels'])) if audio else None,
                color={k: video[k] for k in ('color_space', 'color_transfer', 'color_primaries', 'color_range') if k in video},
                variableFrameRate=video.get('r_frame_rate') != video.get('avg_frame_rate'))


def direct_media(source, output=None, seek_copy=None):
    """Bind a compatible full MP4 directly. Read sample timestamps, no pixel decode.

    Strict on purpose. Keep the existing media command for VFR, rotated, trimmed,
    oversized, unsupported, or awkward-to-seek recordings.
    """
    if output is not None:
        output = Path(output).resolve()
        if output.exists() or output.suffix.lower() != '.json':
            raise ValueError('Choose a new metadata .json path')
    source = Path(source).resolve()
    fingerprint = identity(source)
    info = probe(source)
    videos = [s for s in info['streams'] if s['codec_type'] == 'video']
    audio = [s for s in info['streams'] if s['codec_type'] == 'audio']
    message = 'Use the media command for this source. Direct playback requires '
    if (source.suffix.lower() != '.mp4' or 'mp4' not in info['format']['format_name'].split(',')
            or len(videos) != 1 or len(audio) > 1 or
            any(s.get('codec_name') != 'aac' or s.get('channels') not in (1, 2)
                or s.get('profile') != 'LC' for s in audio)):
        raise ValueError(message + 'a single AVC MP4 video and optional mono/stereo AAC-LC')
    v = videos[0]
    settings = source_settings(info)
    w, h = v['width'], v['height']
    if (not within_budget(w, h) or w % 2 or h % 2 or v.get('codec_tag_string') != 'avc1'
            or v.get('codec_name') != 'h264' or v.get('pix_fmt') != 'yuv420p'
            or v.get('field_order') != 'progressive'
            or v.get('sample_aspect_ratio', '1:1') not in ('1:1', 'N/A')
            or tone_map(v) is not None
            or any('rotation' in d or 'displaymatrix' in d for d in v.get('side_data_list', []))
            or int(v.get('tags', {}).get('rotate', 0))):
        raise ValueError(message + 'square-pixel, unrotated, progressive SDR AVC up to 1080p')
    if (settings['variableFrameRate'] or int(v.get('nb_frames', 0)) < 3 or
            Fraction(info['format'].get('start_time', '-1')) != 0 or
            any(s.get('start_pts') != 0 for s in videos + audio)):
        raise ValueError(message + 'a full recording with zero origin and one frame rate')
    # AVC packets can be in decode order. An MP4 sample carries its presentation
    # time. Check the complete sorted grid, including the final sample duration.
    from avc_seek import sync_samples, indexed_copy
    packets = run(['ffprobe', '-v', 'error', '-fflags', '+noparse+nofillin',
                   '-select_streams', 'v:0', '-show_entries', 'packet=pts,size,pos,flags',
                   '-of', 'compact=p=0:nk=0', source]).splitlines()
    fps = Fraction(settings['fps'])
    base = Fraction(v['time_base'])
    pts, marked, closed = sync_samples(source, packets, int(v.get('nal_length_size', 0)))
    grid = assess_timestamps(sorted(pts), base, [fps])
    if (grid['firstPts'] != 0 or str(fps) not in grid['fittedRates']
            or grid['frameCount'] != int(v['nb_frames'])
            or grid['maxGridErrorTicks'][str(fps)] != 0
            or int(v.get('duration_ts', -1)) * base * fps != grid['frameCount']):
        raise ValueError(message + 'one AVC sample per exact CFR presentation timestamp')
    unchanged(fingerprint)
    result = dict(path=str(source), originalPath=str(source), frames=grid['frameCount'],
                  fps=str(fps), width=w, height=h, audio=settings['audio'], hasAudio=bool(audio),
                  sourceSettings=settings, sourceProbe=info, sourceIdentity=fingerprint,
                  sourceStartSeconds=0, sourceMapping=mapping(info), timing='cfr-original',
                  workingResolutionPolicy='max-1080p', timingAudit=grid,
                  mapping='Verified full MP4 sample grid. PTS seconds = frame / fps.')
    if marked != closed:
        copy = indexed_copy(source, seek_copy, marked, closed)
        unchanged(fingerprint)
        # Review uses the conservative sync index. Original binding and the
        # final encoder continue to use the exact input container.
        verified = direct_media(copy)
        if verified['sourceMapping'] != result['sourceMapping']:
            raise ValueError('Clock mismatch after indexing. Use the media command.')
        result.update(path=str(copy), timing='cfr-proxy', reviewIndex=dict(
            method='IDR only', originalEntries=len(marked), kept=len(closed),
            sha256=verified['sourceIdentity']['sha256']))
    if output is not None:
        write(output, result)
    return result


def prepare_media(source, output, fps=None, width=None, start=0, length=None):
    source, output = Path(source).resolve(), Path(output).resolve()
    if output.exists() or source == output:
        raise ValueError('Use a new media path')
    info = probe(source)
    fingerprint = identity(source)
    settings = source_settings(info)
    rate = Fraction(str(fps or settings['fps']))
    target_width, target_height = working_size(settings['width'], settings['height'], width)
    if not 1 <= rate <= 240 or not 2 <= target_width <= 8192 or not 2 <= target_height <= 8192 or start < 0 or (length is not None and length <= 0):
        raise ValueError('Invalid media parameters')
    video = next(s for s in info['streams'] if s['codec_type'] == 'video')
    transform = tone_map(video)
    if transform:
        filters = run(['ffmpeg', '-hide_banner', '-filters'])
        if any(not re.search(r'\s'+name+r'\s', filters) for name in ('zscale', 'tonemap', 'sidedata')):
            raise ValueError('Install FFmpeg with zscale, tonemap and sidedata for HDR to SDR conversion')
    output.parent.mkdir(parents=True, exist_ok=True)
    clock = mapping(info, start)
    from local_render import source_input, grid_filter
    bound = {'originalPath': str(source), 'sourceMapping': clock}
    _, grid = grid_filter(bound, 0, rate)
    args = source_input(bound, Fraction(clock['originSeconds'])) + ['-n']
    if length is not None:
        args += ['-t', length]
    args += ['-map', '0:v:0', '-map', '0:a:0?', '-vf',
        f'{grid},{color_filter(transform)}scale={target_width}:{target_height}:force_original_aspect_ratio=decrease,pad={target_width}:{target_height}:(ow-iw)/2:(oh-ih)/2,setsar=1',
        '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '19', '-pix_fmt', 'yuv420p', '-g', str(round(float(rate))),
        '-c:a', 'aac']
    if settings['audio']:
        args += ['-af', f"atrim=start={float(Fraction(clock['originSeconds'])):.9f},asetpts=PTS-({clock['originSeconds']})/TB,aresample=async=1:first_pts=0",
                 '-ar', settings['audio']['sampleRate'], '-ac', settings['audio']['channels']]
    color = transform['output'] if transform else settings['color']
    for key, option in [('color_space', '-colorspace'), ('color_transfer', '-color_trc'), ('color_primaries', '-color_primaries'), ('color_range', '-color_range')]:
        value = color.get(key)
        if value and value not in ('unknown', 'unspecified'):
            args += [option, value]
    args += ['-movflags', '+faststart', output]
    run(args)
    unchanged(fingerprint)
    checked = probe(output)
    stream = next(s for s in checked['streams'] if s['codec_type'] == 'video')
    if transform:
        verify_sdr(stream)
    result = {'path': str(output), 'frames': int(stream['nb_frames']), 'fps': str(rate),
        'width': stream['width'], 'height': stream['height'], 'audio': source_settings(checked)['audio'],
        'sourceSettings': settings, 'workingResolutionPolicy': 'max-1080p',
        'hasAudio': any(s['codec_type'] == 'audio' for s in checked['streams']),
        'originalPath': str(source), 'sourceStartSeconds': start, 'sourceProbe': info,
        'sourceIdentity': fingerprint, 'sourceMapping': clock,
        'timing': 'cfr-proxy', 'mapping': 'original PTS time = sourceMapping.originSeconds + frame / fps; resampled frames are not original frame numbers'}
    if transform:
        result['colorTransform'] = transform
    write(output.with_suffix('.media.json'), result)
    return result

def frame_image(asset, frame, fps, output):
    if type(frame) is not int or frame < 0 or frame >= asset['frames']:
        raise ValueError('Frame outside source')
    output = Path(output)
    if not output.exists():
        output.parent.mkdir(parents=True, exist_ok=True)
        # Seek to the presentation timestamp of the CFR frame, not a keyframe approximation.
        run(['ffmpeg', '-v', 'error', '-nostdin', '-y', '-ss', f'{float(Fraction(frame)/Fraction(str(fps))):.9f}',
            '-i', asset['path'], '-frames:v', '1', '-q:v', '2', output])
    return output

def render_graphics(project, directory):
    from score_cards import check_cards
    check_cards(project)
    directory = Path(directory)
    entries = [{k: o[k] for k in ('id', 'component', 'props', 'placement', 'naturalHeight', 'outputLanguage', 'scoreMode', 'view') if k in o} for o in project.get('overlays', [])]
    if not entries:
        return project
    request = {'canvas': {'width': project['width'], 'height': project['height']}, 'layout': 'fit', 'entries': entries, 'outputLanguage': project.get('outputLanguage', 'zh-CN')}
    if project.get('browserChannel'):
        request['browserChannel'] = project['browserChannel']
    template_manifest = (HERE.parent / 'examples/ui-manifest.json').read_bytes()
    digest = hashlib.sha256(json.dumps(request, sort_keys=True).encode() + template_manifest).hexdigest()[:16]
    out = directory / 'graphics' / digest
    manifest = out / 'render-manifest.json'
    if not manifest.exists():
        # Preserve an interrupted render; retry into a fresh directory.
        if out.exists():
            out = out.with_name(digest + '-' + str(time.time_ns()))
            manifest = out / 'render-manifest.json'
        request_file = directory / ('graphics-' + digest + '.json')
        write(request_file, request)
        run(['node', HERE / 'render_overlays.cjs', request_file, out])
    result = read(manifest)
    rendered = {r['id']: r for r in result['entries']}
    for o in project['overlays']:
        o['image'] = str(out / (o['id'] + '.png'))
        if o['component'] == 'scoreboard':
            entry = rendered[o['id']]
            o['renderedScore'] = {'props': o.get('props', {}).copy(), 'pngSha256': entry['pngSha256']}
    project['graphicsManifest'] = str(manifest)
    return project

def export_clips(project, scope='full', clip_ids=None):
    """Validate an explicit export scope and retain master order, including holds."""
    if scope not in ('full', 'selected'):
        raise ValueError('Export scope must be full or selected')
    if scope == 'full':
        return list(project['clips'])
    if not isinstance(clip_ids, list) or not clip_ids or any(not isinstance(x, str) for x in clip_ids):
        raise ValueError('Select at least one clip to export')
    ids = set(clip_ids)
    if len(ids) != len(clip_ids) or ids - {c['id'] for c in project['clips']}:
        raise ValueError('Export selection contains duplicate or unknown clips')
    return [c for c in project['clips'] if c['id'] in ids]


def export_settings(project, options=None):
    options = options or {}
    if not isinstance(options, dict):
        raise ValueError('Export options must be an object')
    scope = options.get('scope', 'full')
    clips = export_clips(project, scope, options.get('clipIds'))
    defaults = {**{k: project[k] for k in ('width', 'height', 'fps')}, **project.get('exportDefaults', {})}
    result = {k: options.get(k, defaults[k]) for k in ('width', 'height', 'fps')}
    result.update(scope=scope, clipIds=[c['id'] for c in clips])
    if options.get('cut', 'edit') not in ('edit', 'play'):
        raise ValueError('Choose edit or play')
    if options.get('cut') == 'play':
        result.update(cut='play', leadMs=options.get('leadMs', 850), tailMs=options.get('tailMs', 600))
    for key in ('width', 'height'):
        if type(result[key]) is not int or not 2 <= result[key] <= 8192 or result[key] % 2:
            raise ValueError('Use even output dimensions from 2 to 8192')
    try:
        rate = Fraction(str(result['fps']))
    except (ValueError, ZeroDivisionError):
        raise ValueError('Use a valid positive output frame rate') from None
    if not 1 <= rate <= 240:
        raise ValueError('Output fps must be between 1 and 240')
    result['fps'] = str(rate)
    choice = options.get('bitrate', 'quality')
    source_rate = original_bitrate({**project, 'clips': clips})
    if choice == 'quality': target_rate = None
    elif choice == 'source':
        if source_rate is None: raise ValueError('Original video bitrate unavailable')
        target_rate = source_rate
    else:
        if isinstance(choice, bool) or not re.fullmatch(r'\d+', str(choice)) or not 100_000 <= int(choice) <= 500_000_000:
            raise ValueError('Use a video bitrate from 100000 to 500000000 bits/s')
        target_rate = int(choice)
    result.update(bitrate=str(choice), videoBitrate=target_rate, sourceVideoBitrate=source_rate)
    filename = options.get('filename', 'edited.mp4')
    if not isinstance(filename, str) or not filename.strip():
        raise ValueError('Output filename is required')
    filename = filename.strip()
    if not filename.lower().endswith('.mp4'):
        filename += '.mp4'
    if not filename or len(filename) > 180 or re.search(r'[<>:"/\\|?*\x00-\x1f]', filename) or filename.startswith('.') or filename[-5:-4] in (' ', '.') or re.fullmatch(r'(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?', filename):
        raise ValueError('Use a valid MP4 filename without directory separators')
    result['filename'] = filename
    result['audio'] = project.get('audio', next((a.get('audio') for a in project['assets'] if a.get('audio')), None))
    if 'audio' not in project and not result['audio']:
        asset = next((a for a in project['assets'] if a.get('hasAudio')), None)
        if asset:
            result['audio'] = asset.get('sourceSettings', {}).get('audio')
    return result


def export_video(project, directory, progress=lambda value: None, options=None, target=None, *,
                 user_requested=False, compositor=None, projection=None):
    from local_render import preflight, encode
    validate(project)
    check_export_request(project, user_requested)
    settings = export_settings(project, options)
    target = Path(target).resolve() if target else Path(directory).resolve() / settings['filename']
    if target.exists():
        raise ValueError('Output file already exists; choose another filename')
    directory = Path(directory).resolve()
    if directory.exists():
        raise ValueError('Use a new export directory')
    if (settings.get('cut') == 'play') != bool(projection):
        raise ValueError('Missing or unexpected play cut plan')
    from play_cut import apply
    render, ranges, timeline_frames, master_frame = apply(project, set(settings['clipIds']), projection)
    if projection:
        settings['sourceVideoBitrate'] = original_bitrate(render)
        if settings['bitrate'] == 'source':
            settings['videoBitrate'] = settings['sourceVideoBitrate']
    from score_cards import check_cards, verify_graphics
    score_count = check_cards(project, render['clips'])
    verify_graphics(render)
    fingerprints = preflight(render)  # Before creating ANY export files; no proxy fallback.
    directory.mkdir(parents=True)
    write(directory / 'project-snapshot.json', project)
    final_path = directory / '.encoded.mp4'
    def report_progress(value, stage='encoding'):
        progress(dict(state='running', stage=stage, progressPercent=value))
    report_progress(0)
    resources = encode(render, settings, final_path, fingerprints, report_progress, compositor=compositor)
    report_progress(99, 'finalizing')
    result = verify_movie(final_path, frames=resources['frames'], fps=settings['fps'],
                          width=settings['width'], height=settings['height'],
                          audio=settings['audio'] or dict(sampleRate=48000, channels=2))
    file = publish_movie(final_path, target)
    report = {'state': 'complete', 'progressPercent': 100, 'stage': 'complete',
        'durationSeconds': float(Fraction(resources['frames']) / Fraction(settings['fps'])),
        'path': str(target), 'revision': project['revision'], 'frames': resources['frames'],
        'settings': settings, 'timelineFrames': timeline_frames, 'fullTimelineFrames': master_frame, 'ranges': ranges,
        'warnings': project.get('needsRebuild', []), 'userRequested': user_requested,
        **file, 'probe': result, 'render': resources, 'verifiedDecode': True, 'ledgerScorecards': score_count,
        'colorTransforms': {a['id']: a['colorTransform'] for a in project['assets']
                            if a['id'] in fingerprints and a.get('colorTransform')},
        'originals': list(fingerprints.values())}
    if projection:
        report['playCut'] = projection
    write(directory / 'export.json', report)
    final_path.unlink()  # Only the known duplicate created by this invocation.
    progress(report)
    return report
