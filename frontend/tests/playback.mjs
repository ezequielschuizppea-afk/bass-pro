import {test} from 'node:test'
import assert from 'node:assert/strict'
import {fileURLToPath} from 'node:url'
import {buildSync} from 'esbuild'

const source=buildSync({
  stdin:{contents:`
    export * from './src/services/audioEngine'
    export * from './src/services/scheduler'
    export * from './src/services/timeline'
    export {measureDuration} from './src/utils/music'
  `,resolveDir:fileURLToPath(new URL('../',import.meta.url))},
  bundle:true,platform:'node',format:'esm',write:false,
})
const {AudioEngine,MAX_VOICES,LookaheadScheduler,PUMP_MS,LOOKAHEAD_SECONDS,timeline,barMap,measureDuration}=
  await import('data:text/javascript;base64,'+Buffer.from(source.outputFiles[0].text).toString('base64'))
const close=(actual,expected)=>assert.ok(Math.abs(actual-expected)<1e-7,actual+' vs '+expected)
const beat=(value=4,notes=[])=>({duration:{value},notes,isRest:notes.length===0})
const note={midi:60,string:1,velocity:95,type:'normal'}
function fixture(bars=1,parts=[4]){
  const measures=Array.from({length:bars},(_,i)=>({number:i+1}))
  const meta={tempo:120,timeSignature:{num:4,den:4},keySignature:'CMajor'}
  const tracks=parts.map((n,channel)=>({
    channel,tuning:[],instrument:30,volume:96,pan:64,
    measures:measures.map(({number})=>({number,beats:Array.from({length:n},()=>beat(n))})),
  }))
  return {meta,measures,tracks}
}

test('lookahead follows the audio clock through timer jitter, with no early UI callbacks',()=>{
  assert.equal(PUMP_MS,25)
  assert.equal(LOOKAHEAD_SECONDS,.14)
  const plan=timeline(fixture(2,[16]),{metronome:true})
  const emitted=[],heads=[]
  const clock=new LookaheadScheduler(plan,{onBeat:head=>heads.push(head)},10,(_,at)=>emitted.push(at))
  assert.equal(clock.pump(9.85),false)
  assert.deepEqual(emitted,[])
  clock.pump(9.86)
  assert.deepEqual(emitted,[10])
  assert.deepEqual(heads,[])
  for(let i=0;i<160;i++)clock.pump(10+i*.025+(i%3)*.004)
  assert.equal(heads.length,32)
  assert.ok(heads.every(head=>head.elapsedMs>=0&&head.elapsedMs<35))
  assert.deepEqual(emitted,Array.from({length:8},(_,i)=>10+i*.5))
  assert.equal(clock.pump(14.1),true)
  assert.equal(heads.length,32)
})

test('count-in runs once, loop boundaries stay fixed and suspension skips stale attacks',()=>{
  const counts=[],hits=[],heads=[]
  const plan=timeline(fixture(),{loop:true,countIn:true,metronome:true})
  const clock=new LookaheadScheduler(plan,{loop:true,onCount:n=>counts.push(n),onBeat:h=>heads.push(h)},0,(_,at)=>hits.push(at))
  for(let i=0;i<=165;i++)clock.pump(i*.025)
  assert.deepEqual(counts,[4,3,2,1,0])
  assert.deepEqual(hits,[0,.5,1,1.5,2,2.5,3,3.5,4])
  assert.deepEqual(heads.map(h=>h.beat),[0,1,2,3,0])
  assert.equal(clock.pump(10003.4),false)
  assert.equal(hits.length,10)
  assert.equal(hits.at(-1),10003.5)
  assert.equal(heads.length,6)
  assert.equal(heads.at(-1).beat,2)
  close(heads.at(-1).elapsedMs,400)
})

test('174 bars and six tracks use indexed cursor seeks without reading the score on a tick or switch',()=>{
  const score=fixture(174,[1,2,4,8,16,32])
  const plan=timeline(score)
  let head
  const clock=new LookaheadScheduler(plan,{onBeat:h=>{head=h}},0,()=>assert.fail('rests have no audio'))
  const reject=()=>assert.fail('score re-read after schedule compilation')
  Object.defineProperty(score,'tracks',{get:reject})
  Object.defineProperty(plan,'events',{get:reject})
  const now=324.6875
  clock.pump(now)
  assert.equal(head.measure,162)
  assert.equal(head.beat,0)
  close(head.elapsedMs,687.5)
  clock.select(5,now)
  assert.equal(head.measure,162)
  assert.equal(head.beat,11)
  close(head.elapsedMs,0)
  clock.select(2,now)
  assert.equal(head.beat,1)
  close(head.elapsedMs,187.5)
  clock.pump(325)
  assert.equal(head.beat,2)
})

