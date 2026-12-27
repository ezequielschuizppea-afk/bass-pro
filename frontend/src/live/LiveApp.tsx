import {memo,useEffect,useMemo,useRef,useState} from 'react'
import {Activity,AudioLines,ChevronDown,ChevronLeft,ChevronRight,Drum,FolderOpen,Guitar,Headphones,
  Layers,ListMusic,Maximize,Mic,Minimize,Minus,Moon,Music2,Pause,Play,Plus,Radio,Rewind,SlidersHorizontal,
  Sun,MonitorCheck,Trash2,Volume2,VolumeX,X,Square,Settings2,Timer,ChevronsRight,ChevronsLeft} from 'lucide-react'
import ScoreCanvas from '../components/ScoreCanvas'
import type {Score,ViewMode,Track,BackingTrack} from '../types/score'
import {clamp} from '../utils/music'
import {api} from '../services/api'
import {exportJsonOffline} from '../services/offline'
import {Session,type Simulation} from './audio/session'
import {importScore} from './importScore'
import {key,readSettings,type Settings,type Sound} from './settings'
import {practice} from './practice'
import {useStage} from './stage'
import {LiveDiyModal,sounds} from './LiveDiyModal'
import {LiveAudioAlignDrawer,audioSummary} from './LiveAudioAlignDrawer'
import {songOptions,rememberSong,settingsForSong,restoreAudio,savedSong} from './songSettings'
import {mergeSettings} from './settings'
import {analyzeRecording} from './audio/recording'
import {diagnosis,modes,transposeHint} from './diagnosis'

const Sheet=memo(ScoreCanvas)
const views:Record<string,string>={tab:'纯 TAB',staff_tab:'五线谱 + TAB',staff:'五线谱',jianpu:'简谱',all:'对照'}
const demos:Record<Simulation,string>={sticks:'四声鼓棒',intro:'前奏起播',fast:'加速 118%',slow:'减速 84%'}
const number=(i:number)=>String(i).padStart(2,'0')
const percent=(n:number)=>Math.round(n*100)+'%'
const time=(n:number)=>number(Math.floor(n/60))+':'+number(Math.floor(n%60))
const trackIcon=(t:Track)=>t.isPercussion?<Drum/>:t.instrument>=24&&t.instrument<40?<Guitar/>:<Music2/>
type Panel='歌单 / 音频'|'对齐 / 翻唱'|'现场 DIY'|'伴奏混音'|'监听面板'
const guideKey='basspro.live.guide.v2'

function Mixer({session,update}:{session:Session,update:()=>void}){
  const [programs,setPrograms]=useState<{program:number,name:string}[]>([])
  useEffect(()=>{api.presets().then(p=>setPrograms(p.gmInstruments)).catch(()=>{})},[])
  const score=session.mix,bt=score.backingTrack
  return <div className="mixer">
    <p>戴耳机可避免伴奏回灌。音轨选择与谱面显示独立。</p>
    {[...score.tracks,...bt?[bt]:[]].map((t,i)=>{
      function patch(p:Partial<Track>){
        session.updateMix(i===score.tracks.length?{...score,backingTrack:{...bt!,...p}}:
          {...score,tracks:score.tracks.map((a,j)=>i===j?{...a,...p}:a)})
        update()
      }
      return <section key={i}><h3>{'instrument' in t?trackIcon(t):<Headphones/>}{t.name}</h3>
        <div className="line">
          <button aria-pressed={t.muted} onClick={()=>patch({muted:!t.muted})}>静音</button>
          <button aria-pressed={t.solo} onClick={()=>patch({solo:!t.solo})}>独奏</button>
          <input aria-label={t.name+'音量'} type="range" min="0" max="127" value={t.volume} onChange={e=>patch({volume:+e.target.value})}/>
        </div>
        {'instrument' in t&&!t.isPercussion&&<select aria-label={t.name+'音色'} value={t.instrument} onChange={e=>patch({instrument:+e.target.value})}>
          {programs.map(p=><option key={p.program} value={p.program}>{p.name}</option>)}</select>}
        {'enabled' in t&&<button aria-pressed={t.enabled} onClick={()=>{session.updateMix({...score,backingTrack:{...t,enabled:!t.enabled}});update()}}>原曲音轨</button>}
      </section>
    })}
  </div>
}

