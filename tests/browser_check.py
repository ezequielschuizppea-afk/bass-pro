r"""Opt-in integration test of the production bundle against a private Flask server.

Run with D:\python.exe tests\browser_check.py after building the frontend.
Requires the Python Playwright library and a local headless Chromium engine.
Screenshots go to verification/qa_zh. Downloads and temporary profiles use .runtime.
"""
import json
import logging
import os
from pathlib import Path
import sys
import threading
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.server import app, RUNTIME
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright, expect

MULTITRACK = Path.home() / 'Desktop' / '贝斯谱' / '轻音少女' / 'Cagayake Girls.gp'
OUTPUT = RUNTIME / 'checks'
SHOTS = ROOT / 'verification' / 'qa_zh'
EDGE = Path('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')


def check_area(page):
    """Check controls as well as document width. Hidden overflow can mask clipped text."""
    layout = page.evaluate("""async () => {
        await document.fonts.ready
        await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))
        const box = s=>document.querySelector(s).getBoundingClientRect()
        const v=box('.canvas-scroller'), paper=box('.score-sheet'), header=box('.topbar')
        const width=Math.min(v.right,paper.right)-Math.max(v.x,paper.x)
        const height=Math.min(v.bottom,paper.bottom)-Math.max(v.y,paper.y)
        const errors=[], bounds=(r,outer)=>r.x>=outer.x-1 && r.right<=outer.right+1 &&
            r.y>=outer.y-1 && r.bottom<=outer.bottom+1
        const group = '.files,.transport,.view-tools,.zoom,.topbar,.strip,.panels,.track-tabs,.track-tab,.statusbar,.mix-buttons'
        const bar = '.topbar,.strip'
        for(const el of document.querySelectorAll(group)){
            if(!el.clientWidth)continue
            if(el.scrollWidth>el.clientWidth+1)errors.push([el.className,'overflow',el.scrollWidth-el.clientWidth])
            const children=[...el.children].filter(c=>c.offsetWidth && !c.matches('.spacer'))
            for(const [i,child] of children.entries()){
                const r=child.getBoundingClientRect()
                if(!bounds(r,el.getBoundingClientRect())) errors.push([el.className,child.outerHTML.slice(0,85),'outside'])
                if(i && children[i-1].getBoundingClientRect().right>r.x+1)errors.push([el.className,i,'overlap'])
            }
        }
        for(const b of document.querySelectorAll('.topbar button,.strip button,.topbar select,.topbar input,.strip .statusbar>*')){
            if(!b.clientWidth)continue
            const r=b.getBoundingClientRect(), name=b.ariaLabel||b.title||b.innerText
            if(!bounds(r,b.closest(bar).getBoundingClientRect())) errors.push([name,'out of view'])
            if(b.scrollWidth>b.clientWidth+1 || b.scrollHeight>b.clientHeight+1)errors.push([name,'clipped'])
            if(b.matches('select')){
                const css=getComputedStyle(b), ctx=document.createElement('canvas').getContext('2d')
                ctx.font=css.font
                const needed=ctx.measureText(b.selectedOptions[0].text).width+parseFloat(css.paddingLeft)+parseFloat(css.paddingRight)+16
                if(needed>b.clientWidth+1)errors.push([name,'selected text',needed,b.clientWidth])
            }
            const walker=document.createTreeWalker(b,NodeFilter.SHOW_TEXT)
            for(let n=walker.nextNode();n;n=walker.nextNode()){
                if(!n.textContent.trim()||n.parentElement.closest('select'))continue
                const range=new Range()
                range.selectNodeContents(n)
                const lines=[...range.getClientRects()]
                if(lines.length>1||lines.some(line=>!bounds(line,r)))errors.push([name,'wrapped or cropped'])
            }
        }
        if(document.documentElement.scrollWidth>innerWidth)errors.push('document overflow')
        return {viewport:[innerWidth,innerHeight],toolbar:header.height,strip:box('.strip').height,
            width,height,paperPercent:100*width*height/innerWidth/innerHeight,errors}
    }""")
    w, h = layout['viewport']
    assert not layout['errors'], layout
    assert layout['toolbar'] <= 48 and layout['strip'] == 34
    for label in ['文件', '打开', '导入 PDF', '简谱工坊', '导出', '工具栏', '节拍器', '预备拍', '混音台', '指板',
                  '鼓垫' if page.locator('.panels [aria-label=鼓垫]').count() else '键盘']:
        control = page.get_by_role('button', name=label, exact=True)
        expect(control).to_be_visible()
        expected = {'导入 PDF':'PDF','简谱工坊':'简谱'}.get(label,label)
        assert control.inner_text() == expected, label
    print('Layout', layout, flush=True)
    assert layout['width'] >= w*.85 and layout['height'] >= h*.82 and layout['paperPercent'] >= 75


