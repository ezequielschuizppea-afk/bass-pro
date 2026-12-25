import type {BackingTrack, Score, Track} from '../types/score'
import {clamp} from '../utils/music'
import {timeline, type PlayOptions, type Strike} from './timeline'
import {LookaheadScheduler,PUMP_MS} from './scheduler'

export const GP_AUDIO_SAMPLE_RATE=44100

type Bus = {level:GainNode; pan:StereoPannerNode; volume?:number; balance?:number}
type Voice = {
  at:number; end:number; sources:Set<AudioScheduledSourceNode>; nodes:AudioNode[]
  drive?:number; shaper?:WaveShaperNode; hat?:GainNode; track:number
}
export const MAX_VOICES=64
const hz=(midi:number)=>440*2**((midi-69)/12)
const curve=(fn:(x:number)=>number)=>Float32Array.from({length:2049},(_,i)=>fn(i/1024-1))
const drives=new Map([[2.8,curve(x=>Math.tanh(2.8*x))],[6,curve(x=>Math.tanh(6*x))]])
// Leave small signals untouched and bound peaks after compressor makeup gain.
const ceiling=curve(x=>Math.abs(x)<=.75?x:Math.sign(x)*(.75+.22*Math.tanh((Math.abs(x)-.75)/.22)))

// The oscillators and filtered transients are driven exclusively by score events.
class Synth {
  private noise:AudioBuffer
  private waves=new Map<string,PeriodicWave>()
  private shapers=new Map<number,WaveShaperNode[]>()
  private hats=new Map<number,GainNode>()
  private active=new Set<Voice>()

