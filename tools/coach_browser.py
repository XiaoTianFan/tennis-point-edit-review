"""Optional Playwright smoke test for the packaged UI using only generated practice data."""
import argparse

from pathlib import Path
import shutil
import sys
import tempfile
import threading
from unittest.mock import patch

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from demo.coach_demo import build, synthetic
from coach import bundle
from coach_record import save, binding
from tools.test_coach_doubles import sample as double_sample
from tools.test_coach_pan import textured
from coach_export import offline, selection
from coach_reel import reel
from local_model import Store, read, write
from local_editor import make_server


def button(page,label):
    page.get_by_role('button',name=label,exact=True).click()


def editor_style(page, container='body', static=False):
    """Check actual computed styles in each rendered surface, including standalone pages."""
    profile = page.locator(container).evaluate('''async root=>{
      for(const a of root.getAnimations({subtree:true})){
        if(a instanceof CSSTransition)await a.finished.catch(()=>{});
      }
      const css=n=>getComputedStyle(n), style=css(root);
      const visible=selector=>Array.from(root.querySelectorAll(selector)).filter(n=>n.getClientRects().length>0);
      return {
        scheme:style.colorScheme,background:style.backgroundColor,ink:style.color,font:style.fontSize,
        family:style.fontFamily,accent:style.getPropertyValue('--lime').trim(),
        curved:visible('*').filter(n=>css(n).borderRadius!=='0px'&&n.tagName!=='PROGRESS')
          .map(n=>[n.tagName,n.id,n.className,css(n).borderRadius]).slice(0,4),
        buttons:visible('button').length,
        overflow:visible('button, .c-tabs, .c-nav').filter(n=>n.scrollWidth>n.clientWidth+1)
          .map(n=>[n.textContent.slice(0,45),n.scrollWidth,n.clientWidth]).slice(0,6),
        wrong:visible('button.primary,.c-tabs button[aria-pressed=true]')
          .filter(n=>css(n).backgroundColor!=='rgb(215, 239, 100)'&&
            !(n.matches('.primary:hover')&&css(n).backgroundColor==='rgb(229, 250, 137)'))
          .map(n=>[n.textContent,css(n).backgroundColor,n.matches(':hover')])
      };
    }''')
    assert profile['scheme']=='dark' and profile['background']=='rgb(17, 21, 23)',profile
    assert profile['ink']=='rgb(229, 233, 232)' and profile['accent']=='#d7ef64',profile
    assert profile['font']=='13px' and 'Bahnschrift' in profile['family'],profile
    assert not profile['curved'] and not profile['wrong'],profile
    assert static or profile['buttons']>0,profile
    assert not profile['overflow'],profile


def download(tab,label):
    with tab.expect_download() as got:
        button(tab.locator('#coach'),label)
    file=got.value
    assert file.suggested_filename.startswith('Courtside-')
    return file.path().read_text(encoding='utf-8-sig')


def check_brief(tab,body,artifacts,name):
    page=tab.context.browser.new_page()
    urls=[]
    page.on('request',lambda req:urls.append(req.url))
    try:
        page.set_content(body)
        for w in [900,320]:
            page.set_viewport_size(dict(width=w,height=960))
            editor_style(page, static=True)
            assert page.evaluate('document.documentElement.scrollWidth')<=w
            if artifacts:
                page.screenshot(path=str(artifacts/(name+str(w)+'.png')),full_page=True)
        assert not page.locator('script,video,iframe').count()
        pdf=page.pdf(print_background=True,prefer_css_page_size=True)
        assert pdf.startswith(b'%PDF')
        if artifacts:
            (artifacts/(name+'.pdf')).write_bytes(pdf)
            (artifacts/(name+'.html')).write_text(body,encoding='utf-8')
        assert not urls,urls
    finally:
        page.close()


