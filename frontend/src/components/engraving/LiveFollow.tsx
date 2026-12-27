import {useEffect,useLayoutEffect,useRef,useState} from 'react'
import {createPortal} from 'react-dom'
import type {Viewport} from './ScoreCursor'
import type {Playhead,Selection} from '../../types/score'
import type {SystemIndex} from './window'
import type {FollowOptions} from '../../live/settings'
import {rowTiming,scrollTarget} from './follow'

export function LiveFollow({geometry:g,viewport:v,focus,head,options:o,x}:{
  geometry:SystemIndex;viewport:Viewport;focus:Selection|Playhead;head:Playhead|null;options:FollowOptions;x:number
}){
  const scroller=v.scroller
  const [manual,setManual]=useState(false)
  const timer=useRef<number>()
  const target=useRef<(now:number)=>number>(()=>0)
  useEffect(()=>{
    if(!scroller||o.mode==='manual')return
    function browse(){
      clearTimeout(timer.current)
      setManual(true)
      timer.current=window.setTimeout(()=>setManual(false),2500)
    }
    scroller.addEventListener('wheel',browse,{passive:true})
    scroller.addEventListener('touchmove',browse,{passive:true})
    return ()=>{
      scroller.removeEventListener('wheel',browse)
      scroller.removeEventListener('touchmove',browse)
      clearTimeout(timer.current)
      setManual(false)
    }
  },[scroller,o.mode])
  useLayoutEffect(()=>{
    const i=g.measures[focus.measure].system
    const y=(n:number)=>v.top+g.offsets[n]+g.rows[n].top*g.scale
    const {start,length,rowBeats}=rowTiming(g.rows[i],focus.measure,focus.beat)
    const since=performance.now()
    target.current=now=>{
      const fraction=head?.durationMs?Math.min(1,((head.elapsedMs||0)+now-since)/head.durationMs):0
      return scrollTarget(y(i),g.rows[i+1]?y(i+1):y(i),v.height,(start+length*fraction)/rowBeats,rowBeats,o)
    }
  },[focus,head,g,v,o])
  useLayoutEffect(()=>{
    if(!scroller||manual||o.mode==='manual')return
    const left=v.left+x*g.scale
    if(left-scroller.scrollLeft>v.width-8||left<scroller.scrollLeft+8)
      scroller.scrollLeft=Math.max(0,left-v.width/3)
  },[scroller,manual,o.mode,v,g,x])
  useEffect(()=>{
    if(!scroller||manual||o.mode==='manual')return
    let id=0,last=performance.now()
    const move=(now:number)=>{
      const delta=target.current(now)-scroller.scrollTop
      const weight=1-Math.exp(-Math.max(1,now-last)/95)
      if(Math.abs(delta)>.5)
        scroller.scrollTop+=Math.abs(delta)>2*v.height||Math.abs(delta)<5?delta:delta*weight
      last=now
      if(head||Math.abs(delta)>1)id=requestAnimationFrame(move)
    }
    id=requestAnimationFrame(move)
    return ()=>cancelAnimationFrame(id)
  },[manual,scroller,o.mode,v.height,!!head,head?null:focus,g,o])
  return manual?createPortal(<button className="back-follow" onClick={()=>setManual(false)}>回到跟谱位置</button>,document.body):null
}
