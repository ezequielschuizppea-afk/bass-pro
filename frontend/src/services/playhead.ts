import type {Playhead,PlayheadStore} from '../types/score'

// Subscribers are limited to the cursor, transport readout and open instrument.
// The editor, history, palette and sheet never need a React update per beat.
export function createPlayhead(){
  let value:Playhead|null=null
  const listeners=new Set<()=>void>()
  const store:PlayheadStore={
    subscribe(notify){
      listeners.add(notify)
      return ()=>{listeners.delete(notify)}
    },
    getSnapshot:()=>value
  }
  return {...store,publish(next:Playhead|null){
    if(next===value)return
    value=next
    for(const notify of listeners)notify()
  }}
}
