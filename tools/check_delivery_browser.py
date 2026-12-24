"""Optional local integration check against an isolated synthetic test project."""

import argparse
import os
from pathlib import Path
import sys
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills/tennis-point-edit-review/scripts'))
from local_editor import make_server
from local_model import Store, duration
from play_cut import prepare


def test_page(project, screenshot=None):
    from playwright.sync_api import sync_playwright, expect

    store = Store(project)
    current = store.get()
    if current['review']['source'] != 'synthetic practice':
        raise ValueError('Use a synthetic test project')
    clips = current['clips']
    plan = prepare(store, current, dict(clipIds=[c['id'] for c in clips], leadMs=350, tailMs=600))
    server = make_server(project, 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get('TENNIS_CHROMIUM'))
            page = browser.new_page(viewport={'width': 1440, 'height': 900})
            errors = []
            page.on('pageerror', lambda exc: errors.append(str(exc)))
            page.goto(server.launch_url)
            dialog = page.locator('#export-dialog')
            page.locator('#export-video').click()
            page.locator('#export-cut').select_option('play')
            page.locator('#export-lead').select_option('350')
            expect(page.locator('#export-duration')).to_contain_text(
                str(plan['frames']) + ' frames', timeout=9000
            )
            assert dialog.is_visible() and page.locator('#start-export').is_enabled()
            if screenshot:
                page.screenshot(path=str(screenshot))
            page.locator('#export-cut').select_option('edit')
            full = str(sum(duration(c) for c in clips)) + ' frames'
            expect(page.locator('#export-duration')).to_contain_text(full)
            assert not errors, errors
            browser.close()
        assert store.get() == current
        print('Both export modes matched the Python plans. Master unchanged.')
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path)
    parser.add_argument('--screenshot', type=Path)
    args = parser.parse_args()
    test_page(args.project, args.screenshot)
