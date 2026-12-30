# AI 小说助手能力闭环与创作工作流问题诊断及升级方案

状态：分切片实施中（切片 1a/1b 伏笔强实证双向往返、写手出站字节白名单闸门与冻结来源鉴权及工作舱日常三按钮已在 `ad629a5` 落地；切片 2 12 角色能力编译器与 wheel 打包资源、静态机械预检共享抽取、`continuity`/`pulse` 独立评审路由与硬伤否决、7 赛道母本并源与卡片可见性分级、`plight`/`units` 双向同步及三本账只读时序投影已落地；跨平台排他文件锁、12k 写手包优先级硬裁剪与别名感知内存 FTS5 混合召回已在写作工艺内化批次 `79f5ed1` 落地；其余待项如完整 64 位 SHA 定稿门禁、规则进化与同模型盲评、前端向导仍处候选待审阶段，未改动机械判据阈值与 PostgreSQL 表结构及连接配置）
基线：插件 4.0.0｜基线提交 `e13b64ed1f367b266ebb38d953b3093441763fc7`
适用范围：`agents/`、`skills/`、`workflow/registry/`、`scripts/ncclib/`、`eval/`、`src/ncc_shared/`、`src/ncc_data/`、`apps/management-web/`
授权边界：本文档同时承载结构路径的方案（spec）与分阶段计划（plan）。其中涉及创作标准、闸门、角色职责、审稿判据或数据库结构变更的事项，须配合 `sdlc-workflow` 及本仓评测门禁先完成隔离验证与独立评审，并经作者确认后才进入实现。

---

## 一、核心诊断与事实分层

当前 `ncc-workflow` 为 AI 小说助手沉淀了完整的创作方法资产（7 个创作技能、12 个创作角色、九条铁律、白金连载方法、三本账与评测工具），但这些能力主要停留在 CLI 与 Markdown 规范层；Web 创作台与后台执行器（`src/ncc_data/creation/`）仍运行着一套与 `agents/`、`skills/` 脱节的 4 段通用提示词管线，且在上下文隔离、伏笔双向同步、文件并发、门禁校验与效果评测上存在明确缺口。

为避免把设计假设混成已证实故障，以下将发现严格分为三类：

### A. 源码确认的缺陷（已定位精确代码路径）

1. **写手模型真实输入破坏铁律九，且评审端缺失核心契约与机械预检**：
   - [worker.py](../../../src/ncc_data/creation/worker.py) 的 `packet()` 调用 `service.entity` 拉取同范围 `source_ids` 与前 3 章正文时未按受限角色脱敏；`built["properties"]` 直接塞入原始 `definition.spec.get("properties", {})`（未剥离 `secret` 字段默认值）；`built["producer_guidance"]` 直接把 [studio_catalog.py](../../../src/ncc_data/domain/studio_catalog.py) 返回的 `playbook`（含 `poison_list`、`midgame_trap`、`pacing_3_10_30`）与 `cards`（含 `pitfalls`）一并 `json.dumps` 送入 `write` 调用（[gateway.py](../../../src/ncc_data/creation/gateway.py)）。
   - [queries.py](../../../src/ncc_data/application/knowledge/queries.py) 的 `redact_with_definitions` 即使被调用，也仅按 `kind` 阻断大纲/暗线、仅对章节/场景核验 `book_order <= cutoff_order`、仅剥离声明了 `secret: true` 的 `data` 属性；对实体 `name`、正文中的 `## 作者秘密` 区块以及 `伏笔`/`foreshadow` 的埋设章时序不做过滤（后者仅在 [studio.py](../../../src/ncc_data/api/routes/studio.py) `_overview` 中且只对 `role == "reader"` 生效）。
   - 全目录检索确认 `src/ncc_data/creation/` 对 `founding`、`style_anchor`、`poison_lines`、`contract_main`、`check_chapter`、`ai_findings` 零引用；[worker.py](../../../src/ncc_data/creation/worker.py) 构造 `judge` 包时仅传 `objective`、`content`、`sources` 文本、`rubric`、`scale`，丢失书魂契约、毒点红线、`beat_outline` 与确定性机械扫描结果。
2. **伏笔双向同步存在状态语义丢失、伪造默认章号与过早回填回收章**：
   - [workspace_sync.py](../../../src/ncc_data/application/knowledge/workspace_sync.py) 的 `_cli_status_from_studio` 在检查 `studio_status in {"推进中", "active"}` 之前先判断 `if existing_status in {"悬置", "推进中"}: return existing_status`，而新建分支又向其传入默认 `existing_status="悬置"`，导致 Studio 新建或显式标为 `active`/`推进中` 的伏笔也会落成 `"悬置"`；更关键的是，新建分支对未填 `planted_chapter` 的 Studio 伏笔直接补 `created_ch=1`，且在 `new_status == "已兑现"` 缺实际回收章时用计划 `expected_chapter` 兜底写入 `resolved_ch`，存在把未埋设条目伪装成第 1 章已埋、或在历史重跑时按计划章提前放出真相的泄漏风险；反向 `_studio_status_from_cli` 则把非终态且无 `progress` 的 CLI 条目一律压成 `"已埋设"`，抹掉了 [studio_catalog.py](../../../src/ncc_data/domain/studio_catalog.py) `foreshadow_lifecycle` 明确区分的待埋设、未来埋设与已埋设语义。
   - **对 CLI 各消费者受 `OPEN_STATES`（[storage.json](../../../workflow/registry/storage.json) 仅为 `["开放", "推进中"]`）影响的逐项核实**：
     - **受影响**：逾期判定 `promise_overdue`（[ledgers.py](../../../scripts/ncclib/narrative/ledgers.py)）、承诺汇总 `promise_summary` 与 `views.py`（`"悬置"` 被归入 `closed`）、`reader-now`（`waiting`、`dark_line_cooling`、到期提醒）、战前沙盘 `cmd_sandbox` 的三线交织表与 `ref_ids`（[loops.py](../../../scripts/ncclib/narrative/loops.py)）、写手包 `surface_cover` 注入（[scenes.py](../../../scripts/ncclib/narrative/scenes.py)）以及 `promise touch/resolve/reschedule/drop` 变更门禁（拒绝非 `OPEN_STATES` 状态）。
     - **不受 `OPEN_STATES` 直接影响（修正首轮草稿中未经核实的连带断言）**：水章检测 `chapter_touches`（[ledgers.py](../../../scripts/ncclib/narrative/ledgers.py)、[chapter_check.py](../../../scripts/ncclib/quality/chapter_check.py)）只核查 `created_ch`、`progress[].ch`、`paid_ch`、`dropped_ch`，不以 `OPEN_STATES` 过滤；写手包未揭晓真相泄漏拦截 `truth_leaks`（[scenes.py](../../../scripts/ncclib/narrative/scenes.py)）按 `paid_ch <= seq` 判断，不受 `"悬置"` 绕过。不过因 `"悬置"` 阻塞 `promise touch`，会间接导致后续无法经 CLI 登记推进。
3. **定稿门禁存在空元数据与缺省来源旁路**：
   - [book.py](../../../scripts/ncclib/narrative/book.py) 的 `cmd_complete` 在传入 `--report` 时，仅当 `_inspect_review_report` 识别出 `verdict == "fail"`、或 `rep_sha is not None` 不匹配、或 `rep_dec is not None` 低于下限时才拦截；若报告缺少结论、缺少正文 SHA 或缺少可判定率（返回 `None`），校验直接放行。
   - [parsers/book.py](../../../scripts/ncclib/cli/parsers/book.py) 中 `chapter add` 默认 `--origin legacy`、`complete` 默认 `--report ""`；配合 [scoring.py](../../../scripts/ncclib/quality/scoring.py) 的 `quality_ready`（仅 `origin == "ai"` 强检评分）与 `cmd_complete` 字数检查（仅 `origin in ("author", "ai")` 强检），漏传参数即可绕过质量分、篇幅与审稿报告核验。同时 [workspace.py](../../../src/ncc_data/application/knowledge/workspace.py) 在将数据库章节投影回 `book.json` 时若无旧 `origin` 会默认写 `"author"`，存在将 AI 章节误降级为非 AI 来源的风险。
4. **文件模式状态读写缺少跨进程锁，写手包预算只告警不裁剪**：
   - 对比准备工具 [workspace.py](../../../scripts/ncclib/preparation/workspace.py) 的排他锁，管理书项目的 [core.py](../../../scripts/ncclib/foundation/core.py) 中 `load()`/`save()` 仅用 `os.replace` 保证单次落盘原子性，但整个读-改-写周期无锁保护。
   - [scenes.py](../../../scripts/ncclib/narrative/scenes.py) 的 `cmd_pack` 使用裸子串 `p.stem not in card`、`k in card`、`r[0] in card` 匹配实体，且超过 `PACK_BUDGET = 12000` 时只打印提示，未执行 [context-pack.md](../../../skills/ncc/references/context-pack.md) 规定的 `compressible` 裁剪。

### B. 观察到的机制差异与工程瓶颈

1. **执行引擎与 12 角色 / 7 技能未贯通**：[gateway.py](../../../src/ncc_data/creation/gateway.py) 只有 4 段固定提示词，未复用 `agents/` 与 `skills/` 规则源；[pyproject.toml](../../../pyproject.toml) 构建 wheel 时仅打包 `src/ncc_data`、`src/ncc_shared` 及 `config/` 模板，未将角色/技能编译产物纳入包分发。
2. **三类知识集合语义交集不同**：
   - `skills/ncc/references/domains/` 的 24 张底蕴卡是**学科事实与硬伤判据库**（天象、地理、经济、工艺等，供 `scholar`/`continuity`/`worldbuilder`/`outliner`，写手禁读）；
   - [studio_catalog.py](../../../src/ncc_data/domain/studio_catalog.py) 的 24 张 `PUBLIC_COMMONS_CARDS` 是**通用叙事与场景微卡**（选择代价、关系债务、现金循环等），与 24 张学科底蕴卡并非同义重复，仅在心理、财务、管理、技术、艺术、环境等约 6 个主题上存在局部交集；
   - **真正存在双源重复与漂移的是赛道母本**：`MARKET_PLAYBOOKS` 的 7 套赛道中有 6 套与 [platinum-playbooks.md](../../../skills/ncc-new/references/platinum-playbooks.md) 的五大王牌母本（含玄幻双脉）语义重合，另多出一套 `western-mage`。
