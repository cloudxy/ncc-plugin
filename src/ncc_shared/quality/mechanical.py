"""Shared deterministic prose mechanical precheck (standard-library only, zero model calls).

Extracted verbatim from scripts/ncclib/quality/chapter_check.py with unchanged regexes,
word lists, and thresholds so CLI check_chapter / ncc_eval and Studio Worker share one kernel.
"""

from __future__ import annotations

import re
import statistics
from collections.abc import Iterable

from ncc_shared.capabilities import CAPABILITIES

HAN_RE = re.compile(r"[一-鿿]")
REV_LINE = re.compile(r"^\s*rev\s*\d+\s*[:：].*$", re.M)

DEFAULT_MECHANICAL_CFG: dict[str, int] = {
    "words_min": 3000,
    "words_max": 5000,
    "para_max": 200,
    "sentence_commas_max": 10,
    "dialogue_run_max": 10,
    "ai_level1_max": 3,
}

# A 级：五星句式，命中一处即须改
BLOCK_PATTERNS: dict[str, str] = {
    "不是A，而是B": r"不是[^，。！？\n]{1,20}[，,]\s*(?:而)?是",
}

# A 级：其余高危句式（正则），与一级禁用词合计计数
HIGH_RISK_PATTERNS: dict[str, str] = {
    "，带着……（万能状语）": r"[，,]带着(?:一丝|一抹|几分|些许)",
    "他/她知道……（直接告知）": r"[他她]知道[^道]",
    "眼中闪过／嘴角勾起": r"眼中闪过|嘴角勾起",
    "心中涌起一股": r"心中涌起一股|心头涌起一股",
    "命运的齿轮／棋局／獠牙": r"(?:命运|宿命)[^。！？\n]{0,6}(?:齿轮|棋局|獠牙)",
    "这一刻终于明白": r"这一刻[，,]?[他她]?终于(?:明白|意识到)",
}

DEFAULT_LEVEL1_WORDS: tuple[str, ...] = tuple(CAPABILITIES["check_words"]["level1"])
DEFAULT_ANACHRONISM_WORDS: tuple[str, ...] = tuple(CAPABILITIES["check_words"]["anachronism"])

# B 级：二级词（密度控制）与总结、预告句式
LEVEL2_DENSITY_WORDS: list[str] = ["缓缓", "微微", "轻轻", "淡淡"]
SUMMARY_PATTERNS: dict[str, str] = {
    "才刚刚开始": r"才刚刚开始",
    "从这一刻开始": r"从这一刻(?:开始|起)",
    "他/她这才意识到": r"[他她]这才意识到",
    "他/她不知道的是（章末空泛预告）": r"[他她]不知道的是",
}

HONORIFIC_MISUSE: dict[str, str] = {
    "敬称用在自己身上": r"我(?:的|家)?(?:令尊|令堂|令郎|令爱|令兄|令妹|贵府|尊夫人)",
    "谦称用在对方身上": r"(?:你|您)(?:的)?(?:家父|家母|家兄|舍弟|舍妹|寒舍|拙荆|犬子)",
}
EARLY_DAY = r"初[一二三四五六七八]|月初|二十[五六七八九]|月底|朔日|晦日"
FULL_MOON = r"满月|圆月|月圆|月如银盘|一轮明月"
MID_DAY = r"十五|十六|望日"
CRESCENT = r"月牙|弯月|新月|残月|一钩"

QUOTE_OPEN = "“「『\""
QUOTED = re.compile(r"“[^”]*”|「[^」]*」|『[^』]*』|\"[^\"]*\"")
TERMINAL = "。！？!?…”」』）)】》~—＿"

