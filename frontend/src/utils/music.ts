import type {Beat, Duration, Meter, Note, Score, Track} from '../types/score'

export const uid = () => crypto.randomUUID?.() ?? Math.random().toString(36).slice(2)
export const clone = <T,>(x:T):T => structuredClone(x)
export const clamp = (n:number,min:number,max:number) => Math.max(min,Math.min(max,n))
export const quarters = (d:Duration) => 4/d.value * (d.doubleDotted ? 1.75 : d.dotted ? 1.5 : 1) *
  (d.tuplet ? d.tuplet.times/d.tuplet.enters : 1)
// GP grace beats borrow time from an adjacent note. The printed duration
// controls their appearance, but does not make this part longer than the rest.
export const beatLength = (beat:Beat) => beat.graceNotes ? 0 : quarters(beat.duration)
export const measureDuration = (beats:Beat[]) => beats.reduce((s,b)=>s+beatLength(b),0)
export const meterText = (t:Meter) => t.num+'/'+t.den
export const meters = ['2/2','2/4','3/4','4/4','5/4','6/4','3/8','5/8','6/8','7/8','9/8','12/8']
export const pitchName = (m:number) => ['C','C♯','D','E♭','E','F','F♯','G','A♭','A','B♭','B'][((m%12)+12)%12]+(Math.floor(m/12)-1)

// Names match PyGuitarPro's FMajorSharp, BMajorFlat etc. Also accept short aliases.
export function keyTonic(key:string){
  const letter = 'CDEFGAB'.indexOf(key[0])
  const offset = /Sharp|#|♯/.test(key) ? 1 : /Flat|b|♭/.test(key) ? -1 : 0
  return (([0,2,4,5,7,9,11][letter]??0)+offset+12)%12
}
export const baseOctave = (clef:string) => clef==='bass'?2:clef==='treble_8vb'?3:4
export function jianpu(m:number,key:string,clef:string,octave=baseOctave(clef)){
  const n=m-(octave+1)*12-keyTonic(key)
  const flat = /Flat|b|♭/.test(key) || /^F(Major)?$/.test(key)
  const table = flat ? ['1','b2','2','b3','3','4','b5','5','b6','6','b7','7']
                     : ['1','#1','2','#2','3','4','#4','5','#5','6','#6','7']
  return {text:table[((n%12)+12)%12], octave:Math.floor(n/12)}
}
export function noteForFret(track:Track,string:number,fret:number):Note{
  return {string,fret,midi:(track.tuning[string-1]??0)+fret+(track.capo||0),velocity:95,type:'normal',effect:{}}
}
export function noteAtPitch(track:Track,midi:number,occupied:Note[]=[],preferred?:number):Note|undefined{
  if(midi<0 || midi>127) return
  if(!track.tuning.length || track.isPercussion){
    let string=1
    while(occupied.some(n=>n.string===string)) string++
    return {string,fret:midi,midi,velocity:95,type:'normal',effect:{}}
  }
  const choices=track.tuning.map((open,i)=>noteForFret(track,i+1,midi-open-(track.capo||0)))
    .filter(n=>n.fret>=0 && n.fret<=track.fretCount && !occupied.some(o=>o.string===n.string))
    .sort((a,b)=>a.fret-b.fret)
  return choices.find(n=>n.string===preferred) ?? choices[0]
}

export function download(data:Blob|string,name:string,type='text/plain;charset=utf-8'){
  const blob=data instanceof Blob?data:new Blob([data],{type})
  const a=document.createElement('a')
  a.href=URL.createObjectURL(blob)
  a.download=name
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),10000)
}
export function safeName(s:string){return (s||'score').replace(/[\\/:*?"<>|]/g,'_')}
export const scoreTitle=(s:Score)=>s.meta.title||'Untitled'