3. **角色职责描述张力与静态预算逼近上限**：[SKILL.md](../../../skills/ncc/SKILL.md) 派单协议写明 `writer` 不改 `book.json`，而 [writer.md](../../../agents/writer.md) 与 [editor.md](../../../agents/editor.md) 仍通过 CLI 直接回写三本账与 `book.json`；`check_plugin.py -v` 显示 `worldbuilder` 已达 `19584 / 20000`、`manager:new` 达 `34740 / 35000`、`manager:write` 达 `30923 / 35000`，且 [check_plugin.py](../../../scripts/dev/checkers/check_plugin.py) 未追踪 `SKILL.md` 二级跳转文档。
4. **机械规则拆分与 `gate` 样本缺口**：[chapter_check.py](../../../scripts/ncclib/quality/chapter_check.py) 中 `BLOCK_PATTERNS`、`HIGH_RISK_PATTERNS`、`LEVEL2_DENSITY_WORDS`、`SUMMARY_PATTERNS` 仍硬编码；同时 [mechanical.json](../../../eval/mechanical.json) 仅含 5 条样例（一级词、长段、长句、对白流、阴性对照），尚未覆盖上述 4 组硬编码规则。
5. **长篇检索与评测边界**：[memory.py](../../../scripts/ncclib/assets/memory.py) 的 `cmd_recall` 仅靠关键词计数与二字重合；`eval/anchors/` 仅有 6 章（`A01`–`A06`），且按 [skills/ncc-eval/SKILL.md](../../../skills/ncc-eval/SKILL.md) 与 [workflow/architecture.md](../../../workflow/architecture.md) 的原则，`ncc_eval.py` 明确不调用模型以保持评测独立。

### C. 待探针或作者拍板的产品假设

以下事项属于产品取舍而非已证实故障，实施前需作者确认（集中登记在本地任务记录中）：
1. **立书/设定交互主战场**：Web 工作台是否需要内置 S0 试映片花、赛道深挖与 S1 角色采访向导，还是 S0/S1 仍以 CLI 宿主对话为主、Web 聚焦 S2/S3 连载写作与审校。
2. **CLI 写手/审校记账模式变更**：是否授权将 CLI 下的 `writer`/`editor` 调整为只产出正文与结构化 `claims[]`、由经理统一验收入账（会改变既有子代理行为）。
3. **新章 `origin` 与门禁收紧策略**：是否允许对新登记章节要求显式 `--origin ai|author`（存量旧书仅靠 `migrate` 或既有 `legacy` 标记保持兼容）。
4. **三本账数据库权威边界**：`知情台账`、`知识台账`、`状态事件` 在近两期是保持“文件权威 + 后台只读投影”，还是规划专门的 PostgreSQL 表迁移以支持 Web 直接编辑。
5. **质量与耗时/成本平衡**：常规章默认启用多角色编译闭环时，作者可接受的相对基线耗时/Token 倍率上限（默认建议 ≤ 2.5 倍，并保留单步快写开关）。

---

## 二、核心专题解决方案设计

### 专题一：伏笔双向状态、章序与进度往返契约（对应 R1-01、R2-01）

#### 1. 双向状态与时间字段映射表

在不破坏现行 `OPEN_STATES = ["开放", "推进中"]` 与 [studio_catalog.py](../../../src/ncc_data/domain/studio_catalog.py) `foreshadow_lifecycle` 六态显示的前提下，为承诺条目增加向后兼容的可选元数据 `plan_state`（`"planned"`、`"planted"` 或 `"unknown"`）与锚定章节 ID（复用 [definitions.py](../../../src/ncc_data/domain/definitions.py) 既有 `actual_chapters` / `payoff_chapters` 并补齐 `planted_chapter_id`、`expected_chapter_id`、`resolved_chapter_id`），彻底分离“持久生命周期状态”“埋设/回收事实证据”与“计算型到期提醒（`due_soon`/`overdue`）”。

**核心铁律（缺证据不得推断已发生）**：
- **禁止**把 `created_ch <= max_written_chapter` 单独当作已埋设证据（旧 [workspace_sync.py](../../../src/ncc_data/application/knowledge/workspace_sync.py) 会给未填埋设章的 Studio 伏笔合成 `created_ch=1`，且章节写过也不证明某伏笔已在该章埋入）。
- **禁止**在缺实际回收章时把计划 `expected_chapter` 回填到 `resolved_ch`（否则历史重跑会把计划章误判成已兑现并提前放出真相）。

**Studio → CLI 匹配优先级（严格自上而下，废除“先保留 `existing_status=='悬置'`”逻辑）**：

| 优先级 | Studio 输入条件 | 目标 CLI `status` | 目标 CLI `plan_state` | 章节与进度字段同步规则 |
|---|---|---|---|---|
| 1 | `status` 命中 `_RESOLVED_STATUSES`（如 `已兑现`/`resolved`） | `"已兑现"` | `"planted"`（若缺独立埋设/回收实证则附 `resolve_unverified=true`） | `resolved_ch` **仅取独立可验证的实际回收章**（绑定现存已写章的 `resolved_chapter_id`/`payoff_chapters`、`oplog` 显式 `promise resolve --ch N` 来源或实际正文/审稿证据）；**禁止把无独立来源的旧 `resolved_ch` 数值或计划 `expected_chapter` 当作可靠事实**；缺实证时保留 `raw_resolved_ch` 供核对、标 `resolve_unverified=true` 且历史重跑一律不放出真相；清 `dropped_ch` |
| 2 | `status` 命中 `_DROPPED_STATUSES`（如 `已作废`/`dropped`） | `"作废"` | 保留原值 | `dropped_ch` 取已有值或明确作废章，不编造计划章；置 `resolved_ch=None` |
| 3 | `status` 命中 `_UNPLANTED_STATUSES`（`待埋设`/`planned`/`未埋设`）或存在有效 `planted_chapter > max_written_chapter` | `"开放"` | `"planned"` | 仅同步显式 `planted_chapter`（未填保持 `created_ch=None`，**禁止补 `1`**）；`window` 依 `expected_chapter` 生成 |
| 4 | `status` 为 `"推进中"`/`"active"`，或目标 CLI 条目已有非空 `progress` | `"推进中"` | `"planted"`（若无明确埋设章则保留 `created_ch=None` 且标注缺埋设章告警） | 仅写入可验证的显式埋设章或已锚定 `planted_chapter_id` 对应章序，不合成 `created_ch=1` |
| 5 | `status` 为 `"已埋设"` | `"开放"`（若已有 `progress` 则 `"推进中"`） | `"planted"` | 同上；若 `planted_chapter_id` 遗失或指向已停用章，见第 2 项降级规则 |
| 6 | `status` 为计算提醒标签（`due_soon`/`overdue`/`临期预警`/`超期未回收`）或 **未知/空状态** | 保留合法既有 CLI 状态（`{"开放","推进中","已兑现","作废"}`）；无合法既有状态时落 `"开放"` | 若存在可验证已埋证据为 `"planted"`；若显式未埋为 `"planned"`；**其余一律落 `"unknown"`（待核）** | 保留原始字段（`raw_studio_status` / `raw_created_ch`），记录 `sync_warnings`，按未公开过滤，**禁止静默落 `"悬置"` 或强猜已埋设** |

**CLI → Studio 匹配优先级（严格自上而下）**：

| 优先级 | CLI 输入条件 | 目标 Studio `status` | 章节与私密字段规则 |
|---|---|---|---|
| 1 | `status == "已兑现"` | `"已兑现"` | 仅在 `resolved_ch` 为可验证实际章时同步 `payoff_chapters`/`resolved_chapter_id`；`secret_note` 仅在具备 `secret` 权限时写回 |
| 2 | `status == "作废"` | `"已作废"` | `compensation` 同步到公开文本说明 |
| 3 | `plan_state == "unknown"` 或历史 `"悬置"` 缺乏可靠埋设证据 | `"待核"`（保留原值，视图与 `foreshadow_lifecycle` 按未埋设/未公开隔离） | 保留原始 `created_ch`、`status` 到只读诊断字段，提示作者核定，不覆盖为 `"已埋设"` |
| 4 | `plan_state == "planned"` | `"待埋设"` | 写入显式 `planted_chapter`（若有）与 `expected_chapter = window[1]`；`role in {"writer","reader"}` 严格隐藏 |
| 5 | `status == "推进中"` 或 `progress` 非空 | `"推进中"` | 保留 `progress` 计数与最近推进章号 |
| 6 | `status == "开放"` 且具备可靠已埋设证据（`plan_state == "planted"`） | `"已埋设"` | 同步 `planted_chapter` 与 `planted_chapter_id`、`expected_chapter = window[1]` |

#### 2. 历史 `"悬置"` 可靠证据判定、章 ID 遗失与 `planned`/`unknown` 影响矩阵

- **历史 `"悬置"` 判定链（仅认可靠事实证据，绝不以 `created_ch <= max_written_chapter` 推断）**：
  1. **冲突条目**：若同时存在互相矛盾字段（如 `status="悬置"` 但已有 `resolved_ch` 或 `dropped_ch`）→ 保留原始数据不变，标 `plan_state="unknown"` 并记冲突告警，按未公开过滤交作者裁决；
  2. **可靠已推进证据**：`progress` 非空且至少含 1 条绑定真实章号的推进记录 → 迁为 CLI `"推进中"`（`plan_state="planted"`）、Studio `"推进中"`；
  3. **可靠已埋设证据（严格区分“计划登记”与“正文已发生事件”）**：CLI 的 `promise add --ch N` 或未定稿/未写章节的计划场景卡仅能证明**计划登记**（归为 `plan_state="planned"`），不能证明正文实际埋设；只有满足以下任一已发生事件实证——(a) `planted_chapter_id` 或 `actual_chapters`/`observed_chapters` 绑定至**已写正文**的现存章节；(b) `oplog` 写后回写记录、章节定稿/审稿报告证实该伏笔已写入正文——才迁为 CLI `"开放"`（`plan_state="planted"`）、Studio `"已埋设"`；
  4. **显式未埋设或仅计划登记证据**：Studio 显式标 `"待埋设"`/`"planned"`、指向未来章的埋设记录、或仅有 `promise add --ch N`/计划场景卡而对应章尚无已写正文实证 → 迁为 `plan_state="planned"`、Studio `"待埋设"`；
  5. **缺证据（含旧 `workspace_sync.py` 合成的 `created_ch=1` 或无独立来源的旧 `resolved_ch` 数值）**：**保留全部原始字段不盲改**，置 `plan_state="unknown"`（待核；回收章缺实证时另标 `resolve_unverified=true`），任何历史请求均按未公开严格过滤、绝不放出 `true_meaning`，等待作者核定。
- **章 ID 遗失与多卷重排**：
  - `planted_chapter_id`、`expected_chapter_id`、`resolved_chapter_id` 绑定章节实体 UUID；经 `/studio/reorder` 重排卷章后，快照与历史重跑均按当前 `ordered_book_chapters` 动态重算章序，不再依赖过期旧序号。
  - 若某锚定章 ID 被删除、停用或找不到对应章节，**保留原数值并置 `chapter_anchor_missing=true`、`plan_state="unknown"`**，按未公开隔离并提醒作者重新绑定，绝不静默回退为 `1` 或 `max_seq`。