ENGINEERING_HARD: list[str] = [
    "细纲",
    "章纲",
    "卷纲",
    "场景卡",
    "情节点",
    "写手包",
    "写作简报",
    "知识点清单",
    "承诺台账",
    "知情台账",
    "知识台账",
    "状态事件",
    "故事审",
    "任务描述",
]
ENGINEERING_SOFT: dict[str, str] = {
    "本章": r"本章(?!程|法)",
    "上一章": r"上一章",
    "下一章": r"下一章",
    "前文": r"前文(?!明|化|件|字)",
    "后文": r"后文(?!件|字)",
    "伏笔": r"伏笔",
    "读者": r"读者",
}
PLACEHOLDER_HARD: dict[str, str] = {
    "乱码": r"\ufffd",
    "括号省略": r"[（(](?:此处|以下|这里|下文|后续)?\s*(?:省略|略)(?:去|过)?[^）)]{0,10}[）)]",
    "占位符": r"未完待续|TODO|占位符|placeholder",
    "英文 AI 腔": r"(?m)^(?:Sure|Certainly|Here'?s|As an AI|I (?:cannot|can't|am unable|apologize))",
}
PLACEHOLDER_SOFT: dict[str, str] = {
    "AI 自指": r"作为(?:一个)?(?:AI|人工智能|大?语言模型|智能助手)(?:语言模型|大?模型|助手)?(?=[，,。、；;：:！!？?\s]|我|无法|不能|$)",
    "生成拒绝语": r"我(?:无法|不能)(?:继续(?:写|创作|生成|下去)|生成|创作|续写)",
}
BODY = r"(?:指尖|指节|指腹|喉结|喉咙|呼吸|心跳|心脏|眼皮|睫毛|眉心|眉头|嘴角|唇角|下颌|脊背|后背|头皮|太阳穴)"
TIC = r"(?:微微|轻轻|一紧|一顿|一僵|一滞|一窒|泛白|发白|发紧|收紧|滚动|颤动|颤了|发颤|蜷缩|蜷起|绷紧|一跳|跳了一下|发麻|发凉|一沉|一松)"
STOCK_REACTION = re.compile(BODY + r"[^。！？\n“”「」]{0,6}?" + TIC)

BALANCED_ANTITHESIS_PATTERNS: dict[str, str] = {
    "既……又……平衡状语": r"既(?:带着|有着|透着|显得|保留|保持|充满)[^，。！？\n]{1,18}[，,]\s*又(?:流露出|透出|带着|不失|藏着|显得|充满)",
    "不仅是……更是……": r"不仅是[^，。！？\n]{1,20}[，,]\s*更是",
    "平衡双形容词对偶": r"(?:平静|克制|温柔|冷漠|疏离|滚烫|炽热|决绝|脆弱|优雅|残忍|沉稳)而(?:又)?(?:疏离|克制|滚烫|炽热|决绝|脆弱|温柔|冷漠|坚定|优雅|残忍|从容)",
}
SAFE_METAPHOR_PATTERNS: dict[str, str] = {
    "斑驳光影/窗棂": r"斑驳的(?:光影|窗棂|树影|墙面)",
    "空气/时间凝固": r"(?:空气|时间)(?:仿佛|在这一刻|瞬间|似乎)?(?:凝固|静止)",
    "冰雪消融/重锤/惊涛": r"在冰雪中消融|无声的(?:诉说|抗议|宣判|控诉)|像一记重锤敲在心上|眼底掀起了惊涛骇浪",
}
REGISTER_LEAK_PATTERNS: dict[str, str] = {
    "译制腔/空泛抽象语": r"灵魂的共鸣|命运的馈赠|某种意义上来说|不得不承认的是|喔[，,]?老天|仿佛整个世界都安静了下来",
}
TAIL_MORALIZING_PATTERNS: dict[str, str] = {
    "原来这就是……": r"原来这就是(?:所谓)?(?:人生|成长|人性|时代|宿命|江湖|命运)",
    "或许这就是……的意义": r"或许[，,]?这(?:便|就)是[^。！？\n]{2,22}的(?:意义|答案|宿命|真谛|代价)",
    "在这一刻升华/和解": r"在这一刻[^。！？\n]{0,20}(?:得到了升华|达成了和解|找到了真谛|归于圆满)",
    "历史车轮/时代一粒灰": r"历史的车轮(?:滚滚向前)?|时代的一粒(?:灰|尘)",
}
PRINT_PLATFORMS = frozenset({"文学期刊", "实体出版", "豆瓣阅读"})


def strip_md(text: str) -> str:
    return re.sub(r"^[#>*\-|`\s]+", "", text, flags=re.M)


def han_count(text: str) -> int:
    return len(HAN_RE.findall(strip_md(REV_LINE.sub("", text or ""))))


def narration_of(text: str) -> str:
    return QUOTED.sub("", text)


def mask_waived(text: str, snippets: Iterable[str]) -> str:
    for s in snippets:
        text = text.replace(s, "＿" * len(s))
    return text


