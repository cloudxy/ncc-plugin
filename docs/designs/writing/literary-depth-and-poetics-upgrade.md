# 文学七重本体深度剖析与全方位创作升维方案

状态：已实施留档（L1–L10 十大文学升维模块、36 组双轨手术示范、汉语声律气口引擎、共轭沙盘核查、四大审稿防误杀豁免、18 项大师刻意练习与 17 个只读 MCP 已全部落地）
涉及范围：`src/ncc_shared/resources/`、`src/ncc_shared/craft/`、`src/ncc_shared/quality/`、`scripts/ncclib/`、`skills/`、`src/ncc_data/mcp/`、`eval/`
红线与授权边界：严守 **100% 原生自包含**（零外部本机资料库耦合、零新增第三方受管依赖）、**铁律九写手隔离**（写手与修订编辑零审稿词泄漏）、**七律七上下文预算**（静态 18 画像与动态 `PACK_BUDGET = 12000` 双受控）及冻结快照兼容性。

---

## 一、从“商业类型叙事机器”迈向“文学创作中心”的七重本体剖析

此前两轮升级已把工程账务（承诺/知情/知识/状态四账、SHA 鲜度绑定）与商业类型叙事（三维正交路由、热奈特时间三律、希区柯克信息差、古评初阶四刀与微观四律）推至高水位；本轮面向真正立得住、经得起反复重读的文学品格（兼顾严肃文学与封神级类型小说），补齐七重本体能力：

1. **思想与悲剧本体层**：从单一正邪博弈升维至**黑格尔善善相撞伦理悖论**、**巴赫金思想复调对位**（对手持有一套在其苦难经验中自洽的世界真理）与**俄狄浦斯/求仁反噬命运反讽弧**。
2. **人物人类学与潜意识层**：人物不再是孤立字段拼图，建立**人格面具 × 潜意识阴影六大心理防御机制**、福斯特圆形人物**极压破戒失态瞬**，以及全书**人物共轭星座**（暗影分身、X型交叉共轭体、妥协未来标本、人性锚点）。
3. **宏观叙事拓扑与空间诗学层**：建立**四维共轭拓扑引擎**（宏微双向传导共轭、人物 X 型镜像共轭、跨时空代际回声共轭、外局内伤同构共轭）、**昆德拉主题赋格变奏与异质文本冷热拼贴**，以及 **6 类巴赫金时空体与阈限空间诗学**。
4. **中式古典诗学与史传笔法全武库**：由古评 4 刀扩充至 **12 刀**——补齐**鲁迅式骨相白描与一字动词差、春秋笔法冷并置、司马迁互见法、赋比兴物候起兴、省笔计白当黑跳斩高潮、正犯对仗与隔章同构回环、礼制座次微物折冲、横云断岭与獭尾余波**。
5. **微观语言炼金术与汉语声律气口**：由“排毒去丑”升维至“炼字立神”——`micro_laws` 扩至 **9 律**（新增陌生化感知、通感移觉与客观对应物、语调—事件反向冷叙与悲喜交集、黑洞式沉默语法、归有光式肉身时间锚），并构建纯标准库**汉语声律气口分析器**（单音节骨相强动词密度、塑料四字套词淤积率、奇偶分句顿挫率、短句落钉率、煽情过载与喂饭解释率）。
6. **多元审美光谱与生态亲和度门控**：建立**八大审美基调**（凌厉快意、冷峻硬汉、烟火温润、诡谲幽玄、荒诞反讽、苍凉参差、深沉悲悯、史诗崇高），按平台包络自动做生态亲和路由——既不拿慢热严肃技法拖慢快节奏连载，也不拿快餐模板矮化厚重精品。
7. **阐释召唤结构与审稿/拆书文学防误杀**：在 `continuity`、`pulse`、`clinic` 与 Studio 评审提示中建立**四大高阶文学写法防误杀豁免**（省笔跳斩看余迹、春秋冷并置与反向冷叙不判情绪平淡、司马迁互见法与阴影破戒瞬不误判 OOC、物候起兴与肉身时间锚同享安静重力场保护），并在 `pulse` 成对比较加入**文学品格五维鉴赏尺**。