**`planned` 与 `unknown` 对四大消费面的分别影响**：

| 消费面 | `plan_state == "planned"`（明确计划待埋） | `plan_state == "unknown"`（缺证据 / 冲突 / 锚点遗失待核） |
|---|---|---|
| **到期提醒** | Studio 仅计入独立 `unplanted_due`（不混入已埋超期）；CLI `promise_overdue` 不按已埋逾期报错，仅在规划/沙盘提示“待埋设窗口临近” | 不计入普通读者向已埋逾期，单独输出“待核伏笔告警（保留原值）”，避免误报或静音掩盖 |
| **作者台账** | 作者视图（`status`、`promise list`、`sandbox`、`ForeshadowBoard`）完整可见并标 `[待埋]`；不计入“活跃已埋暗线 5 条上限” | 作者视图完整可见并高亮 `[待核]` 与缺失/冲突原因，保留原始字段供作者一键核定 |
| **读者 / 写手可见性** | `role="reader"`、`role="writer"`、`reader-now` 与 `pack` **一律按未公开过滤**（不暴露内容、不注入 `surface_cover`、`true_meaning` 仍受 `truth_leaks` 拦截） | **一律按未公开过滤（fail-closed）**：`reader`、`writer`、`reader-now` 不可见，`pack` 既不注入 `true_meaning` 也不盲目注入 `surface_cover` |
| **CLI 变更指令** | 允许 `reschedule`、`drop`；执行 `touch`/`resolve` 必须显式给 `--plant-ch N` 确认埋设（转为 `planted`）后方可推进/兑现 | `touch`/`resolve`/`reschedule`/`drop` 默认拦截并提示先通过显式核定命令（或作者在看板确认埋设/回收章）转正为 `planned` 或 `planted` |

#### 3. 合成复现用例与验收期望

1. **旧合成 `created_ch=1`**：Studio 伏笔未填 `planted_chapter`，曾被旧同步补 `created_ch=1`、`status="悬置"`，且无 `progress`/场景卡/`actual_chapters` 证据 → 同步后保留原值、标 `plan_state="unknown"`（待核），不出现在 `reader`/`writer`/`reader-now` 中，不计入已埋活跃暗线，CLI `touch` 提示先核定。
2. **真实第 1 章埋设 vs 仅计划登记**：伏笔具备指向**已写第 1 章正文**的 `planted_chapter_id`（或 `actual_chapters` 含已写第 1 章 / 第 1 章审稿或写后回写实证）→ 判为 `plan_state="planted"`、`status="开放"` / Studio `"已埋设"`，第 2 章 `reader-now` 与 `pack` 正常呈现明面细节、真相继续隔离；若仅有 `promise add --ch 1` 或计划场景卡而第 1 章尚未成文，则仍保持 `plan_state="planned"` 不视作正文已埋。
3. **缺实际回收章与旧桥接合成 `resolved_ch` 反例**：(a) Studio 标 `"已兑现"` 仅填计划 `expected_chapter=10` 而无独立回收实证 → `resolved_ch` 保持 `None`、标 `resolve_unverified=true`；(b) 旧 `承诺台账.json` 已填 `status="已兑现"` 且 `resolved_ch=10`（系旧 `workspace_sync.py` 以 `expected_chapter or max_seq` 合成）但缺 `resolved_chapter_id`/`payoff_chapters`、`oplog` 显式回收来源或正文/审稿证据 → 保留 `raw_resolved_ch=10`、标 `resolve_unverified=true`（未知待核），**任何历史章节请求（含第 10 章及前后历史重跑）均不放出 `true_meaning`**，直至作者显式核定实际回收章。
4. **遗失章 ID**：伏笔的 `planted_chapter_id` 所指章节被停用或缺失 → 触发 `chapter_anchor_missing=true` 与 `plan_state="unknown"`，保留原记录并按未公开过滤，绝不静默回退 `created_ch=1`。
5. **调序后历史重跑与往返幂等**：两卷共 6 章，伏笔锚定在卷二第 1 章（原第 4 章）；将卷二调至卷一前（现第 1 章）后重跑第 2 章与第 1 章前快照 → 重算埋设章为 `1`，第 2 章可见明面细节；若反调至第 6 章，重跑第 3 章自动按未埋设隐藏；混合状态集连续往返两轮后 `ops == []`。

---

### 专题二：面向真实模型字节的写审隔离、冻结来源与选段恢复契约（对应 R1-02、R2-02）

不能把 `Query(role="writer")` 当成完整隔离解法。必须在 [worker.py](../../../src/ncc_data/creation/worker.py) 进入 `provider.call()` 前引入**按阶段白名单序列化器 + 发送前字节闸门**，并与 [service.py](../../../src/ncc_data/application/service.py)（`job_json`、`serialize_job`、`job_summary_json`、`jobs`、`_authorize_job_control`、`retry_job`、`intervene`）、[creation.py](../../../src/ncc_data/api/routes/creation.py) 及 [worker_stages.py](../../../src/ncc_data/creation/worker_stages.py)（`accept_task`）闭合冻结来源、选段写回和权限撤销后的任务访问。

#### 1. 冻结不可变快照 vs 可变运行进度，与选段恢复闭环

- **彻底解耦“冻结来源清单”与“可变运行进度”**：
  - **不可变冻结清单（`Job.result["frozen_inputs"]`，不存明文正文）**：
    - `target`：`{entity_id, revision_id, content_hash, selection_start, selection_end, selection_sha256}`；
    - `same_scope_sources`：`[{entity_id, revision_id, content_hash, role_projection}]`；
    - `commons_refs`：`[{scope_id, entity_id, revision_id, content_hash}]`；
    - `preceding_chapters`：`[{entity_id, revision_id, book_order, tail_sha256}]`；
    - `fingerprints`：`{base_version, book_order_digest, policy_hash, capability_hash, role_profile_version, stage_role_map, model_route}`；
    - `prompt_meta`：`{objective_hash, guidance_hash, beat_outline_hash, redaction_audit}`。
  - **可变运行进度（`Job.progress` 与产物区）**：仅记录 `stage`、`substage`、`revisions`、`tokens`、`plan`、`draft`、`candidates[]`、`selected`、`clipped_source_ids`、`error`。
- **选段偏移与合并基线恢复（替代现行 [worker.py](../../../src/ncc_data/creation/worker.py) 读 `result["packet"]["current"]`）**：
  - 执行选段 `write`/`revise` 与结果拼接时，Worker 按 `frozen_inputs.target.revision_id` 从数据库重读该**不可变目标修订**原文，依次核验：(1) `digest(original) == frozen_inputs.target.content_hash`；(2) `0 <= selection_start < selection_end <= len(original)`；(3) `digest(original[selection_start:selection_end]) == frozen_inputs.target.selection_sha256`。
  - 校验通过后才在内存中执行 `original[:start] + new_slice + original[end:]` 拼装候选全文；进入 `accept_task` 采用时继续强校验 `scope.version == base_version` 与 `expected == live_target.version`，防止覆盖并行人工编辑。
- **消除“重试字节不变”与“实时变化重算”的语义冲突（按变化类别明确唯一处置）**：
  - **仅当全部冻结不变量均未漂移**（`scope.version`、`target.revision_id`、`book_order_digest`、`policy_hash`、`capability_hash` 与目标/全部引用来源的实时权限及隐私属性均未变化）时，`retry_job` / `intervene(resume)` 才从同一 `frozen_inputs` 精确重放一致的请求字节。
  - **目标范围/核心对象撤权或 `requires_secret` 失权**：直接 **fail-closed（`403`/`404`）**，拒绝恢复、拒绝采用。
  - **目标修订、`scope.version`、章序 `book_order_digest`、`policy_hash` 或 `capability_hash` 任一漂移**：**严禁在原重试内静默重算继续**；以 `409 base_or_capability_drifted` 终止/挂起旧任务，保留已有候选供作者比较，要求重新发起新任务以生成新授权冻结快照。
  - **跨范围 `commons_refs` 在任务暂停或阶段间隙被撤权**：**严禁宣称重试字节未变而继续**；默认以 `409 source_revoked`（附 `clipped_source_ids` 原因码，不回显原文）挂起，要求作者显式发起新任务（或在作者明确确认“剔除失效引用”后生成新 `packet_epoch` 授权快照再运行）。

#### 2. 全路径输入审计与任务 API 权限撤销处置

| 字节入口 / API 路径 | 当前风险 | 改造后处置规则 |
|---|---|---|
| `source_ids`（同范围） | 直接调 `service.entity` 未脱敏 | 按角色受限投影：对 `write`/`revise` 施加 `secret=False`、类型黑名单（禁大纲/总纲/未揭晓暗线）、章节/场景/伏笔 `order <= cutoff_order` 过滤，并剥离正文中 `## 作者秘密` 区块与 `name` 中私密后缀 |
| `commons_refs`（跨范围固定修订） | [worker.py](../../../src/ncc_data/creation/worker.py) 二次物化返回原始 `data`/`text` | 每次调用仍按固定 `revision` 复核实时权限与最新 `Definition` 隐私属性，二次剥离 `secret` 属性及 `## 作者秘密`；若跨范围撤权则走上述 `409 source_revoked` 挂起策略 |
| `current` 与 `current_data` | 整对象透传且明文落库 | `Job.result` 不再存明文 `current`；运行时按固定 `revision_id` 重读校验后仅按白名单传正文/选段及公开字段（`pov`、`target_words`） |
| `properties` | 直接塞入 `definition.spec.properties` | 改用 `view_spec` 剥离全部 `secret: true` 字段定义与默认值；对 `write` 仅保留允许输出的结构化补充字段名 |
| `producer_guidance` / `guidance` / `beat_outline` | 将 `playbook.poison_list`、`midgame_trap`、`cards.pitfalls` 直接喂给 `write` | `plan` 可见完整策划提示；`write` 仅收翻译后的正面写作目标与“默认写法避让清单”；`cards` 只向 `write` 投影 `structure`/`ai_prompt_hint`，剥离 `pitfalls`；作者自由 `guidance` 过禁词与未揭晓真相闸门 |
| `revision_notes` 与阶段转交 | 把 `evaluation.report.suggestions` 直接转交 `revise` | 经过审校指令转换器：仅保留“原文定位短引 + 具体修改动作”，剥离维度分数、阈值数字、评价者身份与审稿量表术语 |
| 任务 API（[service.py](../../../src/ncc_data/application/service.py) `serialize_job`/`job_summary_json`/`jobs` 与 [creation.py](../../../src/ncc_data/api/routes/creation.py)） | `serialize_job` 重新物化参考内容，且旧任务仅查创建时的静态 `requires_secret`、上线前旧任务缺失 `frozen_inputs` | (1) **新任务实时重判**：除静态 `requires_secret` 外，按 `frozen_inputs` 全部对象与最新 `Definition` 实时重判涉密与跨范围权限；(2) **上线前旧任务（无 `frozen_inputs`）服务端核查路径**：按旧 `payload`（`entity_id`/`source_ids`/`commons_refs`/`base_version`）尝试完整追溯全部来源并复核实时权限；**凡来源不可完整核实（缺修订号、实体已删或旧明文包无来源追溯）的旧任务，仅返回安全最小元数据（`id`/`kind`/`state`/`stage`/`created_at`/`updated_at`/`legacy_unverified=true`，隐去 `payload` 正文、`packet`、`candidates`、`evaluation`、`error.detail`），并禁止 `retry_job`/`intervene(resume)`/`accept_task`（`409 legacy_unverifiable_inputs`）要求新起任务**；(3) **跨范围来源撤权对衍生结果的硬约束**：**即使当前主体在目标范围拥有 `secret` 权限**，只要对任一外部跨范围 `commons_refs` 失去读权，不仅原引用须标 `redacted: true`，由其衍生的 `candidates[].text`、`plan`/`draft`、`evaluation.report`（引文/摘要/建议）及敏感 `error.detail` 均须同步脱敏或屏蔽，且禁止 `resume`/`adopt`（`403`/`409`）；目标范围缺 `secret` 权时涉密任务同样 `404`/隐去 |

