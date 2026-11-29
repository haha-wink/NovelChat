# 工作模式：子任务工作流（逐环节人工审核）

> 代码：`backend/app/services/workflow/`（stages / executor / manager）+
> `backend/app/api/v1/endpoints/workflow.py` + 前端 `frontend/src/components/WorkflowPanel.vue`

## 1. 为什么需要它

原来的工作模式是「管理员 ReAct 一次跑完」：管理员规划 → 派角色 → 自己汇总 → 直接出片。
问题：

- 用户没法在中间插手：方案、角色、分镜、时间轴全由管理员一次性定，错了只能推翻重来；
- 大任务没有阶段概念：MV 这种「编排 → 设计 → 分镜 → 时间轴 → 成片」的活被压成一次调用；
- 群聊图没有 checkpointer（`group.py` 里 `astream` 只传 `recursion_limit`），**不可能在同一轮 SSE 里暂停等人**。

所以改成：**拆成子任务，逐环节跑，逐环节审核；审核状态落库，跨请求进行。**

## 2. 状态机

每个环节（stage）：

```
pending ──开始──▶ running ──完成──▶ awaiting_review
                                      ├─ approve（最后环节则整条流程 done）
                                      └─ reject（带修改意见重跑）
任意环节可 jump 回去：目标环节重跑，其后环节全部重置为 pending
```

整条流程（`work_flows.status`）：`running | awaiting_review | done | cancelled | failed`。

环节（MV 类，`services/workflow/stages.py`）：

| key | 标题 | 产物（结构化 JSON） |
|---|---|---|
| `outline` | 整体编排 | 世界观 / 背景锁定 / 角色定位 / 母题 / 情绪线 / 首尾呼应 / 做不到的点 |
| `design` | 场景·角色·风格设计 | set 列表、角色造型与道具、风格与调色板 |
| `storyboard` | 分镜预设 | 逐句行：临时时间区块 / set / 出镜角色 / 站位 / 事件 / 镜头 / 转场 / 特效 |
| `sync` | 歌词节拍串联 | BPM/拍数 → 时间轴 + 逐句特效锚点（如「经理」变锦鲤、锦鲤跃出化星） |
| `assembly` | 汇总拼接 | 调 rendering engine 出片（去掉临时时间区块），任务栏可看试片/进度 |

设计/分镜环节会先派角色 Agent 出草案（复用管理员同一套 `_role_reply`），
再由管理员 LLM 统筹成 JSON；模型不可用时用确定性兜底（`executor._fallback`），流程不中断。

## 2.1 动态环节数：默认 5 个，首轮反馈可调整

环节表不是写死的 5 个：

* 新建时默认 **5 个**：整体编排 + 场景·角色·风格设计 / 分镜预设 / 歌词节拍串联 + 汇总拼接；
* 「整体编排」环节会读用户需求里的流程反馈，产出可选 `stages` 建议；有建议时会自动换成
  用户要的环节表（仍固定首尾两道：整体编排、汇总拼接）；
* 用户在首环节审核时可以直接在面板里 **增删/改名中间环节**（1~8 个），通过时随
  `POST /review {stages:[{title,goal}]}` 提交；也可以直接在聊天里说
  「分成 4 步：角色设计→特效设计→分镜→成片」，管理员按这句话调整环节表，不重跑首环节；
* 自定义环节没有专用提示词：执行器按环节标题/目标走通用执行，并在标题命中
  「分镜/时间轴/角色场景设计」时要求模型输出 `rows` / `timeline` / `cast` 这些字段，
  汇总环节按产物内容识别（不再依赖固定 key）；只有时间轴没有分镜时，会按时间轴自动切分镜。

## 3. 跨请求怎么跑

- 用户在工作模式发一条「MV/成片」需求（`manager.looks_like_mv` 命中）：
  - `group_graph.prepare_node` 检测到没有活动工作流 → `manager.start()`：建流 + **当场跑第一个环节**；
  - 把当前环节摘要 + 审核方式作为管理员消息推给用户（SSE `admin_done`），并推 `workflow` 事件；
  - 本轮直接收尾（这一轮不再跑普通管理员 ReAct）。
- 后续环节由审核 API 触发：
  - `POST /api/workflow/{id}/review {decision, note, jump_to, stage_key}`；
  - `approve` → 下一环节在后台线程跑，跑完置 `awaiting_review`（前端轮询可见）；
  - `reject` / `jump_to` → 目标环节带意见重跑，后面的环节重置。
- 聊天里也能审核（用户懒得点按钮时）：`通过` / `驳回：改哪里` / `跳回分镜`；
  等审核时用户说的任何一句非指令的话，都会被当成当前环节的修改意见。
- **同一条需求重放**（断线重连）会被识别并直接收尾，不会重复跑环节/重复发汇总。

前端 `WorkflowPanel` 每 5 秒轮询 `GET /api/workflow/current?conversation_id=&full=1`，
显示环节进度、当前环节产物、通过/驳回/跳回按钮；成片环节显示任务 id（去任务栏看试片）。

## 4. 与动画技能的衔接（spec）

汇总环节把已通过环节转成渲染 spec（`executor.build_spec`），交给
`engine.create_job(..., spec=...)`：