function Meter({session:a}:{session:Session}){
  const threshold=clamp((a.noise+a.settings.musicThresholdDb+90)/90,0,1)
  return <span className="level"><i style={{width:percent(clamp((a.db+90)/90,0,1))}}/><b style={{left:percent(threshold)}}/></span>
}
function Lights({session:a}:{session:Session}){
  return <span className="lights" aria-label={'鼓棒识别 '+a.sticks.count+'/'+a.settings.stickCount}>
    {Array.from({length:a.settings.stickCount},(_,i)=><i key={i} className={i<a.sticks.count?'lit':''}/>)}</span>
}

export default function LiveApp(){
  const [guide,showGuide]=useState(()=>{try{return !localStorage.getItem(guideKey)}catch{return true}})
  const [list,setList]=useState(()=>[practice()])
  const [index,setIndex]=useState(0)
  const [track,setTrack]=useState(0)
  const [expanded,expand]=useState(false)
  const carryMic=useRef(false)
  const [view,setView]=useState<ViewMode>('tab')
  const [preferences,set]=useState(readSettings)
  const [panel,open]=useState<Panel>()
  const [busy,loading]=useState(false)
  const [error,warn]=useState('')
  const picker=useRef<HTMLInputElement>(null)
  const audioPicker=useRef<HTMLInputElement>(null)
  const score=list[index]
  const a=useMemo(()=>new Session(score,settingsForSong(score,preferences)),[score])
  const s=a.settings
  const restored=useMemo(()=>savedSong(score),[score])
  const {tr}=a
  const [,refresh]=useState(0)
  const bt=a.mix.backingTrack,hasAudio=!!bt?.audioUrl&&!bt.missing
  const redraw=()=>refresh(x=>x+1)
  useEffect(()=>analyzeRecording(a,redraw),[a,bt?.audioUrl])
  function patchBacking(backingTrack?:BackingTrack){
    a.updateMix({...a.mix,backingTrack})
    redraw()
  }
  async function upload(file:File){
    loading(true)
    try{
      const uploaded=await api.uploadAudio(file)
      const previous=bt&&(bt.originalName||bt.name)===file.name&&(!bt.size||bt.size===file.size)?bt:undefined
      const linked={...uploaded,enabled:true,muted:previous?.muted??false,solo:false,pan:64,
        volume:previous?.volume??100,sampleRate:previous?.sampleRate||44100,framePadding:previous?.framePadding??0,
        syncPoints:previous?.syncPoints??[],useSyncPoints:previous?.useSyncPoints??true}
      patchBacking(previous?linked:restoreAudio(score,linked))
      open('对齐 / 翻唱')
    }catch(e){warn('导入原唱失败 · '+(e as Error).message)}
    finally{loading(false)}
  }
  async function save(){
    try{
      const project={...a.mix,backingTrack:bt?{...bt,audioUrl:undefined,missing:true,hasAudio:false}:undefined}
      const url=URL.createObjectURL(exportJsonOffline(project))
      const link=document.createElement('a')
      link.href=url;link.download=(score.meta.title||'Bass Pro Live')+'.json';link.click()
      setTimeout(()=>URL.revokeObjectURL(url),30000)
    }catch(e){warn('保存失败 · '+(e as Error).message)}
  }
  const stage=useStage(s.keepAwake)
  useEffect(()=>{
    a.start()
    if(carryMic.current)void a.listen()
    let ticking=false
    const timer=setInterval(()=>{
      const active=a.tr.playing||a.opening||a.mic||!!a.simulation||!!a.message||!!a.pending
      if(active||ticking)refresh(x=>x+1)
      ticking=active
    },60)
    return ()=>{carryMic.current=a.mic;clearInterval(timer);a.dispose()}
  },[a])
  const change=(patch:Partial<Settings>)=>{
    const next=mergeSettings(a.settings,patch)
    a.apply(next)
    rememberSong(score,next)
    // A song-specific override must never become the default for the next title.
    const global=mergeSettings(preferences,patch)
    if(panel==='对齐 / 翻唱')Object.assign(global,songOptions(preferences),{matchProfile:preferences.matchProfile})
    set(global)
    try{localStorage.setItem(key,JSON.stringify(global))}catch{warn('浏览器未允许保存偏好')}
  }
  const play=()=>{tr.playing?a.pause():a.play();refresh(x=>x+1)}
  const reset=()=>{a.pause();a.seek(0);refresh(x=>x+1)}
  useEffect(()=>{
    function keyboard(e:KeyboardEvent){
      if(e.key==='Escape')open(undefined)
      if(panel||e.target instanceof HTMLInputElement||e.target instanceof HTMLSelectElement)return
      if(e.code==='Space'){e.preventDefault();if(!e.repeat)play()}
      if(e.key==='ArrowRight'||e.key==='ArrowLeft'){
        e.preventDefault()
        seek({measure:clamp(a.current.measure+(e.key==='ArrowRight'?1:-1),0,score.measures.length-1),beat:0})
      }
    }
    window.addEventListener('keydown',keyboard)
    return ()=>window.removeEventListener('keydown',keyboard)
  },[a,panel])
  function choose(i:number){
    if(i===index){reset();tr.select(0)}
    setIndex(i);setTrack(0);open(undefined)
  }
  async function add(files:File[]){
    if(!files.length)return
    loading(true)
    const added:Score[]=[],failed:string[]=[]
    for(const file of files){
      try{added.push(await importScore(file))}
      catch(e){failed.push(file.name+' · '+(e as Error).message)}
    }
    if(added.length){setList([...list,...added]);choose(list.length)}
    if(failed.length)warn(failed.join(' / '))
    loading(false)
  }
  function remove(i:number){
    if(list.length===1)return
    const url=list[i].backingTrack?.audioUrl
    if(url?.startsWith('blob:'))URL.revokeObjectURL(url)
    setList(list.filter((_,j)=>i!==j))
    if(i<index||index===list.length-1)setIndex(index-1)
    if(i===index)setTrack(0)
  }
  const sections=useMemo(()=>score.measures.flatMap((m,i)=>m.marker?.title||!i?
    [{label:m.marker?.title||'开始',i}]:[]),[score])
  const {measure,beat,nominalBpm}=a.current
  const recognized=a.follower.estimated
  const selected=tr.cursor.head
  const selection=useMemo(()=>({measure:selected.measure,beat:selected.beat,string:
    score.tracks[track].measures[selected.measure].beats[selected.beat]?.notes[0]?.string??1}),[selected,score,track])
  const seek=useMemo(()=>({measure,beat}:{measure:number,beat:number})=>{
    a.seek(measure,beat)
    refresh(x=>x+1)
  },[a])
  const input=a.mic||a.simulation
  const mic=()=>a.mic||a.opening?a.stopMic():void a.listen()
  const rate=(r:number)=>{
    tr.setLiveRate(input&&s.followEnabled?clamp(r,s.minRate,s.maxRate):r)
    refresh(x=>x+1)
  }
  const active=sections.filter(x=>x.i<=measure).length-1
  const estimate=a.sticks.bpm&&!tr.playing?Math.round(a.sticks.bpm)+' BPM':recognized?percent(a.follower.confidence):input?Math.round(a.db)+' dB':''
  const bpm=Math.round(nominalBpm*tr.rate)
  const pulse=performance.now()/1000-tr.pulse
  function simulate(k:Simulation){
    if(a.simulation===k){a.cancel();return}
    if(k==='intro')change({musicEnabled:true})
    else if(k==='sticks')change({stickEnabled:true})
    else change({followEnabled:true})
    a.simulate(k)
  }
  const simulations=<div className="line simulations">
    {(Object.keys(demos) as Simulation[]).map((k,i)=>{
      const Icon=[Drum,Music2,ChevronsRight,ChevronsLeft][i]
      return <button key={k} aria-pressed={a.simulation===k} onClick={()=>simulate(k)}><Icon/>
        {k==='sticks'?['','一','二','三','四','五','六','七','八'][s.stickCount]+'声鼓棒':demos[k]}</button>
    })}
  </div>
  const rehearsal=<details className="trial"><summary><Radio/>无乐器？点这里模拟试玩</summary>
    <div>{simulations}<p>模拟会关闭监听并开启对应功能。再点同一项结束模拟。</p></div></details>
  const importAudio=<button className="audio-btn" title={hasAudio?'更换原唱音频':'导入原唱音频'} disabled={busy} onClick={()=>audioPicker.current?.click()}><AudioLines/>{hasAudio?'替换原唱':'导入原唱音频'}</button>
  const importSheet=<button disabled={busy} onClick={()=>picker.current?.click()}><FolderOpen/>{busy?'处理中…':'打开乐谱'}</button>
  return <main className={['live',s.light&&'light',tr.playing&&'running',expanded&&'expanded',
    stage.full&&'fullscreen'].filter(Boolean).join(' ')}>
    <header>
      <div className="brand"><AudioLines/>Bass Pro <b>LIVE</b></div>
      <button className="list" title="歌单 / 音频" onClick={()=>open('歌单 / 音频')}><ListMusic/><span>歌单 / 音频</span></button>
      <button title="上一首" disabled={busy||index===0} onClick={()=>choose(index-1)}><ChevronLeft/></button>
      <button className="song" onClick={()=>open('歌单 / 音频')}><strong>{score.meta.title||'未命名曲谱'}</strong>
        <small>{score.meta.artist||'现场演出'} · {number(index+1)} / {number(list.length)}</small></button>
      <button title="下一首" disabled={busy||index===list.length-1} onClick={()=>choose(index+1)}><ChevronRight/></button>
      <div className="space"/>
      <div className="live-tempo"><span>现场 <b>{bpm}</b> / 原谱 {nominalBpm} BPM</span>
        <small>{percent(tr.rate)} · {a.pending!==undefined?'等待正拍':a.simulation?'排练模拟':!input?'监听关闭':
          tr.playing?s.followEnabled?'自动控速':'手动控速':[s.stickEnabled&&'鼓棒',s.musicEnabled&&'音乐'].filter(Boolean).join(' / ')+(s.stickEnabled||s.musicEnabled?'待命':'手动起播')}</small>
      </div>
      <button className="fold" title="声部与段落" aria-pressed={expanded} onClick={()=>expand(!expanded)}><Layers/></button>
      <button className="listen" title={a.mic?'关闭麦克风':'开启麦克风'} aria-pressed={a.mic} onClick={mic}><Mic/>{a.mic?'关闭监听':a.opening?'连接中':'开启监听'}</button>
      <button title="监听面板" className="status" onClick={()=>open('监听面板')}>
        <span><Meter session={a}/><Lights session={a}/></span>
        <small>{a.simulation?'模拟中':recognized?'现场匹配':a.mic?'输入音量':'监听面板'}<b>{estimate}</b></small>
      </button>
      <button className="diy-btn" title="现场 DIY" onClick={()=>open('现场 DIY')}><SlidersHorizontal/>DIY</button>
      <button title={s.light?'舞台深色':'高对比白谱'} onClick={()=>change({light:!s.light})}>{s.light?<Moon/>:<Sun/>}</button>
      <button className="awake" title={stage.locked?'屏幕常亮已开启':s.keepAwake?'常亮未获授权':'开启屏幕常亮'} aria-pressed={stage.locked} onClick={()=>change({keepAwake:!s.keepAwake})}><MonitorCheck/></button>
      <button title={stage.full?'退出全屏':'横屏全屏'} onClick={()=>stage.toggle().catch(()=>warn('当前设备不支持全屏'))}>{stage.full?<Minimize/>:<Maximize/>}</button>
    </header>
    {guide&&!tr.playing&&<section className="guide">
      <div><strong>① 打开乐谱（可选导入原唱并对齐） → ② 选择启动方式 → ③ 开启监听，用麦克风跟谱</strong>
        <p>用同一台电脑外放可能被硬件回声消除抹掉，建议手机外放或戴耳机校准。</p></div>
      <button title="关闭首次引导" onClick={()=>{showGuide(false);try{localStorage.setItem(guideKey,'1')}catch{warn('浏览器未允许保存偏好')}}}><X/></button>
    </section>}
    <section className="startup">
      <div className="line">
        {importSheet}<button className="audio-btn" title={hasAudio?'更换原唱音频':'导入原唱音频'} disabled={busy} onClick={()=>audioPicker.current?.click()}><AudioLines/>导入音频</button>
        <button className="align-btn" title="音频对齐 / 翻唱" onClick={()=>open('对齐 / 翻唱')}>对齐 / 翻唱</button>
        <div className="space"/><span className="start-label">启动方式</span>
        <div className="modes" role="group" aria-label="启动方式">
          {modes.map(({label,musicEnabled,stickEnabled})=><button key={label}
            aria-pressed={musicEnabled===s.musicEnabled&&stickEnabled===s.stickEnabled}
            onClick={()=>change({musicEnabled,stickEnabled,...(musicEnabled||stickEnabled?{followEnabled:true}:{})})}>{label}</button>)}
        </div>

      </div>
      <div className="diagnosis" role="status"><Activity/>{a.simulation&&<b>模拟中 · 麦克风已关</b>}
        <span>{hasAudio&&!input&&!tr.playing?audioSummary(bt):!hasAudio&&restored&&!input&&!tr.playing?
          '已恢复本曲配置'+(restored.audio?' · 请重新导入 '+restored.audio.name:''):diagnosis(a)}</span><b>{transposeHint(s,a.follower.detectedShift)}</b>
      </div>
    </section>
    {hasAudio&&a.mic&&s.sound==='band'&&bt.enabled&&!bt.muted&&bt.volume>0&&
      <div role="alert" className="feedback">原唱外放可能干扰监听。建议戴耳机，或关闭监听直接跟原唱播放。</div>}
    <div className="toolbar">
      <div className="parts">{score.tracks.map((t,i)=><button key={i} aria-pressed={i===track}
        onClick={()=>{tr.select(i);setTrack(i)}}>{trackIcon(t)}{t.name||'声部 '+(i+1)}</button>)}</div>
      <label className="dropdown"><Music2/>{views[view]}<ChevronDown/>
        <select aria-label="谱面视图" value={view} onChange={e=>setView(e.target.value as ViewMode)}>
          {Object.entries(views).map(([v,name])=><option key={v} value={v}>{name}</option>)}</select></label>
      <div className="zoom"><button title="缩小" onClick={()=>change({zoom:Math.max(.6,s.zoom-.1)})}><Minus/></button>
        <button onClick={()=>change({zoom:1})}>{percent(s.zoom)}</button>
        <button title="放大" onClick={()=>change({zoom:Math.min(2,s.zoom+.1)})}><Plus/></button></div>
    </div>
    <nav aria-label="曲谱段落">{sections.map(({label,i},j)=><button key={i}
      style={{'--tag':['#b7f481','#8fc6ff','#c5a5fa','#ffbb80'][j%4]} as React.CSSProperties}
      aria-current={active===j} onClick={()=>seek({measure:i,beat:0})}><i/>{label}<small>{number(i+1)}</small></button>)}</nav>
    <div className="canvas-scroller" key={index}>
      <Sheet score={score} trackIndex={track} view={view} selection={selection} zoom={s.zoom}
        onSelect={seek} playhead={tr.head} followOptions={s}/>
    </div>
    <footer>
      <input aria-label="播放进度" className="progress" type="range" min="0" max={tr.plan.seconds} step=".001"
        style={{'--pos':percent(tr.position/tr.plan.seconds)} as React.CSSProperties}
        value={tr.position} onChange={e=>{a.cancel();tr.seekSeconds(+e.target.value);refresh(x=>x+1)}}/>
      <div className="dock">
        <div className="position">
          <span className={pulse>=0&&pulse<.14?'flash':''}><Activity/></span>
          <div><strong>第 {measure+1} 小节 · {beat+1} 拍</strong><small>{time(tr.position)} / {time(tr.plan.seconds)}</small></div>
        </div>
        <div className="speed"><strong>{bpm} <em>BPM</em></strong><small>原谱 {nominalBpm} BPM</small></div>
        <div className="rate">
          <button title="减速 5%" onClick={()=>rate(tr.rate-.05)}><Minus/></button>
          <button title="重置 100%" onClick={()=>rate(1)}>{percent(tr.rate)}</button>
          <button title="加速 5%" onClick={()=>rate(tr.rate+.05)}><Plus/></button>
        </div>
        <div className="transport">
          <button title="回到开头" onClick={()=>seek({measure:0,beat:0})}><Rewind/></button>
          <button className="play" title={tr.playing?'暂停':'播放'} onClick={play}>{tr.playing?<Pause/>:<Play/>}</button>
          <button title="停止" onClick={reset}><Square/></button>
        </div>
        <div className="space"/>
        <div className="sounds">{(Object.keys(sounds) as Sound[]).map((k,i)=>{
          const Icon=[VolumeX,Timer,Volume2][i]
          return <button key={k} aria-pressed={s.sound===k} title={sounds[k]} onClick={()=>change({sound:k})}>
            <Icon/><span>{sounds[k]}</span></button>
        })}</div>
        <button title="伴奏混音" onClick={()=>open('伴奏混音')}><Settings2/></button>
      </div>
      <div className="rehearse">{rehearsal}
        {hasAudio?<small>{a.analysisStatus}</small>:<div className="line missing-audio"><small>当前曲谱未含原唱音频，可上传 MP3/WAV 并对齐</small>{importAudio}</div>}
        <button onClick={()=>open('监听面板')}>{a.pending!==undefined?'等待正拍':a.simulation?'模拟中':a.mic?'现场监听':'监听面板'}<ChevronRight/></button>
      </div>
    </footer>
    <input ref={audioPicker} aria-label="选择原唱文件" type="file" hidden accept=".mp3,.wav,.flac,.ogg,.m4a,.aac,.webm"
      onChange={e=>{const file=e.target.files?.[0];if(file)void upload(file);e.target.value=''}}/>
    <input ref={picker} aria-label="选择曲谱文件" type="file" hidden multiple accept=".gp,.gpx,.gp5,.gp4,.gp3,.mid,.midi,.musicxml,.xml,.mxl,.json"
      onChange={e=>{void add(Array.from(e.target.files||[]));e.target.value=''}}/>
    {panel&&<div className="shade" onClick={()=>open(undefined)}>
      <aside role="dialog" aria-label={panel} onClick={e=>e.stopPropagation()}>
        <div className="drawer-title"><strong>{panel}</strong><button title="关闭" onClick={()=>open(undefined)}><X/></button></div>
        {panel==='现场 DIY'?<LiveDiyModal session={a} change={change}/>:panel==='伴奏混音'?<Mixer session={a} update={()=>refresh(x=>x+1)}/>:
          panel==='对齐 / 翻唱'?<LiveAudioAlignDrawer key={bt?.audioUrl} session={a} change={change} patch={patchBacking} replace={()=>audioPicker.current?.click()}/>:
          panel==='歌单 / 音频'?<>
            <div className="line">{importSheet}{importAudio}</div>
            <p>可多选 GP3–8 / GPX / MIDI / MusicXML / JSON。原唱将关联到当前选中的曲谱。</p>
            {bt&&<><p>{bt.name}{!hasAudio?' · 请重新选择原唱文件以恢复对齐':''}</p>
              <div className="line">{hasAudio&&<button onClick={()=>open('对齐 / 翻唱')}>对齐 / 翻唱</button>}
              <button disabled={busy} onClick={()=>patchBacking()}>移除原唱</button></div></>}
            <h3>当前项目</h3><button onClick={()=>void save()}>保存项目 JSON</button>
            <p>保存谱面、混音和对齐点。音频文件请单独保留，重新打开项目后再导入。</p>
            <h3>演出歌单</h3>
            {list.map((item,i)=><div key={i} className="line queue">
              <button disabled={busy} aria-pressed={index===i} onClick={()=>choose(i)}>{number(i+1)}　{item.meta.title||'未命名曲谱'}</button>
              <button title="移出歌单" disabled={busy||list.length===1} onClick={()=>remove(i)}><Trash2/></button>
            </div>)}
          </>:<div className="monitor">
            <button className="listen" onClick={mic}><Mic/>{a.mic?'关闭监听':'开启监听'}</button>
            <p>{diagnosis(a)}</p>
            <h3>输入 {Math.round(a.db)} dBFS · 底噪 {Math.round(a.noise)} dBFS</h3><Meter session={a}/>
            <label>鼓棒识别 <Lights session={a}/>{a.sticks.bpm?Math.round(a.sticks.bpm)+' BPM':!s.stickEnabled?'已关闭':input?'待命':'监听关闭'}</label>
            <label>现场 / 原谱 <b>{bpm} / {nominalBpm} BPM · {percent(tr.rate)}</b></label>
            <div className="line">
              <button onClick={()=>rate(tr.rate-.05)}>−5%</button>
              <button onClick={()=>rate(1)}>100% 重置</button>
              <button onClick={()=>rate(tr.rate+.05)}>+5%</button>
            </div>
            <label>识别位置 <b>{recognized?(recognized.measure+1)+' 小节 · '+(recognized.beat+1)+' 拍':'等待信号'}</b></label>
            <label>声音与谱面匹配 <b>{recognized?percent(a.follower.confidence):'等待演奏'}</b></label>
            {rehearsal}
            <button onClick={()=>open('现场 DIY')}><SlidersHorizontal/>调整 DIY 参数</button>
          </div>}
      </aside>
    </div>}
    {(error||a.message)&&<button className="toast" onClick={()=>{warn('');a.message='';refresh(x=>x+1)}}>{error||a.message}<X/></button>}
  </main>
}
