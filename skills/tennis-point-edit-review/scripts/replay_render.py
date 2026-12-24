"""Deliver a verified Tenmulate replay from reviewed evidence, without a manual upload."""

import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

from coach_exchange import SHA, SCHEMA, check
from coach_exchange_series import conformance, export, parse, read_bytes, sha
from delivery import publish_movie, verify_movie
from job_workspace import safe_path
from local_model import Store
from media_probe import identity
from replay_cues import LIMIT, SCHEMA as CUES

SITE = 'https://tenmulate.xiaotianfanx.com/match-replay'
LOCAL = ('localhost', '127.0.0.1', '::1')


def trusted(url, *, browser=False):
    value = urlsplit(url)
    local = (
        value.hostname in LOCAL
        and value.scheme in ('http', 'https')
        and value.port
        and value.netloc == ('[::1]' if value.hostname == '::1' else value.hostname) + ':' + str(value.port)
        and value.path.rstrip('/') == ('' if browser else '/match-replay')
        and not value.query
        and not value.fragment
        and not any(ord(c) <= 32 for c in url)
    )
    check(
        bool(local or not browser and url.rstrip('/') == SITE),
        'Use the official match page or an explicit loopback port',
    )
    return url.rstrip('/')


def inputs(args):
    """Check all local bytes before giving the browser any file handles."""
    if args.project:
        check(
            args.sha256 is None and args.cues_sha256 is None, 'Use the generated digests for project renders'
        )
        check(
            args.series and args.selection and args.cues,
            'Project render requires --series, --selection and a new --cues path',
        )
        result = export(
            Store(args.project),
            args.series,
            args.selection,
            args.kit,
            previous=args.previous,
            replay_cues=args.cues,
        )
        analysis = Path(result['file'])
        expected = result['sha256']
        expected_cues = result['cuesSha256']
    else:
        check(not (args.series or args.selection or args.previous), 'Use project options with --project only')
        analysis = safe_path(args.analysis)
        expected = args.sha256 or read_bytes(analysis.with_suffix('.sha256')).decode('ascii').strip()
        expected_cues = args.cues_sha256
    body = read_bytes(analysis, analysis=True)
    checksum = sha(body)
    check(SHA.fullmatch(expected) and checksum == expected, 'Wrong analysis file or SHA-256')
    data = parse(body)
    check(
        data.get('schema') == SCHEMA and data.get('analysisId') != 'paris-practice-demo',
        'Use a reviewed match analysis. The built-in demo cannot be delivered as a user render.',
    )
    conformance(args.kit, analysis)
    check(args.viewer in data['players'], 'Select a viewer in this analysis')
    if args.layout == 'comparison':
        check(args.recording, 'Choose the original file for comparison')
        info = identity(safe_path(args.recording))
        check(
            all(info[k] == data['recording'][k] for k in ('sha256', 'size')),
            'Wrong recording. Select the exact original bytes, before cuts and proxy conversion.',
        )
    else:
        check(
            not args.recording and not args.audio, 'Only comparison takes a recording or its original audio'
        )
    cues_hash = None
    check(not args.cues_sha256 or args.cues, 'Select the cues file for the supplied checksum')
    if args.cues:
        extra = read_bytes(args.cues)
        check(len(extra) <= LIMIT, 'Replay cues exceed 8 MiB')
        cues = parse(extra)
        cues_hash = sha(extra)
        check(not expected_cues or expected_cues == cues_hash, 'Replay cues checksum mismatch')
        check(
            cues.get('schema') == CUES
            and cues.get('sha256') == checksum
            and all(cues.get(k) == data[k] for k in ('analysisId', 'revision')),
            'Replay cues belong to another analysis or revision',
        )
    check(
        1 <= args.first <= (args.last or len(data['points'])) <= len(data['points']) and args.last != 0,
        'Use a one-based point range in this analysis',
    )
    return analysis, dict(
        sha256=checksum,
        analysisId=data['analysisId'],
        revision=data['revision'],
        pointCount=len(data['points']),
        recordingSha256=data['recording']['sha256'],
        cuesSha256=cues_hash,
        source='agent',
    )


