# 聚焦小说创作中心的架构收敛方案

状态：已实施留档 ｜ 适用基线：插件 4.0.0 ｜ 范围：剥离通用软件工程角色与内嵌开发流程，聚焦小说创作中心本体

## 一、核心定位与架构边界

`ncc-workflow`（Novel Create Center）的核心与唯一产品本体是**小说创作中心**：覆盖创作前准备与素材库治理（`ncc-prepare`）、立书与立骨（`ncc-new`）、黄金三章与连载写章（`ncc-write`）、独立审稿与修订（`ncc-review`）、拆书学法（`ncc-deconstruct`）、审稿判据回归与模型横评（`ncc-eval`）及总控入口（`ncc`），由 **7 个创作与评测技能**、**12 个专职创作角色**、配套的小说创作工作台（React + FastAPI）以及 PostgreSQL 知识底座（固定线上库 `ncc-pro` 与同连接本地测试库 `ncc-dev`）组成。

通用软件研发角色（架构师、产品经理、产品设计师、DBA）及软件工程交付生命周期治理不再内嵌于小说创作插件中，统一由独立的 `sdlc-workflow` 承担。收敛后，`ncc-workflow` 仅保留面向小说创作的能力链，以及保障插件自身七律一致性的轻量构建与校验工具。

## 二、小说创作中心三层本体架构

剥离内嵌工程角色后，`ncc-workflow` 收敛为三层单一职责的小说创作本体：

```mermaid
flowchart TD
    Hosts["多宿主创作接入层: Claude / Codex / Kimi / Grok / ZCode / DSH Cordis Bundle"]
    Plugin["创作方法与协议层: 7 个创作与评测技能 + 7 条命令 + 12 个专职创作角色 + 41 键分片注册表"]
    FileMode["文件模式运行时: scripts/cli + scripts/ncclib 纯标准库 / book.json + 三本账"]
    DbMode["数据后台与工作台运行时: start.py + apps/management-web 六大创作空间 + src/ncc_data FastAPI/Worker/只读MCP"]
    Sync["幂等工作副本双向桥接: src/ncc_data/application/knowledge/workspace_sync.py"]
    Kernel["跨入口共享内核: src/ncc_shared Dynaconf + 唯一 ncc-pro/ncc-dev 双库派生 + policy.json + 标准库 EPUB 3 导出"]
    PG[("唯一 PostgreSQL 双库契约: 正式库 ncc-pro / 本地测试库 ncc-dev")]

    Hosts --> Plugin
    Plugin --> FileMode
    Plugin --> DbMode
    FileMode <--> Sync
    DbMode <--> Sync
    FileMode --> Kernel
    DbMode --> Kernel
    DbMode --> PG
    Kernel --> PG
```

1. **多宿主创作插件层**：唯一事实源为 `workflow/registry/`（41 键分片，经构建器生成只读兼容视图 `workflow/registry.json`）、`skills/`（7 个创作与评测技能）、`commands/`（7 条命令）与 `agents/`（12 个专职创作角色）；通过项目级软链与 `package.json`、`cordis.patch.yml` 打包清单接入 6 套宿主（Claude、Codex、Kimi、Grok、ZCode 与 DeepSeek Harness Cordis bundle）。
2. **双模式运行时与知识底座**：
   - **纯标准库文件模式**：`scripts/cli/` 与 `scripts/ncclib/` 零外部依赖运行，以 `book.json`、三本账（承诺/知情/知识）与状态事件支撑本地创作、`ncc-prepare` 独立素材库治理、`ncc-deconstruct` 分层拆书与 `ncc-eval` 无模型评测；
   - **数据库工作台模式**：`start.py` 统一装配 `apps/management-web/`（六大创作空间与五工序 AI 协同工作台）与 `src/ncc_data/`（FastAPI 读写服务、异步创作 Worker 与只读 MCP 检索面），底层严格收敛到同连接的唯一正式库 `ncc-pro` 与本地测试库 `ncc-dev`。
3. **跨入口共享内核与工作副本桥接**：`src/ncc_shared/` 承接 Dynaconf 配置覆盖链、唯一双库派生校验、评审策略 `policy.json` 与纯标准库 EPUB 3 导出；`src/ncc_data/application/knowledge/workspace_sync.py` 负责文件模式工作副本与数据库底座之间的幂等双向同步，避免规则双写或状态分叉。

## 三、去重评估与跨仓迁移矩阵

将原内嵌工程角色、专业技能与开发经验逐项对照 `sdlc-workflow` 后，按三类处置完成去重与迁移：

