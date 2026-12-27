import {frameAt,normalize,type Features,type Frame} from './scoreFingerprint'
import type {Alignment} from './alignment'
import {clamp} from '../../utils/music'

export type AudioFrame=Frame & {audioSec:number,confidence:number}
type Grid=Frame[]|{frames:Frame[],mapping:Alignment}

// Reuse twiddles, bit reversal and scratch buffers for the entire recording.
function spectrum(n:number){
  const real=new Float32Array(n),imag=new Float32Array(n),rev=new Uint32Array(n)
  const cos=new Float32Array(n),sin=new Float32Array(n),power=new Float32Array(n/2)
  for(let i=0;i<n;i++){
    rev[i]=(rev[i>>1]>>1)|((i&1)*(n>>1))
    cos[i]=Math.cos(2*Math.PI*i/n)
    sin[i]=-Math.sin(2*Math.PI*i/n)
  }
  return (samples:Float32Array,start:number)=>{
    for(let i=0;i<n;i++)real[rev[i]]=(samples[start+i]||0)*(.5-.5*cos[i])
    imag.fill(0)
    for(let half=1;half<n;half*=2){
      const step=n/(2*half)
      for(let i=0;i<n;i+=half*2)for(let j=i,k=0;j<i+half;j++,k+=step){
        const b=j+half,x=real[b]*cos[k]-imag[b]*sin[k],y=imag[b]*cos[k]+real[b]*sin[k]
        real[b]=real[j]-x;imag[b]=imag[j]-y
        real[j]+=x;imag[j]+=y
      }
    }
    for(let i=0;i<power.length;i++)power[i]=Math.sqrt(real[i]**2+imag[i]**2)/n
    return power
  }
}

export function extractAudioFingerprintFromPcm(samples:Float32Array,sampleRate:number,hopSec:number,scoreTimeline:Grid=[]):AudioFrame[]{
  if(!(sampleRate>0&&hopSec>0&&Number.isFinite(sampleRate*hopSec)))throw Error('无效的采样间隔')
  const n=2**clamp(Math.round(Math.log2(sampleRate*.095)),9,14)
  const fft=spectrum(n),prev=new Float32Array(n/2),hz=sampleRate/n
  const frames=Array.isArray(scoreTimeline)?scoreTimeline:scoreTimeline.frames
  const result:AudioFrame[]=[],hop=Math.max(1,Math.round(hopSec*sampleRate))
  for(let center=0;center<samples.length;center+=hop){
    const audioSec=center/sampleRate
    const scoreSec1x=Array.isArray(scoreTimeline)?audioSec:scoreTimeline.mapping.scoreTime(audioSec)
    const ref=frameAt(frames,scoreSec1x)
    const bins=fft(samples,center-n/2),chroma=new Float32Array(12),bassChroma=new Float32Array(12)
    let low=0,high=0,energy=0
    for(let i=2;i<bins.length-1&&i*hz<=7800;i++){
      const f=i*hz,v=bins[i],flux=Math.max(0,v-prev[i])
      prev[i]=v
      if(f<35)continue
      if(f<190)low+=flux
      else high+=flux
      energy+=v
      if(f>2650||v<.000035||v<bins[i-1]||v<=bins[i+1])continue
      const l=Math.log(bins[i-1]+1e-9),r=Math.log(bins[i+1]+1e-9)
      const delta=clamp(.5*(l-r)/(l+r-2*Math.log(v)||1),-.5,.5)
      const midi=Math.round(69+12*Math.log2((i+delta)*hz/440))
      chroma[midi%12]+=Math.sqrt(v)
      if(f<190)bassChroma[midi%12]+=Math.sqrt(v)
    }
    const scale=2/Math.max(.004,energy)
    const qDelta=ref?(scoreSec1x-ref.scoreSec1x)*ref.nominalBpm/60:0
    const beatDelta=qDelta*(ref?.beatsPerQuarter??1)
    result.push({frameIndex:result.length,audioSec,scoreSec1x,measure:ref?.measure??0,
      beat:ref?.beat??0,beatProgress:(ref?.beatProgress??0)+beatDelta,
      q:(ref?.q??0)+qDelta,nominalBpm:ref?.nominalBpm??60,
      chroma:normalize(chroma),bassChroma:normalize(bassChroma),confidence:clamp(energy*80,0,1),
      onset:Math.tanh((low+high)*scale),lowOnset:Math.tanh(low*scale),highOnset:Math.tanh(high*scale)})
  }
  return result
}