def exercise(tab,server,store,artifacts):
    url=server.launch_url
    tab.goto(url,wait_until='domcontentloaded')
    tab.locator('#coach-open').wait_for()
    assert tab.locator('.topbar').evaluate('bar=>bar.offsetHeight===49')
    if artifacts:
        tab.screenshot(path=str(artifacts/'editor.png'))
    tab.locator('#coach-open').click()
    panel=tab.locator('#coach')
    def click(name):
        button(panel,name)
    def snap(name):
        editor_style(tab, '#coach')
        if artifacts:
            tab.screenshot(path=str(artifacts/(name+'.png')))
        assert panel.evaluate('(n)=>n.scrollWidth<=n.clientWidth+1')
    panel.locator('video').wait_for()
    assert panel.locator('tbody tr').count()==6
    panel.locator('[data-link="P001-1"]').click()
    click('Edit shot')
    saved=read(store.directory/'coach.json')
    mark=panel.get_by_label('Mark',exact=True)
    mark.select_option('bounce')
    expect(panel.locator('.c-frame')).to_have_attribute('aria-busy','false')
    hint=panel.locator('.c-form>p').first
    original=hint.inner_text()
    interval=panel.get_by_label('Motion interval')
    expect(interval).to_have_value('.7')
    interval.select_option('shot')
    with tab.expect_response(lambda r:r.url.endswith('/api/coach/streak')) as response:
        click('Motion map')
    assert response.value.status==200
    expect(panel.locator('.c-streak')).to_contain_text('seek only')
    snap('motion-map')
    panel.get_by_label('Faint',exact=True).check()
    canvas=panel.locator('.c-frame canvas')
    canvas.click(position={'x':50,'y':93})
    expect(panel.locator('.c-streak')).to_contain_text('No change here')
    t,x,y=saved['record']['shots'][0]['track'][4]
    def pick(double=False):
        width,height=canvas.evaluate('n=>[n.clientWidth,n.clientHeight]')
        (canvas.dblclick if double else canvas.click)(position={'x':x*width/1280,'y':y*height/720})
    pick(double=True)
    expect(panel.locator('.c-streak')).to_contain_text('verify on video')
    expect(panel.locator('.c-frame')).to_have_attribute('aria-busy','false')
    assert abs(panel.locator('video').evaluate('n=>n.currentTime')-t)<.034
    assert original==hint.inner_text()
    snap('motion-check')
    click('Motion map')
    expect(panel.locator('.c-streak')).to_contain_text('seek only')
    click('Next frame')
    expect(panel.get_by_role('button',name='Motion map',exact=True)).to_be_visible()
    interval.select_option('.7')
    click('Motion map')
    expect(panel.locator('.c-streak')).to_contain_text('seek only')
    tab.set_viewport_size(dict(width=374,height=850))
    snap('motion-mobile')
    tab.set_viewport_size(dict(width=1440,height=980))
    mark.select_option('feet')
    expect(panel.locator('.c-streak')).to_be_hidden()
    assert read(store.directory/'coach.json')==saved
    click('Cancel')
    panel.locator('[data-link="P001-1"]').click()
    click('Edit shot')
    panel.get_by_label('Mark',exact=True).select_option('track')
    for _ in range(5):
        click('Next frame')
    click('Clear mark')
    click('Next frame')
    click('Clear mark')
    click('Find ball between marks')
    expect(panel.get_by_role('button',name='Keep centre')).to_be_enabled(timeout=30000)
    # At exactly 17/30 some browsers show frame 16 despite reporting 17/30.
    # Read the actual synthetic ball, not just the media clock.
    shown=panel.locator('video').evaluate("""video=>{
      const c=document.createElement('canvas');
      c.width=video.videoWidth;c.height=video.videoHeight;
      const ctx=c.getContext('2d');ctx.drawImage(video,0,0);
      const im=ctx.getImageData(0,0,c.width,c.height).data;
      let x=0,y=0,n=0;
      for(let i=0;i<im.length;i+=4)if(im[i]>121&&im[i+1]-im[i+2]>64){
        x+=(i/4)%c.width;y+=Math.floor(i/4/c.width);n++;
      }
      return [x/n,y/n];
    }""")
    target=read(store.directory/'coach.json')['record']['shots'][0]['track'][4]
    assert abs(target[0]-17/30)<.0001
    assert max(abs(a-b) for a,b in zip(shown,target[1:]))<2,(shown,target)
    snap('ball-suggestion')
    click('Keep centre')
    click('Skip')
    expect(panel.locator('.c-suggestions')).to_contain_text('No more suggestions')
    panel.get_by_label('Time error (s)').evaluate('''e=>{
      e.value='.04';e.dispatchEvent(new Event('input',{bubbles:true}));
    }''')
    click('Remove boundary samples')
    expect(panel.get_by_role('button',name='Remove boundary samples')).to_have_count(0)
    click('Cancel')
    expect(panel.locator('.c-flash')).to_have_text('')
    # At 30 fps the displayed frame at 1.467 contains the contact at 1.47.
    for t,shot in [('1.466','P001-1'),('1.467','P001-2')]:
        panel.get_by_label('Source time',exact=True).evaluate('''(e,t)=>{
          e.value=t;e.dispatchEvent(new Event('input',{bubbles:true}));
        }''',t)
        expect(panel.locator('tr.active')).to_have_attribute('data-link',shot)
    panel.locator('[data-link="P001-2"]').click()
    expect(panel.locator('tr.active')).to_have_attribute('data-link','P001-2')
    snap('replay')
    before=panel.locator('video').evaluate('v=>v.currentTime')
    click('Next frame')
    after=panel.locator('video').evaluate('v=>v.currentTime')
    assert abs(after-before-1/30)<.002
    click('Previous frame')
    chart=panel.locator('.c-court')
    cap=chart.evaluate('n=>n.toDataURL()')
    chart.press('ArrowLeft')
    assert chart.evaluate('n=>n.toDataURL()')!=cap
    click('Reset view')
    click('Overhead')
    panel.get_by_label('Angle guide',exact=True).select_option('11.885')
    expect(panel.locator('.c-options')).to_contain_text('Choose a ground drive')
    panel.locator('[data-link="P001-3"]').click()
    expect(panel.locator('.c-options')).to_contain_text('Receiver vs bisector')
    before_chart=chart.evaluate('n=>n.toDataURL()')
    panel.get_by_label('Angle guide',exact=True).select_option('6.4')
    assert before_chart!=chart.evaluate('n=>n.toDataURL()')
    snap('angles')
    panel.locator('[data-link="P001-1"]').click()
    click('Height')
    click('Seek to peak')
    rise=read(store.directory/'coach.json')['derived']['P001-1']['rise']
    assert abs(panel.locator('video').evaluate('v=>v.currentTime')-rise['t'])<.001
    expect(panel.locator('.c-info')).to_contain_text('Rebound apex')
    snap('rebound')
    click('Edit shot')
    spin=panel.get_by_label('Spin',exact=True)
    source=panel.get_by_label('Spin source',exact=True)
    expect(source).to_have_value('inferred')
    spin.select_option('slice')
    expect(source).to_have_value('tentative')
    spin.select_option('unknown')
    expect(source).to_be_disabled()
    spin.select_option('flat')
    source.select_option('inferred')
    panel.get_by_label('Mark',exact=True).select_option('afterBounce')
    search=panel.get_by_label('Ball search',exact=True)
    expect(search).to_have_value('colour')
    search.select_option('pale')
    expect(panel.locator('.c-form')).to_contain_text('Shoes, tape and lines')
    expect(panel.locator('.c-form')).to_contain_text('15 samples')
    click('Clear mark')
    expect(panel.locator('.c-form')).to_contain_text('14 samples')
    click('Find ball between marks')
    expect(panel.get_by_role('button',name='Keep centre')).to_be_enabled(timeout=30000)
    click('Keep centre')
    expect(panel.locator('.c-form')).to_contain_text('15 samples')
    click('Go to contact')
    panel.locator('.c-frame canvas').click(position={'x':60,'y':42})
    expect(panel.locator('.c-form')).to_contain_text('Choose a frame after it')
    panel.get_by_text('Flight estimate',exact=True).click()
    panel.get_by_label('Airborne serve · assume a depth',exact=True).check()
    expect(panel.locator('.c-form')).to_contain_text('clear the hitter')
    panel.get_by_label('Mark',exact=True).select_option('feet')
    click('Clear mark')
    for k,v in [('Depth (m)','11.8'),('Minimum (m)','11.1'),('Maximum (m)','12.5'),
                ('Independent depth evidence','Separate synthetic angle')]:
        panel.get_by_label(k,exact=True).fill(v)
    snap('airborne')
    click('Save shot')
    expect(panel.locator('.c-flash')).to_have_text('Saved',timeout=25000)
    trial=read(store.directory/'coach.json')['derived']['P001-1']
    assert 'feet' not in trial and trial['flight']['depthSource']=='serveDepth'
    click('Shot data')
    expect(panel).to_contain_text('Separate synthetic angle')
    click('3D court')
    panel.locator('[data-link="P001-2"]').click()
    click('Height')
    expect(panel.get_by_role('button',name='Seek to peak')).not_to_be_visible()
    expect(panel.locator('.c-elevation')).to_be_visible()
    click('Seek to net')
    flight=read(store.directory/'coach.json')['derived']['P001-2']['flight']
    video=panel.locator('video')
    assert abs(video.evaluate('v=>v.currentTime')-flight['crossing'])<.001
    panel.get_by_label('Timeline span',exact=True).select_option('8')
    snap('height')
    click('Shot data')
    expect(panel).to_contain_text('Held-out RMS')
    click('3D court')
    click('Edit shot')
    panel.get_by_text('Flight estimate',exact=True).click()
    expect(panel.get_by_role('checkbox',name='I checked the clock. Try a 3D fit.')).to_be_checked()
    verified=panel.get_by_role('checkbox',name='Verified real-time source clock')
    verified.uncheck()
    expect(panel.get_by_role('checkbox',name='I checked the clock. Try a 3D fit.')).not_to_be_checked()
    panel.get_by_role('checkbox',name='I checked the clock. Try a 3D fit.').check()
    expect(verified).to_be_checked()
    expect(panel.get_by_label('Time error (s)')).not_to_have_value('')
    note=panel.get_by_role('textbox',name='Coaching note',exact=True)
    note.fill('Try one deeper target.')
    click('Go to contact')
    control=panel.locator('.c-frame canvas')
    control.click(position={'x':60,'y':42})
    click('Save shot')
    expect(panel.locator('.c-flash')).to_have_text('Saved',timeout=25000)
    expect(panel.locator('tr.active')).to_have_attribute('data-link','P001-2')
    latest=read(store.directory/'coach.json')
    edited=latest['record']['shots'][1]
    assert edited['note']=='Try one deeper target.'
    assert edited['contactPx'][0]<160
    assert latest['derived'][edited['id']]['flight']['reason']=='contact'
    assert latest['derived']['P001-1']['rise']['reason']=='contact'
    click('Court map')
    click('Loupe')
    click('Loupe')
    click('Check movement')
    expect(panel.locator('.c-scan')).to_contain_text('No clear movement',timeout=40000)
    click('Largest shift')
    click('Reference')
    snap('map')
    click('Check court automatically')
    expect(panel.locator('.c-guide')).to_contain_text('Maps agree', timeout=25000)
    assert read(store.directory/'coach.json') == latest
    click('Find painted lines')
    expect(panel.get_by_role('button',name='Use point')).to_be_visible(timeout=25000)
    snap('paint')
    click('Next frame')
    click('Return to frame')
    click('Use point')
    expect(panel.locator('.c-flash')).to_have_text('Unsaved')
    click('Skip')
    click('Finish')
    expect(panel.locator('.c-guide')).to_be_empty()
    assert read(store.directory/'coach.json')==latest
    click('Undo')
    expect(panel.locator('.c-scan')).to_contain_text('No clear movement')
    canvas=panel.locator('.c-frame canvas')
    mark=latest['record']['views'][0]['marks']['nearL']
    w,h=canvas.evaluate('n=>[n.clientWidth,n.clientHeight]')
    pos=canvas.bounding_box()
    u,v=pos['x']+w*mark[0]/1280,pos['y']+h*mark[1]/720
    tab.mouse.move(u,v)
    tab.mouse.down()
    tab.mouse.move(u+1,v)
    tab.mouse.up()
    expect(panel.locator('.c-flash')).to_have_text('Unsaved')
    canvas.press('ArrowRight')
    expect(panel.get_by_role('button',name='Confirm map')).to_be_enabled(timeout=15000)
    click('Save draft')
    expect(panel.locator('.c-flash')).to_have_text('Saved')
    latest=read(store.directory/'coach.json')
    assert latest['maps']['source']['H'] is None
    assert latest['record']['views'][0]['marks']['nearL'][0]>mark[0]
    click('Confirm map')
    expect(panel.get_by_text('3D confirmed',exact=True)).to_be_visible(timeout=35000)
    assert read(store.directory/'coach.json')['maps']['source']['status']=='spatial'
    click('Analysis')
    panel.get_by_label('Data',exact=True).select_option('all')
    expect(panel.locator('.c-kpis')).to_contain_text('8 / 8')
    expect(panel.get_by_text('Time from previous hit · s',exact=True)).to_be_attached()
    panel.get_by_label('Group by',exact=True).select_option('opponent')
    panel.get_by_label('Field',exact=True).select_option('phase')
    panel.get_by_label('Value',exact=True).select_option('plusOne')
    expect(panel.locator('.c-kpis')).to_contain_text('4 / 8')
    panel.get_by_label('Map',exact=True).select_option('feet')
    snap('analysis')
    expect(panel.locator('.c-points')).to_contain_text('Points with a matching shot')
    points=download(tab,'Points CSV').splitlines()
    assert len(points)==5 and 'wonReview' in points[0]
    csv=download(tab,'Shots CSV').splitlines()
    assert len(csv)==5 and all('"plusOne"' in row for row in csv[1:])
    body=download(tab,'Download brief')
    assert '4 / 8' in body and 'Source video times.' in body
    check_brief(tab,body,artifacts,'brief')
    click('Court zones')
    expect(panel.locator('.c-grids')).to_contain_text('Shots · 4')
    click('Reset')
    click('Plot dots')
    expect(panel.locator('.c-zone-chart svg circle').first).to_be_visible()
    click('Show values')
    toggle=panel.locator('.c-inspect').first
    toggle.click()
    expect(toggle).to_have_attribute('aria-pressed','true')
    expect(panel.locator('.c-ranges')).to_contain_text(' m')
    expect(panel.locator('svg [data-range]').first).to_be_attached()
    click('Following range')
    expect(toggle).to_have_attribute('aria-pressed','false')
    click('Previous range')
    expect(toggle).to_have_attribute('aria-pressed','true')
    click('Grid')
    expect(toggle).to_have_attribute('aria-pressed','false')
    placed=panel.locator('.c-zone-grid[data-field="bounce"] .c-bin:enabled').first
    placed.click()
    chosen=placed.get_attribute('data-zone')
    expect(placed).to_have_attribute('aria-pressed','true')
    click('Points won')
    snap('zones')
    panel.locator(f'.c-zone-chart svg [data-field="bounce"][data-zone="{chosen}"]').click()
    expect(placed).to_have_attribute('aria-pressed','false')
    click('Cells')
    click('Ball contact ≈')
    expect(panel.locator('.c-zone-grid[data-field=contact] .c-bin')).to_have_count(25)
    tab.set_viewport_size(dict(width=340,height=840))
    snap('zones-mobile')
    tab.set_viewport_size(dict(width=1440,height=980))
    panel.locator('.c-zone-evidence button[aria-label^="Rally"]').first.click()
    expect(panel.locator('.c-pressure .c-ball')).to_have_count(3)
    panel.get_by_label('Sequence data',exact=True).select_option('')
    panel.get_by_label('Opening phase',exact=True).select_option('serve')
    expect(panel.locator('.c-stage.here')).to_contain_text('P001-2')
    expect(panel.locator('.c-tempo')).to_contain_text('1.07 s')
    click('Same rally')
    expect(panel).to_contain_text('Same rally · 1 point')
    expect(panel.get_by_label('Paired example',exact=True).locator('option')).to_have_count(1)
    tab.wait_for_function("""()=>[...document.querySelectorAll('.c-next video')].length===2&&
      [...document.querySelectorAll('.c-next video')].every((v,i)=>
        v.readyState>=2&&!v.seeking&&Math.floor(v.currentTime*30)===[12,87][i])""")
    panel.get_by_label('Pause at',exact=True).select_option('3')
    tab.wait_for_function("""()=>[...document.querySelectorAll('.c-next video')].every((v,i)=>
        v.readyState>=2&&!v.seeking&&Math.floor(v.currentTime*30)===[27,116][i])""")
    expect(panel.locator('.c-gap')).to_have_count(0)  # no fourth hit
    snap('same-rally')
    click('One sequence')
    panel.get_by_label('Pause at',exact=True).select_option('2')
    tab.wait_for_function("""()=>{const v=document.querySelector('.c-next video');
      return v?.readyState>=2&&!v.seeking&&Math.floor(v.currentTime*30)===87}""")
    snap('exchange')
    expect(panel.locator('.c-pressure [aria-current=step]')).to_have_attribute('data-hit','P001-3')
    panel.locator('.c-pressure [data-hit=P001-1]').click()
    tab.wait_for_function("""()=>{const v=document.querySelector('.c-next video');
      return v?.readyState>=2&&!v.seeking&&Math.floor(v.currentTime*30)===12}""")
    expect(panel.locator('.c-pressure [aria-current=step]')).to_have_attribute('data-hit','P001-1')
    expect(panel.locator('.c-rally-readout')).to_contain_text('P001-1')
    panel.get_by_label('Pause at',exact=True).select_option('3')
    tab.wait_for_function("""()=>{const v=document.querySelector('.c-next video'),c=document.querySelector('.c-observed');
      return v?.readyState>=2&&!v.seeking&&Math.floor(v.currentTime*30)===27&&c&&!c.hidden&&
      c.getContext('2d').getImageData(0,0,c.width,c.height).data.some(x=>x)}""")
    toggle=panel.get_by_label('Marks',exact=True)
    toggle.uncheck()
    expect(panel.locator('.c-observed')).to_be_hidden()
    toggle.check()
    expect(panel.locator('.c-observed')).to_be_visible()
    panel.get_by_label('Pause at',exact=True).select_option('2')
    click('Play sequence')
    tab.wait_for_function("()=>!document.querySelector('.c-next video').paused")
    click('Pause')
    click('Next start')
    expect(panel.locator('.c-stage.here')).to_contain_text('P002-2')
    tab.set_viewport_size(dict(width=340,height=840))
    snap('exchange-mobile')
    tab.set_viewport_size(dict(width=1440,height=980))
    click('Compare')
    panel.get_by_label('Comparison data',exact=True).select_option('all')
    panel.get_by_label('Phase',exact=True).select_option('plusOne')
    panel.get_by_label('Condition',exact=True).select_option('incomingLane')
    panel.get_by_label('Measure',exact=True).select_option('defending')
    expect(panel.locator('.c-comparison')).to_contain_text('2/2')
    body=download(tab,'Comparison brief')
    assert 'Playing in defence' in body and '2/2' in body
    check_brief(tab,body,artifacts,'comparison')
    panel.get_by_label('Comparison data',exact=True).select_option('')
    expect(panel.locator('.c-comparison')).to_contain_text('1/1')
    def pair(frame):
        tab.wait_for_function("""(f)=>{
          const videos=[...document.querySelectorAll('#coach .c-pair video')];
          return videos.length===2&&videos.every(v=>v.readyState>=2&&v.muted&&v.paused&&!v.seeking&&
            Math.floor(v.currentTime*30)%144===f);
        }""",arg=frame)
    pair(87)
    snap('compare')
    click('Pin for retest')
    expect(panel.locator('.c-flash')).to_contain_text('Pinned locally')
    pair(87)
    click('Back one frame')
    pair(86)
    click('Advance one frame')
    pair(87)
    panel.get_by_label('Compare speed',exact=True).select_option('1')
    click('Play pair')
    tab.wait_for_function("""()=>[...document.querySelectorAll('.c-pair video')].every(
      v=>!v.paused&&v.currentTime*30%144>31&&v.currentTime*30%144<70)""")
    click('Pause pair')
    click('Contact')
    pair(87)
    panel.get_by_label('Measure',exact=True).select_option('deepReply')
    expect(panel.locator('.c-caution')).to_contain_text('No session')
    panel.get_by_label('Phase',exact=True).select_option('serve')
    panel.get_by_label('Measure',exact=True).select_option('followMiss')
    panel.get_by_label('Condition',exact=True).select_option('responseLane')
    panel.get_by_label('Group A',exact=True).select_option('right')
    pair(12)
    panel.get_by_label('Align at',exact=True).select_option('reply')
    pair(44)
    panel.get_by_label('Align at',exact=True).select_option('follow')
    pair(87)
    expect(panel.locator('.c-film').first).to_contain_text('P001-1 → P001-2 → [P001-3]')
    snap('sequence-pair')
    body=download(tab,'Comparison brief')
    assert 'P001-2 ·' in body and 'P001-3 ·' in body
    check_brief(tab,body,artifacts,'next')
    panel.get_by_label('Examples',exact=True).select_option('free')
    panel.get_by_label('Left clip',exact=True).select_option('P001-1')
    expect(panel.locator('.c-sync input[type=range]')).to_have_attribute('min','-12')
    click('Contact')
    panel.get_by_role('button',name='Replay shot',exact=True).first.click()
    expect(panel.locator('tr.active')).to_have_attribute('data-link','P001-1')
    assert panel.locator('video').count()==1
    click('Players')
    expect(panel.locator('.c-retest')).to_contain_text('Waiting for a later date')
    expect(panel.locator('.c-retest')).to_contain_text('Opponent changed or unknown')
    snap('retest')
    panel.get_by_label('Focus',exact=True).first.fill('More height')
    click('Sky')
    assert panel.get_by_label('Focus',exact=True).first.input_value()=='More height'
    click('Save to history')
    expect(panel.locator('.c-flash')).to_have_text('Saved locally')
    snap('history')
    panel.get_by_label('Trend measure',exact=True).select_option('clearance')
    expect(panel.locator('.c-trend')).to_have_attribute('aria-label','Net margin ≈ · P50 (m)')
    panel.get_by_label('All surfaces',exact=True).select_option(index=1)
    panel.get_by_label('All opponents',exact=True).select_option(index=1)
    panel.get_by_label('All coverage',exact=True).select_option(index=1)
    snap('trend')
    tab.set_viewport_size(dict(width=390,height=844))
    snap('history-mobile')
    click('Analysis')
    snap('analysis-mobile')
    click('Compare')
    snap('compare-mobile')
    click('Replay')
    snap('replay-mobile')
    click('Court map')
    snap('map-mobile')
    click('← Back to edit')
    expect(panel).not_to_be_visible()
    tab.set_viewport_size(dict(width=1440,height=980))
    tab.locator('#coach-open').click()
    panel.locator('[data-link="P002-1"]').click()
    click('Edit shot')
    panel.get_by_label('Mark',exact=True).select_option('footwork')
    panel.get_by_label('Whose foot',exact=True).select_option('B')
    panel.get_by_label('Support type',exact=True).select_option('split')
    panel.get_by_label('Foot error · px',exact=True).fill('2')
    panel.get_by_label('Step error · s',exact=True).fill('.03')
    projection=panel.locator('.c-frame canvas')
    player=read(store.directory/'coach.json')['record']['shots'][3]
    assert player['id']=='P002-1'
    def place():
        expect(panel.locator('.c-frame')).to_have_attribute('aria-busy','false')
        frame=projection.bounding_box()
        video=panel.locator('video')
        x,y=player['opponent']
        projection.click(position={'x':x*frame['width']/video.evaluate('v=>v.videoWidth'),
                                   'y':y*frame['height']/video.evaluate('v=>v.videoHeight')})
    place()
    expect(panel).to_contain_text('Choose a frame after contact')
    for _ in range(6):
        click('Next frame')
    place()
    mark=panel.locator('.c-steps button:visible').filter(has_text='Split landing')
    expect(mark).to_have_count(1)
    click('Clear mark')
    expect(mark).to_have_count(0)
    place()
    click('Next frame')
    mark.click()
    snap('footwork-mark')
    click('Save shot')
    note=panel.get_by_label('Footwork or room to swing · visible cues',exact=True)
    expect(note).to_be_focused()
    note.fill('Scripted split on synthetic return.')
    click('Save shot')
    expect(panel.locator('.c-form')).to_have_count(0)
    panel.locator('[data-link="P002-1"]').click()
    click('Overhead')
    panel.locator('.c-supports button').click()
    expect(panel.locator('.c-frame')).to_have_attribute('aria-busy','false')
    assert abs(panel.locator('video').evaluate('v=>v.currentTime')-5.4)<.001
    snap('footwork-court')
    click('Shot data')
    expect(panel.locator('.c-supports')).to_contain_text('+0.20')
    snap('footwork-data')
    tab.set_viewport_size(dict(width=390,height=844))
    snap('footwork-mobile')
    tab.set_viewport_size(dict(width=1440,height=980))
    click('Analysis')
    assert 'split' in download(tab,'Footwork CSV')
    click('Sky')
    panel.get_by_label('Map',exact=True).select_option('splitLanding')
    expect(panel).to_contain_text('1 / 2 mapped')
    snap('footwork-map')
    click('Replay')
    panel.locator('[data-link="P002-3"]').click()
    click('Edit shot')
    panel.get_by_label('Mark',exact=True).select_option('secondBounce')
    place()
    expect(panel).to_contain_text('After the first rebound samples')
    projection=panel.locator('.c-frame canvas')
    panel.get_by_label('Source time',exact=True).evaluate(
        "el=>{el.value=9.2;el.dispatchEvent(new Event('input',{bubbles:true}));}")
    place()
    expect(panel.locator('.c-form')).to_contain_text('00:09.20')
    panel.get_by_label('Mark',exact=True).select_option('bounce')
    click('Clear mark')
    expect(panel).to_contain_text('Clear later bounces')
    panel.get_by_label('Mark',exact=True).select_option('secondBounce')
    click('Clear mark')
    expect(panel.locator('.c-form')).to_contain_text('Not marked')
    click('Cancel')
    click('← Back to edit')
    tab.locator('#language').click()
    tab.locator('#coach-open').click()
    click('分析')
    expect(panel).to_contain_text('训练计划')
    snap('analysis-zh')
    body=download(tab,'下载简报')
    assert '训练简报' in body
    check_brief(tab,body,artifacts,'brief-zh')
    click('回合')
    expect(panel).to_contain_text('优势延续了吗')
    snap('exchange-zh')
    click('对照')
    expect(panel).to_contain_text('触拍对照')
    snap('compare-zh')
    click('← 返回剪辑')


