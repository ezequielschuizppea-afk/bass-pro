import {useEffect,useRef,useState} from 'react'
import {UploadCloud,ChevronLeft,ChevronRight,Download,ZoomIn,ZoomOut} from 'lucide-react'
import {api,type Analysis,type Conversion,type Diagnostic,type Report} from '../services/api'
import {download,meters,meterText,safeName} from '../utils/music'
import type {Presets,Score} from '../types/score'
import Dialog from './Dialog'
import ScoreCanvas from './ScoreCanvas'

interface Props{onClose:()=>void;onOpen:(s:Score)=>void;presets:Presets}
const percent=(n?:number)=>n==null?'—':Math.round(n*100)+'%'

// Keep the API's original diagnostics intact for file interchange and logs.
const pdfLabels:Record<string,string>={
  Bass:'贝斯',Guitar:'吉他',Piano:'钢琴',Ukulele:'尤克里里',Banjo:'班卓琴',
  staff:'五线谱',jianpu:'简谱',scanned:'扫描件',unknown:'未识别','ocr-tab':'OCR 六线谱','ocr-jianpu':'OCR 简谱',
  'track count':'音轨数','measure count':'小节数','track measure count':'音轨小节数','verification error':'回读校验错误',
  title:'曲名',timeSignature:'拍号',keySignature:'调号',tempo:'速度',tuning:'调弦',marker:'段落标记',
  repeatOpen:'反复开始',repeatClose:'反复结束',repeatAlternative:'交替结尾',
  'beat count':'节拍数','beat duration':'节拍时值','beat tempo':'节拍速度',rest:'休止',notes:'弦位、品位或音符类型',
  pitches:'音高',techniques:'演奏技法'
}
const pdfMessages:Record<string,string>={
  'GP5 stores this grace as a regular beat. Check the bar duration.':'GP5 将该倚音保存为占拍音符，请核对本小节时长。',
  'Reading embedded Emmentaler fonts requires fontTools.':'解析 LilyPond 内嵌字体需要安装 fontTools。',
  'Simultaneous voices share onsets. Check sustain lengths, grace notes and pickups.':'多个声部已按起音位置合并，请核对延音时长、装饰音和弱起小节。',
  'Compare inferred rhythms, effects, key signatures and ties with the source.':'请对照原谱核对节奏、演奏技法、调号和延音线。',
  'Check graphical octave dots, chord stacks and rhythm markings.':'请核对高低八度点、和弦叠音和节奏标记。',
  'Unmatched notehead. Check this rest against the printed staff.':'未匹配到符头，请对照原谱核实此处是否休止。',
  'Page images detected. Enable OCR for scanned numbered notation or TAB.':'检测到图像页面。若是扫描版简谱或六线谱，请启用 OCR 识别。',
  'No supported notation detected.':'未检测到支持的乐谱类型。',
  'No recognizable TAB systems found.':'未识别出六线谱。',
  'TAB frets are missing or outlined. Use a PDF with selectable fret numbers.':'品位数字缺失或已转为轮廓，请使用能选中品位数字的 PDF。',
  'No supported noteheads found in the five-line staff. Use a vector export with SMuFL glyphs or visible note outlines.':
    '未识别出五线谱符头。请使用含 SMuFL 字形或清晰音符轮廓的矢量 PDF。',
  'No reliable numbered notation. Include the 1=C key header or choose the key.':'无法可靠识别简谱。请在谱首注明 1=C 等调号，或手动选择调号。',
  'Unsupported PDF. Enable OCR for scanned numbered notation or TAB or use a vector export.':
    '无法识别此 PDF。若是扫描版简谱或六线谱，请启用 OCR 识别，或改用矢量 PDF。',
  'OCR confidence measures characters only. Check each bar against the scan.':'OCR 置信度仅反映字符识别结果，请对照扫描件逐小节核对。',
  'Scanned TAB. Verify all frets, meter and barlines. Durations are inferred from spacing. Techniques require manual review.':
    '这是扫描版六线谱，时值根据间距推算。请核对所有品位、拍号、小节线和演奏技法。',
  'Tempo must be 20–400 BPM.':'速度需在 20 至 400 BPM 之间。'
}
function pdfMessage(value:unknown){
  const message=value instanceof Error?value.message:String(value)
  return pdfMessages[message]??message
    .replace(/^No TAB read on page (\d+)\. Review the omitted page\.$/,'第 $1 页未识别出六线谱，已跳过，请手动核对。')
    .replace(/^Pitch (-?\d+) is outside the selected tuning\. Choose a different instrument\.$/,'音高 $1 超出当前调弦的音域，请选择其他乐器。')
    .replace(/^Track (\d+) has (\d+) strings\. Select a matching tuning\.$/,'第 $1 轨有 $2 根弦，请选择相同弦数的调弦。')
}

