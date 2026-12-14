"""Exercise the optional static build in a new browser profile. Synthetic studies only."""
import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import shutil
import tempfile
import threading

from playwright.sync_api import sync_playwright, expect

import build  # Configure the same script path as the builder.
from coach_transfer import restore


class Media(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        try:
            self.serve()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def serve(self):
        file = Path(self.translate_path(self.path))
        header = self.headers.get('Range', '')
        if not header or not file.is_file():
            return super().do_GET()
        match = re.fullmatch(r'bytes=([0-9]+)-([0-9]*)', header)
        if not match:
            return self.send_error(416)
        n = file.stat().st_size
        a, b = int(match[1]), min(n - 1, int(match[2] or n - 1))
        if a > b:
            return self.send_error(416)
        self.send_response(206)
        self.send_header('Content-Type', self.guess_type(str(file)))
        self.send_header('Content-Range', f'bytes {a}-{b}/{n}')
        self.send_header('Accept-Ranges', 'bytes')
        self.send_header('Content-Length', str(b-a+1))
        self.end_headers()
        with file.open('rb') as stream:
            stream.seek(a)
            self.wfile.write(stream.read(b-a+1))


def check(build, fixtures, keep):
    cards = json.loads((build/'matches.json').read_text(encoding='utf8'))
    assert len(cards['projects']) == 2 and all(p['credit'].startswith('Synthetic drill')
                                             for p in cards['projects'])
    server = ThreadingHTTPServer(('127.0.0.1', 0), partial(Media, directory=str(build)))
    root = 'http://127.0.0.1:%d/' % server.server_port
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw, tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            browser = pw.chromium.launch(executable_path=shutil.which('chromium') or None)
            ctx = browser.new_context(viewport={'width': 1440, 'height': 920},
                                      locale='en-US', accept_downloads=True)
            ctx.set_default_timeout(30000)
            blocked, errors = [], []
            ctx.on('request', lambda r: blocked.append(r.url) if r.method != 'GET'
                   or not r.url.startswith((root, 'data:', 'blob:')) else None)
            page = ctx.new_page()
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.goto(root)
            def button(name):
                return page.get_by_role('button', name=name, exact=True)

            def capture(name):
                if keep:
                    page.wait_for_timeout(400)
                    page.screenshot(path=keep/(name+'.png'))

            def switch(n):
                page.locator('select.project-menu:visible').last.select_option('match-'+str(n))
                expect(page.locator('#edit-project')).to_have_value('match-'+str(n), timeout=20000)

            def saved(n, tab=page):
                expect(tab.locator('#project-status')).to_contain_text('revision '+str(n), timeout=35000)

            def ready(count=1):
                page.wait_for_function("""n=>[...document.querySelectorAll('#coach video')]
                  .filter(v=>v.readyState>=2&&!v.seeking).length===n""", arg=count)

            ready()
            capture('replay')
            button('Analysis').click()
            expect(page.locator('.c-lesson-pair')).to_have_count(1)
            capture('analysis')
            page.locator('.c-lesson-pair').click()
            ready(2)
            capture('pair')
            button('← Practice plan').click()
            button('Court zones').click()
            capture('zones')
            button('Cells').click()
            capture('cells')
            button('Rallies').click()
            ready()
            capture('rallies')
            switch(2)
            ready()
            button('Court map').click()
            ready()
            capture('map')
            button('Players').click()
            button('Save to history').click()
            expect(page.locator('#coach select.project-menu')).to_be_disabled()
            expect(page.locator('#coach .c-flash')).to_have_text('Saved locally', timeout=90000)
            expect(page.locator('#coach select.project-menu')).to_be_enabled()
            switch(1)
            expect(page.locator('#coach table')).not_to_have_count(0)
            expect(page.locator('#coach .c-page')).to_contain_text('Practice 2')
            capture('trends')
            page.reload()
            ready()
            button('Players').click()
            expect(page.locator('#coach .c-page')).to_contain_text('Practice 2')
            button('← Back to edit').click()
            saved(0)
            note = page.locator('#review-list textarea').first
            initial = note.input_value()
            capture('edit')
            note.fill('Study A')
            note.press('Tab')
            switch(2)
            assert note.input_value() != 'Study A'
            switch(1)
            saved(1)
            expect(note).to_have_value('Study A')
            page.locator('#undo').click()
            saved(2)
            expect(note).to_have_value(initial)
            page.locator('#clip-in').fill('1')
            page.locator('#apply-trim').click()
            saved(3)
            page.locator('#coach-open').click()
            expect(page.locator('#coach .c-review')).to_contain_text('Review changed')
            button('← Back to edit').click()
            page.locator('#undo').click()
            saved(4)
            page.reload()
            ready()
            button('← Back to edit').click()
            saved(4)
            expect(page.locator('#clip-in')).to_have_value('0')
            other = ctx.new_page()
            other.goto(root + '#view=edit')
            saved(4, other)
            note.fill('Editor note')
            note.press('Tab')
            saved(5)
            second = other.locator('#review-list textarea').first
            second.fill('Do not overwrite')
            second.press('Tab')
            expect(other.locator('#recover-draft')).to_be_visible()
            expect(other.locator('#notice')).to_contain_text('another tab')
            other.close()
            switch(2)
            switch(1)
            expect(note).to_have_value('Editor note')
            expect(page.locator('#recover-draft')).to_be_visible()
            page.locator('footer .lab-source').click()
            page.once('dialog', lambda d: d.accept())
            with page.expect_event('domcontentloaded'):
                button('Reset studies').click()
            ready()
            for n in [1, 2]:
                if n == 2:
                    switch(n)
                    ready()
                page.locator('#coach .lab-source').click()
                with page.expect_download() as dl:
                    page.locator('#sources .lab-backup').click()
                target = work/(str(n)+'.json')
                dl.value.save_as(target)
                assert str(build) not in target.read_text(encoding='utf8')
                mp4 = fixtures/f'practice-{n}'/'diagram.mp4'
                summary = restore(work/str(n), target, mp4)
                assert summary['shots'] == 24 and not summary['outdated']
                button('Close').click()
            browser.close()
            assert not errors and not blocked, (errors, blocked)
            print('Passed two matches, history, paired shots, stale saves, reset and two portable copies.')
    finally:
        server.shutdown()
        server.server_close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build', type=Path)
    parser.add_argument('fixtures', type=Path)
    parser.add_argument('--capture', type=Path)
    args = parser.parse_args()
    if args.capture:
        args.capture.mkdir(parents=True)
    check(args.build.resolve(), args.fixtures, args.capture)
