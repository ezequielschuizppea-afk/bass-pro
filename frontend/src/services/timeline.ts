import type {Beat, Header, Meter, Note, Playhead, Score} from '../types/score'
import {beatLength, clamp, measureDuration} from '../utils/music'

export interface PlayOptions {
  startMeasure?:number
  startBeat?:number
  trackIndex?:number
  speed?:number
  metronome?:boolean
  countIn?:boolean
  loop?:boolean
  loopEnd?:number
  onBeat?:(head:Playhead)=>void
  onCount?:(remaining:number)=>void
  onEnd?:()=>void
}
export type Strike = {
  kind:'strike'; at:number; duration:number; index:number; note:Note; beat:Beat
  next?:number; legato?:boolean
}
type Tick={kind:'click';at:number;accent:boolean;count?:number}
type Cursor={kind:'cursor';at:number;head:Playhead;index:number}
export type Event=Strike|Tick|Cursor
export type AudioEvent=Strike|Tick

// Each repeat owns its pass counter. Keep the final pass available to the
// following alternate ending even though the closing repeat has been popped.
export function playOrder(headers:Header[],end=headers.length-1){
  const stack:{start:number;pass:number}[]=[]
  const order:number[]=[]
  let lastPass=1
  let pc=0
  for(let steps=0;pc<=end && pc<headers.length;steps++){
    if(steps>100000 || order.length>50000) throw new Error('Repeat structure is too long to play')
    const bar=headers[pc]
    if(bar.repeatOpen && stack[stack.length-1]?.start!==pc) stack.push({start:pc,pass:1})
    const active=stack[stack.length-1]
    const pass=active?.pass??lastPass
    if(!bar.repeatAlternative || bar.repeatAlternative & (1<<(pass-1))) order.push(pc)
    if(bar.repeatClose && bar.repeatClose>0){
      const section=active??{start:0,pass:1}
      if(!active) stack.push(section)
      if(section.pass<clamp(bar.repeatClose,2,32)){
        section.pass++
        pc=section.start
        continue
      }
      lastPass=section.pass
      stack.pop()
    }else if(!active && !bar.repeatAlternative) lastPass=1
    pc++
  }
  return order
}

type TempoPoint={q:number;bpm:number;linear:boolean}
type TempoSegment={q:number;bpm:number;slope:number}

// Map GP's relative positions to the common quarter-note grid first. Linear
// ramps can cross several bar lines, including changes of time signature.
export function barMap(score:Score){
  let meter=score.meta.timeSignature
  let key=score.meta.keySignature
  let q=0
  const changes=new Map<number,TempoPoint>()
  const mark=(q:number,bpm:number,linear=false)=>changes.set(q,{q,bpm,linear})
  mark(0,score.meta.tempo)
  const grid=score.measures.map((bar,i)=>{
    meter=bar.timeSignature||meter
    key=bar.keySignature||key
    const from=q
    const length=meter.num*4/meter.den
    q+=length
    for (const track of score.tracks){
      let pos=from
      for(const beat of track.measures[i]?.beats||[]){
        if(beat.tempo) mark(pos,beat.tempo)
        pos+=beatLength(beat)
      }
    }
    for(const change of bar.tempoChanges??[]){
      if(change.bpm>0) mark(from+clamp(change.position,0,1)*length,change.bpm,change.linear)
    }
    if(bar.tempo) mark(from,bar.tempo,changes.get(from)?.linear)
    return {from,end:q,meter,key}
  })
  const bt=score.backingTrack
  if(bt && bt.enabled && bt.useSyncPoints!==false && bt.syncPoints?.length){
    for(const sp of bt.syncPoints){
      if(sp.barOccurrence)continue
      const g=grid[sp.bar]
      if(!g || !(sp.modifiedTempo>0))continue
      const posQ=g.from+clamp(sp.position,0,1)*(g.end-g.from)
      mark(posQ,sp.modifiedTempo,false)
    }
  }
  const points=[...changes.values()].sort((a,b)=>a.q-b.q)
  let i=0
  return grid.map(({from,end,meter,key})=>{
    const marks:TempoSegment[]=[]
    while(i+1<points.length && points[i+1].q<=from) i++
    for(;;i++){
      const point=points[i],next=points[i+1]
      const slope=point.linear && next ? (next.bpm-point.bpm)/(next.q-point.q) : 0
      const start=Math.max(from,point.q)
      marks.push({q:start-from,bpm:point.bpm+(start-point.q)*slope,slope})
      if(!next || next.q>=end){
        // In an overfilled edited bar a held note can extend beyond the
        // printed meter. Do not extrapolate a ritardando down to zero BPM.
        if(slope) marks.push({q:end-from,bpm:point.bpm+(end-point.q)*slope,slope:0})
        break
      }
    }
    return {meter,key,tempo:Math.round(marks[0].bpm),marks}
  })
}
function pulse(meter:Meter){
  return 4/meter.den * (meter.den===8 && meter.num>=6 && meter.num%3===0 ? 3 : 1)
}

