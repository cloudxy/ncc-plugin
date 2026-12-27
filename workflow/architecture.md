# NCC 架构

五层决策 · 三本账 · 四循环 · 读者模型 · 引导层 · 白金连载引擎。**下限靠铁律，上限靠白金连载引擎，直觉与拍板靠出品人（作者）。**本文件说明当前架构与实现边界，机器可读契约由 [registry 分片](registry/) 维护，[registry.json](registry.json) 是可校验的兼容生成视图，执行方法由各技能及其参考文档定义。

## 创作前准备（可独立、可重入）

`ncc-prepare` 支持资料与设定各自的整理、完善、创建，可处理既有库，也可从主题或想法开始。它先于书项目定位运行，不要求 book.json、书魂或现成剧情。通用资产的目标是覆盖与复用，进入某部作品时才按本书需要选用。

`scripts/cli/ncc_prepare.py` 直接读取注册表的 preparation 契约；准备目录的 prepare.json 是目标、成果元数据、采用决定、问题与检查的源头，成果 Markdown 是内容源。来源索引与交接文档由脚本生成，历史单独保存。原始资料默认只读，书项目 schema 不变；不接管外部写作状态。

模型负责整理、查证、创造、关系与语义检查，脚本负责来源定位、版本、依赖和检查新鲜度。准备检查只覆盖声明的范围，不替代下文 G0–G5。进入书项目的素材、设定与数值按现有分工接入，完整准备成果不直接给写手。六类过程与脚本边界见[准备设计](../docs/designs/preparation/preparation-design.md)，执行入口见 [../skills/ncc-prepare/SKILL.md](../skills/ncc-prepare/SKILL.md)。

## 一、五层决策（按可逆度）

| 层 | 内容 | 谁决定 | 怎么改 | 读者信号 |
|---|---|---|---|---|
| L0 书魂 | 书魂四问、类型契约、毒点、终局 | 作者 | G0 书魂闸；开书后只能在卷间闸提变更提议 | 不直接影响 |
| L1 骨架 | 力量体系、地图、势力、暗线、各卷走向 | 作者＋worldbuilder/outliner | G1/G2；冻结后走变更提议，卷间闸拍板 | 经卷复盘间接影响 |
| L2 单元 | 10–40 章的剧情单元 | 作者＋经理 | 滚动窗更新 | 可以 |
| L3 章 | 章纲、场景、钩子 | writer | 章循环 | 可以 |
| L4 文字 | 句子、对话、描写 | writer＋editor | 随时 | 可以 |

**上层约束下层；下层只能提议改上层。** 变更提议格式（经理写入 `00-策划/变更提议.md` 并呈给对应决定人）：

```markdown
## CP-0001（提议层：L1｜提议人：continuity｜第 42 章）
- 改什么：<条目与原文>
- 为什么：<正文证据或读者信号>
- 影响：<已发布章节、承诺台账条目、需复评的章>
- 推荐处置：<按 guidance.md 给推荐与备选>
- 决定：<作者原话｜日期>
```

v0.1 的 `revise-settings` 意图并入此流程：冻结后的设定改动一律走变更提议，留状态事件、标记受影响章节待复评。

## 二、三本账

| 账 | 文件 | 工具 | 回答 |
|---|---|---|---|
| 承诺账 | `06-台账/承诺台账.json` | `ncc_state.py promise` | 我们欠读者什么（伏笔、悬念、爽点欠账、人物弧、感情线、卷目标、期权、暂定决策） |
| 知情账 | `06-台账/知情台账.json`＋设定词典"读者已知／完整真相"栏 | `ncc_state.py know` | 谁知道什么 |
| 世界账 | `06-台账/状态事件.json`、`06-台账/知识台账.json`、`01-设定/` | `ncc_state.py fact`；状态事件由写手回写 | 世界此刻什么样 |

规则：
- **水章**：一章既没建立、推进，也没兑现任何读者向承诺（期权、暂定决策不算）→ `check_chapter.py` 判不过。
- 高强度承诺逾期 → `status` 报警；承诺作废必须写补偿（`promise drop --compensation`）。
- 期权：低成本埋下的含义开放细节，不计逾期；兑现了的改记为伏笔。
- 知情账三规则：打脸前提是读者知道而在场者不知道；反转前提是线索公平；限知视角不泄露视角人物不知道的信息。
- 知识台账：同一事实前后不一致时 `fact set` 拒绝写入，剧情内合理变化须 `--override` 并在正文交代。

