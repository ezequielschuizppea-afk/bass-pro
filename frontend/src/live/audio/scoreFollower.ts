import {clamp} from '../../utils/music'
import {defaults,profile,matchFloor,type Settings} from '../settings'
import {frameAt,normalize,shiftChroma,type Frame,type Features} from './scoreFingerprint'
export {shiftChroma}
import type {LiveTransport} from './liveTransport'
import {median} from './stickDetector'

type Sample=Features & {time:number}
type Candidate={sec:number,rate:number,score:number}

const compressed=new WeakMap<Features,Float32Array>()
function soft(f:Features){
  let c=compressed.get(f)
  if(!c){
    const floor=Math.min(.16,Math.max(...f.chroma)*.24)
    c=normalize(f.chroma.map((v,i)=>Math.sqrt(Math.max(0,v-floor))+.24*(f.bassChroma?.[i]||0)))
    compressed.set(f,c)
  }
  return c
}
function similarity(a:Features,b:Frame,s:Settings,shift:number,sparse:boolean){
  const cover=profile(s)==='cover'
  const bass=s.listenFocus==='bass'?.54:cover?.4:.26
  const rhythm=1-Math.abs(a.onset-b.onset)*.42-Math.abs(a.lowOnset-b.lowOnset)*bass-
    Math.abs(a.highOnset-b.highOnset)*(.58-bass)
  if(profile(s)==='rhythm'||s.listenFocus==='rhythm')return rhythm
  const x=cover?soft(a):a.chroma,y=cover?soft(b):b.chroma
  let tonal=0,expected=0
  for(let i=0;i<12;i++){
    tonal+=x[(i+shift+12)%12]*y[i]
    expected+=y[i]
  }
  if(!expected)return rhythm
  const weight=cover?(sparse?.82:.6):.74
  return weight*tonal+(1-weight)*rhythm*(cover?.68+.32*tonal:1)
}

