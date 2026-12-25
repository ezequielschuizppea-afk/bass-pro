import {test} from 'node:test'
import assert from 'node:assert/strict'
import {buildSync} from 'esbuild'
import {fileURLToPath} from 'node:url'

const source=buildSync({
  stdin:{contents:"export * from './src/services/timeline';export * from './src/services/playhead';export * from './src/utils/music';export * from './src/utils/editor'",
    resolveDir:fileURLToPath(new URL('../',import.meta.url))},
  platform:'node',bundle:true,format:'esm',write:false
})
const logic=await import('data:text/javascript;base64,'+Buffer.from(source.outputFiles[0].text).toString('base64'))
const {timeline,barMap,playOrder,quarters,noteAtPitch,jianpu,degreePitch,copyForTrack,moveCursor,
  setSignatures,emptyBar,measureDuration,toggleTechnique,setTempo,validSelection,origin}=logic

function fixture(count=2){
  const timeSignature={num:4,den:4}
  const meta={tempo:120,keySignature:'CMajor',timeSignature}
  const measures=Array.from({length:count},(_,i)=>({number:i+1,timeSignature,keySignature:'CMajor'}))
  const tracks=[[43,38,33,28],[64,59,55,50,45,40]].map((tuning,i)=>({
    id:'t'+i,clef:i?'treble_8vb':'bass',tuning,fretCount:24,capo:0,
    measures:measures.map(h=>emptyBar(h.number,h.timeSignature))
  }))
  return {meta,measures,tracks}
}
function strike(track,midi,value=4,type='normal'){
  return {notes:[{...noteAtPitch(track,midi),type}],isRest:false,duration:{value}}
}

