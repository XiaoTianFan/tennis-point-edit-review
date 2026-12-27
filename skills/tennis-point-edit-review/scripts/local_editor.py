"""Local-only tennis timeline: init, serve, context, update and render commands."""
import argparse
import copy
import json
import mimetypes
import os
import hashlib
import shutil
import subprocess
import secrets
import threading
import time
import webbrowser
import sys
from fractions import Fraction
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse
from local_model import SCHEMA, Store, Conflict, context, read, write, validate, check_export_request
from local_media import prepare_media, frame_image, render_graphics, export_video, export_settings, probe, source_settings
from job_workspace import create_workspace, add_create_arguments

WEB = Path(__file__).resolve().parent / 'local_web'

def initialize(plan, directory, base=None):
    directory = Path(directory).resolve()
    if directory.exists():
        raise ValueError('Create a new project directory')
    p = copy.deepcopy(plan)
    p.update(schema=SCHEMA, projectId=secrets.token_hex(12), revision=0, answers={}, approval={}, needsRebuild=[], undo=[], redo=[], events=[])
    p.setdefault('overlays', [])
    base = Path(base or Path.cwd())
    for asset in p['assets']:
        if 'metadata' in asset:
            asset.update(read(base / asset.pop('metadata')))
        asset['path'] = str((base / asset['path']).resolve())
        info = probe(asset['path'])
        video = next(s for s in info['streams'] if s['codec_type'] == 'video')
        if asset.get('timing') == 'cfr-original':
            from local_media import direct_media
            if asset['path'] != asset.get('originalPath') or asset.get('sourceStartSeconds') != 0:
                raise ValueError('Direct media must use the full original')
            # Recheck even on a hand-edited plan. Never trust a claimed CFR
            # original just because its metadata path is valid.
            verified = direct_media(asset['path'])
            if (verified['sourceIdentity']['sha256'] != asset.get('sourceIdentity', {}).get('sha256')
                    or verified['sourceMapping'] != asset.get('sourceMapping')):
                raise ValueError('Direct source changed. Check its identity and presentation clock.')
            asset.update(verified)
        elif asset.get('timing') != 'cfr-proxy' or video['r_frame_rate'] != video['avg_frame_rate']:
            raise ValueError('Prepare a CFR asset with the media command first')
        settings = source_settings(info)
        for key in ('fps', 'width', 'height', 'audio'):
            p.setdefault(key, settings[key])
        asset.update(width=settings['width'], height=settings['height'], audio=settings['audio'], fps=settings['fps'])
        if Fraction(video['avg_frame_rate']) != Fraction(str(p['fps'])):
            raise ValueError('Asset fps must match timeline fps')
        asset['frames'] = int(video['nb_frames'])
        asset['hasAudio'] = any(s['codec_type'] == 'audio' for s in info['streams'])
        # New projects retain original output size independently of the working canvas.
        original = asset.get('sourceSettings', settings)
        p.setdefault('exportDefaults', {k: original[k] + original[k] % 2 for k in ('width', 'height')})
    # Seconds-based plans are portable across source rates; explicit frame plans stay unchanged.
    for item in p['clips'] + p['overlays']:
        for prefix in ('in', 'out', 'duration', 'start', 'end'):
            key = prefix + 'Seconds'
            frame_key = prefix + ('Frames' if prefix == 'duration' else 'Frame')
            if key in item:
                if frame_key in item:
                    raise ValueError('Specify seconds or frames, not both: ' + key)
                item[frame_key] = round(Fraction(str(item.pop(key))) * Fraction(str(p['fps'])))
    validate(p, check_files=True)
    directory.mkdir(parents=True)
    render_graphics(p, directory)
    write(directory / 'project.json', p)
    return p

def pick_directory(initial):
    # A hidden server's startup window state must not hide its native chooser.
    launch = {}
    if sys.platform == 'win32':
        startup = subprocess.STARTUPINFO()
        startup.dwFlags = subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = 1  # SW_SHOWNORMAL
        launch = dict(startupinfo=startup, creationflags=subprocess.CREATE_NO_WINDOW)
    result = subprocess.run([sys.executable, str(WEB.parent / 'local_picker.py'), str(initial)], capture_output=True, text=True, encoding='utf-8', **launch)
    if result.returncode:
        raise ValueError('Native folder picker unavailable; enter the folder path instead')
    return json.loads(result.stdout)['directory']