---

## 二、十大落地模块总览（L1–L10）

| 模块 | 核心落点 | 主要能力 |
|---|---|---|
| **L1 书魂与审美基调** | [craft_substrate.json](../../../src/ncc_shared/resources/craft_substrate.json)、[book.py](../../../scripts/ncclib/narrative/book.py)、[views.py](../../../scripts/ncclib/narrative/views.py)、[book-soul.md](../../../skills/ncc-new/references/book-soul.md) | 8 大审美基调、4 项思想复调与悲剧框架、`soul --register/--paradox/--irony-arc` 可选扩展 |
| **L2 人物人类学引擎** | [character.md](../../../skills/ncc-new/references/character.md)、[engine.py](../../../src/ncc_shared/craft/engine.py)、[scenes.py](../../../scripts/ncclib/narrative/scenes.py) | 6 类潜意识防御机制、4 类人物共轭星座、`build_pov_filter` 防御毛边动作投影 |
| **L3 四维共轭与赋格套盒** | [ledgers.py](../../../scripts/ncclib/narrative/ledgers.py)、[loops.py](../../../scripts/ncclib/narrative/loops.py) | 四维共轭拓扑 + 赋格/异质文本库、`promise add --conjugate-with` 双向绑定、`sandbox` 共轭脱钩共振预警 |
| **L4 巴赫金时空体诗学** | [engine.py](../../../src/ncc_shared/craft/engine.py)、[prose_craft.py](../../../scripts/ncclib/quality/prose_craft.py) | 6 类文学时空体（柜台门槛/围城/阈限渡口/科层走廊/死账舱/废墟叠影），融入 `prose blocking` |
| **L5 中式十二刀武库** | [craft_substrate.json](../../../src/ncc_shared/resources/craft_substrate.json)、[craft-canon.md](../../../skills/ncc/references/craft-canon.md) | `classical_knives` 由 4 刀扩至 12 刀，按生态亲和度自动注入写手包与规划简报 |
| **L6 汉语声律与语言九律** | [mechanical.py](../../../src/ncc_shared/quality/mechanical.py)、[prose_craft.py](../../../scripts/ncclib/quality/prose_craft.py) | `micro_laws` 扩至 9 律；新增 `analyze_chinese_prosody()` 与 `ncc_state.py prose prosody` 及四字套词淤积检测 |
| **L7 36 组双轨手术示范** | [prose_exemplars.json](../../../src/ncc_shared/resources/prose_exemplars.json) | 新增 `EX-25`–`EX-36` 共 12 组大师文学切片，全量零专名、零审稿词泄漏，延续 P1/P2 两级零串味跟投 |
| **L8 审稿防误杀与五维鉴赏** | [review-domains.md](../../../skills/ncc-review/references/review-domains.md)、[clinic.py](../../../scripts/ncclib/quality/clinic.py) | 四大文学写法防误杀豁免、`pulse` 文学品格五维鉴赏尺、`clinic mediocrity-check` 省笔/春秋/起兴重力豁免 |
| **L9 拆书透镜、18 题陪练与 MCP** | [transfer.md](../../../skills/ncc-deconstruct/references/transfer.md)、[coaching.py](../../../scripts/ncclib/assets/coaching.py)、[build_capabilities.py](../../../scripts/dev/builders/build_capabilities.py)、[server.py](../../../src/ncc_data/mcp/server.py) | L3 文学母法抽取透镜、`coach drill` 扩至 18 项与声律损益讲评、重编 `capabilities.json`、只读 MCP 扩至 17 工具（新增 `analyze_prose_prosody`） |
| **L10 评测防误杀回归** | [mechanical.json](../../../eval/mechanical.json)、[test_literary_depth.py](../../../tests/unit/creation/test_literary_depth.py)、[test_literary_depth_cli.py](../../../scripts/tests/narrative/test_literary_depth_cli.py) | 新增 `M10` 四字套词淤积阳性与 `M11` 骨相白描省笔冷叙阴性锚点，验证零误伤文学留白 |
