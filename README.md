<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/haas-dark.svg">
    <img src="docs/assets/haas-light.svg" width="388" alt="Haas-ASMR">
  </picture>
</p>

<p align="center"><strong>为日语 ASMR 和音声作品自动生成字幕。</strong></p>

<p align="center">
  <a href="https://github.com/DreamEdm/Haas-ASMR/releases/latest">下载</a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="使用说明.md">使用指南</a> ·
  <a href="#效果评估">效果评估</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/workbench-dark.png">
  <img src="docs/assets/workbench.png" alt="Haas-ASMR 工作台演示，左侧为八条音轨的台本匹配和处理状态，右侧为实时日中双语字幕">
</picture>

把一部日语音声作品的文件夹拖进 Haas-ASMR，就能为每条音轨生成带时间轴的日语字幕。用播放器加载字幕，便能一边听一边看对白。想看中文，也可以接入自己选择的翻译服务。

只有音频就能开始。如果作品还附带台本，也就是写有对白但没有时间标记的文稿，程序可以对照录音，找出每句台词出现的位置。

- **本地识别**　使用 Haas-ASR 和 Haas-ja-v1.5 模型。模型就绪后，日语转录可在 Windows 上离线运行，无需 API 密钥。
- **台本对齐**　对照 TXT 或 PDF 台本，尝试补回漏识别的轻声对白和简短回应。支持 PDF 乱码修复，扫描页可选用本地 OCR。
- **中文字幕**　可以将转录和翻译一次加入队列，也可以直接导入已有的日语 VTT，译文沿用原时间轴。
- **字幕排版**　默认合并相邻短句，减少字幕闪烁和短暂空屏。即使没有台本也能使用。在[三条音轨的对照测试](#效果评估)中，不足一秒的字幕从 217 条降至 0 条。
- **批量处理**　按音轨确认台本和处理进度，整部作品加入队列后按轨导出 VTT、LRC 或 ASS。
- **硬件加速**　自动模式优先使用支持 Vulkan 的 AMD、Intel 或 NVIDIA 显卡。启动或推理失败时切换到 CPU，从当前音轨开头重试。

## 快速开始

1. 从 [Releases](https://github.com/DreamEdm/Haas-ASMR/releases/latest) 下载 **Haas-ASMR-win-x64.zip**，完整解压到可写目录，双击 `Haas-ASMR.exe`。
2. 拖入音频或作品文件夹。有台本时，检查各轨的匹配结果，必要时在轨道详情中点「指定台本」。遇到「待确认」时，选中对应文稿或「无台本」。
3. 选择「仅转录」或「转录并翻译」，确认格式和保存位置，点「加入队列」。程序会按顺序自动处理。默认在原音频旁生成 VTT，完成后可在轨道详情中点「打开所在文件夹」。

首次转录会下载约 **1.24 GB** 的日语模型。生成中文字幕前，先在「设置 → 模型连接」填写服务地址、模型名和密钥。已有日语 VTT 时，直接拖入并选择「仅翻译」。

<details>
<summary>运行环境与批处理入口</summary>

运行环境为 Windows x64、.NET Framework 4.8 和支持 AVX2、FMA 的处理器。桌面端还需要 WebView2 Runtime。便携包自带 Python 和 FFmpeg。双击 `运行环境检测.bat` 可用两秒测试音验证 Vulkan 和 CPU 推理，缺少模型时会触发下载。

桌面端可手动指定 Vulkan 或 CPU。也可以把音频拖到以下批处理文件，直接生成日语字幕。

| 入口 | 设备 | 默认输出 |
|---|---|---|
| `运行(转录)(CPU).bat` | CPU | 原文件旁的 SRT、VTT、LRC |
| `运行(转录)(GPU).bat` | 自动 | 原文件旁的 VTT |
| `运行(转录)(GPU)(输出到当前文件夹).bat` | 自动 | 程序目录下的 `输出` 文件夹，格式为 VTT |

</details>

<details>
<summary>模型下载、翻译接口与排版配置</summary>

- **语音模型**　程序从 Hugging Face 下载 [Haas-ja-v1.5 F16](https://huggingface.co/third-intelligence/Haas-ja-v1.5-GGUF/resolve/eee41edbda83f73f995d07d05a6e4444dbb32255/haas-ja-v1.5-f16.gguf)，通过 SHA-256 校验后保存在 `models/haas-ja-v1.5-f16.gguf`。网络受限时可手动放置同名文件。模型就绪后日语转录完全离线，无需 API 密钥。
- **翻译接口**　BAT 脚本仅执行日语转录，中文翻译由桌面端调用你指定的服务完成。在设置中填写 Base URL、模型名与密钥，支持 **Chat Completions**、**Responses** 或 **Anthropic Messages** 协议，建议先测试连接。
- **翻译风格**　有台本时可选「还原」或「润色」。「还原」尽量保留原句结构、重复与符号，「润色」结合上下文调整措辞与语气。两种模式都沿用日语字幕的时间轴。
- **复现排版对照**　在 `config.json` 中设 `"postprocess": "off"`，保持[默认分句参数](config.default.json)，将 `layout` 分别设为 `original` 和 `v14`。用同一个 BAT 入口处理两份放在不同目录的相同音频，分别比较输出的 VTT。程序会跳过已有的有效字幕。

</details>

<details>
<summary>台本导入、PDF/OCR 与实验性补音</summary>

- **纯文本台本**　BAT 自动发现同目录同名 `.script.txt`、`.台本.txt` 或 `.txt`。
- **PDF 文字修复**　「设置 → 台文转录」中的「智能修复 PDF 文字编码」默认开启。程序先用所选解析库（默认 PyMuPDF，也可选 pypdf 或 pdfplumber）提取文字，再结合字体映射、字形替换（GSUB）、局部推算、版式和本机跨 PDF 字体库修复乱码。部分假名可在转录时借助语音识别结果消歧。遇到 `�` 请对照原页检查。关闭开关可沿用原提取流程。
- **扫描页与局部 OCR**　OCR 默认关闭。可在同一设置页下载并选用 **NDLOCR-Lite** 或 **Manga OCR**。智能修复可按需调用所选模型辨认局部疑字，扫描页和整页无法恢复的页面走整页 OCR。识别在本机完成。保存设置后请重新导入或重新选择 PDF，已有台本快照保持不变。
- **实验性补音**　需要同角色的其他音轨作为参考，在仍有空位的片段比对声音特征尝试补入短音和符号，效果受演员、录音条件和演出方式影响，默认关闭。

</details>

## 效果评估

### 短字幕与提前显示

选取三部未参与调参的作品，每部一轨，共 34 分 12 秒。关闭台本处理，对同一份日语识别结果分别应用 `original` 和 `v14`。逐轨去除排版空白后，两种输出的文字和顺序完全一致。

| 三轨合计（34 分 12 秒） | 基础分句 `original` | 默认 `v14` |
|---|---:|---:|
| 字幕条数 | 587 | 440 |
| 单条显示时长中位数 | 1.32 秒 | **3.08 秒** |
| 不足 1 秒 | 217 条（37.0%） | **0 条** |
| 不足 1.5 秒 | 350 条（59.6%） | **22 条（5.0%）** |
| 2～4 秒 | 149 条（25.4%） | **243 条（55.2%）** |
| 1～300 毫秒的短空屏 | 38 次 | **0 次** |

单条显示时长中位数增加了 **1.76 秒**，显示 2～4 秒的字幕占比从 25.4% 升至 55.2%。

合句保留了每组第一条字幕的起点。与基础分句相比，587 个原始片段中有 **135 个（23.0%）** 提前至少 1 秒显示，最大提前 **3.44 秒**。

例如，音轨 B 中的两条字幕分别显示在 8.00–8.76 秒和 9.60–9.96 秒，每条都不足 1 秒。`v14` 将它们合并为一条，在 8.00–10.96 秒连续显示 **2.96 秒**。第二句随第一句一起出现，显示起点从 9.60 秒移到 8.00 秒，提前了 **1.60 秒**。

<details>
<summary>逐轨统计与计算口径</summary>

| 匿名音轨 | `original` 条数 | `v14` 条数 | 不足 1 秒的条数变化 |
|---|---:|---:|---:|
| A | 138 | 108 | 40 → 0 |
| B | 274 | 201 | 118 → 0 |
| C | 175 | 131 | 59 → 0 |

中位数按三轨合并后的全部条目计算，各列占比以该列的字幕总数为分母。「不足 1.5 秒」包含「不足 1 秒」。短空屏只统计同轨相邻字幕之间的正间隔。

</details>

### 台本正文完整性

在一条带台本的音轨上，216 条基础字幕里有 **204 条**用于锚点定位。程序在 32 个间隔内放入台本文字，其中 29 段按波形声强筛选发声位置，3 段因候选声段不足改按能量分组，最终导出 **270 条字幕**，未新增台本外短音。

去除标题、空白与读音注释后，导出字幕按顺序拼回的 **3,188 个字符**与台本正文逐字一致。

### 字幕边界与原始波形的偏差

在一条 6 分 30.59 秒的音轨上，按对白匹配 Haas 基础分句与 [ChickenRice](https://github.com/TransWithAI/Faster-Whisper-TransWithAI-ChickenRice) 转录后经翻译 Skill 处理的成品字幕，得到 33 组区间。取音轨开头和结尾清晰的 12 个起点、12 个终点，以原始 WAV 的 10 毫秒能量窗和 −50 dBFS 阈值估计发声边界。

| 指标 | Haas 基础分句 | ChickenRice + 翻译 Skill 成品 |
|---|---:|---:|
| 起点绝对偏差中位数 | **70 毫秒** | 280 毫秒 |
| 终点绝对偏差中位数 | **100 毫秒** | 435 毫秒 |
| 全轨字幕条数 | 99 | 36 |
| 平均单条显示时长 | 1.41 秒 | 5.85 秒 |
| 全轨累计显示时长 | 139.72 秒 | 210.44 秒 |

在抽查的清晰边界上，Haas 基础分句的起点和终点绝对偏差中位数分别小 **210 毫秒**和 **335 毫秒**。从全轨看，ChickenRice 成品将对白分成更少的字幕，每条平均多显示 4.44 秒。合句与延长显示都会改变字幕边界。这次对照使用的是经翻译处理的 Whisper 字幕，原始记录未注明 Whisper 权重版本。

### 与强制对齐字幕的起点一致性

在 24 分 18 秒音轨上，将 Haas 日语字幕（455 条）与 [FA-ASMR](https://github.com/zxz1994/FA-ASMR) 强制对齐中文字幕（244 条）按对白含义匹配，得到 **179 组**可比较起点。

| 起点绝对时间差 | 实测结果 |
|---|---:|
| 中位数 | 约 50 毫秒 |
| 第 90 百分位 | 160 毫秒 |
| 第 95 百分位 | 280 毫秒 |
| 相差不超过 200 毫秒 | **166 / 179（92.7%）** |

FA-ASMR 根据已有文字寻找发声位置。这份字幕的 243 处相邻条目全部首尾相接，结束时间包含停顿，因此只比较两份字幕的起点。统计时排除了纯音效、缺失台词和无法明确对应的发声。

## 数据与存储

音频解码、语音识别、本地 OCR 与台本对齐全部在本机完成，原始音频不会随翻译请求外传。使用远程翻译服务时，桌面端会发送翻译规则、章节标题、字幕正文、前轮译文及必要摘要，其中可能包含取自文件名或台本的文字。需要离线翻译时请接入本地推理接口并提前准备好识别权重。

桌面端将配置、任务与缓存保存在 `%LOCALAPPDATA%\Haas-ASMR`，API 密钥通过 Windows DPAPI 加密。导出的字幕、任务记录与 BAT 的 `logs` 目录可能包含明文文本或本机路径，对外分享前请先检查。

## 开发与致谢

README 横标沿用[应用图标](ui/src/Haas-wave.svg)，字标使用 [Manrope](https://github.com/google/fonts/tree/main/ofl/manrope)（SIL OFL 1.1）。

- 识别引擎来自 [Haas-ASR](https://github.com/third-intelligence/Haas-ASR)，使用 [Haas-ja-v1.5-GGUF](https://huggingface.co/third-intelligence/Haas-ja-v1.5-GGUF) 权重，原生事件导出补丁见 [events.diff](patches/events.diff)。
- 桌面端基于 .NET、WebView2、React 与 [Liquid Glass](https://github.com/bilalgursen/liquid-glass) 开发，构建脚本见 [build-desktop.ps1](scripts/build-desktop.ps1)。
- [FA-ASMR](https://github.com/zxz1994/FA-ASMR) 与 [Faster-Whisper-TransWithAI-ChickenRice](https://github.com/TransWithAI/Faster-Whisper-TransWithAI-ChickenRice) 仅用于上述实验对照，运行本应用无需安装这两个工具。
- 更多命令行参数、台本匹配规则与源码重建步骤见 [使用说明](使用说明.md)。第三方组件的版本、来源与许可证见 [来源清单](licenses/sources.txt) 和 [licenses](licenses/)。