#### 3. 边界场景与安全降级

- **首章（`book_order == 1`）**：`cutoff_order = 1`，前文列表为空，`reader-now` 不含历史章，仅允许第 1 章已核实埋设的公开要素与 `style_anchor` 入包。
- **未建章新草稿（`entity_id is None`）**：按目标卷或全书尾部推算虚拟 `cutoff_order = max_book_order + 1`，允许前序全部已写章按规则进入，不因缺 `chapter_id` 触发 `400 view_context`。
- **非章节目标（设定卡、人物卡、总纲、卷纲）**：不套用章节截止过滤，改按目标类型映射到 `worldbuilder` 或 `outliner` 视角；仍严格执行 `secret` 权限边界与跨范围撤权检查。
- **标题（`name`）与正文（`text`）私密内容处理**：实体级 `secret=True` 对非作者视角整对象拒访；非私密实体若正文含 `## 作者秘密`（匹配 [workspace_sync.py](../../../src/ncc_data/application/knowledge/workspace_sync.py) `_SECRET_SECTION_RE`），在 `write`/`revise`/`reader` 序列化前强制截除；发送前字节闸门命中未揭晓 `true_meaning`（长度 ≥ 2 字）或 `WRITER_GUARD` 审稿词时一律 **fail-closed** 阻断，严禁带毒发送。
- **回滚安全红线**：无论回滚切片 1a/1b 还是切片 2，**严禁恢复已确认存在泄漏风险的原始透传路径（`worker.py` 原始 `json.dumps(packet)` 或旧 `workspace_sync.py` 合成埋设/回收）**。切片 2 特性开关仅允许回退多角色提示词模板层，不得关闭切片 1b 隔离闸门；若切片 1a/1b 自身需要回滚，**必须在兼容安全版本重新上线前同步关闭受影响的模型出站任务（创作 Worker / AI 生成开关）或受影响的伏笔读写/工作副本同步入口**。

#### 4. 分角色输入/输出白名单（严禁审稿同包全量塞书魂与未来纲要）

| 角色 / 阶段 | 允许输入（白名单） | 明确禁止输入 | 输出契约 |
|---|---|---|---|
| `outliner`（`plan`） | `objective`、`founding`（书魂/契约/毒点）、赛道母本、四维处境与单元窗口、明暗灰伏笔（含真义供规划）、前情摘要、`guidance`、策划向卡片 | 其他角色旧审稿分数 | 结构化场景计划（含选择、代价、默认写法、断章钩与配角算盘） |
| `story-editor`（`judge_plan`） | `objective`、场景计划、`founding`（书魂/契约/毒点）、`reader-now`、本章承诺义务、近三章翻转、`rubric(P2)` | 正文草稿、写手记忆、未来未入本批章纲 | P2 证据评分 + 结构退回建议 |
| `writer`（`write`） | 脱敏后 `objective`、场景简报（含默认写法避让）、`reader-now(mask_truth=True)`、出场人物声口/欲望/恐惧、截止章内公开设定与已核实埋设/明面伏笔、前章结尾 800 字、`founding.style_anchor` | `founding` 书魂原文与毒点清单、`playbook` 陷阱与红线、`cards.pitfalls`、未揭晓 `true_meaning`/`secret_note`、未来章与大纲、审稿判据词与分数阈值 | `text`（正文）+ `data` + `claims[]`（待核事实，不直接篡改正典） |
| `editor`（`revise`） | 当前正文（或选段与衔接窗）、`style_anchor`、前章结尾、脱敏后的 `revision_directives`（定位引文+改法）、写手级公开设定 | 维度分数/阈值、写手生产讨论、未来大纲、未揭晓真相 | 局部修订后 `text` + `claims[]` + 处置清单 |
| `continuity`（硬伤审，fresh） | 正文全文（复审仅改动段）、本章场景计划、`founding.contract` 与 `poison_lines`、截止章内三本账与设定词典、本章知识点与底蕴硬伤项、前置 `check_chapter` 确定性结果 | 写手记忆、生产对话、**未来卷纲/未写章节**、全书未触发书魂终局剧透、旧审稿报告 | 硬伤 `pass/fail/unknown`、可判定率、`observations[]`（含原文短引与严重度） |
| `pulse`（品质评分与比选，fresh） | 待评正文（或盲化 A/B 双稿）、`objective`、`founding.contract`/`poison_lines`、本章场景计划、`rubric(P1–P5)`、`scale`、机械体检参考 | 模型名/生成者身份、未来大纲、无关作者剧透 | P1–P5 分项证据与路由建议；关键章给出换序成对比较结论 |
| `reader`（盲读测试，fresh） | 正文全文（开篇 1–3 章或目标关键章）、读者画像描述、该画像历史校准备注 | **一切生产材料**：大纲、细纲、设定、书魂、伏笔台账、场景计划、指导语、机械报告 | 追读意愿、弃读/略读定位、记忆测试、读者自述“在等什么”（与 `reader-now` 对照） |

#### 5. 字节级与权限/选段合成验证计划

构造注入唯一金丝雀标记的合成作品（如 `CNRY_TRUTH_UNREVEALED`、`CNRY_TRUTH_REVEAL_NOW`、`CNRY_POISON_LIST`、`CNRY_FUTURE_OUTLINE`、`CNRY_SECRET_PROP`、`CNRY_INLINE_SECRET`、`CNRY_SCORE_THRESHOLD`、`CNRY_REVOKED_COMMONS`），覆盖全部 7 类入口与任务 API，在传输拦截点与接口响应直接断言：
1. **泄漏反例**：`write`/`revise`/`reader` 最终请求体中除正例标记外全部金丝雀计数为 `0`；`continuity` 请求体中 `CNRY_FUTURE_OUTLINE` 计数为 `0`；刻意在 `scene_plan` 注入 `CNRY_TRUTH_UNREVEALED` 时发送前闸门直接阻断调用。
2. **揭晓正例**：第 `N` 章显式标注回收 `FS-0001` 时，`CNRY_TRUTH_REVEAL_NOW` 允许进入第 `N` 章 `write` 包，而第 `N+5` 章才揭晓的 `CNRY_TRUTH_UNREVEALED` 仍被拦截。
3. **正常选段精确回写**：对选段 `selection_start..selection_end` 执行 `write`/`revise`，断言 `Job.result["packet"]` 不含整章明文，且最终候选由 pinned `target.revision_id` 原文核验 `content_hash`＋`selection_sha256` 后精确拼接，前缀与后缀逐字节无损。
4. **目标修订漂移反例**：任务暂停或执行期间作者编辑目标章使 `scope.version` / live `revision_id` 变化 → `retry_job` 与 `accept_task` 返回 `409 version_conflict`，旧候选保留不静默覆盖。
5. **同范围旧任务敏感结果与无 `frozen_inputs` 旧任务反例**：(a) 同范围旧任务引用实体后改为 `secret=True` 或观察者失 `secret` 权 → `GET /jobs/{id}`、`GET /jobs?summary=true` 与 `accept_task` 拒访或脱敏 `payload`/评审引文/错误细目；(b) **上线前已有旧任务（无 `frozen_inputs`）**且来源无法完整追溯 → `GET /jobs/{id}` 仅返回安全元数据（`legacy_unverified=true`），`retry_job`/`intervene(resume)`/`accept_task` 均返回 `409 legacy_unverifiable_inputs` 要求新起任务。
6. **跨范围撤权衍生结果反例（含目标范围具备 `secret` 权主体）**：主体在目标书范围**拥有 `secret` 权限**，但对被引用的外部 `commons_refs` 范围失去读权 → (a) 任务暂停后恢复返回 `409 source_revoked` 拒绝按旧快照续跑；(b) `GET /jobs/{id}`、`GET /jobs?summary=true` 不仅对原 `commons_refs` 返回 `redacted: true`，且同步屏蔽由该外部引用衍生的 `candidates`、`plan`/`draft`、评审引文/摘要与敏感 `error.detail`，`accept_task` 返回 `403` 拒采。

---

### 专题三：7 技能 × 12 角色能力契约、接入架构与知识并源（对应 R1-03）

#### 1. 七个创作技能 × 十二个创作角色完整覆盖矩阵

