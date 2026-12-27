import {test} from 'node:test'
import assert from 'node:assert/strict'
import {buildSync} from 'esbuild'
import {fileURLToPath} from 'node:url'

const source=buildSync({stdin:{contents:[
  'live/settings','live/practice','components/engraving/follow','components/engraving/layout',
  ...['scoreFingerprint','stickDetector','musicAutoStart','scoreFollower','liveTransport','liveListener'].map(x=>'live/audio/'+x)
].map(x=>"export * from './src/"+x+"'").join('\n'),resolveDir:fileURLToPath(new URL('../',import.meta.url))},
  bundle:true,platform:'node',format:'esm',write:false})
const {defaults,practice,rowTiming,scrollTarget,layout,scoreFingerprint,StickDetector,MusicAutoStart,
  SpectrumAnalyzer,ScoreFollower,LiveTransport,frameAt}=await import('data:text/javascript;base64,'+Buffer.from(source.outputFiles[0].text).toString('base64'))
const score=practice(),frames=scoreFingerprint(score)
const quiet={db:-68,noiseDb:-65,crest:1,chroma:new Float32Array(12),onset:0,lowOnset:0,midOnset:0,highOnset:0}

test('预读在行内 65% 至 80% 已连续推进，滑动按拍，手动不推进',()=>{
  const rows=layout(score,score.tracks[0],'tab',980)
  assert.ok(rows.length>4)
  const row=rows[2],bar=row.bars[0]
  const {rowBeats,length}=rowTiming(row,bar.index,0)
  assert.equal(rowBeats,row.bars.length*4)
  assert.equal(length,.5)
  const y=(p,o=defaults)=>scrollTarget(480,620,600,p,rowBeats,o)
  assert.equal(480-y(0),600*.26)
  assert.ok(y(.65)>y(.3)&&y(.8)>y(.65)&&y(.8)<y(1))
  assert.equal(y(.5,{...defaults,mode:'glide'}),y(0)+70)
  assert.equal(y(.8,{...defaults,mode:'manual'}),y(0))
  assert.ok(y(.4,{...defaults,leadBeats:rowBeats})>y(0))
})

