# 领域模型 · NCC 创作后台

> 负责人：dba（architect 共同评审）｜核对日期：2026-12-27｜物理 ORM 事实源：`src/ncc_data/persistence/models.py` 与 `src/ncc_data/persistence/migrations/`，全局 ER 见 [erd.dbml](erd.dbml)，设计取舍依据见 [PostgreSQL 底座](../designs/storage/postgresql-foundation.md)。

## 1. 限界上下文

| 上下文 | 负责的业务能力 | 核心表 | 对外提供 | 依赖关系 |
|---|---|---|---|---|
| 身份与范围授权 | 账号、默认凭据守卫、登录限流、会话/范围令牌、作品与资料范围、成员动作权限 | `ncc_user`、`ncc_session`、`ncc_login_attempt`、`ncc_scope`、`ncc_membership` | 认证、RBAC 范围动作鉴权、`Scope` 串行前沿版本锁 | 基础上下文（上游） |
| 定义与知识修订核心 | 16 领域类型定义版本化、实体当前投影、全文检索向量、不可变修订历史 | `ncc_definition`、`ncc_entity`、`ncc_revision` | 实体 CRUD、历史版本对照与恢复、全文检索与视角裁剪 | 依赖身份与范围授权 |
| 双时态事实与关系 | 实体间关系、世界有效时间区间、系统记录版本区间与替代链 | `ncc_fact` | 关系图谱、有效时间线、历史回溯与因果依据查询 | 依赖定义与知识修订核心 |
| 变更幂等与审计交换 | 变更集审批应用、请求幂等回执、不可变操作审计、二进制附件与批量导入预览 | `ncc_change`、`ncc_receipt`、`ncc_audit`、`ncc_attachment`、`ncc_import` | 原子提交、幂等防重放、合规审计查询、安全底图与交换导入 | 依赖上述三个上下文 |
| AI 创作与评分校准 | 异步创作/导入导出任务租约、P1–P5 证据评估、作者反馈、校准记录、自动定稿试运行授权 | `ncc_job`、`ncc_assessment`、`ncc_feedback`、`ncc_calibration`、`ncc_delegation` | 五工序异步编排、版本绑定评分、硬伤门禁与受控采用 | 依赖定义与知识修订核心及变更审计 |

```text
身份与范围授权 ──▶ 定义与知识修订核心 ──▶ 双时态事实与关系
      │                  │                       │
      └──────────┬───────┴───────────────────────┘
                 ▼
       变更幂等与审计交换 ◀── AI 创作与评分校准
```

## 2. 统一语言（词汇表）

| 术语 | 业务定义 | 代码 / 表名 | 所属上下文 |
|---|---|---|---|
| 范围（Scope） | 一部作品、资料库、世界观或公共陈列库的隔离边界，维护单调递增的前沿 `version` | `Scope` / `ncc_scope` | 身份与范围授权 |
| 范围凭据（Scoped Token） | 绑定指定 `scope_id` 与子集动作列表的非浏览器会话令牌，用于 CLI 工作副本或只读 MCP | `Session(kind!=browser)` / `ncc_session` | 身份与范围授权 |
| 类型定义（Definition） | 范围内某一领域类型（角色、地点、章节、伏笔等）的版本化字段与约束规格 | `Definition` / `ncc_definition` | 定义与知识修订核心 |
| 领域实体（Entity） | 范围内的具名创作对象当前态投影，含 `kind`、`data`、`text`、`secret` 与全文检索向量 | `Entity` / `ncc_entity` | 定义与知识修订核心 |
| 不可变修订（Revision） | 实体每次正式变更追加写入的不可变快照，绑定 `content_hash` 与 `change_id` | `Revision` / `ncc_revision` | 定义与知识修订核心 |
| 双时态事实（Fact） | 以主体实体为起点的关系或断言，同时记录世界有效区间与系统记录版本区间 | `Fact` / `ncc_fact` | 双时态事实与关系 |
| 变更集（ChangeSet） | 经预览、校验与审批后原子应用到范围的一批操作集合 | `ChangeSet` / `ncc_change` | 变更幂等与审计交换 |
| 幂等回执（Receipt） | 绑定 `(scope_id, actor_id, key)` 与 `request_hash` 的持久化去重结果 | `Receipt` / `ncc_receipt` | 变更幂等与审计交换 |
| 创作任务（Job） | 由 Worker 凭租约异步执行的五工序创作、导入或导出长任务 | `Job` / `ncc_job` | AI 创作与评分校准 |
| 质量评估（Assessment） | 绑定实体 `content_hash`、`dependency_version` 与 `policy_hash` 的 P1–P5 评分与结论 | `Assessment` / `ncc_assessment` | AI 创作与评分校准 |
| 自动采用授权（Delegation） | 带有范围、目标、方案、有效期与剩余次数上限的作者试运行/校准自动采用授权 | `Delegation` / `ncc_delegation` | AI 创作与评分校准 |

## 3. 聚合与不变量

### 聚合根：Scope（范围）

| 项 | 约束与语义 |
|---|---|
| 一行代表 | 一个作品、研究库、公共陈列库或派生分支范围 |
| 不变量 | `version >= 0`（表级 `CHECK`）；所有变更在事务内锁定目标 `ncc_scope` 行后推进 `version`，保证单范围线性提交前沿；同一本书不能在无事务协调下同时以文件模式和数据库模式双写 |
| 关联边界 | `parent_id` 表达层级归属，`base_id`/`base_version` 表达跨范围派生来源，`config` 承载工作台范围级配置（立书档案 `founding`、市场与母本 `studio_market`、主角四维困境 `studio_plight`、故事单元 `studio_units`、审评路由开关 `studio_review`、模型路由、自动定稿设置等） |