def button(page, name):
    return page.get_by_role('button', name=name, exact=True)


def set_number(page, label, n):
    box = page.get_by_label(label, exact=True)
    box.fill(str(n))
    box.press('Enter')
    expect(box).to_have_value(str(n))


def views_check(page, capture):
    expect(page.locator('html')).to_have_attribute('lang','zh-CN')
    expect(page.locator('.track-name')).to_have_count(3)
    expect(page.locator('.palette,.channel')).to_have_count(0)
    view = page.get_by_label('谱面视图')
    expect(view).to_have_value('staff_tab')
    expect(view.locator('option')).to_have_text(['全部','五线谱 + TAB','纯 TAB','五线谱','简谱','对照'])
    expect(page.get_by_label('跳转到段落标记').locator('option').first).to_have_text('段落')
    check_area(page)
    capture('01-default-zh')
    for w,h in [(1024,700),(1440,900)]:
        page.set_viewport_size({'width':w,'height':h})
        check_area(page)
        if w==1024:
            capture('06-laptop-zh')
        for mode in ['tab', 'staff', 'jianpu', 'staff_jianpu', 'staff_tab', 'all']:
            view.select_option(mode)
            expect(view).to_have_value(mode)
            for key, layer in [('staff','五线谱'),('tab','TAB'),('jianpu','简谱')]:
                count=page.locator(f'.score-sheet g[aria-label="{layer}"]').count()
                assert count == (4 if mode=='all' or key in mode else 0), (mode,layer,count)
            assert page.locator('.score-svg').evaluate_all("""els=>els.length>0 && els.every(e=>{
                const bounds=e.getBoundingClientRect()
                return bounds.width>0 && bounds.height>0 && !/NaN|Infinity/.test(e.outerHTML)
                    && e.querySelectorAll('.score-beat').length && e.querySelector('path')
            })""")
    page.keyboard.press('Control+1')
    expect(button(page,'工具栏')).to_have_attribute('aria-pressed','true')
    expect(page.locator('.palette')).to_be_visible()
    capture('02-palette-open-zh')
    page.keyboard.press('Control+1')
    view.select_option('staff_tab')
    for name,value in [('缩小','90%'),('放大','100%'),('放大','110%'),('重置缩放','100%')]:
        page.get_by_title(name,exact=True).click()
        expect(page.get_by_title('重置缩放')).to_have_text(value)
    for title in ['撤销 (Ctrl+Z)','重做 (Ctrl+Y)','快捷键说明 (?)']:
        expect(page.get_by_title(title,exact=True)).to_be_in_viewport()
    title=page.get_by_label('曲名',exact=True)
    original=title.input_value()
    title.fill('曲名与历史')
    page.get_by_title('撤销 (Ctrl+Z)').click()
    expect(title).to_have_value(original)
    page.get_by_title('重做 (Ctrl+Y)').click()
    expect(title).to_have_value('曲名与历史')
    page.get_by_title('快捷键说明 (?)').click()
    expect(page.get_by_role('dialog',name='快捷键一览')).to_be_visible()
    page.keyboard.press('Escape')
    with page.expect_file_chooser() as picker:
        page.keyboard.press('Control+o')
    picker.value.set_files([])
    print('PASS  Chinese bars, zoom and all 6 views at both viewport sizes', flush=True)


def save_project(page):
    with page.expect_download() as saved:
        page.keyboard.press('Control+s')
    return json.loads(saved.value.path().read_bytes())


