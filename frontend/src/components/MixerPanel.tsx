import {Copy, Guitar, Headphones, Piano, Plus, Settings2, Trash2, SlidersVertical, Upload, X, Drum} from 'lucide-react'
import {useEffect,useLayoutEffect,useMemo,useRef,useState} from 'react'
import type {Note,Presets,Track} from '../types/score'
import type {useEditor} from '../useEditor'
import {clamp,measureDuration,pitchName} from '../utils/music'

type Editor=ReturnType<typeof useEditor>
type Panel='Mixer'|'Fretboard'|'Keyboard'
type DeckProps={track:Track;selected:Note[];onPitch:Editor['pitch'];onFret:Editor['setFret']}

const drumLabels=['原声底鼓','底鼓','边击','军鼓','拍手','电子军鼓','低落地桶鼓','闭合踩镲',
  '高落地桶鼓','脚踏踩镲','低桶鼓','开放踩镲','中低桶鼓','中高桶鼓','碎音镲','高桶鼓','叮叮镲','中国镲','镲帽',
  '铃鼓','水花镲','牛铃','碎音镲2','颤音击器','叮叮镲2','高邦戈鼓','低邦戈鼓','闷音康加','开音康加','低康加',
  '高廷巴利','低廷巴利','高阿哥哥','低阿哥哥','卡巴萨','沙锤','短哨','长哨','短刮胡',
  '长刮胡','响棒','高木鱼','低木鱼','闷音锯琴','开音锯琴','闷音三角铁','开音三角铁']

function Keys({track,selected,onPitch}:DeckProps){
  const drums=track.isPercussion
  const low=drums?35:track.tuning.length?Math.min(...track.tuning)+track.capo:21
  const high=drums?81:track.tuning.length?Math.max(...track.tuning)+track.fretCount+track.capo:108
  const start=drums?low:Math.floor(low/12)*12
  let white=0
  const keys=Array.from({length:Math.min(127,high)-start+1},(_,i)=>{
    const m=start+i
    const black=[1,3,6,8,10].includes(m%12)
    const pos=white
    if(!black)white++
    const name=drums?drumLabels[i]:pitchName(m)
    const disabled=m<low
    return <button key={m} className={(drums?'pad':black?'black':'white')+ (selected.some(n=>n.midi===m)?' selected':'')} data-midi={m}
      aria-label={name} disabled={disabled} title={name+' · MIDI '+m}
      style={drums?undefined:{left:'calc(var(--key) * '+(pos-(black?.32:0))+')'}}
      onClick={e=>onPitch(m,e.shiftKey)}>{drums?name:m%12===0?name:''}</button>
  })
  return <div className={drums?'drum-pads':'piano'} style={drums?undefined:{'--key':'max(19px,'+100/white+'%)'} as React.CSSProperties}>{keys}</div>
}

function Fretboard({track,selected,onFret}:DeckProps){
  const frets=Array.from({length:track.fretCount+1},(_,i)=>i)
  return <div className="neck" style={{'--strings':track.tuning.length,'--frets':frets.length} as React.CSSProperties}>
    {track.tuning.map((m,i)=><div className="wire" key={i}>
      <b>{pitchName(m+track.capo)}</b>
      {frets.map(f=>{
        const state=selected.some(n=>!n.unplayable&&n.string===i+1&&n.fret===f)?' selected':''
        const name=pitchName(m+track.capo+f)
        const label=`第 ${i+1} 弦 ${f} 品 · ${name}`
        return <button key={f} aria-label={label} title={label} data-fret={(i+1)+'-'+f} className={'fret'+state}
          onClick={()=>onFret(i+1,f)}><i>{f}</i></button>
      })}
    </div>)}
    <div className="fret-labels"><b/>{frets.map(f=><span key={f} className={[0,3,5,7,9].includes(f%12)?'inlay':''}>{f}</span>)}</div>
  </div>
}


