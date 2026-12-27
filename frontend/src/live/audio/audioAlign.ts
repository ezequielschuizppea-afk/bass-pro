import {GP_AUDIO_SAMPLE_RATE} from '../../services/audioEngine'
import {clamp} from '../../utils/music'
import type {AudioFrame} from './audioFingerprint'
import {shiftChroma,type Frame} from './scoreFingerprint'

export type Estimate={offsetMs:number,framePadding:number,confidence:number,initialRate:number,attacks:number}
const empty:Estimate={offsetMs:0,framePadding:0,confidence:0,initialRate:1,attacks:0}

// Positive offset = sound arrives late in the file. GP padding has the opposite sign.
// Search in original (unwarped) score seconds, so repeating the analysis is idempotent.
export function autoAlignOffset(audio:AudioFrame[],score:Frame[],transpose=0,playedSeconds=45,minOffsetSec:-5|-10=-5):Estimate{
  if(audio.length<3)return empty
  const hop=audio[1].audioSec-audio[0].audioSec
  if(!(hop>0))return empty
  const end=Math.min(45,playedSeconds,audio[audio.length-1].audioSec)
  if(!Number.isFinite(end)||end<=0)return empty
  const count=Math.min(audio.length,Math.floor(end/hop)+1)
  const envelope=new Float32Array(count)
  let max=0
  for(let i=0;i<count;i++){
    const f=audio[i]
    // Short symmetric smoothing accommodates both FFT centering and soft attacks.
    const v=(.75*f.onset+.25*f.lowOnset)*f.confidence
    envelope[i]+=v
    if(i>0)envelope[i-1]+=v*.42
    if(i+1<count)envelope[i+1]+=v*.42
    max=Math.max(max,v)
  }
  if(max<.015)return empty
  const first=score.findIndex(f=>f.onset>.09)
  if(first<0)return empty
  const start=score[first].scoreSec1x
  const maxOffsetSec=10
  const samples:{sec:number,attack:number,pitch:Float32Array,pitched:boolean}[]=[]
  for(let i=first;i<score.length;i++){
    const f=score[i],sec=f.scoreSec1x
    if(sec>Math.min((end+maxOffsetSec)*1.5,start+45))break
    const attack=f.onset>.09?f.onset:0
    samples.push({sec,attack,pitch:shiftChroma(f.chroma,transpose),pitched:f.chroma.some(Boolean)})
  }
  if(samples.length<3)return empty
  type Trial={lag:number,rate:number,value:number,attacks:number}
  const span=Math.min(end,samples[samples.length-1].sec-start)
  function evaluate(lag:number,rate:number):Trial{
    let xy=0,xx=0,yy=0,tone=0,n=0,attacks=0,overlap=0
    for(const f of samples){
      const t=f.sec/rate+lag
      if(t<-.025)continue
      if(t>=end)break
      const j=clamp(Math.round(t/hop),0,count-1)
      // Spectral flux usually peaks one analysis window before steady pitch.
      const y=envelope[Math.max(0,j-1)]*.55+(envelope[j]||0)*.45
      xy+=f.attack*y
      xx+=f.attack*f.attack
      yy+=y*y
      if(f.attack)attacks++
      overlap++
      const a=audio[Math.min(count-1,j+Math.round(.055/hop))]
      if(!f.pitched||a.confidence<.08)continue
      for(let k=0;k<12;k++)tone+=a.chroma[k]*f.pitch[k]
      n++
    }
    const rhythm=xy/Math.sqrt(xx*yy+1e-12)
    const weight=n>overlap*.2?.59:0
    const coverage=Math.min(1,overlap/Math.max(1,Math.min(samples.length,span/(samples[1].sec-start))*.8))
    const value=(rhythm*(1-weight)+weight*tone/Math.max(1,n))*Math.sqrt(coverage)*Math.min(1,attacks/4)
    return {lag,rate,value,attacks}
  }
  const trials:Trial[]=[]
  // Coarse search, then refine around several independent peaks to avoid locking
  // onto a neighbouring beat or a repeated phrase.
  for(let k=span>=5?-15:0;k<=(span>=5?20:0);k++){
    for(let j=20*minOffsetSec;j<=20*maxOffsetSec;j++)trials.push(evaluate(j*.05,1+k*.02))
  }
  trials.sort((a,b)=>b.value-a.value)
  const peaks:Trial[]=[]
  for(const trial of trials){
    if(peaks.some(p=>Math.abs(p.rate-trial.rate)<.025&&Math.abs(p.lag-trial.lag)<.18))continue
    peaks.push(trial)
    if(peaks.length>=8)break
  }
  let best=trials[0]
  for(const p of peaks){
    for(let i=-6;i<=6;i++)for(let j=-7;j<=7;j++){
      const t=evaluate(clamp(p.lag+j*.01,minOffsetSec,maxOffsetSec),span>=5?p.rate+i*.002:1)
      if(t.value>best.value)best=t
    }
  }
  if(!best.value)return empty
  const runner=peaks.find(p=>Math.abs(p.lag-best.lag)>.2)?.value||0
  const confidence=clamp(best.value*.86+Math.max(0,best.value-runner)*.85,0,1)
  return {offsetMs:Math.round(best.lag*1000),framePadding:Math.round(-best.lag*GP_AUDIO_SAMPLE_RATE),
    confidence,initialRate:best.rate,attacks:best.attacks}
}