## 三、四循环

| 循环 | 频率 | v0.2 状态 |
|---|---|---|
| 章循环 | 每章 | 已有（ncc-write）；v0.2 加读者此刻、水章检测、三本账回写；v0.3 加场景卡与故事审、写作简报、关键章比选 |
| 单元循环 | 10–40 章 | `unit open/close`＋`report unit`；作者集中确认暂定决策、选下一单元走向（loops.md 的"单元循环"） |
| 卷循环 | 每卷 | `volume end`＋`report volume`＋G4：承诺盘点、书魂检验、数据归因、变更提议（loops.md 的"卷循环"） |
| 书循环 | 每本书 | 收束（finale.md，G5）后写全书复盘与跨书技艺库（loops.md 的"书循环"） |

## 四、读者模型

`ncc_state.py reader-now <书目录> <章号>` 由三本账生成"读者此刻"：知道什么（信息差）、在等什么（强度最高的开放承诺）、情绪在哪（近几章压抑／释放）、可能腻了什么（同型钩子、同型爽点）、到期提醒。它进上下文包的 protected 层。

## 五、引导层

见 `skills/ncc/references/guidance.md`：七步协议、问题卡格式、经验分档、S0–S1 决策点、一句话入口，以及与"执行阶段禁停顿"的关系。

## 六、阶段与闸门（D10）

| 阶段 | registry ID | book.json stage | 闸门 |
|---|---|---|---|
| S0 立书 | S0-founding | founding | G0-soul |
| S1 立骨 | S1-skeleton | settings → outline | G1-settings-frozen、G2-outline-frozen |
| S2 开篇 | S2-opening | opening | G3-opening-accepted |
| S3 连载 | S3-serial | serial | G-chapter |
| S4 卷复盘 | S4-volume | volume | G4-volume |
| S5 收束 | S5-finale | finale → finished | G5-finale |

v0.1 书用 `ncc_state.py migrate` 升级：`ideation→founding`、`golden→opening`、`golden_accepted→opening_accepted`、伏笔台账迁入承诺台账（原文件保留），并补一个待填的书魂闸。

## 七、审稿：三层评价（D13，调整 D11）

八个类别（连贯逻辑、角色关系、情节承诺、节奏爽点、文风表达、正典一致、契约、底蕴）保留为检查项分类，不再合成 100 分：

| 层 | 审什么 | 谁审 | 输出 |
|---|---|---|---|
| 硬伤层 | 可验证的对错：一致性、承诺、场景卡是否落地、知情越权、毒点与签约点、底蕴（知识点是否写对、有无出处） | continuity＋pulse＋脚本 | 通过／不通过 |
| 故事层 | 场景卡：翻转、两难、目标情感、风险升级 | story-editor（关键章作者过目） | 通过／退回（正文之前） |
| 品质层 | 当前成果的质量 | P1–P5证据评分；关键章另做成对比较、读者记忆测试与作者选定 | 分项、总分与理由，独立于硬伤和权限 |

章定稿闸 ＝ 硬伤层通过 ∧ 场景卡已过故事审且未改动 ∧（关键章）作者已选定 ∧ SHA 一致。依据：大模型给创意写作打绝对分与专家相关性接近零（TTCW，CHI 2024）；多个模型彼此一致而不与读者一致（2026 预印本）。

## 八、上限引擎（D12，v0.3）

| 部件 | 落地 |
|---|---|
| U1 作者种子 | `00-策划/作者种子.md`；guidance 的"作者种子"：推荐标明源自哪条种子 |
| U2 人物引擎 | `skills/ncc-new/references/character.md`；角色采访；主角弧光（`soul --arc`）；`gate settings` 查人物卡 |
| U3 场景层 | `skills/ncc-write/references/scene-card.md`；`scene check/review`；没过故事审不能开写、不能定稿 |
| 写作简报 | `skills/ncc-write/references/writing-brief.md`；写手包不放审稿清单与书魂原文 |
| U4 发散—收敛 | 关键节拍写 2–3 版（`04-正文/_versions/`）→ 成对比较 → 作者 `chapter pick` |
| U5 情感设计 | `chapter mood` 压／放／平＋情绪色（`--colors`）；"失去"记状态事件；reader-now 提示同色重复 |
| U6 经典性元素 | 承诺类型"名场面""母题"；书魂不进写手提示 |
| U7 发展编辑 | `agents/story-editor.md` |
| 写作模式（D15） | `mode` 建筑师／园丁／混合；`gate outline` 按模式检查 |