  constructor(private ctx:AudioContext){
    this.noise=ctx.createBuffer(1,ctx.sampleRate*2,ctx.sampleRate)
    const samples=this.noise.getChannelData(0)
    for(let i=0;i<samples.length;i++) samples[i]=Math.random()*2-1
  }
  private voice(at:number,track:number){
    if(this.active.size>=MAX_VOICES){
      // Prefer stealing a decaying tail to dropping a fresh attack. A pathological
      // chord larger than the entire budget must not allocate unlimited nodes.
      let victim:Voice|undefined
      for(const v of this.active)if(v.at<at && (!victim || v.end<victim.end)) victim=v
      if(!victim)return
      this.release(victim)
    }
    const voice:Voice={at,end:at,track,sources:new Set(),nodes:[]}
    this.active.add(voice)
    return voice
  }
  private release(v:Voice){
    if(!this.active.delete(v))return
    for(const node of v.sources){
      node.onended=null
      node.stop()
      node.disconnect()
    }
    v.sources.clear()
    for(const node of v.nodes)node.disconnect()
    if(v.hat && v.hat===this.hats.get(v.track))this.hats.delete(v.track)
    if(v.shaper && v.drive){
      const pool=this.shapers.get(v.drive)!
      if(pool.length<12)pool.push(v.shaper)
    }
  }
  private schedule(v:Voice,node:AudioScheduledSourceNode,at:number,end:number){
    v.sources.add(node)
    v.end=Math.max(v.end,end)
    node.onended=()=>{
      node.onended=null
      node.disconnect()
      v.sources.delete(node)
      // An additional partial or vibrato oscillator may share the filter chain.
      if(!v.sources.size)this.release(v)
    }
    node.start(at)
    node.stop(end)
  }
  stop(){
    for(const v of this.active)this.release(v)
  }
  private env(v:Voice,out:AudioNode,t:number,amp:number,d:number,attack=.002,hold=.1){
    const gain=this.ctx.createGain()
    v.nodes.push(gain)
    const rise=Math.min(attack,d*.4)
    gain.gain.setValueAtTime(0,t)
    gain.gain.linearRampToValueAtTime(amp,t+rise)
    gain.gain.exponentialRampToValueAtTime(Math.max(.0001,amp*.55),t+rise+(d-rise)*hold)
    gain.gain.exponentialRampToValueAtTime(.00001,t+d)
    gain.connect(out)
    return gain
  }
  private transient(v:Voice,out:AudioNode,t:number,amp:number,d:number,freq:number,type:BiquadFilterType='highpass'){
    const noise=this.ctx.createBufferSource(), filter=this.ctx.createBiquadFilter()
    v.nodes.push(filter)
    noise.buffer=this.noise
    filter.type=type
    filter.frequency.value=freq
    filter.Q.value=.85
    const gain=this.env(v,out,t,amp,d)
    noise.connect(filter).connect(gain)
    this.schedule(v,noise,t,t+d)
    return gain
  }
  private tone(v:Voice,out:AudioNode,t:number,amp:number,d:number,freq:number,endFreq=freq,type:OscillatorType='sine'){
    const osc=this.ctx.createOscillator()
    osc.type=type
    osc.frequency.setValueAtTime(freq,t)
    osc.frequency.exponentialRampToValueAtTime(endFreq,t+Math.min(.075,d*.6))
    osc.connect(this.env(v,out,t,amp,d))
    this.schedule(v,osc,t,t+d)
  }
  click(out:AudioNode,t:number,accent:boolean){
    const v=this.voice(t,-1)
    if(v)this.tone(v,out,t,.13,.045,accent?1760:1080)
  }
  private drum(v:Voice,out:AudioNode,t:number,m:number,a:number){
    if(m===35||m===36){
      this.tone(v,out,t,a*1.9,.39,155,m===35?43:53)
      this.transient(v,out,t,a*.75,.026,2700,'bandpass')
    }else if([37,38,39,40].includes(m)){
      const rim=m===37
      this.tone(v,out,t,a,rim?.055:.16,rim?740:260,rim?520:166,'triangle')
      for(let i=0;i<(m===39?3:1);i++) this.transient(v,out,t+.011*i,a*1.35,rim?.05:.24,1800,'bandpass')
    }else if([41,43,45,47,48,50].includes(m)){
      const f=hz(m+6)
      this.tone(v,out,t,a*1.5,.38,f*1.45,f)
      this.transient(v,out,t,a*.45,.08,1400,'bandpass')
    }else if([42,44,46,49,51,52,53,55,57,59,54,69,70,80,81].includes(m)){
      const hat=[42,44,46].includes(m), ride=[51,53,59,80,81].includes(m)
      const prev=this.hats.get(v.track)
      if(hat && prev){
        if(prev.gain.cancelAndHoldAtTime)prev.gain.cancelAndHoldAtTime(t)
        else prev.gain.cancelScheduledValues(t)
        prev.gain.setTargetAtTime(.00001,t,.005)
      }
      const d=hat?(m===46?.55:.11):ride?1.1:m===69||m===70?.12:1.75
      const g=this.transient(v,out,t,a*(ride?.34:.75),d,hat?6500:4400)
      if(hat)this.hats.set(v.track,v.hat=g)
      if(ride || !hat && d>.5) for(const f of [1973,3211,4819]) this.tone(v,out,t,a*(ride?.18:.06),d*.8,f*(m/51))
    }else{
      const f=hz(clamp(m+7,55,100))
      this.tone(v,out,t,a,.17,f*1.06,f,'triangle')
      this.tone(v,out,t,a*.4,.09,f*1.64)
      this.transient(v,out,t,a*.5,.075,2700,'bandpass')
    }
  }

  private wave(name:string,partials:number[]){
    let wave=this.waves.get(name)
    if(!wave){
      wave=this.ctx.createPeriodicWave(new Float32Array(partials.length+1),Float32Array.from([0,...partials]))
      this.waves.set(name,wave)
    }
    return wave
  }

