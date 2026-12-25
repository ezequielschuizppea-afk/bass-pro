# Bass Pro v1.0.1（Android 离线体验升级 & Windows 单文件版）

> **免责与来源声明**：本项目为**非官方独立开源工具**，与 **Guitar Pro（Arobas Music）** 及 **Bass Pro Shops** 无任何关联。本项目及安装包**不包含任何受版权保护的曲谱、PDF 或音频文件**；用户自行导入的文件版权归原权利人所有。

## v1.0.1 更新内容
- **Android `BassPro.apk` 新增免联机离线体验模式**（`versionCode 2` / `versionName 1.0.1`）：
  - 启动页新增 **“跳过，直接进入离线版”** 按钮，内置演示谱与乐器预设（`assets/web/`），无需连接电脑即可浏览/编辑/试听演示谱、切换 6 种谱面视图、使用指板/键盘/鼓垫与混音台；
  - 离线版右上角点击“**连接服务**”可随时切回联机模式，连接电脑端 `BassPro.exe --lan` 解锁 PDF 转 GP5、`.gp/.gp5` 读写与内嵌原曲音频轨等全部功能。
- **同步 `README.md` 双语说明**（先中文后英文，包含完整功能介绍、快捷键、AGPL-3.0 协议与免责声明）。
- `BassPro.exe`（Windows 单文件版）与 v1.0.0 相同，未变更。

## 新手直接下载（Assets）

| 文件 | 平台 | 大小 | SHA-256 校验值 |
| --- | --- | --- | --- |
| `BassPro.apk` | Android 伴侣端 + 离线体验（API 24+） | 161,937 字节（约 158 KB） | `4ec5237ef91fa52106252ad75792ebbab54a3f3ba21e588e4c98cc1891fcc173` |
| `BassPro.exe` | Windows 64 位单文件版（免安装） | 78,760,793 字节（约 75.11 MB） | `245b39a6db139fee0deed6b555c2692e2a2a19ec5545a70455e83a112e137064` |

## 使用说明

### Windows 电脑端（`BassPro.exe`）
1. 下载 `BassPro.exe`，双击运行即可自动打开浏览器进入中文编辑工作台（无需安装 Python 或 Node.js）。
2. 若首次运行弹出 SmartScreen 提示，点 **“更多信息 → 仍要运行”** 即可。
3. 局域网给手机连：在命令行运行 `BassPro.exe --lan`，控制台会显示 `Phone / LAN access: http://<局域网IP>:5180`。

### Android 手机端（`BassPro.apk`）
1. 下载安装（首次需开启“**允许安装未知来源应用**”）。
2. 打开即可点 **“跳过，直接进入离线版”** 免联机体验，或填入电脑端 `http://<局域网IP>:5180` 联机使用完整功能。

## 开源协议与对应源码
- 本项目遵循 **GNU Affero General Public License v3.0（AGPL-3.0）** 开源，完整许可证见 [`LICENSE`](LICENSE)，第三方依赖声明见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。
- Release 附件对应本 tag（`v1.0.1`）源码。
