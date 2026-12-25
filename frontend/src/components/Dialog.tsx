import {useEffect, useRef, type ReactNode} from 'react'
import {X} from 'lucide-react'

interface Props {
  title:string; subtitle?:string; section:string; onClose:()=>void; children:ReactNode
  wide?:boolean; busy?:boolean
}
export default function Dialog({title,subtitle,section,onClose,children,wide,busy}:Props){
  const ref=useRef<HTMLDialogElement>(null)
  useEffect(()=>{
    const el=ref.current!
    el.showModal()
    return ()=>el.close()
  },[])
  return <dialog ref={ref} className={wide?'wide-dialog':''} aria-labelledby="dialog-title"
    onCancel={e=>{e.preventDefault();if(!busy)onClose()}}>
    <header className="dialog-title">
      <div><small>{section}</small><h2 id="dialog-title">{title}</h2>{subtitle&&<p>{subtitle}</p>}</div>
      <button aria-label="关闭" className="icon" disabled={busy} onClick={onClose}><X size={18}/></button>
    </header>
    {children}
  </dialog>
}