function Diagnostics({report,onJump}:{report:Report;onJump:(d:Diagnostic)=>void}){
  const [review,setReview]=useState(false)
  const verify=report.verification
  const rows=(report.barDiagnostics??[]).map(d=>{
    const rhythm=d.rhythm??report.rhythmRepairs?.find(r=>r.bar===d.bar&&(!r.track||r.track===d.track))
    const status=rhythm?.status||(report.unresolvedBars?.includes(d.bar)?'unresolved':'OK')
    return {...d,rhythm,status}
  })
  return <div className="diagnostics">
    {verify&&<div className={verify.mismatches===0?'verified':'warning'}>
      <strong>GP5 回读校验 · {verify.mismatches==null?'不可用':verify.mismatches+' 处不一致'}</strong>
      {verify.error?<p>{pdfMessage(verify.error)}</p>:<p>已写入并读回 {verify.notes} 个音符（含延音）。此校验仅检查文件读写一致性，识谱结果仍需人工核对。</p>}
      {verify.details?.slice(0,8).map((d,i)=><div key={i}>{pdfLabels[d.kind]??d.kind} {d.bar&&' · 第 '+d.bar+' 小节'} {d.message&&pdfMessage(d.message)}</div>)}
    </div>}
    {report.warnings?.map((w,i)=><p key={i} className="warning">
      {typeof w!=='string'&&w.bar?'第 '+w.bar+' 小节 · ':''}{pdfMessage(typeof w==='string'?w:w.message)}
    </p>)}
    {rows.length>0&&<>
      <div className="pane-header"><h3>各小节节奏诊断</h3>
        <label className="check"><input type="checkbox" checked={review} onChange={e=>setReview(e.target.checked)}/>仅看需复核</label></div>
      <table><thead><tr><th>小节</th><th>音符数</th><th>节奏 (♩)</th><th>置信度</th></tr></thead>
        <tbody>{rows.filter(d=>!review||d.status!=='OK'||(d.confidence??1)<.7).map((d,i)=>
          <tr key={i} className={d.status==='unresolved'?'problem':''}>
            <td><button title="跳转到对应原谱页" onClick={()=>onJump(d)}>{d.track&&d.track>1?'轨'+d.track+' · ':''}{d.bar}</button></td>
            <td>{d.notes??'—'}</td>
            <td>{d.rhythm?d.rhythm.before+' → '+(d.rhythm.after??'?')+' / '+d.rhythm.meter:d.status==='OK'?'正常':d.status==='repaired'?'已修复':'未解决'}
              {d.rhythm&&<small>{d.status==='repaired'?'已修复':d.status==='unresolved'?'未解决':d.status}</small>}</td>
            <td>{percent(d.confidence)}</td>
          </tr>)}</tbody>
      </table>
    </>}
  </div>
}