| 技能 | 角色 | 作者核心场景 | 核心产物 | 宿主 / 入口 | 调用条件 | 排期与归属理由 | 核心验收点 |
|---|---|---|---|---|---|---|---|
| `ncc` | 经理（协调层） | 一句话入口、断点恢复、进度/承诺查询、决策呈示 | 意图路由、状态摘要、战报 | 6 套 CLI 宿主 + Web 任务调度器 | 每次作者请求 | **全阶段核心**：CLI 保持对话窗口，Web 侧由应用服务与工作流编排承接 | 意图准确分流，不绕过闸门 |
| `ncc-new` | `scout` | 扫榜对标、赛道深挖、3 段试映片花选片、卷复盘归因 | 赛道母本、试映片花、归因简报 | CLI（现行）；Web 蓝图向导（三期） | S0 立书 / S4 卷复盘 | **二期进能力编译器，三期上 Web 向导**：首期优先封堵 S2/S3 写审风险 | 试映片花不含术语，准确反推书魂与契约草案 |
| `ncc-new` / `ncc-prepare` | `worldbuilder` | 世界观圣经、量纲、人物卡与采访、文风基准；通用设定创建 | 设定包、人物卡/采访、文风基准 | CLI（现行）；Web 设定页（二期编译、三期向导） | S1 设定 / 准备任务 / 风格锚定 | **二期按 `task` 拆解预算并编译**：解耦立书 G1 与无书准备两套加载 | 静态读取回落安全线；人物采访输出可落库 |
| `ncc-new` / `ncc-write` | `outliner` | 总纲/卷纲/章纲、战前沙盘、批量场景卡 | 大纲、沙盘预览、场景卡（`beat_outline`） | CLI + Web `plan` 工序 | S1 大纲 / S2–S3 `plan` | **二期首批接入 `plan`**：直接提升场景目标、两难与默认写法质量 | 产出的 `plan` 过 `story-editor` 率提升，含断章钩与默认写法 |
| `ncc-write` | `story-editor` | 写前故事审、单元/卷结构诊断 | P2 评分、结构退回与修改方向 | CLI + Web `judge_plan` 工序 | 场景卡后写正文前 / 复盘 | **二期首批接入 `judge_plan`**：守住“先审故事后写文字” | 拦截无两难/无翻转/连压失衡细纲 |
| `ncc-write` / `ncc-prepare` | `scholar` | 专业场景知识点清单（天文/律法/工艺等）、真实规律核对 | 本章知识点清单、有来源事实 | CLI（现行）；Web 按需子工序（二期可选 / 三期界面） | 仅当场景卡声明“知识”栏或研究库整理 | **二期提供按需调用接口，不强制常驻每章**：遵守按需触发减重原则 | 待核项绝不编造数字；已核项必带出处 |
| `ncc-write` | `writer` | 开篇与连载起草、关键节拍多版 | 章正文、多版候选、`claims[]` | CLI + Web `write` 工序 | 场景卡过审且写手包合规 | **一期隔离加固 + 二期能力编译**：主提质核心 | 铁律九零泄漏；人物声口与 300 字秒接达标 |
| `ncc-review` | `editor` | 按 observation 定向返修、去 AI 味、单次只删不加压缩 | 修订稿、处置注记、`claims[]` | CLI + Web `revise` 工序 | 硬伤/质量未达标或超字数 | **一期隔离加固 + 二期能力编译**：防止返修跑偏或自评 | 只改定位问题，保留未批评段落，过 P5 复评 |
| `ncc-review` | `continuity` | 常规/关键章硬伤主审（连贯、知情、承诺、毒点、底蕴） | 硬伤结论、可判定率、`observations[]` | CLI + Web `judge` 硬伤子步 | 每章写/改后必跑（fresh） | **二期与 `pulse` 解耦独立执行**：硬伤不与打分混在一轮提示 | 锚定章检出率与干净章误报率达标 |
| `ncc-review` | `pulse` | P1–P5 独立证据评分、类型契约检验、关键章换序成对比较 | P1–P5 `Assessment`、比选结论 | CLI + Web `judge` / `judge_secondary` | 开篇章 / 关键章 / 兑现章或作者显式启用（常规章按已验证收益决定是否启用） | **二期按章型与已验证收益衔接 P1–P5 与二评路由**：保留 `Calibration`/`disputed`，拒绝在常规章无条件堆叠耗时 | 分项均带原文短引，二评分歧正确阻断自动采用 |
| `ncc-review` | `reader` | 多画像盲读（弃读点、记忆测试、读者预期对照） | 读者反馈与热力信号 | CLI（现行）；Web 关键章可选扩展（三期） | 开篇 ≥2 画像、关键章 1 画像 | **三期独立盲评通道**：必须零生产上下文，绝不混入 `judge` | 与 `reader-now` 偏差可定位，输入零大纲泄漏 |
| `ncc-deconstruct` | `deconstructor` | L0–L3 对标拆书抽取事实、场次与技法 | 拆书台账、技法卡、脱敏设定参考 | **保持 CLI 独立入口（不进在线 Web 每章循环）** | 作者显式发起拆书 | **一至二期留原入口，三期只接脱敏产物进 `commons`**：原著体量大且须严守版权隔离，严禁原著全文入作者书范围 | 拆书库与作者书物理隔离，仅允许脱敏技法卡跨范围引用 |
| `ncc-prepare` | `curator` | 混乱素材库诊断、规范建立、分批重构、全库验收 | `prepare.json` 规范、整理库与取用报告 | **保持 CLI / `ncc-prepare` 主入口** | 独立素材库治理（无书项目） | **一至二期留原入口，通过工作副本交换导入 Studio `research`/`universe` 范围**：避免把重型多文件批处理硬塞入单章任务队列 | 治理后素材库经导出/同步可供创作台只读挂载 |
| `ncc-eval` | 评测工具（无角色模型） | 机械闸门、锚定章回归打分、模型横评 | `score.md`、`bench` 胜率表 | CLI `ncc_eval.py`（纯标准库） | 改判据/改提示/换模型后 | **全程保持纯无模型脚本**：确保评测独立性 | 不调用任何模型 API，报告缺失显式标明 |

#### 2. `continuity` / `pulse` / `reader` 独立执行与现有 5 工序及路由兼容设计

- **日常入口与后台工序分开设计（对齐个人作者日常创作主线）**：参照 CLI 常规章由经理自动推进（作者主要给目标、看稿和采用）的省心模式，Web 出品人工作舱默认入口收敛为**「续写」「审稿」「改选段」**三项日常操作；完整 8 预设、5 工序勾选项、评分方案与自动采用方式统一收纳进可折叠的「工序与评分（高级）」区，不要求个人作者日常充当流水线调度员。
- **严禁把三个审评角色塞入同一 prompt，且严禁在常规章无条件叠加重工序**：保留对外 5 工序 API（`stages` 仍为 `plan`、`judge_plan`、`write`、`judge`、`revise`）与 5 类模型槽位（`plan`、`write`、`revise`、`judge`、`judge_secondary`，同时兼容 HTTP `ChatProvider` 与本机 CLI OAuth 订阅通道 `grok`/`codex`/`agy`）。
- **`judge` 阶段子步按章型与已验证收益分层启用（状态机扩展留在 `progress.substage`，对外仍呈现为 `judge`）**：
  1. `mechanical_precheck`（本地 Python，0 模型调用，全章必跑）：运行提取至 `src/ncc_shared/quality/` 的确定性机械检查，结果结构化附入评审上下文与任务结果；
  2. `judge_continuity`（fresh 上下文，使用 `judge` 槽位，`temperature=0`，常规章与关键章默认主审）：执行硬伤与基础合格核查，产出 `hard`（`pass/fail/unknown`）、`decidable` 与带原文引用的 `observations[]`；**常规连载章默认止于机械检查＋单次审评闭环**，是否向常规章默认叠加更多子步，严格以同章盲选胜率、硬伤检出与端到端耗时倍率实测结果为准；
  3. `judge_pulse` 与 `judge_secondary`（fresh 上下文，**按章型——开篇章 / 关键章 / 兑现章——或作者在高级区显式启用/配置二评且经收益验证后触发**）：按既定 P1–P5 `POLICY` 输出分项证据、成对比较与二评分歧，写入现有 `Assessment` 表并完整保留 `disputed`、`Calibration` 与 `Delegation` 自动定稿契约；
  4. `reader_blind`（可选，**仅开篇 1–3 章、关键章或显式勾选时触发**，完全独立 fresh 调用且不含任何生产上下文）：产出 `reader_feedback` 存入 `candidate.reader_notes`，不混入 P1–P5 加权分，也不影响自动定稿的既有校准公式。

#### 3. 能力接入方案对比与选型

| 维度 | 方案甲：运行时直接读 `agents/` 与 `skills/` Markdown | **方案乙（推荐）：构建期编译版本化能力清单进 `ncc_shared/resources/`** | 方案丙：数据库独立维护一套可编辑提示词 |
|---|---|---|---|
| 单一事实源 | 是（直接读源） | **是**（源仍唯一在 `workflow/registry/` + `agents/` + `skills/`，编译产物受 `--check` 校验，禁止手改） | 否（与 Git 规则源双写漂移，违背七律一） |
| 源码 / Wheel / 6 宿主分发 | **不可行**：[pyproject.toml](../../../pyproject.toml) wheel 不含 `agents/` 与 `skills/` | **全通道打通**：6 套 CLI 宿主继续读项目软链与打包源；源码与 wheel 统一经 `ncc_shared/resources/` 加载编译产物（与现有 `policy.json` 同路径机制） | 仅服务 DB，无法回流 CLI 宿主 |
| 版本冻结、重试与回滚 | 弱：中途改文档会导致重试提示词漂移 | **强**：清单自带 `capability_hash`；任务创建时冻结 `capability_hash` + `stage_role_map`，重试复现完全一致字节；升级后若指纹变化以 `409 capability_changed` 提示重评（与 `policy_hash` 同契约）；回滚只需还原源码与重建产物 | 弱：DB 热改难以与代码版本原子回滚 |
| 运行开销与隔离 | 每次请求解析多份 Markdown，易误把禁止段拼进 prompt | 编译期即完成角色段裁剪与 `WRITER_GUARD` 静态校验，运行时零解析开销且防越界 | 运行期需多查库且易漏脱敏 |

**结论**：选定 **方案乙**。制品路径遵循 [code-layout.md](../../engineering/code-layout.md)：构建脚本归 `scripts/dev/builders/`，生成的只读清单落 `src/ncc_shared/resources/`（自动随 wheel 分发），[check_plugin.py](../../../scripts/dev/checkers/check_plugin.py) 与 `build_docs.py --check` 一并核验其新鲜度。

#### 4. 三类知识资产语义收敛与共享投影示例

不再按数量相同误判重复，而是按**真实语义与消费者**做精准并源：
1. **赛道母本（真正并源）**：将 [platinum-playbooks.md](../../../skills/ncc-new/references/platinum-playbooks.md) 的 6 条王牌子脉与 [studio_catalog.py](../../../src/ncc_data/domain/studio_catalog.py) 的 7 套 `MARKET_PLAYBOOKS` 合并到单一结构化源（7 套标准母本，包含 `western-mage`），由编译脚本分别生成 Markdown 视图与 `ncc_shared/resources/` 运行时数据。
2. **24 张通用叙事微卡（保留独立身份，补齐可见性分级）**：保留 `PUBLIC_COMMONS_CARDS` 作为 Studio 通用场景技法卡，增加 `visibility` 分区——`structure` 与 `ai_prompt_hint` 属 `writer_safe`，`pitfalls` 属 `planner_and_reviewer_only`，彻底阻断 `pitfalls` 流入 `write`。
3. **24 张学科底蕴卡（按需索引接入，不强行合并为微卡）**：编译 `skills/ncc/references/domains/A01–A24` 的轻量元数据索引（编号、域、适用场景关键词、典型硬伤摘要），仅暴露给 `outliner`/`scholar`/`continuity`，写手零可见。

兼容投影示例（保持 `/api/v1/studio/catalog` 现有响应结构不变，同时支持按角色裁剪）：

