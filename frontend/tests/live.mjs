import {test} from 'node:test'
import assert from 'node:assert/strict'
import {buildSync} from 'esbuild'
import {fileURLToPath} from 'node:url'

const source=buildSync({stdin:{contents:[
  'live/diagnosis',
  'live/audio/audioAlign','services/timeline','live/settings','live/practice','components/engraving/follow','components/engraving/layout',
  ...['scoreFingerprint','stickDetector','musicAutoStart','scoreFollower','liveTransport','liveListener','audioFingerprint','alignment'].map(x=>'live/audio/'+x)
].map(x=>"export * from './src/"+x+"'").join('\n'),resolveDir:fileURLToPath(new URL('../',import.meta.url))},
  bundle:true,platform:'node',format:'esm',write:false})
const {mergeSettings,diagnosis,transposeHint,autoAlignOffset,barMap,timeline,defaults,practice,rowTiming,scrollTarget,layout,scoreFingerprint,StickDetector,MusicAutoStart,
  SpectrumAnalyzer,ScoreFollower,LiveTransport,frameAt,shiftChroma,alignmentGrid,withPadding,paddingMs,
  extractAudioFingerprintFromPcm,estimateAudioOffset,audioReference}=await import('data:text/javascript;base64,'+Buffer.from(source.outputFiles[0].text).toString('base64'))
const score=practice(),frames=scoreFingerprint(score)

test('初次启动、安静、待命、偏低、锁定与移调提示',()=>{
  assert.ok(defaults.musicEnabled&&defaults.stickEnabled&&defaults.allowRelocate&&defaults.matchIntro)
  assert.equal(defaults.matchProfile,'cover')
  assert.equal(defaults.referenceSource,'hybrid')
  const a={settings:{...defaults},tr:{playing:false,rate:1.15},mic:false,db:-62,noise:-65,
    follower:{confidence:0},current:frames[0],sticks:{count:0},listener:{analyzer:{}}}
  assert.match(diagnosis(a),/导入曲谱.*开启麦克风/)
  a.mic=true
  assert.match(diagnosis(a),/几乎没听到声音.*-62 dBFS.*增益/)
  a.db=-20
  assert.match(diagnosis(a),/乐器响起.*280 ms/)
  a.sticks={count:3,bpm:121}
  assert.match(diagnosis(a),/均匀鼓棒.*3\/4.*121 BPM/)
  a.tr.playing=true
  a.follower={estimated:frames[0],confidence:.33}
  assert.match(diagnosis(a),/匹配偏低.*33%.*翻唱容错/)
  a.follower.confidence=.45
  assert.match(diagnosis(a),/已锁定.*1 小节.*1 拍.*129 BPM.*自动提速/)
  a.settings.matchProfile='original'
  assert.match(diagnosis(a),/偏低/)
  assert.match(transposeHint({...defaults,transposeMode:'auto'},-1),/-1 半音.*已自动适配/)
})

test('播放中实时改偏移、打点、更换与移除原唱不重置进度',()=>{
  let time=0
  const tr=new LiveTransport(score,()=>time),base={framePadding:0,sampleRate:44100,enabled:true,audioUrl:'one'}
  tr.play();time=2;tr.pump()
  tr.setBacking(withPadding(base,-400))
  assert.equal(tr.mapping.at(tr.position).time,2.4)
  tr.setBacking(tr.grid.mark(base,0,0,1))
  assert.equal(tr.mapping.at(tr.position).time,3)
  tr.setBacking({...base,audioUrl:'two'})
  tr.setBacking(undefined)
  assert.equal(tr.position,2)
  assert.ok(tr.playing)
  time=3;tr.pump()
  assert.equal(tr.position,3)
})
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

test('低匹配度时保持原速度，不被短暂独奏拖走',()=>{
  let time=0
  const tr=new LiveTransport(score,()=>time),f=new ScoreFollower(frames,tr)
  tr.setLiveRate(1.13);tr.play()
  for(let i=0;i<120;i++){
    time=i/30;tr.pump()
    f.observe({...quiet,time})
    assert.equal(tr.rate,1.13)
  }
  assert.ok(f.confidence<.34)
})

