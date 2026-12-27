export type FollowOptions = {
  mode:'lookahead'|'glide'|'manual'
  anchorRatio:number
  preScrollStart:number
  leadBeats:number
}
export type Focus='balanced'|'bass'|'guitar'|'rhythm'
export type Sound='silent'|'click'|'band'
export const defaults={
  stickEnabled:true,stickCount:4,stickSensitivity:.6,stickMinBpm:50,stickMaxBpm:210,
  stickTolerance:.22,nextBeat:true,useStickTempo:true,stickOffsetMs:0,
  musicEnabled:false,musicThresholdDb:12,musicConfirmMs:280,matchIntro:false,
  followEnabled:true,responsiveness:.55,minRate:.7,maxRate:1.35,listenFocus:'balanced' as Focus,
  allowRelocate:false,relocateConfidence:.78,deviceId:'',gain:1,latencyMs:0,
  mode:'lookahead' as FollowOptions['mode'],anchorRatio:.26,preScrollStart:.62,leadBeats:2,
  sound:'silent' as Sound,keepAwake:true,light:false,zoom:1
}
export type Settings=typeof defaults
export const key='basspro.live.v1'
export function readSettings():Settings {
  try {return {...defaults,...JSON.parse(localStorage.getItem(key)||'{}')}} catch {return {...defaults}}
}