def instruments_check(page):
    tabs=page.locator('.track-name')
    tabs.nth(1).click()
    button(page,'指板').click()
    expect(page.locator('.wire')).to_have_count(6)
    fret=page.locator('[data-fret="1-12"]')
    fret.click()
    expect(page.locator('[data-fret="1-12"].selected')).to_have_count(1)
    guitar=save_project(page)['tracks'][1]
    assert any(n['string']==1 and n['fret']==12 and n['midi']==guitar['tuning'][0]+12
               for n in guitar['measures'][0]['beats'][0]['notes'])
    button(page,'键盘').click()
    expect(page.locator('.piano .selected').first).to_be_visible()
    tabs.first.click()
    for i, key in enumerate([48,52,55]):
        page.locator(f'.piano [data-midi="{key}"]').click(modifiers=['Shift'] if i else [])
        expect(page.locator('.piano .selected')).to_have_count(i+1)
    tabs.nth(2).click()
    expect(button(page,'指板')).to_be_disabled()
    expect(button(page,'鼓垫')).to_have_attribute('aria-pressed','true')
    expect(page.locator('.pad')).to_have_count(47)
    # Use an empty beat for the two simultaneous pad strikes.
    page.keyboard.press('Enter')
    for i,key in enumerate([36,38]):
        page.locator(f'.pad[data-midi="{key}"]').click(modifiers=['Shift'] if i else [])
    expect(page.locator('.pad.selected')).to_have_count(2)
    saved=save_project(page)
    def pitches(t,b):
        return sorted(n['midi'] for n in saved['tracks'][t]['measures'][0]['beats'][b]['notes'])
    assert pitches(0,0)==[48,52,55] and pitches(2,1)==[36,38]
    button(page,'鼓垫').click()
    print('PASS  guitar fret, keyboard chord, 47 drum pads and simultaneous pad entry', flush=True)


def mixer_check(page, capture):
    mixer=button(page,'混音台')
    mixer.click()
    channels=page.locator('.channel')
    expect(channels).to_have_count(6)
    grip=page.get_by_role('separator',name='调整底部面板高度')
    page.wait_for_function("document.querySelector('.mixer').offsetHeight===176")
    box=grip.bounding_box()
    x,y=box['x']+box['width']/2, box['y']+3
    page.mouse.move(x,y)
    page.mouse.down()
    page.mouse.move(x,y-58,steps=8)
    page.mouse.up()
    page.wait_for_function("document.querySelector('.mixer').offsetHeight>220")
    capture('03-cagayake-mixer-zh')
    dragged=int(grip.get_attribute('aria-valuenow'))
    grip.press('ArrowUp')
    expect(grip).to_have_attribute('aria-valuenow',str(dragged+10))
    grip.dblclick()
    expect(grip).to_have_attribute('aria-valuenow','176')
    for i in range(6):
        for j in range(2):
            switch=channels.nth(i).locator('.mix-buttons button').nth(j)
            mirror=page.locator('.track-tab').nth(i).locator('.mix-buttons button').nth(j)
            switch.click()
            expect(mirror).to_have_attribute('aria-pressed','true')
            mirror.click()
            expect(switch).to_have_attribute('aria-pressed','false')
    channel=channels.nth(4)
    volume,pan=channel.get_by_role('slider').all()
    volume.press('End')
    volume.press('ArrowLeft')
    pan.press('Home')
    pan.press('ArrowRight')
    expect(channel.locator('output')).to_have_text(['126','左63'])
    # Return focus to the editor before testing score shortcuts.
    channel.locator('.channel-name').click()
    snapshot=save_project(page)['tracks'][4]
    assert (snapshot['volume'],snapshot['pan'])==(126,1)
    pan.dblclick()
    expect(pan).to_have_value('64')
    page.get_by_title('复制音轨',exact=True).click()
    expect(channels).to_have_count(7)
    expect(page.locator('.track-tab.active')).to_contain_text('副本')
    page.get_by_title('删除音轨',exact=True).click()
    expect(channels).to_have_count(6)
    page.keyboard.press('Control+z')
    expect(channels).to_have_count(7)
    page.keyboard.press('Control+y')
    expect(channels).to_have_count(6)
    page.locator('.track-name').nth(4).click()
    mixer.click()
    page.wait_for_function("document.querySelector('.mixer').offsetHeight===0")
    print('PASS  all channel mute, solo, gain, pan, duplication/deletion, undo/redo and resizing',flush=True)


