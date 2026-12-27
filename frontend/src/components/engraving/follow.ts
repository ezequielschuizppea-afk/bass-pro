import type {FollowOptions} from '../../live/settings'
import {beatLength,clamp} from '../../utils/music'
import type {System} from './layout'

export function rowTiming(row:System,measure:number,beat:number){
  let rowBeats=0,start=0,length=0
  for(const bar of row.bars){
    const meter=bar.meter.num*4/bar.meter.den
    let q=0
    if(bar.index===measure){start=rowBeats;length=meter}
    for(const c of bar.cells){
      const duration=beatLength(c.beat)
      if(bar.index===measure&&c.index===beat){start=rowBeats+q;length=duration}
      q+=duration
    }
    rowBeats+=Math.max(meter,q)
  }
  return {start,length,rowBeats}
}

export function scrollTarget(y:number,next:number,height:number,p:number,rowBeats:number,o:FollowOptions){
  const anchor=height*o.anchorRatio
  const trigger=Math.min(o.preScrollStart,Math.max(.3,1-o.leadBeats/rowBeats))
  const t=clamp((p-trigger)/(1-trigger),0,1)
  const advance=o.mode==='glide'?p:o.mode==='manual'?0:t*t*(3-2*t)
  // Tall systems on a landscape phone can exceed the entire viewport.
  // Preserve the current staff until the cursor actually crosses the bar.
  const start=Math.max(0,y-anchor)
  const end=Math.min(Math.max(0,next-anchor),y)
  return start+(end-start)*advance
}
