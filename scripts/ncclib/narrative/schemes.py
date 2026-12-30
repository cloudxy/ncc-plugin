"""制度权谋做局沙盘、反派防降智校验、写前 IF 多分支推演与 Strand Weave 三线编织仪（M2）。"""

from __future__ import annotations

import json
import re
from pathlib import Path

from ncc_shared.craft import CraftEngine

from ..foundation.core import (
    EVENTS,
    FACTS,
    HAN,
    KNOWLEDGE,
    OPEN_STATES,
    PROMISES,
    WORK,
    die,
    ledger,
    load,
    now,
    parse_window,
    read_json,
    scene_path,
    split_names,
)
from .ledgers import chapter_touches, is_dropped, is_paid

INTEL_LEVELS = {
    1: "一级传闻（单源口风，极易为假饵，不可直接压重注）",
    2: "二级旁证（两处独立迹象互证，可做小规模试探）",
    3: "三级硬据（物证/账册/当面亲见，可做中层布局）",
    4: "四级锁死（多方交叉且留退路后手，方可发起掀桌终局）",
}


def _slug(text: str) -> str:
    cleaned = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9_-]+", "-", (text or "").strip()).strip("-")
    return cleaned[:24] or "博弈局"


def _han_len(text: str) -> int:
    return len(HAN.findall(text or ""))


def _cmd_query(a):
    engine = CraftEngine()
    dom = (a.domain or "all").strip()
    categories = ("system", "institution", "scheme") if dom == "all" else (dom,)
    res = engine.query_archetypes(
        a.query_text, categories=categories, genre=a.genre or "", role="outliner", top_k=a.top_k or 6
    )
    if getattr(a, "json", False):
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return
    print(f"# 内置制度与权谋原型检索（类别：{','.join(res['categories'])}）")
    for item in res.get("results") or []:
        cid = item.get("id") or "—"
        name = item.get("name") or item.get("title") or ""
        field = item.get("field") or item.get("sub_system") or item.get("category") or ""
        brief = item.get("steps") or item.get("summary") or item.get("leverage") or ""
        print(f"- [{cid}] {name}（{field}）：{str(brief)[:110]}")
    if not res.get("results"):
        print("- （未检索到匹配条目）")


def _cmd_trace(a):
    engine = CraftEngine()
    res = engine.trace_archetype(a.entry_id, role="outliner")
    if getattr(a, "json", False):
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return
    if not res.get("found"):
        die(f"未找到原型编号：{a.entry_id}")
    entry = res["entry"]
    print(f"# 原型追溯：{entry.get('id')} {entry.get('name') or ''}")
    for key, label in (
        ("field", "所属领域"),
        ("leverage", "底层杠杆"),
        ("prerequisites", "成立前提"),
        ("steps", "做局步骤"),
        ("psychology_and_info_gap", "心理诱导与信息差"),
        ("fatal_flaw", "致命破绽"),
        ("counter_play", "反杀破法"),
        ("summary", "核心要点"),
    ):
        if entry.get(key):
            print(f"- {label}：{entry[key]}")
    if entry.get("combo_refs"):
        print(f"- 可联动连环局：{'、'.join(entry['combo_refs'])}")


def _cmd_combo(a):
    engine = CraftEngine()
    res = engine.scheme_combos(a.entry_id)
    if getattr(a, "json", False):
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return
    if not res.get("found"):
        die(f"未找到做局编号：{a.entry_id}")
    print(f"# 连环局与三层局中局推演：{res['id']} {res['name']}（{res['field']}）")
    if res.get("peers"):
        print("## 推荐连环组合")
        for p in res["peers"]:
            print(f"- {p['id']} {p['name']}（{p['field']}）")
    print("## 三层局中局编排骨架")
    for line in res.get("nested_template") or []:
        print(f"- {line}")


