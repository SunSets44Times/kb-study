---
name: kb-study
description: >-
  跨项目通用多源深度调研、专题/美学补课与本地知识库沉淀 SOP（不限于 B站/YouTube 视频拉片，综合联动网页技术长文/开发日志/Postmortem、GitHub 开源标杆、Reddit/X/小红书/V2EX 社区讨论与官方文档多源实证）。只要用户提出「深度调研」「系统调研」「补课 / 美学补课 / 专题补课」「学一下色彩/构图/光照/Shader/美术/设计/架构/玩法」「调研某方向业界标杆并沉淀知识库」「抓教程/长文丰富知识库」「按那套调研/拉片工作流」时，默认自动触发（无需用户显式点名本技能；仅 1-2 分钟轻量快查留给纯文字 search_web）。完整闭环：环境体检 -> 标杆与多源分轨(用户拍板) -> 礼貌检索初筛 -> 多源抓取(视频原生CC/远程直seek抽帧/无字幕ASR兜底/高清补抽 + defuddle 网页长文 + github/agent-reach 社区与源码) -> 只读子代理真看真读 -> 四层知识库归档。
---

# 多源深度调研与本地知识库沉淀 SOP（`kb-study`）

> 本技能**跨引擎、跨项目通用**（Godot / Unity / Web / ComfyUI / 美术 / 色彩构图 / 关卡 / Shader / 架构 / 叙事），按课题灵活组合**视频教程拉片 + 网页技术长文/Postmortem + 开源仓库 + 社区讨论 + 官方文档**，配合随附 CLI [scripts/video_study_pipeline.py](scripts/video_study_pipeline.py)、`agent-reach`、`defuddle`、`github` 技能与 [references/templates.md](references/templates.md) 执行。

## 依赖与前置体检

- **依赖技能**：`agent-reach`（B站 / YouTube / Reddit 礼貌只读检索、简介、B站原生 CC 与网页兜底）；可选联动 `defuddle`（网页技术长文干净抽 Markdown）与 `github`（开源标杆仓库源码查证）。
- **随附脚本**：`scripts/video_study_pipeline.py`（也可放到全局工具目录如 `~/.gemini/tools/video_study_pipeline.py`）。
- **开工前必跑体检**（2 秒确认 `yt-dlp`、`ffmpeg`、`agent-reach`、Firefox Cookie 与 CUDA `faster_whisper` 状态）：
  ```bash
  python3 scripts/video_study_pipeline.py doctor
  ```

## 三层智能体分工协议（强约束：省高阶额度 + 防脑补 + 防上下文爆炸）

| 角色 | 推荐模型与子代理类型（跨平台通用） | 核心职责（只做什么） | 严禁事项（绝不做什么） | 换新/分批上限 |
| :--- | :--- | :--- | :--- | :--- |
| **1. 主控（导演 & 总编）** | 当前主会话模型（日常建议中档推理，避免全程高档高耗） | ① 盘点旧库与拆解 4–7 条轨道；② 列标杆清单给用户拍板；③ 审核 `candidates.json` 拍板最终 `manifest.json`；④ 仅读分卷纯文本 `vol*.md` 做 L2 概念增量编译、冲突 Lint 与 L3 规范合入 | **严禁亲手读任何接触表/代表帧图片**；严禁亲自跑全量下载/转写或贴大段原始逐字稿进主上下文 | 超过 ~20 轮或切换大方向时建议压缩上下文（如 `/compact`）或开新会话 |
| **2. 执行器（抓捕 & 运维工程师）** | 轻量通用执行子代理（支持 Shell；无子代理环境可由主控按批执行）<br>*例：Antigravity `self` + `Gemini Helium (Medium)`* | ① 跑 `doctor` 体检；② 跑 `discover` / `fetch-bili` / `fetch-yt` / `asr` / `grab-frames` / `index`；③ 处理缺漏重试、清理临时文件；④ 只回传精简纯文本状态表（成功数/缺漏项/耗时/文件路径） | **严禁读图**；严禁自己编造拉片笔记；严禁把整份 JSON/日志原文贴回给主控 | 每个大阶段结束或累计 `~20` 轮即另起新执行器接力 |
| **3. 拉片阅读器（视觉+文本双核盲审员）** | 只读 + **强视觉多模态**子代理（无多模态能力时仅做逐字稿/网页文本研读）<br>*例：Antigravity `research` + `Gemini Helium (High)`* | ① 逐部真看 `frames/<code>_contact.jpg`（必要时加看 `*_hero.jpg` / 补抽高清帧）；② 逐部真读 `subtitles/<code>.txt`；③ 发现节点图/参数看不清时，在回执里列出精确时间戳申请 `grab-frames` 补抽；④ 输出结构化卷宗草稿（纯文本返回，由主控或执行器落盘 `vol0X_*.md`） | **严禁仅凭标题/简介脑补画面**；严禁跨卷混读导致上下文超载；不传入主控的预设结论以防确认偏误 | **按卷并行派发**，每个只读子代理单批严格控制在 **6–10 部**（每部 1 张接触表 + 1 份逐字稿），读完即弃，不跨批复用 |

