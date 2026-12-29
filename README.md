# kb-study

跨项目通用的**多源深度调研、专题/美学补课与 Agent-Native 本地知识库沉淀** Skill（附完整 CLI 流水线 `scripts/video_study_pipeline.py`）。

适用于支持 `SKILL.md` 的 AI Agent 环境（Antigravity / Claude Code / Cursor / Codex 等），将 **B站 + YouTube 视频拉片 + 网页技术长文 / Postmortem + 开源仓库 + 社区讨论** 整合成一套可防风控、防脑补、省 Token、可反查的闭环工作流。

## 核心特点

1. **三层智能体分工（省额度 + 防脑补 + 防上下文爆炸）**
   - **主控（导演 & 总编）**：分轨规划、审核清单、只读分卷纯文本做增量编译与冲突 Lint，**严禁亲手读图**。
   - **执行器（抓捕 & 运维）**：跑体检、批量抓取、补抽高清帧、转写、建索引，仅回传精简状态表。
   - **拉片阅读器（视觉 + 文本双核盲审）**：只读子代理按卷并行（每批严格 **6–10 部**），真看接触表 + 真读逐字稿，看不清的参数面板单独列 `NEED_GRAB` 申请 1080p 补抽。
2. **多源实证闭环**
   - B站原生 CC 字幕优先 + 轻量接触表（3×3 / 4×3）+ 无字幕音频兜底。
   - YouTube 串行 + 随机抖动（4–7s）+ 单轨字幕防 429 熔断 + **官方 Chapters 驱动抽帧** + 远程直 seek。
   - 网页长文 / Postmortem（优先 `defuddle`，兜底 `agent-reach web read`）落盘 `web_sources/`。
   - 每条结论强制附带**画面格号实证 + 可点击时间戳深链 + `[待验证]` / `[实测]` 可信度标签**。
3. **四层 Agent-Native 知识库结构**
   - `L1` 原始档案（`archives/study_<主题>_<日期>/`）：永不常驻上下文，按需用 `search` 秒搜。
   - `L2` 概念页（`concepts/<主题>.md`）：增量编译 + 跨源冲突与版本演进 Lint。
   - `L3` 破框灵感池（`decisions/breakout_ideas.md`）：单独收纳与现有规范冲突但高价值的思路。
   - `L4` 工程台账晋升：实际跑通验证后才升级为 `[实测]` 并合入项目规范。
4. **Windows / 本地 ASR 避坑内置**
   - `ffmpeg` 预转 `16kHz s16` 单声道 WAV 再由 `numpy` 直喂 `faster_whisper`，绕开 PyAV 解码报错。
   - 支持 `--initial-prompt` 传入项目术语表，避免中英混读听歪。

## 目录结构

```text
kb-study/
├── SKILL.md                          # Agent Skill 主指令与六步 SOP
├── references/
│   └── templates.md                  # queries/manifest/分卷卡片模板与起始频道池
└── scripts/
    └── video_study_pipeline.py       # 多源抓取、抽帧拼板、ASR、索引与秒搜 CLI
```

## 快速开始

### 安装 Skill

```bash
# 通过 skills CLI 安装（如环境支持）
npx skills add SunSets44Times/kb-study

# 或直接克隆到你的 Skills 目录
git clone https://github.com/SunSets44Times/kb-study.git
```

### 环境依赖

- Python 3.10+
- `ffmpeg` / `ffprobe`
- `yt-dlp`
- `Pillow`（生成接触表拼板）
- 可选：`agent-reach`（礼貌检索与 B站 CC）、`defuddle`（网页长文抽 Markdown）
- 可选：`faster_whisper` + `numpy` + `torch`（无字幕视频本地 ASR 转写）

### 环境变量（可选）

脚本默认优先从 `PATH` 查找工具；若工具位于非标准路径，或需要启用 `--preset aesthetics` 共享美学母库检索，可通过以下环境变量配置：

| 变量名 | 说明 |
| :--- | :--- |
| `KB_STUDY_FFMPEG` | 自定义 `ffmpeg` 可执行文件路径 |
| `KB_STUDY_YTDLP` | 自定义 `yt-dlp` 可执行文件路径 |
| `KB_STUDY_ASR_PYTHON` | 含 `faster_whisper` + `torch` 的 Python 解释器路径 |
| `KB_STUDY_AESTHETICS_FILES` | `--preset aesthetics` 扫描的核心文档路径列表（按系统路径分隔符 `:` / `;` 分隔） |
| `KB_STUDY_AESTHETICS_DIR` | `--preset aesthetics` 扫描的历史拉片档案目录路径 |

### 常用命令

```bash
# 1. 环境体检
python3 scripts/video_study_pipeline.py doctor

# 2. 按轨道礼貌检索候选视频（支持增量去重）
python3 scripts/video_study_pipeline.py discover \
  --queries queries.json --out candidates.json --platform bilibili --limit 10 --sleep 10

# 3. 批量抓取 B站 / YouTube / 网页长文
python3 scripts/video_study_pipeline.py fetch-bili --manifest manifest_bili.json --archive-dir ./archive --workers 3 --tile-width 640
python3 scripts/video_study_pipeline.py fetch-yt --manifest manifest_yt.json --archive-dir ./archive --sub-lang en --cookies-from-browser firefox --tile-width 640
python3 scripts/video_study_pipeline.py fetch-web --manifest manifest_web.json --archive-dir ./archive

# 4. 本地 Whisper ASR 转写（带术语表）
python3 scripts/video_study_pipeline.py asr --manifest manifest_all.json --archive-dir ./archive --model base --initial-prompt "Godot 4, GDScript, Shader"

# 5. 按精确时间戳补抽 1080p 关键帧
python3 scripts/video_study_pipeline.py grab-frames --url "<video_url>" --timestamps "04:12,08:45" --out-dir ./archive/frames --prefix B01_key

# 6. 生成索引与全文反查（带时间戳深链）
python3 scripts/video_study_pipeline.py index --archive-dir ./archive --write-readme --title "专题调研"
python3 scripts/video_study_pipeline.py search --archive-dir ./archive --query "Shader" --limit 10
```

## License

MIT License. See [LICENSE](LICENSE).
