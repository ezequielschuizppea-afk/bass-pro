import type {Score} from '../../types/score'
import {timeline} from '../../services/timeline'
import type {Focus} from '../settings'
import {scoreFingerprint,type Frame} from './scoreFingerprint'

// Live scores are immutable. Reuse prepared plans when returning to a song,
// and release the entire entry once the song leaves the setlist.
type Prepared={plan:ReturnType<typeof timeline>,frames:Frame[],focus:Focus}
const prepared=new WeakMap<Score,Prepared>()

export function prepare(score:Score,focus:Focus){
  const cached=prepared.get(score)
  if(cached?.focus===focus)return cached
  const plan=cached?.plan??timeline(score,{metronome:true})
  const item={plan,frames:scoreFingerprint(score,focus,plan),focus}
  prepared.set(score,item)
  return item
}