test('linear GP tempo ramps span bar lines and inner-bar automations split held notes',()=>{
  const score=fixture(3,[1,4])
  score.measures[0].tempoChanges=[{position:0,bpm:120,linear:true}]
  score.measures[2].tempoChanges=[{position:0,bpm:60,linear:false},{position:.625,bpm:120,linear:false}]
  assert.deepEqual(barMap(score).map(b=>b.tempo),[120,90,60])
  const plan=timeline(score)
  close(plan.seconds,8*Math.log(2)+2.5+.75)
  const last=plan.events.find(e=>e.index===0&&e.head.measure===2)
  close(last.head.durationMs,3250)
  close(timeline(score,{startMeasure:1,startBeat:0,speed:200}).seconds,(8*Math.log(1.5)+3.25)/2)
  const overfilled=fixture(2,[1])
  overfilled.meta.timeSignature={num:2,den:4}
  overfilled.measures[0].tempoChanges=[{position:0,bpm:120,linear:true}]
  overfilled.measures[1].tempo=60
  close(timeline(overfilled).seconds,2*Math.log(2)+2+4)
})

test('grace attacks borrow time, tied duplicate pitches stay separate across staff and voice changes',()=>{
  const score=fixture(1,[4,4])
  const beats=score.tracks[0].measures[0].beats
  const chord=[note,{...note,string:2,voice:1},{...note,string:3,staff:1}]
  beats[0]=beat(4,chord)
  beats[1]=beat(4,chord.map((n,i)=>({...n,string:3-i,type:'tie'})))
  beats.splice(2,0,{...beat(32,[note]),graceNotes:'BeforeBeat'})
  beats.splice(4,0,{...beat(32,[note]),graceNotes:'OnBeat'})
  assert.equal(measureDuration(beats),4)
  const plan=timeline(score)
  assert.equal(plan.seconds,2)
  const strikes=plan.events.filter(e=>e.kind==='strike')
  assert.equal(strikes.length,5)
  for(const s of strikes.slice(0,3))close(s.duration,.95)
  close(strikes[3].at,.95)
  close(strikes[4].at,1.5)
  close(plan.events.find(e=>e.kind==='cursor' && e.index===0 && e.head.beat===5).at,1.55)
})

test('a piano chord can reattack a pitch while a later chord entry ties the same pitch',()=>{
  const score=fixture(1,[2])
  const held={...note,string:3,type:'tie'}
  const chord=[note,held]
  score.tracks[0].measures[0].beats=[beat(2,[note]),beat(2,chord)]
  const attacks=timeline(score).events.filter(e=>e.kind==='strike')
  assert.deepEqual(attacks.map(e=>e.duration),[2,1])
  assert.deepEqual(chord,[note,held])
})

// Silent Web Audio doubles record resource ownership and timing only.
function fakeContext(){
  const nodes=[]
  const param=()=>({setTargetAtTime(){},setValueAtTime(){},linearRampToValueAtTime(){},exponentialRampToValueAtTime(){}})
  function node(kind){
    const n={
      kind,context:ctx,gain:param(),frequency:param(),Q:param(),pan:param(),detune:param(),
      threshold:param(),ratio:param(),attack:param(),release:param(),
      connect(output){this.connected=true;return output},disconnect(){this.connected=false},
      start(at){this.startAt=at},stop(at=0){this.stopAt=at},setPeriodicWave(){},
    }
    nodes.push(n)
    return n
  }
  const ctx={
    currentTime:0,sampleRate:8000,destination:{},nodes,buffers:0,
    async resume(){},async close(){this.closed=true},
    createBuffer(){this.buffers++;return {getChannelData:()=>[]}},
    createPeriodicWave(){return {}},
  }
  for(const kind of ['Gain','WaveShaper','Oscillator','BufferSource','StereoPanner','BiquadFilter','DynamicsCompressor']){
    ctx['create'+kind]=()=>node(kind)
  }
  return ctx
}

test('one engine reuses its noise and drive, caps voices and releases shared nodes on end/stop/dispose',async t=>{
  const ctx=fakeContext()
  let pump
  globalThis.AudioContext=class{constructor(){return ctx}}
  globalThis.window={
    setInterval(fn,ms){assert.equal(ms,25);pump=fn;return 1},
    clearInterval(){pump=undefined},
  }
  t.after(()=>{delete globalThis.AudioContext;delete globalThis.window})
  const engine=new AudioEngine()
  const score=fixture(1,[1])
  const notes=score.tracks[0].measures[0].beats[0].notes=[{...note,effect:{vibrato:true}}]
  score.tracks[0].measures[0].beats[0].isRest=false
  const shapers=()=>ctx.nodes.filter(n=>n.kind==='WaveShaper')
  const stopped=engine.play(score)
  engine.stop()
  await stopped
  assert.equal(pump,undefined)
  await engine.play(score)
  assert.equal(shapers().length,2)
  assert.ok(Math.max(...shapers()[0].curve)<1)
  const sources=ctx.nodes.filter(n=>n.startAt!==undefined)
  assert.equal(sources.length,3)
  sources[0].onended()
  assert.equal(shapers()[1].connected,true)
  for(const n of sources.slice(1))n.onended()
  assert.equal(shapers()[1].connected,false)
  await engine.play(score)
  assert.equal(shapers().length,2)
  assert.equal(ctx.buffers,1)
  engine.stop()
  assert.equal(pump,undefined)
  assert.ok(ctx.nodes.every(n=>n.onended==null))
  notes.push(...Array(MAX_VOICES*2).fill(note))
  await engine.play(score)
  assert.equal(shapers().filter(n=>n.connected).length,MAX_VOICES+1)
  engine.dispose()
  assert.ok(ctx.closed)
  assert.ok(ctx.nodes.every(n=>!n.connected&&n.onended==null))
})