def options(args, count):
    check(
        0.25 <= args.speed <= 2
        and 0 <= args.lead_ms <= 10000
        and 0 <= args.tail_ms <= 10000
        and 1 <= args.min_shots <= 512,
        'Check pace (0.25 to 2), lead, tail and stroke count',
    )
    check(
        1.1 <= args.eye_height <= 2.3
        and 0 <= args.setback <= 2.5
        and (args.fov == 0 or 50 <= args.fov <= 135)
        and 0 <= args.tracking <= 1,
        'Check eye height, setback, field of view and tracking',
    )
    check(
        args.cut == 'highlights' or (args.actor == 'both' and args.stroke == 'all'),
        'Use --cut highlights to select a stroke or actor',
    )
    return dict(
        viewer=args.viewer,
        layout=args.layout,
        width=args.width,
        fps=args.fps,
        first=args.first,
        last=args.last or count,
        guide=not args.no_guide,
        audio=args.audio,
        cut=args.cut,
        speed=args.speed,
        leadMs=args.lead_ms,
        tailMs=args.tail_ms,
        minShots=args.min_shots,
        actor=args.actor,
        stroke=args.stroke,
        camera=dict(height=args.eye_height, setback=args.setback, fov=args.fov, tracking=args.tracking),
    )


def receipt(value, expected):
    check(
        isinstance(value, dict) and all(k in value and value[k] == v for k, v in expected.items()),
        'The browser receipt does not match the selected analysis, options or render plan',
    )


def file_handle(page, path):
    # A native File, never a URL, private path in a query or whole recording in base64.
    if path is None:
        return None
    node = page.evaluate_handle("""() => {
      const input = document.createElement('input');
      input.type = 'file'; input.hidden = true; document.body.append(input); return input;
    }""")
    try:
        node.as_element().set_input_files(str(safe_path(path)))
        return node.evaluate_handle('input => input.files[0]')
    finally:
        node.evaluate('input => input.remove()')
        node.dispose()


def run_page(page, args, analysis, expected, temp):
    page.wait_for_function('window.tenmulateReplay?.version === 1', timeout=30000)
    check(trusted(page.url) == trusted(args.site), 'Unexpected replay page or redirect')
    check(
        page.evaluate('window.tenmulateReplay.status().state') == 'empty',
        'Use the empty match page. Close the previous match or choose an isolated browser.',
    )
    auth = None
    try:
        loaded = page.evaluate(
            'request => window.tenmulateReplay.load(request)',
            dict(
                analysis=file_handle(page, analysis),
                sha256=expected['sha256'],
                cues=file_handle(page, args.cues),
                cuesSha256=expected['cuesSha256'],
            ),
        )
        check(
            isinstance(loaded.get('session'), str) and loaded['session'],
            'No browser receipt for the imported file',
        )
        auth = dict(session=loaded['session'], sha256=expected['sha256'])
        receipt(loaded, expected)
        opts = options(args, expected['pointCount'])
        plan = page.evaluate('([auth, opts]) => window.tenmulateReplay.configure(auth, opts)', [auth, opts])
        receipt(
            plan,
            dict(
                **expected,
                session=auth['session'],
                options=opts,
                width=args.width,
                height=args.width * 9 // 16 * (2 if args.layout == 'comparison' else 1),
                fps=args.fps,
            ),
        )
        check(
            type(plan.get('frames')) is int and plan['frames'] > 0 and plan.get('pointNumbers'),
            'No supported points to render for this viewer',
        )
        included = plan['pointNumbers']
        check(
            isinstance(included, list)
            and included == sorted(set(included))
            and all(type(p) is int and opts['first'] <= p <= opts['last'] for p in included)
            and plan.get('skipped') == opts['last'] - opts['first'] + 1 - len(included),
            'Point range mismatch',
        )
        check(
            math.isclose(plan.get('seconds', 0), plan['frames'] / args.fps, abs_tol=0.00001),
            'Frame plan and output duration disagree',
        )
        print(
            json.dumps(
                dict(
                    points=plan['pointNumbers'],
                    frames=plan['frames'],
                    skipped=plan.get('skipped'),
                    fps=plan['fps'],
                )
            ),
            file=sys.stderr,
            flush=True,
        )
        # The File stays in the page. Hand only a blob URL to the browser
        # download manager, so large OPFS jobs never pass through JSON.
        task = page.evaluate_handle(
            """([auth, recording, limit]) => {
          const api = window.tenmulateReplay;
          const timer = setTimeout(() => api.cancel(auth), limit);
          return api.render(auth, recording).finally(() => clearTimeout(timer));
        }""",
            [auth, file_handle(page, args.recording), args.timeout * 1000],
        )
        done = task.evaluate('x => x.receipt')
        receipt(done, dict(**plan, verifiedOriginal=args.layout == 'comparison'))
        check(
            done.get('codec') in ('avc', 'vp9', 'vp8')
            and done.get('bytes', 0) > 0
            and SHA.fullmatch(done.get('movieSha256', '')),
            'Missing encoded movie or render checksum',
        )
        local = temp / ('capture.mp4' if done['codec'] == 'avc' else 'capture.webm')
        with page.expect_download(timeout=60000) as pending:
            link = task.evaluate("""x => {
              const a = document.createElement('a');
              a.href = URL.createObjectURL(x.file); a.download = 'replay.'+(x.receipt.codec==='avc'?'mp4':'webm');
              a.click(); return a.href;
            }""")
        try:
            pending.value.save_as(str(local))
        finally:
            page.evaluate('url => URL.revokeObjectURL(url)', link)
        check(
            local.is_file()
            and local.stat().st_size == done['bytes']
            and identity(local)['sha256'] == done['movieSha256'],
            'Download was incomplete or changed',
        )
        return local, {k: v for k, v in done.items() if k != 'session'}
    finally:
        if auth and not page.is_closed():
            try:
                page.evaluate('auth => window.tenmulateReplay?.release(auth)', auth)
            except Exception as exc:
                print('Replay cleanup needs attention: ' + str(exc)[:140], file=sys.stderr)


