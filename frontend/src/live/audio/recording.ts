import type {Score} from '../../types/score'
import type {AudioFrame} from './audioFingerprint'
import type {Session} from './session'
import {prepare} from './prepare'
import {audioReference} from './audioFingerprint'

type Analysis={peaks:Float32Array,frames:AudioFrame[],duration:number}
const cache=new WeakMap<Score,{url:string,data:Analysis}>()

export function reference(session:Session){
  const {score,settings,tr}=session,frames=prepare(score,settings.listenFocus).frames
  const saved=cache.get(score)
  if(!saved||saved.url!==score.backingTrack?.audioUrl||settings.referenceSource==='score')return frames
  return audioReference(frames,saved.data.frames,tr.mapping,settings.referenceSource==='hybrid')
}

// Decode locally, even for online uploads. Never send microphone samples to the worker.
export function analyzeRecording(session:Session,refresh:()=>void){
  const {score}=session,url=score.backingTrack?.audioUrl
  const previous=cache.get(score)
  if(previous?.url!==url)cache.delete(score)
  session.analysis=undefined
  session.analysisStatus=''
  if(!url||score.backingTrack?.missing){refresh();return}
  function ready(data:Analysis){
    cache.set(score,{url:url!,data})
    session.analysis=data
    session.analysisStatus='原唱分析完成'
    session.rebuild()
    refresh()
  }
  if(previous?.url===url){ready(previous.data);return}
  const controller=new AbortController()
  let worker:Worker|undefined
  function failed(){
    worker?.terminate()
    if(controller.signal.aborted)return
    session.analysisStatus='无法分析波形，已改用谱面跟踪。可拖动播放器手动对齐，若无法播放请换用 WAV 或 MP3。'
    refresh()
  }
  async function run(){
    session.analysisStatus='正在分析原唱，暂用谱面跟踪…'
    refresh()
    const response=await fetch(url!,{signal:controller.signal})
    if(!response.ok)throw Error('音频不可用')
    const bytes=await response.arrayBuffer()
    const ctx=new OfflineAudioContext(1,1,16000)
    const buffer=await ctx.decodeAudioData(bytes)
    if(controller.signal.aborted)return
    const samples=buffer.getChannelData(0).slice()
    if(buffer.numberOfChannels>1){
      const right=buffer.getChannelData(1)
      for(let i=0;i<samples.length;i++)samples[i]=(samples[i]+right[i])*.5
    }
    worker=new Worker(new URL('./analysis.worker.ts',import.meta.url),{type:'module'})
    worker.onerror=e=>{e.preventDefault();failed()}
    worker.onmessage=e=>{
      worker?.terminate()
      if(!controller.signal.aborted)ready(e.data)
    }
    worker.postMessage({samples,sampleRate:buffer.sampleRate},[samples.buffer])
  }
  void run().catch(failed)
  return ()=>{controller.abort();worker?.terminate()}
}
export type {Analysis}
