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

test('a delayed pump never collapses missed subdivisions into a new attack',()=>{
  const events=[.18,.19,.20,.21].map(at=>({kind:'click',at,accent:false}))
  const hits=[]
  const clock=new LookaheadScheduler({events,intro:0,seconds:1},{},0,(_,at)=>hits.push(at))
  clock.pump(0)
  clock.pump(.2)
  clock.pump(.2)
  assert.deepEqual(hits,[.2,.21])
})

test('a tie can carry the outgoing hammer or legato slide without another pick',()=>{
  for(const effect of [{hammer:true},{slide:'legato'}]){
    const score=fixture()
    score.tracks[0].tuning=[59]
    score.tracks[0].measures[0].beats=[
      beat(4,[note]),beat(4,[{...note,type:'tie',effect}]),
      beat(4,[{...note,midi:62}]),beat(4,[note]),
    ]
    const audio=timeline(score).events.filter(e=>e.kind!=='cursor')
    assert.equal(audio.length,3)
    close(audio[0].duration,1)
    assert.equal(audio[0].next,62)
    assert.equal(audio[1].legato,true)
    assert.ok(!audio[2].legato)
  }
})

// Silent Web Audio doubles record resource ownership and timing only.
function fakeContext(){
  const nodes=[]
  const param=()=>({
    events:[],setTargetAtTime(){},cancelScheduledValues(){},
    setValueAtTime(value,t){this.events.push(['set',value,t])},
    linearRampToValueAtTime(value,t){this.events.push(['linear',value,t])},
    exponentialRampToValueAtTime(value,t){this.events.push(['exp',value,t])},
  })
  function node(kind){
    const n={
      kind,context:ctx,gain:param(),frequency:param(),Q:param(),pan:param(),detune:param(),
      threshold:param(),ratio:param(),attack:param(),release:param(),
      connect(output){this.connected=true;return output},disconnect(){this.connected=false},
      start(at,offset){this.startAt=at;this.offset=offset},stop(at=0){this.stopAt=at},setPeriodicWave(){},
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

function playbackContext(t){
  const ctx=fakeContext()
  globalThis.AudioContext=class{constructor(){return ctx}}
  globalThis.window={setInterval(){return 1},clearInterval(){}}
  t.after(()=>{delete globalThis.AudioContext;delete globalThis.window})
  return ctx
}

test('guitars have silent envelope boundaries, no pick noise or stateful pooled shapers',async t=>{
  const ctx=playbackContext(t)
  const engine=new AudioEngine()
  const score=fixture(1,Array(8).fill(1))
  score.tracks.forEach((track,i)=>{
    track.instrument=24+i
    track.measures[0].beats=[beat(4,[{...note,effect:{slap:true}}])]
  })
  await engine.play(score)
  assert.equal(ctx.nodes.filter(n=>n.kind==='BufferSource').length,0)
  const shapers=ctx.nodes.filter(n=>n.kind==='WaveShaper').slice(1)
  assert.deepEqual(shapers.map(n=>n.oversample),['none','none'])
  const curve=ctx.nodes.find(n=>n.kind==='WaveShaper').curve
  const transfer=x=>curve[Math.round((1+x*engine.headroom.gain.value)*(curve.length-1)/2)]
  close(transfer(.5),.5)
  assert.ok(transfer(1.25)>transfer(1) && transfer(2)<1)
  const envelopes=ctx.nodes.map(n=>n.gain).filter(g=>g.events.length)
  assert.ok(envelopes.length>=8)
  for(const g of envelopes){
    assert.equal(g.value,0)
    assert.deepEqual(g.events[0],['set',0,.08])
    assert.deepEqual(g.events.at(-1).slice(0,2),['linear',0])
  }
  engine.dispose()
})

test('dead strings use independent soft noise windows and vibrato fades in',async t=>{
  const ctx=playbackContext(t)
  const engine=new AudioEngine()
  const score=fixture()
  const dead={...note,type:'dead'}
  const bend={type:'prebend',semitones:2,points:[{offset:0,semitones:2},{offset:0,semitones:1}]}
  score.tracks[0].measures[0].beats=[beat(4,[dead,{...dead,string:2},{...note,effect:{bend,vibrato:true}}])]
  await engine.play(score)
  const noise=ctx.nodes.filter(n=>n.kind==='BufferSource')
  assert.equal(noise.length,2)
  assert.notEqual(noise[0].offset,noise[1].offset)
  assert.ok(noise.every(n=>n.stopAt-n.startAt>=.07))
  const oscillators=ctx.nodes.filter(n=>n.kind==='Oscillator')
  const lfo=oscillators.find(n=>n.startAt>.08)
  const depth=ctx.nodes.find(n=>n.gain.events.at(-1)?.[1]===22).gain
  assert.deepEqual(depth.events[0],['set',0,lfo.startAt])
  assert.ok(depth.events[1][2]>lfo.startAt)
  const pitch=oscillators.find(n=>n.startAt===.08).frequency.events
  close(pitch[0][1],440*2**((61-69)/12))
  assert.ok(pitch[1][2]>.081)
  engine.dispose()
})

test('steal and live stop fade on the audio clock, keeping buses until onended',async t=>{
  const ctx=playbackContext(t)
  const engine=new AudioEngine()
  const score=fixture()
  score.tracks[0].instrument=27
  const ringing={...note,effect:{letRing:true}}
  score.tracks[0].measures[0].beats=[beat(16,Array(MAX_VOICES).fill(ringing)),beat(16,[note])]
  await engine.play(score)
  ctx.currentTime=.10
  engine.scheduler.pump(ctx.currentTime)
  const sources=ctx.nodes.filter(n=>n.kind==='Oscillator')
  assert.equal(sources.length,MAX_VOICES+1)
  // Only the last unison note owns the lane when the new attack arrives.
  const stolen=sources[MAX_VOICES-1]
  close(stolen.stopAt,.205)
  assert.ok(stolen.connected)
  assert.ok(sources[0].stopAt>1)
  ctx.currentTime=.12
  engine.stop()
  assert.ok(ctx.nodes.find(n=>n.kind==='StereoPanner').connected)
  assert.equal(sources.at(-1).onended,null)
  for(const source of sources.slice(0,-1)){
    close(source.stopAt,.128)
    source.onended()
  }
  assert.ok(ctx.nodes.filter(n=>n.kind==='StereoPanner').every(n=>!n.connected))
  engine.dispose()
})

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