### 派发拉片阅读器的标准输入契约
主控派发只读拉片子代理时，**只传以下 4 项**：
1. 本卷 6–10 部视频的 `frames/<code>_contact.jpg` 与 `subtitles/<code>.txt` 绝对路径清单；
2. 当前项目的一句话背景与引擎版本（如「Godot 4.7 Forward+ 3D 动作游戏」）；
3. [references/templates.md](references/templates.md) 的卡片字段要求（要求每条活心法必须带可点击时间戳深链 + 画面实证格号）；
4. 明确指令：「若某帧 UI/节点树/代码过小看不清，单独列出 `NEED_GRAB: <code> @MM:SS` 申请高清补抽，绝不猜测画面内容」。

## 标准六步工作流

### 1. 盘点去重 + 标杆分轨（Research-First 门禁）
- 扫描项目 `docs/knowledge/`（或 `kb/ref/`），导出已有视频 ID 到 `skip_ids.json` 避免重复。
- **两层分流规则**：跨媒介通用美学（构图/配色/光影/镜头语言）优先查/追加至共享美学母库（`search --preset aesthetics`），不与具体游戏项目重复建库；引擎实现/玩法机制/Shader/关卡系统等项目专属调研才落盘至目标项目的 `docs/knowledge/archives/` 与 `concepts/`。
- 参考 [references/templates.md](references/templates.md) 拆出 **4–7 条互补轨道**（原理 / 实战拆解 / 标杆作品 / 项目痛点 / 反面教材）。
- **按当前目标动态增删信息源（默认频道池仅作起点，禁止照搬固定名单）**：
  - **删**：剔除与本次目标无关的默认频道/方向（如做公园硬景与道具时，剔除战斗打击感、电影剪辑等无关频道）。
  - **增**：按目标补齐**① 现实世界/跨学科权威源**（如园林建筑、工业设计、织物工艺、声学设计等），**② 细分赛道标杆作品与开发者日志**，以及**③ 图文长文补充（`manifest_web.json`，如 80 Level / Postmortem / 官方博客）**。
  - **留档**：输出候选清单时用 2–3 行显式说明本次「新增了哪些源、剔除了哪些默认源及原因」。
- **先列拟定轨道、增删后的信息源与标杆频道清单给用户确认**，再开抓（若用户明确要求全程自主闭环推进，例如 `/goal` 模式，则快速输出清单后直接开抓）。

### 2. 礼貌检索与自动初筛
按模板编写 `queries.json`，用时长与播放量过滤剔除 `<3 分钟` 标题党、`>60 分钟` 直播录屏与低质水视频；同项目二次补抓传 `--append-from <旧archive>` 自动跳过历史 ID：
```bash
python3 scripts/video_study_pipeline.py discover --queries queries.json --out candidates.json --platform bilibili --limit 10 --sleep 10 --min-duration 180 --max-duration 3600 --min-views 5000 --sort-by views --append-from "<旧archive>"
```
主控从 `candidates.json` 筛选高信噪比条目生成 `manifest_bili.json`、`manifest_yt.json`（以及可选的 `manifest_web.json` 技术长文/Postmortem 列表）。

### 3. 批量抓取（帧接触表 + 字幕/音频兜底）
> **并行与限流分工**：不限制执行器数量——**B站 / YouTube / 网页长文互不冲突，可同时起多个轻量执行器跨平台并行抓取**；但**同一平台内**必须保持礼貌低并发（禁止多开执行器同抓一个平台触发 429）。
> **UI/节点图/代码类游戏教程**建议传 `--tile-width 640` 提高接触表可读性（电影画面默认 `480` 即可）。

- **B站**（优先抓原生 CC 字幕，无 CC 时自动抽音频供 ASR；长片 >20 分钟 4×3 12 帧，短片 3×3 9 帧）：
  ```bash
  python3 scripts/video_study_pipeline.py fetch-bili --manifest manifest_bili.json --archive-dir "<archive>" --workers 3 --tile-width 640
  ```
- **YouTube**（串行 `yt-dlp` + 4–7s 随机抖动 + 单轨 `en` 字幕含 `en-US/en-orig` 兜底 + **零额外请求提取官方 Chapters 驱动抽帧并写入逐字稿目录** + 后台双线程 720p 远程直 seek + 无字幕自动下音频兜底 + 连续 2 次 429 自动熔断）：
  ```bash
  python3 scripts/video_study_pipeline.py fetch-yt --manifest manifest_yt.json --archive-dir "<archive>" --sub-lang en --cookies-from-browser firefox --tile-width 640
  ```
- **网页长文 / Postmortem 补充（可选）**（优先 `defuddle`，无则自动回退 `agent-reach web read`，落盘 `web_sources/W01.md`）：
  ```bash
  python3 scripts/video_study_pipeline.py fetch-web --manifest manifest_web.json --archive-dir "<archive>"
  ```
