import {useEffect,useState} from 'react'
import {AudioLines,Drum,Music2,ScanLine,RotateCcw} from 'lucide-react'
import {defaults,references,type Settings} from './settings'
import type {Session} from './audio/session'

export const sounds={silent:'静音跟谱',click:'仅节拍提示',band:'伴奏发声'}
const tips:Partial<Record<keyof Settings,string>>={
  stickEnabled:'鼓手打拍子开场时打开。',stickCount:'按鼓手习惯选择倒数几声。',stickSensitivity:'漏数就调高，误把碰撞当鼓棒就调低。',
  stickMinBpm:'慢歌数不出来就调低。',stickMaxBpm:'快歌数不出来就调高。',stickTolerance:'鼓手间隔不太齐时适当调高。',
  useStickTempo:'关掉后按当前谱速进入。',stickOffsetMs:'起得太早就加，太晚就减。',
  musicEnabled:'想让前奏响起时自动播放就打开。',musicThresholdDb:'放歌没反应就调低，聊天误触就调高。',
  musicConfirmMs:'短促杂音也会触发时就加长。',followEnabled:'想用固定速度练习时关掉。',
  responsiveness:'跟不上变化就调高，速度忽快忽慢就调低。',minRate:'限制现场最慢能降到原速的几成。',maxRate:'限制现场最快能升到原速的几成。',
  listenFocus:'按麦克风附近最清楚的乐器选择。',allowRelocate:'副歌重复容易跳错时关掉。',relocateConfidence:'跳错段就调高，跳不过去就调低。',
  deviceId:'接了外置麦克风或声卡时在这里选。',gain:'音量条几乎不动时调高。',latencyMs:'光标总落后演奏时逐渐加大。',
  mode:'想自己翻页就选手动，视线跟不上可选提前滚动。',preScrollStart:'来不及看下一行就调低。',
  leadBeats:'复杂段落可多预留几拍。',anchorRatio:'调大可让当前行靠近屏幕下方。',sound:'外放跟谱建议静音，听伴奏请戴耳机。',
  keepAwake:'演出时打开，避免自动锁屏。',matchProfile:'原曲选精配，改编选翻唱容错，只听鼓点选纯节奏。',
  transposeMode:'不知道乐队改了什么调就选自动。',transposeSemitones:'降半音选 −1，降全音选 −2，升全音选 +2。',
  referenceSource:'没导入原唱或分析失败时自动用谱面。'
}
export function LiveDiyModal({session,change}:{session:Session,change:(patch:Partial<Settings>)=>void}){
  const s=session.settings
  const [devices,setDevices]=useState<MediaDeviceInfo[]>([])
  useEffect(()=>{
    const refresh=()=>navigator.mediaDevices?.enumerateDevices().then(all=>setDevices(all.filter(d=>d.kind==='audioinput'))).catch(()=>{})
    refresh()
    navigator.mediaDevices?.addEventListener('devicechange',refresh)
    return ()=>navigator.mediaDevices?.removeEventListener('devicechange',refresh)
  },[session.mic])
  function toggle(key:keyof Settings,label:string){
    return <><label>{label}<input type="checkbox" role="switch" checked={!!s[key]}
      onChange={e=>change({[key]:e.target.checked})}/></label><p>{tips[key]}</p></>
  }
  function range(key:keyof Settings,label:string,min:number,max:number,step=1,unit=''){
    const value=Number(s[key])
    return <><label className="adjust"><span>{label}</span>
      <input aria-label={label} type="range" min={min} max={max} step={step} value={value}
        onChange={e=>change({[key]:+e.target.value})}/>
      <output>{unit==='%'?Math.round(value*100):value}{unit}</output></label><p>{tips[key]}</p></>
  }
  function select(key:keyof Settings,label:string,choices:Record<string,string>){
    return <><label>{label}<select aria-label={label} value={String(s[key])} onChange={e=>change({[key]:e.target.value})}>
      {Object.entries(choices).map(([v,l])=><option key={v} value={v}>{l}</option>)}</select></label><p>{tips[key]}</p></>
  }
  const cal=session.listener.analyzer.calibrating&&session.mic
  return <div className="diy">
    <div className="presets">
      <button onClick={()=>change({stickEnabled:false,musicEnabled:true,followEnabled:true,sound:'silent',matchProfile:'cover',transposeMode:'auto',listenFocus:'balanced'})}>排练房跟乐队</button>
      <button onClick={()=>change({stickEnabled:true,stickCount:4,nextBeat:true,useStickTempo:true,musicEnabled:false,sound:'silent'})}>四声鼓棒起拍</button>
      <button onClick={()=>change({sound:'band',followEnabled:false,stickEnabled:false,musicEnabled:false})}>耳机跟练伴奏</button>
      <button onClick={()=>change(defaults)}><RotateCcw/>恢复默认</button>
    </div>
    <p>设置自动保存。麦克风声音仅在本机分析，听伴奏请戴耳机。</p>
    <h3><AudioLines/>原曲与翻唱</h3>
    {select('matchProfile','跟谱方式',{original:'忠实原谱（原曲精配）',cover:'乐队翻唱（翻唱容错）',rhythm:'自由改编（纯节奏盲跟）'})}
    {s.matchProfile!=='rhythm'&&<>
      {select('transposeMode','移调方式',{auto:'自动识别移调',manual:'手动移调'})}
      {s.transposeMode==='manual'&&range('transposeSemitones','移调半音数',Math.min(-6,s.transposeSemitones),Math.max(6,s.transposeSemitones))}
    </>}
    {select('referenceSource','跟谱参考',references)}
    {toggle('followEnabled','自动跟随现场速度')}
    <h3><Drum/>鼓棒倒数启动</h3>
    {toggle('stickEnabled','鼓棒待命')}
    {range('stickCount','鼓棒声数',2,8,1,' 声')}
    {range('stickSensitivity','鼓棒灵敏度',0,1,.01,'%')}
    {range('stickMinBpm','最低 BPM',30,s.stickMaxBpm-1)}
    {range('stickMaxBpm','最高 BPM',s.stickMinBpm+1,260)}
    {range('stickTolerance','均匀度容差',.1,.4,.01,'%')}
    <label>起播时机<select value={+s.nextBeat} onChange={e=>change({nextBeat:!!+e.target.value})}>
      <option value="1">最后一声的下一拍</option><option value="0">最后一声立即起播</option></select></label>
    <p>最后一声也要弹第一个音时选立即起播。</p>
    {toggle('useStickTempo','沿用鼓棒速度')}
    {range('stickOffsetMs','起播偏移',-300,300,1,' ms')}
    <h3><Music2/>音乐自动播放</h3>
    {toggle('musicEnabled','音乐待命')}
    {range('musicThresholdDb','比环境响多少',3,40,1,' dB')}
    <label>环境音量 {Math.round(session.noise)} dBFS<button disabled={cal} onClick={()=>{
      if(session.mic)session.listener.analyzer.calibrate()
      else void session.listen(true)
    }}>{cal?'请保持安静…':'测量环境音量'}</button></label>
    <p>换排练室时点一次，保持安静约一秒。</p>
    {range('musicConfirmMs','持续确认时间',100,1000,10,' ms')}
    <label>起播位置<select value={+s.matchIntro} onChange={e=>change({matchIntro:!!+e.target.value})}>
      <option value="0">从当前光标起播</option><option value="1">自动寻找当前段落</option></select></label>
    <p>从副歌开始放歌时选自动，重复段落可手动点谱。</p>
    <h3><AudioLines/>实时听音跟谱控速</h3>
    {range('responsiveness','控速灵敏度',0,1,.01,'%')}
    {range('minRate','最低倍率',.5,+(s.maxRate-.01).toFixed(2),.01,'%')}
    {range('maxRate','最高倍率',+(s.minRate+.01).toFixed(2),1.8,.01,'%')}
    {select('listenFocus','主要听什么',{balanced:'整个乐队',bass:'贝斯 / 底鼓',guitar:'吉他 / 和弦'})}
    {toggle('allowRelocate','允许自动跳到其他段落')}
    {range('relocateConfidence','跳段所需匹配度',.5,.99,.01,'%')}
    {select('deviceId','麦克风设备',{'':'系统默认',...Object.fromEntries(devices.filter(d=>d.deviceId).map((d,i)=>[d.deviceId,d.label||'输入 '+(i+1)]))})}
    {range('gain','输入增益',.25,4,.05,'×')}
    {range('latencyMs','输入延迟补偿',-150,300,1,' ms')}
    <h3><ScanLine/>滚谱与舞台偏好</h3>
    {select('mode','滚谱模式',{lookahead:'行末提前预滚',glide:'全程匀速推进',manual:'手动翻页'})}
    {range('preScrollStart','预滚触发位置',.35,.88,.01,'%')}
    {range('leadBeats','提前预读拍数',0,8,.5,' 拍')}
    {range('anchorRatio','当前行视线高度',.15,.55,.01,'%')}
    {select('sound','默认发声模式',sounds)}
    {toggle('keepAwake','屏幕常亮')}
  </div>
}
