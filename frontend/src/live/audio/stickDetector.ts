import {defaults} from '../settings'
import type {Observation} from './liveListener'

export function median(values:number[]){
  const sorted=values.slice().sort((a,b)=>a-b),i=sorted.length>>1
  return sorted.length%2?sorted[i]:(sorted[i-1]+sorted[i])/2
}
export class StickDetector{
  private hits:number[]=[]
  private pending?:{time:number,db:number}
  private last=-Infinity
  count=0
  get detecting(){return !!this.pending||this.count>0}
  bpm=0
  reset(){this.hits=[];this.count=this.bpm=0;this.pending=undefined;this.last=-Infinity}
  push(f:Observation,s=defaults){
    const {time,db,noiseDb,crest,lowOnset,midOnset,highOnset}=f
    const lastHit=this.hits[this.hits.length-1]
    if(time-lastHit>60/s.stickMinBpm+.1)this.reset()
    const p=this.pending
    if(p){
      if(time-p.time>.1)this.pending=undefined
      else if(time>p.time && db<p.db-7){
        this.pending=undefined
        return this.hit(p.time,s)
      }else p.db=Math.max(db,p.db)
    }
    const bright=highOnset+.45*midOnset
    if(!this.pending && time-this.last>=.11 && db>noiseDb+14-10*s.stickSensitivity &&
      crest>5-3*s.stickSensitivity && bright>.64-.52*s.stickSensitivity && lowOnset<bright*.68){
      this.pending={time,db}
      this.last=time
    }
  }
  private hit(t:number,s:typeof defaults){
    this.hits.push(t)
    while(this.hits.length>1){
      const intervals=this.hits.slice(1).map((v,i)=>v-this.hits[i])
      const period=median(intervals)
      if(intervals.every(dt=>dt>=60/s.stickMaxBpm && dt<=60/s.stickMinBpm &&
        Math.abs(dt-period)<=s.stickTolerance*period)){
        this.count=this.hits.length
        // Fit over the whole accepted run to reduce FFT hop quantization.
        const fitted=(t-this.hits[0])/(this.count-1)
        this.bpm=60/fitted
        if(this.count>=s.stickCount){
          this.hits=[]
          return {bpm:this.bpm,startAt:t+(s.nextBeat?fitted:0)+s.stickOffsetMs/1000}
        }
        return
      }
      this.hits.shift()
    }
    this.count=1
    this.bpm=0
  }
}