  strike(out:AudioNode,t:number,tr:Track,event:Strike){
    const {note,beat,duration,legato,next}=event
    if(note.velocity<=0)return
    const v=this.voice(t,event.index)
    if(!v)return
    const fx={...beat.effect,...note.effect}
    const amp=.18*(note.velocity??96)/127*(fx.heavyAccent?1.5:fx.accent?1.23:1)*
      (note.type==='ghost'||fx.ghost?.38:1)*(legato?.76:1)
    const m=note.midi
    if(tr.isPercussion || tr.channel===9){ this.drum(v,out,t,m,amp); return }
    const program=tr.instrument
    const piano=program<8, bass=program>=32&&program<=37
    const synth=program>=38&&program<104
    const slap=!!(fx.slap||fx.pop||program===36||program===37)
    const acoustic=program===24||program===25
    const drive=program===29?2.8:program===30?6:0
    const muted=!!fx.palmMute||program===28
    const dead=note.type==='dead'||fx.dead
    const freq=hz(m)*(fx.harmonic||program===31?2:1)
    const d=Math.max(.035,dead?.07:muted?Math.min(.19,duration*.52):fx.staccato?duration*.38:
      fx.letRing?duration+.9:duration+(piano?.3:fx.hammer||fx.slide?.06:.008))
    if(!legato && !synth){
      this.transient(v,out,t,amp*(dead?1.7:slap?1:.22),dead?.085:slap?.056:.022,bass?1150:2700,'bandpass')
    }
    if(dead){this.tone(v,out,t,amp*.54,d,freq*1.9,freq);return}
    const gain=this.env(v,out,t,amp,d,legato?.012:synth?.028:.003,muted?.08:synth||drive?.87:slap?.2:.47)
    const filter=this.ctx.createBiquadFilter()
    v.nodes.push(filter)
    filter.type='lowpass'
    filter.Q.value=muted?.4:.8
    const brightness=muted?650:slap?7600:bass?2100:acoustic?6900:piano?5400:synth?3100:4200
    filter.frequency.setValueAtTime(brightness,t)
    filter.frequency.exponentialRampToValueAtTime(Math.max(freq*1.4,brightness*(synth?.75:.21)),t+Math.min(.45,d))
    filter.connect(gain)
    let input:AudioNode=filter
    if(drive){
      if(!this.shapers.has(drive))this.shapers.set(drive,[])
      let shaper=this.shapers.get(drive)!.pop()
      if(!shaper){
        shaper=this.ctx.createWaveShaper()
        shaper.curve=drives.get(drive)!
        shaper.oversample='2x'
      }
      v.shaper=shaper
      v.drive=drive
      v.nodes.push(shaper)
      shaper.connect(filter)
      input=shaper
    }
    const osc=this.ctx.createOscillator()
    if(fx.harmonic||program===31) osc.type='sine'
    else if(synth) osc.type=program%2?'sawtooth':'square'
    else osc.setPeriodicWave(
      slap?this.wave('slap',[1,.72,.39,.51,.24,.17,.12,.25]):
      bass?this.wave('bass',[1,.54,.27,.12,.04,.08]):
      piano?this.wave('piano',[1,.49,.24,.12,.19,.07,.04]):
      acoustic?this.wave('steel',[1,.58,.24,.34,.16,.1,.07,.035]):
      this.wave('electric',[1,.31,.4,.09,.13,.065,.08]))
    const slide=fx.slide, bend=fx.bend
    const from=slide==='inBelow'?-4:slide==='inAbove'?4:0
    const to=slide==='outDown'?-5:slide==='outUp'?5:slide && next!==undefined?next-m:0
    const bendAmount=bend?clamp(bend.semitones,-12,12):0
    const pre=bend?.type==='prebend'||bend?.type==='release'
    const endBend=bend?.type==='release'?0:bendAmount
    const target=(offset:number)=>freq*2**(offset/12)
    osc.frequency.setValueAtTime(target(from+(pre?bendAmount:0)),t)
    if(bend?.points?.length){
      let last=0,amount=0
      for(const point of bend.points){
        last=clamp(point.offset,last,1)
        amount=clamp(point.semitones,-12,12)
        const shift=from*Math.max(0,1-last/.15)+to*Math.max(0,(last-.75)/.25)
        osc.frequency.exponentialRampToValueAtTime(target(amount+shift),t+last*d)
      }
      if(last<1)osc.frequency.exponentialRampToValueAtTime(target(amount+to),t+d)
    }else{
      osc.frequency.exponentialRampToValueAtTime(target(pre?bendAmount:0),t+.15*d)
      osc.frequency.exponentialRampToValueAtTime(target(endBend),t+.61*d)
      osc.frequency.exponentialRampToValueAtTime(target(endBend+to),t+.98*d)
    }
    if(fx.vibrato || fx.trill){
      const lfo=this.ctx.createOscillator(),depth=this.ctx.createGain()
      v.nodes.push(depth)
      lfo.frequency.value=fx.trill?9:5.6
      depth.gain.value=fx.trill?90:22
      lfo.connect(depth).connect(osc.detune)
      this.schedule(v,lfo,t+d*.18,t+d)
    }
    if(piano || synth) this.tone(v,filter,t,.32,d*.92,freq*(piano?2.005:1.006))
    osc.connect(input)
    this.schedule(v,osc,t,t+d)
  }
}

