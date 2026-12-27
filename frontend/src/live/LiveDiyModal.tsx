import {useEffect,useState} from 'react'
import {AudioLines,Drum,Music2,ScanLine,RotateCcw} from 'lucide-react'
import {defaults,type Settings} from './settings'
import type {Session} from './audio/session'

export const sounds={silent:'静音跟谱',click:'仅节拍提示',band:'伴奏发声'}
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
    return <label>{label}<input type="checkbox" role="switch" checked={!!s[key]}
      onChange={e=>change({[key]:e.target.checked})}/></label>
  }
  function range(key:keyof Settings,label:string,min:number,max:number,step=1,unit=''){
    const value=Number(s[key])
    return <label className="adjust"><span>{label}</span>
      <input aria-label={label} type="range" min={min} max={max} step={step} value={value}
        onChange={e=>change({[key]:+e.target.value})}/>
      <output>{unit==='%'?Math.round(value*100):value}{unit}</output></label>
  }
  function select(key:keyof Settings,label:string,choices:Record<string,string>){
    return <label>{label}<select value={String(s[key])} onChange={e=>change({[key]:e.target.value})}>
      {Object.entries(choices).map(([v,l])=><option key={v} value={v}>{l}</option>)}</select></label>
  }
  const cal=session.listener.analyzer.calibrating&&session.mic
  return <div className="diy">
    <div className="presets">
      <button onClick={()=>change({stickEnabled:false,musicEnabled:true,followEnabled:true,sound:'silent',allowRelocate:false})}>排练房跟乐队</button>
      <button onClick={()=>change({stickEnabled:true,stickCount:4,nextBeat:true,useStickTempo:true,musicEnabled:false,sound:'silent'})}>四声鼓棒起拍</button>
      <button onClick={()=>change({sound:'band',followEnabled:false,stickEnabled:false,musicEnabled:false})}>耳机跟练伴奏</button>
      <button onClick={()=>change(defaults)}><RotateCcw/>恢复默认</button>
    </div>
    <p>更改自动保存。开启「监听」后，麦克风声音仅在本机分析。伴奏模式建议戴耳机。</p>
    <h3><Drum/>鼓棒倒数启动</h3>
    {toggle('stickEnabled','鼓棒待命')}
    {range('stickCount','鼓棒声数',2,8,1,' 声')}
    {range('stickSensitivity','鼓棒灵敏度',0,1,.01,'%')}
    {range('stickMinBpm','最低 BPM',30,s.stickMaxBpm-1)}
    {range('stickMaxBpm','最高 BPM',s.stickMinBpm+1,260)}
    {range('stickTolerance','均匀度容差',.1,.4,.01,'%')}
    <label>起播时机<select value={+s.nextBeat} onChange={e=>change({nextBeat:!!+e.target.value})}>
      <option value="1">最后一声的下一拍</option><option value="0">最后一声立即起播</option></select></label>
    {toggle('useStickTempo','沿用鼓棒速度')}
    {range('stickOffsetMs','起播偏移',-300,300,1,' ms')}
    <h3><Music2/>音乐自动播放</h3>
    {toggle('musicEnabled','音乐待命')}
    {range('musicThresholdDb','高于底噪',3,40,1,' dB')}
    <label>底噪 {Math.round(session.noise)} dBFS<button disabled={cal} onClick={()=>{
      if(session.mic)session.listener.analyzer.calibrate()
      else void session.listen(true)
    }}>{cal?'请保持安静…':'一键采集环境底噪'}</button></label>
    {range('musicConfirmMs','持续确认时间',100,1000,10,' ms')}
    <label>起播位置<select value={+s.matchIntro} onChange={e=>change({matchIntro:!!+e.target.value})}>
      <option value="0">从当前光标起播</option><option value="1">自动识别前奏位置</option></select></label>
    <h3><AudioLines/>实时听音跟谱控速</h3>
    {toggle('followEnabled','自动跟随现场速度')}
    {range('responsiveness','控速灵敏度',0,1,.01,'%')}
    {range('minRate','最低倍率',.5,+(s.maxRate-.01).toFixed(2),.01,'%')}
    {range('maxRate','最高倍率',+(s.minRate+.01).toFixed(2),1.8,.01,'%')}
    {select('listenFocus','听音侧重',{balanced:'均衡乐队',bass:'贝斯 / 底鼓',guitar:'吉他 / 和弦',rhythm:'纯律动节拍'})}
    {toggle('allowRelocate','允许跨段落自动重定位')}
    {range('relocateConfidence','重定位置信度',.5,.99,.01,'%')}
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
