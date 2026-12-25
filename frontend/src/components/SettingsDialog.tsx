import {useState,type FormEvent} from 'react'
import type {Presets,Score,Selection} from '../types/score'
import {api} from '../services/api'
import {barMap} from '../services/timeline'
import {clone,meters,meterText} from '../utils/music'
import {makeTrack,origin,rest,setSignatures,setTempo} from '../utils/editor'
import Dialog from './Dialog'

const labels={
  new:'新建曲谱',add:'新增音轨',track:'音轨设置',beat:'节拍详情',bar:'小节设置',
  transpose:'移调',help:'快捷键一览'
}
export type Settings=keyof typeof labels
interface Props{
  kind:Settings;score:Score;trackIndex:number;selection:Selection;presets:Presets;onClose:()=>void
  onApply:(score:Score,index:number,selection:Selection)=>void
}
const shortcuts=[
  ['Ctrl+1','展开 / 收起左侧记谱工具栏'],
  ['Space','从光标处播放 / 暂停'],['← → / Tab','上一拍 / 下一拍'],
  ['↑ ↓','切换琴弦'],['0–9','TAB 模式下输入品格数字'],['A–G','五线谱模式下输入音高'],
  ['1–7 / 0','简谱模式下输入音级或休止'],['+ − / # b','简谱升降八度 / 升降半音'],
  ['[ / ]','降低 / 升高一个半音'],
  ['Shift + 点击','在键盘上叠加和弦音'],['Enter / Shift + Enter','插入节拍 / 新增小节'],
  ['Delete / Shift + Delete','删除音符 / 删除节拍'],['. / T','附点 / 三连音'],
  ['E','节拍详情（五线谱输入时请点工具栏的“详情”）'],['R','小节设置'],
  ['Ctrl+C / V','复制 / 粘贴当前拍'],['Ctrl+Z / Y','撤销 / 重做'],
  ['Ctrl+O / S','打开文件 / 保存 JSON 项目'],['L','从光标处循环播放'],['?','显示快捷键说明']
]
export default function SettingsDialog({kind,score,trackIndex,selection,presets,onApply,onClose}:Props){
  const [busy,setBusy]=useState(false),[error,setError]=useState('')
  const {measure,beat,string}=selection
  const track=score.tracks[trackIndex], bar=score.measures[measure]
  const current=track.measures[measure].beats[beat]
  const note=current?.notes.find(n=>n.string===string)??current?.notes[0]
  const context=barMap(score)[measure]
  const initialMeter=kind==='new'?'4/4':meterText(context.meter)
  async function submit(event:FormEvent<HTMLFormElement>){
    event.preventDefault()
    const data=new FormData(event.currentTarget)
    const str=(field:string)=>String(data.get(field)??'').trim()
    const num=(field:string)=>Number(str(field))
    const enabled=(field:string)=>data.has(field)
    setBusy(true)
    setError('')
    try{
      let next=kind==='new'||kind==='transpose'?score:kind==='add'?{...score,tracks:score.tracks.slice()}:clone(score)
      let index=trackIndex, cursor=selection
      const t=next.tracks[index]
      if(kind==='new'){
        next=await api.newScore({title:str('title'),presetKey:str('preset'),bars:num('bars'),
          tempo:num('tempo'),keySignature:str('key'),timeSignature:str('meter')})
        next.meta.artist=str('artist')
        index=0
        cursor=origin
      }
      if(kind==='add'){
        next.tracks.push(makeTrack(next,presets.tuningPresets[str('preset')]))
        index=next.tracks.length-1
        cursor={measure,beat:0,string:1}
      }
      if(kind==='transpose'){
        next=await api.transpose(score,num('semitones'),enabled('all')?undefined:trackIndex)
      }
      if(kind==='track'){
        t.name=str('name')||t.name
        t.color=str('color')
        if(!t.isPercussion){
          t.instrument=num('instrument')
          if(t.tuning.length){
            const tuning=str('tuning').split(/[\s,]+/).map(Number)
            if(!str('tuning')||tuning.length>8||tuning.some(n=>!Number.isInteger(n)||n<0||n>127)) throw Error('请输入 1–8 个 0–127 范围内的 MIDI 音高')
            const retune=tuning.join()!==t.tuning.join()||t.capo!==num('capo')||t.fretCount!==num('frets')
            t.capo=num('capo')
            t.fretCount=num('frets')
            if(retune) next=await api.refinger(next,index,tuning)
          }
        }
      }
      if(kind==='beat'){
        const beats=t.measures[measure].beats
        const b=beats[beat]??=rest({value:4})
        b.lyrics=str('lyrics')
        b.text=str('text')
        b.chord=str('chord')
        if(beat===0) setTempo(next,measure,num('tempo')||undefined)
        else if(num('tempo')) b.tempo=num('tempo')
        else delete b.tempo
        if(note){
          const n=b.notes[current.notes.indexOf(note)]
          n.velocity=num('velocity')
          const fx=n.effect??={}
          if((fx.slide||'')!==str('slide')){
            fx.slide=str('slide')||null
            delete fx.slides
            delete fx.slideFlags
          }
          // Leave imported bend curves intact when editing unrelated fields.
          if(num('bend')!==(fx.bend?.semitones??0)||fx.bend&&fx.bend.type!==str('bendType')){
            fx.bend=num('bend')?{type:str('bendType'),semitones:num('bend')}:null
          }
          fx.harmonic=str('harmonic')||null
        }
      }
      if(kind==='bar'){
        const [numBeats,den]=str('meter').split('/').map(Number)
        setSignatures(next,measure,str('key'),{num:numBeats,den})
        setTempo(next,measure,num('tempo')||undefined)
        const h=next.measures[measure]
        if(str('marker')) h.marker={title:str('marker'),color:bar.marker?.color||'#188d82'}
        else delete h.marker
        h.repeatOpen=enabled('open')
        h.repeatClose=num('repeat')
        h.repeatAlternative=Array.from({length:8},(_,i)=>enabled('pass'+i)?1<<i:0).reduce((a,b)=>a|b,0)
      }
      onApply(next,index,cursor)
    }catch(e){setError(e instanceof Error?e.message:String(e))}
    finally{setBusy(false)}
  }
  const tempo=kind==='bar'||beat===0?bar.tempo||track.measures[measure].beats[0]?.tempo:current?.tempo
  return <Dialog title={labels[kind]} section={['bar','beat'].includes(kind)?`第 ${measure+1} 小节 · 第 ${beat+1} 拍`:'Bass Pro'} onClose={onClose} busy={busy}>
    {kind==='help'?<div className="shortcuts">{shortcuts.map(([keys,label])=>
      <div key={keys}><kbd>{keys}</kbd><span>{label}</span></div>)}</div>:
    <form onSubmit={submit}>
      <div className="fields">
        {kind==='new'&&<>
          <label>曲名<input name="title" defaultValue="未命名曲谱" autoFocus/></label>
          <label>作者 / 乐队<input name="artist"/></label>
          <label>小节数<input type="number" required min="1" max="1000" name="bars" defaultValue="4"/></label>
        </>}
        {(kind==='add'||kind==='new')&&<label>乐器 / 调弦<select name="preset" defaultValue={kind==='new'?'bass_4_std':'guitar_6_std'}>
          {Object.entries(presets.tuningPresets).map(([id,p])=><option key={id} value={id}>{p.label}</option>)}
        </select></label>}
        {kind==='track'&&<>
          <div className="field-row">
            <label>音轨名称<input name="name" required defaultValue={track.name}/></label>
            <label>颜色<input name="color" type="color" defaultValue={track.color}/></label>
          </div>
          {!track.isPercussion&&<label>音色 (GM)<select name="instrument" defaultValue={track.instrument}>
            {presets.gmInstruments.map(p=><option key={p.program} value={p.program}>{p.program+1} · {p.name}</option>)}
          </select></label>}
          {!!track.tuning.length&&!track.isPercussion&&<>
            <label>调弦 (MIDI 音高，第 1 弦在前)<input name="tuning" defaultValue={track.tuning.join(', ')} required/></label>
            <div className="field-row">
              <label>变调夹 (品)<input type="number" name="capo" defaultValue={track.capo} min="0" max="24" required/></label>
              <label>品格数<input type="number" name="frets" defaultValue={track.fretCount} min="1" max="36" required/></label>
            </div>
            <p>修改调弦或变调夹会保持实际音高不变，并自动重新计算最优指法。</p>
          </>}
        </>}
        {kind==='transpose'&&<>
          <label>半音数<input autoFocus name="semitones" type="number" defaultValue={0} min="-48" max="48" required/></label>
          <label className="check"><input name="all" type="checkbox"/>应用到所有旋律音轨及调号</label>
        </>}
        {(kind==='new'||kind==='bar'||kind==='beat')&&<div className="field-row">
          <label>速度 (BPM)<input name="tempo" type="number" min={kind==='new'?20:1} max={kind==='new'?400:1000}
            required={kind==='new'} defaultValue={kind==='new'?120:tempo??(measure===0&&(kind==='bar'||beat===0)?score.meta.tempo:'')}
            placeholder={'继承 ('+context.tempo+')'}/></label>
          {kind!=='beat'&&<>
            <label>拍号<select name="meter" defaultValue={initialMeter}>
              {[...new Set([...meters,initialMeter])].map(m=><option key={m}>{m}</option>)}
            </select></label>
            <label>调号<select name="key" defaultValue={kind==='new'?'CMajor':context.key}>
              {Object.entries(presets.keySignatures).map(([k,v])=><option key={k} value={k}>{v.label}</option>)}
            </select></label>
          </>}
        </div>}
        {kind==='bar'&&<>
          <p>调号与拍号从当前小节起生效，直至下次变更；已有音符保持原有时值。</p>
          <label>段落标记<input name="marker" defaultValue={bar.marker?.title} placeholder="如 Intro、主歌、副歌"/></label>
          <div className="field-row">
            <label className="check"><input name="open" type="checkbox" defaultChecked={bar.repeatOpen}/>反复开始 (|:)</label>
            <label>反复结束 (:|)<select name="repeat" defaultValue={bar.repeatClose||0}>
              <option value="0">无</option>{Array.from({length:31},(_,i)=><option key={i} value={i+2}>共 {i+2} 遍</option>)}
            </select></label>
          </div>
          <h3>跳房子 (交替结尾)</h3>
          <div className="passes">{Array.from({length:8},(_,i)=><label key={i}>
            <input name={'pass'+i} type="checkbox" defaultChecked={!!((bar.repeatAlternative||0)&(1<<i))}/>{i+1}
          </label>)}</div>
        </>}
        {kind==='beat'&&<>
          <div className="field-row"><label>和弦名<input name="chord" defaultValue={current?.chord}/></label>
            <label>歌词音节<input name="lyrics" defaultValue={current?.lyrics}/></label></div>
          <label>文字标注<input name="text" defaultValue={current?.text}/></label>
          {note&&<>
            <div className="field-row">
              <label>力度<input type="number" min="1" max="127" name="velocity" required defaultValue={note.velocity}/></label>
              <label>泛音<select name="harmonic" defaultValue={note.effect?.harmonic||''}>
                <option value="">无</option><option value="natural">自然泛音</option><option value="artificial">人工泛音</option><option value="pinch">击弦泛音</option><option value="tap">点弦泛音</option>
              </select></label>
              <label>滑音<select name="slide" defaultValue={note.effect?.slide||''}>
                <option value="">无</option><option value="shift">滑动</option><option value="legato">连奏滑音</option><option value="inBelow">上滑进入</option><option value="inAbove">下滑进入</option><option value="outDown">下滑离开</option><option value="outUp">上滑离开</option>
              </select></label>
            </div>
            <div className="field-row">
              <label>推弦 (半音)<input name="bend" type="number" min="0" max="12" step=".25" defaultValue={note.effect?.bend?.semitones||0}/></label>
              <label>推弦类型<select name="bendType" defaultValue={note.effect?.bend?.type}>
                <option value="bend">推弦</option><option value="prebend">预推</option><option value="release">放弦</option>
              </select></label>
            </div>
          </>}
        </>}
      </div>
      {error&&<div className="error" role="alert">{error}</div>}
      <footer><button type="button" disabled={busy} onClick={onClose}>取消</button><div className="spacer"/>
        <button type="submit" className="primary" disabled={busy}>{kind==='new'?'创建曲谱':kind==='add'?'添加音轨':'应用'}</button></footer>
    </form>}
  </Dialog>
}