export class AudioEngine {
  private ctx?:AudioContext
  private master?:DynamicsCompressorNode
  private limiter?:WaveShaperNode
  private synth?:Synth
  private generation=0
  private timer?:number
  private buses:Bus[]=[]
  private clickBus?:GainNode
  private selected=0
  private scheduler?:LookaheadScheduler
  private backingEl?:HTMLAudioElement
  private backingSrc?:MediaElementAudioSourceNode
  private backingBus?:Bus
  private backingUrl=''
  private backingState?:BackingTrack
  private backingError?:(msg:string)=>void
  private backingRun?:{
    origin:number; intro:number; startSec:number; speed:number
    cycleLength:number; framePaddingSec:number; lastCycle:number; errorReported:boolean
  }

  private ensureBackingEl(url:string){
    if(this.backingEl && this.backingUrl===url)return this.backingEl
    if(this.backingEl){
      this.backingEl.pause()
      this.backingEl.removeAttribute('src')
      this.backingEl.load()
    }
    this.backingSrc?.disconnect()
    this.backingSrc=undefined
    const el=new Audio()
    el.preload='auto'
    el.src=url
    // Keep original song pitch intact during slow practice speeds (e.g. 50%/75%).
    el.preservesPitch=true
    ;(el as HTMLAudioElement & {webkitPreservesPitch?:boolean}).webkitPreservesPitch=true
    this.backingEl=el
    this.backingUrl=url
    if(this.ctx && this.backingBus){
      try{
        this.backingSrc=this.ctx.createMediaElementSource(el)
        this.backingSrc.connect(this.backingBus.level)
      }catch{
        // Fallback: play via default element output if MediaElementSource fails.
        this.backingSrc=undefined
      }
    }
    return el
  }

  setBacking(bt?:BackingTrack,onError?:(msg:string)=>void){
    this.backingState=bt
    this.backingError=onError
    if(!bt?.audioUrl || bt.missing){
      if(this.backingEl){
        this.backingEl.pause()
        this.backingEl.removeAttribute('src')
        this.backingEl.load()
      }
      this.backingSrc?.disconnect()
      this.backingSrc=undefined
      this.backingEl=undefined
      this.backingUrl=''
      return
    }
    this.ensureBackingEl(bt.audioUrl)
  }

