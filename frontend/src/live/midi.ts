import {Midi} from '@tonejs/midi'
import type {Header,Score,Track,Note,Beat} from '../types/score'
import {noteAtPitch,uid} from '../utils/music'

// Quantize to 32nds, splitting overlaps and bar-crossing sustains into ties.
export async function readMidi(file:File):Promise<Score>{
  const midi=new Midi(await file.arrayBuffer())
  const {ppq,timeSignatures,tempos}=midi.header
  const tracks=midi.tracks.filter(t=>t.notes.length)
  const measures:Header[]=[],grid:number[]=[]
  let t=0,meter=[4,4],change=0,tempo=0
  while(t<midi.durationTicks){
    if(grid.length>10000)throw Error('MIDI 文件过长')
    while(timeSignatures[change]?.ticks<=t)meter=timeSignatures[change++].timeSignature
    const [num,den]=meter,len=ppq*4*num/den
    if(!Number.isFinite(len)||len<=0)throw Error('无效拍号')
    const bar:Header={number:grid.length+1,timeSignature:{num,den},tempoChanges:[]}
    while(tempos[tempo]?.ticks<t+len){
      const {ticks,bpm}=tempos[tempo++]
      bar.tempoChanges!.push({position:(ticks-t)/len,bpm,linear:false})
    }
    measures.push(bar)
    grid.push(t)
    t+=len
  }
  grid.push(t)
  const parts=tracks.map((src,i)=>{
    const program=src.instrument.number,bass=program>=32&&program<=39,drum=src.channel===9
    const track:Track={id:uid(),instrument:program,name:src.name||'声部 '+(i+1),isPercussion:drum,
      channel:src.channel,clef:drum?'percussion':bass?'bass':'treble',capo:0,fretCount:24,
      tuning:drum?[]:bass?[43,38,33,28]:program>=24&&program<32?[64,59,55,50,45,40]:[],
      volume:96,pan:64,muted:false,solo:false,color:'#49d4b0',measures:[]}
    const step=ppq/8
    const events=src.notes.map(n=>{
      const start=Math.round(n.ticks/step)
      return {start,end:Math.max(start+1,Math.round((n.ticks+n.durationTicks)/step)),m:n.midi,v:n.velocity}
    })
    let active:typeof events=[],index=0
    track.measures=measures.map(({number},j)=>{
      const beats:Beat[]=[]
      let pos=Math.round(grid[j]/step)
      const end=Math.round(grid[j+1]/step)
      while(pos<end){
        while(index<events.length&&events[index].start<=pos)active.push(events[index++])
        active=active.filter(n=>n.end>pos)
        const limit=Math.min(end,events[index]?.start??end,...active.map(n=>n.end))
        const span=Math.min(32,2**Math.floor(Math.log2(limit-pos)))
        const notes:Note[]=[]
        for(const n of active){
          const note=noteAtPitch(track,n.m,notes)??{midi:n.m,string:notes.length+1,fret:0,unplayable:true}
          notes.push({...note,type:n.start<pos?'tie':'normal',velocity:Math.round(n.v*127)})
        }
        beats.push({id:uid(),duration:{value:32/span},notes,isRest:!notes.length})
        pos+=span
      }
      return {number,beats}
    })
    return track
  })
  return {id:uid(),meta:{title:midi.name||file.name,artist:'',tempo:tempos[0]?.bpm||120,
    timeSignature:measures[0]?.timeSignature||{num:4,den:4},keySignature:'CMajor'},measures,tracks:parts}
}
