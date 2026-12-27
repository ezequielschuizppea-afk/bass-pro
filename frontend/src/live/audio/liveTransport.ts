import {timeline,type Event} from '../../services/timeline'
import {createPlayhead} from '../../services/playhead'
import {Synth} from '../../services/audioEngine'
import type {Score} from '../../types/score'
import {clamp} from '../../utils/music'
import type {Sound} from '../settings'

type Cursor=Extract<Event,{kind:'cursor'}>
function lowerBound(events:Event[],time:number){
  let lo=0,hi=events.length
  while(lo<hi){
    const mid=(lo+hi)>>1
    if(events[mid].at<time)lo=mid+1
    else hi=mid
  }
  return lo
}
export class LiveTransport {
  readonly head=createPlayhead()
  readonly plan
  private cursors:Cursor[][]
  private previous?:Cursor
  private published=-Infinity
  private next=0
  private last=0
  private selected=0
  private ctx?:AudioContext
  private synth?:Synth
  private buses:GainNode[]=[]
  private click?:GainNode
  private backingEl?:HTMLAudioElement
  private sound:Sound='silent'
  private mix:Score
  private mediaError=false
  onError=(message:string)=>{}
  rate=1
  position=0
  playing=false
  pulse=-Infinity
  constructor(readonly score:Score,private now=()=>performance.now()/1000,plan=timeline(score,{metronome:true})){
    this.mix=score
    this.plan=plan
    this.cursors=score.tracks.map(()=>[])
    for(const e of this.plan.events)if(e.kind==='cursor')this.cursors[e.index].push(e)
  }
  get cursor(){
    const lane=this.cursors[this.selected]
    return lane[Math.max(0,lowerBound(lane,this.position+1e-6)-1)]
  }
  select(index:number){this.selected=index;this.publish(true)}
  private integrate(now:number){
    if(this.playing)this.position+=Math.max(0,now-this.last)*this.rate
    this.last=Math.max(this.last,now)
  }
  setLiveRate(rate:number){
    this.integrate(this.now())
    this.rate=clamp(rate,.5,1.8)
  }
  seekTo(measure:number,beat=0){
    const target=this.cursors[this.selected].find(e=>e.head.measure===measure&&e.head.beat===beat)
    if(target)this.seekSeconds(target.at)
  }
  seekSeconds(time:number){
    this.position=clamp(time,0,this.plan.seconds)
    this.last=this.now()
    this.resetQueue()
    this.publish(true)
    this.syncBacking(true)
  }
  private resetQueue(){
    this.next=lowerBound(this.plan.events,this.position-1e-6)
    this.synth?.stop(()=>{})
    this.pulse=-Infinity
  }
  play(lateSeconds=0){
    if(this.playing)return
    if(this.position>=this.plan.seconds)this.seekSeconds(0)
    // A late trigger advances the phase, but keeps the initial attack queued.
    this.last=this.now()-lateSeconds
    this.playing=true
    this.published=-Infinity
    this.pump()
  }
  pause(){
    this.integrate(this.now())
    this.playing=false
    this.resetQueue()
    this.backingEl?.pause()
    this.head.publish(null)
  }
  private publish(force=false){
    if(!this.playing)return
    const e=this.cursor
    if(!force&&this.previous===e&&this.last-this.published<.075)return
    this.previous=e
    this.published=this.last
    this.head.publish({...e.head,elapsedMs:(this.position-e.at)*1000/this.rate,
      durationMs:e.head.durationMs/this.rate})
  }
  configure(sound:Sound,mix:Score){
    this.mix=mix
    if(this.sound!==sound){
      this.sound=sound
      this.resetQueue()
      if(sound!=='band')this.backingEl?.pause()
    }
    if(sound==='silent')return
    if(!this.ctx){
      const ctx=this.ctx=new AudioContext()
      this.synth=new Synth(ctx)
      const master=ctx.createDynamicsCompressor()
      master.connect(ctx.destination)
      this.click=ctx.createGain()
      this.click.gain.value=.45
      this.click.connect(master)
      this.buses=mix.tracks.map(t=>{
        const out=ctx.createGain(),pan=ctx.createStereoPanner()
        pan.pan.value=clamp((t.pan-64)/63,-1,1)
        out.connect(pan).connect(master)
        return out
      })
    }
    if(this.ctx.state==='suspended')void this.ctx.resume()
    const bt=mix.backingTrack
    const solo=mix.tracks.some(t=>t.solo)||bt?.enabled&&bt.solo
    this.buses.forEach((bus,i)=>{
      const t=mix.tracks[i]
      bus.gain.setTargetAtTime(t.muted||solo&&!t.solo?0:(t.volume/127)**1.4,this.ctx!.currentTime,.008)
    })
    if(bt?.audioUrl&&!bt.missing&&sound==='band'){
      if(!this.backingEl){
        this.backingEl=new Audio(bt.audioUrl)
        this.backingEl.preservesPitch=true
      }
      this.backingEl.volume=!bt.enabled||bt.muted||solo&&!bt.solo?0:clamp(bt.volume/127,0,1)
    }
  }
  private syncBacking(force=false){
    const el=this.backingEl,bt=this.mix.backingTrack
    if(!el||!bt||!this.playing||this.sound!=='band'||this.mediaError)return
    const time=this.position-(bt.framePadding||0)/(bt.sampleRate||44100)
    if(time<0||time>=el.duration||!bt.enabled){if(!el.paused)el.pause();return}
    if(Math.abs(el.playbackRate-this.rate)>.001)el.playbackRate=this.rate
    if(force||el.paused||Math.abs(el.currentTime-time)>.125)el.currentTime=time
    if(el.paused)void el.play().catch(e=>{
      if(e.name!=='AbortError'){this.mediaError=true;this.onError('无法播放原曲，请检查音频格式或播放权限')}
    })
  }
  pump(){
    if(!this.playing)return
    const now=this.now()
    this.integrate(now)
    if(this.position>=this.plan.seconds){this.pause();this.seekSeconds(0);return}
    this.publish()
    this.syncBacking()
    const events=this.plan.events
    // Only commit the next 55 ms to hardware. Subsequent attacks are
    // projected from the integral, never from the original wall clock.
    while(this.next<events.length){
      const e=events[this.next],dt=(e.at-this.position)/this.rate
      if(dt>.055)break
      this.next++
      if(dt<-.08||e.kind==='cursor')continue
      if(e.kind==='click')this.pulse=now+dt
      if(!this.ctx||!this.synth||this.sound==='silent')continue
      const at=this.ctx.currentTime+Math.max(0,dt)
      if(this.sound==='click'&&e.kind==='click')this.synth.click(this.click!,at,e.accent)
      if(this.sound==='band'&&e.kind==='strike'){
        this.synth.strike(this.buses[e.index],at,this.mix.tracks[e.index],{...e,duration:e.duration/this.rate})
      }
    }
  }
  dispose(){
    this.pause()
    this.synth?.dispose()
    this.backingEl?.removeAttribute('src')
    this.backingEl?.load()
    void this.ctx?.close()
  }
}
