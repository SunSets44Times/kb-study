# `kb-study` 模板与多源标杆参考池

## 1. `queries.json` 模板

```json
{
  "platform": "bilibili",
  "tracks": {
    "T1_core_theory": [
      "Godot 4 场景架构 组合模式 状态机 教程",
      "关卡设计 白盒 视线引导 空间叙事 拆解"
    ],
    "T2_rendering_shader": [
      "Godot 4 Forward Plus 灯光 雾效 Shader 教程",
      "风格化 渲染 草地 水体 着色器 原理"
    ],
    "T3_antipatterns": [
      "独立游戏 关卡设计 避坑 常见问题 复盘"
    ]
  }
}
```

> 也支持混合平台数组格式：`[{"track": "T1", "platform": "youtube", "query": "..."}]`。

## 2. `manifest.json` 模板

```json
[
  {
    "code": "B01",
    "track": "T1_core_theory",
    "id": "BV1xxxxxxxxx",
    "title": "视频标题",
    "channel": "UP主名",
    "url": "https://www.bilibili.com/video/BV1xxxxxxxxx",
    "duration": "15:20",
    "views": 125000
  }
]
```

### `manifest_web.json` 模板（网页长文 / Postmortem）
```json
[
  {
    "code": "W01",
    "track": "T2_rendering_shader",
    "title": "文章标题",
    "url": "https://example.com/godot-shader-postmortem"
  }
]
```

## 3. 分卷拉片卡片模板（`vol0X_<主题>.md`）

### 游戏开发 / 技术实现向
```markdown
## B01｜<标题>（`<BV/YT_ID>`）
- **原视频**：<URL>（时长 / 播放 / 适用版本如 `Godot 4.x`）｜ **接触表**：`frames/B01_contact.jpg`（补抽：`frames/B01_key_*.jpg`）
- **核心命题**：一句话总结核心方法或结论。
- **画面实证**：点出具体格号 `T1–T9/T12` 或补抽高清帧里看到的节点树、参数面板、Shader 连线或对比画面。
- **项目活心法**：
  1. **<可执行原则1>**（[原片 @04:12](<URL>?t=252)）：具体落到当前引擎/项目怎么改。
  2. **<可执行原则2>**（[原片 @08:45](<URL>?t=525)）：...
  3. **<可执行原则3>**：...
- **反面警示 / 版本避坑**：最常见误用、性能陷阱或旧版本废弃写法。
- **最炸代表帧**：**格X**（[跳转 @MM:SS](<URL>?t=<sec>)）——一句话说明为什么值得复看。
```

### 美术 / 镜头 / 演出向
在「画面实证」重点记录明度结构、色相冷暖、景别节奏与前景/中景/远景分层；其余字段保持一致。

## 4. 通用起始频道参考池（动态增删，非固定名单）

> **使用规则**：下表仅作为起步种子。**每次启动任务时必须按当前目标「增删调整」**：
> 1. **剔除无关项**：只保留与本次轨道强相关的频道，避免检索噪音。
> 2. **补齐跨学科/现实原型源**：游戏开发不仅看引擎教程——例如做建筑/园林补**真实建筑与景观施工科普**，做布料/道具补**材质工艺与建模拓扑**，做生态/氛围补**自然纪录片与声音设计**，做 UI/建造补**具体标杆作品开发者日志与演讲**。
> 3. **补充网页长文**：若某核心干货更集中在图文/演讲稿（如 80 Level、Game Developer Postmortem、开发者博客），同步建立 `manifest_web.json` 互补。
> 4. **沉淀回写**：某赛道实测发现特别高信噪比的新频道后，可按需追加到本表供后续项目复用。

| 方向 | YouTube 原版标杆频道 | B站补充方向 |
| :--- | :--- | :--- |
| **系统与关卡设计** | Game Maker's Toolkit (GMTK)、Masahiro Sakurai on Creating Games、GDC、Design Doc、Adam Millard | 独立游戏复盘、关卡白盒拆解、GDC 熟肉精译 |
| **Godot / 引擎架构** | GDQuest、Brackeys、Godotneers、Bitlytic、StayAtHomeDev | Godot 4 中文架构实战、GDScript 2.0 工程重构 |
| **Shader / 渲染 / 美术技术** | Acerola、Freya Holmér、Ben Cloward、Stylized Station、SimonDev | TA 渲染原理、风格化植被/水体/后处理拆解 |
| **打击感 / 演出 / 动画** | New Frame Plus、Video Game Animation Study、Mix and Jam | 动作游戏帧数/顿帧/镜头震动与受击反馈拉片 |
| **电影构图 / 叙事分镜** | Every Frame a Painting、StudioBinder、Nerdwriter1、Marco Bucci、FZD School | 东方美学（宋画/敦煌/国风）、视听语言中文系统课 |
| **治愈系建造 / 景观与环境细节（按需启用）** | 标杆开发者日志（如 Tiny Glade / Townscaper / Botany Manor / A Short Hike）、欧式/日式庭院景观设计频道 | 园林景观施工/铺装科普、风格化道具与布料/陶瓷材质、独立治愈游戏复盘 |
