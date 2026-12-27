import {useEffect,useMemo,useState} from 'react'
import {Save,Music2} from 'lucide-react'
import type {BackingTrack} from '../types/score'
import type {Session} from './audio/session'
import {AudioAlignModal} from './AudioAlignModal'
import {arrangements,type Settings,type Arrangement} from './settings'
import {saveSong,savedSong} from './songSettings'
import {paddingMs} from './audio/alignment'

type Props={session:Session,patch:(bt?:BackingTrack)=>void,change:(s:Partial<Settings>)=>void,replace:()=>void}
const hints={
  strict:'按原曲排练时选用。优先匹配音高与和弦。',
  cover:'推荐乐队排练。多听底鼓与贝斯根音，允许加花和替换和弦。',
  jam:'跟随稳定拍点与速度，关闭和声跳段。换段时请点谱定位。'
}
export const signed=(v:number)=>(v>0?'+':'')+v
export function audioSummary(bt:BackingTrack){
  return '已关联原唱：'+bt.name+' · 偏移 '+signed(Math.round(paddingMs(bt)))+' ms · '+(bt.syncPoints?.length||0)+' 个对齐点'
}
export function LiveAudioAlignDrawer(props:Props){
  const {session:a,change,patch,replace}=props
  const s=a.settings,bt=a.mix.backingTrack
  const [tab,select]=useState<'align'|'cover'>(bt?.audioUrl?'align':'cover')
  const [notice,setNotice]=useState('')
  useEffect(()=>setNotice(''),[bt,s])
  const setShift=(n:number)=>change({transposeMode:'manual',transposeSemitones:n})
  function save(){
    try{saveSong(a.score,s,bt);setNotice('已保存，下次打开同曲谱后重新选择相同音频即可。')}
    catch{setNotice('未能保存，请检查浏览器的本地存储权限。')}
  }
  const saved=useMemo(()=>savedSong(a.score),[a.score,notice])
  return <div className="align-drawer">
    <div className="line tabs">
      <button aria-pressed={tab==='align'} onClick={()=>select('align')}>原唱对齐</button>
      <button aria-pressed={tab==='cover'} onClick={()=>select('cover')}>翻唱适配</button>
    </div>
    <div hidden={tab!=='align'}>
      {bt?.audioUrl&&!bt.missing?<AudioAlignModal {...props} active={tab==='align'} key={bt.audioUrl} clear={()=>patch()}/>:
        <><p>打开乐谱后，选择本地原唱或伴奏。支持 MP3 / WAV / FLAC / OGG / M4A / AAC / WebM。</p>
        <button className="import" onClick={replace}>导入音频</button></>}
    </div>
    {tab==='cover'&&<div className="cover-tools">
      <h3><Music2/>移调　{signed(s.transposeSemitones)} 半音</h3>
      <div className="line">{[-1,-2,0,1].map((n,i)=>
        <button key={n} aria-pressed={s.transposeMode==='manual'&&s.transposeSemitones===n} onClick={()=>setShift(n)}>
          {['降半音','降全音','原调','升半音'][i]} ({signed(n)})</button>)}</div>
      <label>−12<input aria-label="移调半音" type="range" min="-12" max="12" value={s.transposeSemitones}
        onChange={e=>setShift(+e.target.value)}/>+12</label>
      <button aria-pressed={s.transposeMode==='auto'} onClick={()=>change({transposeMode:s.transposeMode==='auto'?'manual':'auto'})}>自动识别移调</button>
      <p>手动移调联动听音指纹、自动对齐和合成伴奏。鼓组、谱面和原唱保持原调。{s.transposeMode==='auto'?'当前由 DIY 自动识别，点上方按钮可切回手动。':''}</p>
      <h3>翻唱差异容忍度</h3>
      <div className="line">{(Object.keys(arrangements) as Arrangement[]).map(mode=>
        <button key={mode} aria-pressed={mode===s.arrangementMode} onClick={()=>change({arrangementMode:mode})}>
          {arrangements[mode]}</button>)}</div>
      <p>{hints[s.arrangementMode]}</p>
      <label>初始倍率<input aria-label="初始倍率" type="range" min=".5" max="1.8" step=".001" value={s.initialRate}
        onChange={e=>change({initialRate:+e.target.value})}/><output>{Math.round(s.initialRate*100)}%</output>
        <button onClick={()=>change({initialRate:1})}>还原</button></label>
    </div>}
    <div className="save-song">
      <button className="import" onClick={save}><Save/>按当前歌曲保存专属对齐与翻唱配置</button>
      <p role="status">{notice||(saved?'已载入本曲配置'+(!bt&&saved.audio?' · 请重选 '+saved.audio.name:''):'仅保存在本设备，音频文件请自行保留。')}</p>
    </div>
  </div>
}