def transport_check(page):
    press=page.keyboard.press
    status=page.locator('.statusbar')
    cursor=page.locator('.score-cursor')
    marker=page.get_by_label('跳转到段落标记')
    marker.select_option(label='7 · Intro')
    expect(cursor).to_have_attribute('data-measure','6')
    page.get_by_title('回到开头').click()
    expect(page.get_by_label('跳转到小节')).to_have_value('001')
    press('l')
    expect(page.get_by_label('循环结束小节')).to_have_value('174')
    set_number(page,'循环结束小节',2)
    # Validate the actual per-beat animation against the audio clock at each speed.
    durations=[]
    for speed in [50,100,125]:
        set_number(page,'播放速度百分比',speed)
        page.get_by_title('回到开头').click()
        press('Space')
        expect(status).to_contain_text('播放中')
        page.wait_for_function("document.querySelector('.score-cursor').getAnimations().length>0")
        durations.append(cursor.evaluate("c=>c.getAnimations()[0].effect.getTiming().duration"))
        if speed==125:
            expect(cursor).to_have_attribute('data-measure','1')
            expect(cursor).to_have_attribute('data-measure','0')
            expect(status).to_contain_text('播放中')
        press('Space')
        expect(status).not_to_contain_text('播放中')
    assert abs(durations[0]/durations[1]-2)<.01 and abs(durations[2]/durations[1]-.8)<.01, durations
    press('l')
    expect(page.get_by_label('循环结束小节')).to_have_count(0)
    set_number(page,'播放速度百分比',100)
    print('PASS  marker, return to start, Space, loop 1–2, first beat duration ms at 50/100/125%', durations,flush=True)