```json
{
  "id": "xuanhuan-slow-longevity",
  "name": "东方玄幻·苟道长生",
  "shared_fields": {
    "core_hook": "用更低暴露换更长活路，每次示弱换取可积累生存资源",
    "pacing_3_10_30": "3章破死局；10章立隐蔽收益杠杆；30章撞上更大搜索规则",
    "hook_mix": "半步揭晓35%｜人性背刺25%｜开箱前夜25%｜绝境悬刀15%",
    "target_words_band": [2800, 4200]
  },
  "planner_only": {
    "plight_model": "高危丛林＋同门抢资源＋自身平庸但寿元/推演占优",
    "three_lines": "明线攒资源｜暗线查养蛊真相｜灰线记故人遗物"
  },
  "reviewer_only": {
    "midgame_trap": "三十万字后仍在换地图重复捡漏，旧仇与规则不再升级",
    "poison_list": ["无代价系统奖励", "敌人集体降智", "嘴上稳健却主动泄底牌"]
  },
  "studio_compat_projection": "catalog_payload() 展平 shared_fields + reviewer_only 返回原有 7 字段；worker write 态仅允许接收由 outliner 翻译后的场景行动句，不直接透传本对象"
}
```

---

### 专题四：文件并发、台账权威与定稿证据加固（对应 R1-04）

#### 1. 文件模式并发锁、故障恢复与幂等设计

- **锁边界（覆盖全读-改-写周期）**：在 [core.py](../../../scripts/ncclib/foundation/core.py) 引入上下文管理器持有 `.ncc/book.lock`。所有写命令必须在调用 `load(book_dir)` 之前拿锁、在全部主文件落盘与 `oplog` 追加完成后于 `finally` 释放；只读命令（`READ_ONLY`）不拿写锁，仅读取原子替换后的稳定文件。
- **跨平台锁实现与崩溃恢复（macOS / Windows）**：
  - 使用 Python 标准库内核文件锁（macOS/Linux 用 `fcntl.flock(fd, LOCK_EX | LOCK_NB)`，Windows 用 `msvcrt.locking(fd, LK_NBLCK, 1)`），配合指数退避重试（默认超时 5 秒，超期报错并打印当前持锁者写入的 `{pid, host, cmd, started_at}` 诊断信息）。
  - **崩溃自动释放**：进程被 `SIGKILL` 或异常退出时，操作系统内核自动回收文件描述符并释放锁，杜绝纯 `O_EXCL` 锁文件永久死锁。
  - **进程内可重入**：按规范化 `book_dir.resolve()` 维护线程局部重入计数，同一 CLI 命令内部嵌套写辅助函数不会自锁。
- **并发入口收敛**：直接 CLI（`ncc_state.py`）、宿主并行子代理共用 `.ncc/book.lock`；启用数据库工作副本标记 `.ncc-database.json` 时，[core.py](../../../scripts/ncclib/foundation/core.py) 维持现有硬拦截，强制所有读写经 [database_bridge.py](../../../scripts/ncclib/foundation/database_bridge.py) 走数据库 `Scope` 行锁提交，不与本地文件锁混写。
- **多文件命令故障恢复与重复应用幂等**：
  - 单命令涉及多文件更新（如 `complete` 同时写 `book.json` + 视图、`promise` + `oplog`）时，先在 `.ncc/tx-journal.json` 记录事务指纹（`op_id`、目标文件列表与预期摘要），随后按“权威 JSON（`tempfile + os.replace`）→ `oplog` → 可再生视图（`render`）”顺序提交，完成后清理 journal。若中途崩溃，下次启动检测到未完结 journal 时：若权威文件已落盘则补跑 `render`，若未落盘则提示核对并拒绝半状态继续推进。
  - 针对同一候选稿件或 `claims[]` 批次的重复应用，以 `(chapter_seq, content_sha256, claim_digest)` 作为幂等键校验 `oplog`/台账，命中已应用指纹直接返回幂等成功，防止重复写入 `events.json` 或 `progress[]`。

#### 2. 数据库模式五类台账的权威归属、版本、时序与授权边界

结合 [models.py](../../../src/ncc_data/persistence/models.py) 中 `Fact` 的真实约束（强制非空 `subject_id` 外键指向 `ncc_entity`、面向主-谓-宾事实、靠修改 `recorded_to` 表示替代），明确**拒绝将多方知情集合与只追加事件强行塞入 `ncc_fact`**，逐项界定权威与投影策略：

| 数据对象 | 身份键 | 版本与唯一权威（一期/二期） | 时序维度 | 授权与脱敏 | 跨端同步方式 |
|---|---|---|---|---|---|
| `plight`（主角四维处境） | `scope_id` + `since_ch`/`until_ch` | 双向权威：文件模式在 `book.json`，DB 模式在 `Scope.config["studio_plight"]`，受 `Scope.version` 行锁与 `Audit` 保护 | 生效区间 `[since_ch, until_ch]`，按 `cutoff_order` 隔离未来处境 | `edit`/`adopt` 可改，`read` 可读；写手视角不得读 `since_ch > cutoff_order` | `workspace_snapshot` 与导入双向无损同步 |
| `units`（单元倒计时与复盘门禁） | `unit.n` + 稳定 UUID | 双向权威：文件模式在 `book.json`，DB 模式在 `Scope.config["studio_units"]`，受 `Scope.version` 保护 | `[start, end]` 与 `arc_ch`（随多卷重排可锚定章节 ID） | `edit`/`adopt` 可改，`read` 可读；写手视角隔离未来单元倒计时 | `workspace_snapshot` 与导入双向无损同步 |
| `知识台账`（`06-台账/知识台账.json`） | `key`（规范事实键） | **一期/二期维持文件权威**（不硬塞 `ncc_fact`）；仅当条目显式绑定已解析 `subject_id` 时才由 `claims` 走现有 `Fact` 通道 | `ch`（确立章号）与来源 `source` | 受 `read` 权限约束；未核实项保留待核标记 | DB 模式经受控只读投影提供给 `continuity`/`outliner`/Studio 查阅，不绕过文件/应用采用直接篡改 |
| `知情台账`（`06-台账/知情台账.json`） | `K-NNNN` | **维持文件权威**（`"读者"` 与 `unknown_to` 集合无法由单实体 `ncc_fact` 无损表达） | `since_ch` 与披露历史 | 含未公开信息差时需 `secret` 或按 `cutoff_order` 过滤 | DB 模式提供经授权的只读时序投影（专供 `reader-now` 与 `continuity` 查视角越权）；若未来需 Web 直接编辑，另行立项走 DBA 专表迁移 |
| `状态事件`（`06-台账/状态事件.json`） | `event_id`（只追加序号/哈希） | **维持文件只追加权威**（与 `ncc_fact` 的 `recorded_to` 可变语义不同） | `chapter`（发生章号） | `read` 可读，`secret` 关联事件按权限屏蔽 | DB 模式仅作只读时序投影供复盘与 `continuity` 状态重放；禁止覆盖历史事件 |

#### 3. 定稿门禁完整 SHA-256 与可信独立审稿绑定（对应 R1-04、R2-03）

- **新报告强制绑定完整 64 位 SHA-256、归属身份与可验证独立来源**：
  - 新审稿报告统一附带机器可读块 `ncc-review-json`：`{schema, book_id, chapter_seq, candidate_id, sha256, verdict, decidable, role, dispatch_id, model}`（仅声明审稿内容与归属，独立运行身份不以报告自报字段为凭）。
  - **不再接受 16 字符前缀作为新报告放行条件**：新报告必须与正文当前**完整 64 位小写 SHA-256**（`full_sha`）逐字相等，且 `book_id`、`chapter_seq` 与 `candidate_id`（关键章含 `selection` 版本标识）必须与待定稿章完全一致；`verdict`、`sha256`、`decidable` 任一为空（`None`）一律拒签。仅已定稿且正文未变动的存量历史旧报告保留兼容只读。
  - **CLI 受管经理派单的独立性绑定（审稿标识由受管调度者/宿主登记，绝不轻信报告自报）**：
    - 明确：**同一个模型在独立的 fresh 会话中可以合规担任审稿**，独立性取决于“可验证的独立 fresh 执行回执”，而非将模型身份混作会话身份。
    - `ncc_state.py review plan <book> <seq>` 创建受管派单记录（`.ncc/审查派单/ch-NNNN.json`，绑定 `dispatch_id`、`book_id`、`chapter_seq`、`candidate_id`、`full_sha`、`required_roles` 与写手起草运行 ID `draft_run_id`）；**受管调度者或宿主在回收审稿结果时**将实际分配的审稿运行 ID `review_run_id`（核验 `review_run_id != draft_run_id`）及回收报告文件的字节哈希 `report_sha256` 登记进该受管回执。
    - `cmd_complete` 严格对照经理受管回执核验：(1) 当前报告文件实际字节 SHA-256 等于回执中登记的 `report_sha256`（防回收后替换报告）；(2) 回执包含宿主登记的 `review_run_id` 且覆盖全部 `required_roles`；(3) 报告内 `ncc-review-json` 的 `dispatch_id`、`book_id`、`chapter_seq`、`candidate_id`、`sha256`（完整 64 位）与 `verdict=="pass"`、`decidable>=min_decidable` 全部一致。**若宿主无法产生可核对的受管运行回执，禁止按独立审稿自动放行**，必须阻断并仅允许经授权作者显式执行留痕复核（`--author-reviewed --note "<复核依据>"`，写入 `book.json` 与 `oplog`）。
  - **Studio 数据库侧独立审核与硬伤否决权**：
    - 服务端在 [worker.py](../../../src/ncc_data/creation/worker.py) 为 `continuity`、`pulse`、`judge_secondary` 各自写入不可变 `Assessment`（服务端填 `scope_id`、`entity_id`、完整 64 位 `content_hash`、`dependency_version`、`policy_hash`、`capability_hash` 与来自冻结 `model_route` 的 `evaluator`，不信任客户端声明）。
    - 在 `route_candidate` 与 [worker_stages.py](../../../src/ncc_data/creation/worker_stages.py) `accept_task` 中强制：**只要 `continuity` 硬伤结论为 `fail`、`unknown` 或 `incomplete`，即使 `pulse` P1–P5 评分再高（例如 95 分且 `qualified`），也一律不得标 `qualified`、不得自动采用（`automatic=True` 必抛 `hard_gate`），亦不得跳过硬伤直接定稿**。
- **写前故事审要求与现有 `write`-only 外部候选工序的清晰边界**：
  - **草稿候选生成（`stages: ["write"]`）**：继续保留现有 `write`-only 显式工序作为快速起草候选入口，产出落入 `Job.result["candidates"]`（`state="waiting"`），服务端已禁止该工序走自动采用（[worker_stages.py](../../../src/ncc_data/creation/worker_stages.py) 强检 `not automatic`）。
  - **人工采用进草稿 vs 正式章定稿（`done`）**：作者可在 Studio 手动将 `write`-only 候选采用进章节正文（章节状态仍保持 `draft`，由作者承担审阅责任）；但章节要进入**正式定稿（CLI `complete` / Studio 标 `done` 或托管自动定稿）**，必须满足完整门槛——写前故事审通过（`scene review pass` / `plan_valid == True`）∧ `continuity` 硬伤通过（完整 64 位 SHA-256 绑定）∧ `pulse` P1–P5 达标或留痕作者选稿（关键章须 `chapter pick` 选定版本）。
