import type {Playhead} from '../types/score'
import type {AudioEvent, Event, PlayOptions} from './timeline'

export const PUMP_MS=25
export const LOOKAHEAD_SECONDS=.14
const EPSILON=1e-7
type Plan={events:Event[];intro:number;seconds:number}
type Dispatch=(event:AudioEvent,when:number)=>void
type Marker={at:number;head:Playhead}

// First event strictly after time. A resumed tab or a different track can
// seek directly into the precompiled timeline without replaying old beats.
function upperBound(events:{at:number}[],time:number){
  let low=0,high=events.length
  while(low<high){
    const mid=(low+high)>>>1
    if(events[mid].at<=time)low=mid+1
    else high=mid
  }
  return low
}

/** Only AudioContext.currentTime advances this clock. The interval is a wake-up
 * request, never a source of timestamps. Cursor events are observed at their
 * actual onset, independently of the audio scheduling horizon. */
export class LookaheadScheduler {
  private audio:AudioEvent[]=[]
  private markers:Marker[][]=[]
  private counts:{at:number;count:number}[]=[]
  private lastCount=0
  private track:number
  private nextMarkerAt=0
  private cycleLength:number
  private cycle=0
  private index=0
  private first=0

  constructor(private plan:Plan,private options:PlayOptions,private origin:number,private emit:Dispatch){
    this.track=options.trackIndex??0
    const body=plan.seconds-plan.intro
    this.cycleLength=options.loop && body>=.001?body:0
    for(const event of plan.events){
      if(event.kind==='cursor'){
        (this.markers[event.index]??=[]).push(event)
      }else{
        this.audio.push(event)
        if(event.kind==='click' && event.count)this.counts.push({at:event.at,count:event.count})
      }
    }
    this.first=this.counts.length
  }

  select(track:number,now:number){
    this.track=track
    this.nextMarkerAt=0
    this.publish(now-this.origin)
  }

  private pass(elapsed:number){
    return this.cycleLength?Math.max(0,Math.floor((elapsed-this.plan.intro+EPSILON)/this.cycleLength)):0
  }

  private publish(elapsed:number){
    if(elapsed+EPSILON<0)return
    if(this.counts.length){
      const count=elapsed+EPSILON>=this.plan.intro?0:this.counts[upperBound(this.counts,elapsed+EPSILON)-1]?.count
      if(count!==undefined && count!==this.lastCount){
        this.lastCount=count
        this.options.onCount?.(count)
      }
    }
    if(elapsed+EPSILON<this.plan.intro || elapsed+EPSILON<this.nextMarkerAt)return
    const markers=this.markers[this.track]
    if(!markers?.length)return
    const offset=this.pass(elapsed)*this.cycleLength
    const index=upperBound(markers,elapsed-offset+EPSILON)-1
    this.nextMarkerAt=offset+(markers[index+1]?.at??(this.cycleLength?this.plan.seconds:Infinity))
    if(index<0)return
    const {at,head}=markers[index]
    const elapsedMs=Math.max(0,Math.min(head.durationMs,(elapsed-offset-at)*1000))
    this.options.onBeat?.({...head,elapsedMs})
  }

  pump(now:number){
    const elapsed=now-this.origin
    // A wake-up can miss several subdivisions. Only tolerate floating-point
    // roundoff, never move a whole timer interval of attacks onto this frame.
    const earliest=elapsed-EPSILON
    const horizon=elapsed+LOOKAHEAD_SECONDS
    // Discard missed attacks after suspension. Never queue a burst of notes
    // at "now" or replay the count-in on the next pass through the loop.
    if(this.index<this.audio.length && this.cycle*this.cycleLength+this.audio[this.index].at<earliest){
      this.cycle=this.pass(earliest)
      this.index=upperBound(this.audio,earliest-this.cycle*this.cycleLength)
    }
    for(;;){
      if(this.index===this.audio.length){
        if(!this.cycleLength || this.first===this.audio.length)break
        this.index=this.first
        this.cycle++
      }
      const event=this.audio[this.index]
      const at=this.cycle*this.cycleLength+event.at
      if(at>horizon+EPSILON)break
      this.emit(event,Math.max(now,this.origin+at))
      this.index++
    }
    this.publish(elapsed)
    return !this.cycleLength && elapsed>=this.plan.seconds+.05
  }
}
