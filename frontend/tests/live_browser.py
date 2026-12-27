"""Run from the repository root after the Vite build. Uses no physical microphone."""
import os,sys,subprocess,atexit,time,logging,io,math,wave,array,json
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
Path('verification').mkdir(exist_ok=True)
from backend.server import app
from urllib.request import urlopen
from playwright.sync_api import sync_playwright
logging.getLogger('werkzeug').setLevel(logging.ERROR)
base='http://127.0.0.1:5181'
def live_ready():
    try:
        with urlopen(base+'/api/health',timeout=1) as r:
            return json.load(r).get('edition')=='live'
    except OSError:
        return False
if not live_ready():
    server=subprocess.Popen([sys.executable,'run_live.py','--no-open','--port','5181'],
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    def stop_server():
        if server.poll() is None:
            server.terminate()
            server.wait(timeout=10)
    atexit.register(stop_server)
    for _ in range(100):
        if live_ready():break
        time.sleep(.15)
    assert live_ready(),'Live did not start on port 5181'
print('Testing Live on',base,flush=True)
def recording():
    out=io.BytesIO()
    with wave.open(out,'wb') as wav:
        wav.setparams((1,2,16000,0,'NONE',''))
        samples=array.array('h',(int(15000*math.sin(i*2*math.pi*220/16000)*math.exp(-(i%8000)/3000))
                                 if i>8000 else 0 for i in range(16000*45)))
        wav.writeframes(samples.tobytes())
    return dict(name='pulse.wav',mimeType='audio/wav',buffer=out.getvalue())
wav=recording()
def check_width():
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    assert page.locator('main,aside,header,.startup,.dock').evaluate_all(
        'els=>els.every(e=>e.scrollWidth<=e.clientWidth+1)'),page.evaluate(
        "Array.from(document.querySelectorAll('main,aside,header,.startup,.dock')).map(e=>[e.className,e.clientWidth,e.scrollWidth])")
def import_audio():
    page.get_by_label('选择原唱文件').set_input_files(wav)
    page.wait_for_selector('aside .alignment')
    page.get_by_text('原唱分析完成',exact=False).first.wait_for()
    assert page.locator('.wave canvas').evaluate("c=>c.getContext('2d').getImageData(0,0,1200,100).data.some(x=>x)")
    check_width()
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
        def shot(tag):
            check_width()
            page.screenshot(path=f'verification/live{w}-{tag}.png')
        def click(name):page.get_by_text(name,exact=True).first.click()
        def stats():
            print(w,page.locator('.position').inner_text(),page.locator('.rate').inner_text(),page.locator('.status').inner_text(),page.locator('.canvas-scroller').evaluate('s=>s.scrollTop'),errors,flush=True)
        assert '① 打开乐谱' in page.locator('.guide').inner_text()
        for label in ['打开乐谱','导入音频','对齐 / 翻唱','开启监听','DIY']:
            assert page.get_by_role('button',name=label,exact=True).is_visible(),label
        assert '硬件回声消除' in page.locator('.guide').inner_text()
        assert '选择启动方式' in page.locator('.guide').inner_text()
        assert page.locator('footer').get_by_role('button',name='导入原唱音频').is_visible()
        assert '第 1 步' in page.locator('.diagnosis').inner_text()
        assert '置信度' not in page.locator('body').inner_text()
        assert page.locator('.modes [aria-pressed=true]').inner_text()=='鼓棒 + 音乐'
        shot('home')
        for mode in ['手动点播放','听歌自动开跑','等鼓棒开跑','鼓棒 + 音乐']:
            click(mode)
            assert page.locator('.modes [aria-pressed=true]').inner_text()==mode
        page.get_by_title('关闭首次引导').click()
        page.reload()
        page.wait_for_selector('.score-beat')
        assert not page.locator('.guide').count()
        def shot_live(tag):
            check_width()
            page.screenshot(path=f'verification/live_{tag}_{w}.png')
        def close():
            page.get_by_title('关闭',exact=True).click()
        def open_gp():
            with page.expect_file_chooser() as dialog:
                page.locator('.startup .line > button').first.click()
            gp=Path(os.getenv('LIVE_TEST_GP5','verification/西湖.gp5'))
            if gp.is_file():
                dialog.value.set_files(gp.resolve())
            else:
                with app.test_client() as client:
                    r=client.post('/api/score/export',json={'format':'gp5','score':client.get('/api/demo').json})
                    assert r.status_code==200
                    dialog.value.set_files(dict(name='qa.gp5',mimeType='application/octet-stream',buffer=r.data))
            page.wait_for_function("document.querySelector('.song').innerText.includes('02')")
            page.wait_for_selector('.score-beat')
        open_gp()
        print(w,page.locator('.song').inner_text(),flush=True)
        with page.expect_file_chooser() as dialog:
            page.locator('.startup .audio-btn').click()
        with page.expect_response('**/api/audio/upload') as upload:
            dialog.value.set_files(wav)
        info=upload.value.json()
        r=page.request.get(base+info['audioUrl'],headers={'Range':'bytes=5-68'})
        assert r.status==206 and r.body()==wav['buffer'][5:69]
        page.get_by_text('原唱分析完成',exact=False).first.wait_for()
        close()
        page.locator('.align-btn').click()
        page.locator('aside').get_by_role('button',name='自动对齐').click()
        page.wait_for_selector('.estimate')
        slider=page.get_by_label('整体起始偏移')
        assert (slider.get_attribute('min'),slider.get_attribute('max'))==('-5000','5000')
        print(w,page.locator('.estimate').inner_text(),flush=True)
        page.locator('aside').get_by_role('button',name='应用').click()
        click('归零')
        click('-100ms')
        click('-10ms')
        assert page.get_by_label('偏移毫秒').input_value()=='-110'
        click('静音原唱')
        assert page.locator('audio').evaluate('e=>e.muted')
        click('静音原唱')
        click('原唱已开启')
        click('原唱已关闭')
        page.get_by_label('原唱音量').press('ArrowLeft')
        assert page.get_by_label('原唱音量').input_value()=='99'
        click('试听 4 秒')
        page.wait_for_function("document.querySelector('audio').currentTime>.25")
        click('此刻对齐到当前小节')
        page.wait_for_selector('.point')
        page.locator('aside').get_by_role('button',name='暂停',exact=True).click()
        page.locator('.point button').first.click()
        click('删除打点')
        assert not page.locator('.point').count()
        click('此刻对齐到当前小节')
        click('+10ms')
        offset=page.get_by_label('偏移毫秒').input_value()
        point=page.locator('.point').inner_text()
        page.locator('aside').evaluate("e=>e.scrollTop=0")
        shot_live('align')
        click('翻唱适配')
        shift=page.get_by_label('移调半音',exact=True)
        for key,value in [('Home','-12'),('End','12')]:
            shift.press(key)
            assert shift.input_value()==value
        click('降半音 (-1)')
        for name in ['忠实原谱','自由改编','乐队翻唱']:click(name)
        click('按当前歌曲保存专属对齐与翻唱配置')
        page.get_by_text('已保存，下次',exact=False).wait_for()
        page.locator('aside').evaluate("e=>e.scrollTop=0")
        shot_live('cover')
        close()
        page.reload()
        page.wait_for_selector('.score-beat')
        page.locator('.align-btn').click()
        assert page.get_by_label('移调半音',exact=True).input_value()=='0'
        close()
        open_gp()
        page.get_by_text('已恢复本曲配置',exact=False).wait_for()
        import_audio()
        assert page.get_by_label('偏移毫秒').input_value()==offset
        assert page.locator('.point').inner_text()==point
        click('翻唱适配')
        assert page.get_by_label('移调半音',exact=True).input_value()=='-1'
        assert page.get_by_role('button',name='乐队翻唱').get_attribute('aria-pressed')=='true'
        close()
        page.evaluate("()=>{navigator.mediaDevices.getUserMedia=async()=>{window.testInput=new AudioContext();return testInput.createMediaStreamDestination().stream}}")
        page.locator('header .listen').click()
        page.get_by_title('伴奏发声').click()
        page.wait_for_selector('.feedback')
        page.locator('header .listen').click()
        page.get_by_title('播放',exact=True).click()
        page.wait_for_timeout(500)
        assert not page.locator('.toast').count()
        for mode in ['仅节拍提示','静音跟谱','伴奏发声','静音跟谱']:
            page.get_by_title(mode,exact=True).click()
            assert page.get_by_title(mode,exact=True).get_attribute('aria-pressed')=='true'
        page.get_by_title('停止',exact=True).click()
        page.reload()
        page.wait_for_selector('.score-beat')
        print(w,'GP5, 206, sync, transpose, persistence and monitoring passed',flush=True)
        import_audio()
        page.locator('aside').get_by_role('button',name='自动对齐').click()
        page.locator('aside').get_by_role('button',name='应用').click()
        click('归零')
        click('扩大搜索至 ±10 秒')
        assert page.get_by_label('偏移毫秒').input_value()=='0'
        click('-200ms')
        click('+50ms')
        assert page.get_by_label('偏移毫秒').input_value()=='-150'
        click('试听 4 秒')
        page.wait_for_function("document.querySelector('audio').currentTime>.15")
        page.locator('aside').get_by_role('button',name='暂停',exact=True).click()
        click('仅听节拍对照')
        assert page.locator('audio').evaluate('e=>e.muted')
        click('仅听节拍对照')
        page.get_by_label('原唱进度').evaluate("""e=>{
          Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(e,'3.25')
          e.dispatchEvent(new Event('input',{bubbles:true}))
        }""")
        page.get_by_label('目标小节').fill('2')
        page.get_by_label('目标拍').select_option(index=1)
        assert page.get_by_label('目标拍').input_value()=='1',page.locator('aside').inner_text()
        click('把当前音频时刻对齐到第 2 小节第 2 拍')
        page.wait_for_selector('.point')
        assert '3.250 秒' in page.locator('.point').inner_text()
        for source in ['audio','score','hybrid']:
            page.get_by_label('跟谱参考').select_option(source)
        page.locator('aside').evaluate("e=>e.scrollTop=0")
        shot('alignment')
        page.locator('.point').scroll_into_view_if_needed()
        shot('points')
        page.get_by_title('关闭',exact=True).click()
        page.get_by_title('歌单 / 音频').click()
        with page.expect_download() as save:
            click('保存项目 JSON')
        saved=save.value.path().read_bytes()
        bt=json.loads(saved)['backingTrack']
        assert bt['framePadding']==-6615 and bt['syncPoints'][0]['frameOffset']==143325,bt
        assert bt['syncPoints'][0]['position']==.25 and not bt.get('audioUrl')
        click('移除原唱')
        page.get_by_title('关闭',exact=True).click()
        page.get_by_label('选择曲谱文件').set_input_files(dict(name='live.json',mimeType='application/json',buffer=saved))
        page.wait_for_function("document.querySelector('.song').innerText.includes('02')||document.querySelector('.toast')")
        assert not page.locator('.toast').count(),page.locator('.toast').all_inner_texts()
        import_audio()
        page.wait_for_selector('.point')
        assert page.get_by_label('偏移毫秒').input_value()=='-150'
        page.get_by_title('关闭',exact=True).click()
        page.get_by_title('上一首').click()
        click('DIY')
        for profile in ['original','rhythm','cover']:
            page.get_by_label('跟谱方式').select_option(profile)
            assert page.evaluate('JSON.parse(localStorage.getItem("basspro.live.v2")).matchProfile')==profile
        page.get_by_label('移调方式').select_option('auto')
        assert page.evaluate('JSON.parse(localStorage.getItem("basspro.live.v2")).transposeMode')=='auto'
        shot('diy')
        shot_live('diy')
        page.get_by_role('switch',name='音乐待命').click()
        page.get_by_label('提前预读拍数',exact=True).press('ArrowRight')
        assert page.evaluate('JSON.parse(localStorage.getItem("basspro.live.v2")).leadBeats')==2.5
        click('恢复默认')
        page.get_by_title('关闭',exact=True).click()
        click('无乐器？点这里模拟试玩')
        click('四声鼓棒')
        page.wait_for_selector('.lights .lit:nth-child(4)')
        shot_live('sticks')
        stats()
        page.wait_for_selector('button[title="暂停"]')
        assert page.locator('.rate').inner_text()=='114%'
        click('加速 118%')
        page.wait_for_timeout(12200)
        stats()
        assert 112<=int(page.locator('.rate').inner_text().strip('%'))<=124
        assert page.locator('.canvas-scroller').evaluate('s=>s.scrollTop')>5
        click('无乐器？点这里模拟试玩')
        shot('playing')
        shot_live('stage')
        page.locator('.canvas-scroller').dispatch_event('wheel')
        click('回到跟谱位置')
        click('无乐器？点这里模拟试玩')
        click('减速 84%')
        page.wait_for_timeout(7200)
        stats()
        assert 78<=int(page.locator('.rate').inner_text().strip('%'))<=90
        page.get_by_title('停止',exact=True).click()
        click('前奏起播')
        page.wait_for_selector('button[title="暂停"]')
        page.get_by_title('停止',exact=True).click()
        click('无乐器？点这里模拟试玩')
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
        page.get_by_label('选择曲谱文件').set_input_files(files)
        page.wait_for_function("document.querySelector('.song').innerText.includes('07')")
        print(page.locator('.song').inner_text(),page.locator('.toast').all_inner_texts(),flush=True)
        assert '07' in page.locator('.song').inner_text()
        for i in range(5):
            page.get_by_title('下一首').click()
            page.wait_for_timeout(100)
            assert page.locator('.score-beat').count()>0
    import_audio()
    assert page.locator('audio').evaluate("e=>e.src.startsWith('blob:')")
    page.get_by_role('button',name='试听 4 秒').click()
    page.wait_for_function("document.querySelector('audio').currentTime>.2")
    page.get_by_role('button',name='翻唱适配').click()
    assert page.locator('audio').evaluate('e=>e.paused')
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
    page.locator('header .listen').click()
    for i in range(12):
        page.wait_for_timeout(250)
        print(page.locator('.lights').first.get_attribute('aria-label'),page.locator('.speed').inner_text(),flush=True)
    assert page.locator('button[title="暂停"]').count()
    assert '114%' in page.locator('.rate').inner_text() or 108<=int(page.locator('.rate').inner_text().strip('%'))<=120
    page.reload()
    page.evaluate("""()=>{navigator.mediaDevices.getUserMedia=async()=>{
      const ctx=new AudioContext(),out=ctx.createMediaStreamDestination(),osc=ctx.createOscillator()
      window.testMic=ctx
      osc.frequency.value=220
      osc.connect(out)
      osc.start(ctx.currentTime+1.2)
      return out.stream
    }}""")
    page.locator('header .listen').click()
    page.locator('.diagnosis').filter(has_text='几乎没听到声音').wait_for()
    page.wait_for_selector('button[title="暂停"]')
    assert not errors,errors
    print('Online, offline, simulated sticks and music passed',flush=True)
    b.close()