test('nested repeat passes, implicit start and alternate endings',()=>{
  const open={repeatOpen:true},close={repeatClose:2}
  assert.deepEqual(playOrder([open,{}, {...close,repeatAlternative:1},{repeatAlternative:2},{}]),[0,1,2,0,1,3,4])
  assert.deepEqual(playOrder([{},close]),[0,1,0,1])
  assert.deepEqual(playOrder([open,open,close,close]),[0,1,2,1,2,3,0,1,2,1,2,3])
  assert.deepEqual(playOrder([{repeatOpen:true,repeatClose:3}]),[0,0,0])
})
test('compound-meter count-in, click pulse and speed',()=>{
  const s=fixture(1)
  setSignatures(s,0,'CMajor',{num:6,den:8})
  const plan=timeline(s,{countIn:true,metronome:true,speed:50})
  assert.equal(plan.intro,3)
  assert.equal(plan.seconds,6)
  assert.deepEqual(plan.events.filter(e=>e.kind==='click').map(e=>e.at),[0,1.5,3,4.5])
})
test('a rehearsal loop never jumps before its selected starting beat',()=>{
  const s=fixture(3)
  s.measures[0].repeatOpen=true
  s.measures[1].repeatClose=3
  const plan=timeline(s,{loop:true,startMeasure:1,startBeat:2,loopEnd:1})
  assert.equal(plan.seconds,1)
  assert.ok(plan.events.every(e=>e.kind==='cursor'&&e.head.measure===1&&e.head.beat>=2))
})
test('tempo on a different track splits sustained duration and persists',()=>{
  const s=fixture()
  s.tracks[0].measures[0].beats=[strike(s.tracks[0],43,1)]
  s.tracks[1].measures[0].beats[2].tempo=60
  const plan=timeline(s)
  assert.equal(plan.seconds,7)
  assert.equal(plan.events.find(e=>e.kind==='strike').duration,3)
  assert.equal(barMap(s)[1].tempo,60)
  setTempo(s,1,120)
  assert.equal(timeline(s).seconds,5)
})
test('tie duration is merged across barlines, hammer targets the next note',()=>{
  const s=fixture()
  const t=s.tracks[0]
  t.measures[0].beats[3]=strike(t,43)
  t.measures[1].beats[0]=strike(t,43,4,'tie')
  const a=strike(t,43)
  a.notes[0].effect.hammer=true
  t.measures[1].beats[1]=a
  t.measures[1].beats[2]=strike(t,44)
  const strikes=timeline(s).events.filter(e=>e.kind==='strike')
  assert.equal(strikes.length,3)
  assert.equal(strikes[0].duration,1)
  assert.equal(strikes[1].next,44)
  assert.equal(strikes[2].legato,true)
})
test('selection starts on active track rhythm, other lanes retain their offsets',()=>{
  const s=fixture()
  s.tracks[0].measures[0].beats=[strike(s.tracks[0],43,1)]
  const plan=timeline(s,{startMeasure:0,startBeat:2,trackIndex:1})
  assert.equal(plan.seconds,3)
  assert.equal(plan.events.filter(e=>e.kind==='strike').length,0)
  const cursor=plan.events.filter(e=>e.index===1&&e.kind==='cursor')
  assert.equal(cursor[0].head.beat,2)
  assert.equal(cursor[0].at,0)
})
test('signature edits stop at the next change, repeated headers do not reset them',()=>{
  const s=fixture(4)
  s.measures[3].keySignature='FMajor'
  s.tracks[0].measures[2].beats[1]=strike(s.tracks[0],43)
  setSignatures(s,1,'BMajorFlat',{num:7,den:8})
  assert.deepEqual(barMap(s).map(b=>b.key),['CMajor','BMajorFlat','BMajorFlat','FMajor'])
  assert.equal(measureDuration(s.tracks[1].measures[2].beats),3.5)
  assert.equal(s.tracks[0].measures[2].beats[1].notes[0].midi,43)
})
test('Jianpu accidentals and octave reference stay consistent across all key names',()=>{
  const tr=fixture().tracks[0]
  for(const [k,m] of Object.entries({CMajor:36,GMajor:43,DMajor:38,AMajor:45,EMajor:40,BMajor:47,FMajorSharp:42,
    CMajorSharp:37,FMajor:41,BMajorFlat:46,EMajorFlat:39,AMajorFlat:44,DMajorFlat:37,GMajorFlat:42,CMajorFlat:47})){
    assert.equal(degreePitch(tr,k,1),m)
    for(let i=1;i<=7;i++)assert.deepEqual(jianpu(degreePitch(tr,k,i)-12,k,tr.clef),{text:String(i),octave:-1})
  }
  assert.equal(jianpu(47,'BMajorFlat','bass').text,'b2')
  assert.equal(jianpu(43,'FMajorSharp','bass').text,'#1')
})
test('copying to a capoed track reassigns notes without losing the chord',()=>{
  const [source,target]=fixture().tracks
  target.capo=2
  const b=strike(source,47)
  b.notes.push(noteAtPitch(source,43,b.notes))
  const copied=copyForTrack(b,source,target)
  assert.equal(new Set(copied.notes.map(n=>n.string)).size,2)
  for(const n of copied.notes)assert.equal(target.tuning[n.string-1]+2+n.fret,n.midi)
  assert.throws(()=>copyForTrack(strike(source,28),source,target),/目标音轨的调弦/)
  assert.throws(()=>copyForTrack(b,source,{...target,isPercussion:true}),/打击乐音轨/)
})
test('cursor stays in range when changing tracks and crossing bars',()=>{
  const [t]=fixture().tracks
  assert.deepEqual(validSelection(t,{measure:20,beat:45,string:9}),{measure:1,beat:3,string:4})
  assert.deepEqual(moveCursor(t,{...origin,measure:1},-1,0),{measure:0,beat:3,string:1})
  assert.deepEqual(moveCursor(t,origin,-1,-1),origin)
})
test('switching parts follows subdivisions at the same onset without traversing the other 173 bars',()=>{
  const [a,b]=fixture(174).tracks
  a.measures[146].beats.splice(1,0,{graceNotes:'BeforeBeat',duration:{value:16},notes:[]})
  b.measures[146].beats=Array.from({length:8},()=>strike(b,40,8))
  for(const t of [a,b])for(const m of t.measures)if(m.number!==147){
    Object.defineProperty(m,'beats',{get(){throw Error('accessed an unrelated bar')}})
  }
  const position={measure:146,beat:3,string:2}
  const target=logic.switchTrack(a,b,position)
  assert.deepEqual(target,{measure:146,beat:4,string:6})
  assert.equal(logic.switchTrack(b,a,target).beat,3)
  assert.equal(logic.switchTrack(a,a,position),position)
})
test('playhead updates are isolated, stable between ticks and unsubscribed on unmount',()=>{
  const clock=logic.createPlayhead()
  const seen=[]
  const off=clock.subscribe(()=>seen.push(clock.getSnapshot()))
  const tick={measure:173,beat:4,durationMs:250,tempo:120}
  clock.publish(tick)
  clock.publish(tick)
  clock.publish(null)
  off()
  clock.publish(tick)
  assert.deepEqual(seen,[tick,null])
  assert.equal(clock.getSnapshot(),tick)
})
test('double dots override a single dot and invalid ties fail before mutation',()=>{
  assert.equal(quarters({value:4,dotted:true,doubleDotted:true}),1.75)
  assert.equal(quarters({value:8,tuplet:{enters:3,times:2}}),1/3)
  const [t]=fixture().tracks,b=strike(t,43)
  assert.throws(()=>toggleTechnique(b,b.notes[0],'tie'),/上一拍/)
  assert.throws(()=>toggleTechnique(b,undefined,'vibrato'),/请先选中音符/)
  assert.equal(b.notes[0].type,'normal')
  toggleTechnique(b,b.notes[0],'tie',strike(t,43))
  assert.equal(b.notes[0].type,'tie')
})