function sticks(times,count=4,low=false,decay=true){
  const d=new StickDetector()
  let trigger
  for(const time of times){
    const pulse={...quiet,time,db:-14,crest:7,midOnset:.53,highOnset:low?.04:.9,lowOnset:low?1:.05}
    d.push(pulse,{...defaults,stickCount:count})
    trigger=d.push({...decay?quiet:pulse,time:time+.055},{...defaults,stickCount:count})||trigger
  }
  return {trigger,count:d.count}
}
test('128 BPM 鼓棒计数、下一拍与 DIY 3 / 6 声',()=>{
  for(const n of [3,4,6]){
    const times=Array.from({length:n},(_,i)=>i*60/128)
    const {trigger,count}=sticks(times,n)
    assert.equal(count,n)
    assert.equal(trigger.bpm,128)
    assert.equal(trigger.startAt,n*60/128)
    assert.ok(!sticks(times.slice(1),n).trigger)
  }
})
test('不均匀、隆隆声、持续高频不触发鼓棒',()=>{
  assert.ok(!sticks([0,.3,1.1,1.5]).trigger)
  assert.ok(!sticks([0,.5,1,1.5],4,true).trigger)
  assert.ok(!sticks([0,.5,1,1.5],4,false,false).trigger)
})
test('和弦超过确认时间起播，短促碰撞和宽带噪音不触发',()=>{
  const m=new MusicAutoStart()
  const chord={...quiet,db:-20,chroma:Float32Array.from([.6,0,0,0,.6,0,0,.53,0,0,0,0])}
  for(let i=0;i<10;i++)assert.ok(!m.push({...chord,time:i*.025}))
  assert.ok(!m.push({...quiet,time:.25}))
  for(let i=0;i<20;i++)assert.ok(!m.push({...quiet,db:-20,time:.3+i*.025}))
  for(let i=0;i<10;i++)assert.ok(!m.push({...chord,time:1+i*.03}))
  assert.ok(m.push({...chord,time:1.3}))
})
test('4096 点谱峰白化、三频段通量及底噪标定',()=>{
  const analyzer=new SpectrumAnalyzer(),pcm=new Float32Array(4096).fill(.01)
  const bins=new Float32Array(2048).fill(-110)
  analyzer.calibrate()
  for(let i=0;i<36;i++)analyzer.analyze(i*.03,pcm,bins,45056)
  bins[10]=bins[40]=bins[400]=-30
  const f=analyzer.analyze(1.1,pcm,bins,45056)
  assert.ok(Math.abs(f.noiseDb+40)<.1&&f.chroma[9]>.95&&f.lowOnset>.5&&f.midOnset>.5&&f.highOnset>.5)
})
test('途中连续变速、定位、暂停与硬上限',()=>{
  let time=0
  const tr=new LiveTransport(score,()=>time)
  tr.play()
  time=1;tr.setLiveRate(2)
  assert.equal(tr.position,1)
  time=2;tr.pump()
  assert.equal(tr.position,2.8)
  tr.seekTo(3,2)
  assert.equal(tr.head.getSnapshot().beat,2)
  tr.pause()
  assert.equal(tr.head.getSnapshot(),null)
})
function simulate(rate,settings=defaults,jump=false,noise=false){
  let time=0
  const tr=new LiveTransport(score,()=>time),f=new ScoreFollower(frames,tr)
  tr.play()
  const errors=[],speeds=[],positions=[]
  for(let i=0;i<540;i++){
    time=i/30
    tr.pump()
    const sec=time*rate+(jump&&time>=6?23.7:0)
    const ref=frameAt(frames,sec)
    // Strip all score coordinates before passing observations to the filter.
    const {chroma,onset,lowOnset,highOnset}=ref
    const input=noise?Float32Array.from(chroma,(v,k)=>v*.8+.095*(1+Math.sin(17*i+19*k))):chroma
    const attack=noise&&i%3?0:1
    f.observe({time,chroma:input,onset:onset*attack,lowOnset:lowOnset*attack,highOnset:highOnset*attack},settings)
    assert.ok(tr.rate>=settings.minRate&&tr.rate<=settings.maxRate)
    if(time>11){
      speeds.push(tr.rate)
      errors.push(Math.abs(tr.position-sec)*112/60)
      positions.push(Math.abs(f.estimated.q-ref.q))
    }
  }
  const mean=a=>a.reduce((a,b)=>a+b)/a.length
  return {error:mean(errors),position:mean(positions),rate:mean(speeds)}
}
for(const rate of [1.2,.84])test('合练现场 '+rate+' 倍，锁相位置与速度收敛',()=>{
  const r=simulate(rate)
  assert.ok(r.error<1&&r.position<1&&Math.abs(r.rate-rate)<.035,JSON.stringify(r))
})
test('DIY 限速与跳段策略',()=>{
  simulate(1.2,{...defaults,minRate:.94,maxRate:1.08})
  simulate(.84,{...defaults,minRate:.94,maxRate:1.08})
  assert.ok(simulate(1,defaults,true).error>20)
  const r=simulate(1,{...defaults,allowRelocate:true},true)
  assert.ok(r.error<1&&r.position<1,JSON.stringify(r))
})

test('噪声及稀疏音头下仍能追踪两种速度',()=>{
  for(const rate of [1.2,.84]){
    const r=simulate(rate,defaults,false,true)
    assert.ok(r.error<1&&r.position<1&&Math.abs(r.rate-rate)<.05,JSON.stringify(r))
  }
})

test('指纹保留反复次数、复合拍和速度变化',()=>{
  const study=practice()
  study.measures[0].repeatOpen=true
  study.measures[1].repeatClose=2
  study.measures[1].tempo=95
  study.measures[2].timeSignature={num:6,den:8}
  for(const t of study.tracks)t.measures[2].beats=[]
  const fp=scoreFingerprint(study)
  assert.deepEqual([0,16,32,48,64,76].map(k=>fp[k].measure),[0,1,0,1,2,3])
  assert.equal(fp[16].nominalBpm,95)
  assert.equal(fp[32].nominalBpm,112)
  assert.equal(fp[69].beat,2)
  assert.equal(fp[69].beatProgress,.5)
  assert.ok(fp.every((f,i)=>!i||f.scoreSec1x>fp[i-1].scoreSec1x))
})

test('立即起播带偏移、连续敲击不应期与超时清零',()=>{
  const d=new StickDetector(),s={...defaults,stickCount:2,nextBeat:false,stickOffsetMs:25}
  const hit=time=>d.push({...quiet,db:-12,highOnset:.85,crest:8,time},s)
  const tail=time=>d.push({...quiet,time},s)
  hit(0);tail(.04);hit(.07);tail(.09)
  assert.equal(d.count,1)
  tail(1.4)
  assert.equal(d.count,0)
  hit(2);tail(2.04);hit(2.5)
  assert.deepEqual(tail(2.55),{bpm:120,startAt:2.525})
})