def multitrack_check(page, capture):
    page.get_by_label('谱面视图').select_option('staff_tab')
    page.keyboard.press('Home')
    # The input event excludes Playwright's local file handoff. Observe the
    # first rendered system of the new document, then allow a paint.
    page.evaluate("""() => {
        const input=document.querySelector('.files input')
        input.addEventListener('change',()=>{
            const start=performance.now()
            const observer=new MutationObserver(()=>{
                const title=document.querySelector('.sheet-info')
                if(!title.innerText.includes('174')||!document.querySelector('.score-pages .score-svg'))return
                observer.disconnect()
                requestAnimationFrame(()=>requestAnimationFrame(()=>{
                    window.importMs=performance.now()-start
                }))
            })
            observer.observe(document.querySelector('.score-sheet'),{childList:true,subtree:true,characterData:true})
        },{once:true})
    }""")
    with page.expect_response('**/api/score/open') as opened:
        page.locator('.files input').set_input_files(MULTITRACK)
    page.wait_for_function('window.importMs > 0')
    print(f"Import to paint {page.evaluate('importMs'):.1f} ms", opened.value.headers.get('server-timing'), flush=True)
    assert opened.value.headers['content-encoding'] == 'gzip'
    data = opened.value.json()
    counts = [sum(len(b['notes']) for m in t['measures'] for b in m['beats']) for t in data['tracks']]
    assert counts == [1272, 494, 3476, 3661, 961, 2379]
    tabs = page.locator('.track-name')
    expect(tabs).to_have_count(6)
    assert [tabs.nth(i).get_attribute('aria-label') for i in range(6)] == [t['name'] for t in data['tracks']]
    expect(page.locator('.score-sheet [aria-label="TAB"]')).to_have_count(0)
    assert tabs.all_inner_texts() == ['Vocals','Keyboard','Guitar: Yui','Guitar: Azusa','Bass: Mio','Drums: Ritsu']
    for w in [1024,1191,1431,1440]:
        page.set_viewport_size({'width':w,'height':700 if w==1024 else 900})
        check_area(page)
    transport_check(page)

    def jump(number):
        control = page.get_by_label('跳转到小节')
        control.fill(str(number))
        control.press('Enter')
        expect(page.locator('.score-cursor')).to_have_attribute('data-measure', str(number - 1))
        expect(page.locator('.score-cursor')).to_be_in_viewport()

    # Time actual button dispatch through the React commit and forced layout,
    # without Playwright's pointer-stability wait or roundtrip overhead.
    def switch_to(i):
        return tabs.nth(i).evaluate("""button=>new Promise(resolve=>requestAnimationFrame(()=>{
            const start=performance.now()
            button.click()
            queueMicrotask(()=>{
                const svg=document.querySelector('.score-sheet .score-svg')
                const width=svg.getBoundingClientRect().width
                const ms=performance.now()-start
                if(!width||!svg.ariaLabel.startsWith(button.ariaLabel+'，第 '))return resolve(-1)
                resolve(ms)
            })
        }))""")

    jump(7)
    timings = []
    for i in [1, 2, 3, 4, 5, 0, 4]:
        timings.append(round(switch_to(i), 2))
        expect(page.locator('.score-sheet .part b')).to_have_text(data['tracks'][i]['name'])
        page.wait_for_function("""() => Array.from(document.querySelectorAll('.score-sheet .score-beat'))
            .some(node=>!node.ariaLabel.includes('，休止'))""")
    print('Track switches (ms)', timings, flush=True)
    assert 0 < min(timings), timings
    page.keyboard.press('Home')
    expect(page.locator('.score-svg[data-system="0"]')).to_be_in_viewport()
    page.wait_for_function("document.querySelector('.canvas-scroller').scrollTop===0")
    mixer_check(page, capture)
    check_area(page)
    tabs.nth(5).click()
    page.set_viewport_size({'width':1024,'height':700})
    check_area(page)
    button(page,'鼓垫').click()
    expect(page.locator('.pad')).to_have_count(47)
    button(page,'鼓垫').click()
    page.set_viewport_size({'width':1440,'height':900})
    tabs.nth(4).click()
    jump(174)
    page.wait_for_function("""()=>{
        const el=document.querySelector('.score-pages')
        return el.dataset.windowEnd===el.dataset.systemCount && Number(el.dataset.windowStart)>0
    }""")
    jump(7)
    page.wait_for_function("""()=>document.querySelector('.score-sheet .score-beat[aria-label^="第 7 小节，"]')""")
    # Test the user-selected local file in muted Edge. Track animation movement,
    # frame gaps and changes to already mounted notation, independently of audio.
    page.locator('.play').click()
    page.wait_for_function("document.querySelector('.score-cursor').getAnimations().length>0")
    metrics = page.evaluate("""async () => {
        const sheet=document.querySelector('.score-pages'), cursor=sheet.querySelector('.score-cursor')
        const nodes=[...sheet.querySelectorAll('.score-svg')]
        const beats=new Set(), frames=[], xs=new Set()
        let mutations=0, peakLevel=0, replacements=0
        const observer=new MutationObserver(entries=>{mutations+=entries.length})
        for(const svg of nodes)observer.observe(svg,{attributes:true,childList:true,subtree:true,characterData:true})
        const start=performance.now()
        let previous=0
        do {
            const now=await new Promise(requestAnimationFrame)
            if(previous)frames.push(now-previous)
            previous=now
            beats.add(cursor.dataset.measure+'/'+cursor.dataset.cursorBeat)
            xs.add(Math.round(cursor.getBoundingClientRect().left))
            peakLevel=Math.max(peakLevel,window.peak())
            if(nodes.every(n=>!n.isConnected))replacements++
        }while(previous-start<2400)
        observer.disconnect()
        frames.sort((a,b)=>a-b)
        return {mounted:nodes.length,systems:+sheet.dataset.systemCount,beats:beats.size,frames:frames.length,
            positions:xs.size,p95:frames[Math.floor(.95*frames.length)],maxGap:frames.at(-1),
            mutations,replacements,peakLevel}
    }""")
    page.locator('.play').click()
    print('Playback', metrics, flush=True)
    assert 0 < metrics['mounted'] < metrics['systems']/2
    assert metrics['beats'] > 5 and metrics['positions'] > 20
    assert metrics['mutations'] == metrics['replacements'] == 0
    assert 0.001 < metrics['peakLevel'] < 1
    page.keyboard.press('Home')
    expect(page.locator('.score-svg[data-system="0"]')).to_be_in_viewport()
    page.wait_for_function("document.querySelector('.canvas-scroller').scrollTop===0")
    # Play across the last visible system and verify the new window follows
    # the playback clock, including a track switch while running.
    last = page.evaluate("""()=>{
        const frame=document.querySelector('.canvas-scroller').getBoundingClientRect()
        const rows=[...document.querySelectorAll('.score-svg')].filter(n=>n.getBoundingClientRect().bottom<=frame.bottom)
        return parseInt(rows.at(-1).ariaLabel.split('–').at(-1),10)
    }""")
    jump(last)
    before = page.locator('.canvas-scroller').evaluate('s=>s.scrollTop')
    page.locator('.play').click()
    page.wait_for_function("y=>document.querySelector('.canvas-scroller').scrollTop>y+50", arg=before, timeout=6000)
    expect(page.locator('.score-cursor')).to_be_in_viewport()
    tabs.nth(2).click()
    expect(page.locator('.statusbar')).to_contain_text('播放中')
    expect(page.locator('.score-cursor')).to_be_in_viewport()
    page.locator('.play').click()
    tabs.nth(4).click()
    page.keyboard.press('Home')
    page.wait_for_function("document.querySelector('.canvas-scroller').scrollTop===0")
    print('PASS  174 bars, all 6 tracks, notes, switching, scrolling and isolated playhead', flush=True)
    return max(timings),metrics['p95']


