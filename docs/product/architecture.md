# 架构基线 · NCC 创作后台

> Owner：architect｜核对日期：2026-12-27｜形态：模块化单体（React + FastAPI + Worker + 只读 MCP + 纯标准库 CLI 共享内核）
> 本文件记录 NCC 创作后台与数据底座的长期架构事实，供 `sdlc-workflow` 工程变更直接读取。小说创作方法论、九条铁律与 12 角色协议唯一源在 [系统架构](../../workflow/architecture.md)，代码目录归属唯一源在 [代码归属与复用](../engineering/code-layout.md)。

## 1. 当前事实与上下文

| 组件 / 数据权威 | 已实现形态与边界 | 运行与部署事实 | 信任与隔离边界 |
|---|---|---|---|
| 多宿主创作插件层 | `workflow/registry/`（41 键分片源）+ `workflow/registry.json`（只读兼容生成视图）+ `skills/`（7 技能）+ `agents/`（12 创作角色） | 通过项目级软链与 `package.json` + `cordis.patch.yml` 接入 6 套宿主 | 写手可读文件禁含审稿判据词，由 `scripts/dev/checkers/check_plugin.py` 校验 |
| 跨平台统一启动器 | `start.py`（纯标准库，支持 macOS / Windows） | 默认连接 `ncc-pro`（`127.0.0.1:8761`）；`--database ncc-dev` 锁定本地隔离调试；`--test` 使用 `8788` | 不覆写 `config/.env` 既有凭据；同时拉起 Web/API 与后台 Worker |
| Web 创作工作台 | `apps/management-web/`（React 19 + TypeScript + Ant Design + CodeMirror + Cytoscape + OpenLayers） | 构建产物由 FastAPI 同源托管于 `apps/management-web/dist` | 同源 HttpOnly Cookie + CSRF；附件预览仅允许安全栅格图（`nosniff`），禁内联 SVG/HTML |
| 数据与创作服务 | `src/ncc_data/`：`api/`（FastAPI）、`application/`（权限与事务服务）、`creation/`（Worker、发送前字节隔离闸门 `isolation.py`、独立 `continuity`/`pulse` 评审子步与 HTTP/CLI OAuth 模型网关）、`persistence/`（SQLAlchemy + Alembic）、`mcp/`（stdio 只读服务） | Web/API 提供 `/health/live` 与 `/health/ready`；Worker 按租约轮询 `ncc_job`；`ROLE_COMPILER_ENABLED` 控制多角色模板回退（永不关闭出站字节闸门）；MCP 独立 stdio 进程 | 非回环访问未改默认凭据强制 `403 credential_change_required`；写手/修订发送前执行白名单脱敏与金丝雀字节阻断；跨范围撤权同步脱敏衍生候选与评审；`continuity` 硬伤未通过一票否决自动与人工采用；只读 MCP 经工具白名单 + `SET TRANSACTION READ ONLY` + 范围授权闭合 |
| 跨入口共享内核 | `src/ncc_shared/`：`configuration.py`（Dynaconf）、`database.py`（唯一 `ncc-pro`/`ncc-dev` 双库派生）、`manuscript.py`（纯标准库 EPUB 3/TXT/MD 渲染）、`capabilities.py` + `resources/capabilities.json`（12 角色能力编译清单、7 套赛道母本、24 叙事微卡可见性与 24 底蕴卡索引）、`quality/mechanical.py`（零模型确定性机械预检）、`quality/resources/policy.json`（唯一评分权重） | 文件模式 CLI 与数据库后台共用同一套配置派生、成稿渲染、编译能力资源、机械预检与评分策略，并随 wheel 打包分发 | 文件与评分核心不导入 FastAPI/SQLAlchemy，保持零外部运行依赖；编译期强制校验证明写手/修订模板与写手安全卡片零含审稿判据词 |
| 工作副本双向桥接 | `src/ncc_data/application/knowledge/workspace_sync.py` 与 `src/ncc_shared/workspace.py` | 显式 `workspace import/bind/pull` 同步本地书目录与 PostgreSQL `Scope`（含伏笔强实证章锚、`plight`/`units` 双向同步与三本账只读时序投影） | 单范围同一时刻唯一权威写源；缺实证伏笔标 `unknown`/`resolve_unverified` 按未公开隔离；三本账（知识/知情/状态事件）维持文件权威并按 `cutoff_order` 与 `secret` 权限只读投影；受控工作副本禁放仓内受管目录 |

