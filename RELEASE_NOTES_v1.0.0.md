# Bass Pro v1.0.0（开源免费版）

> **免责与来源声明**：本项目为**非官方独立开源工具**，与 **Guitar Pro（Arobas Music）** 及 **Bass Pro Shops** 无任何关联。本项目及安装包**不包含任何受版权保护的曲谱、PDF 或音频文件**；用户自行导入的文件版权归原权利人所有。

## 新手直接下载（Assets）

| 文件 | 平台 | 大小 | SHA-256 校验值 |
| --- | --- | --- | --- |
| `BassPro.exe` | Windows 64 位单文件版（免安装） | 78,760,793 字节（约 75.11 MB） | `245b39a6db139fee0deed6b555c2692e2a2a19ec5545a70455e83a112e137064` |
| `BassPro.apk` | Android 伴侣端（API 24+，连接电脑/服务器） | 45,384 字节（约 44 KB） | `55c0ed8a2e563a3e08ee0664773298946d1fc2627a58bde67337f1a998ed3803` |

## 使用说明

### Windows 电脑端（`BassPro.exe`）
1. 下载 `BassPro.exe`，双击运行即可自动打开浏览器进入中文编辑工作台（无需安装 Python 或 Node.js）。
2. **SmartScreen 提示**：由于本开源版本未购买付费代码签名证书，首次运行可能弹出“Windows 已保护你的电脑”，点击 **“更多信息 → 仍要运行”** 即可。也可通过上面提供的 `SHA-256` 值核对文件完整性。
3. **局域网给手机连**：在命令行运行 `BassPro.exe --lan`（或双击 `启动手机联机.bat`），控制台会显示 `Phone / LAN access: http://<局域网IP>:5180`。

### Android 手机端（`BassPro.apk`）
1. 本 APK 为**伴侣客户端**：通过同一 Wi-Fi 连接电脑端的 `BassPro.exe --lan`（或自建服务器），即可在手机上完整使用 PDF 转 GP5、简谱互转与内嵌原曲音频轨等全部功能。
2. 首次安装需在手机系统设置中开启“**允许安装未知来源应用**”。

## 核心功能亮点
- 读写 `.gp3 / .gp4 / .gp5`，读取 `.gp`（GP7/8）与 `.gpx`（GP6），支持 MIDI / MusicXML / Bass Pro JSON 导入导出；
- **兼容 Guitar Pro 7/8 内嵌原曲音频轨**（MP3/FLAC/WAV/OGG/M4A 魔数识别、HTTP Range `206` 流式播放、44.1 kHz 帧偏移与 `SyncPoint` 同步点对齐、变速保调练习、独立混音通道）；
- 增强版 PDF 转 GP5（贝斯/吉他/尤克里里/班卓琴、纯 TAB、LilyPond 五线谱、文本层简谱、逐小节诊断与回环校验）；
- 简谱 ⇄ 五线谱 / TAB 双向互转与六视图同步；
- 全中文深色谱面优先界面（参考 Guitar Pro 布局理念，独立 SVG 渲染与 Web Audio 合成）。

## 开源协议与对应源码
- 本项目遵循 **GNU Affero General Public License v3.0（AGPL-3.0）** 开源，完整许可证见 [`LICENSE`](LICENSE)，第三方依赖声明见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。
- Release 中分发的 `BassPro.exe` 与 `BassPro.apk` 对应本 tag（`v1.0.0`）源码，任何人均可自由审阅、修改与自行重新构建。
