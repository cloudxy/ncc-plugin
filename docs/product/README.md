# 产品层 · NCC 创作后台

> NCC 创作后台的产品层长期基线。小说创作方法论与流程文档仍在 `docs/guides/` 与 `docs/designs/`，此处不重复抄录。

## 文件与负责人

| 文件 | 负责人（写） | 现状 |
|---|---|---|
| `strategy.md` | pm | 已上线基线（2026-11-25 刷新） |
| `feature-map.md` | pm | 已上线基线（六大创作空间 + 分组折叠高级管理） |
| `design-system.md` | designer | 已上线基线（WCAG 对比度、最小字号、三档响应式与合成截图基线已验收） |
| `architecture.md` | architect | 已上线基线（模块化单体、双模共享内核与适应度检查，2026-12-27 补齐） |
| `domain-model.md` | dba | 已上线基线（五大限界上下文、聚合不变量与扩展点，2026-12-27 补齐） |
| `erd.dbml` | dba | 已上线基线（19 张 PostgreSQL 核心表全局 ER，2026-12-27 补齐） |
| `CHANGELOG.md` | 经理 | 记录历次产品层基线升级 |

## 约定

- 本目录对应根目录 [sdlc.config.yaml](../../sdlc.config.yaml) 的 `product_root: docs/product`，完整承载 `sdlc-workflow` 接管软件研发所需的创作后台与数据底座产品层基线；小说创作方法论、九条铁律与 12 角色执行协议唯一留在 [系统架构](../../workflow/architecture.md)、`skills/` 与 `agents/`，代码归属与架构收敛见 [代码归属与复用](../engineering/code-layout.md) 及 [聚焦小说创作中心的架构收敛方案](../designs/engineering/novel-center-focus.md)。
- 只记录经实现与浏览器/集成验收确认的长期产品事实；详细模块设计见 [PostgreSQL 底座](../designs/storage/postgresql-foundation.md)、[后台设计](../designs/storage/management-console.md) 与 [工作台重构设计](../designs/storage/novel-studio-overhaul.md)，运维与使用说明见 [数据后台指南](../guides/data-console.md)。
- 数据库只使用既定的 `ncc-pro` 与 `ncc-dev`。私有书稿、`novels/` 与本地忽略目录内容绝不进入产品层（基线截图仅使用合成测试夹具）。