## 2. 质量目标与当前证据

| 质量属性 | 目标约束 | 验证入口与当前状态 |
|---|---|---|
| 凭据与访问隔离 | 同源会话 + CSRF；非回环未改默认账密强制 `403`；跨范围与 `secret` 权限在读/导出/采用路径全量复核 | `tests/unit/access/`、`tests/backend/operations/test_batch3_governance.py`（已实现并纳入回归） |
| 并发与文稿安全 | 单范围写入经 `ncc_scope` 行锁串行推进 `version`；并发编辑乐观锁冲突保留双方稿件，绝不静默覆盖 | `tests/backend/knowledge/`、`tests/browser/studio/run_studio_browser.py`（已实现并纳入回归） |
| 只读通道安全 | MCP 仅暴露只读工具白名单、强制数据库只读事务、不写明文连接凭据进仓库 | `tests/unit/access/`、`src/ncc_data/application/access.py`（已实现） |
| 响应与无障碍 | `1440 / 768 / 375` 三档视口零横向溢出；正文对比度 `>= 4.5:1`；全站计算字号 `>= 12px` | `scripts/dev/run_browser_suite.py`（已验收，见 [设计系统](design-system.md)） |
| 插件七律一致性 | 分片源与生成视图零漂移、6 宿主清单与软链齐备、角色读取量不超 `load_budget` | `build_registry.py --check`、`check_plugin.py -v`、`build_docs.py --check`（已通过） |

## 3. 工作负载与容量

| 维度 | 当前运行区间与硬上限 | 来源与约束 | 复审信号 |
|---|---|---|---|
| 用户与并发模型 | 单作者主用 + 小范围受邀审校/研究协作；单机本地或私部署 | 私有创作工作台定位（见 [产品策略](strategy.md)） | 出现多作者高频并发写入同一章节或高并发公开访问 |
| 上传与工作副本 | 单附件上传上限 `20MB`（`NCC_UPLOAD_LIMIT`）；工作副本同步单文件 `<= 12MB`、单批 `<= 100` 文件 | `config/default/settings.toml` 与 `src/ncc_data/cli/workspace.py` | 大型媒体附件或万级条目资料库导入耗时显著上升 |
| 模型调用与任务租约 | 单次模型请求默认超时 `120s`（`NCC_MODEL_TIMEOUT`）；`ncc_job` 通过 `lease_token`/`lease_until` 回收崩溃任务 | `src/ncc_data/runtime/settings.py` 与 `src/ncc_data/creation/worker.py` | 长篇多步流水线触发高频超时或 Worker 并发扩展需求 |
| 数据库实例 | 固定同连接双库：正式库 `ncc-pro`、本地与测试库 `ncc-dev`，单表实体 `search_vector` 走 GIN 全文索引 | `src/ncc_shared/database.py` 与 `AGENTS.md` 硬约束 | 超大规模多书检索出现显著全表扫描或延迟告警 |

## 4. 决策与技术索引