```json
{
  "world": "小镇车站",
  "background_lock": {"set": "车站", "invariant": ["站台", "铁轨"], "palette": "冷蓝灰"},
  "motif": "发间小花",
  "cast_names": ["林晚", "沈砚"],
  "design_cast": [{"name": "林晚", "look": {...}}],
  "style": "watercolor",
  "storyboard": {"rows": [
    {"t0": 0, "t1": 3.1, "lyric": "…", "set": "车站",
     "cast": ["林晚", "沈砚"], "blocking": "左右错开", "event": "…",
     "camera": "…", "transition": "…", "fx": "flash"}
  ]},
  "sync": {"bpm": 154, "beats_per_line": 8, "duration": 24.0,
           "timeline": [{"t0": 0, "t1": 3.1, "lyric": "…", "beats": 8,
                         "fx": [{"beat": 4, "kind": "tv_swap"}]}]}
}
```

引擎侧（`engine._board_from_spec`）直接采用工作流分镜，不再让 LLM 现写；
`scene_author` 拿到 spec 后按「背景锁定 + 同镜多角色 + 逐句 fx」写场景代码：

- `castByName/castByKey` 取角色卡，同一镜 `castFigure` 可调用多次（多主角同框）；
- 每镜先按 `background_lock` 画同一个世界，只换机位/调度/前景；
- 分镜 row 的 `cast` 人数会在校验里逐镜核对（少画一个角色会被打回重写）。

## 4.1 素材与两个新技能

- **上传素材进工作流**：`work_flows.assets` 保存本轮上传的 `{kind: lyrics|audio, path, name}`；
  群聊里 📎 上传后起工作流会一并带上。汇总环节把 `lyrics_file` / `audio` 交给渲染器，
  有 LRC 时按真实时间轴覆盖分镜的临时时间区块（逐句对齐），渲染完自动混音。
- **`character_design` 技能**（`skills/work/character_design/`）：从群成员里选**真名**，
  给出 Clawd 配色、道具（发间小花只给主角/长刀/领带）、母题载体；工作流的「设计」环节
  会把它和 LLM 草案合并，保证角色名不会停在「男主/女主」。
- **`fx_scene` 技能**（`skills/work/fx_scene/`）：识别逐句特效并挂到具体歌词行：
  `tv_swap`（唱到「经理」第 4 拍变锦鲤 + 字幕划改）、`koi_leap`、`star`、`flash`、
  `wipe`、`petals`、`echo`（首尾呼应）；工作流的「歌词节拍串联」环节自动合并进时间轴。

## 5. 扩展

- 新任务类型：在 `stages.py` 加一套 stage 定义 + `executor._SCHEMAS` 加产物结构 +
  `executor.run_stage` 分支；`manager` 不用改。
- 新环节的渲染产物：在 `build_spec` 里合并进 spec，引擎侧按需读取。
- 审核面板：`WorkflowPanel.vue` 只依赖 `GET /workflow/current` 的公共视图，加字段即可。

## 4.2 环节预览图：只给「该产出图/视频/动画」的节点

不是每个环节都出预览图——只有视觉产出型节点才生成（避免纯文字环节也塞一张图）：

| 环节类型 | 判定关键词 | 预览形式 |
|---|---|---|
| 角色/场景/风格设计 | 角色、人设、角色卡、场景、风格、设计、配色、造型 | 角色卡 + 场景色板（设计稿） |
| 分镜 / 关键帧 / 画面 / 动画 / 渲染合成 | 分镜、关键帧、画面、动画、动效、特效、镜头、渲染、合成 | 分镜胶片条（时间/歌词/角色/事件） |
| 歌词 / 节拍 / 时间轴 / 整合 / 校验 / 交付 / 汇总 | 数据/流程类关键词 | **不生成**（文本摘要即可） |

判定在 `services/workflow/artifacts.py::wants_visual_preview`，预览是 SVG（后端直接生成，
不依赖 Pillow/浏览器），文件在 `backend/data/workflow/<flow_id>/`，面板里点缩略图看大图。

## 5.1 长片渲染：分段 clip 代替多进程帧渲染

长片（>240 帧）原来走 `_render_parallel`（4 个 render.mjs 进程同时写 `out/frames`），
在 Windows 上会卡死：多个 headless Chrome 抢 GPU，20 分钟一帧不出，最后被 1200s 超时打死。
现在改成 `_render_segmented`：每段最多 180 帧（12fps=15s），逐段用 `render.mjs --clip`
单进程渲染到 `out/segments/`，最后 ffmpeg concat 成 `out/video.mp4`，配乐再由 `_mux_audio`
统一混一次。24.8s 成片实测约 4 分钟渲完（含 2 段），视频 h264 1280×720 12fps + AAC 44.1k。

## 6. 已知限制（下一轮）

- 环节里的角色名还是「男主/女主」这类描述，尚未强制从书架角色里选真名；
- 环节执行是同步 LLM（10–40s/环），没有并行/排队；
- 分镜「临时时间区块」在 sync 环节被真实时间轴覆盖，但两者行数不一致时会截断对齐；
- **上传的 LRC 与需求描述不一致时**：字幕按真实歌词走，需求里点名的字（如「经理」）可能
  不在 LRC 里，逐句特效锚点会退化成「按行 fx 描述」，而不是命中具体字；
- 多主角同框目前靠分镜 cast 与逐镜校验保证「画了几个人」，但站位/朝向的美术效果还不稳，
  3/8 镜头仍会退回保底镜头（`author.used_fallback` 可查）；
- 工作流中途改任务类型（比如从 MV 改成文档）需要取消重建，不支持热切换。