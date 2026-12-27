"""Run from the repository root after the Vite build. Uses no physical microphone."""
import os,sys,threading,logging
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
Path('verification').mkdir(exist_ok=True)
from backend.server import app
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright
logging.getLogger('werkzeug').setLevel(logging.ERROR)
http=make_server('127.0.0.1',0,app,threaded=True)
threading.Thread(target=http.serve_forever,daemon=True).start()
base='http://127.0.0.1:'+str(http.server_port)
with app.test_client() as c:
    for edition in ['live','studio']:
        os.environ['BASSPRO_DEFAULT_EDITION']=edition
        assert c.get('/api/health').json['edition']==edition
        assert (b'Bass Pro Live' in c.get('/').data)==(edition=='live')
        for url in ['/live','/live/']:
            assert b'Bass Pro Live' in c.get(url).data
with sync_playwright() as p:
    b=p.chromium.launch(channel=os.getenv('PLAYWRIGHT_CHANNEL', 'msedge' if sys.platform=='win32' else None),headless=True,args=['--disable-gpu','--disable-background-networking'])
    for w,h in [(844,390),(1440,900)]:
        page=b.new_page(viewport=dict(width=w,height=h),is_mobile=w<900,has_touch=w<900)
        page.set_default_timeout(10000)
        errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.on('console',lambda e: errors.append(e.text) if e.type=='error' else None)
        page.goto(base+'/live')
        page.wait_for_selector('.score-beat')
        page.wait_for_timeout(400)
        def shot(tag):page.screenshot(path=f'verification/live{w}-{tag}.png')
        def click(name):page.get_by_text(name,exact=True).first.click()
        def stats():
            print(w,page.locator('.position').inner_text(),page.locator('.rate').inner_text(),page.locator('.status').inner_text(),page.locator('.canvas-scroller').evaluate('s=>s.scrollTop'),errors,flush=True)
        shot('home')
        click('DIY')
        page.get_by_role('switch',name='音乐待命').click()
        page.get_by_label('提前预读拍数',exact=True).press('ArrowRight')
        assert page.evaluate('JSON.parse(localStorage.getItem("basspro.live.v1")).leadBeats')==2.5
        click('恢复默认')
        shot('diy')
        page.get_by_title('关闭',exact=True).click()
        click('四声鼓棒')
        page.wait_for_selector('.lights .lit:nth-child(4)')
        stats()
        page.wait_for_selector('button[title="暂停"]')
        assert page.locator('.rate').inner_text()=='114%'
        click('加速 118%')
        page.wait_for_timeout(12200)
        stats()
        assert 112<=int(page.locator('.rate').inner_text().strip('%'))<=124
        assert page.locator('.canvas-scroller').evaluate('s=>s.scrollTop')>5
        shot('playing')
        page.locator('.canvas-scroller').dispatch_event('wheel')
        click('回到跟谱位置')
        click('减速 84%')
        page.wait_for_timeout(7200)
        stats()
        assert 78<=int(page.locator('.rate').inner_text().strip('%'))<=90
        page.get_by_title('停止',exact=True).click()
        click('前奏起播')
        page.wait_for_selector('button[title="暂停"]')
        page.get_by_title('停止',exact=True).click()
        page.locator('nav button').nth(3).click()
        page.wait_for_timeout(600)
        assert page.locator('.score-cursor').get_attribute('data-measure')=='12'
        page.locator('.score-beat[aria-label^="第 13 小节，第 3 拍"]').click()
        page.wait_for_selector('.score-cursor[data-cursor-beat="2"]')
        page.get_by_title('高对比白谱').click()
        for view in ['staff_tab','staff','all','jianpu','tab']:
            page.locator('select[aria-label="谱面视图"]').select_option(view)
            page.wait_for_selector('.score-beat')
        page.get_by_title('伴奏发声').click()
        page.get_by_title('播放',exact=True).click()
        page.wait_for_timeout(450)
        page.get_by_title('仅节拍提示').click()
        page.get_by_title('伴奏混音').click()
        page.wait_for_timeout(400)
        stats()
        assert not errors,errors
        page.close()
    page=b.new_page()
    page.set_default_timeout(6500)
    errors=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.on('console',lambda e:errors.append(e.text) if e.type=='error' else None)
    page.route('https://basspro.local/**',lambda r:r.fulfill(response=page.request.get(base+r.request.url.split('basspro.local')[1])))
    page.goto('https://basspro.local/live')
    page.wait_for_selector('.score-beat')
    with app.test_client() as client:
        demo=client.get('/api/demo').json
        files=[]
        for ext in ['mid','gp3','gp4','gp5','musicxml','json']:
            r=client.post('/api/score/export',json={'format':ext,'score':demo})
            assert r.status_code==200
            files.append(dict(name='test.'+ext,mimeType='application/octet-stream',buffer=r.data))
        page.locator('input[type=file]').set_input_files(files)
        page.wait_for_function("document.querySelector('.song').innerText.includes('07')")
        print(page.locator('.song').inner_text(),page.locator('.toast').all_inner_texts(),flush=True)
        assert '07' in page.locator('.song').inner_text()
        for i in range(5):
            page.get_by_title('下一首').click()
            page.wait_for_timeout(100)
            assert page.locator('.score-beat').count()>0
    page.goto(base+'/live')
    page.evaluate("""()=>{
      navigator.mediaDevices.getUserMedia=async ()=>{
        const ctx=new AudioContext(),out=ctx.createMediaStreamDestination()
        window.synthTest=ctx
        for(let i=0;i<4;i++){
          const src=ctx.createBufferSource()
          src.buffer=ctx.createBuffer(1,Math.floor(ctx.sampleRate*.02),ctx.sampleRate)
          const data=src.buffer.getChannelData(0)
          for(let j=0;j<data.length;j++) data[j]=Math.sin(j*2*Math.PI*2700/ctx.sampleRate)*Math.exp(-6*j/data.length)
          src.connect(out)
          src.start(ctx.currentTime+.4+i*60/128)
        }
        return out.stream
      }
    }""")
    page.get_by_text('开启监听',exact=True).click()
    for i in range(12):
        page.wait_for_timeout(250)
        print(page.locator('.lights').first.get_attribute('aria-label'),page.locator('.speed').inner_text(),flush=True)
    assert page.locator('button[title="暂停"]').count()
    assert not errors,errors
    b.close()
http.shutdown()