def _cmd_plan(a):
    book_dir = Path(a.book_dir)
    d = load(book_dir)
    # 强制执行防降智铁律
    if not (a.villain or "").strip():
        die("防降智铁律拦截：必须指明对手/反派身份（--villain）")
    if _han_len(a.villain_chips) < 4:
        die("防降智铁律拦截：--villain-chips（反派真实筹码）不得为空或少于 4 个汉字，严禁无筹码送人头")
    if _han_len(a.blind_spot) < 4:
        die("防降智铁律拦截：--blind-spot（导致反派做出当时最合理误判的信息盲区）不得为空或少于 4 个汉字")
    if _han_len(a.fallback) < 4:
        die("防降智铁律拦截：--fallback（局破时反派的止损后手或反咬手段）不得为空或少于 4 个汉字")

    engine = CraftEngine()
    traced = engine.trace_archetype(a.archetype, role="outliner")
    entry = traced.get("entry") or {"id": a.archetype.upper(), "name": a.title, "steps": "（自定义做局）"}
    nested_ids = split_names(a.nested) if a.nested else []
    intel_lvl = int(a.intel_level or 2)
    if intel_lvl not in INTEL_LEVELS:
        die("--intel-level 只能是 1–4")

    scheme_dir = book_dir / "02-大纲" / "博弈局"
    scheme_dir.mkdir(parents=True, exist_ok=True)
    seq_no = len(list(scheme_dir.glob("SC-*.md"))) + 1
    sid = f"SC-{seq_no:03d}"
    dest = scheme_dir / f"{sid}-{_slug(a.title)}.md"

    lines = [
        f"# {sid} 博弈局卡：{a.title}",
        "",
        f"- **书名**：{d.get('title')}",
        f"- **主做局原型**：{entry.get('id')} {entry.get('name') or ''}",
        f"- **连环嵌套**：{' → '.join(nested_ids) if nested_ids else '单层主局'}",
        f"- **跨章窗口**：{a.ch or '待定'}",
        f"- **情报验真等级**：{INTEL_LEVELS[intel_lvl]}",
        f"- **创建时间**：{now()}",
        "",
        "## 反派防降智三件套（硬校验已通过）",
        f"- **对手身份**：{a.villain}",
        f"- **对手筹码**：{a.villain_chips}",
        f"- **合理误判的信息盲区**：{a.blind_spot}",
        f"- **局破止损后手**：{a.fallback}",
        f"- **对手自洽信条（思想复调反命题）**：{(getattr(a, 'creed', '') or '').strip() or '（建议补齐：站在对手苦难与位置上完全自洽的秩序理由，避免脸谱恶人）'}",
        "",
        "## 做局推演与反制边界",
        f"- **原型步骤**：{entry.get('steps') or '（按三层局中局展开）'}",
        f"- **心理诱导与信息差**：{entry.get('psychology_and_info_gap') or '（待补充明面饵局与里层真相）'}",
        f"- **致命破绽**：{entry.get('fatal_flaw') or '（必须预留可被识破的真实破绽）'}",
        f"- **破局代价**：{entry.get('counter_play') or '（破局必付真实代价，拒绝无痛掀桌）'}",
        "",
    ]
    dest.write_text("\n".join(lines), encoding="utf-8")
    print(f"OK 博弈局卡已生成：{dest.relative_to(book_dir)}（原型 {entry.get('id')}，反派防降智校验通过）")