def linked_export(page,work,store,artifacts):
    """Shared players and repeated shot IDs at 25 and 30 fps."""
    with patch('demo.coach_demo.FPS',25):
        other=build(work/'mixed',session=2,count=1)
    assert str(other.get()['fps']) in ('25','25/1')
    target=work/'selected.html'
    offline([store.directory,other.directory],target,requested=True,linked=True)
    raw=target.read_text(encoding='utf-8')
    assert all(k not in raw for k in ('player-river','More height',str(work)))
    page.set_content(raw,wait_until='domcontentloaded')
    panel=page.locator('#coach')
    panel.locator('video').wait_for()
    button(panel,'Trends')
    editor_style(page, '#coach')
    expect(panel.locator('input')).to_have_count(0)
    expect(panel).to_contain_text('2026-01-15')
    button(panel,'Analysis')
    button(panel,'Rallies')
    panel.get_by_label('Sequence data',exact=True).select_option('all')
    panel.get_by_label('Opening phase',exact=True).select_option('serve')
    button(panel,'Pair similar starts')
    expect(panel.locator('.c-peer')).to_contain_text('Same phase')
    page.wait_for_function("""()=>document.querySelectorAll('.c-next video').length===2&&
      [...document.querySelectorAll('.c-next video')].every(v=>v.readyState>=2&&!v.seeking&&v.muted)""")
    if artifacts:
        page.screenshot(path=str(artifacts/'exchange-pair.png'))
    button(panel,'One sequence')
    button(panel,'Same rally')
    expect(panel).to_contain_text('Same rally · 1 point')
    expect(panel.get_by_label('Paired example',exact=True).locator('option')).to_have_count(1)
    button(panel,'One sequence')
    button(panel,'Compare')
    panel.get_by_label('Comparison data',exact=True).select_option('all')
    panel.get_by_label('Examples',exact=True).select_option('free')
    first='["session-1","P001-1"]'
    second='["session-2","P001-1"]'
    panel.get_by_label('Left clip',exact=True).select_option(first)
    panel.get_by_label('Right clip',exact=True).select_option(second)
    def frames():
        page.wait_for_function("""()=>[...document.querySelectorAll('.c-pair video')].every(
          v=>v.readyState>=2&&!v.seeking&&v.currentTime>0)""")
        return panel.locator('.c-pair video').evaluate_all("""vs=>vs.map((v,i)=>
          Math.floor(v.currentTime*(i?25:30)))""")
    assert frames()==[12,10]
    for _ in range(5):
        button(panel,'Advance one frame')
    assert frames()==[18,15]
    button(panel,'Contact')
    assert frames()==[12,10]
    if artifacts:
        page.screenshot(path=str(artifacts/'linked.png'))
    panel.get_by_role('button',name='Replay shot',exact=True).nth(1).click()
    expect(panel.locator('.c-nav')).to_contain_text('Practice 3')
    panel.locator('tr.active[data-link="P001-1"]').wait_for()
    expect(panel.locator('.c-frame')).to_have_attribute('aria-busy','false')


