import {barMap,playOrder,timeAt,timeline,type Strike} from '../../services/timeline'
import type {Score} from '../../types/score'
import {measureDuration} from '../../utils/music'
import type {Focus} from '../settings'

export type Features={chroma:Float32Array,bassChroma?:Float32Array,onset:number,lowOnset:number,highOnset:number}
export function shiftChroma(c:Float32Array,semitones:number){
  const out=new Float32Array(12),shift=(Math.round(semitones)%12+12)%12
  for(let i=0;i<12;i++)out[(i+shift)%12]=c[i]
  return out
}
export type Frame=Features & {
  frameIndex:number, scoreSec1x:number, measure:number, beat:number, beatProgress:number, nominalBpm:number, q:number,beatsPerQuarter?:number
}
export function normalize(c:Float32Array) {
  const norm=Math.hypot(...c)
  if(norm>1e-8)for(let i=0;i<c.length;i++)c[i]/=norm
  return c
}
export function frameAt(frames:Frame[],sec:number){
  let lo=0,hi=frames.length
  while(lo+1<hi){
    const mid=(lo+hi)>>1
    if(frames[mid].scoreSec1x<=sec+1e-7)lo=mid
    else hi=mid
  }
  return frames[lo]
}

// Walk the same repeat, grace, tie and tempo plan that drives the synth.
// q is unfolded quarter time. Beat/progress are measured in printed meter units.
export function scoreFingerprint(score:Score,focus:Focus='balanced',plan=timeline(score),transposeSemitones=0):Frame[]{
  const bars=barMap(score)
  const strikes=plan.events.filter((e):e is Strike=>e.kind==='strike'&&e.note.velocity>0)
  const frames:Frame[]=[]
  let active:Strike[]=[],i=0,origin=0,total=0
  for(const measure of playOrder(score.measures)){
    const {marks,meter}=bars[measure]
    const length=Math.max(meter.num*4/meter.den,...score.tracks.map(t=>measureDuration(t.measures[measure].beats)))
    for(let q=0;q<length-1e-6;q+=.25){
      if(frames.length>=500000)throw Error('乐谱过长，请分段导入')
      const time=timeAt(marks,q,1),sec=origin+time.seconds
      const step=60/time.bpm*.25
      const beat=q*meter.den/4
      const chroma=new Float32Array(12),bassChroma=new Float32Array(12)
      let low=0,high=0
      while(i<strikes.length&&strikes[i].at<=sec+step*.45)active.push(strikes[i++])
      active=active.filter(e=>sec-e.at<e.duration+.28)
      for(const e of active){
        const t=score.tracks[e.index],m=e.note.midi,age=Math.max(0,sec-e.at)
        const drum=t.isPercussion||t.channel===9
        const bass=drum?m===35||m===36:t.instrument>=32&&t.instrument<40||m<47
        const weight=(focus==='rhythm'?(drum?2:.4):focus==='balanced'?1:
          (focus==='bass')===bass?1.8:.45)*e.note.velocity/110
        const attack=weight*Math.exp(-age/(step*.46))
        if(bass)low+=attack
        else high+=attack
        if(drum||e.note.type==='dead')continue
        const value=weight*Math.exp(-Math.max(0,age-e.duration)*14)
        // Second harmonic folds to the root, third to the fifth.
        chroma[m%12]+=value*1.24
        if(bass)bassChroma[m%12]+=value
        chroma[(m+7)%12]+=value*.18
      }
      frames.push({measure,beat:Math.floor(beat),beatProgress:beat%1,q:total+q,beatsPerQuarter:meter.den/4,
        frameIndex:frames.length,scoreSec1x:sec,nominalBpm:time.bpm,chroma:normalize(transposeSemitones?shiftChroma(chroma,transposeSemitones):chroma),
        bassChroma:normalize(transposeSemitones?shiftChroma(bassChroma,transposeSemitones):bassChroma),
        onset:Math.tanh(low+high),lowOnset:Math.tanh(low),highOnset:Math.tanh(high)})
    }
    total+=length
    origin+=timeAt(marks,length,1).seconds
  }
  if(!frames.length)throw Error("乐谱没有可播放的小节")
  return frames
}
