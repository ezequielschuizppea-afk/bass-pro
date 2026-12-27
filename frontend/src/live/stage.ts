import {useEffect,useState} from 'react'
const bridge=(window as Window & {BassProAndroid?:{
  setOrientation:(m:string)=>void,setKeepScreenOn?:(on:boolean)=>void
}}).BassProAndroid

export function useStage(awake:boolean){
  const [full,setFull]=useState(false)
  const [locked,setLocked]=useState(false)
  useEffect(()=>{
    let lock:WakeLockSentinel|undefined,active=true
    async function renew(){
      if(!awake||document.hidden||!navigator.wakeLock||bridge?.setKeepScreenOn)return
      try{
        const value=await navigator.wakeLock.request('screen')
        if(!active){void value.release();return}
        lock=value
        setLocked(true)
        lock.addEventListener('release',()=>{if(active)setLocked(false)})
      }catch{setLocked(false)}
    }
    bridge?.setKeepScreenOn?.(awake)
    setLocked(awake&&!!bridge?.setKeepScreenOn)
    void renew()
    const sync=()=>setFull(!!document.fullscreenElement)
    document.addEventListener('fullscreenchange',sync)
    document.addEventListener('visibilitychange',renew)
    return ()=>{
      active=false
      void lock?.release()
      bridge?.setKeepScreenOn?.(false)
      document.removeEventListener('visibilitychange',renew)
      document.removeEventListener('fullscreenchange',sync)
    }
  },[awake])
  async function toggle(){
    if(bridge){bridge.setOrientation(full?'portrait':'landscape');setFull(!full);return}
    if(document.fullscreenElement){
      screen.orientation?.unlock?.()
      await document.exitFullscreen()
    }else{
      await document.documentElement.requestFullscreen()
      const ori=screen.orientation as ScreenOrientation&{lock?:(mode:string)=>Promise<void>}
      try{await ori?.lock?.('landscape')}catch{}
    }
  }
  return {full,toggle,locked}
}
