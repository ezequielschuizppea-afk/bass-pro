import {useEffect,useMemo,useRef,useState,useSyncExternalStore} from 'react'
import {AudioLines,ChevronDown,CircleHelp,Download,FilePlus2,FileUp,Flag,FolderOpen,Headphones,Minus,Minimize2,Pause,Play,Plus,
  Redo2,Repeat2,RotateCw,SkipBack,Timer,Undo2,PanelLeft,Save,ListMusic,TimerReset,Music2} from 'lucide-react'
import type {Presets,Score,ViewMode} from './types/score'
import {api} from './services/api'
import {useEditor} from './useEditor'
import {clamp,meterText,pitchName} from './utils/music'
import {origin,setTempo} from './utils/editor'
import ScoreCanvas from './components/ScoreCanvas'
import MixerPanel from './components/MixerPanel'
import NotationPalette from './components/NotationPalette'
import PdfImportModal from './components/PdfImportModal'
import JianpuModal from './components/JianpuModal'
import SettingsDialog from './components/SettingsDialog'

type Editor=ReturnType<typeof useEditor>
const views:Record<ViewMode,string>={
  all:'全部',staff_tab:'五线谱 + TAB',tab:'纯 TAB',staff:'五线谱',jianpu:'简谱',staff_jianpu:'对照'
}
const formats={gp5:'Guitar Pro 5',gp4:'Guitar Pro 4',gp3:'Guitar Pro 3',mid:'MIDI 文件',musicxml:'MusicXML',jianpu:'简谱文本',json:'Bass Pro 项目'}

function NumberBox({value,min,max,label,commit}:{value:number;min:number;max:number;label:string;commit:(n:number)=>void}){
  return <input aria-label={label} key={value} type="number" defaultValue={value} min={min} max={max}
    onKeyDown={e=>{
      if(e.key==='Escape')e.currentTarget.value=String(value)
      if(e.key==='Enter'||e.key==='Escape') e.currentTarget.blur()
    }}
    onBlur={e=>{
      const n=e.target.value?clamp(Math.round(+e.target.value),min,max):value
      e.target.value=String(n)
      if(n!==value)commit(n)
    }}/>
}


function FileMenu({ed}:{ed:Editor}){
  const [menu,setMenu]=useState<'file'|'export'|null>(null)
  const ref=useRef<HTMLElement>(null)
  useEffect(()=>{
    if(!menu)return
    const outside=(e:PointerEvent)=>{if(!ref.current?.contains(e.target as Node))setMenu(null)}
    const escape=(e:KeyboardEvent)=>{if(e.key==='Escape')setMenu(null)}
    document.addEventListener('pointerdown',outside)
    document.addEventListener('keydown',escape)
    return ()=>{document.removeEventListener('pointerdown',outside);document.removeEventListener('keydown',escape)}
  },[menu])
  const open=()=>{setMenu(null);ed.file.current?.click()}
  const show=(type:'new'|'pdf'|'jianpu')=>{setMenu(null);ed.dialog(type)}
  const save=(format:string)=>{setMenu(null);void ed.save(format)}
  return <nav className="files" ref={ref} aria-label="文件菜单">
    <button aria-label="文件" aria-expanded={menu==='file'} onClick={()=>setMenu(menu==='file'?null:'file')}>文件 <ChevronDown size={12}/></button>
    {menu==='file'&&<div className="menu">
      <button onClick={()=>show('new')}><FilePlus2 size={15}/>新建曲谱</button>
      <button onClick={open}><FolderOpen size={15}/>打开文件<kbd>Ctrl+O</kbd></button>
      <button onClick={()=>save('json')}><Save size={15}/>保存项目<kbd>Ctrl+S</kbd></button>
      <hr/>
      <button onClick={()=>{setMenu(null);ed.audioFile.current?.click()}}><Headphones size={15}/>导入音频轨…</button>
      <button onClick={()=>show('pdf')}><FileUp size={15}/>导入 PDF</button>
      <button onClick={()=>show('jianpu')}><ListMusic size={15}/>简谱工坊</button>
      <button onClick={()=>setMenu('export')}><Download size={15}/>导出…</button>
    </div>}
    <button className="quick" title="打开文件 (Ctrl+O)" aria-label="打开" onClick={open}><FolderOpen size={16}/><span>打开</span></button>
    <button className="quick extra" title="导入 PDF 转谱" aria-label="导入 PDF" onClick={()=>show('pdf')}><FileUp size={16}/><span>PDF</span></button>
    <button className="quick extra" title="简谱 ⇄ 五线谱工坊" aria-label="简谱工坊" onClick={()=>show('jianpu')}>简谱</button>
    <button className="quick" aria-label="导出" title="导出曲谱" aria-expanded={menu==='export'}
      onClick={()=>setMenu(menu==='export'?null:'export')}><Download size={16}/><span>导出</span></button>
    {menu==='export'&&<div className="menu export">
      {Object.entries(formats).map(([id,name])=><button key={id} onClick={()=>save(id)}>
        {name}<small>.{id==='jianpu'?'txt':id}</small></button>)}
      <label>GP 文件编码<select value={ed.encoding} onChange={e=>ed.setEncoding(e.target.value)}>
        <option value="">自动检测</option><option value="gbk">GBK</option><option value="utf-8">UTF-8</option>
        <option value="shift_jis">Shift JIS</option><option value="cp1252">Windows-1252</option>
      </select></label>
    </div>}
    <input hidden type="file" ref={ed.file} accept=".gp,.gpx,.gp3,.gp4,.gp5,.mid,.midi,.xml,.musicxml,.mxl,.json"
      onChange={e=>{const blob=e.target.files?.[0];if(blob)void ed.openFile(blob);e.target.value=''}}/>
    <input hidden type="file" ref={ed.audioFile} accept="audio/*,.mp3,.wav,.flac,.ogg,.m4a,.aac,.webm"
      onChange={e=>{const blob=e.target.files?.[0];if(blob)void ed.importAudio(blob);e.target.value=''}}/>
  </nav>
}