## 九、循环、收束与作者（M3，v0.4）

| 部件 | 落地 |
|---|---|
| 四循环 | `skills/ncc/references/loops.md`；`unit`、`volume`、`report`；读者数据回流与模拟读者校准（`feedback`） |
| 收束 | `skills/ncc/references/finale.md`；`finale begin`＋`report finale`＋G5 |
| 创作宪法 | `skills/ncc/references/craft-canon.md`：文风诊断八问与放行机制、主体性四问、杂学四通道、文论锚点（写手不读） |
| 机械检查分级 | `check_chapter.py`：五星句式出现即改，其余高危句式与一级词合计限额，二级词只告警，句长起伏只作参考；`03-文风/放行清单.md` |
| 作者可持续 | `skills/ncc/references/sustain.md`：存稿线（`chapter publish`）与保更模式、倦怠信号、噪音隔离、卡文协议 |
| 团队 | `skills/ncc/references/team.md`：`team set`；`NCC_ACTOR`＋操作日志 |

## 十、减重（D16–D18，v0.4.1）

常规章约占八成，按"价值配得上成本"重排：

| 改动 | 做法 | 常规章角色调用 |
|---|---|---|
| 场景卡小批量 | `scene next` 给范围（每批章数见 `skills/ncc/references/book-layout.md` 的"词表"），outliner 一次写、story-editor 一次审（顺带看跨章的升级与重复） | 2 → 约 0.7 |
| 硬伤审合并 | 常规章只派 continuity（含毒点）；`review plan` 判断是否加 pulse（兑现章、关键章、开篇） | 2 → 1 |
| 复审只看改动 | `review delta` 列出快照之后改动的段落，原审稿人只复审这些 | 返工 3 → 2 |
| 写手包脚本组装 | `pack` 按固定顺序组装，审稿文件与书魂原文进不去 | 经理手工 → 0 |

合计：常规章顺利时从 5 次降到约 2.7 次，返工一轮从 8 次降到约 4.7 次；一致性审查、脚本检查、关键章流程不减。

## 十一、底蕴层（M4，v0.5）

**剧情在先，知识随场景来（D3）**；按减重原则按需调用：

| 环节 | 落地 |
|---|---|
| 底蕴卡库 | `skills/ncc/references/domains/`：24 张卡＋README（谁读卡、触发方式、清单格式、场景—学科对照、四通道、45 门学科映射、题材常涉及学科） |
| 触发 | outliner 在场景卡加"知识：…"一栏；`knowledge plan` 判断一批要不要派 scholar（一批最多一次，没有就零成本） |
| scholar | `agents/scholar.md`：本章知识点清单（知识点｜学科｜写成什么｜来源｜状态），核实过的数据进知识台账；立骨时核对设定运转规律 |
| 写手拿什么 | 只拿清单的"写成什么"（待核项附宁缺提示），不拿卡、不拿来源——卡里的典型硬伤与诊断问句是审稿判据（铁律 9） |
| 定稿拦截 | 场景卡标了知识而清单缺失或不合格的章，`complete` 拒绝 |
| 硬伤层 | continuity 按清单与卡核对；`check_chapter.py` 提醒时代错置词（`era` 为古代类时）、敬称谦称用反、月相与日期不符，列出本章用到的知识台账条目 |
| 作者修为 | `study` 登记一书一深学；单元底稿列待核知识点；卷底稿按学科统计知识点、待核与出戏点（`feedback --kind 出戏`），给补学清单（`domains/reading-list.md`） |


## 十二、素材层与作者资产（M5，v0.6）

