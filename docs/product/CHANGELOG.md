# 产品层变更

| 日期 | 功能 | 文件 | 变更 | 原因 |
|---|---|---|---|---|
| 2026-11-22 | console-ui | `strategy.md`、`feature-map.md`、`design-system.md` | 建立创作后台初始产品策略、路由地图与视觉原则基线 | 初始后台设计 |
| 2026-11-23 | novel-studio | `strategy.md`、`feature-map.md`、`design-system.md` | 重构为六大日常创作空间 + 折叠高级管理，上线三栏创作台、一键专注、可拆可合五段式 AI 流水线、细纲卡片墙与伏笔暗线看板、万象设定集、12 板块公共陈列库与白金市场风向诊断 | 工作台全面重构验收上线 |
| 2026-11-25 | console-upgrade | `README.md`、`strategy.md`、`feature-map.md`、`design-system.md` | 完成管理后台全面升级并刷新产品层基线：高级管理三组收折、WCAG `≥ 4.5:1` 与 `≥ 12px` 及 `1440/768/375` 响应式适配、EPUB 3/TXT/MD 成稿导出、读者防剧透视角、立书档案与 `01-设定/` 双向幂等同步、零 UUID 账号/成员/凭据/空间治理、安全地图底图、Web 受管 Device-Auth OAuth + CLI 订阅写作/审评路由、核心查询 N+1 消除与统一浏览器回归套件 | 管理后台升级 Batch 1–4 验收收口 |
| 2026-12-27 | engineering-convergence | `README.md`、`design-system.md`、`architecture.md`、`domain-model.md`、`erd.dbml` | 补齐创作后台与数据底座产品层 `architecture.md`、`domain-model.md`、`erd.dbml` 基线，并在 `design-system.md` 绑定合成验收界面截图以闭合 `sdlc-workflow` 产品层门禁 | 工程角色迁出后与 `sdlc-workflow` 产品层契约完整对接 |
| 2026-12-27 | ai-assistant-slice1-2 | `architecture.md` | 刷新架构基线纳入切片 1（伏笔强实证双向同步与写手出站字节隔离）与切片 2（12 角色能力编译、`ncc_shared` 机械预检共享抽取、`continuity`/`pulse` 独立评审路由、`plight`/`units` 双向同步与三本账只读时序投影），并将待实施增量收敛为切片 3–5 | 同步切片 1–2 已落地事实，消除文档与源码状态漂移 |
