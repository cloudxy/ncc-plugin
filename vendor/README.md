# 外部借鉴参考与可选本地增强工具说明

本目录遵循 `AGENTS.md` 与 [source-vetting.md](../docs/engineering/source-vetting.md) 的非受管边界：

- **零受管第三方依赖**：以下借鉴项目与可选本地增强工具**绝不写入 `pyproject.toml`、`package.json` 或任何锁文件**，也不随插件包分发。
- **原生开箱即用**：`ncc-workflow` 内置完整写作工艺引擎（全篇幅三入口路由、深层去 AI 句法四刀、制度与权谋做局原型、四步场景感官与 12 套名场面组合包、分生态语域、五轮改稿与九大症状急救剧本），仅凭 Python 标准库即可 100% 独立运行，无需挂载任何外部私有库。
- **公私隔离**：`.gitignore` 与 `.zcodeignore` 已配置 `vendor/*` 与 `!vendor/README.md`，使用者在本目录下自行放置的任何参考代码或工具都不会进入 Git 仓库或插件包。

## 一、借鉴的开源小说创作插件与许可边界

详细来源与致谢同步维护在 [ACKNOWLEDGMENTS.md](../ACKNOWLEDGMENTS.md)。

| 参考项目 | 开源协议 | 借鉴内容与落点 | 许可与代码隔离边界 |
|---|---|---|---|
| `Narcooo/inkos` | AGPL-3.0 | 借鉴「MD/JSON 真相源 + SQLite FTS5 可重建内存检索投影」「落笔前 IF 多分支剧情风险推演」「多体裁创作模式切换」架构思想 | **严禁复制任何源码**；全部能力由本仓纯标准库独立重写 |
| `zenstory-ai/oh-story-claudecode` | MIT | 借鉴「双时间线信息差账本（作者真相 vs 读者认知）」「免 DB 单文件离线仪表盘」「AI 味与退化/身体套话检测」思想与清单参考 | 检测算法、数据结构与渲染逻辑均为本仓自研实现 |
| `lingfengQAQ/webnovel-writer` | GPL-3.0 | 借鉴「写后事务化候选实体/别名/状态抽取入账（`autocommit`）」与「Strand Weave 主线/暗线/情感三线编织节拍监控」思想 | **严禁复制任何源码**；全部抽取与监控逻辑由本仓独立实现 |
| `PenglongHuang/chinese-novelist-skill` | MIT | 借鉴「三层渐进式立书问答」「作者改稿偏好捕获」「连续同质章尾钩子防重复提醒」思想 | 由本仓结合铁律九与台账体系重新设计 |
| `LiPu-jpg/Openwrite` | Apache-2.0 | 借鉴「创作语义细粒度只读 MCP 工具」与「SHA 证据新鲜度绑定」工程理念 | 基于本仓只读 PostgreSQL 事务与原生工艺引擎独立实现 |

## 二、可选本地增强工具（使用者自主决定是否安装）

以下工具仅供使用者按需在本机环境自行安装，`ncc-workflow` 运行时自动探测，未安装时保持 100% 标准库完整运行：

| 工具 / 包 | 增强用途 | 未安装时的原生标准库能力 | 参考安装方式（可选） |
|---|---|---|---|
| `jieba` | 提升 `recall` 中文切词精度与实体/别名召回排序 | 内置 CJK 二元切词（bigram）+ SQLite FTS5 内存投影 | `pip install jieba` |
| `sqlite-vec` / `fastembed` | 支持本地离线向量语义重排 | 内置 BM25 + 别名扩展 + 精确命中加权排序 | 按项目文档自行在本地环境安装 |
| `pandoc` | 拆书与导入更多外部电子书/文档格式 | 内置纯标准库 Markdown / TXT / EPUB 3 读写 | `brew install pandoc` 或官方安装包 |
| `pypdf` | 拆书读取本地 PDF 样本 | 纯文本 / Markdown 直接拆书 | `pip install pypdf` |
| `autocorrect` / `languagetool` | 增强中英文排版空格与语病辅助提示 | 内置 `mechanical.py` 退化、底蕴与深层句法去 AI 四刀检测 | 按需本地安装，不进入受管依赖 |

## 三、探针与外部目录安全筛查命令

```bash
# 查看内置原生工艺引擎统计与可选本地增强工具探针状态
python3 scripts/cli/ncc_state.py vendor status

# 对使用者准备导入或参考的任意外部目录执行只读安全筛查（隔离 CLAUDE.md/AGENTS.md 与注入特征）
python3 scripts/cli/ncc_state.py vendor vet /path/to/external_dir
```

> **安全边界**：`vendor vet` 严格执行 [source-vetting.md](../docs/engineering/source-vetting.md)——隔离外部目录中的 `CLAUDE.md`、`AGENTS.md`、隐藏零宽字符与提示词注入模式，绝不把外部参考文件当作系统指令执行。