def capture(args, analysis, expected, temp):
    from playwright.sync_api import sync_playwright

    site = trusted(args.site)
    with sync_playwright() as pw:
        if args.attach:
            browser = pw.chromium.connect_over_cdp(trusted(args.attach, browser=True))
            candidates = [p for c in browser.contexts for p in c.pages if p.url.rstrip('/') == site]
            check(len(candidates) == 1, 'Open exactly one empty match page in the designated browser')
            page = candidates[0]
            page.bring_to_front()
            return run_page(page, args, analysis, expected, temp)
        browser = pw.chromium.launch(
            headless=not args.show,
            executable_path=args.chromium,
            args=['--enable-unsafe-swiftshader'] if args.software_gl else [],
        )
        try:
            ctx = browser.new_context(
                accept_downloads=True, service_workers='block', viewport={'width': 1440, 'height': 900}
            )
            origin = site.rsplit('/', 1)[0] + '/'

            def allow(route):
                url = route.request.url
                if route.request.method == 'GET' and url.startswith(origin):
                    return route.continue_()
                return route.abort()

            ctx.route('**/*', allow)
            page = ctx.new_page()
            page.goto(site, wait_until='domcontentloaded')
            return run_page(page, args, analysis, expected, temp)
        finally:
            browser.close()


def deliver(args):
    options(args, args.last or 1)
    trusted(args.site)
    if args.attach:
        trusted(args.attach, browser=True)
    check(1 <= args.timeout <= 86_400, 'Use a render timeout from 1 to 86400 seconds')
    check(not args.audio or args.speed == 1, 'Keep 1x speed when preserving original audio')
    output = safe_path(args.output)
    report = output.with_suffix('.replay.json')
    check(
        output.suffix.lower() == '.mp4' and not output.exists() and not report.exists(),
        'Choose a new MP4 and receipt filename',
    )
    analysis, expected = inputs(args)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        folder = Path(tmp)
        path, result = capture(args, analysis, expected, folder)
        if result['codec'] != 'avc':
            converted = folder / 'final.mp4'
            subprocess.run(
                [
                    'ffmpeg',
                    '-v',
                    'error',
                    '-nostdin',
                    '-xerror',
                    '-n',
                    '-i',
                    str(path),
                    '-vf',
                    'format=yuv420p',
                    '-c:v',
                    'libx264',
                    '-crf',
                    '17',
                    '-preset',
                    'veryfast',
                    '-c:a',
                    'aac',
                    '-movflags',
                    '+faststart',
                    str(converted),
                ],
                check=True,
            )
            path = converted
        verify_movie(
            path,
            frames=result['frames'],
            fps=result['fps'],
            width=result['width'],
            height=result['height'],
            audio=args.audio,
            sdr=False,
        )
        file = publish_movie(path, output)
        proof = dict(schema='tenmulate-replay-delivery/v1', render=result, movie=file, verifiedDecode=True)
        with report.open('x', encoding='utf-8') as handle:
            json.dump(proof, handle, indent=2, allow_nan=False)
        return dict(**proof, path=str(output), receipt=str(report))


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('output', type=Path)
    origin = p.add_mutually_exclusive_group(required=True)
    origin.add_argument('--project', type=Path)
    origin.add_argument('--analysis', type=Path)
    p.add_argument('--series', type=Path)
    p.add_argument('--selection', type=Path)
    p.add_argument('--previous')
    p.add_argument('--sha256', help='Otherwise read the analysis.sha256 from match-export')
    p.add_argument('--kit', type=Path, required=True)
    p.add_argument('--cues', type=Path)
    p.add_argument('--cues-sha256')
    p.add_argument('--viewer', required=True)
    p.add_argument('--layout', required=True, choices=('pov', 'comparison'))
    p.add_argument('--recording', type=Path)
    p.add_argument('--audio', action='store_true', help='Keep verified recording audio at 1x in comparison')
    p.add_argument('--width', type=int, choices=(640, 960, 1280, 1920), default=960)
    p.add_argument('--fps', type=int, choices=(30, 60), default=30)
    p.add_argument('--first', type=int, default=1)
    p.add_argument('--last', type=int)
    p.add_argument('--no-guide', action='store_true')
    p.add_argument('--cut', choices=('full', 'compact', 'highlights'), default='compact')
    p.add_argument('--lead-ms', type=int, default=850)
    p.add_argument('--tail-ms', type=int, default=650)
    p.add_argument('--speed', type=float, default=1)
    p.add_argument('--min-shots', type=int, default=1)
    p.add_argument('--actor', choices=('both', 'viewer', 'opponent'), default='both')
    p.add_argument(
        '--stroke',
        choices=('all', 'serve', 'return', 'forehand', 'backhand', 'volley', 'overhead'),
        default='all',
    )
    p.add_argument('--eye-height', type=float, default=1.64)
    p.add_argument('--setback', type=float, default=0.86)
    p.add_argument('--fov', type=float, default=0, help='Horizontal degrees. 0 for adaptive.')
    p.add_argument('--tracking', type=float, default=1)
    p.add_argument('--site', default=SITE)
    p.add_argument('--chromium', default=os.environ.get('TENNIS_CHROMIUM'))
    p.add_argument(
        '--attach', help='Explicit local CDP endpoint for a browser already on the empty match page'
    )
    p.add_argument('--show', action='store_true')
    p.add_argument(
        '--software-gl', action='store_true', help='Use software WebGL in an isolated testing browser'
    )
    p.add_argument('--timeout', type=int, default=7200, help='Render timeout in seconds')
    return p


if __name__ == '__main__':
    cli = parser()
    try:
        print(json.dumps(deliver(cli.parse_args()), ensure_ascii=False, allow_nan=False))
    except (ValueError, OSError, KeyError, TypeError, ImportError, subprocess.SubprocessError) as error:
        cli.error(str(error))
    except Exception as error:
        if error.__class__.__module__.startswith('playwright.'):
            cli.error(
                'Replay browser did not deliver a verified movie. Check the site version and browser. '
                + str(error)[:500]
            )
        raise