export function timeAt(marks:TempoSegment[],q:number,speed:number){
  let minutes=0,bpm=marks[0].bpm
  for(let i=0;i<marks.length;i++){
    const mark=marks[i], next=marks[i+1]
    const span=(next ? Math.min(q,next.q):q)-mark.q
    bpm=mark.bpm+span*mark.slope
    // Integrate 1 / BPM over a linear ramp. Constant tempo takes the fast path.
    minutes+=mark.slope ? Math.log1p(span*mark.slope/mark.bpm)/mark.slope : span/mark.bpm
    if(!next || next.q>q) break
  }
  return {seconds:minutes*60/speed,bpm:Math.round(bpm)}
}

type BeatTime={beat:Beat;index:number;at:number;end:number;bpm:number;attack:boolean}
const tied=(note:Note)=>note.type==='tie'||!!note.continuation

function fitGraceNotes(times:BeatTime[]){
  for(let i=0;i<times.length;i++){
    if(!times[i].beat.graceNotes)continue
    const start=i
    while(times[i+1]?.beat.graceNotes)i++
    const prev=times[start-1],next=times[i+1]
    const before=prev && (times[start].beat.graceNotes==='BeforeBeat'||!next)
    const donor=before?prev:next
    if(!donor)continue
    const count=i-start+1
    const total=Math.min(.05*count,(donor.end-donor.at)*.4)
    const at=before?prev.end-total:next.at
    if(before) prev.end=at
    else next.at+=total
    for(let j=start;j<=i;j++){
      times[j].at=at+total*(j-start)/count
      times[j].end=at+total*(j-start+1)/count
    }
  }
}

/** Convert one common quarter-note grid to seconds, then place *all* tracks
 * on that grid. A mid-beat tempo change affects even tracks sustaining notes. */
