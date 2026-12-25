import type {Presets} from '../types/score'

const tuningLabels: Record<string, string> = {
  bass_4_std: '四弦贝斯 标准 (G-D-A-E)',
  bass_4_dropd: '四弦贝斯 降 D (G-D-A-D)',
  bass_4_eb: '四弦贝斯 降半音 (G♭-D♭-A♭-E♭)',
  bass_5_std: '五弦贝斯 标准 (G-D-A-E-B)',
  bass_6_std: '六弦贝斯 标准 (C-G-D-A-E-B)',
  guitar_6_std: '六弦吉他 标准 (E-B-G-D-A-E)',
  guitar_6_dropd: '六弦吉他 降 D (E-B-G-D-A-D)',
  guitar_6_eb: '六弦吉他 降半音 (E♭)',
  guitar_6_openg: '六弦吉他 开放 G (D-B-G-D-G-D)',
  guitar_7_std: '七弦吉他 标准 (E-B-G-D-A-E-B)',
  guitar_8_std: '八弦吉他 标准 (E-B-G-D-A-E-B-F♯)',
  ukulele_4_std: '四弦尤克里里 标准 (A-E-C-G)',
  banjo_5_std: '五弦班卓琴 开放 G (D-B-G-D-G)',
  piano: '钢琴 / 键盘（三角钢琴）',
  drums: '架子鼓 / 打击乐',
}

// General MIDI program numbers are zero-based. Each row is a family of eight.
const gmLabels = [
  '大钢琴', '明亮钢琴', '电声大钢琴', '酒吧钢琴', '电钢琴 1', '电钢琴 2', '羽管键琴', '电翼琴',
  '钢片琴', '钟琴', '八音盒', '颤音琴', '马林巴琴', '木琴', '管钟', '扬琴',
  '拉杆风琴', '打击式风琴', '摇滚风琴', '教堂管风琴', '簧风琴', '手风琴', '口琴', '探戈手风琴',
  '尼龙弦吉他', '钢弦吉他', '爵士电吉他', '清音电吉他', '闷音电吉他', '过载吉他', '失真吉他', '吉他泛音',
  '原声贝斯', '指弹电贝斯', '拨片电贝斯', '无品贝斯', '击弦贝斯 1', '击弦贝斯 2', '合成贝斯 1', '合成贝斯 2',
  '小提琴', '中提琴', '大提琴', '低音提琴', '弦乐颤弓', '弦乐拨奏', '竖琴', '定音鼓',
  '弦乐合奏 1', '弦乐合奏 2', '合成弦乐 1', '合成弦乐 2', '合唱（啊）', '人声（哦）', '合成人声', '管弦乐重击',
  '小号', '长号', '大号', '弱音小号', '圆号', '铜管合奏', '合成铜管 1', '合成铜管 2',
  '高音萨克斯', '中音萨克斯', '次中音萨克斯', '上低音萨克斯', '双簧管', '英国管', '巴松管', '单簧管',
  '短笛', '长笛', '竖笛', '排箫', '吹瓶声', '尺八', '口哨', '陶笛',
  '合成主音（方波）', '合成主音（锯齿波）', '合成主音（汽笛）', '合成主音（吹管）', '合成主音（查朗戈琴）', '合成主音（人声）', '合成主音（五度）', '合成主音（贝斯叠加）',
  '合成音垫（新世纪）', '合成音垫（温暖）', '合成音垫（复音）', '合成音垫（合唱）', '合成音垫（弓弦）', '合成音垫（金属）', '合成音垫（光环）', '合成音垫（扫频）',
  '合成音效（雨声）', '合成音效（配乐）', '合成音效（水晶）', '合成音效（氛围）', '合成音效（明亮）', '合成音效（精灵）', '合成音效（回声）', '合成音效（科幻）',
  '西塔琴', '班卓琴', '三味线', '日本筝', '拇指琴', '风笛', '民谣提琴', '印度唢呐',
  '叮当铃', '阿戈戈铃', '钢鼓', '木鱼', '太鼓', '旋律通鼓', '合成鼓', '反向镲',
  '吉他换把声', '呼吸声', '海浪声', '鸟鸣声', '电话铃声', '直升机声', '掌声', '枪声',
]

// Keep preset IDs, track names and source notation intact for file interchange.
export function localizePresets(data: Presets): Presets {
  return {
    ...data,
    tuningPresets: Object.fromEntries(Object.entries(data.tuningPresets).map(([id, preset]) =>
      [id, {...preset, label: tuningLabels[id] ?? preset.label}])),
    jianpuExamples: data.jianpuExamples.map(example => example.id === 'bass_walk'
      ? {...example, name: '流行贝斯走句 (F大调)'} : example),
    gmInstruments: data.gmInstruments.map(item => ({...item, name: gmLabels[item.program] ?? item.name})),
  }
}
