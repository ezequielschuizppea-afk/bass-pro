import type {BackingTrack,Score,SyncPoint} from '../../types/score'
import {barMap,playOrder,timeAt} from '../../services/timeline'
import {measureDuration,clamp} from '../../utils/music'

import {GP_AUDIO_SAMPLE_RATE} from '../../services/audioEngine'
export const sampleRate=GP_AUDIO_SAMPLE_RATE
export const paddingMs=(bt:BackingTrack)=>1000*bt.framePadding/(bt.sampleRate||sampleRate)
export const msToFrames=(ms:number,rate=sampleRate)=>Math.round(ms*rate/1000)

export function withPadding(bt:BackingTrack,ms:number):BackingTrack{
  const framePadding=msToFrames(clamp(ms,-3600000,3600000),bt.sampleRate)
  const delta=bt.framePadding-framePadding
  return {...bt,framePadding,syncPoints:bt.syncPoints?.map(p=>({...p,frameOffset:p.frameOffset+delta}))}
}

// Audio time at score zero is -framePadding / sampleRate. Points store
// absolute recording frames. Moving the whole recording translates every point.
export function alignmentGrid(score:Score){
  const bars=barMap({...score,backingTrack:undefined})
  const starts=bars.map(()=>[] as number[])
  const quarters=bars.map(()=>[] as number[])
  let q=0
  let origin=0
  for(const i of playOrder(score.measures)){
    const {marks,meter}=bars[i]
    starts[i].push(origin)
    quarters[i].push(q)
    const length=Math.max(meter.num*4/meter.den,...score.tracks.map(t=>measureDuration(t.measures[i].beats)))
    q+=length
    origin+=timeAt(marks,length,1).seconds
  }
  function seconds(p:SyncPoint){
    const b=bars[p.bar],start=starts[p.bar]?.[p.barOccurrence||0]
    if(!b||start===undefined)return NaN
    return start+timeAt(b.marks,p.position*b.meter.num*4/b.meter.den,1).seconds
  }
  function points(bt:BackingTrack){
    return (bt.syncPoints||[]).map(p=>({score:seconds(p),audio:p.frameOffset/(bt.sampleRate||sampleRate)}))
      .filter(p=>Number.isFinite(p.score)&&Number.isFinite(p.audio)).sort((a,b)=>a.score-b.score)
  }
  function recompute(bt:BackingTrack){
    const ordered=(bt.syncPoints??[]).filter(p=>Number.isFinite(seconds(p))&&Number.isFinite(p.frameOffset))
      .sort((a,b)=>seconds(a)-seconds(b))
    const syncPoints=ordered.map((p,i)=>{
      const b=bars[p.bar],next=ordered[i+1]
      const pos=(v:SyncPoint)=>quarters[v.bar][v.barOccurrence||0]+v.position*bars[v.bar].meter.num*4/bars[v.bar].meter.den
      const originalTempo=timeAt(b.marks,p.position*b.meter.num*4/b.meter.den,1).bpm
      const modifiedTempo=next&&next.frameOffset>p.frameOffset?
        60*(pos(next)-pos(p))*(bt.sampleRate||sampleRate)/(next.frameOffset-p.frameOffset):originalTempo
      return {...p,originalTempo,modifiedTempo}
    })
    return {...bt,syncPoints}
  }
  function remove(bt:BackingTrack,index:number){
    return recompute({...bt,syncPoints:bt.syncPoints?.filter((_,i)=>i!==index)})
  }
  function mark(bt:BackingTrack,bar:number,beat:number,audioSec:number,barOccurrence=0){
    const b=bars[bar]
    if(!b||!Number.isInteger(beat)||beat<0||beat>=b.meter.num||audioSec<0||!Number.isFinite(audioSec))throw Error('请选择有效的小节和拍数')
    const p:SyncPoint={bar,position:beat/b.meter.num,barOccurrence,
      frameOffset:Math.round(audioSec*(bt.sampleRate||sampleRate)),
      modifiedTempo:timeAt(b.marks,beat*4/b.meter.den,1).bpm}
    const sec=seconds(p)
    if(!Number.isFinite(sec))throw Error('该小节没有在反复记号中播放')
    const rest=(bt.syncPoints||[]).filter(other=>Math.abs(seconds(other)-sec)>1e-6)
    const next={...bt,useSyncPoints:true,syncPoints:[...rest,p].sort((a,b)=>a.frameOffset-b.frameOffset)}
    if(sec===0||(!rest.length&&!bt.framePadding))
      next.framePadding=Math.round(sec*(bt.sampleRate||sampleRate))-p.frameOffset
    const ordered=points(next)
    if(ordered.some((v,i)=>i?v.audio<=ordered[i-1].audio:v.score>0&&v.audio<=-paddingMs(next)/1000))
      throw Error('这个时间与已有打点顺序冲突，请先调整偏移或删除相邻点')
    return recompute(next)
  }
  function mapping(bt?:BackingTrack,initialRate=1){
    const anchors:{score:number,audio:number}[]=[]
    if(bt&&bt.useSyncPoints!==false){
      for(const p of points(bt)){
        const last=anchors[anchors.length-1]
        if(!last||(p.score>last.score&&p.audio>last.audio))anchors.push(p)
      }
    }
    const start=bt?-paddingMs(bt)/1000:0
    if(!anchors.length||anchors[0].score>0&&anchors[0].audio>start)anchors.unshift({score:0,audio:start})
    function segment(t:number,key:'score'|'audio'){
      let lo=0,hi=anchors.length
      while(lo+1<hi){
        const mid=(lo+hi)>>1
        if(anchors[mid][key]<=t)lo=mid
        else hi=mid
      }
      const a=anchors[lo],b=anchors[lo+1]
      const slope=b&&t>=a[key]?(b.audio-a.audio)/(b.score-a.score):1/initialRate
      return {a,slope}
    }
    return {
      at(sec:number){
        const {a,slope}=segment(sec,'score')
        return {time:a.audio+(sec-a.score)*slope,slope}
      },
      scoreTime(audio:number){
        const {a,slope}=segment(audio,'audio')
        return a.score+(audio-a.audio)/slope
      }
    }
  }
  return {bars,starts,seconds,mark,remove,recompute,mapping}
}
export type Alignment=ReturnType<ReturnType<typeof alignmentGrid>['mapping']>
