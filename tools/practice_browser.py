"""End-to-end local practice card exercise. Uses only the synthetic demo."""
import argparse
import json
import shutil
import sys
import tempfile
import threading
from datetime import date
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.coach_browser import build, button, editor_style, make_server, read, save


def check_plan(browser, artifacts, work):
    store = build(work/'court', count=2)
    data = read(store.directory/'coach.json')
    data['record']['date'] = date.today().isoformat()
    save(store,data['record'],data['revision'])
    server = make_server(store.directory,library=work/'private.db')
    threading.Thread(target=server.serve_forever,daemon=True).start()
    page = browser.new_page(viewport=dict(width=1400,height=980),locale='en-US')
    card = browser.new_page(viewport=dict(width=375,height=820),locale='en-US')
    errors = []
    for tab in page,card:
        tab.set_default_timeout(6000)
        tab.on('pageerror',lambda e:errors.append(str(e)))
    card.on('request',lambda r:errors.append('External request') if r.url.startswith('http') else None)
    def snap(tab,name):
        editor_style(tab, "#coach" if tab==page else "body")
        if artifacts:
            tab.screenshot(path=artifacts/(name+'.png'))
        assert tab.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),tab.evaluate(
            '''[innerWidth,document.documentElement.scrollWidth,...Array.from(document.querySelectorAll('body *'))
                .filter(n=>n.getBoundingClientRect().right>innerWidth+1)
                .slice(0,8).map(n=>[n.id,n.className,n.getBoundingClientRect().right])]''')
        if tab==page:
            assert tab.locator('#coach').evaluate('n=>n.scrollWidth<=n.clientWidth+1'),tab.evaluate(
                '''Array.from(document.querySelectorAll('#coach *'))
                    .filter(n=>n.getBoundingClientRect().right>innerWidth+1&&!n.closest('.c-tabs,.c-table'))
                    .slice(0,8).map(n=>[n.id,n.className,n.getBoundingClientRect().right])''')
    def pick(key,label):
        button(card.locator('.options').filter(has=card.locator('[data-key="'+key+'"]')),label)
    def fetch(tab,name,dest):
        with tab.expect_download() as download:
            button(tab,name)
        path=work/dest
        download.value.save_as(str(path))
        return path
    try:
        page.goto(server.launch_url)
        page.locator('#coach-open').click()
        panel=page.locator('#coach')
        button(panel,'Players')
        button(panel,'Practice cards')
        button(panel,'New practice card')
        button(panel,'Fill return example')
        page.get_by_label('Planned feeds · even').fill('6')
        page.get_by_label('Prior example · kept off card').fill('hidden-prior')
        snap(page,'plan')
        button(panel,'Save plan & assign feeds')
        path=fetch(page,'Download practice card','practice.html')
        assert 'hidden-prior' not in path.read_text(encoding='utf-8')
        content=path.read_text(encoding='utf-8')
        card.set_content(content)
        assert card.locator('#title').text_content()=='Return with more room'
        snap(card,'card')
        pick('eligible','Yes')
        pick('actual','B')
        pick('benefit','Yes')
        pick('cost','No')
        pick('finish','Played on')
        pick('end','Won')
        card.locator('#panel input').fill('Foot behind marker')
        snap(card,'card-filled')
        button(card,'Record & next')
        button(card,'中文')
        expect(card.locator('#count')).to_have_text('1 / 6 已记录')
        pick('eligible','不清楚')
        snap(card,'card-zh')
        button(card,'记录并继续')
        first=fetch(card,'下载记录','early.json')
        card.goto('about:blank')
        card.set_content(content)
        card.locator('#file').set_input_files(first)
        expect(card.locator('#count')).to_have_text('2 / 6 recorded')
        for result in ('Reply winner','Direct win','Own miss','Reply missed'):
            pick('eligible','Yes')
            pick('actual','A')
            pick('benefit','Unsure' if result=='Reply missed' else 'Yes' if result=='Direct win' else 'No')
            pick('cost','Yes' if result=='Reply winner' else 'No')
            pick('finish',result)
            card.locator('#commit').click()
        expect(card.locator('#panel')).to_contain_text('All feeds logged')
        completed=fetch(card,'Download results','latest.json')
        assert [x['end'] for x in read(completed)['entries']]==['win','?','loss','win','loss','win']
        card.emulate_media(media='print')
        expect(card.locator('tbody tr')).to_have_count(6)
        assert card.locator('table').is_visible()
        if artifacts:
            card.pdf(path=artifacts/'card.pdf',format='A4',margin=dict(top='12mm',bottom='12mm',left='12mm',right='12mm'))
        card.emulate_media(media='screen')
        page.locator('.c-practice input[type=file]').set_input_files(completed)
        expect(panel).to_contain_text('6 / 6 feeds recorded')
        snap(page,'practice')
        page.set_viewport_size(dict(width=375,height=820))
        snap(page,'practice-mobile')
        page.set_viewport_size(dict(width=1400,height=980))
        page.get_by_label('Link contact').select_option('P001-2')
        button(panel,'Link to this feed')
        expect(panel).to_contain_text('Open contact')
        saved=fetch(page,'Download report JSON','report.json')
        report=json.loads(saved.read_text())
        assert report['links'][0]['point']=='P001'
        assert report['links'][0]['shot']=='P001-2'
        assert report['stats']['eligiblePairs']==2
        assert report['stats']['A']['won']['n']+report['stats']['B']['won']['n']==3
        button(panel,'Open contact')
        expect(page.locator('#coach tr[data-link="P001-2"]')).to_have_class('active')
        assert not errors,errors
    except Exception:
        print('Browser errors',errors)
        print('Screen',page.locator('#coach').inner_text()[:460])
        if artifacts:
            page.screenshot(path=artifacts/'issue.png')
            card.screenshot(path=artifacts/'issue-card.png')
        raise
    finally:
        page.close()
        card.close()
        server.shutdown()
        server.server_close()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--screenshots',type=Path)
    where=parser.parse_args().screenshots
    if where:where.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp,sync_playwright() as engine:
        browser=engine.chromium.launch(executable_path=shutil.which('chromium') or None)
        try:
            check_plan(browser,where,Path(tmp))
            print('Desktop plan, mobile logs, resume, print, reimport and film link passed.')
        finally:
            browser.close()
