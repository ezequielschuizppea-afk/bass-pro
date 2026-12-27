import {useEffect,useRef,useState} from 'react'
import type {BackingTrack} from '../types/score'
import type {Session} from './audio/session'
import {autoAlignOffset,type Estimate} from './audio/audioAlign'
import {prepare} from './audio/prepare'
import {paddingMs,withPadding} from './audio/alignment'
import {references,type Settings} from './settings'

type Props={session:Session,patch:(bt:BackingTrack)=>void,change:(s:Partial<Settings>)=>void,replace:()=>void,clear:()=>void,active:boolean}
export function AudioAlignModal({session:a,patch,change,replace,clear,active}:Props){
  const bt=a.mix.backingTrack!,{grid}=a.tr
  const player=useRef<HTMLAudioElement>(null),canvas=useRef<HTMLCanvasElement>(null)
  const ctx=useRef<AudioContext>(),stopAt=useRef(Infinity)
  const [time,setTime]=useState(0),[duration,setDuration]=useState(0),[playing,setPlaying]=useState(false)
  const [bar,setBar]=useState(a.current.measure),[beat,setBeat]=useState(0),[pass,setPass]=useState(0)
  const [click,setClick]=useState(false),[only,setOnly]=useState(false)
  const [error,warn]=useState(''),[suggest,setSuggest]=useState<Estimate>()
  useEffect(()=>{if(!active)player.current?.pause()},[active])
  const shift=a.tr.transpose
  useEffect(()=>setSuggest(undefined),[shift,a.settings.listenFocus])
  function analyze(seconds=45,minimum:-5|-10=-5){
    if(!a.analysis)return
    const frames=prepare(a.score,a.settings.listenFocus).frames
    const result=autoAlignOffset(a.analysis.frames,frames,shift,seconds,minimum)
    setSuggest(result)
  }
  const ms=Math.round(paddingMs(bt)),points=bt.syncPoints||[],analysis=a.analysis
  const length=duration||analysis?.duration||1
  const setOffset=(n:number)=>patch(withPadding(bt,n))
  const meter=grid.bars[bar].meter
  const position=(n:number)=>Math.min(100,Math.max(0,n/length*100))+'%'
  useEffect(()=>{
    const el=player.current!
    return ()=>{el.pause();void ctx.current?.close()}
  },[])
  useEffect(()=>{
    const el=player.current!
    el.volume=bt.volume/127
    el.muted=!bt.enabled||bt.muted||only
  },[bt.enabled,bt.volume,bt.muted,only])
  useEffect(()=>{
    const graph=canvas.current!,g=graph.getContext('2d')
    if(!g||!analysis)return
    const {peaks}=analysis,max=Math.max(.01,...peaks)
    g.clearRect(0,0,graph.width,graph.height)
    g.fillStyle='#8bcfc5'
    peaks.forEach((v,i)=>{
      const h=1+v/max*92
      g.fillRect(i,50-h/2,1,h)
    })
  },[analysis])
  useEffect(()=>{
    if(!playing)return
    const el=player.current!,ticks=a.tr.plan.events.filter(e=>e.kind==='click')
    let last=-1
    const timer=setInterval(()=>{
      const t=el.currentTime
      setTime(t)
      if(t>=stopAt.current){el.pause();return}
      if(!click&&!only)return
      const ac=ctx.current
      if(!ac||el.seeking)return
      const sec=a.tr.mapping.scoreTime(t)
      const tick=ticks.find(e=>e.at>=sec-.02)
      if(!tick||tick.at===last)return
      const dt=a.tr.mapping.at(tick.at).time-t
      if(dt>.055)return
      last=tick.at
      const osc=ac.createOscillator(),gain=ac.createGain(),start=ac.currentTime+Math.max(0,dt)
      osc.frequency.value=tick.accent?1300:900
      gain.gain.setValueAtTime(.21,start)
      gain.gain.exponentialRampToValueAtTime(.001,start+.045)
      osc.connect(gain).connect(ac.destination)
      osc.start(start);osc.stop(start+.05)
    },20)
    return ()=>clearInterval(timer)
  },[playing,click,only,a])
  function enableClick(){
    ctx.current??=new AudioContext()
    void ctx.current.resume()
  }
  function preview(four=false){
    const el=player.current!
    if(!four&&!el.paused){el.pause();return}
    if(el.ended)el.currentTime=0
    stopAt.current=four?el.currentTime+4:Infinity
    void el.play().catch(e=>{if(e.name!=='AbortError')warn('无法试听，请更换音频格式或重新导入')})
  }
  function seek(t:number){
    player.current!.currentTime=Math.max(0,Math.min(length,t))
    setTime(player.current!.currentTime)
  }
  function markCurrent(){
    const live=a.tr.recordingTime
    const m=a.current.measure
    const occurrence=grid.starts[m].reduce((last,start,i)=>start<=a.tr.position?i:last,0)
    try{
      if(a.tr.playing&&live===undefined)throw Error('请先切到伴奏发声，或播放上方原唱试听。')
      patch(grid.mark(bt,m,0,live??player.current!.currentTime,occurrence))
      warn('')
    }catch(e){warn((e as Error).message)}
  }
  function mark(){
    try{patch(grid.mark(bt,bar,beat,player.current!.currentTime,pass));warn('')}
    catch(e){warn((e as Error).message)}
  }
  return <div className="alignment">
    <div className="line"><strong>{bt.name}</strong>
      <button aria-pressed={bt.enabled} onClick={()=>patch({...bt,enabled:!bt.enabled})}>{bt.enabled?'原唱已开启':'原唱已关闭'}</button>
      <button onClick={replace}>替换原唱</button><button onClick={clear}>清除原唱</button></div>
    <p>{a.analysisStatus} · 试听会暂停跟谱并关闭监听。正式播放请选「伴奏发声」。</p>
    <div className="wave">
      <canvas ref={canvas} width="1200" height="100" aria-label="原唱波形"/>
      <i style={{left:position(-ms/1000)}} title="谱面起点"/>
      {points.map((p,i)=><i key={i} className="mark" style={{left:position(p.frameOffset/(bt.sampleRate||44100))}}/>)}
      <i className="needle" style={{left:position(time)}}/>
      <input type="range" aria-label="原唱进度" min="0" max={length} step=".001" value={time} onChange={e=>seek(+e.target.value)}/>
    </div>
    <div className="legend"><b>{time.toFixed(3)} / {length.toFixed(2)} 秒</b><span>谱面起点 {(-ms/1000).toFixed(3)} 秒</span><em>同步点</em></div>
    <audio src={bt.audioUrl} ref={player} controls={!analysis} preload="metadata"
      onLoadedMetadata={e=>setDuration(Number.isFinite(e.currentTarget.duration)?e.currentTarget.duration:0)}
      onTimeUpdate={e=>setTime(e.currentTarget.currentTime)}
      onPlay={()=>{a.stopMic();a.pause();setPlaying(true)}} onPause={()=>{stopAt.current=Infinity;setPlaying(false)}}/>
    <div className="line">
      <button onClick={()=>preview()}>{playing?'暂停':'播放'}</button>
      <button onClick={()=>preview(true)}>试听 4 秒</button>
      <button aria-pressed={click} onClick={()=>{enableClick();setOnly(false);setClick(!click)}}>叠加节拍</button>
      <button aria-pressed={only} onClick={()=>{enableClick();setOnly(!only)}}>仅听节拍对照</button>
      <button aria-pressed={bt.muted} onClick={()=>patch({...bt,muted:!bt.muted})}>静音原唱</button>
    </div>
    <label>原唱音量<input aria-label="原唱音量" type="range" min="0" max="127" value={bt.volume}
      onChange={e=>patch({...bt,volume:+e.target.value})}/><output>{Math.round(bt.volume/1.27)}%</output></label>
    <h3>① 对齐开头</h3>
    <div className="line">
      <button className="accent" title="自动对齐（试估偏移）" disabled={!analysis} onClick={()=>analyze()}>自动对齐</button>
      {suggest&&<><span className="estimate">推荐偏移 {-suggest.offsetMs} ms · 置信度 {Math.round(suggest.confidence*100)}%</span>
        <button title="应用建议偏移" disabled={!suggest.confidence} onClick={()=>setOffset(-suggest.offsetMs)}>应用对齐</button></>}
    </div>
    {suggest&&suggest.confidence<.55&&<p>匹配较弱，请叠加节拍试听后再决定，或手动打点。</p>}
    <div className="line tempo-match">
      <button disabled={!analysis} onClick={()=>analyze(45,-10)}>扩大搜索至 ±10 秒</button>
      <button disabled={!analysis||time<5} onClick={()=>analyze(time)}>实测已播放段落（≥5 秒）</button>
      {suggest&&suggest.attacks>=4&&suggest.confidence>=.5&&<button onClick={()=>change({initialRate:suggest.initialRate})}>
        匹配初始倍率 {Math.round(suggest.initialRate*100)}% · {Math.round(suggest.initialRate*a.score.meta.tempo)} BPM</button>}
    </div>
    <label>整体起始偏移
      <input type="range" aria-label="整体起始偏移" min={Math.min(-5000,ms)} max={Math.max(5000,ms)} step="1" value={ms} onChange={e=>setOffset(+e.target.value)}/>
      <input type="number" aria-label="偏移毫秒" value={ms} onChange={e=>setOffset(+e.target.value)}/> ms
    </label>
    <div className="line nudges">{[-200,-100,-50,-10,0,10,50,100,200].map(n=>
      <button key={n} onClick={()=>setOffset(n?ms+n:0)}>{n?(n>0?'+':'')+n+'ms':'归零'}</button>)}</div>
    <p>正值让原唱晚入，负值跳过录音开头。整体调整会一起移动打点。</p>
    <h3>② 播放中打点 · {points.length} 个对齐点</h3>
    <div className="line"><button className="accent" onClick={markCurrent}>此刻对齐到当前小节</button>
      <span>第 {a.current.measure+1} 小节 · 第 1 拍</span></div>
    <p>听到第一拍时点击。也可拖动波形，指定小节和拍数。重复打点会更新原位置。</p>
    <div className="line">
      <label>小节<input type="number" aria-label="目标小节" min="1" max={grid.bars.length} value={bar+1}
        onChange={e=>{setBar(Math.max(0,Math.min(grid.bars.length-1,Math.floor(+e.target.value)-1)));setBeat(0);setPass(0)}}/></label>
      <label>拍<select aria-label="目标拍" value={beat} onChange={e=>setBeat(+e.target.value)}>
        {Array.from({length:meter.num},(_,i)=><option key={i} value={i}>{i+1}</option>)}</select></label>
      {grid.starts[bar].length>1&&<select aria-label="反复遍数" value={pass} onChange={e=>setPass(+e.target.value)}>
        {grid.starts[bar].map((_,i)=><option key={i} value={i}>第 {i+1} 遍</option>)}</select>}
      <button className="accent" onClick={mark}>把当前音频时刻对齐到第 {bar+1} 小节第 {beat+1} 拍</button>
    </div>
    {error&&<p role="alert">{error}</p>}
    {points.map((p,i)=>{
      if(!Number.isFinite(grid.seconds(p)))return null
      const sec=p.frameOffset/(bt.sampleRate||44100)
      return <div className="line point" key={i}><button onClick={()=>{seek(sec);a.tr.seekSeconds(grid.seconds(p));setBar(p.bar);setBeat(Math.round(p.position*grid.bars[p.bar].meter.num));setPass(p.barOccurrence||0)}}>{sec.toFixed(3)} 秒 · 第 {p.bar+1} 小节第 {1+Math.round(p.position*grid.bars[p.bar].meter.num)} 拍{p.barOccurrence?' · 第 '+(p.barOccurrence+1)+' 遍':''}</button>
        <button onClick={()=>patch(grid.remove(bt,i))}>删除打点</button></div>
    })}
    <h3>③ 选择跟谱参考</h3>
    <label>跟谱参考<select aria-label="跟谱参考" value={a.settings.referenceSource} onChange={e=>change({referenceSource:e.target.value as Settings['referenceSource']})}>
      {Object.entries(references).map(([v,l])=><option value={v} key={v}>{l}</option>)}</select></label>
    <p>更改立即生效。外放跟谱建议切回静音跟谱防串麦，试听后请重新开启监听。</p>
    <button aria-pressed={a.settings.sound==='silent'} onClick={()=>change({sound:'silent'})}>静音跟谱</button>
  </div>
}