function blend(a:Float32Array,b:Float32Array,w:number){
  return normalize(a.map((x,i)=>x*(1-w)+b[i]*w))
}

// Sample pitch at the middle of each sixteenth, pooling attacks over its extent.
export function audioReference(score:Frame[],audio:AudioFrame[],mapping:Alignment,hybrid:boolean){
  if(audio.length<2)return score
  const hop=audio[1].audioSec
  return score.map((f,i)=>{
    const start=mapping.at(f.scoreSec1x).time/hop
    const end=mapping.at(score[i+1]?.scoreSec1x??f.scoreSec1x+15/f.nominalBpm).time/hop
    const frame=audio[Math.floor((start+end)/2)]
    if(!frame&&!hybrid)return {...f,chroma:new Float32Array(12),bassChroma:undefined,onset:0,lowOnset:0,highOnset:0}
    if(!frame)return f
    let onset=0,lowOnset=0,highOnset=0
    for(let j=Math.max(0,Math.round(start));j<Math.min(audio.length,Math.round(end));j++){
      onset=Math.max(onset,audio[j].onset)
      lowOnset=Math.max(lowOnset,audio[j].lowOnset)
      highOnset=Math.max(highOnset,audio[j].highOnset)
    }
    const w=hybrid?frame.confidence*(Math.hypot(...f.chroma)?.55:.85):1
    return {...f,chroma:blend(f.chroma,frame.chroma,w),
      bassChroma:blend(f.bassChroma||f.chroma,frame.bassChroma||frame.chroma,w),
      onset:f.onset*(1-w)+onset*w,lowOnset:f.lowOnset*(1-w)+lowOnset*w,highOnset:f.highOnset*(1-w)+highOnset*w}
  })
}

function dot(a:Features,b:Features){
  let x=0
  for(let i=0;i<12;i++)x+=a.chroma[i]*b.chroma[i]
  return x
}

// Positive lag means an attack is later in the file than on the printed grid.
export function estimateAudioOffset(audio:AudioFrame[],score:Frame[],maxOffsetSec=10){
  if(audio.length<2||!score.length)return {offsetSec:0,confidence:0}
  const hop=audio[1].audioSec,limit=Math.abs(maxOffsetSec)
  const stride=Math.max(1,Math.ceil(Math.min(audio.length,90/hop)/2400))
  const last=score[score.length-1],duration=last.scoreSec1x+15/last.nominalBpm
  const sample=audio.slice(0,Math.ceil(Math.min(90,duration+limit)/hop)).filter((_,i)=>i%stride===0)
  let best=0,offsetSec=0,runner=0
  function evaluate(lag:number){
    let tone=0,cross=0,x=0,y=0,count=0,tonal=0
    for(const a of sample){
      const t=a.audioSec-lag
      if(t<-.025||t>=duration)continue
      const b=frameAt(score,t+.025)
      const attack=b.onset*Math.exp(-Math.abs(t-b.scoreSec1x)/.048)
      cross+=a.onset*attack;x+=a.onset**2;y+=attack**2
      if(a.confidence>.1){tone+=dot(a,b);tonal++}
      count++
    }
    if(count<Math.min(sample.length*.5,2/hop/stride)||x<.01)return 0
    const coverage=Math.min(1,count/Math.min(sample.length,duration/hop/stride))
    return (.57*tone/Math.max(1,tonal)+.43*cross/Math.sqrt(x*y+1e-8))*Math.sqrt(coverage)
  }
  const coarse=[]
  for(let i=-Math.floor(limit*20);i<=Math.floor(limit*20);i++){
    const lag=i/20,value=evaluate(lag)
    coarse.push({lag,value})
    if(value>best){best=value;offsetSec=lag}
  }
  const center=offsetSec
  for(let i=-6;i<=6;i++){
    const lag=clamp(center+i*.01,-limit,limit),value=evaluate(lag)
    if(value>best){best=value;offsetSec=lag}
  }
  for(const {lag,value} of coarse)if(Math.abs(lag-offsetSec)>.2)runner=Math.max(runner,value)
  return {offsetSec,confidence:clamp(best*.65+(best-runner)*1.5,0,1)}
}
