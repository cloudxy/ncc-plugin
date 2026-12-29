#!/usr/bin/env python3
"""check_chapter.py — 章节机械检查（确定性脚本，替代 LLM 自评）。

用法: check_chapter.py <书目录> <章号seq> [章文件路径]

结论（JSON 里的 status，与退出码一致）:
  ready           0  可以进审稿
  blocked         1  有必须修的问题（下列标"必须修"的项），就地修完重跑
  needs_decision  3  只是字数不在区间：不让写手补写或重写（硬凑会注水），交作者定——收下当前长度
                     （ncc_state.py chapter length --accept）、改场景卡或字数范围后重写、或不要这章；
                     超长先让 editor 做一次只删不加的压缩（chapter length --compressed），仍超再问作者
  （用法错误退出 2）

检查项:
  1. 字数：汉字数与本章区间（场景卡「字数范围：A-B」，没写就用 ncc.config.yaml 的 words_min/words_max，
     默认 3000–5000）；不在区间 → needs_decision；作者收下过且正文未改 → 视为通过
  2. book.json 该章已登记章尾钩子（type + intensity）（必须修）
  3. AI 味分级（M3-5）：
       A 级（计入退出码）：五星句式"不是A，而是B"出现即须改；其余高危句式与一级禁用词合计超过 ai_level1_max（默认 3）
       B 级（只告警）：二级词密度（缓缓/微微/轻轻/淡淡 每千字 > 3）、总结升华句式、章末空泛预告
     作者放行：03-文风/放行清单.md 里用「」括起的原句不计入（有意为之，须写理由）
  4. 水章：本章未建立、推进或兑现任何读者向承诺（读 06-台账/承诺台账.json；无台账则告警跳过）
  5. 句长起伏（诊断参考，不计入退出码）：句长变异系数、落在 15–35 字"舒适区"的句子占比
  6. 底蕴提醒（M4，只告警，交 continuity 核对）：时代错置词（book.json era 为古代或架空古代时启用，
     可在 01-设定/时代错置词.md 追加本书的词）、敬称谦称用反、月相与日期不符；并列出本章用到的知识台账条目
  7. 规避点（M5，只告警）：长段（单段超过 para_max 汉字，默认 200）、长句（一句 sentence_commas_max 个逗号以上，
     默认 10）、对白流（连续 dialogue_run_max 段以引号开头，默认 10）；对话占比只作参考
  8. 文风漂移（M6，只告警）：有 03-文风/文风指纹.json 时，对照句长、段长、对话占比、人称
  9. 退化与元信息（v1.1）：
       必须修：长句复读（叙述里同一句 ≥12 字出现 3 次以上，或相邻两行一模一样）、结尾截断（末字不是收句标点）、
               占位与拒绝语（此处省略、TODO、未完待续、乱码、"作为AI"、"我无法继续写"）、
               叙述里出现纯工程词（细纲、章纲、场景卡、情节点、写手包、写作简报、承诺台账……）
       只告警：叙述里的"本章、上一章、下一章、伏笔、读者、前文"等词，台词里的工程词，场景卡原句照搬进正文，
               用身体小动作标注情绪（指尖、指节、喉结、呼吸、心跳……）超过 2 处

只数汉字、剔除 Markdown 标记与修订注记（rev N:）。
AI 味词表与句式整理自 oh-story-claudecode 的 story-deslop（MIT License，Copyright (c) 2025-2026 oh-story-claudecode），
只借清单，判定逻辑为本插件自写；退化检查、欠字不补与身体小动作的处理借鉴其 check-degeneration 与
craft-stock-reaction 实验（v0.8.4，MIT），代码为本插件自写。规避点的三条整理自作者自有的 novel_guide「13 规避点」。
"""
import json
import re
import sys
from pathlib import Path