- **本地 Whisper ASR 收口**（统一转写 B站无 CC 与 YouTube 无字幕音频；**务必传 `--initial-prompt` 项目术语表**防止中英混读听歪；如有独立 CUDA Python 环境可设 `KB_STUDY_ASR_PYTHON` 或直接用对应解释器运行）：
  ```bash
  python3 scripts/video_study_pipeline.py asr --manifest manifest_all.json --archive-dir "<archive>" --model base --initial-prompt "Godot 4, GDScript, Forward Plus, TileMapLayer, Shader, NavMesh, StateMachine"
  ```

### 4. 分卷拉片阅读 + 关键帧高清补抽
- **按卷并行派发** 只读子代理（`research` / 强视觉多模态模型），每卷 1 个独立子代理（严格 **6–10 部**，读完即弃、不跨卷复用），按 [references/templates.md](references/templates.md) 卡片格式输出卷宗草稿并落盘 `vol0X_<主题>.md`。
- 若逐字稿提及关键节点图、Shader 公式或参数面板但接触表太小看不清，立即让执行器按时间戳补抽 1080p 单帧：
  ```bash
  python3 scripts/video_study_pipeline.py grab-frames --url "<video_url>" --timestamps "04:12,08:45" --out-dir "<archive>/frames" --prefix "B01_key"
  ```

### 5. 完整性核验、自动建索引与本地反查（必做验收）
```bash
python3 scripts/video_study_pipeline.py index --archive-dir "<archive>" --write-readme --title "<项目主题>"
# 后续开发随时秒查历史拉片与逐字稿（自动输出可点击时间戳深链）：
python3 scripts/video_study_pipeline.py search --archive-dir "<archive>" --query "180 轴线" --limit 10
```
- **验收与终结报告模板**：收尾前必跑 `index --write-readme` + 至少 1 次 `search` 自检，并固定回传精简总结：**每轨实抓部数（含缺漏/熔断说明）｜各概念页最可直接落地的 Top 3 配方/原则｜破框灵感池｜待用户拍板的规范修订项**。

### 6. 四层 Agent-Native 知识库增量编译与 `godot-master` 无缝衔接
本知识库**纯面向 Agent 检索与消费**（不依赖 Obsidian，不写给人看的冗余排版），直接兼容 `godot-master` 既有的 `docs/knowledge/` 5 大核心台账：

```text
<project>/docs/knowledge/
├── PROJECT_MAP.md / architecture-decisions.md / api-notes.md / bug-patterns.md / performance-baseline.md  # godot-master 原有工程台账（严禁破坏）
├── concepts/                     # L2 外部调研概念页（按主题增量编译，默认标 [待验证]）
├── decisions/breakout_ideas.md   # L3 破框灵感池（与现有规范冲突但高价值的思路）
└── archives/                     # L1 全量原始档案（永不常驻上下文，仅靠 search 点读）
    └── study_<主题>_<YYYY_MM_DD>/
        ├── README_INDEX.md
        ├── vol01_*.md
        ├── frames/
        ├── subtitles/
        └── web_sources/
```

1. **L1 全量原始档案**：落盘至 `archives/study_<主题>_<YYYY_MM_DD>/`。**按需用 `search` 点读，禁止批量塞进常驻规则。**
2. **L2 主题概念页增量编译**：去重提纯并**增量合入**到 `concepts/<主题>.md` 对应章节；**检索时跨引擎/跨学科通吃（不限死当前引擎），但落入概念页时统一转译对齐当前项目技术栈**（如 `Godot 4.7.2 Forward+`）。每条结论必带**来源编码 + 可点击时间戳深链**（如 `[V12 @08:42](url&t=522s)`）、**引擎版本/年份标签**（如 `[Godot 4.4 / 2025]`）以及 `godot-master` 统一的 **`[待验证]`** 可信度标签；YouTube 原版补强处标 `[YT原版补强]`。
3. **跨源冲突 & 过时版本 Lint**：新视频/长文与旧记录矛盾（或引擎大版本 API 废弃）时**禁止静默覆盖**，显式写成「版本演进 / 流派取舍」对比块；破框思路收入 `decisions/breakout_ideas.md` 交用户拍板。
4. **晋升进 `godot-master` 工程台账（L3）**：外部教程结论在当前工程实际跑通验证后，才升级为 `[实测]` 并合入 `architecture-decisions.md` / `api-notes.md` / `STYLE_BIBLE.md`（通用跨项目 Godot 4.7 经验经用户确认后再合入 `godot-core/references/field-lessons-4-7.md`）。

## 关键避坑清单

- **默认只读沉淀（工程隔离）**：视频拉片补课阶段**严禁改动项目代码、场景或美术资源**（如 `godot/`、`src/` 等），只产出知识库文档与索引；待用户拍板后再另开开发任务落地。
- **YouTube 防 429**：严禁请求自动翻译轨道（`tlang=zh-Hans`）；只拉原始单轨字幕，保持 `yt-dlp` 串行 + 4–7s 抖动；连续 2 次 429/bot 验证立即熔断保存进度。
- **B站搜索限流**：两次 `agent-reach bilibili search` 间隔 `>=10s`。
- **PyAV 解码报错**：B站与无字幕 YT 音频转写统一经 `ffmpeg` 转 `16kHz s16` 单声道 WAV 再由 `numpy` 喂给 `faster_whisper`（脚本已内置），完成后自动删除临时 `.wav`。