function Instrument({ed,keys}:{ed:Editor;keys:boolean}){
  const deck=useRef<HTMLDivElement>(null)
  const {track,current,head}=ed
  const props={track,selected:current?.notes??[],onFret:ed.setFret,onPitch:ed.pitch}
  useLayoutEffect(()=>{
    const container=deck.current!
    const buttons=new Map<string,HTMLElement>()
    container.querySelectorAll<HTMLElement>('button').forEach(el=>buttons.set((keys?el.dataset.midi:el.dataset.fret)!,el))
    let lit:HTMLElement[]=[], frame=0
    const refresh=()=>{
      frame=0
      for(const el of lit)el.classList.remove('sounding')
      lit=[]
      const at=head.getSnapshot()
      if(at){
        const notes=track.measures[at.measure]?.beats[at.beat]?.notes??[]
        for(const n of notes){
          const el=buttons.get(keys?String(n.midi):n.string+'-'+n.fret)
          if(el){el.classList.add('sounding');lit.push(el)}
        }
      }
      const first=at?lit[0]:container.querySelector<HTMLElement>('.selected')
      if(!first||container.scrollWidth<=container.clientWidth&&container.scrollHeight<=container.clientHeight)return
      first.scrollIntoView({block:'nearest',inline:'nearest'})
    }
    refresh()
    const off=head.subscribe(()=>{if(!frame)frame=requestAnimationFrame(refresh)})
    return ()=>{off();cancelAnimationFrame(frame);for(const el of lit)el.classList.remove('sounding')}
  },[track,current,keys,head])
  return <div className="instrument" ref={deck}>{keys?<Keys {...props}/>:<Fretboard {...props}/>}</div>
}

function MixButtons({track,index,update}:{track:Track;index:number;update:Editor['updateTrack']}){
  return <div className="mix-buttons">
    <button aria-label={'静音 '+track.name} title="静音" aria-pressed={track.muted} onClick={()=>update(index,{muted:!track.muted})}>M</button>
    <button aria-label={'独奏 '+track.name} title="独奏" aria-pressed={track.solo} onClick={()=>update(index,{solo:!track.solo})}>S</button>
  </div>
}

function formatOffsetMs(frames:number,sr=44100){
  return Math.round((frames/sr)*1000)
}

function BackingChannel({ed}:{ed:Editor}){
  const bt=ed.score.backingTrack
  if(!bt)return null
  const sr=bt.sampleRate||44100
  const offsetMs=formatOffsetMs(bt.framePadding||0,sr)
  const syncCount=bt.syncPoints?.length??0
  return <div className={'channel backing-channel'+(bt.missing?' missing':'')}>
    <div className="channel-name" title={bt.originalName||bt.name}>
      <Headphones size={13}/><strong>{bt.name||'原曲音频'}</strong>
    </div>
    <div className="channel-meta">
      <span>{bt.missing?'未嵌入音频 · 需关联':bt.source==='embedded'?'内嵌音频轨':'本地音频轨'}</span>
      <div className="mix-buttons">
        <button aria-label="静音音频轨" title="静音" aria-pressed={bt.muted}
          onClick={()=>ed.updateBacking({muted:!bt.muted})}>M</button>
        <button aria-label="独奏音频轨" title="独奏" aria-pressed={bt.solo}
          onClick={()=>ed.updateBacking({solo:!bt.solo})}>S</button>
      </div>
    </div>
    <label>音量<input type="range" aria-label="音频轨音量" title={'音量 '+bt.volume} min="0" max="127" value={bt.volume}
      onChange={e=>ed.updateBacking({volume:+e.target.value})}/><output>{bt.volume}</output></label>
    <label>声像<input type="range" aria-label="音频轨声像" title={'声像 '+(bt.pan-64)} min="0" max="127" value={bt.pan}
      onDoubleClick={()=>ed.updateBacking({pan:64})} onChange={e=>ed.updateBacking({pan:+e.target.value})}/>
      <output>{bt.pan===64?'中':(bt.pan<64?'左':'右')+Math.abs(bt.pan-64)}</output></label>
    <div className="backing-footer">
      <label className="offset-box" title="正值延迟音频开始，负值跳过音频开头（毫秒）">偏移
        <input type="number" aria-label="音频偏移毫秒" step={10} key={offsetMs} defaultValue={offsetMs}
          onKeyDown={e=>{if(e.key==='Enter'||e.key==='Escape')e.currentTarget.blur()}}
          onBlur={e=>{
            const ms=Number(e.target.value)
            if(Number.isFinite(ms))ed.updateBacking({framePadding:Math.round((ms/1000)*sr)})
          }}/>ms
      </label>
      {syncCount>0&&<label className="sync-toggle" title="按 Guitar Pro 同步点实时微调曲谱速度以锁定原曲">
        <input type="checkbox" checked={bt.useSyncPoints!==false}
          onChange={e=>ed.updateBacking({useSyncPoints:e.target.checked})}/>同步({syncCount})
      </label>}
      <div className="backing-actions">
        <button title={bt.missing?'关联本地音频':'替换音频文件'} aria-label="替换音频"
          onClick={()=>ed.audioFile.current?.click()}><Upload size={12}/></button>
        <button title="移除音频轨" aria-label="移除音频轨"
          onClick={()=>ed.removeBacking()}><Trash2 size={12}/></button>
      </div>
    </div>
  </div>
}

