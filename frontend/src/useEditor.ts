import {useEffect,useMemo,useRef,useState} from 'react'
import type {BackingTrack,Beat,InputMode,Note,Score,Selection,Track,ViewMode} from './types/score'
import {createPlayhead} from './services/playhead'
import {api} from './services/api'
import {AudioEngine} from './services/audioEngine'
import {barMap} from './services/timeline'
import {baseOctave,clone,download,noteAtPitch,noteForFret,safeName,uid} from './utils/music'
import {copyForTrack,degreePitch,emptyBar,moveCursor,nextChannel,origin,reorder,rest,switchTrack,toggleTechnique,validSelection} from './utils/editor'
import type {Settings} from './components/SettingsDialog'
import {keyInfo} from './components/engraving/pitch'

type Snapshot={score:Score;index:number;cursor:Selection}
type Modal=Settings|'jianpu'|'pdf'
const firstMode=(view:ViewMode):InputMode=>view==='staff'?'staff':view.includes('jianpu')?'jianpu':'tab'
const editable=(e:EventTarget|null)=>e instanceof HTMLElement &&
  (e.matches('input,textarea,select')||e.isContentEditable)
const message=(error:unknown)=>error instanceof Error?error.message:String(error)

function firstNote(score:Score){
  return {...origin,string:score.tracks[0].measures[0].beats[0]?.notes[0]?.string??1}
}

