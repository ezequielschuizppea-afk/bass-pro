import type {Score,Track,Note} from '../types/score'
import {noteAtPitch} from '../utils/music'

// A deterministic multi-part fretboard exercise. Each bar rotates the
// interval pattern, so the listener has real harmonic landmarks to follow.
export function practice():Score{
  const sections=['前奏','主歌 A','预副歌','副歌','间奏','主歌 B','独奏','尾奏']
  const measures=Array.from({length:32},(_,i)=>({number:i+1,marker:i%4?undefined:{title:sections[i/4]}}))
  const tracks:Track[]=['电贝斯','主音吉他','节奏吉他','鼓组'].map((name,i)=>{
    const track:Track={id:'t'+i,name,instrument:[34,29,27,0][i],channel:i===3?9:i,
      isPercussion:i===3,clef:i===3?'percussion':i?'treble_8vb':'bass',
      tuning:i===3?[]:i?[64,59,55,50,45,40]:[43,38,33,28],capo:0,fretCount:24,
      volume:[99,74,65,94][i],pan:[64,78,51,64][i],color:'#49d4b0',muted:false,solo:false,measures:[]}
    track.measures=measures.map(({number},bar)=>{
      const root=28+[0,5,3,7,8,2,10,5,3,0,7,8,5,10,0,2][bar%16]
      const count=i===2?4:8
      const pattern=[0,0,7,12,0,3,5,7]
      return {number,beats:Array.from({length:count},(_,j)=>{
        const d=pattern[(j+bar*3)%8]
        const pitches=i===3?[42,...(j%2?[]:[j%4?38:36])]:
          i===2?[root+12,root+19,root+24]:i===1?[root+24+d]:[root+(j%4?d:0)]
        const notes:Note[]=[]
        for(const m of pitches){
          const n=noteAtPitch(track,m,notes)
          if(n)notes.push({...n,velocity:j%2?78:103})
        }
        return {id:[i,bar,j].join('-'),notes,isRest:!notes.length,duration:{value:count}}
      })}
    })
    return track
  })
  return {id:'live-exercise',meta:{title:'霓虹夜行',artist:'乐队合练曲',tempo:112,
    keySignature:'GMajor',keyMode:'minor',timeSignature:{num:4,den:4}},measures,tracks}
}
