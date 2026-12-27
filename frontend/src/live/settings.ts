export type FollowOptions = {
  mode:'lookahead'|'glide'|'manual'
  anchorRatio:number
  preScrollStart:number
  leadBeats:number
}
export type Arrangement='strict'|'cover'|'jam'
export const arrangements={strict:'忠实原谱',cover:'乐队翻唱',jam:'自由改编'}
export type Focus='balanced'|'bass'|'guitar'|'rhythm'
export type Sound='silent'|'click'|'band'
export const defaults={
  stickEnabled:true,stickCount:4,stickSensitivity:.6,stickMinBpm:50,stickMaxBpm:210,
  stickTolerance:.22,nextBeat:true,useStickTempo:true,stickOffsetMs:0,
  musicEnabled:true,musicThresholdDb:9,musicConfirmMs:280,matchIntro:true,
  initialRate:1,arrangementMode:'cover' as Arrangement,
  matchProfile:'cover' as 'cover'|'original'|'rhythm',
  transposeMode:'manual' as 'manual'|'auto',transposeSemitones:0,
  referenceSource:'hybrid' as 'hybrid'|'score'|'audio',
  followEnabled:true,responsiveness:.55,minRate:.7,maxRate:1.35,listenFocus:'balanced' as Focus,
  allowRelocate:true,relocateConfidence:.78,deviceId:'',gain:1,latencyMs:0,
  mode:'lookahead' as FollowOptions['mode'],anchorRatio:.26,preScrollStart:.62,leadBeats:2,
  sound:'silent' as Sound,keepAwake:true,light:false,zoom:1
}
export type Settings=typeof defaults
export const key='basspro.live.v2'
export function profile(s:Settings){
  if(s.arrangementMode==='strict')return 'original'
  if(s.arrangementMode==='jam')return 'rhythm'
  return s.matchProfile
}
export function mergeSettings(s:Settings,patch:Partial<Settings>){
  const result={...s,...patch}
  result.transposeSemitones=Math.min(12,Math.max(-12,Math.round(result.transposeSemitones||0)))
  if(patch.arrangementMode)result.matchProfile=patch.arrangementMode==='strict'?'original':patch.arrangementMode==='jam'?'rhythm':'cover'
  else if(patch.matchProfile)result.arrangementMode=patch.matchProfile==='original'?'strict':patch.matchProfile==='rhythm'?'jam':'cover'
  return result
}
export const matchFloor=(s:Settings)=>profile(s)==='original'?.48:.34
export const references={hybrid:'谱面 + 原唱融合（推荐）',audio:'仅参考原唱音频',score:'仅参考谱面指纹'}
export function readSettings():Settings {
  try {
    const saved=localStorage.getItem(key)
    if(saved)return mergeSettings(defaults,JSON.parse(saved))
    const old=JSON.parse(localStorage.getItem('basspro.live.v1')||'{}')
    return {...defaults,...old,musicEnabled:true,matchIntro:true,allowRelocate:true}
  } catch {return {...defaults}}
}
