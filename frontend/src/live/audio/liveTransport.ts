import {timeline,type Event} from '../../services/timeline'
import {createPlayhead} from '../../services/playhead'
import {Synth} from '../../services/audioEngine'
import type {Score,BackingTrack} from '../../types/score'
import {alignmentGrid,type Alignment} from './alignment'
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
  readonly grid
  mapping:Alignment
  private backing?:BackingTrack
  private sound:Sound='silent'
  private mix:Score
  private mediaError=false
  onError=(message:string)=>{}
  transpose=0
  private initialRate=1
  setInitialRate(rate:number){
    this.initialRate=rate
    this.setLiveRate(rate)
    this.mapping=this.grid.mapping(this.backing,rate)
    this.syncBacking(true)
  }
  get recordingTime(){
    const el=this.backingEl
    return el&&!el.paused&&!el.seeking?el.currentTime:undefined
  }
  rate=1
  position=0
  playing=false
  pulse=-Infinity
  constructor(readonly score:Score,private now=()=>performance.now()/1000,plan=timeline({...score,backingTrack:undefined},{metronome:true})){
    this.mix=score
    this.grid=alignmentGrid(score)
    this.backing=score.backingTrack
    this.mapping=this.grid.mapping(this.backing,this.initialRate)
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
  private releaseBacking(){
    const el=this.backingEl
    this.backingEl=undefined
    el?.pause()
    el?.removeAttribute('src')
    el?.load()
    this.mediaError=false
  }
  setBacking(bt?:BackingTrack){
    this.configure(this.sound,{...this.mix,backingTrack:bt})
  }
  configure(sound:Sound,mix:Score){
    const changed=this.backing!==mix.backingTrack
    if(changed){
      if(this.backing?.audioUrl!==mix.backingTrack?.audioUrl||mix.backingTrack?.missing)this.releaseBacking()
      this.backing=mix.backingTrack
      this.mapping=this.grid.mapping(this.backing,this.initialRate)
    }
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
      if(changed)this.syncBacking(true)
    }
  }
  private syncBacking(force=false){
    const el=this.backingEl,bt=this.mix.backingTrack
    if(!el||!bt||!this.playing||this.sound!=='band'||this.mediaError)return
    const {time,slope}=this.mapping.at(this.position)
    if(time<0||time>=el.duration||!bt.enabled||!Number.isFinite(time)){if(!el.paused)el.pause();return}
    const speed=clamp(this.rate*slope,.25,4)
    if(Math.abs(el.playbackRate-speed)>.001)el.playbackRate=speed
    if(force||el.paused||Math.abs(el.currentTime-time)>.125)el.currentTime=time
    if(el.paused)void el.play().catch(e=>{
      if(this.backingEl===el&&e.name!=='AbortError'){this.mediaError=true;this.onError('无法播放原曲，请检查音频格式或播放权限')}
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
        const track=this.mix.tracks[e.index]
        const shift=track.isPercussion||track.channel===9?0:this.transpose
        const note=shift?{...e.note,midi:clamp(e.note.midi+shift,0,127)}:e.note
        const next=e.next===undefined?undefined:clamp(e.next+shift,0,127)
        this.synth.strike(this.buses[e.index],at,track,{...e,note,next,duration:e.duration/this.rate})
      }
    }
  }
  dispose(){
    this.pause()
    this.synth?.dispose()
    this.releaseBacking()
    void this.ctx?.close()
  }
}
