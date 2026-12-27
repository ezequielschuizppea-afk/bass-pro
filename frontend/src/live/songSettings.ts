import type {BackingTrack,Score,SyncPoint} from '../types/score'
import {mergeSettings,type Settings} from './settings'
import {GP_AUDIO_SAMPLE_RATE} from '../services/audioEngine'

export const songKey=(s:Score)=>'basspro.live.song.'+JSON.stringify([(s.meta.title||'').trim(),s.measures.length,s.meta.tempo])
type SongOptions=Pick<Settings,'initialRate'|'arrangementMode'|'transposeMode'|'transposeSemitones'|'referenceSource'>
type SongData={options:SongOptions,audio?:Pick<BackingTrack,'name'|'size'|'framePadding'|'syncPoints'|'useSyncPoints'>}
const opened=new WeakMap<Score,SongOptions>()
export function songOptions(s:Settings):SongOptions{
  const {initialRate,arrangementMode,transposeMode,transposeSemitones,referenceSource}=s
  return {initialRate,arrangementMode,transposeMode,transposeSemitones,referenceSource}
}
export function saveSong(score:Score,s:Settings,bt?:BackingTrack){
  const scale=GP_AUDIO_SAMPLE_RATE/(bt?.sampleRate||GP_AUDIO_SAMPLE_RATE)
  const data:SongData={options:songOptions(s),audio:bt&&{
    name:bt.originalName||bt.name,size:bt.size,framePadding:Math.round(bt.framePadding*scale),
    useSyncPoints:bt.useSyncPoints,syncPoints:bt.syncPoints?.map(p=>({...p,frameOffset:Math.round(p.frameOffset*scale)}))}}
  localStorage.setItem(songKey(score),JSON.stringify(data))
}
export function savedSong(score:Score):SongData|undefined{
  try{
    const data:SongData=JSON.parse(localStorage.getItem(songKey(score))||'null')
    const s=data.options
    if(!['strict','cover','jam'].includes(s.arrangementMode)||!['manual','auto'].includes(s.transposeMode)||
      !['score','hybrid','audio'].includes(s.referenceSource)||!Number.isInteger(s.transposeSemitones)||
      Math.abs(s.transposeSemitones)>12||!Number.isFinite(s.initialRate)||s.initialRate<.5||s.initialRate>1.8)return
    const b=data.audio
    const valid=(p:SyncPoint)=>Number.isInteger(p.bar)&&!!score.measures[p.bar]&&Number.isFinite(p.frameOffset)&&
      Number.isFinite(p.position)&&p.position>=0&&p.position<=1&&Number.isFinite(p.modifiedTempo)&&p.modifiedTempo>0
    if(b&&(!Number.isFinite(b.framePadding)||!Array.isArray(b.syncPoints)||!b.syncPoints.every(valid)))return
    return data
  }catch{return}
}
export function restoreAudio(score:Score,bt:BackingTrack){
  const b=savedSong(score)?.audio
  if(!b||b.name!==(bt.originalName||bt.name)||b.size&&bt.size&&b.size!==bt.size)return bt
  return {...bt,framePadding:b.framePadding,sampleRate:GP_AUDIO_SAMPLE_RATE,syncPoints:b.syncPoints,useSyncPoints:b.useSyncPoints}
}
export function settingsForSong(score:Score,s:Settings){
  const cached=opened.get(score)
  if(cached)return mergeSettings(s,cached)
  const saved=savedSong(score)
  if(saved&&score.backingTrack)score.backingTrack=restoreAudio(score,score.backingTrack)
  const result=mergeSettings(s,saved?.options??{})
  rememberSong(score,result)
  return result
}
export function rememberSong(score:Score,s:Settings){opened.set(score,songOptions(s))}