// Fixed-lag causal grid filter. A particle is the present continuous phase
// and tempo. Its path is scored backwards using only observed samples.
export class ScoreFollower {
  private history:Sample[]=[]
  private intervals:number[]=[]
  private attack=-Infinity
  private pulsePhase?:number
  private rising=false
  private last=-Infinity
  private globalTime=-Infinity
  private remote?:Candidate
  private votes=0
  private sparse=false
  private shiftVote=0
  private stable=0
  private shift=0
  private relocated=-Infinity
  detectedShift?:number
  confidence=0
  estimated?:Frame
  private state?:Candidate
  constructor(readonly frames:Frame[],readonly transport:LiveTransport){}
  reset(){
    this.history=[]
    this.intervals=[]
    this.rising=false
    this.pulsePhase=undefined
    this.last=this.globalTime=this.attack=-Infinity
    this.remote=this.estimated=this.state=undefined
    this.votes=this.confidence=0
    this.stable=this.shift=0
    this.detectedShift=undefined
    this.relocated=-Infinity
  }
  private likelihood(sec:number,rate:number,s:Settings,stride=1,shift=this.shift){
    const h=this.history,now=h[h.length-1].time
    let sum=0,count=0
    for(let i=h.length-1;i>=0;i-=stride){
      const sample=h[i],t=sec-(now-sample.time)*rate
      if(t>=-.02)sum+=similarity(sample,frameAt(this.frames,t),s,shift,this.sparse)
      count++
    }
    return sum/count
  }
  private tune(sec:number,rate:number,s:Settings){
    if(profile(s)==='rhythm'||s.listenFocus==='rhythm'){this.shift=0;return}
    if(s.transposeMode==='manual'){this.shift=s.transposeSemitones;return}
    if(this.detectedShift!==undefined&&this.confidence>=.67)return
    let best=-Infinity,winner=0,second=-Infinity
    for(let k=-6;k<=6;k++){
      const score=this.likelihood(sec,rate,s,2,k)-.03*Math.abs(k)
      if(score>best){second=best;best=score;winner=k}
      else if(k-winner!==12)second=Math.max(second,score)
    }
    if(best<.44||best-second<.045){this.stable=0;return}
    this.stable=winner===this.shiftVote?this.stable+1:1
    this.shiftVote=winner
    if(this.detectedShift===undefined)this.shift=winner
    if(this.stable>=3)this.detectedShift=this.shift=winner
  }
  private search(center:number,radius:number,prior:number,s:Settings){
    let best={sec:center,rate:prior,score:-Infinity}
    const bpm=frameAt(this.frames,center).nominalBpm
    const interval=median(this.intervals)
    const subdivision=Math.max(.25,Math.round(interval*bpm*prior/60*4)/4)
    const ioi=this.intervals.length>=3?subdivision*60/(interval*bpm):prior
    const limit=this.frames[this.frames.length-1].scoreSec1x+.1
    const step=Math.max(.01,Math.min(.03,60/bpm/16))
    for(let j=0;j<=Math.ceil((s.maxRate-s.minRate)/.02);j++){
      const rate=Math.min(s.maxRate,s.minRate+j*.02)
      const tempoCost=.06*Math.abs(rate-prior)+(profile(s)==='rhythm'?.38:.04)*Math.min(.4,Math.abs(rate-ioi))
      for(let i=-Math.ceil(radius/step);i<=Math.ceil(radius/step);i++){
        const sec=center+i*step
        if(sec<0||sec>limit)continue
        const score=this.likelihood(sec,rate,s)-tempoCost-.044*Math.abs(i*step)
        if(score>best.score)best={sec,rate,score}
      }
    }
    return best
  }
  private global(prior:number,s:Settings){
    let best={sec:0,rate:prior,score:-1}
    // Sparse shortlist before local sub-frame refinement. Use a bounded
    // history even when a song has thousands of possible entry points.
    const stride=Math.max(1,Math.floor(this.history.length/10))
    for(const f of this.frames){
      const sec=f.scoreSec1x+7.5/f.nominalBpm
      const score=this.likelihood(sec,prior,s,stride)
      if(score>best.score)best={score,sec,rate:prior}
    }
    return this.search(best.sec,.22,prior,s)
  }
  observe(a:Sample,s=defaults,standby=false){
    const prev=this.history[this.history.length-1]
    if(prev&&a.time-prev.time>.35)this.reset()
    const rhythm=profile(s)==='rhythm'||s.listenFocus==='rhythm'
    if(a.onset>.42&&!this.rising&&a.time-this.attack>.11){
      if(rhythm&&this.pulsePhase===undefined)this.pulsePhase=this.transport.position
      if(a.time-this.attack<1.6)this.intervals.push(a.time-this.attack)
      if(this.intervals.length>7)this.intervals.shift()
      this.attack=a.time
    }
    this.rising=a.onset>.32
    if(prev&&a.time-prev.time<.043)return
    this.history.push(a)
    while(this.history[0].time<a.time-2.35)this.history.shift()
    if(standby||a.time-this.last<.105||this.history.length<4)return
    const tr=this.transport,dt=Math.min(.3,a.time-this.last)
    this.last=a.time
    const prior=this.state?.rate??tr.rate
    const center=this.state?this.state.sec+dt*prior:tr.position
    const width=60/frameAt(this.frames,tr.position).nominalBpm
    this.sparse=this.history.filter(f=>f.onset>.4).length<this.history.length*.29
    if(rhythm){
      // Only infer binary subdivisions from regular intervals. Rounding an
      // isolated quarter to three sixteenths creates a false tempo lock.
      const period=median(this.intervals)
      if(this.intervals.length<3)return
      if(this.sparse&&this.intervals.every(t=>Math.abs(t-period)<period*.18)){
        const mean=this.intervals.reduce((sum,t)=>sum+t,0)/this.intervals.length
        const step=2**Math.round(Math.log2(mean*prior/width))*width
        const target=clamp(step/mean,s.minRate,s.maxRate)
        const phase=(this.pulsePhase??0)+(a.time-this.attack)*target
        const error=phase-tr.position-Math.round((phase-tr.position)/step)*step
        const gain=1-Math.exp(-dt*(1.5+4*s.responsiveness))
        const rate=prior+(target-prior)*gain
        const sec=tr.position+error
        this.confidence=1-Math.max(...this.intervals.map(t=>Math.abs(t-mean)/mean))
        this.state={sec,rate,score:this.confidence}
        this.estimated=frameAt(this.frames,sec)
        // A 30 Hz input clock quantises otherwise even drum hits. Smooth the
        // audible correction once locked, while still reacting to a tempo change.
        const locked=Math.abs(target-tr.rate)<.045&&Math.abs(error)<.07
        const corrected=rate+clamp(error*(locked?.23:.6),-.1,.1)
        const response=locked?1-Math.exp(-dt*1.35):1
        tr.setLiveRate(clamp(tr.rate+(corrected-tr.rate)*response,s.minRate,s.maxRate))
        return
      }
    }
    const prediction=clamp(center,tr.position-1.7*width,tr.position+1.7*width)
    this.tune(prediction,prior,s)
    let best=this.search(prediction,Math.min(.32,width*.65),prior,s)
    if(s.allowRelocate&&profile(s)!=='rhythm'&&s.listenFocus!=='rhythm'&&a.time-this.relocated>3&&
      best.score<Math.min(.84,s.relocateConfidence+.04)&&
      a.time-this.globalTime>.28&&this.history.length>=18){
      const remote=this.global(prior,s)
      const consistent=this.remote&&Math.abs(remote.sec-this.remote.sec-(a.time-this.globalTime)*remote.rate)<.35
      this.globalTime=a.time
      this.remote=remote
      if(remote.score>=s.relocateConfidence&&remote.score>best.score+.13&&
        Math.abs(remote.sec-tr.position)>width*2){
        this.votes=consistent?this.votes+1:1
        if(this.votes>=(profile(s)==='cover'?4:3)){
          best=remote
          tr.seekSeconds(best.sec)
          this.relocated=a.time
          this.detectedShift=undefined
          this.stable=0
          this.votes=0
        }
      }else this.votes=0
    }else if(!s.allowRelocate||best.score>=Math.min(.84,s.relocateConfidence+.04))this.votes=0
    this.confidence=clamp(best.score,0,1)
    if(best.score<matchFloor(s)){
      this.state={sec:tr.position,rate:tr.rate,score:best.score}
      this.estimated=frameAt(this.frames,tr.position)
      return
    }
    this.estimated=frameAt(this.frames,best.sec)
    const gain=1-Math.exp(-dt*(.75+4*s.responsiveness))
    const rate=clamp(prior+(best.rate-prior)*gain,s.minRate,s.maxRate)
    this.state={...best,rate}
    // PLL phase term in quarter notes. Positive input latency means that
    // the observation is older than the present transport position.
    const errorQ=(best.sec+s.latencyMs*.001*rate-tr.position)*this.estimated.nominalBpm/60
    // Near lock the search grid itself jitters by up to half a step. Do not
    // chase that quantisation noise when following drums and embellished parts.
    const stable=profile(s)!=='original'&&Math.abs(errorQ)<.075&&Math.abs(rate-tr.rate)<.025
    const target=stable?tr.rate+(rate-tr.rate)*.18+errorQ*.055:rate+clamp(errorQ*.34,-.24,.24)
    tr.setLiveRate(clamp(tr.rate+(target-tr.rate)*gain,s.minRate,s.maxRate))
  }
  matchIntro(s=defaults){
    if(!s.allowRelocate||!this.history.length||profile(s)==='rhythm'||s.listenFocus==='rhythm')return
    this.tune(this.transport.position,this.transport.rate,s)
    const result=this.global(this.transport.rate,s)
    const local=this.likelihood(this.transport.position+this.history[this.history.length-1].time-this.history[0].time,this.transport.rate,s)
    if(result.score>=s.relocateConfidence&&result.score>local+.12)this.transport.seekSeconds(result.sec)
  }
}