def honorific_and_lunar_warnings(
    text: str,
    *,
    era: str = "",
    anachronism_words: Iterable[str] | None = None,
) -> list[str]:
    warns: list[str] = []
    if era in ("古代", "架空古代"):
        words = list(DEFAULT_ANACHRONISM_WORDS if anachronism_words is None else anachronism_words)
        hits = {w: text.count(w) for w in words if text.count(w)}
        if hits:
            warns.append("底蕴：时代错置词（" + era + "）：" + "，".join(f"{k}×{v}" for k, v in hits.items()))
    for k, pat in HONORIFIC_MISUSE.items():
        found = re.findall(pat, text)
        if found:
            warns.append(f"底蕴：{k}：{'、'.join(found[:5])}")
    for sent in re.split(r"[。！？!?\n]", text):
        if re.search(EARLY_DAY, sent) and re.search(FULL_MOON, sent):
            warns.append(f"底蕴：月相与日期可能不符（月初或月底写了满月）：「{sent.strip()[:40]}」")
        elif re.search(MID_DAY, sent) and re.search(CRESCENT, sent):
            warns.append(f"底蕴：月相与日期可能不符（十五前后写了月牙）：「{sent.strip()[:40]}」")
    return warns


def avoidance_warnings(raw: str, cfg: dict) -> list[str]:
    """规避点（长段、长句、对白流）。只告警。"""
    warns: list[str] = []
    paras = [p.strip() for p in strip_md(raw).splitlines() if p.strip()]
    long_p = [i for i, p in enumerate(paras, 1) if len(HAN_RE.findall(p)) > cfg["para_max"]]
    if long_p:
        warns.append(
            f"规避点：长段 {len(long_p)} 处（单段超过 {cfg['para_max']} 字，手机上满屏，读者会扫过去）："
            f"第 {'、'.join(map(str, long_p[:5]))} 段"
        )
    sents = re.split(r"[。！？!?…\n]+", strip_md(raw))
    long_s = [s.strip() for s in sents if s.count("，") + s.count(",") >= cfg["sentence_commas_max"]]
    if long_s:
        warns.append(f"规避点：长句 {len(long_s)} 处（一句 {cfg['sentence_commas_max']} 个逗号以上）：「{long_s[0][:30]}……」")
    run = best = start = best_start = 0
    for i, p in enumerate(paras, 1):
        if p[0] in QUOTE_OPEN:
            start = i if run == 0 else start
            run += 1
            if run > best:
                best, best_start = run, start
        else:
            run = 0
    if best >= cfg["dialogue_run_max"]:
        warns.append(
            f"规避点：对白流——第 {best_start}–{best_start + best - 1} 段连续 {best} 段以引号开头，"
            "中间没有动作、神态或叙述"
        )
    return warns


def dialogue_share(raw: str) -> float | None:
    body = strip_md(raw)
    total = len(HAN_RE.findall(body))
    inside = sum(len(HAN_RE.findall(m)) for m in re.findall(r"[“「『\"]([^”」』\"]*)[”」』\"]", body))
    return round(inside / total, 2) if total else None


