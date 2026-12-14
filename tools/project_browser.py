"""Exercise switching in two generated matches with overlapping media and shot IDs."""
import argparse
from pathlib import Path
import re
import shutil
import sys
import tempfile
import threading

from playwright.sync_api import sync_playwright, expect

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.coach_browser import button, editor_style, build
from local_editor import make_server
from local_model import read, write


def exercise(page, work, output=None):
    stores=[build(work/f'match{i}',session=i,count=i+2) for i in range(2)]
    server=make_server(stores[0].directory,also=[stores[1].directory])
    threading.Thread(target=server.serve_forever,daemon=True).start()
    errors=[]
    page.on('pageerror',lambda exc:errors.append(str(exc)))
    coach=page.locator('#coach')
    menu=page.locator('#edit-project')
    popup=coach.get_by_label('Match project')
    def shot(name):
        if output:page.screenshot(path=output/(name+'.png'))
    def switch(control,i,target=None):
        other=1-i
        expect(control).to_have_value(ids[other])
        control.select_option(ids[i])
        expect(control).to_have_value(ids[i])
        if target:expect(target).to_be_visible()
        page.wait_for_function("()=>!document.querySelector('#app').inert")
        expect(menu).to_have_value(ids[i])
    try:
        page.goto(server.launch_url,wait_until='domcontentloaded')
        expect(menu).to_be_visible()
        ids=menu.locator('option').evaluate_all('options=>options.map(o=>o.value)')
        assert len(set(ids))==2
        expect(page.locator('#video')).to_have_attribute('src',re.compile(ids[0]))
        expect(page.locator('.point-card')).to_have_count(2)
        page.locator('#next-point').click()
        page.locator('#next-frame').click()
        page.wait_for_function("()=>!document.querySelector('#exact-frame').hidden")
        first=page.locator('#timecode').inner_text()
        expect(page.locator('#clip-in')).to_have_value('144')
        page.locator('#clip-in').fill('146')
        # Blur triggers the pending note save, then wait for the edit queue.
        note=page.locator('.point-card textarea').first
        note.fill('Check blue shoes')
        menu.focus()
        switch(menu,1)
        expect(page.locator('.point-card')).to_have_count(3)
        expect(note).not_to_have_value('Check blue shoes')
        expect(page.locator('#video')).to_have_attribute('src',re.compile(ids[1]))
        expect(page.locator('#clip-in')).to_have_value('0')
        shot('project-editor')
        switch(menu,0)
        expect(note).to_have_value('Check blue shoes')
        expect(page.locator('#timecode')).to_have_text(first)
        # A save re-renders the inspector. Preserve unapplied trims during a plain switch.
        page.locator('#clip-in').fill('147')
        switch(menu,1)
        switch(menu,0)
        expect(page.locator('#clip-in')).to_have_value('147')
        expect(page.locator('.point-card')).to_have_count(2)
        page.locator('#coach-open').click()
        button(coach,'Analysis')
        expect(coach.locator('.c-review')).to_contain_text('Note')
        expect(coach.get_by_role('button',name='Refresh analysis')).to_be_disabled()
        coach.locator('.c-review input').check()
        button(coach,'Refresh analysis')
        button(coach,'Court zones')
        expect(coach.locator('.c-grids')).to_contain_text('Shots · 4')
        switch(popup,1)
        expect(coach.locator('.c-grids')).to_contain_text('Shots · 3')
        expect(coach.get_by_role('button',name='Vale',exact=True)).to_be_visible()
        shot('project-zones')
        button(coach,'Rallies')
        switch(popup,0,coach.locator('.c-pressure'))
        expect(coach.locator('video')).to_have_attribute('src',re.compile(ids[0]))
        expect(coach.get_by_role('button',name='Sky',exact=True)).to_be_visible()
        page.set_viewport_size(dict(width=360,height=860))
        switch(popup,1,coach.locator('.c-pressure'))
        editor_style(page,'#coach')
        shot('project-rally-narrow')
        page.set_viewport_size(dict(width=1440,height=980))
        button(coach,'Players')
        field=coach.locator('.c-profile input[type=text],.c-profile input:not([type])').first
        field.fill('new draft')
        page.once('dialog',lambda d:d.dismiss())
        popup.select_option(ids[0])
        expect(popup).to_have_value(ids[1])
        expect(field).to_have_value('new draft')
        page.once('dialog',lambda d:d.accept())
        switch(popup,0,field)
        expect(field).not_to_have_value('new draft')
        button(coach,'← Back to edit')
        expect(coach).not_to_be_visible()
        expect(page.locator('.point-card')).to_have_count(2)
        # Broken target must not redirect the current view or write destination.
        b=stores[1].get()
        write(stores[1].path,dict(b,projectId='different'))
        menu.select_option(ids[1])
        expect(page.locator('#notice')).to_contain_text('identity changed')
        expect(menu).to_have_value(ids[0])
        write(stores[1].path,b)
        switch(menu,1)
        page.reload()
        expect(menu).to_have_value(ids[1])
        expect(page.locator('.point-card')).to_have_count(3)
        assert stores[0].get()['answers']['P001']['note']=='Check blue shoes'
        assert stores[1].get()['answers']['P001'].get('note')!='Check blue shoes'
        assert not errors,errors
    finally:
        server.shutdown()
        server.server_close()
        if errors:print('Browser exceptions',errors)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--screenshots',type=Path)
    args=parser.parse_args()
    if args.screenshots:args.screenshots.mkdir(parents=True,exist_ok=False)
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=shutil.which('chromium') or None)
        try:
            page=browser.new_page(viewport=dict(width=1440,height=980),locale='en-US')
            page.set_default_timeout(10000)
            exercise(page,Path(tmp),args.screenshots)
        finally:browser.close()
    print('Project switch checks passed.')