| 类别 | 内容与判定 | 落点 |
|---|---|---|
| 已在 `sdlc-workflow` 覆盖（直接去重） | C4/ADR 取舍、深模块与删除测试、目录归属禁平铺、三态副作用、GOV.UK 需求/故事与无数据不编造 RICE、纵向切片与四段式 GWT、WCAG AA 对比度/双通道/双轴状态矩阵、AIGC 五态工作区、PostgreSQL 局部唯一索引/`EXPLAIN ANALYZE` 风险/`expand-contract` 三步迁移、按影响定向测试、G-fresh 写审分离与多宿主适配 | 不重复写入，避免同义规则膨胀 |
| 提炼泛化后融入 `sdlc-workflow`（5 组增量） | ① **架构**：本地配置/密钥排他原子迁移（防 `link+unlink` 并发误删）、TOML/YAML/JSON 对象级零漂移重写校验、单源分片加只读聚合兼容视图演进、契约升级“缺字段≠旧版历史豁免”闭合证明、共享读写服务下只读通道的工具白名单加只读事务双层闭合；② **DBA**：乐观锁语义版本冲突 `0` 行（保留双方防盲目重试覆写人工新稿）与存储层死锁/序列化整事务重试分流、禁跨行查询进 `CHECK`、软引用解析状态机、双时间区间与 `READ COMMITTED` 多语句导出混版防护、单库逻辑备份不含集群全局对象边界、恢复六项实测与连接证据六层分离；③ **产品设计**：异步生成期人工并发编辑的四维正交状态（保存/生成/校验/采用加派生索引独立重试）与旧基线对比防覆盖、APG 复合控件焦点移动≠选中激活、表单错误摘要引导 vs 后台故障 `aria-live` 不抢焦点；④ **产品经理**：主创作/业务流与独立支撑资产库双向解耦、分批防承诺蒸发与五层交付状态核查；⑤ **维护治理**：外部 Skill/工具六项供应链安全筛查、插件自举 `plugin_root` 与 `repo_root` 分离及五态交付汇报 | 剥离全部项目专属词后融入 `sdlc-workflow` 对应技能参考、`role-quality.md`、场景评测题库与维护指南 |
| 留存本仓的小说与底座契约 | 7 个创作技能、12 个创作角色、九条铁律、三本账、白金连载引擎、拆书 L0–L3、Dynaconf 配置与 `ncc-pro`/`ncc-dev` 固定双库契约、代码与文档目录归属规范、外部语料与技能筛查规范 | 继续留在 `ncc-workflow` 维护 |

## 四、组件收敛清单

### 已移除的通用工程组件

- **开发与工程专业技能（5 个及项目级软链）**：`skills/ncc-dev`、`skills/ncc-project-architect`、`skills/ncc-product-manager`、`skills/ncc-product-designer`、`skills/ncc-dba` 及其在 `.agents/skills/`、`.claude/skills/` 中的软链。
- **开发斜杠命令与软链**：已移除的 `commands/ncc-dev.md` 及其 `.claude/commands/` 软链。
- **工程角色与三端软链（4 个）**：已移除的 `agents/project-architect.md`、已移除的 `agents/product-manager.md`、已移除的 `agents/product-designer.md`、已移除的 `agents/dba.md` 及其在 `.claude/agents/`、`.agents/agents/`、`.grok/agents/` 中的软链。
- **注册表与脚本**：`workflow/registry/roles.json` 中的 `development` 域与 `commands.ncc-dev`、`scripts/dev/routing` 目录（含已移除的 `scripts/dev/routing/development.py`）、已移除的 `scripts/dev/checkers/check_dev_workflow.py` 及对应工程派单测试与夹具（`scripts/tests/fixtures/development`）。
- **被替代的旧工程文档**：已移除的 `docs/engineering/workflow.md`、已移除的 `docs/designs/engineering/workflow.md`、已移除的 `docs/designs/engineering/source-audit.md` 与已移除的 `docs/designs/engineering/product-architecture.md`（历史记录由 Git 保留）。

### 保留的小说创作中心组件