**艺术源于生活**：AI 只有书里读来的二手经验，作者有生活。素材层把作者的生活经验送到合适的场景里，同时把作者自有的写作资产接进判据。

| 部件 | 落地 |
|---|---|
| 素材流（M5-1） | `skills/ncc-new/references/material.md`；`素材/<八域>/M-NNNN.md`（跨书 `{book_root}/_作者/素材/`）；必填三项：来源、内容、可用处；`material add/list/check` |
| 素材进场景 | 场景卡写"素材：M-NNNN"（`scene check` 查编号）；`pack` 带内容与可用处、不带来源；转述、传闻、拆书三类附提示（脱敏、只当人物说法、只借写法） |
| 素材回顾 | 单元与卷复盘底稿列出本段用到的素材与从未用过的素材 |
| 作者资产（M5-2） | novel_guide「12 代入感」「13 规避点」整理成判据（`review-domains.md` 的"代入感与规避点"）：长段、长句、对白流进 `check_chapter.py`（只告警）；低潮不过章进硬伤层；主角在场、章尾落点进故事审清单；标志细节进人物卡；新手档推荐偏稳进 guidance |
| 小说底盘 | `ncc.config.yaml` 的 `setting_base_candidates`；worldbuilder 只读内容文件、标 `底盘:` 来源、改成只对本书有效 |
| 拆书逆向夹校（M5-3） | 拆书新增质感细节样本、机制因果链样本、对标书的书魂与契约；与作者素材互校：事实以亲历和文献为准，写法可以借 |
| 不合理却存在（M5-4） | 世界观圣经"社会洞察"清单加一栏"对应书魂'世界的不公'哪一面"；`gate settings` 查这一节不为空 |

素材卡不设闸门：它是作者的生活笔记，门槛一高就没人记。

## 十三、学习与嗓音层（M6，v0.7）

系统要越写越懂这个作者、这些读者：写手的声音向作者靠，模拟读者向真实读者靠，推荐向作者的口味靠，下一本书站在上一本书的经验上。

| 部件 | 落地 |
|---|---|
| 文风指纹（M6-1） | `ncc_state.py style`：开书时用作者旧文（≥1 万字），没有就第 1 章定稿后反推；数字指纹 `03-文风/文风指纹.json` 只给审稿与 `check_chapter.py`（漂移提醒）；`文风基准.md` 只放语感、校准段、负面清单，进写手包——写手看到的是作者的声音，不是要凑的数字（铁律 9）；G3 查 |
| 读者画像（M6-2） | `skills/ncc-review/references/reader-personas.md`：目标读者、老白、小白、懂行读者；开篇至少 2 个画像（G3 查）；`feedback add --persona` 登记、`heat` 合成弃读热力；"我在等什么"与 `reader-now` 对照，校验承诺台账；校准备注按画像记 |
| 偏好演化（M6-3） | `ncc_state.py pref`：权重按半衰期衰减（默认 180 天），作者确认重新计时；否决降权、记原因、不首推，改主意自动撤销；雷点是硬约束；旧格式自动迁移；`init` 记 creationHistory |
| 技艺库回灌（M6-4） | 完本 `craft init` 生成条目模板（G5 查条目表不为空）；新书 `craft read` 按题材、主契约、弧光、写作模式挑相关条目写 `00-策划/技艺库摘录.md`（G0 查）；推荐理由排序：作者种子 > 技艺库 > 题材常规 |

## 十四、评测、仪表盘、横评与导出（M7，v1.0）

计划里 M7 的触发条件是"M1–M6 各跑通至少一本书"；作者 2026-10-01 指示提前完成。所以评测工具先于实书数据就位——它们正是让第一本书跑起来之后，能量出"哪里不灵"的尺子。