def moving_frames(page,work,artifacts):
    with patch('demo.coach_demo.picture',textured):
        store=build(work/'pan',count=1)
    server=make_server(store.directory)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        page.goto(server.launch_url,wait_until='domcontentloaded')
        page.locator('#coach-open').click()
        panel=page.locator('#coach')
        def click(name):
            button(panel,name)
        def enable(name):
            expect(panel.get_by_role('button',name=name,exact=True)).to_be_enabled(timeout=18000)
        data=lambda:read(store.directory/'coach.json')
        panel.locator('[data-link="P001-1"]').click()
        click('Court map')
        expect(panel.locator('.c-frame')).to_have_attribute('aria-busy','false')
        page.once('dialog',lambda d:d.accept())
        click('Map individual frames')
        enable('Confirm map')
        click('Confirm map')
        expect(panel.get_by_text('Ground confirmed',exact=True)).to_be_visible()
        d=data()
        one=d['derived']['P001-1']
        assert one['bounceStatus']=='unmapped' and one['feet']
        assert one['flight']['reason']=='moving'
        click('Next frame')
        expect(panel.get_by_role('button',name='Confirm map',exact=True)).to_be_disabled()
        click('Return to map')
        enable('Confirm map')
        first=d['record']['shots'][0]
        n=int(first['bounce'][0]*30)
        target=panel.get_by_label('Map frame',exact=True)
        target.select_option(str(n))
        enable('Suggest from frame')
        panel.get_by_label('Image matching area',exact=True).select_option('high')
        with page.expect_response(lambda r: r.url.endswith('/api/coach/transfer')) as request:
            click('Suggest from frame')
        assert request.value.json()['lowerGraphics'] is True
        expect(panel).to_contain_text('Verify against paint',timeout=30000)
        expect(panel).to_contain_text('leave-out shift')
        enable('Confirm map')
        assert data()==d
        if artifacts:
            page.screenshot(path=str(artifacts/'transfer.png'))
        click('Save draft')
        expect(panel.locator('.c-flash')).to_have_text('Saved')
        enable('Confirm map')
        d=data()
        assert d['derived']['P001-1']['bounceStatus']=='unmapped'
        click('Confirm map')
        expect(panel.get_by_text('Ground confirmed',exact=True)).to_be_visible()
        now=data()
        assert len(now['record']['views'][0]['keyframes'])==2
        assert now['derived']['P001-1']['bounce']
        click('Replay')
        expect(panel).to_contain_text('Moving view')
        panel.locator('[data-link="P001-1"]').click()
        click('Edit shot')
        click('Previous frame')
        expect(panel.locator('.c-frame')).to_have_attribute('aria-busy','false')
        dialogs=[]
        def retime(dialog):
            dialogs.append(dialog.message)
            dialog.dismiss() if len(dialogs)==1 else dialog.accept()
        for _ in range(2):
            page.once('dialog',retime)
            click('Set time here')
        assert len(dialogs)==2 and 'clear the contact' in dialogs[0]
        expect(panel.locator('.c-form')).to_contain_text('Not marked')
        click('Cancel')
        assert data()==now
        click('Court map')
        enable('Use one fixed map')
        page.once('dialog',lambda d:d.accept())
        click('Use one fixed map')
        enable('Map individual frames')
        assert data()['maps']['source']['H'] is None
    finally:
        server.shutdown()
        server.server_close()