function Transport({ed,presets}:{ed:Editor;presets:Presets}){
  const {playing,score,cursor,bar,playOptions:opts}=ed
  const head=useSyncExternalStore(ed.head.subscribe,ed.head.getSnapshot)
  const measure=head?.measure??cursor.measure, active=ed.bars[measure]??bar
  const length=score.measures.length
  const markers=useMemo(()=>score.measures.flatMap((h,i)=>h.marker?[{i,name:h.marker.title}]:[]),[score.measures])
  const mode=score.measures[measure].keyMode??score.meta.keyMode
  const label=presets.keySignatures[active.key]?.label.split(' / ')
  const key=label?.[mode==='minor'?1:0]??label?.[0]??active.key
  function jump(i:number){ed.stop();ed.select({...origin,measure:i})}
  function tempo(n:number){
    // Only the edited header and any conflicting tempo marks are mutable.
    const next={...score,meta:{...score.meta},measures:score.measures.slice(),tracks:score.tracks.map(track=>{
      const m=track.measures[measure]
      if(!m.beats[0]?.tempo)return track
      const measures=track.measures.slice()
      measures[measure]={...m,beats:[{...m.beats[0]},...m.beats.slice(1)]}
      return {...track,measures}
    })}
    next.measures[measure]={...next.measures[measure]}
    setTempo(next,measure,n)
    ed.commit(next)
  }
  return <section className="transport" aria-label="播放控制">
    <button className="icon" title="回到开头" onClick={()=>jump(0)}><SkipBack size={16} fill="currentColor"/></button>
    <button className="play" title={playing?'暂停 (空格)':'播放 (空格)'} onClick={ed.transport}>
      {ed.count?<b className="counter">{ed.count}</b>:playing?<Pause size={16} fill="currentColor"/>:<Play size={16} fill="currentColor"/>}
    </button>
    <button className="icon" title="从光标处循环 (L)" aria-pressed={opts.loop}
      onClick={()=>ed.changeOptions({loop:!opts.loop})}><Repeat2 size={17}/></button>
    <div className="readout">
      {playing?<b>{String(measure+1).padStart(3,'0')}</b>:
        <input aria-label="跳转到小节" title="输入小节号跳转" inputMode="numeric" key={measure} defaultValue={String(measure+1).padStart(3,'0')}
          onFocus={e=>e.target.select()} onKeyDown={e=>{
            if(e.key==='Escape')e.currentTarget.value=String(measure+1)
            if(e.key==='Escape'||e.key==='Enter')e.currentTarget.blur()
          }} onBlur={e=>{
            const n=Number(e.target.value)
            e.target.value=String(measure+1).padStart(3,'0')
            if(Number.isInteger(n)&&n>0&&n!==measure+1)jump(Math.min(length,n)-1)
          }}/>}
      {opts.loop?<label className="end-bar" title="循环结束小节">→
        <NumberBox value={opts.loopEnd?clamp(opts.loopEnd,cursor.measure+1,length):length}
          min={cursor.measure+1} max={length} label="循环结束小节" commit={loopEnd=>ed.changeOptions({loopEnd})}/>
      </label>:<><span>/</span>{String(length).padStart(3,'0')}</>}
    </div>
    <label className="numeric" title="速度 (BPM)"><span>♩</span>
      {playing?<b>{Math.round(head?.tempo??bar.tempo)}</b>:<NumberBox label="当前小节速度" min={1} max={1000} value={bar.tempo} commit={tempo}/>}
    </label>
    <label className="numeric" title="播放倍速"><NumberBox label="播放速度百分比" min={25} max={200} value={opts.speed}
      commit={speed=>ed.changeOptions({speed})}/>%</label>
    <button title="节拍器" aria-label="节拍器" aria-pressed={opts.metronome}
      onClick={()=>ed.changeOptions({metronome:!opts.metronome})}><Timer size={15}/><span>节拍器</span></button>
    <button title="预备拍一小节" aria-label="预备拍" aria-pressed={opts.countIn}
      onClick={()=>ed.changeOptions({countIn:!opts.countIn})}><TimerReset size={15}/><span>预备拍</span></button>
    <div className="rule"/>
    <label className="markers" title={markers.length?'跳转到段落标记':'当前曲谱无段落标记'}>
      <Flag size={14}/>
      <select aria-label="跳转到段落标记" value="" disabled={!markers.length} onChange={e=>jump(+e.target.value)}>
        <option value="" disabled>段落</option>
        {markers.map(({i,name})=><option key={i} value={i}>{i+1} · {name}</option>)}
      </select>
    </label>
    <button className="bar-control" title="小节设置 (R)" onClick={()=>ed.dialog('bar')}>
      {meterText(active.meter)}<i/>{key}
    </button>
  </section>
}