| 部件 | 落地 |
|---|---|
| ncc-eval：判据层回归 | `skills/ncc-eval/SKILL.md`、`scripts/cli/ncc_eval.py`、`eval/anchors/`（6 章：底蕴 3、连贯 1、承诺 1、干净对照 1）；`mech` 机械层回归（进自测）；`prepare` 生成不含答案的 continuity 派单包、`score` 算检出率、定级到位、结论准确率、干净章误报、多次稳定性 |
| 模型横评 | `ncc_eval.py bench`：冻结写手包 SHA（包变了拒绝登记）→ 各模型同包写一版 → 盲稿 A/B/C → pulse 成对比较（交换顺序）→ 揭盲算胜率；附机械指标 |
| 多书仪表盘 | `ncc_state.py dashboard`：各书阶段、进度、存稿、承诺开放与逾期、暂定决策、书魂状态；承诺热力图（每格 N 章里建立、推进、兑现的次数），可出离线网页 |
| 导出链 | `ncc_state.py export`：md／txt 合稿、EPUB 3（附 NCX）；只收已定稿的章，去掉修订注记与分隔线，正文转义 |

脚本都不调用模型：评测与横评的派单由经理完成，脚本只负责出包、收报告、打分——评测本身不能依赖被评的东西。

## 十五、借鉴 oh-story 第一组（v1.1）

2026-10-01 对作者本机的 oh-story v0.8.4（MIT）做了一次深度梳理，按作者选定的方案 A，先改试书前就会碰到的四件事；其余借鉴项等试书数据再定。

| 部件 | 落地 |
|---|---|
| 欠字不补 | `check_chapter.py` 字数不在区间返回 needs_decision（退出码 3），不让写手补写；`chapter length --accept [--tentative] [--force]`、`--compressed`；本章区间可在场景卡写"字数范围：A-B"；写手分两段写，前半段后 `words` 量一次；单元底稿列出已收下的不在区间的章 |
| 情绪不默认译成身体小动作 | 写作简报固定提示、chapter-loop、writing-brief、writer 角色改写；`check_chapter.py` 对身体小动作标注情绪 ≥3 处告警（依据：oh-story craft-stock-reaction 对照实验） |
| 退化与元信息 | 复读、截断、占位与拒绝语、叙述里的纯工程词必须修；叙述里的"本章、伏笔、读者"等词、台词里的工程词、场景卡原句照搬只告警；放行清单同样生效 |
| 面向作者的汇报 | 经理技能新增一节规范与四个模板：只讲写了什么、要你定什么、下一步；不出现命令、字段名、孤零零的编号；技术信息只在最后一行 |

## 十六、信息架构七律（v2.0–2.1）

原则全文见 `workflow/principles.md`，书项目的落地见 `skills/ncc/references/book-state.md` 的"信息地图"。A1 先改书项目：

| 改了什么 | 落地 |
|---|---|
| 书魂、契约、目标读者 | 只在 `book.json`；`author-intent.md` 改为 `render` 生成的视图（雷点从偏好带入），书魂闸不再查手写文件 |
| 作者否决过的推荐 | 只在偏好文件；经理记忆不再记 |
| 数据 | 只在知识台账；世界观圣经写台账的键，`check` 提醒圣经里的具体数字 |
| 承诺 | 只在承诺台账；名场面、母题清单在生成的 `06-台账/承诺台账.md`；大纲引用编号 |
| 作者种子与素材卡 | 种子不再复制成卡 |
| 续写状态卡 | `chapter end` 记每章结束时的时间、地点、下一章要接的事；`current-focus.md` 由它与场景卡、台账生成；写手包的"前情"从源头现算，不读视图 |
| 状态事件 | 只经 `event add` 追加；`book.json` 记指纹，`check` 查历史有没有被改写 |
| 复盘 | `report … --write` 把数据写进可刷新的生成区块，判断写在区块外；关单元与闸门只看区块外，还有"（待填）"不放行 |
| 派生数据 | 承诺汇总不再存进 `book.json`，用时现算 |
| 布局 | 作者资产收进 `{书库}/_作者/`；机器工作件收进 `.ncc/`；读者反馈移到 `05-审稿/`；新书模板 `templates/book.json` 与 `templates/author-intent.md` 删除（与建书代码、视图重复） |
| 迁移 | 书项目 schema 2 → 3，`migrate` 自动搬家，手写过的旧视图移到 `.ncc/迁移备份/` |

A2 再改插件自己：