const TONE_GROUPS:[string,[number,string][]][]=[
  ['常用贝斯',[[33,'指弹贝斯'],[34,'拨片贝斯'],[32,'原声贝斯'],[35,'无品贝斯'],[36,'Slap 贝斯 1'],[37,'Slap 贝斯 2'],[38,'合成贝斯']]],
  ['常用吉他',[[27,'清音电吉他'],[26,'爵士电吉他'],[29,'过载电吉他'],[30,'失真电吉他'],[28,'闷音电吉他'],[25,'钢弦木吉他'],[24,'尼龙木吉他']]],
  ['键盘 / 弦乐 / 合成',[[0,'原声大钢琴'],[4,'电钢琴'],[11,'颤音琴'],[18,'摇滚风琴'],[48,'弦乐合奏'],[42,'大提琴'],[52,'人声合唱'],[61,'铜管组'],[71,'单簧管'],[81,'锯齿主音'],[89,'温暖铺底']]],
]

function ToneSelect({track,presets,onChange,className}:{track:Track;presets:Presets;onChange:(program:number)=>void;className?:string}){
  if(track.isPercussion)return null
  return <select className={className||'tone-select'} aria-label={track.name+' 音色'} title="实时切换音色（播放中即时生效）"
    value={track.instrument} onChange={e=>onChange(+e.target.value)}>
    {TONE_GROUPS.map(([group,items])=><optgroup key={group} label={group}>
      {items.map(([prog,label])=><option key={group+prog} value={prog}>{label}</option>)}
    </optgroup>)}
    <optgroup label="全部 GM 音色 (1–128)">
      {presets.gmInstruments.map(p=><option key={'gm-'+p.program} value={p.program}>{p.program+1} · {p.name}</option>)}
    </optgroup>
  </select>
}

function Channels({ed,presets}:{ed:Editor;presets:Presets}){
  const active=useRef<HTMLDivElement>(null)
  useEffect(()=>{active.current?.scrollIntoView({block:'nearest',inline:'nearest'})},[ed.index])
  return <div className="tracks">{ed.score.tracks.map((t,i)=>
    <div key={t.id||i} ref={i===ed.index?active:null} className={'channel'+(ed.index===i?' active':'')}>
      <button className="channel-name" onClick={()=>ed.chooseTrack(i)} onDoubleClick={()=>ed.dialog('track')} title={t.name}>
        <i style={{backgroundColor:t.color}}/><strong>{t.name}</strong>
      </button>
      <div className="channel-meta"><span>通道 {t.channel+1} · {t.isPercussion?'鼓组':t.tuning.length?t.tuning.length+' 弦':'GM '+(t.instrument+1)}</span>
        <MixButtons track={t} index={i} update={ed.updateTrack}/></div>
      {!t.isPercussion&&<ToneSelect track={t} presets={presets} onChange={instrument=>ed.updateTrack(i,{instrument})}/>}
      <label>音量<input type="range" aria-label={t.name+' 音量'} title={'音量 '+t.volume} min="0" max="127" value={t.volume}
        onChange={e=>ed.updateTrack(i,{volume:+e.target.value})}/><output>{t.volume}</output></label>
      <label>声像<input type="range" aria-label={t.name+' 声像'} title={'声像 '+(t.pan-64)} min="0" max="127" value={t.pan}
        onDoubleClick={()=>ed.updateTrack(i,{pan:64})} onChange={e=>ed.updateTrack(i,{pan:+e.target.value})}/>
        <output>{t.pan===64?'中':(t.pan<64?'左':'右')+Math.abs(t.pan-64)}</output></label>
    </div>)}
    <BackingChannel ed={ed}/>
  </div>
}