- **创作与评测技能及命令（7 套）**：`ncc`、`ncc-prepare`、`ncc-new`、`ncc-write`、`ncc-review`、`ncc-deconstruct`、`ncc-eval`。
- **专职创作角色（12 个）**：`scout`、`worldbuilder`、`outliner`、`story-editor`、`scholar`、`writer`、`editor`、`continuity`、`pulse`、`reader`、`deconstructor`、`curator`。
- **六宿主接入与打包清单**：Claude、Codex、Kimi、Grok、ZCode 与 DeepSeek Harness（DSH Cordis bundle），统一通过 `scripts/dev/checkers/check_plugin.py` 校验清单、软链、读取预算与审稿词隔离。
- **小说创作工作台与数据底座**：`start.py`、`src/ncc_shared/`、`src/ncc_data/`、`apps/management-web/`、`config/`，维持唯一正式库 `ncc-pro` 与同连接本地测试库 `ncc-dev`。
- **轻量插件维护工具与现行规范**：`scripts/dev/builders/build_registry.py`、`scripts/dev/builders/build_docs.py`、`scripts/dev/checkers/check_plugin.py`、`scripts/dev/run_browser_suite.py`，以及 `docs/engineering/code-layout.md`、`docs/engineering/documentation.md`、`docs/engineering/source-vetting.md`。

## 五、与 `sdlc-workflow` 的工程接管及产品层映射契约

今后对 `ncc-workflow` 的代码、界面、接口、插件接线或数据底座进行软件工程升级时，统一由独立的 `sdlc-workflow` 组织需求、产品、设计、架构、数据、实现与独立审查。本仓通过根目录 [sdlc.config.yaml](../../../sdlc.config.yaml) 与外部工程工作流建立明确契约：

- **项目画像与宪法声明**：`profile.industry: aigc-workbench`、`traits: [ai-enabled]`、`surfaces: [web, api, cli-sdk]`、`db_engines: [postgresql]`、`architecture_style: modular-monolith`，以 `workflow/principles.md` 作为项目宪法约束；`app.start` 显式锁定 `python3 start.py --database ncc-dev --no-install`，`app.urls.health` 探测同源 `/health/ready`，`app.widths` 对齐 `[375, 768, 1440]`，`extra_gates: []` 避免通用启发式脚本假红。
- **路由与升级路径规则（`lane_rules`）**：
  - 多子项目范围：`apps/management-web`、`src/ncc_data`、`src/ncc_shared`、`scripts/ncclib`、`skills`；
  - 数据契约与存储变更触发面：`src/ncc_data/persistence`、`workflow/contracts`、`workflow/registry/storage.json`；
  - 权限、接口与配置敏感面：`src/ncc_data/application/access.py`、`src/ncc_data/api`、`src/ncc_data/mcp`、`config`；
  - 前端 UI 变更触发面：`apps/management-web`。
- **产品层与权威工程文档映射**：`sdlc.config.yaml` 的 `product_root: docs/product` 完整提供通过 `sdlc-workflow` 产品层门禁的创作后台与数据底座基线（`strategy.md`、`feature-map.md`、`design-system.md` 含合成基线截图、`architecture.md`、`domain-model.md`、`erd.dbml`、`CHANGELOG.md`）；小说创作方法论、九条铁律与 12 角色协议唯一保留在 [workflow/architecture.md](../../../workflow/architecture.md)、`skills/` 与 `agents/`，代码目录职责唯一保留在 [docs/engineering/code-layout.md](../../engineering/code-layout.md)，不在产品层重复抄录小说创作规则。

### 分级定向验证门禁矩阵

按实际影响范围选择对应门禁，不在局部变更时机械放大测试范围：

| 变更影响面 | 必跑定向验证 | 说明 |
|---|---|---|
| 纯文档、注释或说明性链接调整 | 链接检查与 `python3 scripts/dev/checkers/check_plugin.py -v`（涉及受检路径或标题规则时） | 不触发无关单元测试或模型回归 |
| 注册表分片、插件清单、多宿主软链或文档生成器 | `python3 scripts/dev/builders/build_registry.py --check`、`python3 scripts/dev/builders/build_docs.py --check`、`python3 scripts/dev/checkers/check_plugin.py -v` 与受影响的 `scripts/tests/engineering/` 用例 | 确保 41 键分片、6 宿主接入与读取预算一致 |
| CLI、数据后台、共享内核、前端或 PostgreSQL 底座 | 前端走 `sdlc.config.yaml` 中 `gates.test` / `gates.lint` / `gates.build` / `gates.e2e`；Python 侧按域运行受影响的 `scripts/tests/`、`tests/unit/`、`tests/backend/` 或 `tests/browser/` | 仅使用既定 `ncc-dev` 本地测试库，绝不另建临时库 |
| 创作标准、质量闸门、12 角色职责或审稿判据 | 隔离分支/副本验证对应行为回归，涉及审稿判据与机械规则时运行 `python3 scripts/cli/ncc_eval.py` 回归 | 完成回归证据后呈作者确认再整合进主流程 |