| 改了什么 | 落地 |
|---|---|
| 词表与目录布局 | 注册表新增 `vocab`（承诺类型、情绪色、签约点、每批章数等 28 张）与 `layout`（书项目里每个文件的位置、类别、是什么、谁写、在哪看）；`scripts/ncclib/foundation/core.py` 从注册表读，模块里不再写死路径与取值；命令帮助里的取值也由词表填 |
| 生成的文档 | `scripts/dev/builders/build_docs.py`：书项目的信息地图与视图清单、`book-layout.md`（目录契约与词表，整份生成）、阶段图的三张表、经理技能的铁律、agents 与 commands 的 frontmatter、README 版本行；`--check` 进自测 |
| 状态脚本分模块 | `ncc_state.py` 只做入口，实现按领域分在 `ncclib/`：core → ledgers、materials、learning → scenes → views → loops、delivery → book → cli，依赖单向 |
| 规则只讲一次 | 每条规则有一个家，别处一句话指过去：铁律 9 的清单与理由在 `writing-brief.md` 的"不进写手上下文的东西"；禁停顿在 guidance；字数的处理在 ncc-write 的"Step 5 — 机械检查" |
| 按名称引用 | 文档之间写 某文件 的"标题"，不写章节序号；`scripts/dev/checkers/check_plugin.py` 查序号并查标题存在 |
| 版本权威来源 | 权威来源为 `.zcode-plugin/plugin.json`，五份打包/市场清单的分发字段由检查器校验；文档标题与脚本说明不写版本 |
| 读取上限 | 注册表 `load_budget`：每个角色每次调用读的规则文件与上限（子代理 2 万、经理 3.5 万非空白字符）；`check_plugin.py` 统计并查 agents 里要读的文件都已列入 |

## 十七、记忆、设定类目、拆书学法与自进化（M8–M11，v3.0）

设计与取舍见 `docs/designs/memory/memory-evolution-design.md`。作者 2026-10-01 定了三条：子代理按角色切片继承会话、不全量继承；记忆自动积累，规则改动设闸门；先审设计稿再实现。状态脚本的模块依赖随之变为：core → ledgers、materials、learning、memory、settings、decon → techniques → scenes → views → loops、delivery、evolve → book → cli。

| 部件 | 落地 |
|---|---|
| 角色记忆（M8） | `scripts/ncclib/assets/memory.py`；书目录 `memory/<角色>.json` 是源头、`.md` 是生成的视图；跨书记忆在 `{书库}/_作者/记忆/`；`.ncc/记忆日志.jsonl` 只追加；`memory add/reinforce/edit/merge/archive/restore/promote/list/consolidate`。门槛、上限、各角色记什么在注册表 `memory`；写手与 editor 的记忆写入时查审稿判据词与书魂原文；作者偏好仍只在 `pref` |
| 会话交接卡（M8） | `.ncc/交接/会话.jsonl` 只追加；`handoff add/list/close`；按注册表 `handoff.visibility` 切给各角色，continuity、pulse、reader 不拿；交接卡是过渡，决定要落进源头后关掉 |
| 派单头（M8） | `brief`：写手以外的角色由脚本组装派单头到 `.ncc/派单/`（本角色记忆、跨书经验、交接切片、技法参考）；写手包多"本书经验""作者刚说的"两节，组装时再查一遍判据词 |
| 检索（M8） | `recall`：记忆、记忆日志、交接、场景卡、审稿与复盘报告、台账的全文检索，`--role` 按可见范围过滤来源 |
| 设定类目（M10） | `scripts/ncclib/assets/settings.py`；注册表 `setting_categories`（首批 16 类，各带字段模板）；`setting catalog/use/new/none/drop/add/list/check`；本书的选择在 `book.json` 的 `setting_categories`，卡在 `01-设定/类目/`；`gate settings` 查研判做了没有、选用的类目有没有卡、必填字段 |
| 拆书脚本支撑（M9） | `scripts/ncclib/deconstruction/facade.py` 保留兼容接口，`scripts/ncclib/deconstruction/` 承载有限契约、索引、计划与派单、可信入库恢复、分层统计及 L3 转化；新增 `decon plan/packet/ingest`，旧入口继续可读 legacy。全书、连续范围与样本报告分开，场次参照只留拆书库。契约与验收依据见[拆书方案](../docs/designs/deconstruction/upgrade.md)，当前测试状态见实施任务 |
| 技法库（M9） | `scripts/ncclib/deconstruction/techniques.py`；`{书库}/_作者/技法库/<类别>/T-NNNN.md`；`technique add/check/list/match/result/retire/restore`；状态由证据数与使用结果推出（使用记录只追加）；卡片和原文连续重合超过上限拒绝写入；按角色可见（注册表 `techniques.per_role`），审稿与 reader 不拿；场景卡"技法："引用，`unit close` 自动结算好坏 |
| 自进化（M11） | `scripts/ncclib/assets/evolve.py`；四档在注册表 `evolution`；规则改动写进作者覆盖层 `{书库}/_作者/进化/覆盖.json`（插件默认 < 书库配置 < 作者覆盖 < 本书配置），提议日志只追加；`evolve propose/eval/apply/reject/revert/list/rules/scan`；`ncc_eval.py gate` 当闸门（改动前后各跑一遍锚定章，变差就拒绝），`ncc_eval.py anchor new` 让漏检变锚定章；章节检查的阈值默认值与一级词、时代错置词两份词表挪进注册表 |
| 迁移 | 书项目 schema 3 → 4：`migrate` 补 `setting_categories`、`benchmarks` 字段，手写的 `memory/<角色>.md` 转成条目（原文件移到迁移备份） |