function Status({ed}:{ed:Editor}){
  const {track,cursor,current,bar,mode,playing}=ed
  const warnings=useMemo(()=>track.measures.reduce((sum,m)=>sum+m.beats.filter(b=>b.notes.some(n=>n.unplayable)).length,0),[track.measures])
  const actual=measureDuration(track.measures[cursor.measure].beats)
  const full=bar.meter.num*4/bar.meter.den
  return <div className={'statusbar'+(ed.score.tracks.length<=4?' spacious':'')}>
    {!!warnings&&<span className="warn-text">{warnings} 拍超出调弦音域</span>}
    <strong>{mode==='tab'?'TAB':mode==='staff'?'五线谱':'简谱'}输入</strong>
    <span className="details">第 {cursor.measure+1} 小节 · 第 {cursor.beat+1} 拍{track.tuning.length?' · 第 '+cursor.string+' 弦':''}</span>
    <span className="pitches">{current?.notes.map(n=>pitchName(n.midi)).join(' ')||'休止'}</span>
    <span className={Math.abs(actual-full)>.001?'warn-text':''}>♩ {+actual.toFixed(3)} / {full}</span>
    <span>{playing?'播放中':'Ctrl+S 保存'}</span>
  </div>
}

function shortName(name:string){
  const [kind,person]=name.split(': ')
  if(!person)return name
  const short=kind==='Keyboard'?kind:kind+': '+person.split(' ')[0]
  return name.endsWith(' 副本') ? short+' 副本' : short
}

