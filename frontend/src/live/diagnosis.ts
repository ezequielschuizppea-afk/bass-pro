import {matchFloor,type Settings} from './settings'
import type {Session} from './audio/session'

export const modes=[
  {label:'手动点播放',musicEnabled:false,stickEnabled:false},
  {label:'听歌自动开跑',musicEnabled:true,stickEnabled:false},
  {label:'等鼓棒开跑',musicEnabled:false,stickEnabled:true},
  {label:'鼓棒 + 音乐',musicEnabled:true,stickEnabled:true}
]
export function diagnosis(a:Session){
  const {settings:s,tr,follower:f,sticks}=a
  const active=a.mic||a.simulation
  if(a.opening)return '正在连接麦克风，请允许浏览器使用麦克风'
  if(a.listener.analyzer.calibrating&&a.mic)return '正在测量房间音量，请保持安静约 1 秒'
  if(a.pending!==undefined)return '鼓棒已数齐 · '+Math.round(sticks.bpm)+' BPM，准备起播'
  if(!active&&!tr.playing)return '第 1 步：点「打开乐谱」导入曲谱 → 第 2 步：选「听歌 / 鼓棒 / 手动」→ 点「开启监听」开启麦克风，或按 ▶ 播放'
  const {measure,beat,nominalBpm}=a.current,bpm=Math.round(nominalBpm*tr.rate)
  const location='第 '+(measure+1)+' 小节 · '+(beat+1)+' 拍'
  if(!active)return '正在播放 '+location+' · '+bpm+' BPM，开启监听可听音跟速'
  if(tr.playing&&!s.followEnabled)return '手动控速 · '+bpm+' BPM，可在现场 DIY 开启自动跟速'
  const counting=!tr.playing&&s.stickEnabled&&sticks.count>0
  if(a.mic&&!counting&&a.db<a.noise+5)return '已监听 · 几乎没听到声音（当前 '+Math.round(a.db)+' dBFS），请靠近麦克风或调高增益'
  if(!tr.playing){
    if(counting||s.stickEnabled&&!s.musicEnabled)
      return '正在等 '+s.stickCount+' 声均匀鼓棒（已收到 '+sticks.count+'/'+s.stickCount+(sticks.bpm?'，预估 '+Math.round(sticks.bpm)+' BPM':'')+'）'
    if(s.musicEnabled)return '正在等歌声 / 乐器响起（音量高于门槛后持续 '+s.musicConfirmMs+' ms 自动开跑）'+(s.stickEnabled?'，也可敲 '+s.stickCount+' 声鼓棒':'')
    return '已监听 · 按 ▶ 播放，起播后可自动跟速'
  }
  if(!f.estimated)return '正在听现场节奏 · '+location+' · '+bpm+' BPM'
  const percent=Math.round(f.confidence*100)+'%'
  if(f.confidence<matchFloor(s))return '声音与当前谱面匹配偏低（'+percent+'），请确认是同一首歌，翻唱请选「翻唱容错」或检查移调'
  return '已锁定 '+location+'（匹配 '+percent+'）· 现场 '+bpm+' BPM（'+(tr.rate>1.02?'自动提速':tr.rate<.98?'自动降速':'同步中')+'）'
}
export function transposeHint(s:Settings,shift?:number){
  if(s.matchProfile==='rhythm'||s.listenFocus==='rhythm')return '只听节奏'
  if(s.transposeMode==='auto')return shift===undefined?'自动识别调性':'检测到移调：'+(shift>0?'+':'')+shift+' 半音（已自动适配）'
  return s.transposeSemitones?'手动移调 '+s.transposeSemitones+' 半音':''
}