def audio_check(page):
    # Check the existing single-note probes independently, without capturing audio.
    values={}
    fixture = save_project(page)
    fixture['measures'] = [dict(number=1)]
    fixture['meta'].update(tempo=180, keySignature='CMajor')
    fixture['tracks'] = [fixture['tracks'][0]]
    track = fixture['tracks'][0]
    n = dict(midi=43, string=1, fret=0, velocity=96, type='normal', effect={
        'vibrato':True, 'bend':{'type':'bend','semitones':2},'slide':'inBelow'})
    track['measures'] = [dict(number=1, beats=[
        dict(id='b',duration={'value':1},isRest=False,notes=[n])])]
    for program in [33, 36, 25, 27, 29, 30, 0, 81, 9]:
        track.update(instrument=program,channel=9 if program==9 else 0,isPercussion=program==9)
        if program==9:
            track['tuning']=[]
            track['clef']='percussion'
            track['measures'][0]['beats'][0]['notes']=[
                dict(n,midi=key,fret=key,string=i+1,effect={}) for i,key in enumerate((36,38,46,49,51))]
        name='Probe '+str(program)
        track['name']=name
        page.locator('.files input').set_input_files({
            'name':'probe.json','mimeType':'application/json','buffer':json.dumps(fixture).encode()})
        expect(page.locator('.track-tabs')).to_contain_text(name)
        page.locator('.play').click()
        values[program]=page.wait_for_function('window.peak && peak() > .001 && peak()',timeout=3500).json_value()
        page.locator('.play').click()
        page.wait_for_function('peak() < .0001')
    print('PASS  nine Web Audio probes, detected levels by program (9 = kit)',values,flush=True)
    button(page,'节拍器').click()
    button(page,'预备拍').click()
    for name in ['节拍器','预备拍']:
        expect(button(page,name)).to_have_attribute('aria-pressed','true')
    button(page,'鼓垫').click()
    page.keyboard.press('Space')
    expect(page.locator('.counter')).to_be_visible()
    page.wait_for_function("document.querySelector('.counter') && peak()>.001")
    expect(page.locator('.instrument .sounding').first).to_be_visible()
    expect(page.locator('.statusbar')).to_contain_text('播放中')
    page.keyboard.press('Space')
    button(page,'预备拍').click()
    button(page,'节拍器').click()
    page.wait_for_function('peak()<.0001')
    page.keyboard.press('l')
    page.keyboard.press('Space')
    page.wait_for_function('peak()>.001')
    page.locator('.track-tab.active [aria-label^=静音]').click()
    page.wait_for_function('peak()<.0001')
    expect(page.locator('.statusbar')).to_contain_text('播放中')
    page.locator('.track-tab.active [aria-label^=静音]').click()
    page.wait_for_function('peak()>.001')
    page.keyboard.press('Space')
    expect(page.locator('.statusbar')).not_to_contain_text('播放中')
    print('PASS  count-in, click, live highlight and mute/unmute',flush=True)


def check(page, url):
    errors, responses = [], []
    page.on('pageerror', lambda error: errors.append(('JS',str(error))))
    page.on('console', lambda msg: errors.append(('console',msg.text)) if msg.type=='error' else None)
    page.on('response', lambda r: responses.append(r.status) if r.status<400 else errors.append((r.status,r.url)))
    page.set_default_timeout(15000)
    # Scope clipboard permissions to the test server's ephemeral origin.
    page.context.grant_permissions(['clipboard-read','clipboard-write'], origin=url)
    print('Browser',page.context.browser.version,url,flush=True)
    # Monitor the output node without recording, storing or replaying audio.
    page.add_init_script("""{
        const connect = AudioNode.prototype.connect
        AudioNode.prototype.connect = function (target, ...args) {
            if (target === this.context.destination) {
                const meter = this.context.createAnalyser()
                connect.call(this, meter)
                const samples = new Float32Array(meter.fftSize)
                window.peak = () => {
                    meter.getFloatTimeDomainData(samples)
                    return Math.max(...samples.map(Math.abs))
                }
            }
            return connect.call(this, target, ...args)
        }
    }""")

    def capture(name):
        page.mouse.move(1, 1)
        page.evaluate('()=>document.fonts.ready')
        page.screenshot(path=SHOTS/(name+'.png'), animations='disabled')

    def reset():
        assert not errors,errors
        page.goto(url + '/scores/edit')
        expect(page.get_by_label('曲名',exact=True)).to_be_visible()
        expect(page.locator('.score-svg').first).to_be_visible()

    reset()
    views_check(page,capture)
    instruments_check(page)
    reset()
    switch_ms,p95_ms=multitrack_check(page,capture)
    reset()
    audio_check(page)
    reset()
    from browser_editor import check_editor
    check_editor(page)
    reset()
    from browser_studios import check_studios
    check_studios(page,capture)
    assert not errors, errors
    print('PASS  JS exceptions=0, console errors=0, HTTP 4xx/5xx=0, responses:',len(responses),flush=True)
    # Report both budgets after functional coverage, even on a busy machine.
    assert switch_ms < 50 and p95_ms < 50, (switch_ms,p95_ms)
    print('PASS  track switch and playback frame budgets (<50 ms)', flush=True)


