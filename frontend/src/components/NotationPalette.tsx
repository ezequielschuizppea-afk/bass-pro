import {ArrowUpDown, ChevronRight, Flag, ListMusic, Minus, Plus, RotateCw, Settings2, Trash2} from 'lucide-react'
import type {Beat,Note} from '../types/score'

const effects=[
  ['tie','延音','延音线连接上一音'],['dead','闷X','闷音 / 哑音 (X)'],['ghost','鬼音','鬼音 / 装饰轻音 (G)'],
  ['hammer','H/P','击弦 / 勾弦 (H)'],['slide','滑音','滑音至下一音 (S)'],['bend','推弦','推弦全音'],
  ['vibrato','揉弦','揉弦 (V)'],['palmMute','P.M.','手掌闷音 (M)'],['harmonic','N.H.','自然泛音'],
  ['accent','重音','重音'],['heavyAccent','强音','强重音'],['staccato','跳音','跳音 / 断奏'],
  ['slap','拍弦','Slap 拍弦'],['pop','勾弦','Pop 勾弦'],['letRing','留音','持续留音'],
]
const actions=[
  ['insertBeat','插入节拍',Plus,'Enter'],['removeBeat','删除节拍',Minus,'⇧ Del'],
  ['insert','新增小节',Plus,'⇧ Enter'],['delete','删除小节',Trash2,''],
  ['bar','小节设置',Flag,'R'],['beat','节拍详情',ListMusic,'E'],
  ['refinger','自动指法',RotateCw,''],['transpose','移调',ArrowUpDown,''],
  ['track','音轨设置',Settings2,'']
] as const

function NoteIcon({value}:{value:number}){
  return <svg aria-hidden width="22" height="24" viewBox="0 0 22 26">
    <ellipse cx={value===1?11:7} cy={value===1?14:21} rx="4.2" ry="2.8"
      transform={value===1?'rotate(-15 11 14)':'rotate(-22 7 21)'}
      stroke="currentColor" strokeWidth="1.6" fill={value<=2?'none':'currentColor'}/>
    {value>1&&<path d="M11 20V2" stroke="currentColor" strokeWidth="1.5"/>}
    {Array.from({length:Math.max(0,Math.log2(value)-2)},(_,i)=>
      <path key={i} transform={'translate(0 '+4*i+')'} fill="currentColor" d="M11 2 Q12 5 16 7 Q20 10 17 16 Q19 10 11 7Z"/>)}
  </svg>
}
interface Props {
  beat?:Beat; note?:Note; onDuration:(value:number)=>void; onToggle:(id:string)=>void
  onAction:(action:string)=>void; canDelete:boolean
}
export default function NotationPalette({beat,note,onDuration,onToggle,onAction,canDelete}:Props){
  const d=beat?.duration
  const modifiers=[
    ['dotted','附点',d?.dotted],['double','双附点',d?.doubleDotted],['triplet','三连音',d?.tuplet],['rest','休止',beat?.isRest]
  ] as const
  return <aside className="palette" aria-label="记谱工具栏">
    <h3>时值</h3>
    <div className="durations">
      {[1,2,4,8,16,32,64].map(value=>
        <button key={value} aria-pressed={d?.value===value} title={value===1?'全音符':'1/'+value+' 音符'}
          onClick={()=>onDuration(value)}><NoteIcon value={value}/><span>{value===1?'全':'1/'+value}</span></button>)}
      <button title="力度、歌词、和弦名与节拍速度" onClick={()=>onAction('beat')}><ListMusic size={18}/><span>详情</span></button>
    </div>
    <div className="modifiers">{modifiers.map(([id,name,on])=>
      <button key={id} aria-pressed={!!on} onClick={()=>onToggle(id)}>{name}</button>)}</div>
    <h3>技巧</h3>
    <div className="techniques">{effects.map(([id,name,title])=>
      <button key={id} title={title} aria-pressed={!!(note?.type===id||note?.effect?.[id]||beat?.effect?.[id])}
        onClick={()=>onToggle(id)}>{name}</button>)}</div>
    <h3>曲谱操作</h3>
    <div className="actions">{actions.map(([id,label,Icon,key])=>
      <button key={id} disabled={id==='delete'&&!canDelete} onClick={()=>onAction(id)}>
        <Icon size={15}/>{label}{key?<kbd>{key}</kbd>:['track','transpose'].includes(id)&&<ChevronRight size={13}/>}
      </button>)}</div>
  </aside>
}