| 决策与设计依据 | 状态 | 适用边界 | 复审触发条件 |
|---|---|---|---|
| [聚焦小说创作中心的架构收敛方案](../designs/engineering/novel-center-focus.md) | 已实施 | 剥离内嵌工程角色，由 `sdlc-workflow` 接管软件研发 | 新增第二创作产品线或宿主接入模型重大变化 |
| [PostgreSQL 底座](../designs/storage/postgresql-foundation.md) 与 [领域模型](domain-model.md) | 已实施 | 19 张稳定核心表 + `ncc_definition` 类型化扩展 | 既有实体/修订/配置模型确证无法承载新业务语义 |
| [基础管理后台](../designs/storage/management-console.md) 与 [小说创作工作台重构](../designs/storage/novel-studio-overhaul.md) | 已实施 | 六大日常创作空间 + 三组折叠高级管理 + 五工序协同 | 创作空间信息架构或工序编排模型发生结构变更 |
| [创作自动化与 AI 评分](../designs/storage/creation-automation.md) | 已实施（试运行） | P1–P5 评分策略 `src/ncc_shared/quality/resources/policy.json` 与托管授权 | 真实人工标注留出集完成校准后切换正式自动定稿 |
| [Dynaconf 双通道接入](../designs/engineering/dynaconf-data-access.md) | 已实施 | 公共默认 + 环境覆盖 + `config/.env` 私有值 | 新增外部凭据源或部署配置模型变更 |

## 5. 待实施增量

| 候选方案 | 状态 | 依赖与授权边界 |
|---|---|---|
| [AI 小说助手能力闭环与创作工作流升级方案](../designs/writing/ai-novel-assistant-upgrade.md)（切片 3–5） | 切片 1–2 已并入当前事实；切片 3–5 候选待审 | 切片 3（文件并发锁、写手包精确裁剪与完整 64 位 SHA 定稿门禁）、切片 4（规则进化扩容、角色预算治理与同模型小样盲评）、切片 5（前端向导化、长篇混合召回与留出评测）须经对应门禁与作者确认后按片实施 |

## 6. 架构义务与适应度检查

| 义务 | 验证命令 / 套件 | 说明 |
|---|---|---|
| 注册表与生成文档一致性 | `python3 scripts/dev/builders/build_registry.py --check`、`python3 scripts/dev/builders/build_docs.py --check` | 校验 41 键分片与只读聚合视图、受管文档区块完全一致 |
| 插件清单、软链、预算与铁律九 | `python3 scripts/dev/checkers/check_plugin.py -v` | 校验 6 宿主清单、3 端角色软链、读取预算与写手审稿词隔离 |
| 后端分层与配置/双库边界 | `tests/unit/runtime/`、`scripts/tests/engineering/test_architecture.py` | 校验 `ncc_shared`/`domain`/`persistence` 依赖方向与 `ncc-pro`/`ncc-dev` 派生 |
| 前端类型、格式与构建 | `npm --prefix apps/management-web run check`、`format:check`、`build` | 对应 `sdlc.config.yaml` 中 `gates.test`/`lint`/`build` |
| 真实浏览器端到端验收 | `.venv/bin/python scripts/dev/run_browser_suite.py --only <suite>` | 覆盖 `console`、`access`、`studio`、`auto_adoption`、`upgrade`、`cli_bridge` |

## 7. 演进与技术债

| 演进议题 | 触发信号 | 对应候选与边界 |
|---|---|---|
| 文件模式并发锁与完整 64 位 SHA 定稿门禁 | 多子代理并行写书项目文件或定稿报告缺独立运行回执与完整 SHA 校验 | 见 [AI 小说助手升级方案](../designs/writing/ai-novel-assistant-upgrade.md) 切片 3 |
| 规则进化覆盖与同模型盲评验证 | 启用常规章默认多子步或扩充机械检查规则前需同模型 `N=9` / `N=6` 实测收益证据 | 见上述升级方案切片 4–5（`ncc_eval.py` 维持纯无模型独立计分） |
| 长篇超大规模召回与检索 | 单书百万字以上或跨书资产库规模增长导致关键词匹配精度下降 | 保留现有 GIN 与标准库检索基线，按实测效果评估混合召回 |