test('听到单独的底鼓四分音符时按实际击打间隔控速',()=>{
  for(const rate of [1.15,.88]){
    const r=simulate(rate,{...defaults,matchProfile:'rhythm'},false,false,({time})=>{
      const pulse=Number((time*rate*112/60)%1<.12)
      return {time,chroma:new Float32Array(12),onset:pulse,lowOnset:pulse,highOnset:0}
    })
    assert.ok(Math.abs(r.rate-rate)<.045&&r.peak<1,JSON.stringify(r))
  }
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
function simulate(rate,settings=defaults,jump=false,noise=false,transform=x=>x){
  let time=0
  const tr=new LiveTransport(score,()=>time),f=new ScoreFollower(frames,tr)
  tr.play()
  const errors=[],speeds=[],positions=[],confidences=[]
  for(let i=0;i<540;i++){
    time=i/30
    tr.pump()
    const sec=time*rate+(jump&&time>=6?23.7:0)
    const ref=frameAt(frames,sec)
    // Strip all score coordinates before passing observations to the filter.
    const {chroma,onset,lowOnset,highOnset}=ref
    const input=noise?Float32Array.from(chroma,(v,k)=>v*.8+.095*(1+Math.sin(17*i+19*k))):chroma
    const attack=noise&&i%3?0:1
    f.observe(transform({time,chroma:input,onset:onset*attack,lowOnset:lowOnset*attack,highOnset:highOnset*attack},i),settings)
    assert.ok(tr.rate>=settings.minRate&&tr.rate<=settings.maxRate)
    if(time>11){
      confidences.push(f.confidence);speeds.push(tr.rate)
      errors.push(Math.abs(tr.position-sec)*112/60)
      positions.push(Math.abs(f.estimated.q-ref.q))
    }
  }
  const mean=a=>a.reduce((a,b)=>a+b)/a.length
  return {confidence:mean(confidences),error:mean(errors),position:mean(positions),rate:mean(speeds),peak:Math.max(...errors),
    variation:Math.max(...speeds)-Math.min(...speeds),shift:f.detectedShift}
}
for(const rate of [1.2,.84])test('合练现场 '+rate+' 倍，锁相位置与速度收敛',()=>{
  const r=simulate(rate)
  assert.ok(r.error<1&&r.position<1&&Math.abs(r.rate-rate)<.035,JSON.stringify(r))
})
test('DIY 限速与跳段策略',()=>{
  simulate(1.2,{...defaults,minRate:.94,maxRate:1.08})
  simulate(.84,{...defaults,minRate:.94,maxRate:1.08})
  assert.ok(simulate(1,{...defaults,allowRelocate:false},true).error>20)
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

test('44.1 kHz 正负偏移、重复打点、分段映射与倒序保护',()=>{
  const g=alignmentGrid(score),base={framePadding:0,sampleRate:44100}
  for(const ms of [-800,1500]){
    const bt=withPadding(base,ms)
    assert.equal(bt.framePadding,ms*44.1)
    assert.equal(paddingMs(bt),ms)
    assert.equal(g.mapping(bt).at(2).time,2-ms/1000)
  }
  let bt=g.mark(base,0,0,1.5)
  bt=g.mark(bt,2,0,6.4)
  bt=g.mark(bt,1,0,4)
  bt=g.mark(bt,1,0,3.8)
  assert.deepEqual(bt.syncPoints.map(p=>p.frameOffset),[66150,167580,282240])
  const map=g.mapping(bt)
  assert.equal(map.at(240/112).time,3.8)
  assert.ok(Math.abs(map.scoreTime(2.65)-120/112)<1e-6)
  assert.throws(()=>g.mark(bt,1,1,7))
  assert.equal(g.mapping(withPadding(bt,-1000)).at(240/112).time,3.3)
})
for(const lag of [1.5,1.45,-.8,-7.5])test('合成和弦 PCM 自动对齐 '+lag+' 秒',()=>{
  const sr=16000,pcm=new Float32Array(sr*21)
  for(let i=0;i<pcm.length;i++){
    const t=i/sr-lag
    if(t<0)continue
    const f=frameAt(frames,t),env=Math.exp(-4*(t%(30/112)))
    for(let j=0;j<12;j++)if(f.chroma[j]>.2)
      pcm[i]+=.22*env*f.chroma[j]*Math.sin(2*Math.PI*220*2**((j-9)/12)*t)
  }
  const grid=alignmentGrid(score),mapping=grid.mapping({framePadding:-lag*44100})
  const audio=extractAudioFingerprintFromPcm(pcm,sr,.04,{frames,mapping})
  const estimate=lag< -5?autoAlignOffset(audio,frames,0,45,-10):autoAlignOffset(audio,frames)
  console.log({lag,...estimate})
  assert.ok(Math.abs(estimate.offsetMs-lag*1000)<120&&estimate.confidence>.7,JSON.stringify(estimate))
  assert.equal(estimate.framePadding,Math.round(-estimate.offsetMs*44.1))
  const r=estimateAudioOffset(audio,frames,10)
  assert.ok(Math.abs(r.offsetSec-lag)<=.2&&r.confidence>.3,JSON.stringify(r))
  const a=audio[120],f=frameAt(frames,4.8-lag)
  assert.equal(a.measure,f.measure)
  assert.equal(a.beat,f.beat)
  assert.ok(Math.abs(a.scoreSec1x-(4.8-lag))<1e-6)
  const fused=audioReference(frames,audio,mapping,true),only=audioReference(frames,audio,mapping,false)
  // Use a frame inside the recording even when the first bars were cut.
  const index=f.frameIndex
  assert.notDeepEqual(fused[index].chroma,frames[index].chroma)
  assert.notDeepEqual(fused[index].chroma,only[index].chroma)
  if(lag<0)assert.equal(fused[0],frames[0])
  assert.equal(fused.at(-1),frames.at(-1))
})
for(const shift of [-1,2])test('自动识别翻唱移调 '+shift+' 半音',()=>{
  const rate=shift<0?1.15:.88
  const r=simulate(rate,{...defaults,transposeMode:'auto'},false,false,x=>({...x,chroma:shiftChroma(x.chroma,shift)}))
  assert.equal(r.shift,shift)
  assert.ok(r.peak<1&&r.position<1&&Math.abs(r.rate-rate)<.035,JSON.stringify(r))
})
for(const rate of [1.15,.88]){
  test('加花、漏音与改编和弦 '+rate,()=>{
    let seed=73
    const random=()=>((seed=seed*16807%2147483647)/2147483647)
    const r=simulate(rate,defaults,false,false,(x,i)=>{
      if(i%71<12)x.chroma=shiftChroma(x.chroma,5)
      if(random()<.15)x.onset=x.highOnset=random()
      if(random()<.16)x.lowOnset=x.onset=x.highOnset=0
      return x
    })
    assert.ok(r.peak<1&&r.variation<.16&&Math.abs(r.rate-rate)<.04,JSON.stringify(r))
  })
  test('纯节奏盲跟，忽略随机换调 '+rate,()=>{
    const r=simulate(rate,{...defaults,matchProfile:'rhythm',transposeMode:'auto'},false,false,(x,i)=>({...x,chroma:shiftChroma(x.chroma,i%12)}))
    assert.equal(r.shift,undefined)
    assert.ok(r.peak<1&&Math.abs(r.rate-rate)<.04,JSON.stringify(r))
  })
}

test('分段同步与 timeline、barMap 一致，编辑删除后还原局部速度',()=>{
  const grid=alignmentGrid(score)
  let bt=grid.mark({framePadding:0,enabled:true,sampleRate:44100},0,0,.42)
  for(const [bar,t] of [[3,6.91],[1,2.69],[2,4.78],[1,2.71]])bt=grid.mark(bt,bar,0,t)
  function verify(){
    const aligned={...score,backingTrack:bt},plan=timeline(aligned),bars=barMap(aligned)
    assert.ok(plan.events.every(e=>Number.isFinite(e.at)&&e.at>=0&&e.at<=plan.seconds))
    for(const p of bt.syncPoints){
      const t=p.frameOffset/44100
      assert.ok(Math.abs(grid.mapping(bt).at(grid.seconds(p)).time-t)<1e-6)
      assert.equal(bars[p.bar].marks[0].bpm,p.modifiedTempo)
      const start=timeline(aligned,{startMeasure:p.bar}).audioStartSeconds
      assert.ok(Math.abs(start-bt.framePadding/44100-t)<1e-6)
    }
  }
  verify()
  bt=grid.remove(bt,1);verify()
  bt=grid.remove(bt,2);verify()
  assert.equal(bt.syncPoints.at(-1).modifiedTempo,112)
  assert.throws(()=>grid.mark(bt,0,0,-1))
  assert.throws(()=>grid.mark(bt,100,0,0))
  assert.throws(()=>grid.mark(bt,1,0,NaN))
  const repeated=practice()
  repeated.measures[0].repeatOpen=true
  repeated.measures[1].repeatClose=2
  const g=alignmentGrid(repeated)
  const r=g.mark(g.mark({framePadding:0},0,0,.1),0,0,4.8,1)
  assert.equal(g.mapping(r).at(g.starts[0][1]).time,4.8)
})
for(const shift of [-1,-2])test('手动移调与实况特征流 '+shift,()=>{
  const shifted=scoreFingerprint(score,'balanced',timeline(score),shift)
  for(const f of shifted)assert.deepEqual(f.chroma,shiftChroma(frames[f.frameIndex].chroma,shift))
  const stream=x=>({...x,chroma:shiftChroma(x.chroma,shift)})
  const good=simulate(1,{...defaults,transposeSemitones:shift},false,false,stream)
  const wrong=simulate(1,defaults,false,false,stream)
  console.log({shift,correct:good.confidence,wrong:wrong.confidence})
  assert.ok(good.confidence>.9&&good.confidence-wrong.confidence>.25&&good.peak<.5)
})
test('35% 连续换和弦与加花，翻唱与自由改编避免错误跳段',()=>{
  const run=arrangementMode=>simulate(1.12,{...defaults,arrangementMode},false,false,(x,i)=>{
    if(i%60<21)x.chroma=shiftChroma(x.chroma,3+Math.floor(i/60)%5)
    return x
  })
  const strict=run('strict'),cover=run('cover'),jam=run('jam')
  console.log({strict,cover,jam})
  for(const r of [cover,jam]){
    assert.ok(r.peak<1&&r.position<.5&&r.confidence>strict.confidence)
    assert.ok(r.variation<strict.variation)
  }
})
test('移调且加速的 PCM 同时恢复初始倍率与起点，静音段不推荐',()=>{
  const sr=16000,pcm=new Float32Array(sr*24)
  assert.equal(autoAlignOffset(extractAudioFingerprintFromPcm(pcm,sr,.02),frames).confidence,0)
  for(let i=0;i<pcm.length;i++){
    const t=(i/sr-1.45)*1.12
    if(t<0)continue
    const f=frameAt(frames,t)
    for(let j=0;j<12;j++)if(f.chroma[j]>.2)
      pcm[i]+=.24*Math.exp(-5*(t%(30/112)))*f.chroma[j]*Math.sin(2*Math.PI*220*2**((j-10)/12)*i/sr)
  }
  const r=autoAlignOffset(extractAudioFingerprintFromPcm(pcm,sr,.02),frames,-1)
  console.log(r)
  assert.ok(Math.abs(r.initialRate-1.12)<.01&&Math.abs(r.offsetMs-1450)<120&&r.confidence>.7)
  const mapping=alignmentGrid(score).mapping({framePadding:r.framePadding},r.initialRate)
  assert.ok(Math.abs(mapping.at(11.2).time-11.45)<.12)
})

test('手动移调支持整八度，范围限制与 Chroma 环绕一致',()=>{
  for(const n of [-12,-9,0,8,12]){
    assert.equal(mergeSettings(defaults,{transposeSemitones:n}).transposeSemitones,n)
    assert.deepEqual(shiftChroma(shiftChroma(frames[0].chroma,n),-n),frames[0].chroma)
  }
  assert.equal(mergeSettings(defaults,{transposeSemitones:13}).transposeSemitones,12)
})
test('合成器移调只改变旋律及滑音目标，保留鼓组和谱面',()=>{
  const tr=new LiveTransport(score,()=>0)
  const attacks=tr.plan.events.filter(e=>e.kind==='strike'&&e.at<.055)
  const before=structuredClone(attacks)
  const heard=[]
  tr.transpose=-12
  tr.ctx={currentTime:0}
  tr.synth={strike:(_bus,_time,_track,event)=>heard.push(event)}
  tr.sound='band'
  tr.play()
  assert.ok(heard.length>1)
  assert.deepEqual(attacks,before)
  assert.equal(heard.length,attacks.length)
  for(const [i,e] of heard.entries()){
    const shift=score.tracks[e.index].isPercussion?0:-12
    assert.equal(e.note.midi,before[i].note.midi+shift)
    if(e.next!==undefined)assert.equal(e.next,before[i].next+shift)
  }
})