from ncc_shared.quality.mechanical import (
    BLOCK_PATTERNS,
    BODY,
    CRESCENT,
    EARLY_DAY,
    ENGINEERING_HARD,
    ENGINEERING_SOFT,
    FULL_MOON,
    HAN_RE,
    HIGH_RISK_PATTERNS,
    HONORIFIC_MISUSE,
    LEVEL2_DENSITY_WORDS,
    MID_DAY,
    PLACEHOLDER_HARD,
    PLACEHOLDER_SOFT,
    QUOTE_OPEN,
    QUOTED,
    STOCK_REACTION,
    SUMMARY_PATTERNS,
    TERMINAL,
    TIC,
    ai_findings_text,
    avoidance_warnings,
    burstiness,
    deep_syntax_findings,
    degeneration_findings,
    dialogue_share,
    honorific_and_lunar_warnings,
    mask_waived,
    narration_of,
    stock_reaction_warnings,
    strip_md,
)

from ..assets.learning import style_drift_lines
from ..foundation.core import (
    EVOLUTION,
    FACTS,
    PROMISES,
    REGISTRY,
    REV_LINE,
    L,
    han_words,
    load_cfg,
    overlay_values,
    sha16,
    with_words,
)
from ..narrative.ledgers import chapter_touches
from ..narrative.scenes import length_band, scene_path

__all__ = [
    "ANACHRONISM_WORDS",
    "BLOCK_PATTERNS",
    "BODY",
    "CRESCENT",
    "EARLY_DAY",
    "ENGINEERING_HARD",
    "ENGINEERING_SOFT",
    "FULL_MOON",
    "HAN_RE",
    "HIGH_RISK_PATTERNS",
    "HONORIFIC_MISUSE",
    "LEVEL1_WORDS",
    "LEVEL2_DENSITY_WORDS",
    "MID_DAY",
    "PLACEHOLDER_HARD",
    "PLACEHOLDER_SOFT",
    "QUOTE_OPEN",
    "QUOTED",
    "STOCK_REACTION",
    "SUMMARY_PATTERNS",
    "TERMINAL",
    "TIC",
    "ai_findings",
    "avoidance_warnings",
    "burstiness",
    "deep_syntax_findings",
    "degeneration_findings",
    "dialogue_share",
    "find_chapter",
    "han_count",
    "hook_handoff_warnings",
    "knowledge_warnings",
    "load_config",
    "main",
    "mask_waived",
    "narration_of",
    "scene_copy_warnings",
    "stock_reaction_warnings",
    "strip_md",
    "waived_snippets",
]

# A 级：一级禁用词（真人语料里几乎不出现的 AI 特有词）：在注册表 check_words.level1，作者覆盖层可增删
LEVEL1_WORDS = REGISTRY["check_words"]["level1"]
# 古代背景下的时代错置词（只告警；穿越者等有意为之的写进放行清单）：在注册表 check_words.anachronism，作者覆盖层可增删
ANACHRONISM_WORDS = REGISTRY["check_words"]["anachronism"]


def knowledge_warnings(book_dir: Path, text: str):
    era = ""
    bj = book_dir / "book.json"
    if bj.exists():
        try:
            era = json.loads(bj.read_text("utf-8")).get("era", "")
        except json.JSONDecodeError:
            pass
    words = None
    if era in ("古代", "架空古代"):
        words = with_words(ANACHRONISM_WORDS, overlay_values(book_dir).get("check.anachronism_words"))
        extra = book_dir / L("anachronism")
        if extra.exists():
            words += [w.strip() for w in re.findall(r"^[-*]\s*(\S+)", extra.read_text("utf-8"), flags=re.M)]
    warns = honorific_and_lunar_warnings(text, era=era, anachronism_words=words)
    facts = {}
    fp = book_dir / FACTS
    if fp.exists():
        try:
            facts = json.loads(fp.read_text("utf-8")).get("facts", {})
        except json.JSONDecodeError:
            pass
    used = [f"{k}={v.get('value')}" for k, v in facts.items() if k in text]
    return warns, used


def load_config(book_dir: Path):
    return load_cfg(book_dir)


def find_chapter(book_dir: Path, seq: int, explicit: str):
    if explicit:
        p = Path(explicit)
        return p if p.exists() else None
    for pat in (f"第{seq:04d}章-*.md", f"第{seq}章-*.md"):
        hits = sorted((book_dir / L("chapters")).glob(pat))
        if hits:
            return hits[0]
    return None


def han_count(text: str) -> int:
    return han_words(text)