  private syncBacking(now:number){
    const run=this.backingRun
    const el=this.backingEl
    const bt=this.backingState
    if(!run || !el || !bt?.enabled){
      if(el && !el.paused)el.pause()
      return
    }
    const elapsed=now-run.origin
    if(elapsed<run.intro-0.01){
      if(!el.paused)el.pause()
      return
    }
    const raw=elapsed-run.intro
    const cycle=run.cycleLength?Math.max(0,Math.floor((raw+1e-6)/run.cycleLength)):0
    const bodyElapsed=run.cycleLength?raw-cycle*run.cycleLength:raw
    const scorePos=run.startSec+bodyElapsed*run.speed
    const audioPos=scorePos-run.framePaddingSec
    if(audioPos<0){
      if(!el.paused)el.pause()
      return
    }
    if(el.playbackRate!==run.speed)el.playbackRate=run.speed
    if(Number.isFinite(el.duration) && audioPos>=el.duration){
      if(!el.paused)el.pause()
      return
    }
    const wrapped=cycle!==run.lastCycle
    run.lastCycle=cycle
    const drift=Math.abs(el.currentTime-audioPos)
    if(el.paused || wrapped || drift>0.09){
      try{
        if(Number.isFinite(el.duration) && el.readyState>=1){
          el.currentTime=clamp(audioPos,0,Math.max(0,el.duration-0.01))
        }else if(audioPos>0 && wrapped){
          el.currentTime=audioPos
        }else if(audioPos>0 && el.paused && el.readyState>=1){
          el.currentTime=audioPos
        }
      }catch{
        // Metadata may still be loading; retry on next tick.
      }
      if(el.paused){
        el.play().catch((err)=>{
          if(!run.errorReported && err?.name!=='AbortError'){
            run.errorReported=true
            this.backingError?.('无法解码或播放音频轨，请检查浏览器是否支持该音频格式。')
          }
        })
      }
    }
  }