def degeneration_findings(raw: str) -> tuple[list[str], list[str]]:
    """返回 (必须修, 只告警)。修订注记不算正文。"""
    body = strip_md(re.sub(r"(?m)^\s*#{1,6}\s.*$", "", REV_LINE.sub("", raw))).strip()
    body = re.sub(r"\A第[一二三四五六七八九十百千零〇0-9]+章[^\n]*\n", "", body).strip()
    hard: list[str] = []
    soft: list[str] = []
    if not body:
        return ["正文为空"], soft
    if body[-1] not in TERMINAL:
        hard.append(f"结尾像是截断了：最后一句「{body[-20:]}」没有收句标点")
    narr = narration_of(body)
    sents = [s.strip() for s in re.split(r"[。！？!?…\n]+", narr) if len(HAN_RE.findall(s)) >= 12]
    repeated = {s: sents.count(s) for s in set(sents) if sents.count(s) >= 3}
    if repeated:
        s, k = max(repeated.items(), key=lambda x: x[1])
        hard.append(f"复读：「{s[:24]}」在叙述里出现 {k} 次")
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    for idx in range(len(lines) - 1):
        a, b = lines[idx], lines[idx + 1]
        if a == b and a[0] not in QUOTE_OPEN and len(HAN_RE.findall(a)) >= 8:
            hard.append(f"复读：相邻两行一模一样「{a[:24]}」")
            break
    for label, pat in PLACEHOLDER_HARD.items():
        m = re.search(pat, body)
        if m:
            hard.append(f"占位或元信息：{label}「{m.group(0)[:20]}」")
    for label, pat in PLACEHOLDER_SOFT.items():
        m = re.search(pat, narr)
        if m:
            hard.append(f"元信息泄漏：{label}「{m.group(0)[:20]}」")
    dialogue = "".join(QUOTED.findall(body))
    eng = [w for w in ENGINEERING_HARD if w in narr]
    if eng:
        hard.append("工程词漏进叙述：" + "、".join(eng) + "（改成角色能感知的事件或时间）")
    soft_eng = [w for w, pat in ENGINEERING_SOFT.items() if re.search(pat, narr)] + [
        w for w in ENGINEERING_HARD if w in dialogue
    ]
    chap = re.findall(r"第[一二三四五六七八九十百千0-9]+章", narr)
    if chap:
        soft_eng.append(chap[0])
    if soft_eng:
        soft.append(
            "元信息：叙述里有「" + "、".join(dict.fromkeys(soft_eng)) + "」，确认是故事里的东西，不是写作用语"
        )
    return hard, soft


def stock_reaction_warnings(text: str) -> list[str]:
    hits = [m.group(0) for m in STOCK_REACTION.finditer(narration_of(text))]
    if len(hits) < 3:
        return []
    return [
        f"身体小动作标注情绪 {len(hits)} 处（{'、'.join(hits[:5])}）：只留有后果的，其余改成选择、台词、物件或后果"
    ]


def burstiness(text: str) -> dict | None:
    body = strip_md(text)
    sents = [s for s in re.split(r"[。！？!?…\n]+", body) if HAN_RE.search(s)]
    lens = [len(HAN_RE.findall(s)) for s in sents]
    if len(lens) < 5:
        return None
    mean = statistics.mean(lens)
    cv = statistics.pstdev(lens) / mean if mean else 0
    band = sum(1 for n in lens if 15 <= n <= 35) / len(lens)
    return {"sentences": len(lens), "mean_len": round(mean, 1), "cv": round(cv, 2), "mid_band_share": round(band, 2)}


def ai_findings_text(
    text: str,
    words: int,
    cfg: dict,
    *,
    level1_words: Iterable[str] | None = None,
) -> tuple[list[str], list[str], dict]:
    """AI 味分级（纯文本版本）：返回（必须修、只告警、明细）。"""
    problems: list[str] = []
    warns: list[str] = []
    block = {k: len(re.findall(p, text)) for k, p in BLOCK_PATTERNS.items()}
    block = {k: v for k, v in block.items() if v}
    if block:
        problems.append(
            "A 级五星句式（出现即须改，或把原句写进 03-文风/放行清单.md 并说明理由）："
            + "，".join(f"{k}×{v}" for k, v in block.items())
        )
    high = {k: len(re.findall(p, text)) for k, p in HIGH_RISK_PATTERNS.items()}
    high = {k: v for k, v in high.items() if v}
    level1 = list(DEFAULT_LEVEL1_WORDS if level1_words is None else level1_words)
    l1 = {w: text.count(w) for w in level1 if text.count(w)}
    a_hits = {**high, **l1}
    a_total = sum(a_hits.values())
    detail = "，".join(f"{k}×{v}" for k, v in sorted(a_hits.items(), key=lambda x: -x[1])[:8])
    if a_total > cfg["ai_level1_max"]:
        problems.append(f"A 级高危句式与一级禁用词合计 {a_total} 处 > {cfg['ai_level1_max']}：{detail}")
    elif a_total:
        warns.append(f"A 级命中 {a_total} 处（未超限）：{detail}")
    per_k = sum(text.count(w) for w in LEVEL2_DENSITY_WORDS) / max(words / 1000, 1)
    if per_k > 3:
        warns.append(f"B 级：缓缓/微微/轻轻/淡淡 每千字 {per_k:.1f} 次 > 3")
    summ = {k: len(re.findall(p, text)) for k, p in SUMMARY_PATTERNS.items()}
    summ = {k: v for k, v in summ.items() if v}
    if summ:
        warns.append("B 级总结升华或空泛预告：" + "，".join(f"{k}×{v}" for k, v in summ.items()))
    return problems, warns, {
        "block": block,
        "high_risk": high,
        "level1": l1,
        "level2_per_1000": round(per_k, 1),
        "summary": summ,
    }