def make_server(directory, port=0, library=None, also=(), match_kit=None):
    # One launched session can expose an explicit list of review directories.
    # Bind every request (including media, thumbnails and export polling) to
    # an opaque key. There is no process-global "current" project.
    catalog, entries, paths, identities = [], {}, set(), set()
    for folder in (directory, *also):
        source = Store(folder)
        value = source.get()
        identity = value.get('projectId')
        if source.directory in paths or (identity and identity in identities):
            raise ValueError('Choose distinct projects, each with its own project identity')
        paths.add(source.directory)
        if identity:
            identities.add(identity)
        key = hashlib.sha256(str(identity or source.directory).encode()).hexdigest()[:24]
        catalog.append(dict(id=key, title=value['title']))
        entries[key] = (source, {'state': 'idle'}, identity)
    token = secrets.token_urlsafe(32)
    job_lock = threading.Lock()
    frame_lock = threading.Lock()
    picker_lock = threading.Lock()
    match_lock = threading.Lock()
    match_kit = match_kit or os.environ.get('TENNIS_MATCH_KIT')

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, value, code=200):
            body = json.dumps(value, ensure_ascii=False).encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            self.wfile.write(body)

        def authorized(self):
            expected = f'127.0.0.1:{self.server.server_port}'
            if self.headers.get('Host') != expected:
                return False
            origin = self.headers.get('Origin')
            if origin and origin != 'http://' + expected:
                return False
            supplied = self.headers.get('X-Session-Token') or parse_qs(urlparse(self.path).query).get('token', [''])[0]
            return secrets.compare_digest(supplied, token)

        def project_scope(self):
            ids = parse_qs(urlparse(self.path).query, keep_blank_values=True).get('project')
            if ids is None and len(entries) == 1:
                ids = [catalog[0]['id']]
            if not ids or len(ids) != 1 or ids[0] not in entries:
                raise ValueError('Select one open project')
            store, job, identity = entries[ids[0]]
            project = store.get()
            if identity != project.get('projectId'):
                raise ValueError('Project identity changed. Restart the review session.')
            return store, job, project

        def send_file(self, path, mime=None, ranges=False):
            path = Path(path)
            size = path.stat().st_size
            start, end, status = 0, size-1, 200
            if ranges and self.headers.get('Range'):
                import re
                match = re.fullmatch(r'bytes=(\d*)-(\d*)', self.headers['Range'])
                if not match or not any(match.groups()):
                    self.reply({'error': 'Unsupported range'}, 416)
                    return
                if match[1]:
                    start, end = int(match[1]), min(size-1, int(match[2]) if match[2] else size-1)
                else:
                    start = max(0, size-int(match[2]))
                if start > end or start >= size:
                    self.send_response(416)
                    self.send_header('Content-Range', f'bytes */{size}')
                    self.end_headers()
                    return
                status = 206
            self.send_response(status)
            self.send_header('Content-Type', mime or mimetypes.guess_type(path)[0] or 'application/octet-stream')
            self.send_header('Content-Length', str(end-start+1))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy', "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            if ranges:
                self.send_header('Accept-Ranges', 'bytes')
            if status == 206:
                self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
            self.end_headers()
            if self.command != 'HEAD':
                with path.open('rb') as f:
                    f.seek(start)
                    remaining = end-start+1
                    while remaining:
                        chunk = f.read(min(65536, remaining))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            try:
                route = unquote(urlparse(self.path).path)
                public = {'/': 'index.html', '/app.js': 'app.js', '/connection.js': 'connection.js', '/model.js': 'model.js', '/review.js': 'review.js', '/vision-review.js': 'vision-review.js', '/timeline.js': 'timeline.js', '/player.js': 'player.js', '/style.css': 'style.css', '/i18n.js': 'i18n.js', '/view-state.js': 'view-state.js'}
                for asset in ('court.css', 'coach.css', 'coach.js', 'coach-plots.js', 'coach-panel.js',
                              'coach-ui.js', 'coach-form.js', 'coach-streak.js', 'coach-map.js', 'coach-compare.js',
                              'coach-stats.mjs', 'coach-labels.mjs', 'coach-brief.mjs', 'coach-tactics.mjs',
                              'coach-zones.mjs', 'coach-court.js', 'coach-rallies.js', 'coach-practice.js',
                              'coach-movement.mjs'):
                    public['/' + asset] = asset
                if route in public or route == '/favicon.ico':
                    if self.headers.get('Host') != f'127.0.0.1:{self.server.server_port}':
                        self.reply({'error': 'Invalid host'}, 403)
                        return
                    if route == '/favicon.ico':
                        self.send_response(204)
                        self.end_headers()
                        return
                    self.send_file(WEB / public[route], 'text/javascript; charset=utf-8' if route.endswith(('.js', '.mjs')) else None)
                    return
                if not self.authorized():
                    self.reply({'error': 'Open the launch URL containing this session token'}, 403)
                    return
                if route == '/api/projects':
                    self.reply(catalog)
                    return
                store, job, p = self.project_scope()
                if route == '/api/project':
                    self.reply(p)
                elif route == '/api/coach':
                    from coach import bundle
                    self.reply(bundle(store, library))
                elif route == '/api/coach/match':
                    linked = job.get('state') == 'complete' and job.get('revision') == p['revision'] and job.get('userRequested') is True
                    self.reply(dict(enabled=bool(match_kit), edited=Path(job['path']).name if linked else None))
                elif route == '/api/context':
                    self.reply({**context(p), 'projectPath': str(store.path)})
                elif route == '/api/job':
                    self.reply(job.copy())
                elif route == '/api/export-settings':
                    query = parse_qs(urlparse(self.path).query)
                    options = dict(scope=query.get('scope', ['full'])[0], clipIds=query.get('clipId', []),
                                   cut=query.get('cut', ['edit'])[0], leadMs=int(query.get('leadMs', ['850'])[0]))
                    settings = export_settings(p, options)
                    if settings.get('cut') == 'play':
                        from play_cut import prepare
                        settings['playCut'] = prepare(store, p, settings)
                    self.reply({**settings, 'directory': str(store.directory / 'exports')})
                elif route == '/api/export':
                    if job.get('state') != 'complete':
                        raise ValueError('No completed export')
                    self.send_file(job['path'], 'video/mp4', True)
                elif route == '/api/frame':
                    query = parse_qs(urlparse(self.path).query)
                    asset = next(a for a in p['assets'] if a['id'] == query['asset'][0])
                    frame = int(query['frame'][0])
                    stamp = str(Path(asset['path']).stat().st_mtime_ns)
                    cache = hashlib.sha256((asset['path'] + stamp + str(p['fps'])).encode()).hexdigest()[:16]
                    with frame_lock:
                        path = frame_image(asset, frame, p['fps'], store.directory / 'frames' / f'{asset["id"]}-{cache}-{frame}.jpg')
                    self.send_file(path, 'image/jpeg')
                elif route.startswith('/media/'):
                    asset = next(a for a in p['assets'] if a['id'] == route[7:])
                    self.send_file(asset['path'], 'video/mp4', True)
                elif route.startswith('/graphics/'):
                    overlay = next(o for o in p['overlays'] if o['id'] == route[10:])
                    self.send_file(overlay['image'], 'image/png')
                else:
                    self.reply({'error': 'Not found'}, 404)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass
            except (ValueError, KeyError, StopIteration, OSError) as e:
                self.reply({'error': str(e) or 'Missing project resource'}, 400)

        def do_POST(self):
            try:
                if not self.authorized():
                    self.reply({'error': 'Invalid session or origin'}, 403)
                    return
                size = int(self.headers.get('Content-Length', '0'))
                if not 0 < size <= (32_000_000 if urlparse(self.path).path == '/api/coach' else 2_000_000):
                    raise ValueError('Invalid request size')
                data = json.loads(self.rfile.read(size))
                route = urlparse(self.path).path
                store, job, p = self.project_scope()
                if route == '/api/coach':
                    from coach import bundle
                    self.reply(bundle(store, library, data))
                elif route == '/api/coach/match':
                    from coach_exchange_series import default_series, export, load_series
                    from job_workspace import safe_path
                    if not match_kit:
                        raise ValueError('Set TENNIS_MATCH_KIT before launching the editor')
                    if (not isinstance(data, dict) or set(data) != {'revision', 'coachRevision', 'edited'}
                            or any(type(data[k]) is not int for k in ('revision', 'coachRevision'))
                            or type(data['edited']) is not bool):
                        raise ValueError('Check the project and coaching revisions')
                    if not match_lock.acquire(blocking=False):
                        raise Conflict('A match export is already running')
                    try:
                        # The browser selects no paths, IDs or file digests. Only the
                        # exact verified render in this local session can be attached.
                        with job_lock:
                            link = job.copy() if data['edited'] else {}
                        if data['edited'] and (link.get('state') != 'complete' or
                                              link.get('revision') != data['revision'] or not link.get('receipt')):
                            raise Conflict('Choose a completed export for this project revision')
                        series = safe_path(default_series(store))
                        old, previous, _ = load_series(series)
                        if old and old['matchRef']:
                            raise Conflict('Use match-export with the service series')
                        result = export(store, series, None, match_kit, previous=previous, default_match=True,
                                        edited_video=link.get('path'), edit_receipt=link.get('receipt'),
                                        expected_versions=(data['revision'], data['coachRevision']))
                        file = safe_path(result['matchFile'])
                        self.send_response(200)
                        self.send_header('Content-Type', 'application/json')
                        self.send_header('Content-Disposition', 'attachment; filename="match.json"')
                        self.send_header('Content-Length', str(file.stat().st_size))
                        self.send_header('Cache-Control', 'no-store')
                        self.send_header('X-Match-Checks', str(result['review']['revisit']))
                        self.send_header('X-Match-SHA256', result['matchSha256'])
                        self.end_headers()
                        with file.open('rb') as stream:
                            shutil.copyfileobj(stream, self.wfile)
                    finally:
                        match_lock.release()
                elif route == '/api/coach/practice':
                    from coach_practice import practice
                    self.reply(practice(store, library, data))
                elif route == '/api/coach/map':
                    from coach_record import check_view, keyed
                    p = store.get()
                    self.reply(check_view({**data, 'confirmed': False}, keyed(p['assets'], 'asset'),
                                          Fraction(str(p['fps']))))
                elif route == '/api/coach/transfer':
                    from coach_pan import transfer
                    from coach_record import load, keyed
                    p = store.get()
                    saved = load(store, p)
                    if (saved['stale'] or p['revision'] != data['revision'] or
                            saved['revision'] != data['coachRevision']):
                        raise Conflict('Reload before transferring a map')
                    view = keyed(saved['record']['views'], 'view')[data['viewId']]
                    self.reply(transfer(p, view, data['reference'], data['target'],
                                        lower_graphics=data.get('lowerGraphics', False)))
                elif route in ('/api/coach/motion', '/api/coach/paint'):
                    from coach_measure import motion, paint
                    p = store.get()
                    if data['revision'] != p['revision']:
                        raise Conflict('Reload before checking the camera')
                    if route == '/api/coach/paint':
                        self.reply(paint(p, data['view'], data['at'], auto=data.get('auto') is True))
                    else:
                        self.reply(motion(p, data['view'], data['start'], data['stop']))
                elif route in ('/api/coach/trace', '/api/coach/streak'):
                    from coach_record import load
                    from coach_measure import preview_track
                    p = store.get()
                    saved = load(store, p)
                    if (saved['stale'] or p['revision'] != data['revision'] or
                            saved['revision'] != data['coachRevision']):
                        raise Conflict('Reload before checking ball centres')
                    if route == '/api/coach/streak':
                        from coach_streak import streak
                        self.reply(streak(p, saved['record'], data['draft']))
                    else:
                        self.reply(preview_track(p, saved['record'], data['draft']))
                elif route == '/api/operation':
                    self.reply(store.apply(data['revision'], data['operation']))
                elif route == '/api/handoff':
                    with store.locked():
                        p = store.get()
                        if data['revision'] != p['revision']:
                            raise Conflict('Reload before exporting review')
                        value = {**context(p), 'projectPath': str(store.path)}
                        write(store.directory / 'agent-context.json', value)
                        write(store.directory / 'review.json', value['review'])
                        if value.get('visionReview'):
                            write(store.directory / 'vision-review.json', value['visionReview'])
                    self.reply(value)
                elif route == '/api/pick-directory':
                    if not picker_lock.acquire(blocking=False):
                        raise Conflict('Folder picker already open')
                    try:
                        initial = Path(data.get('directory') or store.directory)
                        self.reply({'directory': pick_directory(initial if initial.is_dir() else store.directory)})
                    finally:
                        picker_lock.release()
                elif route == '/api/render':
                    p = store.get()
                    if data['revision'] != p['revision']:
                        raise Conflict('Reload before exporting video')
                    user_requested = data.get('userRequested', False)
                    check_export_request(p, user_requested)
                    options = export_settings(p, data.get('options'))
                    extra = {}
                    if options.get('cut') == 'play':
                        from play_cut import prepare
                        extra['projection'] = prepare(store, p, options)
                        if extra['projection']['key'] != data['options'].get('planKey'):
                            raise Conflict('Serve evidence changed. Refresh the export settings.')
                    destination = Path(data.get('directory') or store.directory / 'exports').expanduser()
                    if not destination.is_absolute():
                        raise ValueError('Use an absolute destination folder path')
                    destination.mkdir(parents=True, exist_ok=True)
                    target = destination.resolve() / options['filename']
                    if target.exists():
                        raise ValueError('Output file already exists; choose another filename')
                    with job_lock:
                        if job.get('state') == 'running':
                            raise Conflict('Export already running')
                        job.clear()
                        job.update(state='running', revision=p['revision'], progressPercent=0, stage='compositing', settings=options)
                    def export():
                        try:
                            folder = store.directory / 'exports' / f'r{p["revision"]}-{time.time_ns()}'
                            def progress(value):
                                with job_lock:
                                    job.update(value)
                                    if value.get('state') == 'complete':
                                        job['receipt'] = str(folder / 'export.json')
                            export_video(p, folder, progress, options, target, user_requested=user_requested, **extra)
                        except Exception as e:
                            job.update(state='failed', error=str(e))
                    threading.Thread(target=export, daemon=True).start()
                    self.reply(job.copy(), 202)
                else:
                    self.reply({'error': 'Not found'}, 404)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass
            except Conflict as e:
                self.reply({'error': str(e)}, 409)
            except (ValueError, KeyError, TypeError, StopIteration, OSError, ImportError, subprocess.SubprocessError) as e:
                self.reply({'error': str(e) or 'Invalid operation'}, 400)

    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.daemon_threads = True
    server.launch_url = f'http://127.0.0.1:{server.server_port}/#token={token}'
    return server

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('doctor', help='Check terminal dependencies without starting a browser')
    add_create_arguments(sub.add_parser('workspace', help='Create an organized job in the saved repository outputs'))
    media = sub.add_parser('media', help='Create a browser-compatible CFR source proxy')
    media.add_argument('source'); media.add_argument('output'); media.add_argument('--fps')
    media.add_argument('--width', type=int, help='Working width within 1080p; final output size is independent'); media.add_argument('--start', type=float, default=0)
    media.add_argument('--duration', type=float)
    direct = sub.add_parser('direct', help='Bind a compatible full CFR MP4 without transcoding')
    direct.add_argument('source')
    direct.add_argument('output', help='New .media.json path')
    direct.add_argument('--seek-copy', help='Optional new MP4 with a safer seek index if needed. No transcoding.')
    init = sub.add_parser('init'); init.add_argument('plan'); init.add_argument('directory', nargs='?')
    add_create_arguments(init)
    serve = sub.add_parser('serve'); serve.add_argument('directory'); serve.add_argument('--port', type=int, default=0); serve.add_argument('--open', action='store_true')
    serve.add_argument('--kit', type=Path, help='Trusted match checker (or set TENNIS_MATCH_KIT)')
    serve.add_argument('--library', type=Path, help='Opt in to local coaching history at this SQLite path')
    serve.add_argument('--also', action='append', default=[], type=Path, metavar='PROJECT',
                       help='Add a project to the editor and coaching selector. Repeat for more.')
    inspect = sub.add_parser('context'); inspect.add_argument('directory'); inspect.add_argument('--output')
    update = sub.add_parser('update'); update.add_argument('directory'); update.add_argument('plan'); update.add_argument('--expected-revision', type=int, required=True)
    cards = sub.add_parser('scorecards', help='Rebuild pre-point graphics from the adopted score ledger')
    cards.add_argument('directory'); cards.add_argument('ledger')
    cards.add_argument('--expected-revision', type=int, required=True)
    bind = sub.add_parser('bind-sources', help='Accept current original bytes for an unambiguous legacy full-source grid')
    bind.add_argument('directory'); bind.add_argument('--expected-revision', type=int, required=True)
    bind.add_argument('--accept-current-originals', action='store_true', required=True)
    render = sub.add_parser('render'); render.add_argument('directory'); render.add_argument('output')
    render.add_argument('--expected-revision', type=int, help='Stop if the open edit has changed')
    render.add_argument('--play-only', action='store_true', help='Remove preparation and superseded serve attempts using reviewed contacts')
    render.add_argument('--lead-ms', type=int, default=850)
    render.add_argument('--tail-ms', type=int, default=600, help='Minimum time after verified dead ball when using --endpoints')
    render.add_argument('--endpoints', type=Path, help='Verified endpoint audit for optional tail trimming')
    render.add_argument('--plan-only', action='store_true', help='Check cuts and report timing without rendering')
    render.add_argument('--plan-key', help='Require the same evidence as a prior play-cut preview')
    render.add_argument('--fps'); render.add_argument('--width', type=int); render.add_argument('--height', type=int); render.add_argument('--filename', default='edited.mp4')
    render.add_argument('--bitrate', default='quality', help='quality (CRF 18), source, or target video bits/s')
    render.add_argument('--scope', choices=('full', 'selected'), default='full')
    render.add_argument('--clip-id', action='append', default=[], help='Clip to include in selected scope; repeat as needed, exported in master order')
    render.add_argument('--user-requested', action='store_true', help='Export at the explicit request of the user, regardless of review/statistics confirmations')
    args = parser.parse_args()
    if args.command == 'workspace':
        result = create_workspace(args.source, args.work_dir, args.outputs_root, args.job_id)
    elif args.command == 'doctor':
        result = {'python': __import__('sys').version.split()[0],
                  'executables': {name: shutil.which(name) for name in ('ffmpeg', 'ffprobe', 'node')}}
        try:
            import av, numpy, PIL
            av.codec.Codec('libx264', 'w'); av.codec.Codec('aac', 'w')
            result['exportDependencies'] = dict(ready=True, av=av.__version__, numpy=numpy.__version__, pillow=PIL.__version__)
        except (ImportError, ValueError) as error:
            result['exportDependencies'] = dict(ready=False, error=str(error))
        if result['executables']['node']:
            check = subprocess.run(['node', '-e', "for(const m of ['react','react-dom','esbuild','playwright']) console.log(m+': '+require.resolve(m))"],
                                   cwd=WEB.parent, capture_output=True, text=True, encoding='utf-8')
            result['graphicsDependencies'] = {'ready': check.returncode == 0, 'details': check.stdout or check.stderr}
        result['ready'] = all(result['executables'].values()) and result.get('graphicsDependencies', {}).get('ready', False) and result['exportDependencies']['ready']
        result['browser'] = 'Render a small project to verify Chromium or the selected installed browser channel'
    elif args.command == 'media':
        result = prepare_media(args.source, args.output, args.fps, args.width, args.start, args.duration)
    elif args.command == 'direct':
        from local_media import direct_media
        result = direct_media(args.source, args.output, args.seek_copy)
    elif args.command == 'init':
        if args.directory and any((args.work_dir, args.outputs_root, args.job_id, args.source)):
            parser.error('Use either an exact project directory or workspace options, not both')
        plan = read(args.plan)
        directory = args.directory or create_workspace(args.source, args.work_dir, args.outputs_root, args.job_id)['paths']['edit']
        p = initialize(plan, directory, Path(args.plan).resolve().parent)
        result = {'project': str(Path(directory).resolve() / 'project.json'), 'revision': p['revision']}
    elif args.command == 'serve':
        server = make_server(args.directory, args.port, args.library, args.also, args.kit)
        write(Path(args.directory) / 'session.json', {'url': server.launch_url})
        print(server.launch_url, flush=True)
        if args.open:
            webbrowser.open(server.launch_url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
        return
    elif args.command == 'context':
        result = {**context(Store(args.directory).get()), 'projectPath': str(Store(args.directory).path)}
        if args.output:
            write(args.output, result)
    elif args.command == 'bind-sources':
        from source_binding import bind_legacy
        store = Store(args.directory)
        old = store.get()
        if old['revision'] != args.expected_revision:
            raise Conflict('Stale revision; read current context before binding sources')
        updated = copy.deepcopy(old)
        updated['assets'] = [bind_legacy(a) for a in old['assets']]
        result = store.commit(updated, args.expected_revision, {'type': 'owner-source-binding', 'historicalIdentityVerified': False})
    elif args.command == 'scorecards':
        from score_cards import build_cards
        store = Store(args.directory)
        current = store.get()
        if current['revision'] != args.expected_revision:
            raise Conflict('Reload before rebuilding scorecards')
        updated = build_cards(current, read(args.ledger))
        # Score rendering cannot confirm facts, clear unrelated reconciliation
        # flags, or change the source selection, evidence and adopted answers.
        updated.update(approval={}, undo=[], redo=[])
        validate(updated, check_files=True)
        render_graphics(updated, store.directory)
        saved = store.commit(updated, args.expected_revision, {'type': 'scorecards'})
        result = dict(revision=saved['revision'], points=len(saved['scoreProof']['before']),
                      needsRebuild=saved.get('needsRebuild', []))
    elif args.command == 'update':
        store = Store(args.directory)
        old, updated = store.get(), read(args.plan)
        if old['revision'] != args.expected_revision:
            raise Conflict('Stale revision; read current context before updating')
        if updated['review']['source'] != old['review']['source'] or updated['review']['ledgerRevision'] != old['review']['ledgerRevision'] or [(r['reviewId'], r['pointId']) for r in updated['review']['rows']] != [(r['reviewId'], r['pointId']) for r in old['review']['rows']]:
            raise ValueError('Preserve the current review source, revision and point mapping')
        updated.update(projectId=old.get('projectId'), answers=old.get('answers', {}), approval={}, needsRebuild=[], undo=[], redo=[])
        validate(updated, check_files=True)
        render_graphics(updated, store.directory)
        result = store.commit(updated, args.expected_revision, {'type': 'agent-reconciliation'})
    else:
        options = {k: getattr(args, k) for k in ('fps', 'width', 'height', 'filename', 'bitrate', 'scope') if getattr(args, k) is not None}
        options['clipIds'] = args.clip_id
        store = Store(args.directory)
        project = store.get()
        if args.expected_revision is not None and project['revision'] != args.expected_revision:
            raise Conflict('Reload before rendering the current edit')
        if (args.endpoints or args.plan_key) and not args.play_only:
            raise ValueError('Use --play-only for a play cut')
        projection = None
        if args.play_only:
            from play_cut import prepare
            options.update(cut='play', leadMs=args.lead_ms, tailMs=args.tail_ms)
            projection = prepare(store, project, export_settings(project, options), endpoints=args.endpoints)
            if args.plan_key and projection['key'] != args.plan_key:
                raise Conflict('Review the updated play cut before rendering')
        if args.plan_only:
            from play_cut import apply
            from score_cards import check_cards, verify_graphics
            settings = export_settings(project, options)
            view, ranges, frames, master = apply(project, set(settings['clipIds']), projection)
            check_cards(project, view['clips'])
            verify_graphics(view)
            result = dict(revision=project['revision'], playCut=projection, ranges=ranges, timelineFrames=frames,
                          fullTimelineFrames=master, settings=settings, needsRebuild=project.get('needsRebuild', []))
        else:
            result = export_video(project, args.output, options=options, user_requested=args.user_requested, projection=projection)
    print(json.dumps(result, ensure_ascii=False, indent=2))

if __name__ == '__main__':
    main()
