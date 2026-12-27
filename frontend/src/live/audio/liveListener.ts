import {clamp} from '../../utils/music'
import {normalize,type Features} from './scoreFingerprint'
import {median} from './stickDetector'
import type {Settings} from '../settings'

export type Observation=Features & {
  time:number, db:number, noiseDb:number, crest:number, midOnset:number
}

// Separate signal processing from input ownership so recorded spectra, test
// generators and live microphones share the same clock and threshold logic.
export class SpectrumAnalyzer {
  private previous=new Float32Array(2048)
  private samples?:number[]
  noiseDb=-65
  calibrate(){this.samples=[]}
  get calibrating(){return !!this.samples}
  analyze(time:number,pcm:Float32Array,spectrum:Float32Array,sampleRate:number,gain=1):Observation{
    let energy=0,peak=0
    for(const x of pcm){
      energy+=x*x
      peak=Math.max(peak,Math.abs(x))
    }
    const rms=Math.sqrt(energy/pcm.length)
    const db=20*Math.log10(Math.max(1e-5,rms*gain))
    if(this.samples){
      this.samples.push(db)
      if(this.samples.length>=36){
        this.noiseDb=median(this.samples)
        this.samples=undefined
      }
    }else if(db<this.noiseDb+9)this.noiseDb+=(db-this.noiseDb)*(db<this.noiseDb?.03:.003)
    const hz=sampleRate/4096,c=new Float32Array(12),bass=new Float32Array(12)
    let low=0,mid=0,high=0
    for(let i=2;i<spectrum.length-2 && i*hz<=7800;i++){
      const f=i*hz,a=spectrum[i],amp=10**(a/20)*gain
      const flux=Math.max(0,amp-this.previous[i])
      this.previous[i]=amp
      if(f>=45&&f<190)low+=flux
      if(f>=190&&f<2200)mid+=flux
      if(f>=1800)high+=flux
      if(f<35||f>2650||a<-94||a<spectrum[i-1]||a<=spectrum[i+1])continue
      const left=Math.max(-140,spectrum[i-1]),right=Math.max(-140,spectrum[i+1])
      const offset=clamp(.5*(left-right)/(left+right-2*a||1),-.5,.5)
      const pitch=(i+offset)*hz
      if(pitch<40.5||pitch>2600)continue
      const prominence=clamp((a-(spectrum[i-2]+spectrum[i+2])/2-4)/20,0,1)
      const midi=Math.round(69+12*Math.log2(pitch/440))
      c[midi%12]+=prominence*Math.sqrt(amp)
      if(pitch<190)bass[midi%12]+=prominence*Math.sqrt(amp)
    }
    const scale=1/Math.max(.003,rms*gain)
    return {time,db,noiseDb:this.noiseDb,crest:peak/Math.max(rms,1e-6),
      lowOnset:Math.tanh(low*scale),midOnset:Math.tanh(mid*scale*.5),
      highOnset:Math.tanh(high*scale*.45),onset:Math.tanh((low+.5*mid+.45*high)*scale),
      chroma:normalize(c),bassChroma:normalize(bass)}
  }
}

export class LiveListener {
  analyzer=new SpectrumAnalyzer()
  private stream?:MediaStream
  private ctx?:AudioContext
  private detach?:()=>void
  private generation=0
  constructor(private settings:()=>Settings,private emit:(frame:Observation)=>void){}
  inject(frame:Observation){
    this.emit({...frame,time:frame.time-this.settings().latencyMs/1000})
  }
  attach(node:AudioNode){
    this.detach?.()
    const fft=node.context.createAnalyser()
    fft.fftSize=4096
    fft.smoothingTimeConstant=0
    node.connect(fft)
    const pcm=new Float32Array(4096),spectrum=new Float32Array(2048)
    const timer=setInterval(()=>{
      fft.getFloatTimeDomainData(pcm)
      fft.getFloatFrequencyData(spectrum)
      this.inject(this.analyzer.analyze(performance.now()/1000,pcm,spectrum,node.context.sampleRate,this.settings().gain))
    },28)
    this.detach=()=>{clearInterval(timer);node.disconnect(fft);fft.disconnect()}
  }
  async open(){
    this.close()
    if(!navigator.mediaDevices?.getUserMedia)throw Error('麦克风需要 HTTPS、电脑本机或安卓离线模式')
    const version=this.generation
    const deviceId=this.settings().deviceId
    const ctx=this.ctx=new AudioContext()
    await ctx.resume()
    if(version!==this.generation)return false
    const get=(audio:boolean|MediaTrackConstraints)=>navigator.mediaDevices.getUserMedia({audio})
    let stream:MediaStream
    try{
      stream=await get({echoCancellation:false,noiseSuppression:false,autoGainControl:false,
        deviceId:deviceId?{exact:deviceId}:undefined})
    }catch(e){
      if((e as Error).name==='NotAllowedError'||version!==this.generation)throw e
      stream=await get(true)
    }
    if(version!==this.generation){stream.getTracks().forEach(t=>t.stop());return false}
    this.stream=stream
    this.attach(ctx.createMediaStreamSource(stream))
    return true
  }
  close(){
    this.generation++
    this.detach?.()
    this.detach=undefined
    this.stream?.getTracks().forEach(t=>t.stop())
    this.stream=undefined
    void this.ctx?.close()
    this.ctx=undefined
  }
}
