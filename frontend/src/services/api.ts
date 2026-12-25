import type {BackingTrack, Meter, Presets, Score} from '../types/score'
import {createLocalAudioOffline, exportJsonOffline, isOfflineOrigin, openScoreOffline} from './offline'
import {localizePresets} from './presetLabels'

export interface Diagnostic {
  bar:number; page?:number; track?:number; notes?:number; events?:number; confidence?:number
  rhythm?:Repair; meter?:Meter|number|string; warnings?:string[]
}
interface Repair {bar:number; track?:number; status:string; before:number; after:number|null; meter:number}
export interface Report {
  dialect:string; pages:number; bars?:number; notes?:number; title?:string; key?:string
  tempo?:number; meter?:Meter; instrument?:string; strings?:number; confidence?:number
  warnings?:(string|{bar?:number;message:string})[]; unresolvedBars?:number[]
  rhythmRepairs?:Repair[]; barDiagnostics?:Diagnostic[]
  verification?:{mismatches:number|null;notes?:number;error?:string;checks?:string[]
    details?:{kind:string;bar?:number;beat?:number;track?:number;message?:string}[]}
}
export type Analysis=Report & {sessionId:string}
export type Conversion={score:Score;report:Report}

const errorLabels: Record<string,string> = {
  'Enter Jianpu notation':'请输入简谱。',
  'No Jianpu notes or rests found':'未找到简谱音符或休止符。',
  'Expected Jianpu text up to 500000 characters':'简谱文本最多可输入 500000 个字符。',
  'Unclosed lyric':'歌词缺少右花括号 “}”。',
  'Invalid tuplet':'请检查连音的时值比例。',
  'Invalid base octave':'基准八度必须在 −1 到 9 之间。',
  'Chord too large':'和弦包含的音符过多。',
  'Too many beats in one bar':'单个小节内的节拍数过多。',
  'Too many bars':'小节数过多。',
  'Tempo must be 1–1000 BPM':'速度必须在 1 到 1000 BPM 之间。',
  'The uploaded score is empty':'曲谱文件为空，请选择其他文件。',
  'Unsupported score format':'不支持此曲谱格式。',
  'Expected a JSON score object':'请选择有效的 Bass Pro 项目文件。',
  'Invalid score archive':'无法读取曲谱压缩包，请检查文件是否完整。',
  'PDF session expired. Please upload the PDF again.':'PDF 会话已过期，请重新上传文件。',
}

function requestMessage(url:string, message:string){
  if(Object.hasOwnProperty.call(errorLabels,message))return errorLabels[message]
  if(url==='/api/score/open'){
    const position=/line (\d+) column (\d+) \(char \d+\)$/.exec(message)
    if(position)return 'JSON 项目格式错误，请检查第 '+position[1]+' 行第 '+position[2]+' 列。'
  }
  if(url==='/api/pdf/analyze'&&message.startsWith('Cannot read PDF.'))
    return '无法读取 PDF，请检查文件是否完整或需要密码。'
  return message
    .replace(/^Bar (\d+): invalid notation near (.*)$/, '第 $1 小节的 $2 附近有无法识别的简谱记号。')
    .replace(/^Invalid chord tone: (.*)$/, '无法识别和弦中的音符 $1。')
    .replace(/^Unsupported duration: (.*)$/, '不支持时值 $1。')
    .replace(/^Unknown Jianpu key: (.*)$/, '无法识别调号 $1。')
    .replace(/^Invalid meter (.*)$/, '请检查拍号 $1。')
}

async function request(url:string,options?:RequestInit){
  const response=await fetch(url,options)
  if(!response.ok){
    const detail=await response.json().catch(()=>null)
    throw new Error(requestMessage(url,detail?.error||'请求失败（HTTP '+response.status+'）'))
  }
  return response
}
const post=(body:unknown)=>({method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
async function json<T>(url:string,body?:unknown,signal?:AbortSignal):Promise<T>{
  return (await request(url,{...body===undefined?{}:post(body),signal})).json()
}
async function upload<T>(url:string,file:File,encoding?:string):Promise<T>{
  const form=new FormData()
  form.append('file',file)
  if(encoding) form.append('encoding',encoding)
  return (await request(url,{method:'POST',body:form})).json()
}
export const api={
  presets:()=>json<Presets>('/api/presets').then(localizePresets),
  demo:()=>json<Score>('/api/demo'),
  newScore:(options:unknown)=>json<Score>('/api/score/new',options),
  open:(file:File,encoding?:string)=>isOfflineOrigin()?openScoreOffline(file):upload<Score>('/api/score/open',file,encoding),
  uploadAudio:(file:File)=>isOfflineOrigin()?createLocalAudioOffline(file):upload<BackingTrack>('/api/audio/upload',file),
  refinger:(score:Score,trackIndex:number,tuning?:number[])=>json<Score>('/api/score/refinger',{score,trackIndex,tuning}),
  transpose:(score:Score,semitones:number,trackIndex?:number)=>json<Score>('/api/score/transpose',{score,semitones,trackIndex}),
  analyze:(file:File)=>upload<Analysis>('/api/pdf/analyze',file),
  convert:(sessionId:string,overrides:unknown)=>json<Conversion>('/api/pdf/convert',{sessionId,overrides}),
  close:(id:string)=>fetch('/api/pdf/session/'+encodeURIComponent(id),{method:'DELETE',keepalive:true}).catch(()=>{}),
  preview:(id:string,page:number)=>'/api/pdf/preview/'+encodeURIComponent(id)+'/'+page,
  jianpuToScore:(text:string,options:object={},signal?:AbortSignal)=>json<Score>('/api/jianpu/to-score',{text,...options},signal),
  jianpuFromScore:(score:Score,trackIndex:number,targetKey:string,signal?:AbortSignal)=>
    json<{text:string}>('/api/jianpu/from-score',{score,trackIndex,targetKey},signal),
  export:async(score:Score,format:string,options:object={})=>{
    if(isOfflineOrigin()&&format.toLowerCase().replace(/^\./,'')==='json')return exportJsonOffline(score)
    return (await request('/api/score/export',post({score,format,...options}))).blob()
  }
}
