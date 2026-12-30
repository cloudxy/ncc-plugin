# 写作工艺内化与小说创作质量效率升级方案

`ncc-workflow` 是面向所有创作者、专注提升**小说写作质量与创作效率**的独立写作插件。本方案吸收全网主流开源小说创作插件的工程长板，并将多体裁方法论、深层去 AI 句法、社会制度与系统防崩铁律、八大领域权谋做局、四步场景感官与 12 套名场面组合包、五轮改稿与九大症状急救剧本**100% 原生内化**进插件内置工艺引擎（不依赖或硬链接任何外部本机私有资料库），与 NCC 独有的铁律九视角隔离和双盲评测闭环深度融合。

## 一、自检与能力补齐重点

1. **全篇幅与交稿门禁隔离**：打破“唯长篇连载论”，原生支持 3 种入口节奏（试写破冰 / 整稿五轮精修 / 分批与连载护航）× 8 种篇幅 × 9 大渠道；整稿自动豁免连载章末强钩门禁，杜绝套路味串台。
2. **原生内置工艺与叙事母本引擎**：在 `src/ncc_shared/craft/` 与 `src/ncc_shared/resources/craft_substrate.json` 中自包含全部核心写作方法、13 套金手指防崩原型、社会制度红线、八大领域权谋做局、24+ 感官描写模块与 12 套名场面组合包，开箱即用。
3. **深层句法去 AI 四刀与载体呼吸**：超越表层禁词，量化检出均质句长催眠、平衡对偶、安全公用隐喻与语域串台、段尾强行升华及手机竖屏/纸媒载体呼吸差异。
4. **反派防降智与三线编织审计**：立博弈局时强制校验对手筹码、信息盲区与止损后手；落笔前支持 IF 三分支推演；连载期监控主线/暗线/情感群像三线断档与双时间线信息差。
5. **实物四步场景组装与分生态语域**：按「场地动线死角 → 人物阶层磨损 → 交互器物物理状态变化 → 动作力学与伤势反馈」自动组装场景感官，按付费厚重、免费强动词白描、女频细腻张力、严肃克制切换语域。
6. **五轮非破坏改稿与九大症状急救**：倒列场景删留四把标尺、五轮分版留档状态机（绝不覆写初稿）、连载平庸章阻断器（保护安静重力场戏）与九大症状最小改动半径急救处方。
7. **作家功力陪练与安静工程底座**：非覆盖式主编逐段损益讲评、同题六篇幅×三题材靶场、15 分钟靶向微练习、跨章个人笔力成长档案；配合别名感知内存 FTS5 召回、12k 写手包优先级硬裁剪、跨平台排他锁与写后候选入账、只读 MCP 工具（初版 14 项，叙事工法升级后扩至 16 项）与免 DB 离线看板。

## 二、原生内置架构与开放生态边界

- **原生自包含核心**：`src/ncc_shared/craft/engine.py` 直接通过 `importlib.resources` 读取随包分发的 `src/ncc_shared/resources/craft_substrate.json`，跨 CLI、后台与只读 MCP 统一生效，零外部路径或资料库挂载依赖。
- **铁律九角色裁剪**：`src/ncc_shared/craft/vetting.py` 对全部工艺与原型输出按角色裁剪——`reader` 盲读清空，`writer` 与 `editor` 剥离审稿清单、红线规则与判据词，仅保留具体感官锚点、器物变化与正向写法。
- **非受管开放生态**：借鉴项目清单与可选本地增强工具（`jieba`、`sqlite-vec`、`pandoc`、`pypdf`、`autocorrect`）统一公示于 [README.md](../../../vendor/README.md)，绝不进入 `pyproject.toml`、`package.json` 或受管锁文件；外部导入目录可经 `ncc_state.py vendor vet` 执行只读安全筛查。

## 三、八大核心升级模块与代码落点