def deep_syntax_findings(
    raw_text: str,
    *,
    delivery: str = "连载",
    platform: str = "",
    era: str = "",
    extra_cliches: Iterable[str] | None = None,
) -> tuple[list[str], dict]:
    """深层句法去 AI 四刀 + 载体排版呼吸检测（纯标准库，只告警与输出诊断明细）。"""
    warns: list[str] = []
    clean = strip_md(REV_LINE.sub("", raw_text or ""))
    narr = narration_of(clean)

    # 1. 一破均质句长催眠（连续 >=6 句落于 10-22 字且局部 CV < 0.20）
    narr_sents = [s.strip() for s in re.split(r"[。！？!?…\n]+", narr) if len(HAN_RE.findall(s)) >= 4]
    sent_lens = [len(HAN_RE.findall(s)) for s in narr_sents]
    monotone_runs: list[dict] = []
    idx = 0
    while idx < len(sent_lens):
        if 10 <= sent_lens[idx] <= 22:
            end = idx
            while end < len(sent_lens) and 10 <= sent_lens[end] <= 22:
                end += 1
            if end - idx >= 6:
                window = sent_lens[idx:end]
                mean_w = statistics.mean(window)
                cv_w = statistics.pstdev(window) / mean_w if mean_w else 0.0
                if cv_w < 0.20:
                    monotone_runs.append(
                        {
                            "start_sentence": idx + 1,
                            "count": end - idx,
                            "cv": round(cv_w, 2),
                            "sample": narr_sents[idx][:28],
                        }
                    )
            idx = end
        else:
            idx += 1
    if monotone_runs:
        first = monotone_runs[0]
        warns.append(
            f"句法去AI·均质句长：检测到 {len(monotone_runs)} 处连续匀速节拍"
            f"（如第 {first['start_sentence']} 句起连续 {first['count']} 句、CV={first['cv']}「{first['sample']}」）；"
            "建议长句蓄势后以 2–6 字短句落钉打破催眠感"
        )

    # 2. 二破平衡对偶与公文排比
    balanced_hits: dict[str, list[str]] = {}
    for label, pat in BALANCED_ANTITHESIS_PATTERNS.items():
        found = re.findall(pat, narr)
        if found:
            balanced_hits[label] = found[:4]
    balanced_total = sum(len(v) for v in balanced_hits.values())
    if balanced_total >= 2:
        detail = "；".join(f"{k}×{len(v)}" for k, v in balanced_hits.items())
        warns.append(f"句法去AI·平衡对偶：命中 {balanced_total} 处对称修辞（{detail}），建议改为不对称具象动作")

    # 3. 三破安全公用隐喻与语域串台
    metaphor_hits: dict[str, int] = {}
    for label, pat in SAFE_METAPHOR_PATTERNS.items():
        cnt = len(re.findall(pat, narr))
        if cnt:
            metaphor_hits[label] = cnt
    if extra_cliches:
        for cliché in extra_cliches:
            w = (cliché or "").strip()
            if len(w) >= 3 and w in narr:
                metaphor_hits[w] = narr.count(w)
    if metaphor_hits:
        detail = "、".join(f"{k}×{v}" for k, v in list(metaphor_hits.items())[:6])
        warns.append(f"句法去AI·安全隐喻：命中 {sum(metaphor_hits.values())} 处公用陈词（{detail}），建议换为视角人物职业偏锋感官")

    register_hits: dict[str, int] = {}
    for label, pat in REGISTER_LEAK_PATTERNS.items():
        cnt = len(re.findall(pat, narr))
        if cnt:
            register_hits[label] = cnt
    if register_hits:
        detail = "、".join(f"{k}×{v}" for k, v in register_hits.items())
        era_hint = f"（当前时代：{era}）" if era else ""
        warns.append(f"句法去AI·语域串台{era_hint}：{detail}，请改回人物身份口吻")

    # 4. 四砍段尾/章末强行升华
    paras = [p.strip() for p in clean.splitlines() if p.strip()]
    non_dialogue_paras = [p for p in paras if p[0] not in QUOTE_OPEN]
    tail_zone = "\n".join(non_dialogue_paras[-2:]) if non_dialogue_paras else ""
    tail_hits: list[str] = []
    for label, pat in TAIL_MORALIZING_PATTERNS.items():
        if re.search(pat, tail_zone):
            tail_hits.append(label)
    if tail_hits:
        warns.append(
            f"句法去AI·段尾升华：章末出现点题拔高（{'、'.join(tail_hits)}），建议删去总结，停在具体器物动作或半截未尽台词"
        )

    # 5. 五查载体排版呼吸（连载手机竖屏 vs 整稿出版长段）
    dense_runs = 0
    if delivery == "连载" and platform not in PRINT_PLATFORMS:
        run_len = 0
        for p in paras:
            if p[0] not in QUOTE_OPEN and len(HAN_RE.findall(p)) > 110:
                run_len += 1
                if run_len == 3:
                    dense_runs += 1
            else:
                run_len = 0
        if dense_runs:
            warns.append(
                f"排版呼吸：检测到 {dense_runs} 处连续 3 段以上超 110 字无对白切分的手机竖屏密闭文字墙，建议穿插动作短段呼吸"
            )

    meta = {
        "monotone_runs": monotone_runs,
        "balanced_antithesis": balanced_hits,
        "safe_metaphors": metaphor_hits,
        "register_leaks": register_hits,
        "tail_moralizing": tail_hits,
        "mobile_dense_runs": dense_runs,
        "delivery": delivery,
        "platform": platform,
        "total_issues": (
            len(monotone_runs)
            + (balanced_total if balanced_total >= 2 else 0)
            + sum(metaphor_hits.values())
            + sum(register_hits.values())
            + len(tail_hits)
            + dense_runs
        ),
    }
    return warns, meta