export function useEditor(initial:Score){
  const [session,setSession]=useState<Snapshot>({score:initial,index:0,cursor:firstNote(initial)})
  const {score,index,cursor}=session
  const [modal,setModal]=useState<Modal>()
  const [toast,setToast]=useState('')
  const [busy,setBusy]=useState(false)
  const [view,setView]=useState<ViewMode>('staff_tab')
  const [selectedMode,setMode]=useState<InputMode>('tab')
  const [playing,setPlaying]=useState(false)
  const [head]=useState(createPlayhead)
  const [tools,setTools]=useState(false)
  const [count,setCount]=useState(0)
  const [playOptions,setOptions]=useState({loop:false,speed:100,metronome:false,countIn:false,loopEnd:0})
  const [encoding,setEncoding]=useState('')
  const history=useRef<Snapshot[]>([]), future=useRef<Snapshot[]>([])
  const group=useRef({key:'',at:0})
  const clipboard=useRef<{beat:Beat;source:Track}>()
  const lastDigit=useRef({at:0,value:0,key:''})
  const file=useRef<HTMLInputElement>(null)
  const audioFile=useRef<HTMLInputElement>(null)
  const canvas=useRef<HTMLDivElement>(null)
  const [audio]=useState(()=>new AudioEngine())
  const track=score.tracks[index]
  // A TAB view of a keyboard track shows pitch lanes, so use staff entry
  // without forgetting the selected layer when returning to a fretted part.
  const mode=selectedMode==='tab'&&!track.tuning.length?'staff':selectedMode
  const current=track.measures[cursor.measure].beats[cursor.beat]
  const note=current?.notes.find(n=>n.string===cursor.string)??current?.notes[0]
  const bars=useMemo(()=>barMap(score),[score])
  const bar=bars[cursor.measure]

  useEffect(()=>()=>audio.dispose(),[audio])
  useEffect(()=>{
    audio.setBacking(score.backingTrack,setToast)
  },[audio,score.backingTrack?.audioUrl,score.backingTrack?.missing])
  useEffect(()=>{
    if(!toast)return
    const id=setTimeout(()=>setToast(''),3800)
    return ()=>clearTimeout(id)
  },[toast])
  function focus(){canvas.current?.focus({preventScroll:true})}
  function stop(){
    audio.stop()
    setPlaying(false)
    head.publish(null)
    setCount(0)
  }
  function changeOptions(patch:Partial<typeof playOptions>){
    if(playing) stop()
    setOptions({...playOptions,...patch})
  }
  async function transport(){
    if(playing){
      const at=head.getSnapshot()
      stop()
      if(at)select({measure:at.measure,beat:at.beat,string:cursor.string})
      return
    }
    setPlaying(true)
    try{
      await audio.play(score,{...playOptions,trackIndex:index,startMeasure:cursor.measure,startBeat:cursor.beat,
        loopEnd:playOptions.loopEnd?Math.min(score.measures.length,Math.max(playOptions.loopEnd,cursor.measure+1))-1:undefined,
        onBeat:head.publish,onCount:setCount,onEnd:stop,onAudioError:setToast})
    }catch(e){stop();setToast(message(e))}
  }
  function dialog(name?:Modal){
    if(playing) stop()
    setModal(name)
    if(!name)focus()
  }
  function commit(next:Score,i=index,sel=cursor,merge='',mix=false){
    if(playing&&!mix)stop()
    const now=Date.now()
    if(!merge||group.current.key!==merge||now-group.current.at>700){
      history.current.push(session)
      if(history.current.length>100)history.current.shift()
    }
    group.current={key:merge,at:now}
    future.current=[]
    if(mix)audio.mix(next.tracks,next.backingTrack)
    setSession({score:next,index:i,cursor:validSelection(next.tracks[i],sel)})
    // Continue editing after a pointer action, but keep Tab-focused buttons operable.
    if(document.activeElement?.matches('.palette button:not(:focus-visible)'))focus()
  }
  function restore(redo=false){
    const stored=(redo?future:history).current.pop()
    if(!stored)return
    stop()
    if(redo) history.current.push(session)
    else future.current.push(session)
    group.current.key=''
    lastDigit.current.at=0
    setSession(stored)
    // Enter should edit the restored beat, not re-activate the last palette button.
    focus()
  }
  function apply(next:Score,i=0,sel=firstNote(next)){
    if(next.id!==score.id) setOptions({...playOptions,loopEnd:0})
    commit(next,i,sel)
    setModal(undefined)
    lastDigit.current.at=0
    focus()
  }
  function select(sel:Selection,source?:InputMode){
    lastDigit.current.at=0
    group.current.key=''
    if(source)setMode(source)
    setSession({...session,cursor:validSelection(track,sel)})
    focus()
  }
  function chooseView(value:ViewMode){
    setView(value)
    setMode(firstMode(value))
    focus()
  }
  function chooseTrack(i:number){
    lastDigit.current.at=0
    audio.select(i)
    const pos=switchTrack(track,score.tracks[i],cursor)
    setSession({...session,index:i,cursor:pos})
    focus()
  }
  function updateTrack(i:number,patch:Partial<Track>){
    const tracks=score.tracks.slice()
    tracks[i]={...tracks[i],...patch}
    const merge=('volume' in patch||'pan' in patch)?i+Object.keys(patch).join():''
    commit({...score,tracks},index,cursor,merge,true)
  }
  function updateBacking(patch:Partial<BackingTrack>){
    if(!score.backingTrack)return
    const backingTrack={...score.backingTrack,...patch}
    const keys=Object.keys(patch)
    const mixOnly=keys.every(k=>k==='volume'||k==='pan'||k==='muted'||k==='solo')
    const merge=('volume' in patch||'pan' in patch||'framePadding' in patch)?'bt-'+keys.join():''
    commit({...score,backingTrack},index,cursor,merge,mixOnly)
  }
  function removeBacking(){
    const next={...score}
    delete next.backingTrack
    commit(next,index,cursor)
    setToast('已移除音频轨')
  }
  async function importAudio(blob:File){
    setBusy(true)
    stop()
    try{
      const uploaded=await api.uploadAudio(blob)
      const prev=score.backingTrack
      const backingTrack:BackingTrack={
        id:uploaded.id,
        audioUrl:uploaded.audioUrl,
        name:uploaded.name,
        originalName:uploaded.originalName,
        mimeType:uploaded.mimeType,
        size:uploaded.size,
        enabled:true,
        muted:false,
        solo:false,
        volume:prev?.volume??100,
        pan:prev?.pan??64,
        framePadding:prev?.framePadding??0,
        sampleRate:prev?.sampleRate??44100,
        semitones:prev?.semitones??0,
        cents:prev?.cents??0,
        syncPoints:prev?.syncPoints??[],
        useSyncPoints:prev?.useSyncPoints??!!(prev?.syncPoints?.length),
        hasAudio:true,
        missing:false,
        source:'local',
      }
      commit({...score,backingTrack},index,cursor)
      setToast('已导入音频轨：'+uploaded.name)
    }catch(e){setToast(message(e))}
    finally{setBusy(false)}
  }
  function edit(fn:(s:Score)=>void,sel=cursor){
    const next=clone(score)
    fn(next)
    commit(next,index,sel)
  }
  // Share untouched tracks and measures with history, including on large PDF imports.
  function changeBeat(fn:(b:Beat)=>void,sel=cursor,merge=''){
    const tracks=score.tracks.slice(),measures=track.measures.slice()
    const measure=measures[sel.measure]
    const beats=measure.beats.slice()
    const b=beats[sel.beat]?clone(beats[sel.beat]):rest({value:4})
    try{fn(b)}catch(e){setToast(message(e));return}
    beats[sel.beat]=b
    measures[sel.measure]={...measure,beats}
    tracks[index]={...track,measures}
    commit({...score,tracks},index,sel,merge)
  }
  function setFret(string:number,fret:number,merge=''){
    if(!track.tuning.length||track.isPercussion){
      setToast('请在下方键盘或鼓垫上选择音高')
      return
    }
    if(fret>track.fretCount||track.tuning[string-1]+track.capo+fret>127){
      setToast('品格超出当前乐器音域')
      return
    }
    changeBeat(b=>{
      b.notes=b.notes.filter(n=>n.string!==string)
      b.notes.push(noteForFret(track,string,fret))
      b.isRest=false
    },{...cursor,string},merge)
    focus()
  }
  function pitch(midi:number,add=false,sel=cursor,adjust?:Note){
    const beat=track.measures[sel.measure].beats[sel.beat]
    const replace=adjust??beat?.notes.find(n=>n.string===sel.string)??beat?.notes[0]
    const others=beat?.notes.filter(n=>add||n!==replace)??[]
    const next=noteAtPitch(track,midi,others,adjust?.string)
    if(!next){setToast('当前调弦下没有可用琴弦容纳该音高');return}
    changeBeat(b=>{
      if(adjust) Object.assign(next,{effect:adjust.effect,velocity:adjust.velocity,type:adjust.type==='tie'?'normal':adjust.type})
      b.isRest=false
      b.notes=[...others,next]
    },{...sel,string:next.string})
    focus()
  }
  function shiftPitch(amount:number){
    if(!note){setToast('请先选中一个音符');return}
    pitch(note.midi+amount,false,cursor,note)
  }
  function toggle(id:string){
    const pos=moveCursor(track,cursor,-1,0)
    const previous=cursor.measure||cursor.beat?track.measures[pos.measure].beats[pos.beat]:undefined
    changeBeat(b=>toggleTechnique(b,b.notes.find(n=>n.string===cursor.string)??b.notes[0],id,previous))
  }
  async function action(kind:string){
    const {measure,beat}=cursor
    switch(kind){
      case 'refinger':
        if(!track.tuning.length||track.isPercussion){setToast('请先选择弦乐音轨');return}
        setBusy(true)
        try{commit(await api.refinger(score,index));setToast('已重新计算最优指法')}
        catch(e){setToast(message(e))}
        finally{setBusy(false)}
        return
      case 'insertBeat':
        edit(s=>s.tracks[index].measures[measure].beats.splice(beat+1,0,rest(current?.duration??{value:4})),
          {...cursor,beat:beat+1})
        return
      case 'removeBeat':
        edit(s=>{
          const beats=s.tracks[index].measures[measure].beats
          beats.splice(beat,1)
          if(!beats.length) beats.push(rest({value:bar.meter.den}))
        })
        return
      case 'insert':
        edit(s=>{
          s.measures.splice(measure+1,0,{number:measure+2,keySignature:bar.key,timeSignature:bar.meter})
          for(const t of s.tracks) t.measures.splice(measure+1,0,emptyBar(measure+2,bar.meter))
          reorder(s)
        },{...cursor,measure:measure+1,beat:0})
        return
      case 'delete':
        if(score.measures.length>1)edit(s=>{
          s.measures.splice(measure,1)
          for(const t of s.tracks)t.measures.splice(measure,1)
          if(measure===0) Object.assign(s.meta,{keySignature:bars[1].key,timeSignature:bars[1].meter,tempo:bars[1].tempo})
          reorder(s)
        },{...cursor,beat:0})
        return
      case 'duplicate': {
        const t=clone(track)
        t.id=uid()
        t.name+=' 副本'
        t.channel=nextChannel(score,t.isPercussion)
        for(const m of t.measures)for(const b of m.beats)b.id=uid()
        commit({...score,tracks:[...score.tracks,t]},score.tracks.length)
        return
      }
      case 'deleteTrack':
        if(score.tracks.length>1)commit({...score,tracks:score.tracks.filter((_,i)=>i!==index)},Math.max(0,index-1))
        return
      default:dialog(kind as Modal)
    }
  }
  async function openFile(blob:File){
    setBusy(true)
    stop()
    try{
      const next=await api.open(blob,encoding)
      apply(next)
      if(next.backingTrack){
        if(next.backingTrack.missing){
          setToast('检测到音频轨引用，但原文件未嵌入，请在混音台手动关联本地音频。')
        }else{
          const syncCount=next.backingTrack.syncPoints?.length??0
          setToast('已加载内嵌音频轨：'+next.backingTrack.name+(syncCount>1?'（含 '+syncCount+' 个同步点）':''))
        }
      }
    }
    catch(e){setToast(message(e))}
    finally{setBusy(false)}
  }
  async function save(format:string){
    try{
      const data=await api.export(score,format,{trackIndex:index,encoding})
      download(data,safeName(score.meta.title)+'.'+(format==='jianpu'?'txt':format))
      setToast('已导出 '+format.toUpperCase())
    }catch(e){setToast(message(e))}
  }
  function inputDigit(value:number,add=false){
    if(mode==='jianpu'||mode==='staff'||!track.tuning.length){
      if(value===0)toggle('rest')
      else if(value<=7)pitch(degreePitch(track,bar.key,value),add)
      return
    }
    const now=Date.now(),last=lastDigit.current
    const key=[track.id,cursor.measure,cursor.beat,cursor.string].join('/')
    const two=last.key===key && now-last.at<650 && last.value*10+value<=track.fretCount
    setFret(cursor.string,two?last.value*10+value:value,'fret'+key+(two?last.at:now))
    lastDigit.current={at:two?0:now,key,value}
  }

  useEffect(()=>{
    const key=(event:KeyboardEvent)=>{
      if(modal||busy||editable(event.target)||event.isComposing||event.altKey)return
      const k=event.key.toLowerCase()
      if(event.ctrlKey||event.metaKey){
        if(!['s','o','c','v','y','z','1'].includes(k))return
        event.preventDefault()
        if(k==='1')setTools(v=>!v)
        if(k==='s')void save('json')
        if(k==='o')file.current?.click()
        if(k==='z'||k==='y')restore(k==='y'||event.shiftKey)
        if(k==='c'&&current){clipboard.current={beat:current,source:track};setToast('已复制当前拍')}
        if(k==='v'&&clipboard.current){
          const clip=clipboard.current
          changeBeat(b=>{
            for(const field of Object.keys(b)) Reflect.deleteProperty(b,field)
            Object.assign(b,copyForTrack(clip.beat,clip.source,track))
          })
        }
        return
      }
      if(k==='tab'&&event.target!==canvas.current&&event.target!==document.body)return
      if(event.target instanceof HTMLButtonElement && event.target.matches(':focus-visible') && k==='enter')return
      if(k===' ')void transport()
      else if(k==='enter'||k==='insert')void action(event.shiftKey?'insert':'insertBeat')
      else if(k==='arrowleft'||k==='arrowright'||k==='tab')select(moveCursor(track,cursor,k==='arrowleft'||k==='tab'&&event.shiftKey?-1:1,0))
      else if(k==='arrowup'||k==='arrowdown')select(moveCursor(track,cursor,0,k==='arrowup'?-1:1))
      else if(k==='home'||k==='end')select({...cursor,beat:0,measure:k==='home'?0:score.measures.length-1})
      else if(k==='delete'||k==='backspace'){
        if(event.shiftKey)void action('removeBeat')
        else changeBeat(b=>{
          const target=mode==='tab'?cursor.string:note?.string
          const pos=b.notes.findIndex(n=>n.string===target)
          if(pos>=0)b.notes.splice(pos,1)
          if(!b.notes.length)b.isRest=true
        })
      }
      else if(k==='#'||k===']'||(event.shiftKey && event.code==='Digit3'))shiftPitch(1)
      else if(/^\d$/.test(k))inputDigit(+k)
      else if(k==='+'||k==='='||k==="'")shiftPitch(12)
      else if(k==='-'||k===',')shiftPitch(-12)
      else if(k==='['||k==='b'&&mode==='jianpu')shiftPitch(-1)
      else if(mode==='staff'&&/^[a-g]$/.test(k)){
        const root=(track.jianpuBaseOctave??baseOctave(track.clef))+1
        const step='cdefgab'.indexOf(k)
        pitch(root*12+[0,2,4,5,7,9,11][step]+keyInfo(bar.key).alterations[step],event.shiftKey)
      }
      else if(k==='l')changeOptions({loop:!playOptions.loop})
      else if(k==='?'||k==='r'||k==='e')dialog(k==='?'?'help':k==='r'?'bar':'beat')
      else {
        const effect:Record<string,string>={'.':'dotted',t:'triplet',x:'dead',g:'ghost',h:'hammer',s:'slide',v:'vibrato',m:'palmMute'}
        if(!effect[k])return
        toggle(effect[k])
      }
      event.preventDefault()
    }
    window.addEventListener('keydown',key)
    return ()=>window.removeEventListener('keydown',key)
  })
  return {score,index,track,current,note,cursor,bars,bar,mode,view,chooseView,chooseTrack,select,apply,commit,updateTrack,
    updateBacking,removeBacking,importAudio,audioFile,
    setFret,pitch,changeBeat,toggle,action,playing,head,count,playOptions,changeOptions,stop,transport,modal,dialog,
    tools,setTools,canUndo:!!history.current.length,canRedo:!!future.current.length,restore,toast,busy,file,canvas,openFile,save,encoding,setEncoding}
}