export default function PdfImportModal({onClose,onOpen,presets}:Props){
  const [data,setData]=useState<Analysis>()
  const [result,setResult]=useState<Conversion>()
  const [page,setPage]=useState(0)
  const [zoom,setZoom]=useState(100)
  const [busy,setBusy]=useState('')
  const [error,setError]=useState('')
  const [options,setOptions]=useState<Record<string,string|boolean|number>>({})
  const [preview,setPreview]=useState(false)
  const [track,setTrack]=useState(0)
  const original=useRef<HTMLDivElement>(null)
  const session=data?.sessionId
  useEffect(()=>()=>{if(session) void api.close(session)},[session])
  useEffect(()=>{original.current?.scrollTo(0,0)},[page])
  function change(key:string,value:string|boolean|number){
    const next={...options,[key]:value}
    if(value==='')delete next[key]
    setOptions(next)
    setResult(undefined)
    setPreview(false)
    setError('')
    setTrack(0)
  }
  async function analyze(file?:File){
    if(!file||busy)return
    setBusy('正在解析 PDF…')
    setError('')
    try{
      const info=await api.analyze(file)
      setData(info)
      setPage(0)
      setOptions({})
      setTrack(0)
      setResult(undefined)
      setZoom(100)
    }catch(e){setError(pdfMessage(e))}
    finally{setBusy('')}
  }
  async function convert(action:'check'|'save'|'open'){
    if(!data||busy)return
    setError('')
    setBusy('正在转换并校验…')
    try{
      const converted=result??await api.convert(data.sessionId,options)
      setResult(converted)
      if(action==='open') onOpen(converted.score)
      if(action==='save'){
        if(converted.report.verification?.mismatches!==0) throw Error('GP5 回读校验未通过，请先在编辑器中打开检查后再导出。')
        download(await api.export(converted.score,'gp5'),safeName(converted.score.meta.title)+'.gp5')
      }
    }catch(e){setError(pdfMessage(e))}
    finally{setBusy('')}
  }
  const report=result?.report??data
  return <Dialog section="PDF 转谱" title="导入 PDF 转谱" onClose={onClose} wide busy={!!busy}>
    {!data?<label className="drop-zone" onDragOver={e=>e.preventDefault()} onDrop={e=>{
      e.preventDefault();void analyze(e.dataTransfer.files[0])
    }}>
      <UploadCloud size={36}/><strong>拖入 PDF 或点击选择文件</strong><span>支持矢量六线谱 / 五线谱 / 简谱 · 最大 50 MB</span>
      <input type="file" disabled={!!busy} accept="application/pdf,.pdf" onChange={e=>{
        void analyze(e.target.files?.[0]);e.target.value=''
      }}/>
    </label>:<div className="pdf-layout">
      <div className="preview-pane">
        <div className="pane-header"><h3>原谱页面</h3>
          <button title="缩小" disabled={zoom<=75} onClick={()=>setZoom(zoom-25)}><ZoomOut size={15}/></button>
          <span>{zoom}%</span>
          <button title="放大" disabled={zoom>=300} onClick={()=>setZoom(zoom+25)}><ZoomIn size={15}/></button>
          <div className="spacer"/>
          <button title="上一页" disabled={!page} onClick={()=>setPage(page-1)}><ChevronLeft size={16}/></button>
          <span>{page+1} / {data.pages}</span>
          <button title="下一页" disabled={page>=data.pages-1} onClick={()=>setPage(page+1)}><ChevronRight size={16}/></button>
        </div>
        <div className="pdf-image" ref={original}>
          <img style={{width:zoom+'%'}} alt={'原谱第 '+(page+1)+' 页'} src={api.preview(data.sessionId,page)}
            onError={()=>setError('页面预览不可用，若会话已过期请重新选择该 PDF。')}/>
        </div>
      </div>
      <div className="pdf-review">
        <div className="pane-header">
          <h3>{report&&(pdfLabels[report.dialect]??report.dialect.toUpperCase())} · {report?.bars??'—'} 小节 · {report?.notes??'—'} 音符</h3>
          {result&&<button className="secondary" onClick={()=>setPreview(!preview)}>{preview?'返回诊断':'预览曲谱'}</button>}
        </div>
        {preview&&result?<><select aria-label="预览音轨" value={track} onChange={e=>setTrack(+e.target.value)}>
          {result.score.tracks.map((t,i)=><option key={i} value={i}>{t.name}</option>)}</select>
          <div className="jianpu-preview"><ScoreCanvas compact score={result.score} trackIndex={track} view="all"/></div></>:
        <div className="review-scroll">
          <p>{[report?.title,report?.instrument&&(pdfLabels[report.instrument]??report.instrument),report?.key&&presets.keySignatures[report.key]?.label,
            report?.meter?.num&&meterText(report.meter),report?.tempo&&report.tempo+' BPM',
            report?.confidence!=null&&'置信度 '+percent(report.confidence)].filter(Boolean).join(' · ')}</p>
          <fieldset disabled={!!busy}>
            <label>曲名<input placeholder={data.title||'自动识别'} value={String(options.title??'')} onChange={e=>change('title',e.target.value)}/></label>
            <label>乐器 / 调弦<select value={String(options.presetKey??'')} onChange={e=>change('presetKey',e.target.value)}>
              <option value="">自动识别</option>
              {Object.entries(presets.tuningPresets).filter(([id,v])=>id!=='drums'&&
                (!data.strings||v.tuning.length===data.strings||data.dialect==='jianpu'||data.dialect==='staff')).map(([id,v])=>
                <option value={id} key={id}>{v.label}</option>)}
            </select></label>
            <div className="field-row">
              <label>速度 (BPM)<input type="number" placeholder="自动" min={20} max={400} value={String(options.tempo??'')}
                onChange={e=>change('tempo',e.target.value===''?'':+e.target.value)}/></label>
              <label>拍号<select value={String(options.timeSignature??'')} onChange={e=>change('timeSignature',e.target.value)}>
                <option value="">自动</option>{meters.map(m=><option key={m}>{m}</option>)}</select></label>
              <label>调号<select value={String(options.keySignature??'')} onChange={e=>change('keySignature',e.target.value)}>
                <option value="">自动</option>{Object.entries(presets.keySignatures).map(([k,v])=><option key={k} value={k}>{v.label}</option>)}</select></label>
            </div>
            <label className="check"><input type="checkbox" checked={!!options.ocr} onChange={e=>change('ocr',e.target.checked)}/>对扫描版简谱或水平六线谱启用 OCR 识别</label>
            {!result&&<button className="secondary" onClick={()=>convert('check')}>转换并校验</button>}
          </fieldset>
          {report&&<Diagnostics report={report} onJump={d=>setPage(Math.max(0,Math.min(data.pages-1,(d.page??1)-1)))}/>}
        </div>}
      </div>
    </div>}
    {error&&<div className="error" role="alert">{error}</div>}
    <footer><button disabled={!!busy} onClick={onClose}>取消</button>
      {data&&<button disabled={!!busy} onClick={()=>{setData(undefined);setPreview(false);setError('')}}>更换 PDF</button>}
      <span role="status">{busy}</span><div className="spacer"/>
      <button className="secondary" disabled={!data||!!busy} onClick={()=>convert('save')}><Download size={14}/> 导出 .gp5</button>
      <button className="primary" disabled={!data||!!busy} onClick={()=>convert('open')}>在编辑器中打开</button>
    </footer>
  </Dialog>
}