def scene_copy_warnings(book_dir: Path, seq: int, raw: str):
    """场景卡原句照搬进正文（只告警）：场景卡是给写手的意图，不是正文。"""
    card = scene_path(book_dir, seq)
    if not card.exists():
        return []
    norm = lambda s: "".join(HAN_RE.findall(s))
    body = norm(raw)
    hits = []
    for m in re.finditer(r"^[-*]\s*([^：:\n]{1,6})[：:]\s*(.+)$", card.read_text("utf-8"), flags=re.M):
        field = m.group(1).strip()
        for value in re.split(r"　+", m.group(2)):
            v = norm(value.split("：", 1)[-1])
            if len(v) >= 10 and any(v[i:i + 10] in body for i in range(0, len(v) - 9, 2)):
                hits.append(field)
                break
    if not hits:
        return []
    extra = "；「默认写法」是要绕开的走法，更不该出现在正文里" if "默认写法" in hits else ""
    return ["场景卡照搬：「" + "、".join(dict.fromkeys(hits)) + "」一栏的原句进了正文，改成演出来的戏" + extra]


def hook_handoff_warnings(book_dir: Path, seq: int, raw: str):
    """跨章断章承接提醒：上一章登记了高强断章定格句与下一章待接事件时，检查本章前 350 字是否有呼应词。"""
    if seq <= 1:
        return []
    bj = book_dir / "book.json"
    if not bj.exists():
        return []
    try:
        d = json.loads(bj.read_text("utf-8"))
    except json.JSONDecodeError:
        return []
    prev = next((c for c in d.get("chapters", []) if c.get("seq") == seq - 1), None)
    if not prev:
        return []
    hk = prev.get("hook") or {}
    end_next = (prev.get("end") or {}).get("next") or ""
    line = (hk.get("line") or "").strip()
    cue = line + end_next
    if (hk.get("intensity") or 0) < 4 or len(HAN_RE.findall(cue)) < 4:
        return []
    body = strip_md(re.sub(r"(?m)^\s*#{1,6}\s.*$", "", REV_LINE.sub("", raw))).strip()
    body = re.sub(r"\A第[一二三四五六七八九十百千零〇0-9]+章[^\n]*\n", "", body).strip()
    opening = "".join(HAN_RE.findall(body))[:350]
    src = "".join(HAN_RE.findall(cue))
    grams = {src[i:i + 2] for i in range(len(src) - 1)}
    label = (line or end_next)[:24]
    if grams and not any(g in opening for g in grams):
        return [f"跨章断章承接：上一章结尾定格在「{label}」，本章前 300 字未见呼应词，请审稿核实是否正面秒接"]
    return []


def waived_snippets(book_dir: Path):
    p = book_dir / L("waivers")
    if not p.exists():
        return []
    return [s for s in re.findall(r"「([^」]+)」", p.read_text("utf-8")) if s.strip()]


