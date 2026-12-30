# 阶段图（registry 的人类可读视图）

唯一规则源：`workflow/registry/`，`workflow/registry.json` 是兼容生成视图。本文件是派单速览；表格由 `scripts/dev/builders/build_docs.py` 生成，勿手改。阶段编号按决定 D10。

## 主线

```
S0 立书 ─G0书魂闸─▶ S1 立骨(设定 ─G1─▶ 大纲 ─G2─) ─▶ S2 开篇 ─G3开篇闸─▶ S3 连载 ⇄ S4 卷复盘(G4) ─▶ S5 收束(G5) ─▶ 完本
                                    └─ ncc-deconstruct 随时喂设定库 ─┘
```

<!-- ncc:gen stages 开始（scripts/dev/builders/build_docs.py 由 workflow/registry/ 生成，勿手改） -->
| 阶段 | 层 | 主责角色 | 参与角色 | 产物 | 闸门 |
|---|---|---|---|---|---|
| P 创作前准备（可独立、可重入） | 通用资产 / 世界或作品设定 | ncc-prepare | curator（素材库治理）、worldbuilder（设定与虚构素材）、scholar（事实资料），按宿主授权执行 | 资料与设定的整理、完善、创建成果；来源、关系、采用决定、缺项与范围检查；独立 prepare.json；本库规范、全库处置与批次、实际整理库和取用验证 | 范围内准备检查；不替代 G0–G5 |
| S0 立书 | L0 | 经理（按 guidance 引导，先问作者种子） | scout（从种子出整本方向候选）、worldbuilder（有旧文时写文风基准） | 作者种子.md、技艺库摘录.md（写过书的作者）、briefing.md、文风指纹与文风基准（有旧文时）、book.json 的书魂与类型契约（author-intent.md 由脚本生成） | **G0** 书魂闸，作者签字 |
| S1 立骨·设定 | L1 | worldbuilder | deconstructor（喂料） | 写作模式；世界观圣经（含社会洞察）、力量体系（含原生设定原型与量纲）、设定词典、规则表、人物卡与采访、主角弧光；素材卡起头 | **G1** 设定冻结 |
| S1 立骨·大纲 | L1 | outliner | worldbuilder（答疑） | 总纲、卷纲/、章纲/（深浅随模式）、名场面与母题、承诺台账 | **G2** 大纲冻结 |
| S2 开篇 | L2 | writer | outliner、story-editor、editor、continuity、pulse、reader | 第 1–3 章（关键章：场景卡作者过目、多版比选）、审稿报告、至少 2 个画像的盲评与记忆测试、弃读热力、文风基准回填与文风指纹、签约点登记 | **G3** 开篇闸 |
| S3 连载 | L2–L4 | writer | outliner（场景卡）、story-editor（故事审）、editor、continuity、pulse、reader（关键章） | 场景卡＋逐章正文＋三本账回写 | **G-chapter** 章定稿闸 |
| S4 卷复盘 | L1–L2 | story-editor、pulse、outliner | scout（数据归因） | 复盘/卷N.md（承诺盘点、书魂检验、数据归因、变更提议） | **G4** 卷间闸 |
| S5 收束 | L0–L2 | outliner、continuity | story-editor、writer | 收束清单（承诺清算、暗线收拢、书魂回答）、全书复盘、技艺库条目；完本后导出全书（export） | **G5** 完本闸 |
<!-- ncc:gen stages 结束 -->

book.json 的 `stage`：`founding → settings → outline → opening → serial ⇄ volume → finale → finished`。

## 每章循环（S2/S3 共用）：先审故事，后写文字

```
每批（章数见下）：
  scene next → chapter add ×N → 场景卡(outliner 一次写完) → 故事审(story-editor 一次审完；关键章作者过目)
  → knowledge plan：标了"知识"的章才派 scholar（一次）→ knowledge check
每章：
  pack(脚本组装写手包) → writer 草稿(关键节拍 2–3 版) + 三本账回写 → check_chapter.py(钩子/AI味/水章/退化与元信息；字数不在区间交作者定，不补写)
  → review plan(continuity 必派；pulse 仅兑现章/关键章/开篇) → editor 修订 → review delta → 原审稿人只复审改动
  → 关键章: 成对比较(pulse) + 记忆测试(reader) → 作者 chapter pick
  → ncc_state.py complete --hard pass
```

<!-- ncc:gen batch 开始（scripts/dev/builders/build_docs.py 由 workflow/registry/ 生成，勿手改） -->
每批场景卡的章数：建筑师 5 章、混合 3 章、园丁 2 章。
<!-- ncc:gen batch 结束 -->

单元（10–40 章）夹在 S3 里：`unit open` → 章循环 → `report unit` 单元复盘 → `unit close`。详见 `loops.md`。

## 角色分工速查

<!-- ncc:gen roles 开始（scripts/dev/builders/build_docs.py 由 workflow/registry/ 生成，勿手改） -->
| 角色 | 一句话职责 | 绝不做 |
|---|---|---|
| scout | 扫榜、对标、briefing、从作者种子出 2–3 套整本方向候选 | 写设定 |
| worldbuilder | 世界观圣经、力量体系、设定词典、人物引擎与角色采访、知识台账初值；文风基准（task: style）；研判本书的设定类目 | 编情节 |
| outliner | 大纲（深浅随模式）、名场面与母题、承诺登记；连载期即写即做场景卡（按需挂知识与素材） | 写正文 |
| story-editor | 发展编辑：场景卡故事审；单元与卷层面提结构问题、给方向 | 打分、写正文 |
| scholar | 按需：本章知识点清单（有来源或标待核）、设定运转规律核对 | 编造事实、写正文 |
| writer | 按写作简报写章；关键节拍写多版；回写三本账 | 审自己的稿、读审稿清单 |
| editor | 执行修订、去AI味、对齐文风锚点 | 产审稿结论 |
| continuity | 硬伤层主审（常规章唯一审稿人，含毒点）：设定冲突/时间线/承诺义务/场景卡是否落地/知情越权/知识台账，只产 observation；复审只看改动 | 改稿、评好坏 |
| pulse | 只在兑现章、关键章、开篇：契约与欠·挣·超·证；关键章的版本成对比较 | 改稿、打绝对分 |
| reader | 按画像盲评（不给大纲设定）：追读意愿、弃读与略读点、记忆测试、在等什么；懂行读者报出戏点 | 看任何生产材料 |
| deconstructor | 按层和已选范围抽取有证据事实、场次或写作方法，返回经理验收入库 | 不扩大阅读范围，不手写进度或跨章台账，不写作者书大纲和正文 |
| curator | 通用素材库治理：诊断、组织规范、内容与结构整理、补全、导航、全库验收和写作取用 | 编造事实、擅定冲突口径、以样本或报告冒充全库治理 |

fresh 标记：continuity、pulse、reader 为无记忆新上下文——派单包不含生产材料。
<!-- ncc:gen roles 结束 -->