## 通用素材库治理

准备入口对“治理全库、建立标准结构、整理混杂内容和方便写作调用”加载素材库方法。curator 加入专职角色，按本库规范承担内容与结构治理；研究与创作仍使用对应职责，执行方式由宿主与用户授权决定。方法见 [素材库治理](../skills/ncc-prepare/references/library.md)。

`ncc_prepare.py` 仍管理准备状态、锁、来源与普通成果。`ncc_library.py` 通过注册接口扩展命令，复用准备的持久化、索引、版本和路径检查，库规则与操作方法在注册表 preparation.library。库治理在 prepare.json 的 library 中保存规范版本、完整输入快照、逐来源处置、批次、取用用例、复核与交付事务，写作期状态契约保持独立。

规范按库适配，不绑定示例目录与题材字段。新库与原地交付都从版本化 staging 验收；输入范围、规范、内容或报告变更后旧结论失效。来源处置报告与全库语义报告负责信息保真及适用性，脚本只检查可计算关系。原地应用保留备份和事务，外部改动阻止覆盖；交付后对实际目标继续检查。接口见 [治理接口](../skills/ncc-prepare/references/library-tools.md)。

## 架构聚焦与工程解耦

`ncc-workflow` 聚焦小说创作中心本体（7 个创作与评测技能、12 个创作角色、小说创作工作台与数据底座）。通用软件工程角色（架构师、产品经理、产品设计师、DBA）与研发交付工作流已去重迁移至 `sdlc-workflow`，见[聚焦小说创作中心的架构收敛方案](../docs/designs/engineering/novel-center-focus.md)。本仓仅保留保障插件七律一致性的轻量构建与自检工具，不维护第二套软件研发编排引擎。


## 注册表与工具分层

注册表的 41 个顶层键按七个领域分片，所有权与原键顺序由 `scripts/ncclib/foundation/registry.py` 定义；业务值只在 `workflow/registry/` 维护。`workflow/registry.json` 是 `scripts/dev/builders/build_registry.py` 生成的兼容视图，不能手改。core、准备工具、检查器与文档生成器共用 load_registry；分片缺失、未知/重复键、归属错配或视图陈旧会在派发命令前停止，不回退旧文件。

依赖方向是 registry → core → 领域实现 → CLI 参数注册/派发。`book.py` 负责书生命周期与闸门，`loops.py` 负责单元、卷与完本业务；cli_parsers 只定义参数并绑定 handler，cli 保留派发后日志及视图编排。领域代码不导入 CLI，运行代码不依赖 scripts/dev，AST 边界用例与完整 CLI 契约检查约束这些关系。

维护构建与自检实现位于 scripts/dev（builders 与 checkers），标准库自测位于 scripts/tests。注册表 schema 仍为 2、书项目 schema 仍为 4，架构收敛不迁移书数据。相关设计取舍见[架构成长方案](../docs/designs/engineering/architecture-growth.md)与[聚焦小说创作中心的架构收敛方案](../docs/designs/engineering/novel-center-focus.md)。