| 模块 | 核心能力 | 实现落点 | 命令 / 接口入口 |
|---|---|---|---|
| **M1 全篇幅三入口路由器** | 3 入口（试写/整稿/连载）× 8 篇幅 × 9 渠道 × `delivery` 门禁隔离（整稿豁免连载章末钩子）+ 首屏 300 字实验室 | `scripts/ncclib/narrative/routing.py`、`scripts/ncclib/quality/chapter_check.py` | `ncc_state.py route set\|show\|lab` |
| **M2 制度权谋做局与编织引擎** | 内置 13 套系统防崩原型、社会制度红线与八大领域权谋做局；反派防降智强校验；写前 IF 三分支风险推演；Strand Weave 三线节拍与双时间线信息差审计 | `scripts/ncclib/narrative/schemes.py`、`src/ncc_shared/craft/engine.py` | `ncc_state.py scheme query\|trace\|combo\|plan\|branch\|weave` |
| **M3 群像声口与叙述距离引擎** | 双角色即兴对戏沙盒（四维声口指纹、双层潜台词、自由间接引语/内心沉默）与遮名对白盲测器 | `scripts/ncclib/quality/prose_craft.py` | `ncc_state.py prose dialogue-box\|blind-voice` |
| **M4 四步场景感官与语域工坊** | 内置 24+ 感官描写模块、12 套名场面组合包与 4 大生态强动词语域，按需自动装入写手包 | `scripts/ncclib/quality/prose_craft.py`、`scripts/ncclib/narrative/scenes.py` | `ncc_state.py prose assemble`、`ncc_state.py pack` |
| **M5 深层句法去 AI 与文风自进化** | 均质句长、平衡对偶、安全隐喻与语域串台、段尾强行升华、载体排版呼吸五维检测；作者亲手改稿 `learn-diff` 文笔蒸馏 | `src/ncc_shared/quality/mechanical.py`、`scripts/ncclib/quality/prose_craft.py` | `ncc_state.py prose deep-check\|learn-diff`、`check_chapter.py` |
| **M6 五轮改稿与九大症状急救室** | 倒列场景删留审计（四把标尺）、五轮非破坏分版留档状态机、连载平庸鸡肋章阻断器、九大症状最小改动半径急救处方 | `scripts/ncclib/quality/clinic.py` | `ncc_state.py clinic reverse-audit\|pass-init\|pass-advance\|pass-status\|mediocrity-check\|rescue` |
| **M7 作家功力陪练系统** | 非覆盖式主编逐段损益讲评、同题六篇幅×三题材异写靶场、15 分钟靶向微练习（含拆书 L3 零专名边界守卫）、跨章笔力成长画像 | `scripts/ncclib/assets/coaching.py` | `ncc_state.py coach critique\|same-topic\|drill\|growth` |
| **M8 安静工程底座与开放生态** | `vendor status\|vet` 选装工具探针与安全筛查；别名感知内存 FTS5/BM25 混合召回；写手包 12k 优先级硬裁剪；跨平台排他锁与写后 `autocommit`；只读 MCP 工艺工具；免 DB 离线看板增强 | `scripts/ncclib/foundation/vendor_probe.py`、`scripts/ncclib/assets/hybrid_recall.py`、`scripts/ncclib/narrative/autocommit.py`、`src/ncc_data/mcp/server.py`、`scripts/ncclib/narrative/delivery.py` | `ncc_state.py vendor\|recall\|pack\|autocommit\|dashboard`、MCP 只读工具 |

## 四、质量验收与兼容契约

1. **零受管依赖与零外部本机硬链接**：`pyproject.toml` 与 `package.json` 零新增外部依赖，全仓零本机外部资料库路径或挂载耦合，源码与独立 wheel 均开箱即用。
2. **既有契约向后兼容**：默认 `ncc_state.py init`、`status`、`chapter add`、`promise`、`gate` 的冻结运行契约与 52 个旧命令签名保持兼容；`POLICY_HASH` 与 PostgreSQL 既定连接参数保持不变。
3. **全量质量门禁**：整稿交付零连载红线污染；铁律九写手隔离与七律一致性自检（`check_plugin.py -v`）、机械层锚定章回归（`ncc_eval.py mech`）、文件 CLI 全量单测、`tests/unit` 与 wheel 独立加载校验全绿。
