import {clamp} from '../../utils/music'
import {defaults,type Settings} from '../settings'
import {frameAt,type Frame,type Features} from './scoreFingerprint'
import type {LiveTransport} from './liveTransport'
import {median} from './stickDetector'

type Sample=Features & {time:number}
type Candidate={sec:number,rate:number,score:number}

function similarity(a:Features,b:Frame,s:Settings){
  let dot=0,energy=0,expected=0
  for(let i=0;i<12;i++){
    dot+=a.chroma[i]*b.chroma[i]
    energy+=a.chroma[i]**2
    expected+=b.chroma[i]**2
  }
  const tonal=energy&&expected?dot/Math.sqrt(energy*expected):0
  const bass=s.listenFocus==='bass'?.55:.28
  const rhythm=1-Math.abs(a.onset-b.onset)*.42-Math.abs(a.lowOnset-b.lowOnset)*bass-
    Math.abs(a.highOnset-b.highOnset)*(.58-bass)
  const weight=s.listenFocus==='rhythm'||!expected?0:s.listenFocus==='guitar'?.82:.71
  return tonal*weight+rhythm*(1-weight)
}

// Fixed-lag causal grid filter. A particle is the present continuous phase
// and tempo. Its path is scored backwards using only observed samples.
export class ScoreFollower {
  private history:Sample[]=[]
  private intervals:number[]=[]
  private attack=-Infinity
  private rising=false
  private last=-Infinity
  private globalTime=-Infinity
  private remote?:Candidate
  private votes=0
  confidence=0
  estimated?:Frame
  private state?:Candidate
  constructor(readonly frames:Frame[],readonly transport:LiveTransport){}
  reset(){
    this.history=[]
    this.intervals=[]
    this.rising=false
    this.last=this.globalTime=this.attack=-Infinity
    this.remote=this.estimated=this.state=undefined
    this.votes=this.confidence=0
  }
  private likelihood(sec:number,rate:number,s:Settings,stride=1){
    const h=this.history,now=h[h.length-1].time
    let sum=0,count=0
    for(let i=h.length-1;i>=0;i-=stride){
      const sample=h[i],t=sec-(now-sample.time)*rate
      if(t>=-.02)sum+=similarity(sample,frameAt(this.frames,t),s)
      count++
    }
    return sum/count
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
      const tempoCost=.04*Math.abs(rate-prior)+.025*Math.min(.4,Math.abs(rate-ioi))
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
    if(a.onset>.42&&!this.rising&&a.time-this.attack>.11){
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
    const prediction=clamp(center,tr.position-1.7*width,tr.position+1.7*width)
    let best=this.search(prediction,Math.min(.32,width*.65),prior,s)
    if(s.allowRelocate&&best.score<Math.min(.84,s.relocateConfidence+.04)&&
      a.time-this.globalTime>.28&&this.history.length>=18){
      const remote=this.global(prior,s)
      const consistent=this.remote&&Math.abs(remote.sec-this.remote.sec-(a.time-this.globalTime)*remote.rate)<.35
      this.globalTime=a.time
      this.remote=remote
      if(remote.score>=s.relocateConfidence&&remote.score>best.score+.13&&
        Math.abs(remote.sec-tr.position)>width*2){
        this.votes=consistent?this.votes+1:1
        if(this.votes>=3){
          best=remote
          tr.seekSeconds(best.sec)
          this.votes=0
        }
      }else this.votes=0
    }else if(!s.allowRelocate||best.score>.84)this.votes=0
    this.confidence=clamp(best.score,0,1)
    this.estimated=frameAt(this.frames,best.sec)
    const gain=1-Math.exp(-dt*(.75+4*s.responsiveness))
    const tracked=best.score>.48?best.rate:tr.rate
    const rate=clamp(prior+(tracked-prior)*gain,s.minRate,s.maxRate)
    this.state={...best,rate}
    // PLL phase term in quarter notes. Positive input latency means that
    // the observation is older than the present transport position.
    const errorQ=(best.sec+s.latencyMs*.001*rate-tr.position)*this.estimated.nominalBpm/60
    const target=rate+(best.score>.48?clamp(errorQ*.34,-.24,.24):0)
    tr.setLiveRate(clamp(tr.rate+(target-tr.rate)*gain,s.minRate,s.maxRate))
  }
  matchIntro(s=defaults){
    if(!this.history.length)return
    const result=this.global(this.transport.rate,s)
    if(result.score>=s.relocateConfidence)this.transport.seekSeconds(result.sec)
  }
}