export default function MixerPanel({ed,presets}:{ed:Editor;presets:Presets}){
  const {score,index,track}=ed
  const [panel,setPanel]=useState<Panel|null>(null)
  const [height,setHeight]=useState(176)
  const [resizing,setResizing]=useState(false)
  const tabs=useRef<HTMLElement>(null)
  const fretted=!!track.tuning.length&&!track.isPercussion
  const shown=panel==='Fretboard'&&!fretted?'Keyboard':panel
  const buttons=[['Mixer',SlidersVertical],['Fretboard',Guitar],['Keyboard',track.isPercussion?Drum:Piano]] as const
  useLayoutEffect(()=>{
    const node=tabs.current!
    if(node.scrollWidth>node.clientWidth)node.querySelector('.active')?.scrollIntoView({block:'nearest',inline:'nearest'})
  },[index,track.id,score.tracks.length])
  const resize=(value:number)=>setHeight(clamp(value,140,Math.round(innerHeight*.48)))
  const panelLabel=(p:Panel)=>p==='Mixer'?'混音台':p==='Fretboard'?'指板':track.isPercussion?'鼓垫':'键盘'
  return <>
    <section className={'mixer'+(resizing?' resizing':'')} aria-label={shown?panelLabel(shown):'乐器面板'}
      style={{height:shown?height:0}} aria-hidden={!shown}>
      {shown&&<>
        <div className="grip" role="separator" aria-label="调整底部面板高度" aria-orientation="horizontal"
          tabIndex={0} aria-valuemin={140} aria-valuemax={Math.round(innerHeight*.48)} aria-valuenow={height}
          onPointerDown={e=>{e.currentTarget.setPointerCapture(e.pointerId);setResizing(true)}}
          onPointerMove={e=>{if(e.currentTarget.hasPointerCapture(e.pointerId))resize(innerHeight-34-e.clientY)}}
          onLostPointerCapture={()=>setResizing(false)} onDoubleClick={()=>setHeight(176)}
          onKeyDown={e=>{if(e.key==='ArrowUp'||e.key==='ArrowDown'){e.preventDefault();e.stopPropagation();resize(height+(e.key==='ArrowUp'?10:-10))}}}/>
        <div className="mix-header">
          <h3>{panelLabel(shown)}</h3>
          <span>{track.name}</span>
          <button title="音轨设置" onClick={()=>ed.dialog('track')}><Settings2 size={14}/></button>
          <button title="复制音轨" onClick={()=>ed.action('duplicate')}><Copy size={13}/></button>
          <button title="删除音轨" disabled={score.tracks.length<2} onClick={()=>ed.action('deleteTrack')}><Trash2 size={13}/></button>
          <button title={score.backingTrack?'替换音频轨':'导入音频轨（MP3/WAV/FLAC/OGG/M4A）'} onClick={()=>ed.audioFile.current?.click()}><Headphones size={13}/><span>{score.backingTrack?'换音频':'+音频'}</span></button>
          {!track.isPercussion&&<ToneSelect className="tone-select header-tone" track={track} presets={presets} onChange={instrument=>ed.updateTrack(index,{instrument})}/>}
          <div className="spacer"/>
          <button title="关闭面板" onClick={()=>setPanel(null)}><X size={15}/></button>
        </div>
        {shown==='Mixer'?<Channels ed={ed} presets={presets}/>:<Instrument ed={ed} keys={shown==='Keyboard'}/>}
      </>}
    </section>
    <footer className="strip">
      <nav className="track-tabs" aria-label="曲谱音轨" ref={tabs} onWheel={e=>{
        if(Math.abs(e.deltaY)>Math.abs(e.deltaX))e.currentTarget.scrollLeft+=e.deltaY
      }}>
        {score.tracks.map((t,i)=><div className={'track-tab'+(index===i?' active':'')+(t.muted||t.solo?' mixed':'')} key={t.id||i}>
          <button className="track-name" title={t.name+' · 双击打开设置'} aria-label={t.name}
            aria-current={index===i} onClick={()=>ed.chooseTrack(i)} onDoubleClick={()=>ed.dialog('track')}>
            <i style={{backgroundColor:t.color}}/><span>{shortName(t.name)}</span>
          </button>
          <MixButtons track={t} index={i} update={ed.updateTrack}/>
        </div>)}
        {score.backingTrack&&<div className={'track-tab backing-tab'+(score.backingTrack.muted||score.backingTrack.solo?' mixed':'')+(score.backingTrack.missing?' missing':'')}>
          <button className="track-name" title={(score.backingTrack.missing?'原音频未嵌入，点击打开混音台关联 · ':'音频轨：')+score.backingTrack.name}
            aria-label="音频轨" onClick={()=>setPanel(shown==='Mixer'?null:'Mixer')}>
            <Headphones size={12}/><span>音频轨</span>
          </button>
          <div className="mix-buttons">
            <button aria-label="静音音频轨" title="静音" aria-pressed={score.backingTrack.muted}
              onClick={()=>ed.updateBacking({muted:!score.backingTrack!.muted})}>M</button>
            <button aria-label="独奏音频轨" title="独奏" aria-pressed={score.backingTrack.solo}
              onClick={()=>ed.updateBacking({solo:!score.backingTrack!.solo})}>S</button>
          </div>
        </div>}
      </nav>
      <button className="icon" title="新增乐器音轨" onClick={()=>ed.dialog('add')}><Plus size={16}/></button>
      <div className="spacer"/>
      <Status ed={ed}/>
      <div className="panels">{buttons.map(([name,Icon])=>
        <button key={name} aria-label={panelLabel(name)} title={panelLabel(name)} disabled={name==='Fretboard'&&!fretted}
          aria-pressed={shown===name} onClick={()=>setPanel(shown===name?null:name)}>
          <Icon size={15}/><span>{panelLabel(name)}</span>
        </button>)}</div>
    </footer>
  </>
}