### 聚合根：Entity 与 Revision（实体与修订）

| 项 | 约束与语义 |
|---|---|
| 一行代表 | `ncc_entity` 为单个领域对象的当前投影；`ncc_revision` 为该对象在某一提交版本下的不可变历史快照 |
| 不变量 | `(scope_id, entity_id, version)` 唯一；修订只追加不覆写；更新时校验预期 `current_version`，版本冲突返回冲突并保留最新人工稿与候选；`secret=true` 对象对无 `secret` 动作权限主体严格不可见 |
| 检索与删除 | `search_vector`（`TSVECTOR` + GIN 索引 `ix_entity_search`）随正文投影维护；逻辑停用用 `deleted=true` 保留修订与审计可追溯 |

### 聚合根：Fact（双时态事实）

| 项 | 约束与语义 |
|---|---|
| 一行代表 | 范围内以 `subject_id` 为主体的单条结构化断言或关系记录 |
| 不变量 | `world_to IS NULL OR world_from IS NULL OR world_to > world_from`（世界时间区间合法）；`recorded_to IS NULL OR recorded_to > recorded_from`（记录版本区间合法）；替代历史通过 `supersedes` 与关闭旧行 `recorded_to` 表达，不物理删改历史事实 |
| 查询支撑 | 复合索引 `ix_fact_history(scope_id, recorded_from, recorded_to)` 支撑历史版本重放与有效时间线查询 |

### 聚合根：Receipt、Job、Assessment 与 Delegation

| 项 | 约束与语义 |
|---|---|
| 幂等去重 | `ncc_receipt` 以 `(scope_id, actor_id, key)` 唯一约束兜底，同键异 `request_hash` 拒绝、同键同载返回原结果 |
| 任务租约 | `ncc_job` 通过 `lease_token`、`lease_until`、`attempts`、`cancel_requested` 协调 Worker 抢占、续租与中断接管 |
| 评分新鲜度 | `ncc_assessment` 绑定 `content_hash`、`dependency_version`、`policy_hash`；支持独立连续性硬伤评估 `scheme="continuity"`（`score=NULL`、`verdict=pass/blocked/incomplete` 一票否决）与 `P1–P5` 品质评估双归档；正文或评分策略变更后旧评估不沿用；硬伤不通过阻断自动采用 |
| 授权边界 | `ncc_delegation` 强校验 `revoked=false`、`remaining > 0`、`expires_at > now()` 且目标与方案命中授权白名单 |

## 4. 扩展点

| 扩展点 | 预期变化 | 采用模式 | 新增变体代价 |
|---|---|---|---|
| 题材设定类目（异火、宗门、星域、组织等） | 不同题材新增自定义实体类型与属性约束 | `ncc_definition` 按 `(scope_id, key, version)` 版本化声明 `spec`，实例存入 `ncc_entity.data`（JSONB） | 新增定义行，零 DDL 迁移 |
| 工作台范围配置与模型路由 | 扩展立书档案字段、主角困境（`studio_plight`）、故事单元（`studio_units`）、独立审评开关（`studio_review`）、HTTP/CLI OAuth 槽位与自动采用策略 | 存入 `ncc_scope.config`（JSONB），由应用层契约与配置漂移指纹校验 | 零 DDL 迁移 |
| 评分方案与策略权重 | 调整 P1–P5 维度权重或新增内容类型映射 | 唯一策略文件 `src/ncc_shared/quality/resources/policy.json`，评估表记录 `policy_hash` 隔离新旧口径 | 不改表结构，自动区分历史分数口径 |

## 5. 命名与建模规范

| 项 | 现行规范 |
|---|---|
| 数据库约束 | 唯一线上库 `ncc-pro` 与同连接本地测试库 `ncc-dev`；禁止在测试或评审中新建临时数据库 |
| 表名与主键 | 统一 `ncc_` 前缀单数业务名；实体主键统一 `String(36)` UUID（`ncc_login_attempt` 以限流 `key` 为主键） |
| 时间与版本 | 时间列统一 `DateTime(timezone=True)` UTC；范围前沿与修订版本统一 `BigInteger` |
| 结构化扩展 | 动态领域属性、操作列表与评估报告采用 PostgreSQL `JSONB`；关系和权限核心字段显式建列并加外键/唯一约束 |
| 迁移纪律 | 唯一 Alembic 迁移目录在 `src/ncc_data/persistence/migrations/`，随 Python 包分发；只追加新迁移，禁止重写历史迁移 |

## 6. 演进记录

| 迁移版本 | 日期 | 变更摘要 |
|---|---|---|
| `070970fe2f0a` | 2026-10-19 | 建立 19 张核心表基础骨架（用户、会话、范围、定义、实体、修订、双时态事实、变更集、回执、审计、任务、评估、反馈、附件、导入、校准、授权） |
| `5c4c6e012a90` | 2026-10-19 | 增强范围凭据（`ncc_session` 作用域与动作列表）与历史区间守卫 |
| `6d30bb12e441` | 2026-10-19 | `ncc_attachment` 增加 `requires_secret` 敏感访问控制列 |
| `7e419c2d608b` | 2026-10-19 | `ncc_delegation` 增加 `authorization` JSONB 字段支撑作者试运行授权 |
| `8a9c4b1e2f30` | 2026-11-24 | `ncc_user` 增加 `must_change_credentials` 支持首次登录默认账密强制修改守卫 |
