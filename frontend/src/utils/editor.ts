import type {Beat, Duration, Meter, Note, Preset, Score, Selection, Track} from '../types/score'
import {baseOctave, clamp, clone, keyTonic, meterText, noteAtPitch, quarters, uid} from './music'
import {barMap} from '../services/timeline'

export const origin:Selection={measure:0,beat:0,string:1}
// Preserve musical position across tracks with different subdivisions.
// Only the selected measure needs to be visited.
export function switchTrack(from:Track,to:Track,cursor:Selection):Selection{
  if(from===to)return cursor
  const {measure}=cursor
  const source=from.measures[measure].beats, target=to.measures[measure].beats
  let q=0,beat=0
  for(let i=0;i<cursor.beat;i++)if(!source[i].graceNotes)q+=quarters(source[i].duration)
  while(beat+1<target.length){
    const span=target[beat].graceNotes?0:quarters(target[beat].duration)
    if(q<span-1e-7)break
    q-=span
    beat++
  }
  return {measure,beat,string:target[beat]?.notes[0]?.string??1}
}
export function validSelection(track:Track,sel:Selection){
  const measure=clamp(sel.measure,0,track.measures.length-1)
  const beats=track.measures[measure].beats
  const beat=clamp(sel.beat,0,Math.max(0,beats.length-1))
  const strings=track.tuning.length||Math.max(1,...(beats[beat]?.notes.map(n=>n.string)??[]))
  return {measure,beat,string:clamp(sel.string,1,strings)}
}
export function moveCursor(track:Track,sel:Selection,x:number,y:number){
  let {measure,beat,string}=sel
  if(x>0 && beat+1>=track.measures[measure].beats.length && measure<track.measures.length-1){
    measure++
    beat=0
  }else if(x<0 && beat===0 && measure>0){
    measure--
    beat=track.measures[measure].beats.length-1
  }else beat+=x
  return validSelection(track,{measure,beat,string:string+y})
}
export const rest=(duration:Duration):Beat=>({id:uid(),duration:clone(duration),isRest:true,notes:[]})
export const emptyBar=(number:number,meter:Meter)=>({number,beats:Array.from({length:meter.num},()=>rest({value:meter.den}))})
export function makeTrack(score:Score,p:Preset):Track{
  const isPercussion=p.clef==='percussion'
  return {...p,id:uid(),name:p.trackName,channel:nextChannel(score,isPercussion),isPercussion,
    tuning:[...p.tuning],capo:0,volume:100,pan:64,muted:false,solo:false,
    measures:barMap(score).map((bar,i)=>emptyBar(i+1,bar.meter))}
}
export function nextChannel(score:Score,drum:boolean){
  if(drum) return 9
  return Array.from({length:16},(_,i)=>i).find(i=>i!==9&&!score.tracks.some(t=>t.channel===i))??0
}
export function reorder(score:Score){
  score.measures.forEach((m,i)=>m.number=i+1)
  score.tracks.forEach(t=>t.measures.forEach((m,i)=>m.number=i+1))
}

// A GP import can repeat a signature on every bar. Respect the next actual
// change when editing a region. Only replace a rest bar if all its beats are empty.
export function setSignatures(score:Score,start:number,key:string,meter:Meter){
  const bars=barMap(score), old=bars[start]
  let keyRegion=key!==old.key
  let meterRegion=meterText(old.meter)!==meterText(meter)
  for(let i=start;i<bars.length && (keyRegion||meterRegion);i++){
    const header=score.measures[i]
    if(bars[i].key!==old.key) keyRegion=false
    if(meterText(bars[i].meter)!==meterText(old.meter)) meterRegion=false
    if(keyRegion) header.keySignature=key
    if(meterRegion){
      header.timeSignature=meter
      for(const t of score.tracks){
        const bar=t.measures[i]
        if(bar.beats.every(b=>b.isRest&&!b.tempo&&!b.lyrics&&!b.chord&&!b.text)){
          t.measures[i]=emptyBar(i+1,meter)
        }
      }
    }
  }
  if(start===0) Object.assign(score.meta,{timeSignature:meter,keySignature:key})
}
export function setTempo(score:Score,i:number,tempo:number|undefined){
  if(i===0 && tempo) score.meta.tempo=tempo
  const header=score.measures[i]
  if(header.tempoChanges)header.tempoChanges=header.tempoChanges.flatMap(c=>
    c.position!==0?[c]:tempo?[{...c,bpm:tempo}]:[])
  if(tempo) header.tempo=tempo
  else delete header.tempo
  for(const track of score.tracks){
    const first=track.measures[i]?.beats[0]
    if(first?.tempo) delete first.tempo
  }
}
export function degreePitch(track:Track,key:string,degree:number){
  const octave=track.jianpuBaseOctave??baseOctave(track.clef)
  return (octave+1)*12+keyTonic(key)+[0,2,4,5,7,9,11][degree-1]
}
export function copyForTrack(beat:Beat,source:Track,target:Track){
  const copy=clone(beat)
  copy.id=uid()
  if(source.isPercussion!==target.isPercussion) throw Error('打击乐音轨与旋律音轨之间不能互相粘贴节拍')
  if(!target.isPercussion && (source.tuning.join()!==target.tuning.join()||source.capo!==target.capo)){
    const assigned:Note[]=[]
    for(const note of [...copy.notes].sort((a,b)=>a.midi-b.midi)){
      const pos=noteAtPitch(target,note.midi,assigned)
      if(!pos) throw Error('目标音轨的调弦无法容纳这一拍的音符')
      Object.assign(note,{string:pos.string,fret:pos.fret})
      assigned.push(note)
    }
  }
  return copy
}
export function toggleTechnique(beat:Beat,note:Note|undefined,kind:string,previous?:Beat){
  const d=beat.duration
  switch(kind){
    case 'dotted': d.dotted=!d.dotted; d.doubleDotted=false; return
    case 'double': d.doubleDotted=!d.doubleDotted; d.dotted=false; return
    case 'triplet': d.tuplet=d.tuplet?null:{enters:3,times:2}; return
    case 'rest': beat.notes=[]; beat.isRest=true; return
    case 'slap': case 'pop': case 'tapping':
      beat.effect??={}
      beat.effect[kind]=!beat.effect[kind]
      return
  }
  if(!note) throw Error('请先选中音符再应用技巧')
  const fx=note.effect??={}
  switch(kind){
    case 'dead': case 'ghost': case 'tie': {
      if(kind==='tie' && note.type!=='tie' &&
        !previous?.notes.some(n=>n.string===note.string&&n.midi===note.midi)){
        throw Error('添加延音线需要上一拍有同弦、同音高的音符')
      }
      note.type=note.type===kind||fx[kind]?'normal':kind
      fx.ghost=note.type==='ghost'
      fx.dead=note.type==='dead'
      break
    }
    case 'slide':
      delete fx.slides
      delete fx.slideFlags
      fx.slide=fx.slide?null:'shift'
      break
    case 'bend': fx.bend=fx.bend?null:{type:'bend',semitones:2}; break
    case 'harmonic': fx.harmonic=fx.harmonic?null:'natural'; break
    default: fx[kind]=!fx[kind]
  }
}