export function timeline(score:Score,options:PlayOptions={}){
  const bars=barMap(score)
  const start=options.startMeasure||0
  const speed=clamp(options.speed||100,25,200)/100
  // A practice loop plays only the selected passage. A printed repeat can
  // otherwise jump outside its start or retrigger a partial first measure.
  const order=options.loop
    ? score.measures.map((_,i)=>i).slice(start,(options.loopEnd??(score.measures.length-1))+1)
    : playOrder(score.measures)
  const first=order.indexOf(start)
  if(first<0) throw new Error('Choose a playable bar before the loop end')
  const events:Event[]=[]
  const tails=score.tracks.map(()=>new Map<number|string,Strike>())
  let elapsed=0
  if(options.countIn){
    const {meter,tempo}=bars[start]
    const step=pulse(meter)
    const count=Math.round(meter.num*4/meter.den/step)
    for(let i=0;i<count;i++){
      events.push({kind:'click',at:elapsed,accent:i===0,count:count-i})
      elapsed+=step*60/tempo/speed
    }
  }
  const intro=elapsed
  const startBar=start
  const startBeatIndex=options.startBeat||0
  // Exact score time (in 1x seconds from bar 0 beat 0) where playback begins,
  // used to align embedded Guitar Pro audio tracks and local backing tracks.
  let audioStartSeconds=0
  for(let mi=0;mi<startBar;mi++){
    const b=bars[mi]
    const len=Math.max(b.meter.num*4/b.meter.den,...score.tracks.map(t=>measureDuration(t.measures[mi]?.beats||[])))
    audioStartSeconds+=timeAt(b.marks,len,1).seconds
  }
  if(startBeatIndex>0){
    const startQ=measureDuration(score.tracks[options.trackIndex||0].measures[startBar].beats.slice(0,startBeatIndex))
    audioStartSeconds+=timeAt(bars[startBar].marks,startQ,1).seconds
  }
  for(let oi=first;oi<order.length;oi++){
    const m=order[oi], bar=bars[m], meter=bar.meter
    const length=Math.max(meter.num*4/meter.den,...score.tracks.map(t=>measureDuration(t.measures[m]?.beats||[])))
    const offset=oi===first ? measureDuration(score.tracks[options.trackIndex||0].measures[m].beats.slice(0,options.startBeat||0)):0
    const time=(q:number)=>timeAt(bar.marks,q,speed)
    const origin=elapsed-time(offset).seconds
    if(options.metronome){
      for(let q=0;q<length-1e-6;q+=pulse(meter)){
        if(q>=offset-1e-6) events.push({kind:'click',at:origin+time(q).seconds,accent:q===0})
      }
    }
    score.tracks.forEach((track,index)=>{
      let q=0
      const times:BeatTime[]=[]
      track.measures[m].beats.forEach((beat,i)=>{
        const startQ=q
        q+=beatLength(beat)
        if(beat.graceNotes){
          if(startQ<offset-1e-6 || (oi===first && index===(options.trackIndex??0) && i<(options.startBeat??0)))return
        }else if(q<=offset+1e-6)return
        const point=time(Math.max(startQ,offset))
        times.push({index:i,beat,at:origin+point.seconds,end:origin+time(q).seconds,
          bpm:point.bpm,attack:startQ>=offset-1e-6})
      })
      fitGraceNotes(times)
      if(!times.length){
        const point=time(offset)
        events.push({kind:'cursor',at:origin+point.seconds,index,
          head:{measure:m,beat:0,durationMs:(time(length).seconds-point.seconds)*1000,tempo:point.bpm}})
      }
      for(const {index:i,beat,at,end,bpm,attack} of times){
        const duration=end-at
        events.push({kind:'cursor',at,index,head:{measure:m,beat:i,durationMs:duration*1000,tempo:bpm}})
        if(beat.isRest || !attack) continue
        // GP can encode a new attack and a tie on the very same piano pitch
        // in one chord. Resolve ties before the new attack replaces the tail.
        const notes=beat.notes.length>1 && beat.notes.some(tied)
          ? [...beat.notes].sort((a,b)=>Number(tied(b))-Number(tied(a))) : beat.notes
        for(const note of notes){
          const pitch=track.isPercussion||!track.tuning.length?note.midi:note.string
          // Ties generated while splitting a multivoice chord belong only to
          // that voice, even if a second staff has the same sounding pitch.
          const lane=note.staff||note.voice?[note.staff||0,note.voice||0,pitch].join('/'):pitch
          const prev=tails[index].get(lane)
          const joined=prev && Math.abs(prev.at+prev.duration-at)<0.0001
          if(joined && tied(note) && prev.note.midi===note.midi){
            prev.duration+=duration
            // GP can mark the outgoing technique on the last tied fragment.
            // Don't mutate the reusable note in the score or copy tie flags.
            const link=note.effect
            if(link?.hammer || link?.slide){
              prev.note={...prev.note,effect:{...prev.note.effect,
                ...(link.hammer?{hammer:true}:{}),...(link.slide?{slide:link.slide}:{})}}
            }
            continue
          }
          if(joined) prev.next=note.midi
          const strike:Strike={kind:'strike',at,duration,index,note,beat,
            legato:joined && !!(prev.note.effect?.hammer || prev.note.effect?.slide==='legato' ||
              note.effect?.hopoDestination)}
          tails[index].set(lane,strike)
          events.push(strike)
        }
      }
    })
    elapsed=origin+time(length).seconds
    if(events.length>500000) throw new Error('Select a shorter passage for playback')
  }
  events.sort((a,b)=>a.at-b.at)
  return {events,seconds:elapsed,intro,audioStartSeconds}
}