def run_mechanical_precheck(
    raw_text: str,
    *,
    cfg: dict | None = None,
    level1_words: Iterable[str] | None = None,
    anachronism_words: Iterable[str] | None = None,
    era: str = "",
    target_band: tuple[int, int] | list[int] | None = None,
    waived: Iterable[str] = (),
    delivery: str = "连载",
    platform: str = "",
    extra_cliches: Iterable[str] | None = None,
) -> dict:
    """Zero-model-call deterministic prose mechanical precheck for Worker & CLI."""
    merged_cfg = {**DEFAULT_MECHANICAL_CFG, **(cfg or {})}
    raw = raw_text or ""
    waived_list = [s for s in waived if isinstance(s, str) and s.strip()]
    masked = mask_waived(raw, waived_list) if waived_list else raw
    words = han_count(raw)
    problems: list[str] = []
    warnings: list[str] = []

    hard, soft = degeneration_findings(masked)
    problems.extend(hard)
    warnings.extend(soft)

    ai_problems, ai_warns, ai = ai_findings_text(masked, words, merged_cfg, level1_words=level1_words)
    problems.extend(ai_problems)
    warnings.extend(ai_warns)
    ai["waived_snippets"] = len(waived_list)

    warnings.extend(honorific_and_lunar_warnings(masked, era=era, anachronism_words=anachronism_words))
    warnings.extend(avoidance_warnings(raw, merged_cfg))
    warnings.extend(stock_reaction_warnings(masked))
    deep_warns, deep_meta = deep_syntax_findings(
        masked,
        delivery=delivery,
        platform=platform,
        era=era,
        extra_cliches=extra_cliches,
    )
    warnings.extend(deep_warns)

    rhythm = burstiness(raw) or {}
    rhythm["dialogue_share"] = dialogue_share(raw)

    band_out = None
    length_status = "ok"
    if target_band and len(target_band) == 2:
        lo, hi = int(target_band[0]), int(target_band[1])
        if 0 < lo <= hi:
            band_out = [lo, hi]
            if words < lo:
                length_status = "under"
            elif words > hi:
                length_status = "over"

    status = "blocked" if problems else ("needs_decision" if length_status in {"under", "over"} else "ready")
    return {
        "status": status,
        "pass": status == "ready",
        "han_words": words,
        "band": band_out,
        "length_status": length_status,
        "ai": ai,
        "deep_syntax": deep_meta,
        "rhythm_reference": rhythm,
        "problems": problems,
        "warnings": warnings,
    }
