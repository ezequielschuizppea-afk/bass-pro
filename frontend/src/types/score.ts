export interface Duration {
  value:number
  dotted?:boolean
  doubleDotted?:boolean
  tuplet?:{enters:number;times:number}|null
}
export interface NoteEffect {
  hammer?:boolean; slide?:string|null; bend?:{type:string;semitones:number;points?:{offset:number;semitones:number}[]}|null
  harmonic?:string|null; vibrato?:boolean; palmMute?:boolean; letRing?:boolean
  accent?:boolean; heavyAccent?:boolean; staccato?:boolean; ghost?:boolean; dead?:boolean
  [key:string]:unknown
}
export interface Note {
  string:number; fret:number; midi:number; velocity:number; type:string; effect?:NoteEffect; unplayable?:boolean
  staff?:number; voice?:number; continuation?:boolean; staffStep?:number
}
export interface Beat {
  id:string; duration:Duration; isRest:boolean; notes:Note[]; effect?:Record<string,unknown>
  lyrics?:string; text?:string; chord?:string; tempo?:number
  graceNotes?:'BeforeBeat'|'OnBeat'
}
export interface Measure {number:number; beats:Beat[]}
export interface Meter {num:number; den:number}
export interface Header {
  number:number; timeSignature?:Meter; keySignature?:string; tempo?:number
  keyMode?:'major'|'minor'; tempoChanges?:{position:number;bpm:number;linear:boolean}[]
  marker?:{title:string;color?:string}; repeatOpen?:boolean; repeatClose?:number; repeatAlternative?:number
}
export interface Track {
  id:string; name:string; instrument:number; channel:number; isPercussion:boolean; clef:string
  tuning:number[]; fretCount:number; capo:number; volume:number; pan:number; color:string
  muted:boolean; solo:boolean; measures:Measure[]; jianpuBaseOctave?:number
}
export interface SyncPoint {
  bar:number
  position:number
  frameOffset:number
  modifiedTempo:number
  originalTempo?:number
  barOccurrence?:number
}
export interface BackingTrack {
  id:string
  name:string
  originalName?:string
  mimeType:string
  size?:number
  enabled:boolean
  muted:boolean
  solo:boolean
  volume:number
  pan:number
  framePadding:number
  sampleRate?:number
  semitones?:number
  cents?:number
  syncPoints?:SyncPoint[]
  useSyncPoints?:boolean
  hasAudio?:boolean
  missing?:boolean
  source?:'embedded'|'local'|'missing'
  audioUrl?:string
}
export interface Score {
  id:string
  meta:{title:string; subtitle?:string; artist:string; album?:string; tempo:number
    keySignature:string; keyMode?:'major'|'minor'; timeSignature:Meter; encoding?:string; [key:string]:unknown}
  measures:Header[]
  tracks:Track[]
  backingTrack?:BackingTrack
}
export interface Preset {
  label:string; tuning:number[]; instrument:number; clef:string; trackName:string; fretCount:number; color:string
}
export interface Presets {
  tuningPresets:Record<string,Preset>
  keySignatures:Record<string,{label:string;jianpu:string;tonic:number;fifths:number}>
  jianpuExamples:{id:string;name:string;text:string;preset:string}[]
  gmInstruments:{program:number;name:string}[]
}
export type ViewMode='all'|'staff_tab'|'tab'|'staff'|'jianpu'|'staff_jianpu'
export type InputMode='tab'|'staff'|'jianpu'
export interface Selection {measure:number;beat:number;string:number}
export interface Playhead {measure:number;beat:number;durationMs:number;tempo:number;elapsedMs?:number}
export interface PlayheadStore {
  subscribe:(notify:()=>void)=>()=>void
  getSnapshot:()=>Playhead|null
}