def practice_pairs(page,work,artifacts):
    """Correct who hit the third shot without moving anyone's feet."""
    store=build(work/'pairs',count=2)
    _,case=double_sample()
    r=case['record']
    r['binding']=binding(store.get())
    old=r['shots'][2]
    assert old['player']=='A2'
    save(store,r,1)
    p,other=double_sample(1)
    earlier=Store(work/'pair-earlier')
    write(earlier.path,p)
    save(earlier,other['record'],0)
    library=work/'pairs.db'
    bundle(earlier,library,dict(action='publish',revision=1))
    server=make_server(store.directory,library=library)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        page.goto(server.launch_url,wait_until='domcontentloaded')
        page.locator('#coach-open').click()
        panel=page.locator('#coach')
        def click(name):
            button(panel,name)
        panel.locator('[data-link="P001-3"]').click()
        click('Overhead')
        click('Edit shot')
        panel.get_by_label('Mark',exact=True).select_option('at:A2')
        who=panel.get_by_label('Player',exact=True)
        expect(who).to_have_value('A2')
        who.select_option('A1')
        click('Save shot')
        expect(panel.get_by_role('button',name='Edit shot',exact=True)).to_be_visible()
        saved=read(store.directory/'coach.json')
        assert saved['revision']==3
        s=saved['record']['shots'][2]
        assert s['player']=='A1' and s['feet']==old['positions']['A1']
        assert s['positions']==dict(A2=old['feet'],B1=old['positions']['B1'],B2=old['positions']['B2'])
        click('Players')
        expect(panel.get_by_label('Player ID',exact=True)).to_have_count(4)
        click('Save to history')
        expect(panel.locator('.c-flash')).to_have_text('Saved locally')
        expect(panel.get_by_label('All partners',exact=True).locator('option')).to_have_count(2)
        click('Analysis')
        panel.get_by_label('Data',exact=True).select_option('all')
        panel.get_by_label('Group by',exact=True).select_option('thirdHitter')
        expect(panel).to_contain_text('Doubles only')
        expect(panel.locator('.c-kpis')).to_contain_text('5 / 5')
        if artifacts:
            page.screenshot(path=str(artifacts/'pairs.png'))
        click('Member A2')
        expect(panel.locator('.c-kpis')).to_contain_text('1 / 1')
    finally:
        server.shutdown()
        server.server_close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--screenshots',type=Path)
    parser.add_argument('--export',action='store_true')
    args=parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True,exist_ok=False)
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        work=Path(tmp)
        store=build(work/'current',count=2)
        p,r=synthetic(1,count=2)
        for s in r['shots']:
            s['fit']=False
        earlier=Store(work/'different')
        write(earlier.path,p)
        save(earlier,r,0)
        library=work/'samples.db'
        bundle(earlier,library,dict(action='publish',revision=1))
        server=make_server(store.directory,library=library)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        browser=pw.chromium.launch(executable_path=shutil.which('chromium') or None)
        errors=[]
        try:
            page=browser.new_page(viewport=dict(width=1440,height=980),locale='en-US')
            page.on('pageerror',lambda e:errors.append(str(e)))
            exercise(page,server,store,args.screenshots)
            page.set_viewport_size(dict(width=1440,height=980))
            practice_pairs(page,work,args.screenshots)
            moving_frames(page,work,args.screenshots)
            page.close()
            if args.export:
                target=work/'replay.html'
                saved=read(store.directory/'coach.json')
                second=next(s for s in saved['record']['shots'] if s['id']=='P002-2')
                second['netTouch']='possibleCord'
                annotated=save(store,saved['record'],saved['revision'])
                assert annotated['derived']['P002-2']['flight']['reason']=='interrupted'
                offline([store.directory],target,['P002'],True)
                assert str(work) not in target.read_text(encoding='utf-8')
                page=browser.new_page()
                page.on('pageerror',lambda e:errors.append(str(e)))
                page.on('request',lambda r:errors.append('External request') if r.url.startswith('http') else None)
                page.set_content(target.read_text(encoding='utf-8'),wait_until='domcontentloaded')
                page.locator('#coach video').wait_for()
                assert page.locator('#coach tr[data-link]').count()==3
                assert page.locator('#coach button:has-text("Edit shot")').count()==0
                page.locator('tr[data-link="P002-1"]').click()
                page.locator('.c-supports button').click()
                expect(page.locator('.c-frame')).to_have_attribute('aria-busy','false')
                assert abs(page.locator('#coach video').evaluate('v=>v.currentTime')-.6)<.001
                button(page.locator('#coach'),'Replay point')
                page.locator('tr[data-link="P002-2"].active').wait_for(timeout=10000)
                expect(page.locator('#coach')).to_contain_text('Net contact possible.')
                button(page.locator('#coach'),'Analysis')
                expect(page.locator('.c-kpis')).to_contain_text('2 / 2')
                expect(page.locator('#coach')).to_contain_text('replies to possible net cords')
                body=download(page,'Download brief')
                assert 'Edited clip times.' in body
                assert len(download(page,'Shots CSV').splitlines())==3
                assert '"split","0.6","0.2"' in download(page,'Footwork CSV')
                button(page.locator('#coach'),'Compare')
                expect(page.locator('.c-pair video')).to_have_count(2)
                page.wait_for_function("""()=>[...document.querySelectorAll('.c-pair video')].every(
                  v=>v.readyState>=2&&v.currentTime>0&&v.currentTime<4.8)""")
                p,data,clips=selection(store,['P002'],True)
                report=reel(p,data,clips,work/'reel',requested=True)
                assert report['frames']==144
                assert report['render']['audioSamples']==round(report['render']['sampleRate']*4.8)
                assert report['render']['videoEncodes']==1
                page.close()
                page=browser.new_page(viewport=dict(width=1440,height=980),locale='en-US')
                page.on('pageerror',lambda e:errors.append(str(e)))
                page.on('request',lambda r:errors.append('External request') if r.url.startswith('http') else None)
                linked_export(page,work,store,args.screenshots)
            if errors:
                raise RuntimeError(errors)
        finally:
            browser.close()
            server.shutdown()
            server.server_close()
    print('Coach browser checks passed'+(' with both exports.' if args.export else '.'))


if __name__=='__main__':
    main()
