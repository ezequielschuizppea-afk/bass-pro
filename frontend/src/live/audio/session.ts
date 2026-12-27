import type {Score} from '../../types/score'
import type {Settings} from '../settings'
import {LiveTransport} from './liveTransport'
import {frameAt,shiftChroma} from './scoreFingerprint'
import {prepare} from './prepare'
import {reference,type Analysis} from './recording'
import {LiveListener,type Observation} from './liveListener'
import {MusicAutoStart} from './musicAutoStart'
import {StickDetector} from './stickDetector'
import {ScoreFollower} from './scoreFollower'
import {clamp} from '../../utils/music'

const now=()=>performance.now()/1000
const mixes=new WeakMap<Score,Score>()
export type Simulation='sticks'|'intro'|'fast'|'slow'
export class Session {
  tr:LiveTransport
  follower:ScoreFollower
  listener:LiveListener
  sticks=new StickDetector()
  music=new MusicAutoStart()
  db=-90
  noise=-65
  mic=false
  opening=false
  message=''
  analysis?:Analysis
  analysisStatus=''
  simulation?:Simulation
  pending?:number
  private simStart=0
  private simOrigin=0
  private simIndex=0
  private lastSample=0
  private lastAudible=-Infinity
  private timer?:number
  private disposed=false
  private micVersion=0
  mix:Score
  constructor(public score:Score,public settings:Settings){
    this.mix=mixes.get(score)??score
    const {plan,frames}=prepare(score,settings.listenFocus)
    this.tr=new LiveTransport(score,now,plan)
    this.tr.transpose=settings.transposeMode==='manual'?settings.transposeSemitones:0
    this.tr.setInitialRate(settings.initialRate)
    this.tr.onError=m=>this.message=m
    this.follower=new ScoreFollower(frames,this.tr)
    this.listener=new LiveListener(()=>this.settings,f=>this.observe(f))
  }
  start(){
    this.timer=window.setInterval(()=>this.tick(),14)
  }
  apply(s:Settings){
    const old=this.settings
    this.settings=s
    this.tr.transpose=s.transposeMode==='manual'?s.transposeSemitones:0
    if(old.initialRate!==s.initialRate){
      this.tr.setInitialRate(s.initialRate)
      this.rebuild()
    }
    if(old.listenFocus!==s.listenFocus||old.referenceSource!==s.referenceSource)this.rebuild()
    if(old.matchProfile!==s.matchProfile||old.transposeMode!==s.transposeMode||
      old.transposeSemitones!==s.transposeSemitones)this.follower.reset()
    if(old.deviceId!==s.deviceId&&(this.mic||this.opening))void this.listen()
    if(old.stickEnabled!==s.stickEnabled||old.stickCount!==s.stickCount){
      this.sticks.reset()
      this.pending=undefined
    }
    if(old.musicEnabled!==s.musicEnabled)this.music.reset()
    if(old.followEnabled!==s.followEnabled)this.follower.reset()
    if(old.sound!==s.sound)this.tr.configure(s.sound,this.mix)
    if(s.followEnabled&&(this.mic||this.simulation)&&this.tr.playing)
      this.tr.setLiveRate(clamp(this.tr.rate,s.minRate,s.maxRate))
  }
  rebuild(){this.follower=new ScoreFollower(reference(this),this.tr)}
  updateMix(mix:Score){
    const before=this.mix.backingTrack,after=mix.backingTrack
    this.mix=mix
    mixes.set(this.score,mix)
    this.score.backingTrack=after
    this.tr.configure(this.settings.sound,mix)
    if(before?.audioUrl!==after?.audioUrl){
      this.analysis=undefined
      if(before?.audioUrl?.startsWith('blob:'))URL.revokeObjectURL(before.audioUrl)
    }
    if(before?.audioUrl!==after?.audioUrl||before?.syncPoints!==after?.syncPoints||
      before?.framePadding!==after?.framePadding||before?.useSyncPoints!==after?.useSyncPoints)this.rebuild()
  }
  get current(){return frameAt(this.follower.frames,this.tr.position)}
  private observe(f:Observation){
    this.db=f.db
    this.noise=f.noiseDb
    if(this.listener.analyzer.calibrating&&!this.simulation)return
    const s=this.settings
    if(this.tr.playing){
      const audible=f.db>f.noiseDb+5
      if(audible)this.lastAudible=f.time
      // Keep intervening rests in the rhythm history so isolated kicks at
      // slower tempos do not look like a disconnected microphone.
      if(s.followEnabled&&(audible||s.matchProfile==='rhythm'&&f.time-this.lastAudible<.95))
        this.follower.observe(f,s)
      else if(!audible)this.follower.confidence*=.95
      return
    }
    if(this.pending!==undefined)return
    if(s.stickEnabled){
      const trigger=this.sticks.push(f,s)
      if(this.sticks.detecting)this.music.reset()
      if(trigger){
        this.pending=trigger.startAt
        if(s.useStickTempo){
          const rate=trigger.bpm/this.current.nominalBpm
          this.tr.setLiveRate(s.followEnabled?clamp(rate,s.minRate,s.maxRate):rate)
        }
        return
      }
    }
    if(s.musicEnabled&&!(s.stickEnabled&&this.sticks.detecting)){
      if(s.matchIntro&&f.db>=f.noiseDb+s.musicThresholdDb)this.follower.observe(f,s,true)
      else if(s.matchIntro)this.follower.reset()
      if(this.music.push(f,s)){
        if(s.matchIntro)this.follower.matchIntro(s)
        this.play()
      }
    }
  }
  private tick(){
    const time=now()
    const playing=this.tr.playing
    this.tr.pump()
    if(playing&&!this.tr.playing)this.cancel()
    if(this.simulation&&time-this.lastSample>=.024)this.sample(time)
    if(this.pending!==undefined&&time>=this.pending){
      const late=time-this.pending
      this.pending=undefined
      this.play(late)
      if(this.simulation==='sticks'){this.simulation=undefined;this.db=-90}
    }
  }
  play(late=0){
    this.pending=undefined
    this.tr.configure(this.settings.sound,this.mix)
    this.follower.reset()
    this.tr.play(late)
  }
  pause(){
    this.tr.pause()
    this.cancel()
  }
  seek(measure:number,beat=0){
    this.tr.seekTo(measure,beat)
    this.follower.reset()
    this.simOrigin=this.tr.position
    this.simStart=now()
    this.simIndex=0
  }
  cancel(){
    this.lastAudible=-Infinity
    this.simulation=undefined
    this.pending=undefined
    this.music.reset()
    this.sticks.reset()
    this.follower.reset()
    this.db=-90
  }
  stopMic(){
    ++this.micVersion
    this.listener.close()
    this.mic=this.opening=false
    this.cancel()
  }
  async listen(calibrate=false){
    this.stopMic()
    this.message=''
    const version=this.micVersion
    this.opening=true
    try{
      this.tr.configure(this.settings.sound,this.mix)
      if(await this.listener.open()){
        this.mic=true
        if(calibrate)this.listener.analyzer.calibrate()
      }
    }catch(e){
      if(this.disposed||version!==this.micVersion)return
      this.listener.close()
      this.message=!navigator.mediaDevices?.getUserMedia?(e as Error).message:'无法开启麦克风，请检查权限和输入设备'
    }finally{if(version===this.micVersion)this.opening=false}
  }
  simulate(kind:Simulation){
    this.stopMic()
    this.message=''
    const s=this.settings
    this.tr.configure(s.sound,this.mix)
    if(kind==='sticks'||kind==='intro'){
      this.tr.pause()
      this.seek(0)
      this.tr.setLiveRate(1)
    }else if(!this.tr.playing)this.play()
    this.simulation=kind
    this.simStart=now()
    this.simOrigin=this.tr.position
    this.simIndex=0
  }
  private sample(time:number){
    this.lastSample=time
    const elapsed=time-this.simStart
    if(this.simulation==='sticks'){
      const period=60/128
      const pulse=elapsed>=this.simIndex*period&&this.simIndex<this.settings.stickCount
      if(pulse)this.simIndex++
      this.listener.inject({time:pulse?this.simStart+(this.simIndex-1)*period:time,db:pulse?-13:-73,noiseDb:-66,crest:pulse?8:1,
        midOnset:pulse?.7:0,highOnset:pulse?.95:0,onset:pulse?1:0,lowOnset:0,chroma:new Float32Array(12)})
      if(elapsed>(this.settings.stickCount+2)*period&&this.pending===undefined){
        this.cancel()
        this.message='未触发，请检查鼓棒速度范围和灵敏度'
      }
      return
    }
    const rate=this.simulation==='fast'?1.18:this.simulation==='slow'?.84:1
    const sec=this.simOrigin+elapsed*rate
    if(sec>=this.tr.plan.seconds){this.cancel();return}
    const {onset,lowOnset,highOnset,chroma}=frameAt(this.follower.frames,sec)
    this.listener.inject({time,onset,lowOnset,highOnset,midOnset:highOnset,chroma:shiftChroma(chroma,this.tr.transpose),
      db:Math.hypot(...chroma)||onset>.1?-19:-70,noiseDb:-65,crest:2.2})
  }
  dispose(){
    this.disposed=true
    clearInterval(this.timer)
    this.stopMic()
    this.tr.dispose()
  }
}
