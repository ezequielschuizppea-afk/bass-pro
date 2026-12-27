import {defaults} from '../settings'
import type {Observation} from './liveListener'

export class MusicAutoStart {
  private start?:number
  private tonal=0
  private samples=0
  private attacks:number[]=[]
  private previous=-Infinity
  reset(){this.start=undefined;this.tonal=this.samples=0;this.attacks=[]}
  push(f:Observation,s=defaults){
    if(f.time-this.previous>.12||f.db<f.noiseDb+s.musicThresholdDb)this.reset()
    this.previous=f.time
    if(f.db<f.noiseDb+s.musicThresholdDb)return false
    this.start??=f.time
    this.samples++
    if(Math.max(...f.chroma)>.46&&f.crest<8)this.tonal++
    const a=this.attacks,n=a.length
    if(f.onset>.45&&(!n||f.time-a[n-1]>.1))a.push(f.time)
    if(a.length>3)a.shift()
    const rhythm=a.length===3&&Math.abs(a[2]+a[0]-2*a[1])<(a[1]-a[0])*.25
    if((f.time-this.start)*1000>=s.musicConfirmMs&&(this.tonal>=.7*this.samples||rhythm)){
      this.reset()
      return true
    }
    return false
  }
}