def check_invalid(page, url):
    """Exercise failures on a separate page. Only the four named HTTP 400s are expected."""
    failed, unexpected = [], []
    page.on('pageerror', lambda e: unexpected.append(str(e)))
    page.on('response', lambda r: failed.append((r.status,r.url)) if r.status>=400 else None)
    def console(msg):
        if msg.type == 'error' and not (msg.location['url'] in {u for _,u in failed}
                                       and 'Failed to load resource' in msg.text and '400' in msg.text):
            unexpected.append(msg.text)
    page.on('console',console)
    page.goto(url+'/scores/edit')
    title=page.get_by_label('曲名',exact=True)
    original=title.input_value()
    button(page,'简谱工坊').click()
    expect(page.locator('dialog .score-svg').first).to_be_visible()
    field=page.get_by_label('简谱输入')
    field.fill('')
    expect(page.locator('dialog .empty')).to_contain_text('请输入简谱')
    expect(button(page,'导出 .gp5')).to_be_disabled()
    for bad,hint in [('1=C | (1 3','第 1 小节'),('1=C | 1 {词','缺少右花括号')]:
        field.fill(bad)
        expect(page.get_by_role('alert')).to_contain_text(hint)
        expect(button(page,'在编辑器中打开')).to_be_disabled()
    page.keyboard.press('Escape')
    button(page,'导入 PDF').click()
    page.locator('.drop-zone input').set_input_files(
        dict(name='损坏.pdf',mimeType='application/pdf',buffer=b'not a PDF'))
    expect(page.get_by_role('alert')).to_contain_text('无法读取 PDF')
    page.keyboard.press('Escape')
    page.locator('.files input').set_input_files(
        dict(name='损坏.json',mimeType='application/json',buffer=b'not JSON'))
    expect(page.locator('.toast')).to_contain_text('第 1 行第 1 列')
    expect(title).to_have_value(original)
    expect(page.locator('.score-svg').first).to_be_visible()
    paths=['jianpu/to-score']*2+['pdf/analyze','score/open']
    assert failed == [(400,url+'/api/'+path) for path in paths],failed
    assert not unexpected,unexpected
    print('PASS  blank input, malformed chords/lyrics, PDF and JSON: four expected 400s, editor intact',flush=True)


def main():
    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    OUTPUT.mkdir(exist_ok=True)
    SHOTS.mkdir(parents=True,exist_ok=True)
    server = make_server('127.0.0.1', 0, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with tempfile.TemporaryDirectory(dir=RUNTIME,ignore_cleanup_errors=True) as tmp:
            os.environ.update(TMP=tmp,TEMP=tmp,TMPDIR=tmp)
            with sync_playwright() as driver:
                browser = driver.chromium.launch(executable_path=str(EDGE) if EDGE.is_file() else None,
                    headless=True, downloads_path=tmp, args=['--mute-audio','--disable-background-networking'])
                page = browser.new_page(locale='zh-CN', viewport={'width':1440,'height':900})
                try:
                    url=f'http://127.0.0.1:{server.server_port}'
                    check(page,url)
                    page=browser.new_page(locale='zh-CN',viewport={'width':1024,'height':700})
                    check_invalid(page,url)
                except Exception:
                    page.screenshot(path=OUTPUT/'failed.png')
                    raise
                finally:
                    browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


if __name__ == '__main__':
    main()
