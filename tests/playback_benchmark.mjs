// Optional, read-only benchmark. It never creates an AudioContext or writes
// score data. Times measure plan construction and indexing, not sound output.
import assert from 'node:assert/strict'
import {execFileSync} from 'node:child_process'
import {existsSync,readdirSync} from 'node:fs'
import {createRequire} from 'node:module'
import {homedir} from 'node:os'
import {join,resolve} from 'node:path'
import {fileURLToPath} from 'node:url'

const root=fileURLToPath(new URL('../',import.meta.url))
const {buildSync}=createRequire(join(root,'frontend','package.json'))('esbuild')
const bundle=buildSync({
  stdin:{contents:"export * from './services/timeline';export * from './services/scheduler'",
    resolveDir:join(root,'frontend','src')},
  bundle:true,format:'esm',write:false,
})
const {timeline,playOrder,LookaheadScheduler,PUMP_MS}=await import(
  'data:text/javascript;base64,'+Buffer.from(bundle.outputFiles[0].text).toString('base64'))

const folder=resolve(process.argv[2]??join(homedir(),'Desktop','贝斯谱','轻音少女'))
const python=process.env.PYTHON??(existsSync('D:/python.exe')?'D:/python.exe':'python')
const reader='import json,sys; from backend.gtp_io import read_gtp; print(json.dumps(read_gtp(sys.argv[1])))'
const files=readdirSync(folder).filter(name=>/\.gp$/i.test(name)).sort()
if(!process.argv[2])assert.equal(files.length,16)
assert.ok(files.length,'No .gp archives found')
const totals={files:0,ticks:0,attacks:0,cursors:0,late:0}
for(const file of files){
  const score=JSON.parse(execFileSync(python,['-B','-c',reader,join(folder,file)],
    {cwd:root,encoding:'utf8',maxBuffer:64*1024*1024}))
  const hits=score.tracks.map(()=>0)
  let now=0,cursors=0,late=0
  const start=performance.now()
  const plan=timeline(score)
  const clock=new LookaheadScheduler(plan,{onBeat:()=>cursors++},.08,(event,at)=>{
    if(event.kind==='strike')hits[event.index]++
    if(at<=now)late++
  })
  const built=performance.now()-start
  const ticks=Math.ceil((plan.seconds+.2)*1000/PUMP_MS)
  for(let i=0;i<ticks;i++)clock.pump(now=i*PUMP_MS/1000)
  const order=playOrder(score.measures)
  const expected=score.tracks.map(track=>order.reduce((sum,i)=>
    sum+track.measures[i].beats.reduce((n,b)=>n+b.notes.filter(note=>note.type!=='tie').length,0),0))
  assert.deepEqual(hits,expected,file+' non-tied attacks by track')
  assert.equal(cursors,plan.events.filter(e=>e.kind==='cursor'&&e.index===0).length,file+' cursor count')
  assert.equal(late,0,file+' late dispatches')
  const attacks=hits.reduce((a,b)=>a+b,0)
  console.log(`${file}  ${built.toFixed(2)} ms  ${plan.events.length} events  ${ticks} ticks  ${attacks} attacks  ${cursors} cursors`)
  totals.files++
  totals.ticks+=ticks
  totals.attacks+=attacks
  totals.cursors+=cursors
  totals.late+=late
}
console.log('Simulated clock',totals)
