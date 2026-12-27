import {api} from '../services/api'
import {isOfflineOrigin,openScoreOffline} from '../services/offline'
import {readGp7Offline} from '../services/offline/gpif'
import type {Score} from '../types/score'
import {playOrder} from '../services/timeline'
import {prepare} from './audio/prepare'
import {measureDuration} from '../utils/music'

async function local(file:File):Promise<Score>{
  if(/\.midi?$/i.test(file.name)){
    const {readMidi}=await import('./midi')
    return readMidi(file)
  }
  if(/\.(gp[345]|musicxml|xml|mxl)$/i.test(file.name)){
    const {importer,exporter}=await import('@coderline/alphatab/core')
    const score=importer.ScoreLoader.loadScoreFromBytes(new Uint8Array(await file.arrayBuffer()))
    const gp=new exporter.Gp7Exporter().export(score)
    return readGp7Offline(new Uint8Array(gp).buffer,file.name)
  }
  return openScoreOffline(file)
}

export async function importScore(file:File){
  let score:Score
  if(isOfflineOrigin())score=await local(file)
  else {
    try{score=await api.open(file)}
    catch(e){if(!(e instanceof TypeError))throw e;score=await local(file)}
  }
  if(!score.tracks.length||!score.measures.length||!score.meta?.tempo||
    score.tracks.some(t=>t.measures.length!==score.measures.length))throw Error('曲谱缺少声部或小节')
  const order=playOrder(score.measures)
  let frames=0
  for(const i of order){
    frames+=Math.max(4,...score.tracks.map(t=>measureDuration(t.measures[i].beats)))*4
    if(frames>480000)throw Error('乐谱过长，请分段导入')
  }
  // A project can contain expired server IDs or blob URLs from another session.
  if(/\.json$/i.test(file.name)&&score.backingTrack){
    const bt=score.backingTrack
    if(isOfflineOrigin()||!/^\/api\/audio\/[a-zA-Z0-9_-]+$/.test(bt.audioUrl||'')){
      delete bt.audioUrl
      bt.missing=true
    }
  }
  prepare(score,"balanced")
  return score
}