- **受控 `legacy` 入口与存量历史兼容**：
  - 既有 `schema 4` 旧书中已 `done` 且正文未变（`current_sha == c["sha"]`）的 `legacy` 章节，维持 `status`/`check`/`export` 全部兼容，不强迫重审。
  - `--origin legacy` 从默认参数撤下，仅允许由 `ncc_state.py migrate` 自动标记或通过受控补录参数（`chapter add --origin legacy --legacy-reason "<来源说明>"`，强记 `oplog`）显式声明；AI 写作流（`ncc-write`）强制 `--origin ai`。
  - Studio 采用与工作副本导入（[workspace.py](../../../src/ncc_data/application/knowledge/workspace.py)）在章节 `data` 中持久化 `origin`（AI 采用写 `"ai"` 并绑定 `assessment_id`），投影回 `book.json` 时严禁把 AI 章节降级为 `"author"` 或 `"legacy"`。

#### 4. 可验收用例（并发与门禁反例/正例）

- **并发无丢状态**：两进程并发对同一书执行 `promise add` 与 `chapter mood` → 两者均持久化且 `oplog` 两条完整；模拟持锁进程被 `SIGKILL` 强杀 → 另一进程在超时内成功接锁无残留死锁；同一 `claims` 批重放两次 → 台账与事件无重复行。
- **定稿与独立审稿反例（必须全部拒绝）**：
  1. **空元数据**：`--report` 缺 `verdict`、`sha256`（或仅给 16 位短前缀）或 `decidable`（`< 0.8` 或 `None`）→ 拒绝；
  2. **续跑正文变化**：审稿后改动正文 1 字再调 `complete` → 完整 64 位 SHA-256 不匹配被拒；
  3. **关键章改选不同版本**：审稿报告绑定版本 A，作者 `chapter pick` 改选版本 B 后 `complete` → `candidate_id` 与 SHA-256 不匹配被拒，须重审版本 B；
  4. **错误 scope / 书 / 章号**：拿第 3 章或另一本书的通过报告去定稿第 4 章 → `book_id`/`chapter_seq` 失配被拒；
  5. **真实 `dispatch_id` 搭配假审稿会话或被替换报告反例**：使用真实 `review plan` 生成的 `dispatch_id`，但 (a) 报告内自填伪造 `review_run_id`/角色而受管派单回执中无宿主登记的独立 `review_run_id`，或 (b) 回收后替换/篡改审稿报告文件导致 `sha256(report_bytes) != receipt.report_sha256` → `cmd_complete` 全部拒绝（未带留痕作者复核不可放行）；
  6. **Studio `continuity=fail/unknown` 但 P1–P5 高分**：`pulse` 评 95 分但 `continuity` 为 `fail` 或 `unknown` → `route_candidate` 不得置 `qualified`，`accept_task(automatic=True)` 必抛 `hard_gate`；
  7. **来源降级绕过**：AI 章节改写 `origin="legacy"` 或经工作副本往返降级为 `"author"` 试图跳过 `quality_ready` → 拒绝。
- **正例兼容（必须放行）**：(1) 含完整 64 位 SHA-256、匹配经理受管回执（宿主登记 `review_run_id != draft_run_id` 且报告字节 `report_sha256` 一致，允许同模型独立 fresh 会话）、独立 `continuity` 通过与新鲜 `quality` 记录的 AI 新章定稿成功；(2) Studio `stages=["write"]` 候选可被作者手动采用至 `draft`，但须过故事审＋硬伤＋品质后方可 `done`；(3) 存量已 `done` 且正文未变的 `legacy` 旧章在 `status`/`export`/`check` 正常通过。

---

### 专题五：保持评测独立性的同模型创作收益评测设计（对应 R1-05、R2-04）

#### 1. 严格守住无模型评分边界

遵照 [skills/ncc-eval/SKILL.md](../../../skills/ncc-eval/SKILL.md) 与 [workflow/architecture.md](../../../workflow/architecture.md) 既有铁律：**`scripts/cli/ncc_eval.py` 与 [benchmark.py](../../../scripts/ncclib/evaluation/benchmark.py) 永不直接调用任何模型**，继续只做冻结出包、机械校验与确定性计分。

将验证拆成职责清晰的两层：
1. **编排与契约替身验证（`MockProvider` / 内存单元测试）**：仅用于证明状态机、字节隔离、权限撤回、预算裁剪与异常恢复，**绝不拿替身测试宣称创作质量提升**。
2. **独立外部集成运行器 + `ncc_eval` 计分（真实模型对比评测）**：由独立于 `ncc_eval.py` 的实验运行脚本（或经理独立派单）调用固定模型与参数生成盲稿和独立审稿报告，再交由既有 `ncc_eval.py bench` 与 `ncc_eval.py score` 计分，保证“评测尺子不依赖被评系统”。

#### 2. 区分“共同原始输入”与“各臂最终模型请求”及同模型防覆盖方案

- **严禁把两组有效模型请求强行固定成同一字节**：能力编译与铁律九隔离本身就是待测变量，因此必须拆开两层冻结对象：
  1. **共同冻结原始输入（`input_bundle_sha256`）**：同一章的 `{founding, settings/codex, outline, foreshadows, prior_chapters, chapter_objective}` 冻结为唯一原始快照，基线与候选必须从同一 `input_bundle_sha256` 出发；
  2. **各臂独立组装的最终模型请求（`arm_request_sha256`）**：
     - **基线臂（`baseline-v0`）**：由现行 `worker.py` + `gateway.py` 4 段提示词管线组装，记录其 `arm_request_sha256`；
     - **候选臂（`candidate-v1`）**：由能力编译器 + 铁律九隔离 + 机械预检闭环组装，记录其 `arm_request_sha256` 与 `capability_hash`。
- **解决 [benchmark.py](../../../scripts/ncclib/evaluation/benchmark.py) 单 `pack_sha` 绑定与 `--model` 键覆盖问题**：
  - 现行 `benchmark.py` 用单个 `pack_sha` 约束跨模型横评，且 `m["drafts"]` 直接以 `--model` 为键，同模型两臂直接 `bench add` 会互相覆盖。
  - **最小兼容适配方案（不破坏旧跨模型横评）**：
    - 外部试验目录（保存于本机忽略的证据目录下，按章组织）维护独立的 `trial-manifest.json`，记录 `{chapter_id, input_bundle_sha256, model_id, params, runs: [{arm_key, arm_id, run_idx, capability_hash, arm_request_sha256, draft_path, draft_sha256, tokens, latency_ms}]}`；
    - 登记到 `ncc_eval.py bench`（或切片 4 为 `bench` 增设可选 `--bundle-sha` / `--arm` 参数）时，统一使用复合不可变键 `arm_key = "<model_id>__<arm_id>__r<run_idx>"`（如 `modelA__baseline-v0__r1` 与 `modelA__candidate-v1__r1`），避免同模型多臂及多次重复相互覆盖；
    - `bench blind` 仍仅向盲评者（`pulse`、`reader` 与作者）输出匿名标签 `A`/`B`/`C`… 及纯正文，**绝不将 `arm_key`、`arm_id`、`model_id` 或 `capability_hash` 写入盲稿或评审上下文**。

#### 3. 基线 vs 候选样本、全分母统计口径与可执行放行门槛

- **样本覆盖**：
  - **二期/四期小样试验集（`N = 9` 章）**：3 个不同题材合成原创作样本 × 3 类章节——**开篇黄金章（3 章）**、**常规连载章（3 章）**、**关键兑现章（3 章）**；
  - **五期留出验证集（`N = 6` 章）**：未参与提示词调优的新题材样本，同样覆盖 **开篇（2 章）**、**常规（2 章）**、**关键兑现（2 章）**。
- **盲化、换序、重复生成配对约束与全分母核算**：
  - **初期配对约定（避免 [benchmark.py](../../../scripts/ncclib/evaluation/benchmark.py) `combinations` 串组）**：首期小样（`N = 9`）与留出集（`N = 6`）默认固定**每章每臂生成 1 稿**（每章恰 2 份盲稿：`baseline` vs `candidate`，经正反换序 `A vs B` 与 `B vs A` 比较，不一致记平局 `T`），重复次数（`runs = 3`）仅用于审稿判据稳定性复评。若后续扩展为每臂重复生成 `R` 轮，外部运行器必须严格按**同章、同轮次（`baseline_r{k}` vs `candidate_r{k}`）**成对送评，禁止将同臂不同轮或跨轮稿件全组合混入样本，并先将同章 `R` 轮结果多数票聚合为**一章一票**（无多数记平局）后再计入总分母 `N`；
  - 所有胜率统计均按**完整总样本分母 `N = W + T + L`**（`W` 候选胜、`T` 平局、`L` 候选负）如实列报，**禁止只报 `W / (W + L)` 掩盖大量平局**。
- **唯一自洽放行门槛（章节、切片表与工程回执统一口径）**：
  - **小样试验集（`N = 9`，开篇 / 常规 / 关键兑现三类各 3 章）**：
    1. **完整性**：报告回收率 100%（`missing == 0`），审稿 `decidable >= 0.8`；
    2. **总体收益与分桶底线（作者盲选裁决与独立 `pulse` 换序比较均须同时满足）**：总样本 `W >= 6 / 9`、`L == 0`、`T <= 3`（满足 `W + T + L = 9`，若 `T > 3` 判为“区分度不足 / inconclusive”不放行），且三类每类（`n = 3`）均须 `W_type >= 1`、`L_type == 0`；
    3. **硬底线与成本**：`continuity` 硬伤通过率不低于基线，未揭晓剧透 0 泄漏、毒点 0 触发、铁律九 0 越界；常规章相对基线总 Token 与端到端耗时倍率均 `<= 2.5×`。
  - **留出验证集（`N = 6`，开篇 / 常规 / 关键兑现三类各 2 章）**：
    1. **完整性**：100%（`missing == 0`），`decidable >= 0.8`；
    2. **总体收益与分桶底线（作者盲选与独立 `pulse` 统一同一套规则）**：总样本 `W >= 4 / 6`、`L == 0`、`T <= 2`（满足 `W + T + L = 6`），且三类每类（`n = 2`）均须 `W_type >= 1`、`L_type == 0`（零分桶负场）；
    3. **硬底线与成本**：同小样试验集。