def _cmd_branch(a):
    book_dir = Path(a.book_dir)
    d = load(book_dir)
    seq = int(a.seq)
    promises = [p for p in ledger(book_dir, PROMISES)["items"] if p.get("status") in OPEN_STATES]
    plight = d.get("plight") or {}
    facts = read_json(book_dir / FACTS, {"facts": {}}).get("facts", {})
    opt_a = a.option_a or f"顺推稳进：主角按现有筹码正面拆招，推进「{a.goal}」但让反派保留退路"
    opt_b = a.option_b or "阳谋置换（推荐）：划掉主角最顺手退路，借第三方规则或信息差逼对手两害相权"
    opt_c = a.option_c or "旧伤暗线引爆：当场兑现或擦碰一条沉底暗线，以可见失血代价掀翻当前棋盘"

    branches = [
        {"key": "A", "label": "常规顺推", "plan": opt_a, "risk": "易落入预期平淡，需补一处局部意外变数"},
        {"key": "B", "label": "险棋反常识反转", "plan": opt_b, "risk": "代价较高，需提前核对知情台账防视角越界"},
        {"key": "C", "label": "人物暗伤爆发", "plan": opt_c, "risk": "牵动长线承诺与人际关系重组，后续 3 章需承接余震"},
    ]
    picked = (a.pick or "").strip().upper()
    md_lines = [
        f"# 第 {seq} 章 写前 IF 多分支风险推演",
        "",
        f"- **本章核心目标**：{a.goal}",
        f"- **当前开放承诺数**：{len(promises)}（前 3 项：{'；'.join(p['content'][:20] for p in promises[:3]) or '无'}）",
        f"- **主角四维高压处境**：{json.dumps(plight, ensure_ascii=False) if any(plight.values()) else '未登记（可用 plight 补录）'}",
        f"- **知识台账已锁事实数**：{len(facts)}",
        "",
    ]
    for br in branches:
        mark = " [已选定]" if picked == br["key"] else ""
        md_lines += [
            f"## 分支 {br['key']} · {br['label']}{mark}",
            f"- 走法：{br['plan']}",
            f"- 蝴蝶效应与风险：{br['risk']}",
            "",
        ]
    content = "\n".join(md_lines)
    if getattr(a, "save", False):
        dest = book_dir / WORK / "分支推演" / f"ch-{seq:04d}.md"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")
        print(f"OK 分支推演已保存：{dest.relative_to(book_dir)}")
    else:
        print(content)


def weave_summary(book_dir: Path, book_data: dict, lo: int, hi: int, max_gap: int = 5) -> dict:
    """计算 Strand Weave 三线编织节拍与双时间线信息差体检数据（纯只读）。"""
    promises = ledger(book_dir, PROMISES)["items"]
    knows = ledger(book_dir, KNOWLEDGE)["items"]
    events = read_json(book_dir / EVENTS, {"events": []}).get("events", [])

    chs = [c for c in sorted(book_data.get("chapters") or [], key=lambda x: x.get("seq", 0)) if lo <= c["seq"] <= hi]
    seqs = [c["seq"] for c in chs] or list(range(lo, hi + 1))

    strand_hits: dict[str, list[int]] = {"主线推进": [], "暗线潜流": [], "情感与群像": []}
    for seq in seqs:
        c = next((x for x in chs if x["seq"] == seq), {})
        touches = chapter_touches(promises, seq)
        touched_ids = {pid for pid, _ in touches}
        touched_objs = [p for p in promises if p.get("id") in touched_ids]
        if any(p.get("line", "明线") == "明线" for p in touched_objs) or touches:
            strand_hits["主线推进"].append(seq)
        if any(p.get("line") in ("暗线", "灰线") or p.get("type") in ("伏笔", "悬念") for p in touched_objs):
            strand_hits["暗线潜流"].append(seq)
        colors = set(c.get("colors") or [])
        card_file = scene_path(book_dir, seq)
        card_txt = card_file.read_text(encoding="utf-8") if card_file.is_file() else ""
        if (colors & {"温情", "日常", "情感", "虐", "喜剧"}) or any(
            kw in card_txt for kw in ("关系", "配角", "情感", "羁绊", "父子", "同盟")
        ) or any(
            (e.get("chapter") or e.get("ch")) == seq
            and "关系" in str(e.get("attribute") or e.get("attr") or "")
            for e in events
        ):
            strand_hits["情感与群像"].append(seq)

    strand_gaps: dict[str, int] = {}
    strand_warnings: list[str] = []
    for name, hit_seqs in strand_hits.items():
        if not seqs:
            strand_gaps[name] = 0
            continue
        if not hit_seqs:
            gap = len(seqs)
        else:
            gaps = [hit_seqs[0] - seqs[0], seqs[-1] - hit_seqs[-1]]
            for i in range(1, len(hit_seqs)):
                gaps.append(hit_seqs[i] - hit_seqs[i - 1] - 1)
            gap = max(gaps)
        strand_gaps[name] = gap
        if len(seqs) >= max_gap and gap >= max_gap:
            strand_warnings.append(f"三线失衡：「{name}」连续缺席 {gap} 章（阈值 {max_gap} 章），建议在下批场景卡中穿插回暖")

    # 双时间线信息差账本（Author Truth vs Reader Known vs Character Known）
    asymmetry = {
        "author_only_secrets": [],
        "reader_ahead_irony": [],
        "known_gaps": [],
    }
    for p in promises:
        if is_dropped(p) or is_paid(p):
            continue
        if p.get("true_meaning") and p.get("surface_cover"):
            asymmetry["author_only_secrets"].append(
                {"id": p["id"], "surface": p["surface_cover"], "truth": p["true_meaning"]}
            )
    for k in knows:
        known_by = list(k.get("known_by") or [])
        unknown_to = list(k.get("unknown_to") or [])
        if unknown_to:
            asymmetry["known_gaps"].append(
                {"id": k.get("id"), "fact": k.get("fact"), "known_by": known_by, "unknown_to": unknown_to}
            )
        if "读者" in known_by and unknown_to:
            asymmetry["reader_ahead_irony"].append(
                {"id": k.get("id"), "fact": k.get("fact"), "unknown_to": unknown_to}
            )

    return {
        "range": [lo, hi],
        "chapter_count": len(seqs),
        "strand_hits": strand_hits,
        "strand_max_gaps": strand_gaps,
        "strand_warnings": strand_warnings,
        "information_asymmetry": asymmetry,
    }