def ai_findings(book_dir: Path, text: str, words: int, cfg: dict):
    """AI 味分级（M3-5）：返回（必须修、只告警、明细）。一级词按注册表＋作者覆盖层。"""
    level1 = with_words(LEVEL1_WORDS, overlay_values(book_dir).get("check.level1_words"))
    return ai_findings_text(text, words, cfg, level1_words=level1)


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(2)
    book_dir = Path(sys.argv[1])
    seq = int(sys.argv[2])
    explicit = sys.argv[3] if len(sys.argv) > 3 else ""
    problems, warns = [], []

    f = find_chapter(book_dir, seq, explicit)
    if not f:
        print(json.dumps({"seq": seq, "pass": False,
                          "problems": [f"找不到章节文件（04-正文/第{seq:04d}章-*.md）"]}, ensure_ascii=False))
        sys.exit(1)
    raw = f.read_text("utf-8")
    cfg = load_config(book_dir)
    words = han_count(raw)
    lo, hi, band_src = length_band(book_dir, seq)

    hook, length_rec = None, {}
    route_delivery, route_platform, book_era = "连载", "", ""
    book_chapters = []
    bj = book_dir / "book.json"
    if bj.exists():
        try:
            d = json.loads(bj.read_text("utf-8"))
            book_chapters = d.get("chapters", [])
            ch = next((c for c in book_chapters if c.get("seq") == seq), {})
            hook, length_rec = ch.get("hook"), ch.get("length") or {}
            rt = d.get("route") or {}
            route_delivery = rt.get("delivery") or "连载"
            route_platform = rt.get("platform") or ""
            book_era = d.get("era") or ""
        except json.JSONDecodeError:
            warns.append("book.json 解析失败，跳过钩子核对")
    if route_delivery == "连载":
        if not hook or not hook.get("type") or not hook.get("intensity"):
            problems.append("book.json 未登记章尾钩子（type+intensity）")
        else:
            prev_types = [
                (c.get("hook") or {}).get("type")
                for c in book_chapters
                if c.get("seq") in (seq - 2, seq - 1)
            ]
            if len(prev_types) == 2 and all(t == hook.get("type") for t in prev_types):
                warns.append(
                    f"连续钩子同质：第 {seq - 2}–{seq} 章连续 3 章使用「{hook.get('type')}」，"
                    "建议在危机突袭、信息差揭晓、抉择悬停间错峰切换"
                )

    length = {"actual": words, "band": [lo, hi], "band_source": band_src, "status": "ok", "actions": []}
    if length_rec.get("accepted") is not None and length_rec.get("sha") == sha16(f):
        length["status"] = "accepted"
    elif words < lo:
        length.update(status="under", below_half=words < lo / 2, actions=[
            "收下当前长度（chapter length --accept）" + ("——不到下限一半，作者明确要才收（--force）" if words < lo / 2 else "（推荐）"),
            "改场景卡或字数范围后重写", "不要这章"])
    elif words > hi:
        length.update(status="over", compressed=bool(length_rec.get("compressed")), actions=(
            ["收下当前长度（chapter length --accept）", "拆章或改场景卡后重写"] if length_rec.get("compressed") else
            [f"editor 做一次只删不加的压缩，约删 {words - hi} 字（之后 chapter length --compressed）"]))

    hard, soft = degeneration_findings(mask_waived(raw, waived_snippets(book_dir)))
    problems += hard
    warns += soft

    # AI 味分级
    waived = waived_snippets(book_dir)
    text = mask_waived(raw, waived)
    ai_problems, ai_warns, ai = ai_findings(book_dir, text, words, cfg)
    problems += ai_problems
    warns += ai_warns
    ai["waived_snippets"] = len(waived)

    k_warns, facts_used = knowledge_warnings(book_dir, text)
    warns += k_warns
    warns += avoidance_warnings(raw, cfg)
    warns += style_drift_lines(book_dir, raw)
    warns += scene_copy_warnings(book_dir, seq, text)
    warns += stock_reaction_warnings(text)
    if route_delivery == "连载":
        warns += hook_handoff_warnings(book_dir, seq, raw)
    deep_warns, deep_meta = deep_syntax_findings(
        text,
        delivery=route_delivery,
        platform=route_platform,
        era=book_era,
    )
    warns += deep_warns
    rhythm = burstiness(raw) or {}
    rhythm["dialogue_share"] = dialogue_share(raw)

    # 水章
    ledger = book_dir / PROMISES
    touches = []
    if ledger.exists():
        try:
            items = json.loads(ledger.read_text("utf-8")).get("items", [])
            touches = chapter_touches(items, seq)
            if not touches:
                problems.append("水章：本章未建立、推进或兑现任何读者向承诺（先回写承诺台账，或补写推进）")
        except (json.JSONDecodeError, AttributeError):
            warns.append("承诺台账解析失败，跳过水章检测")
    else:
        warns.append("无承诺台账，跳过水章检测（v0.1 书先运行 ncc_state.py migrate）")

    status = "blocked" if problems else ("needs_decision" if length["status"] in ("under", "over") else "ready")
    result = {
        "seq": seq, "file": str(f), "status": status, "han_words": words,
        "band": [lo, hi], "delivery": route_delivery, "length": length, "hook": hook,
        "ai": ai, "deep_syntax": deep_meta,
        "rhythm_reference": rhythm,
        "facts_mentioned": facts_used,
        "promise_touches": [f"{i} {k}" for i, k in touches],
        "warnings": warns, "problems": problems, "pass": status == "ready",
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    sys.exit({"ready": 0, "blocked": 1, "needs_decision": 3}[status])


if __name__ == "__main__":
    main()
