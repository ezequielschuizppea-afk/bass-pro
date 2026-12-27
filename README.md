# Bass Pro 与 Bass Pro Live

本仓库包含两个独立软件。制谱和转换文件用 **Bass Pro**，排练或演出看谱用 **Bass Pro Live**。

| 软件 | 主要用途 | 启动入口 | 默认端口 | Android 包名 | Release 标签 |
| --- | --- | --- | --- | --- | --- |
| Bass Pro | 多轨制谱、PDF 转 GP5、简谱互转 | `run.py` · [编辑器](http://127.0.0.1:5180/index.html) | 5180 | `com.basspro.app` | `studio-v*` |
| Bass Pro Live | 现场看谱、原唱对齐、翻唱适配、实时听音控速 | `run_live.py` · [现场版](http://127.0.0.1:5181/live) | 5181 | `com.basspro.live` | `live-v*` |

在 [Releases 列表](https://github.com/ezequielschuizppea-afk/bass-pro/releases) 按标签选择下载，实际可用版本以已发布的附件为准。

- **下载 Bass Pro** 请选 `studio-v*` 下对应平台的编辑器安装包。早期 `v1.0.x` 为编辑器版本。
- **下载 Bass Pro Live** 请选 `live-v*` 下对应平台的现场版安装包。首次使用请看 [Live 三步上手与原唱对齐](LIVE.md)。

Live 快速上手请点「打开乐谱」，没有原唱时点「导入音频」。选择「对齐 / 翻唱」校准拍点、设置移调并保存本曲配置，排练时点「开启监听」。

下文介绍 Bass Pro 编辑器。

[中文说明](#中文说明) | [English](#english)

---

## 中文说明

**Bass Pro** 是一款免费开源的多轨贝斯 / 吉他制谱、播放与 PDF 转谱工具，采用全中文深色谱面优先界面，本地浏览器即开即用（Flask + React + SVG 渲染 + Web Audio 合成）。

> **非官方与免责声明**：本项目为独立开源工具，与 **Guitar Pro（Arobas Music）** 及 **Bass Pro Shops** 无任何关联。本仓库及发行包**不包含任何受版权保护的曲谱、PDF 或音频文件**；用户自行导入内容的版权归原权利人所有。

### 新手直接下载

前往 [**Releases 页面**](https://github.com/ezequielschuizppea-afk/bass-pro/releases) 选择 Bass Pro 编辑器版本。

- **Windows 电脑端（`BassPro.exe`）**：单文件免安装，双击即可自动打开浏览器进入编辑工作台（无需安装 Python 或 Node.js）。
  - 首次运行若弹出 Windows SmartScreen 提示，点 **“更多信息 → 仍要运行”** 即可（也可对照 Release 页面提供的 `SHA-256` 校验值）。
  - 局域网给手机连：在命令行运行 `BassPro.exe --lan`，控制台会显示手机访问地址 `http://<局域网IP>:5180`。
- **Android 手机端（`BassPro.apk`）**：v1.0.1 起**支持免联机离线体验**（点击“跳过，直接进入离线版”即可浏览/编辑/试听演示谱、6 种视图切换、指板/键盘/鼓垫与混音台）；连接同一 Wi-Fi 下运行的 `BassPro.exe --lan`（或自建服务器）即可解锁 PDF 转 GP5、`.gp/.gp5` 读写与内嵌原曲音频轨等全部功能。

### 核心功能

- **多格式曲谱读写**：支持读写 `.gp3 / .gp4 / .gp5`（自动识别或手动指定 GBK / UTF-8 / Shift-JIS / Windows-1252），支持读取 `.gp`（GP7/8）与 `.gpx`（GP6），以及 MIDI / MusicXML / Bass Pro JSON 导入导出。
- **兼容 Guitar Pro 7/8 内嵌原曲音频轨**：
  - 自动解析 `<Assets>`、`<BackingTrack>` 和 `<SyncPoint>` 同步点，保留原始音量、声像、静音（M）、独奏（S）与帧偏移；
  - 按文件头魔数识别真实音频格式（MP3 / FLAC / WAV / OGG / M4A / AAC / WebM）；
  - HTTP Range `206` 分段流式播放，44.1 kHz 帧精度对齐，`SyncPoint` 浮点速度锁定原曲；
  - 原曲直通输出不经过合成器压缩器；25%–200% 变速练习保持原曲音高不变；
  - 混音台支持手动导入/替换本地音频轨、微调偏移（ms）及开关同步点。
- **增强版 PDF 转 GP5**：支持贝斯 / 吉他 / 尤克里里 / 班卓琴（4–8 弦）、纯 TAB、LilyPond 五线谱、文本层简谱与可选 OCR；提供原页对照预览、逐小节诊断与 GP5 回环校验。
- **简谱 ⇄ 五线谱 / TAB 双向互转**：实时预览、首调移调、复制/打印/导出 `.txt` 与 `.gp5`。
- **六视图同步编辑与混音台**：全部 / 五线谱 + TAB / 纯 TAB / 五线谱 / 简谱 / 对照，内置指板、键盘、鼓垫、节拍器、预备拍、循环区间与多轨混音台。

### 常用快捷键

| 按键 | 功能 |
| --- | --- |
| `Space` / `L` | 播放或暂停 / 开关区间循环 |
| `Ctrl+1` | 显示/隐藏左侧记谱工具栏 |
| `←` `→` / `Tab` / `Shift+Tab` | 左右移动节拍 |
| `↑` `↓` / `Home` / `End` | 切换琴弦 / 跳到首尾小节 |
| `Enter` / `Shift+Enter` | 插入一拍 / 插入一小节 |
| `Delete` / `Shift+Delete` | 删除音符 / 删除一拍 |
| `0–9`（TAB） | 输入品格（650 ms 内连按输入两位数） |
| `A–G` / `Shift+A–G`（五线谱） | 输入当前调内音 / 添加和弦音 |
| `1–7` / `0`（简谱） | 输入级数 / 休止符 |
| `[` / `]` | 降半音 / 升半音 |
| `.` / `T` | 附点 / 三连音 |
| `X` `G` `H` `S` `V` `M` | 闷音 / 鬼音 / 击勾弦 / 滑音 / 揉弦 / 制音 |
| `E` / `R` / `?` | 拍细节 / 小节设置 / 快捷键说明 |
| `Ctrl+Z` / `Ctrl+Y` | 撤销 / 重做 |
| `Ctrl+O` / `Ctrl+S` | 打开文件 / 保存项目（JSON） |

### 从源码运行

```powershell
# 构建前端
Set-Location frontend
npm.cmd install
npm.cmd run build
Set-Location ..

# 启动服务并打开浏览器
python run.py --open
```

运行测试：

```powershell
python -m unittest discover -s tests -v
Set-Location frontend
npm.cmd test
npm.cmd run build
Set-Location ..
python tests\browser_check.py
node tests\playback_benchmark.mjs
```

> 本地外部曲谱样本测试在缺少对应文件时会自动跳过。

### 开源协议与声明

- 本项目遵循 **GNU Affero General Public License v3.0（AGPL-3.0）** 开源，完整许可证见 [LICENSE](LICENSE)。
- 第三方依赖许可清单（包括 `PyMuPDF`、`PyGuitarPro`、`chardet` 及 MIT 协议的 `pdf-tab-to-gp5` 参考算法）见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

---

## English

**Bass Pro** is a free, open-source multitrack bass/guitar TAB editor, player, and PDF-to-GP5 converter served locally in your browser (Flask + React + SVG engraving + Web Audio synthesis).

> **Disclaimer**: This is an **unofficial, independent open-source project**. It is not affiliated with, endorsed by, or sponsored by **Arobas Music (Guitar Pro)** or **Bass Pro Shops**. No copyrighted sheet music, PDFs, or audio recordings are bundled with the source code or release binaries; users are solely responsible for the rights to any files they import.

### Quick Download

Choose the editor release (`studio-v*`) on [**GitHub Releases**](https://github.com/ezequielschuizppea-afk/bass-pro/releases). The separate [Bass Pro Live](LIVE.md) stage app uses `live-v*`.

- **Windows (`BassPro.exe`)**: Standalone single-file executable (no Python or Node.js required). Run `BassPro.exe --lan` to expose the server on your local Wi-Fi for phone access.
- **Android (`BassPro.apk`)**: Starting in v1.0.1, supports **offline demo mode** (tap “跳过，直接进入离线版” to browse, edit, and play back the demo score, switch all 6 views, and use the fretboard/keyboard/drum pads & mixer without a PC); connect to `BassPro.exe --lan` (or a self-hosted instance) for full PDF-to-GP5, `.gp/.gp5` I/O, and embedded audio track support.

### Key Features

- **Format interoperability**: Read/write `.gp3 / .gp4 / .gp5` (auto or manual GBK / UTF-8 / Shift-JIS / Windows-1252), read `.gp` (GP7/8) and `.gpx` (GP6), and import/export MIDI, MusicXML, and Bass Pro JSON.
- **Guitar Pro 7/8 embedded audio tracks**: Extracts `<Assets>`, `<BackingTrack>`, and `<SyncPoint>` metadata (volume, pan, mute/solo, 44.1 kHz frame padding), detects real MIME types by magic bytes (MP3/FLAC/WAV/OGG/M4A/AAC/WebM), streams via HTTP Range `206`, locks playback tempo to `SyncPoint`s, preserves pitch across 25%–200% practice speeds, bypasses the synth compressor, and supports importing/replacing local backing tracks with live offset (ms) adjustment.
- **Enhanced PDF-to-GP5 import**: Vector TAB (4–8 strings), TAB-only GP7 exports, LilyPond five-line staff, text-layer Jianpu, and optional RapidOCR fallback with side-by-side preview, per-bar diagnostics, and GP5 round-trip verification.
- **Bidirectional Jianpu ⇄ Staff / TAB**: Live SVG preview, movable-Do transposition, copy/print, `.txt` and `.gp5` export.
- **Six synchronized views & mixer**: All / Staff+TAB / TAB / Staff / Jianpu / Staff+Jianpu, with collapsible mixer, fretboard, piano keyboard, drum pads, metronome, count-in, and practice loops.
- **Performance**: In local desktop benchmarks, a complex 6-track GP7/8 score (170+ bars) opened in ~187 ms, track switches took 12.7–22.7 ms, and the score paper covered 87.50% of a 1440 × 900 viewport (83.78% at 1024 × 700).

### Run from Source

```powershell
Set-Location frontend
npm.cmd install
npm.cmd run build
Set-Location ..
python run.py --open
```

Development mode uses `npm.cmd run dev` in `frontend` alongside the running Python server. The application runs standalone with no external reference project required. See [PDF recognition sources and MIT attribution](backend/pdf_engine/reference/README.md).

### Interchange Limits

| Format | Support and caveats |
| --- | --- |
| Bass Pro JSON | Open and save editable projects, including eight-string tracks. |
| GP3, GP4, GP5 | Read and write. Legacy formats allow at most seven strings; GP3 has fewer effects. |
| GP6 `.gpx` | Import BCFS/BCFZ containers in memory (64 MiB limit). |
| GP7/8 `.gp` | Import `Content/score.gpif` and stream embedded backing audio (up to 150 MiB upload). |
| MIDI / MusicXML | Import and export (MXL import supported). |

### Reproduce Checks

```powershell
python -m unittest discover -s tests -v
Set-Location frontend
npm.cmd test
npm.cmd run build
Set-Location ..
python tests\browser_check.py
node tests\playback_benchmark.mjs
```

### License

- Distributed under the **GNU Affero General Public License v3.0 (AGPL-3.0)** — see [LICENSE](LICENSE).
- Third-party notices and MIT attribution for `pdf-tab-to-gp5` are documented in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