def _cmd_weave(a):
    book_dir = Path(a.book_dir)
    d = load(book_dir)
    chs = d.get("chapters") or []
    max_seq = max([c["seq"] for c in chs] or [1])
    lo = int(a.from_ch or 1)
    hi = int(a.to_ch or max_seq)
    if getattr(a, "window", None):
        lo, hi = parse_window(a.window)
    res = weave_summary(book_dir, d, lo, hi, max_gap=int(a.max_gap or 5))
    if getattr(a, "json", False):
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return
    print(f"# Strand Weave 三线编织与双时间线信息差审计（第 {lo}–{hi} 章）")
    for name, hits in res["strand_hits"].items():
        print(f"- {name}：命中 {len(hits)} 章（最大连续空档 {res['strand_max_gaps'][name]} 章）")
    for w in res["strand_warnings"]:
        print(f"- [告警] {w}")
    asym = res["information_asymmetry"]
    print(
        f"- 信息差账本：作者里层秘密 {len(asym['author_only_secrets'])} 条｜"
        f"戏剧反讽（读者已知但角色未知）{len(asym['reader_ahead_irony'])} 条｜"
        f"角色认知盲区 {len(asym['known_gaps'])} 条"
    )
    for item in asym["known_gaps"][:5]:
        print(
            f"  - [{item['id']}] {item['fact']}（已知：{'、'.join(item['known_by']) or '无'}｜"
            f"未知：{'、'.join(item['unknown_to'])}）"
        )


def cmd_scheme(a):
    act = a.action
    if act == "query":
        _cmd_query(a)
    elif act == "trace":
        _cmd_trace(a)
    elif act == "combo":
        _cmd_combo(a)
    elif act == "plan":
        _cmd_plan(a)
    elif act == "branch":
        _cmd_branch(a)
    elif act == "weave":
        _cmd_weave(a)
    else:
        die(f"未知 scheme 动作：{act}")