- **不达标处置与职责边界**：
  - 任一门槛（完整性、平局上限、分桶底线、硬伤/剧透底线或成本倍率）未达标即判定 `hold / iterate`，禁止默认切换生产管线，按错误分类（简报过载 / 角色提示冲突 / 裁剪失真）定位复测。
  - 由开发者/执行代理运行冻结包与汇总脱敏日志，由作者执行盲选裁决；试验合成语料与报告仅留存本机忽略证据目录，绝不使用真实私有书稿；在实测完成前所有创作收益均标“待实测验证”。

---

### 三、分阶段切片实施路线（对应 R1-06）

首片优先闭环 **P0 写手模型真实输入隔离 + 伏笔往返语义**（二者强依赖：只有伏笔 `planned`/`planted`/`revealed` 与多卷章序往返准确，写手包才能可靠决定何时屏蔽未埋设伏笔、何时注入明面伪装、何时放行当章揭晓）。同时将**行为不变的静态代码整理**与**允许作者覆盖机械判据的规则变更**严格拆在不同切片。

| 切片 | 精确范围 | 前置条件 | 兼容与失败停机 | 可验收条件 | 回滚方案 |
|---|---|---|---|---|---|
| **切片 1（P0 首片，分 1a→1b 子批）：伏笔可靠往返与写手字节/任务权限隔离** | **子批 1a（伏笔安全基线）**：[workspace_sync.py](../../../src/ncc_data/application/knowledge/workspace_sync.py)、[studio_catalog.py](../../../src/ncc_data/domain/studio_catalog.py)、[definitions.py](../../../src/ncc_data/domain/definitions.py)、[studio.py](../../../src/ncc_data/api/routes/studio.py)、[workspace.py](../../../src/ncc_data/application/knowledge/workspace.py)、[ledgers.py](../../../scripts/ncclib/narrative/ledgers.py)、[scenes.py](../../../scripts/ncclib/narrative/scenes.py)；**子批 1b（写手字节与任务权限闭环）**：[worker.py](../../../src/ncc_data/creation/worker.py)、[gateway.py](../../../src/ncc_data/creation/gateway.py)、[service.py](../../../src/ncc_data/application/service.py)（任务序列化、旧任务核查与恢复控制）、[creation.py](../../../src/ncc_data/api/routes/creation.py)、[worker_stages.py](../../../src/ncc_data/creation/worker_stages.py)（`accept_task` 实时鉴权） | 完成本轮设计独立复审与作者切片 1 授权；验证 `ncc-dev` DB 连通；**1a 未全绿不启动 1b** | 保持 5 工序 API 与旧 `book.json` 可读；缺独立证据的旧埋设/旧回收章保留原值标 `unknown`/`resolve_unverified` 按未公开过滤；上线前无 `frozen_inputs` 旧任务不可核实时仅给安全元数据禁续跑/采用；**任一金丝雀泄漏、旧合成 `created_ch=1` 或旧合成 `resolved_ch` 误放真相、目标有 `secret` 权但失外部引用权泄衍生结果、或选段基线漂移立即停机** | 专题一 5 组伏笔合成用例（含旧合成 `created_ch=1`、真第 1 章 vs 仅登记、旧桥接合成 `resolved_ch`、遗失章 ID、调序重跑）全绿；专题二 6 组用例（含无 `frozen_inputs` 旧任务与目标有 `secret` 但失外部引用权衍生脱敏）全绿；`tests/unit` 与 `tests/backend` 对应回归通过 | 回滚 1b 或 1a 代码时，**须同步关闭受影响的模型出站任务或伏笔同步/读取入口直至兼容安全版本上线，严禁恢复已确认的原始透传路径**；不涉及 DB DDL |
| **切片 2：能力编译器、角色独立评审路由与静态资产并源（行为不变）** | 新增编译脚本于 `scripts/dev/builders/`、编译产物于 `src/ncc_shared/resources/`（接入 [pyproject.toml](../../../pyproject.toml) wheel 检查）、`src/ncc_shared/quality/`（静态抽取现有机械检查，**不改规则判据与覆盖范围**）、[worker.py](../../../src/ncc_data/creation/worker.py)/[gateway.py](../../../src/ncc_data/creation/gateway.py)/[worker_stages.py](../../../src/ncc_data/creation/worker_stages.py)（`continuity`/`pulse` 独立子步、`continuity=fail/unknown` 否决自动采用、`capability_hash` 冻结）、[service.py](../../../src/ncc_data/application/service.py)（任务 API 兼容投影）、[studio_catalog.py](../../../src/ncc_data/domain/studio_catalog.py)（7 母本并源与卡片可见性）、`plight`/`units` 双向同步与三本账只读投影 | 切片 1 全绿验收；经 `sdlc-workflow` 完成架构、产品与数据契约评审且无未解 `major` | 严格兼容现有 5 工序（含 `write`-only 候选）、HTTP 与 CLI OAuth 路由、`catalog_payload()` 字段；`capability_hash` 变化返 `409`；**不改任何机械阈值或正则，若现有 `ncc_eval.py mech` 或 `tests/unit` 有差异立即停机** | `build_registry.py --check`、`build_docs.py --check`、`check_plugin.py -v`、wheel 安装加载测试通过；`continuity=fail/unknown`＋P1–P5 高分必阻断自动采用；`plight`/`units` 双向与三本账只读投影权限测试通过 | 特性开关仅回退多角色提示词模板，**严禁关闭或绕过切片 1 的字节白名单隔离与发送前闸门**；不动已存 `Assessment` |
| **切片 3：文件并发锁、写手包精确匹配裁剪与定稿完整证据门禁** | [core.py](../../../scripts/ncclib/foundation/core.py)（跨平台 `book.lock` + 事务 journal + 幂等键）、[scenes.py](../../../scripts/ncclib/narrative/scenes.py)（精确实体/别名匹配 + `PACK_BUDGET` `compressible` 实裁）、[book.py](../../../scripts/ncclib/narrative/book.py) & [parsers/book.py](../../../scripts/ncclib/cli/parsers/book.py) & [workspace.py](../../../src/ncc_data/application/knowledge/workspace.py)（`ncc-review-json` 完整 64 位 SHA-256、经理受管 `dispatch_id` 独立性绑定、受控 `legacy` 入口、保留 AI 章节 `origin`） | 作者确认新章 `origin` 与独立审稿复核口径；切片 1 验收通过 | 存量 `done` 且正文未变旧书 `legacy` 章免重审，旧 Markdown 报告仅兼容历史只读不放行新章缺完整 SHA/缺独立性；**若任一合法旧书兼容用例回归失败立即停机** | 并发双写/强杀恢复/重放幂等用例全绿；`cmd_pack` 超 12k 字自动裁剪 `compressible` 且保留 `protected` 与前章结尾；专题四 7 组反例全拦、3 组正例放行 | 还原切片 3 脚本改动；`.ncc/book.lock`、`.ncc/tx-journal.json` 与 `.ncc/审查派单/` 为临时工作件，回滚无数据残留 |
| **切片 4：规则进化扩容、角色预算治理与同模型小样创作评测（需规则确认）** | 先扩充 [mechanical.json](../../../eval/mechanical.json) 与 `eval/anchors/` 覆盖 `BLOCK_PATTERNS`/`HIGH_RISK_PATTERNS`/`LEVEL2_DENSITY_WORDS`/`SUMMARY_PATTERNS` 及白金对抗样本（对照 [benchmark.py](../../../scripts/ncclib/evaluation/benchmark.py) `gate_cases`/`anchor_findings` 核对覆盖）；再按作者确认将规则迁入 [rules.json](../../../workflow/registry/rules.json) 与 `evolution.keys`；瘦身 [worldbuilder.md](../../../agents/worldbuilder.md) 与升级 [check_plugin.py](../../../scripts/dev/checkers/check_plugin.py) 二级跳转预算检查；隔离验证 `writer`/`editor` `claims[]` 写账收敛；在 `benchmark.py` / 外部运行器落地 `input_bundle_sha256`＋`arm_key`（首期每章每臂 1 稿、复评重复；若扩展多轮则同章同轮配对并先聚为一章一票）执行 `N=9` 小样盲评 | 切片 2 与切片 3 稳定；作者逐项确认规则候选与写账边界调整 | 所有规则改动先在临时隔离副本跑 `ncc_eval.py gate` 与锚定回归，未获作者签字绝不并入 `workflow/registry/`；**若小样不满足 `W>=6/9`、`L==0`、`T<=3`、每类 `W_type>=1, L_type==0` 或硬伤/成本约束立即停机** | 新增机械正负样本全被 `gate` 捕获；`worldbuilder` 与 `manager:new` 静态读取回落安全线；`N=9` 小样 100% 回收且作者裁决与 `pulse` 均满足唯一全分母门槛 | 隔离分支直接丢弃或回退规则分片＋重建视图；作者进化覆盖层支持 `evolve revert` |
| **切片 5：前端向导化、长篇混合召回与留出评测** | `apps/management-web/src/features/blueprint/`（S0/S1 向导与沙盘预警）、`creation/`（`reader-now`、机械预检徽标、可选 `reader` 盲读）、[memory.py](../../../scripts/ncclib/assets/memory.py)（别名＋BM25 混合召回）、`N=6` 留出集盲评与浏览器验收套件 | 切片 2–4 验收通过；作者确认 Web 向导范围（S0/S1 还是聚焦 S2/S3） | 保留现有手写表单与单步快写入口作为默认可用路径，不强加日常审批弹窗；**留出集未达作者与 `pulse` 统一门槛（`W>=4/6`、`L==0`、`T<=2`、每类 `W_type>=1, L_type==0`）或浏览器核心路径回归即停机** | 浏览器回归套件全绿；`Founding` 到首章闭环可无报错走通；长篇合成召回准确率优于旧二字匹配；留出集零负场无分桶退化 | 前端组件按特性开关降级回原有静态表单；后端混合召回保留旧检索回退路径 |

---

## 四、治理边界与回滚总则

1. **数据库与配置红线**：全方案严格保持既有 Dynaconf 配置装配与唯一 `ncc-pro` / `ncc-dev` 双库连接，不新建随机数据库、不猜测凭据；一期至三期核心改造均不强依赖新增 PostgreSQL 表。
2. **开发流程与工程职责衔接**：本轮已完成设计与验证阶段的工程影响声明（`product`、`interaction`、`architecture`、`data`）与四项工程设计职责核验，相关活动任务记录与设计评审证据保留在本机忽略的 `docs/tasks/` 与 `docs/evidence/` 中，不随公开文档分发；进入任一切片实现前，配合 `sdlc-workflow` 按实际代码范围刷新任务记录与候选指纹。
3. **证据真实性**：在切片 4 实测盲评完成前，本方案不将任何 AI 创作质量提升描述为已证实结论；所有依赖本机 PostgreSQL（`ncc-dev`）的集成与桥接验证均在数据库可达环境下实测后再标通过。