  select(index:number){
    this.selected=index
    if(this.ctx)this.scheduler?.select(index,this.ctx.currentTime)
  }
  mix(tracks:Track[],backing?:BackingTrack){
    if(backing!==undefined)this.backingState=backing
    const bt=this.backingState
    const btSolo=!!(bt?.enabled && bt.solo)
    const solo=tracks.some(t=>t.solo)||btSolo
    this.buses.forEach((bus,i)=>{
      const tr=tracks[i]
      if(!tr)return
      const {level,pan}=bus
      const t=level.context.currentTime
      const volume=tr.muted||solo&&!tr.solo?0:(tr.volume/127)**1.4
      const balance=clamp((tr.pan-64)/63,-1,1)
      if(volume!==bus.volume){
        if(bus.volume===undefined)level.gain.value=volume
        else level.gain.setTargetAtTime(volume,t,.008)
        bus.volume=volume
      }
      if(balance!==bus.balance){
        if(bus.balance===undefined)pan.pan.value=balance
        else pan.pan.setTargetAtTime(balance,t,.008)
        bus.balance=balance
      }
    })
    if(bt){
      const vol=!bt.enabled||bt.muted||solo&&!bt.solo?0:(bt.volume/127)**1.4
      const balance=clamp((bt.pan-64)/63,-1,1)
      if(this.backingBus && this.backingSrc){
        const t=this.backingBus.level.context.currentTime
        if(vol!==this.backingBus.volume){
          if(this.backingBus.volume===undefined)this.backingBus.level.gain.value=vol
          else this.backingBus.level.gain.setTargetAtTime(vol,t,.008)
          this.backingBus.volume=vol
        }
        if(balance!==this.backingBus.balance){
          if(this.backingBus.balance===undefined)this.backingBus.pan.pan.value=balance
          else this.backingBus.pan.pan.setTargetAtTime(balance,t,.008)
          this.backingBus.balance=balance
        }
      }else if(this.backingEl){
        this.backingEl.volume=clamp(vol,0,1)
      }
    }
  }
  stop(){
    this.generation++
    window.clearInterval(this.timer)
    this.timer=undefined
    this.scheduler=undefined
    this.backingRun=undefined
    if(this.backingEl && !this.backingEl.paused)this.backingEl.pause()
    this.synth?.stop()
    for(const {level,pan} of this.buses){
      level.disconnect()
      pan.disconnect()
    }
    this.clickBus?.disconnect()
    this.clickBus=undefined
    this.buses=[]
  }
  dispose(){
    this.stop()
    this.backingSrc?.disconnect()
    this.backingSrc=undefined
    this.backingBus?.level.disconnect()
    this.backingBus?.pan.disconnect()
    this.backingBus=undefined
    if(this.backingEl){
      this.backingEl.pause()
      this.backingEl.removeAttribute('src')
      this.backingEl.load()
      this.backingEl=undefined
      this.backingUrl=''
    }
    this.master?.disconnect()
    this.limiter?.disconnect()
    void this.ctx?.close()
    this.ctx=this.master=this.limiter=this.synth=undefined
  }
  async play(score:Score,options:PlayOptions & {onAudioError?:(msg:string)=>void}={}){
    this.stop()
    const generation=this.generation
    this.selected=options.trackIndex??0
    const ctx=this.ctx??=new AudioContext()
    await ctx.resume()
    if(this.generation!==generation)return
    const synth=this.synth??=new Synth(ctx)
    if(!this.master){
      this.master=ctx.createDynamicsCompressor()
      this.master.threshold.value=-12
      this.master.ratio.value=6
      this.master.attack.value=.003
      this.master.release.value=.12
      this.limiter=ctx.createWaveShaper()
      this.limiter.curve=ceiling
      this.master.connect(this.limiter).connect(ctx.destination)
    }
    const bt=score.backingTrack
    this.backingState=bt
    this.backingError=options.onAudioError
    if(bt?.audioUrl && !bt.missing){
      // Route backing track directly to destination so the mastered original song
      // is NOT squashed by the synth DynamicsCompressor.
      if(!this.backingBus){
        const level=ctx.createGain(),pan=ctx.createStereoPanner()
        level.connect(pan).connect(ctx.destination)
        this.backingBus={level,pan}
      }
      const el=this.ensureBackingEl(bt.audioUrl)
      if(!this.backingSrc){
        try{
          this.backingSrc=ctx.createMediaElementSource(el)
          this.backingSrc.connect(this.backingBus.level)
        }catch{
          this.backingSrc=undefined
        }
      }
    }
    const master=this.master
    const plan=timeline(score,options)
    this.clickBus=ctx.createGain()
    this.clickBus.connect(master)
    this.buses=score.tracks.map(()=>{
      const level=ctx.createGain(),pan=ctx.createStereoPanner()
      level.connect(pan).connect(master)
      return {level,pan}
    })
    this.mix(score.tracks,bt)
    const speed=clamp(options.speed||100,25,200)/100
    const body=plan.seconds-plan.intro
    const origin=ctx.currentTime+.08
    if(bt?.audioUrl && !bt.missing && this.backingEl){
      const padSec=(bt.framePadding||0)/(bt.sampleRate||GP_AUDIO_SAMPLE_RATE)
      const initialPos=plan.audioStartSeconds-padSec
      this.backingRun={
        origin,intro:plan.intro,startSec:plan.audioStartSeconds,speed,
        cycleLength:options.loop && body>=.001?body:0,
        framePaddingSec:padSec,lastCycle:0,errorReported:false,
      }
      if(initialPos>=0 && this.backingEl.readyState>=1){
        try{this.backingEl.currentTime=clamp(initialPos,0,Math.max(0,this.backingEl.duration-0.01))}catch{}
      }
    }
    const scheduler=this.scheduler=new LookaheadScheduler(plan,{...options,trackIndex:this.selected},origin,(event,at)=>{
      if(event.kind==='click')synth.click(this.clickBus!,at,event.accent)
      else {
        const bus=this.buses[event.index]
        if(bus.volume)synth.strike(bus.level,at,score.tracks[event.index],event)
      }
    })
    const pump=()=>{
      if(generation!==this.generation)return
      const now=ctx.currentTime
      this.syncBacking(now)
      if(scheduler.pump(now) && generation===this.generation){
        this.stop()
        options.onEnd?.()
      }
    }
    this.timer=window.setInterval(pump,PUMP_MS)
    pump()
  }
}