function Studio({initial,presets}:{initial:Score;presets:Presets}){
  const ed=useEditor(initial)
  const {score,index,cursor,track,note,head,modal,tools}=ed
  const [zoom,setZoom]=useState(100)
  const [landscape,setLandscape]=useState(false)
  const close=()=>ed.dialog()
  async function toggleLandscape(){
    const next=!landscape
    setLandscape(next)
    const bridge=(window as unknown as {BassProAndroid?:{setOrientation?:(m:string)=>void}}).BassProAndroid
    if(bridge?.setOrientation){
      bridge.setOrientation(next?'landscape':'portrait')
      return
    }
    try{
      if(next){
        if(document.documentElement.requestFullscreen)await document.documentElement.requestFullscreen().catch(()=>{})
        const ori=screen.orientation as unknown as {lock?:(m:string)=>Promise<void>}
        await ori?.lock?.('landscape').catch(()=>{})
      }else{
        const ori=screen.orientation as unknown as {unlock?:()=>void}
        ori?.unlock?.()
        if(document.fullscreenElement)await document.exitFullscreen().catch(()=>{})
      }
    }catch{}
  }
  const instrument=track.isPercussion?'打击乐':track.tuning.length?
    track.tuning.map(m=>pitchName(m).replace(/-?\d+$/,'')).join(' · '):presets.gmInstruments[track.instrument]?.name
  return <div className={'app'+(landscape?' mobile-landscape':'')}>
    <header className="topbar">
      <div className="brand"><AudioLines size={25} strokeWidth={2.5}/><b>Bass<span>Pro</span></b></div>
      <FileMenu ed={ed}/>
      <div className="rule"/>
      <button className="palette-toggle" title="记谱工具栏 (Ctrl+1)" aria-label="工具栏" aria-pressed={tools}
        onClick={()=>ed.setTools(!tools)}><PanelLeft size={16}/><span>工具栏</span></button>
      <div className="spacer"/>
      <Transport ed={ed} presets={presets}/>
      <div className="spacer"/>
      <div className="view-tools">
        <select aria-label="谱面视图" value={ed.view} onChange={e=>ed.chooseView(e.target.value as ViewMode)}>
          {Object.entries(views).map(([id,label])=><option value={id} key={id}>{label}</option>)}
        </select>
        <div className="zoom">
          <button title="缩小" disabled={zoom<=50} onClick={()=>setZoom(zoom-10)}><Minus size={13}/></button>
          <button title="重置缩放" onClick={()=>setZoom(100)}>{zoom}%</button>
          <button title="放大" disabled={zoom>=200} onClick={()=>setZoom(zoom+10)}><Plus size={13}/></button>
        </div>
        <div className="rule"/>
        <button className="icon" title="撤销 (Ctrl+Z)" disabled={!ed.canUndo} onClick={()=>ed.restore()}><Undo2 size={16}/></button>
        <button className="icon" title="重做 (Ctrl+Y)" disabled={!ed.canRedo} onClick={()=>ed.restore(true)}><Redo2 size={16}/></button>
        <button className="icon" title="快捷键说明 (?)" onClick={()=>ed.dialog('help')}><CircleHelp size={16}/></button>
      </div>
      <button className="icon landscape-toggle" title={landscape?'退出横屏':'横屏全屏播放'} aria-label={landscape?'退出横屏':'横屏播放'}
        aria-pressed={landscape} onClick={()=>void toggleLandscape()}>
        {landscape?<Minimize2 size={15}/>:<RotateCw size={15}/>}
      </button>
    </header>
    <div className="workspace">
      {tools&&<NotationPalette beat={ed.current} note={note} canDelete={score.measures.length>1}
        onDuration={value=>ed.changeBeat(b=>{b.duration.value=value})} onToggle={ed.toggle} onAction={ed.action}/>}
      <main>
        <div ref={ed.canvas} className="canvas-scroller" tabIndex={0} role="region" aria-label="曲谱编辑器">
          <article className="score-sheet">
            <div className="sheet-header">
              <div className="part">
                <b><Music2 size={15}/>{track.name}</b>
                <span>{instrument}{track.capo?' · 变调夹 '+track.capo+' 品':''}</span>
              </div>
              <div className="sheet-name">
                <input aria-label="曲名" value={score.meta.title} placeholder="未命名曲谱" onChange={e=>
                  ed.commit({...score,meta:{...score.meta,title:e.target.value}},index,cursor,'title')}/>
                <input aria-label="作者 / 乐队" value={score.meta.artist||''} placeholder="作者 / 乐队" onChange={e=>
                  ed.commit({...score,meta:{...score.meta,artist:e.target.value}},index,cursor,'artist')}/>
              </div>
              <div className="sheet-info"><b>音轨 {index+1} / {score.tracks.length}</b>
                <span>共 {score.measures.length} 小节</span></div>
            </div>
            <ScoreCanvas score={score} trackIndex={index} view={ed.view} selection={cursor} playhead={head} zoom={zoom/100}
              onSelect={ed.select} onEnterPitch={(sel,midi)=>ed.pitch(midi,false,sel)}/>
          </article>
        </div>
      </main>
    </div>
    <MixerPanel ed={ed} presets={presets}/>
    {modal==='pdf'&&<PdfImportModal presets={presets} onClose={close} onOpen={ed.apply}/>}
    {modal==='jianpu'&&<JianpuModal score={score} trackIndex={index} presets={presets} onClose={close} onOpen={ed.apply}/>}
    {modal&&modal!=='pdf'&&modal!=='jianpu'&&<SettingsDialog score={score} trackIndex={index} selection={cursor} presets={presets}
      kind={modal} onClose={close} onApply={ed.apply}/>}
    {ed.toast&&<div className="toast" role="status">{ed.toast}</div>}
    {ed.busy&&<div className="busy" role="status">正在更新曲谱…</div>}
  </div>
}

export default function App(){
  const [data,setData]=useState<{initial:Score;presets:Presets}>()
  const [error,setError]=useState('')
  useEffect(()=>{
    let active=true
    Promise.all([api.demo(),api.presets()]).then(([initial,presets])=>{
      if(active)setData({initial,presets})
    }).catch(e=>{if(active)setError(String(e))})
    return ()=>{active=false}
  },[])
  if(data)return <Studio {...data}/>
  return <div className="loading"><AudioLines size={32}/><strong>Bass Pro</strong>
    {error?<><p>{error}</p><button className="primary" onClick={()=>location.reload()}>重试</button></>:'正在加载工作台…'}
  </div>
}
