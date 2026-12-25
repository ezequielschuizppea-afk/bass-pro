import {useEffect,useState} from 'react'
import {Copy,Download,Printer} from 'lucide-react'
import type {Presets,Score} from '../types/score'
import {api} from '../services/api'
import {download,measureDuration,safeName} from '../utils/music'
import {barMap} from '../services/timeline'
import ScoreCanvas from './ScoreCanvas'
import Dialog from './Dialog'

interface Props{score:Score;trackIndex:number;presets:Presets;onClose:()=>void;onOpen:(s:Score)=>void}

export default function JianpuModal({score,trackIndex,presets,onClose,onOpen}:Props){
  const [input,setInput]=useState(true)
  const [text,setText]=useState(presets.jianpuExamples[0]?.text??'')
  const [preset,setPreset]=useState(presets.jianpuExamples[0]?.preset??'bass_4_std')
  const [preview,setPreview]=useState<Score>()
  const [output,setOutput]=useState('')
  const [key,setKey]=useState(score.meta.keySignature)
  const [message,setMessage]=useState('')
  const [error,setError]=useState('')
  const [pending,setPending]=useState(true)
  const [saving,setSaving]=useState(false)
  const track=score.tracks[trackIndex]

  useEffect(()=>{
    const controller=new AbortController()
    const signal=controller.signal
    setPending(true)
    setMessage('')
    setError('')
    setPreview(undefined)
    setOutput('')
    if(input&&!text.trim()){
      setPending(false)
      return
    }
    const timer=setTimeout(async()=>{
      try{
        if(input){
          const parsed=await api.jianpuToScore(text,{presetKey:preset},signal)
          if(!signal.aborted)setPreview(parsed)
        }else{
          const converted=await api.jianpuFromScore(score,trackIndex,key,signal)
          if(!signal.aborted)setOutput(converted.text)
        }
      }catch(e){
        if(!signal.aborted)setError(e instanceof Error?e.message:String(e))
      }finally{
        if(!signal.aborted)setPending(false)
      }
    },input?240:0)
    return ()=>{clearTimeout(timer);controller.abort()}
  },[input,text,preset,key,score,trackIndex])

  async function saveGtp(){
    if(!preview)return
    setSaving(true)
    try{download(await api.export(preview,'gp5'),safeName(preview.meta.title)+'.gp5')}
    catch(e){setError(e instanceof Error?e.message:String(e))}
    finally{setSaving(false)}
  }
  async function copy(){
    try{await navigator.clipboard.writeText(output); setMessage('已复制到剪贴板')}
    catch{setError('请选中文本后按 Ctrl+C 复制。')}
  }
  const review=preview?barMap(preview).flatMap(({meter},i)=>{
    const beats=preview.tracks[0].measures[i].beats
    return Math.abs(measureDuration(beats)-4*meter.num/meter.den)>.001?[i+1]:[]
  }):[]
  return <Dialog title="简谱工坊" section="简谱 ⇄ 五线谱" onClose={onClose} wide>
    <nav className="switch">
      <button aria-pressed={input} onClick={()=>setInput(true)}>简谱转曲谱</button>
      <button aria-pressed={!input} disabled={track.isPercussion} onClick={()=>setInput(false)}>当前音轨转简谱</button>
    </nav>
    {input?<div className="studio-grid">
      <div className="notation-input">
        <label>目标乐器<select value={preset} onChange={e=>setPreset(e.target.value)}>
          {Object.entries(presets.tuningPresets).filter(([id])=>id!=='drums').map(([id,v])=>
            <option key={id} value={id}>{v.label}</option>)}
        </select></label>
        <label>简谱文本<textarea aria-label="简谱输入" spellCheck={false} value={text}
          onChange={e=>{setPending(true);setText(e.target.value)}} placeholder="在此输入简谱记号"/></label>
        <label>载入示例<select value="" onChange={e=>{
          const example=presets.jianpuExamples[+e.target.value]
          setText(example.text)
          setPreset(example.preset)
        }}><option disabled value="">选择内置示例</option>
          {presets.jianpuExamples.map((e,i)=><option key={e.id} value={i}>{e.name}</option>)}</select></label>
        <p>使用 1–7 表示音级，0 表示休止，# / b 表示升降号，' / , 表示高低八度，_ 表示减时线（八分音符）。
        (1 3 5) 表示和弦，. 表示附点，~ 表示延音线，- 表示增时线，{'{'}词{'}'} 表示歌词。</p>
      </div>
      <div className="preview-pane">
        <div className="pane-header"><h3>实时预览</h3>{preview&&<span>共 {preview.measures.length} 小节 · {preview.meta.tempo} BPM</span>}</div>
        <div className="jianpu-preview">{preview?<ScoreCanvas compact score={preview} trackIndex={0} view="all"/>:
          <div className="empty">{pending?'正在生成预览…':'请输入简谱以预览五线谱与六线谱'}</div>}</div>
        {!!review.length&&<p className="warning">请检查以下小节拍数：{review.slice(0,12).join(', ')}{review.length>12?'…':''}</p>}
      </div>
    </div>:<div className="output-pane">
      <div className="pane-header"><h3>{track.name}</h3>
        <label>首调调号<select aria-label="目标调号" value={key} onChange={e=>setKey(e.target.value)}>
          {Object.entries(presets.keySignatures).filter(([id])=>id.includes('Major')).sort(([,a],[,b])=>a.tonic-b.tonic)
            .map(([id,v])=><option key={id} value={id}>1={v.jianpu}</option>)}
        </select></label>
      </div>
      <textarea aria-label="简谱输出" readOnly spellCheck={false} value={output}/>
      <pre className="print-text">{output}</pre>
    </div>}
    {error&&<div className="error" role="alert">{error}</div>}
    <footer>
      <button onClick={onClose}>关闭</button><span role="status">{message}</span><div className="spacer"/>
      {input?<><button className="secondary" disabled={saving||pending||!preview} onClick={saveGtp}><Download size={15}/> 导出 .gp5</button>
        <button className="primary" disabled={pending||!preview} onClick={()=>preview&&onOpen(preview)}>在编辑器中打开</button></>:
        <><button disabled={!output} onClick={copy}><Copy size={14}/> 复制</button>
          <button disabled={!output} onClick={()=>window.print()}><Printer size={14}/> 打印</button>
          <button className="primary" disabled={!output} onClick={()=>download(output,safeName(score.meta.title+' - '+track.name)+'.txt')}>
            <Download size={14}/> 下载 .txt</button></>}
    </footer>
  </Dialog>
}
