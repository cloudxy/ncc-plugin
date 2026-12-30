"""三本账：承诺、知情、知识（数据）、状态事件（只追加）；读者此刻与前情。"""

import hashlib
import json
import re
import sys
from pathlib import Path
from ..foundation.core import (DARK_LINE_COOL, EVENTS, FACTS, KNOWLEDGE, L, NON_READER_TYPES, OPEN_STATES, PROMISE_LINES, PROMISES, PROMISE_PREFIX, PROMISE_TYPES, as_int, chapter_file, current_chapter, die, ledger, load, mood_of, next_id, open_unit, parse_window, read_json, save, scene_path, split_names, unit_for_chapter, write_json)


def _written_chapter_seqs(book_dir: Path, d: dict) -> set:
    written = set()
    for c in d.get("chapters", []):
        seq = as_int(c.get("seq"))
        if seq is None or seq < 1:
            continue
        if c.get("status") in ("drafted", "reviewing", "checking", "revising", "done"):
            written.add(seq)
            continue
        rel = str(c.get("file") or "").strip()
        if rel:
            fp = book_dir / rel
            if fp.is_file() and fp.read_text("utf-8", errors="ignore").strip():
                written.add(seq)
    return written


def _planned_chapter_seqs(book_dir: Path, d: dict) -> set:
    written = _written_chapter_seqs(book_dir, d)
    out = set()
    for c in d.get("chapters", []):
        seq = as_int(c.get("seq"))
        if seq is not None and seq >= 1 and seq not in written:
            out.add(seq)
    return out


def promise_plan_state(p) -> str:
    ps = str(p.get("plan_state") or "").strip()
    st = str(p.get("status") or "").strip()
    if ps == "unknown" or bool(p.get("chapter_anchor_missing")) or st in ("悬置", "待核", "unknown"):
        return "unknown"
    if ps == "planned":
        return "planned"
    if ps == "planted":
        return "planted"
    if st in OPEN_STATES:
        return "planted" if as_int(p.get("created_ch")) is not None else "unknown"
    if bool(p.get("resolve_unverified")):
        return "unknown"
    return "planted"


def is_unverified_resolve(p) -> bool:
    return bool(p.get("resolve_unverified"))


def promise_needs_verify(p) -> bool:
    return (
        promise_plan_state(p) == "unknown"
        or is_unverified_resolve(p)
        or bool(p.get("chapter_anchor_missing"))
    )


def is_promise_planted(p) -> bool:
    return promise_plan_state(p) == "planted" and not bool(p.get("chapter_anchor_missing"))


def promise_overdue(p, cur: int) -> bool:
    if p.get("status") not in OPEN_STATES or p.get("type") in ("期权", "母题"):
        return False
    if promise_plan_state(p) in ("planned", "unknown") or bool(p.get("chapter_anchor_missing")):
        return False
    if p.get("type") == "暂定决策":
        dl = as_int(p.get("deadline"))
        return dl is not None and dl < cur
    w = p.get("window")
    return bool(w) and w[1] < cur


def promise_unplanted_due(p, cur: int, ahead: int = 3) -> bool:
    if p.get("status") not in OPEN_STATES or p.get("type") in ("期权", "母题", "暂定决策"):
        return False
    if promise_plan_state(p) != "planned":
        return False
    w = p.get("window")
    return bool(w) and w[1] <= cur + ahead


def promise_due_soon(p, cur: int, ahead: int = 3) -> bool:
    if p.get("type") != "暂定决策" or p.get("status") not in OPEN_STATES:
        return False
    dl = as_int(p.get("deadline"))
    return dl is not None and cur <= dl <= cur + ahead


def promise_summary(book_dir: Path, d: dict) -> dict:
    items = ledger(book_dir, PROMISES)["items"]
    cur = current_chapter(d)
    reader = [p for p in items if p.get("type") not in NON_READER_TYPES]
    live = lambda t: sum(1 for p in items if p.get("type") == t and p.get("status") in OPEN_STATES)
    return {
        "open": sum(1 for p in reader if p.get("status") in OPEN_STATES),
        "resolved": sum(1 for p in reader if p.get("status") == "已兑现"),
        "dropped": sum(1 for p in reader if p.get("status") == "作废"),
        "overdue": sum(1 for p in items if promise_overdue(p, cur)),
        "options": live("期权"),
        "motifs": live("母题"),
        "pending_decisions": live("暂定决策"),
        "planned": sum(1 for p in reader if p.get("status") in OPEN_STATES and promise_plan_state(p) == "planned"),
        "unknown": sum(1 for p in reader if promise_needs_verify(p)),
    }


def is_paid(p) -> bool:
    return p.get("status") == "已兑现"


def is_dropped(p) -> bool:
    return p.get("status") == "作废"


def paid_ch(p):
    if not is_paid(p):
        return None
    if is_unverified_resolve(p) or bool(p.get("chapter_anchor_missing")) or promise_plan_state(p) == "unknown":
        return None
    return as_int(p.get("resolved_ch"))


def dropped_ch(p):
    if not is_dropped(p):
        return None
    return as_int(p.get("dropped_ch")) if p.get("dropped_ch") is not None else as_int(p.get("resolved_ch"))


def chapter_touches(items, seq: int):
    """本章建立、推进、兑现（或作废补偿）的读者向承诺。"""
    hits = []
    for p in items:
        if p.get("type") in NON_READER_TYPES:
            continue
        if is_promise_planted(p) and p.get("created_ch") == seq:
            hits.append((p["id"], "建立"))
        if any(e.get("ch") == seq for e in p.get("progress", [])):
            hits.append((p["id"], "推进"))
        if paid_ch(p) == seq:
            hits.append((p["id"], "兑现"))
        elif dropped_ch(p) == seq:
            hits.append((p["id"], "作废补偿"))
    return hits


def promise_last_touch(p, before_seq: int = None) -> int:
    c0 = as_int(p.get("created_ch")) or 0
    chs = [c0] + [as_int(e.get("ch")) for e in p.get("progress", []) if as_int(e.get("ch")) is not None]
    if before_seq is not None:
        chs = [x for x in chs if x < before_seq]
    return max(chs) if chs else 0


def infer_line(p) -> str:
    if p.get("line"):
        return p["line"]
    if p.get("type") in ("期权", "母题"):
        return "灰线"
    if p.get("type") == "伏笔":
        return "暗线"
    return "明线"


def is_secret_foreshadow(p) -> bool:
    return bool((p.get("surface_cover") or p.get("true_meaning")) and infer_line(p) in ("暗线", "灰线"))


def dark_line_cooling(items, seq: int, limit: int = DARK_LINE_COOL) -> list:
    out = []
    for p in items:
        if p.get("type") == "暂定决策":
            continue
        if not is_promise_planted(p) or is_unverified_resolve(p):
            continue
        if is_dropped(p):
            unrevealed = (dropped_ch(p) or 0) > seq
        else:
            unrevealed = p.get("status") in OPEN_STATES or ((paid_ch(p) or 0) >= seq)
        if not unrevealed:
            continue
        line = infer_line(p)
        if line not in ("暗线", "灰线"):
            continue
        created = as_int(p.get("created_ch"))
        if created is None or created <= 0 or created >= seq:
            continue
        gap = seq - promise_last_touch(p, before_seq=seq)
        if gap >= limit:
            out.append((p, line, gap))
    out.sort(key=lambda x: (-x[2], -(x[0].get("strength") or 0)))
    return out


def _format_plight(pl: dict) -> list:
    mapping = (("overhead", "头顶恶规／大山"), ("peers", "身边暗箭／同侪"),
               ("shortfall", "兜里短板／软肋"), ("leverage", "唯一生门／支点"))
    return [f"- {label}：{pl[k]}" for k, label in mapping if pl.get(k)]


def _history_plight_for_seq(history: list, seq: int):
    snap = None
    for h in history or []:
        h_since = as_int(h.get("since_ch")) or 1
        h_until = as_int(h.get("until_ch"))
        if h_since <= seq and (h_until is None or seq <= h_until):
            snap = h
    return snap


def plight_lines(d: dict, seq: int = None) -> list:
    pl = d.get("plight") or {}
    current_formatted = _format_plight(pl)
    if seq is None:
        return current_formatted
    history = d.get("plight_history") or []
    if current_formatted:
        since = as_int(pl.get("since_ch"))
        cur_u = open_unit(d)
        if since is None and cur_u and (as_int(cur_u.get("start")) or 0) > seq and current_chapter(d) >= seq:
            since = as_int(cur_u.get("start"))
        if since is not None and seq < since:
            snap = _history_plight_for_seq(history, seq)
            if snap:
                return _format_plight(snap)
            return [f"- （第 {seq} 章缺少当时处境历史记录；当前登记处境自第 {since} 章起生效，已隔离未来情报）"]
        return current_formatted
    snap = _history_plight_for_seq(history, seq)
    if snap:
        return _format_plight(snap)
    return []


def reader_now_lines(book_dir: Path, d: dict, seq: int, top: int = 5, mask_truth: bool = False):
    items = ledger(book_dir, PROMISES)["items"]
    know = ledger(book_dir, KNOWLEDGE)["items"]
    events = read_json(book_dir / EVENTS, {"events": []}).get("events", [])
    before = [c for c in d.get("chapters", []) if c["seq"] < seq]
    out = [f"## 读者此刻（写第 {seq} 章前）", ""]
    out.append("**知道什么（读者知道、角色还不知道）**")
    gaps = [k for k in know if "读者" in k.get("known_by", []) and k.get("unknown_to")
            and (k.get("since_ch") or 0) < seq]
    out += [f"- {k['id']} {k['fact']}——{'、'.join(k['unknown_to'])} 还不知道" for k in gaps[:top]] or ["- （无登记的信息差）"]
    out += ["", "**在等什么（强度最高的开放承诺）**"]
    waiting = [p for p in items if p.get("type") not in NON_READER_TYPES
               and is_promise_planted(p)
               and not is_unverified_resolve(p)
               and (p.get("status") in OPEN_STATES
                    or (is_paid(p) and (paid_ch(p) or 0) >= seq)
                    or (is_dropped(p) and (dropped_ch(p) or 0) > seq))
               and as_int(p.get("created_ch")) is not None
               and 0 < as_int(p.get("created_ch")) < seq
               and not (mask_truth and is_secret_foreshadow(p))]
    waiting.sort(key=lambda p: (-(p.get("strength") or 0), as_int(p.get("created_ch")) or 0))
    lines = []
    for p in waiting[:top]:
        age = seq - (as_int(p.get("created_ch")) or seq)
        w = p.get("window")
        tail = f"，计划第{w[0]}–{w[1]}章兑现" if w else ""
        tag = f"·{p['line']}" if (p.get("line") and not mask_truth) else ""
        lines.append(f"- {p['id']} [{p['type']}{tag}] 强度{p.get('strength')}：{p['content']}（已等 {age} 章{tail}）")
    out += lines or ["- （没有开放承诺——本章至少要建立一条）"]
    cool = dark_line_cooling(items, seq)
    if cool and not mask_truth:
        out += ["", "**暗线暗香提醒（超期未擦碰，建议本批顺手一石二鸟带出）**"]
        for p, line, gap in cool[:3]:
            cover = f"｜明面伪装：{p['surface_cover']}" if p.get("surface_cover") else ""
            out.append(f"- {p['id']} [{line}·{p['type']}] 已沉底 {gap} 章：{p['content']}{cover}")
    out += ["", "**情绪在哪**"]
    moods = [(c["seq"], mood_of(c)) for c in before if c.get("mood")][-5:]
    if moods:
        out.append("- 近几章：" + " → ".join(
            f"{s_}{m['tension']}" + (f"（{'、'.join(m['colors'])}）" if m.get("colors") else "") for s_, m in moods))
        last_release = max((s_ for s_, m in moods if m["tension"] == "放"), default=None)
        out.append(f"- 距上次释放：{seq - last_release} 章" if last_release else "- 近几章没有释放段")
    else:
        out.append("- （近几章未登记情绪，chapter mood 登记）")
    losses = [e for e in events if e.get("attribute") == "失去" and (e.get("chapter") or 0) < seq][-3:]
    if losses:
        out += ["", "**最近失去了什么**"]
        out += [f"- 第{e.get('chapter')}章 {e.get('entity')}：{e.get('old')} → {e.get('new')}" for e in losses]
    out += ["", "**可能腻了什么**"]
    hooks = [c["hook"]["type"] for c in before if c.get("hook")][-5:]
    tired = [f"章尾钩子「{t}」近 5 章用了 {hooks.count(t)} 次" for t in dict.fromkeys(hooks) if hooks.count(t) >= 3]
    colors = [x for _, m in moods for x in m.get("colors", [])]
    tired += [f"情绪「{x}」近 5 章出现 {colors.count(x)} 次" for x in dict.fromkeys(colors) if colors.count(x) >= 3]
    desires = [p.get("desire") for p in items if p.get("type") == "爽点欠账" and is_paid(p)
               and p.get("desire") and seq - 10 <= (paid_ch(p) or -99) < seq]
    tired += [f"爽感谱系第 {x} 型近 10 章兑现了 {desires.count(x)} 次" for x in dict.fromkeys(desires) if desires.count(x) >= 3]
    out += [f"- {t}" for t in tired] or ["- （无明显重复）"]
    ref_ch = min(current_chapter(d), max(seq - 1, 0))
    alerts = [
        p for p in items
        if is_promise_planted(p)
        and not is_unverified_resolve(p)
        and as_int(p.get("created_ch")) is not None
        and (
            (p.get("type") == "暂定决策" and 0 <= as_int(p.get("created_ch")) < seq)
            or (p.get("type") != "暂定决策" and 0 < as_int(p.get("created_ch")) < seq)
        )
        and (promise_overdue(p, ref_ch) or promise_due_soon(p, ref_ch))
        and not (mask_truth and is_secret_foreshadow(p))
    ]
    if alerts:
        out += ["", "**到期提醒**"]
        out += [f"- {p['id']} [{p['type']}] {p['content']}" for p in alerts]
    if not mask_truth:
        unverified = [p for p in items if p.get("type") not in NON_READER_TYPES and promise_needs_verify(p)]
        if unverified:
            out += ["", "**待核伏笔告警（保留原值，已按未公开隔离）**"]
            out += [f"- {p['id']} [{p['type']}]（状态待核，请先 promise verify 核定）" for p in unverified]
    return out


def focus_core(book_dir: Path, d: dict, seq: int) -> list:
    """前情：上一章结束在何时何地、下一章要接什么、近三章的翻转。全部取自源头（book.json、场景卡）。"""
    done = [c for c in d.get("chapters", []) if c["seq"] < seq and c.get("status") == "done"]
    out = []
    if done:
        last, end = done[-1], done[-1].get("end") or {}
        where = "，".join(x for x in (end.get("time"), f"在{end['place']}" if end.get("place") else "") if x)
        out.append(f"- 最近定稿：第{last['seq']}章" + (f"（结束时：{where}）" if where else "（结束时的时间地点还没登记）"))
        if end.get("next"):
            out.append(f"- 下一章要接：{end['next']}")
    else:
        out.append("- 还没有定稿的章")
    out += ["", "**近三章发生了什么**（取自场景卡的翻转）"]
    for c in done[-3:]:
        card = scene_path(book_dir, c["seq"])
        turns = [t.strip() for t in re.findall(r"翻转[：:]\s*([^\n]+)", card.read_text("utf-8"))] if card.exists() else []
        hook = c.get("hook") or {}
        out.append(f"- 第{c['seq']}章：" + ("；".join(turns) or "（场景卡缺失）") + (f"｜章尾钩子：{hook['type']}" if hook.get("type") else ""))
    if not done:
        out.append("- （无）")
    u = unit_for_chapter(d, seq)
    locks = []
    if u and u.get("countdown"):
        locks.append(f"悬顶倒计时：{u['countdown']}")
    if u and u.get("milestone"):
        locks.append(f"台阶跃迁目标：{u['milestone']}")
    if locks:
        out += ["", "**本单元推进锁**"] + [f"- {x}" for x in locks]
    elif d.get("units") and any((as_int(x.get("start")) or 0) > seq for x in d.get("units", [])):
        out += ["", "**本单元推进锁**", f"- （第 {seq} 章无在期单元记录；后续单元信息已按目标章隔离）"]
    pl = plight_lines(d, seq=seq)
    if pl:
        out += ["", "**主角当下处境（四维高压挤压）**"] + pl
    return out


def events_sha(events) -> str:
    return hashlib.sha256(json.dumps(events, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def history_problem(book_dir: Path, d: dict):
    mark = (d.get("history") or {}).get("events")
    if not mark:
        return None
    ev = read_json(book_dir / EVENTS, {"events": []}).get("events", [])
    if len(ev) < mark["count"] or events_sha(ev[:mark["count"]]) != mark["sha"]:
        return f"状态事件被改写或删除过（历史只允许追加）：登记时有 {mark['count']} 条，现在前 {mark['count']} 条对不上"
    return None


def cmd_event(a):
    """状态事件（世界账的历史）只经这里追加，不手改 JSON（七律三、六）。"""
    book_dir = Path(a.book_dir)
    d = load(book_dir)
    data = read_json(book_dir / EVENTS, {"events": []})
    ev = data.setdefault("events", [])
    if a.action == "list":
        for e in ev:
            if a.entity and e.get("entity") != a.entity:
                continue
            print(f"第{e.get('chapter')}章 {e.get('entity')}·{e.get('attribute')}：{e.get('old')} → {e.get('new')}  {e.get('reason', '')}")
        return
    bad = history_problem(book_dir, d)
    if bad:
        die(bad + "；先用 check 查清楚，再决定怎么修")
    ev.append({"entity": a.entity, "chapter": a.ch, "attribute": a.attr, "old": a.old or "", "new": a.new or "",
               "reason": a.reason or "", "evidence": a.evidence or ""})
    write_json(book_dir / EVENTS, data)
    d.setdefault("history", {})["events"] = {"count": len(ev), "sha": events_sha(ev)}
    save(book_dir, d)
    print(f"OK 第{a.ch}章 {a.entity}·{a.attr}：{a.old or '—'} → {a.new or '—'}")


def cmd_water(a):
    book_dir = Path(a.book_dir)
    items = ledger(book_dir, PROMISES)["items"]
    hits = chapter_touches(items, a.seq)
    if hits:
        print(f"ch{a.seq}: " + "，".join(f"{i} {k}" for i, k in hits))
        return
    print(f"ch{a.seq}: 水章——未建立、推进或兑现任何读者向承诺")
    sys.exit(1)


def _promise_state_badge(p) -> str:
    if promise_needs_verify(p):
        reasons = []
        if p.get("chapter_anchor_missing"):
            reasons.append("锚点遗失")
        if is_unverified_resolve(p):
            reasons.append("回收待核")
        if not reasons:
            reasons.append("缺实证")
        return f" [待核:{'、'.join(reasons)}]"
    if promise_plan_state(p) == "planned":
        return " [待埋]"
    return ""


def cmd_promise(a):
    book_dir = Path(a.book_dir)
    load(book_dir)
    data = ledger(book_dir, PROMISES)
    items = data["items"]
    if a.action == "list":
        d = load(book_dir)
        cur = current_chapter(d)
        for p in items:
            if a.open and p.get("status") not in OPEN_STATES:
                continue
            if a.type and p.get("type") != a.type:
                continue
            if getattr(a, "line", None) and infer_line(p) != a.line:
                continue
            flag = " 逾期" if promise_overdue(p, cur) else (
                " 待埋临期" if promise_unplanted_due(p, cur) else (
                    " 将到期" if promise_due_soon(p, cur) else ""
                )
            )
            badge = _promise_state_badge(p)
            w = p.get("window")
            when = f" 窗口{w[0]}-{w[1]}" if w else (f" 最晚{p['deadline']}" if p.get("deadline") else "")
            ltag = f"·{p['line']}" if p.get("line") else ""
            extra = f"｜伪装:{p['surface_cover']}" if p.get("surface_cover") else ""
            if p.get("conjugate_with"):
                extra += f"｜共轭:{p['conjugate_with']}"
            if getattr(a, "show_truth", False) and p.get("true_meaning"):
                extra += f"｜真相:{p['true_meaning']}"
            ch_val = p.get("created_ch")
            ch_txt = f"第{ch_val}章起" if ch_val is not None else "未定章"
            print(f"{p['id']} [{p['type']}{ltag}] 强度{p.get('strength')} {p['status']}{badge} {ch_txt}{when}{flag}  {p['content']}{extra}")
        return
    if a.action == "add":
        if a.type not in PROMISE_TYPES:
            die(f"--type 只能是 {'/'.join(PROMISE_TYPES)}")
        if getattr(a, "line", None) and a.line not in PROMISE_LINES:
            die(f"--line 只能是 {'/'.join(PROMISE_LINES)}")
        if a.type == "暂定决策" and not a.deadline:
            die("暂定决策必须给 --deadline（章号或节点，如 22 或 第一卷卷复盘）")
        if not 1 <= a.strength <= 5:
            die("--strength 取 1–5")
        d = load(book_dir)
        is_planned = bool(getattr(a, "planned", False))
        written = _written_chapter_seqs(book_dir, d)
        planned_chs = _planned_chapter_seqs(book_dir, d)
        max_written = max(written, default=0)
        auto_planned = (
            a.type != "暂定决策"
            and not is_planned
            and (
                (bool(written) and (a.ch > max_written or a.ch in planned_chs))
                or (a.type == "伏笔" and a.ch in planned_chs)
            )
        )
        auto_planted = (
            a.type != "暂定决策"
            and not is_planned
            and a.ch in written
        )
        created_val = None if (is_planned and (a.ch is None or a.ch <= 0)) else a.ch
        pid = next_id(items, PROMISE_PREFIX.get(a.type, PROMISE_PREFIX["*"]))
        rec = {
            "id": pid, "type": a.type, "content": a.content, "strength": a.strength,
            "created_ch": created_val, "window": parse_window(a.window), "deadline": a.deadline,
            "desire": a.desire, "status": "开放", "progress": [], "resolved_ch": None}
        if is_planned or auto_planned:
            rec["plan_state"] = "planned"
        elif auto_planted:
            rec["plan_state"] = "planted"
            rec["plant_evidence"] = ["chapter_written"]
        if getattr(a, "line", None):
            rec["line"] = a.line
        if getattr(a, "cover", None):
            rec["surface_cover"] = a.cover
        if getattr(a, "truth", None):
            rec["true_meaning"] = a.truth
        conj_id = (getattr(a, "conjugate_with", None) or "").strip()
        if conj_id:
            rec["conjugate_with"] = conj_id
            partner = next((x for x in items if x.get("id") == conj_id), None)
            if partner and not partner.get("conjugate_with"):
                partner["conjugate_with"] = pid
        items.append(rec)
        ch_msg = f"第{created_val}章" if created_val is not None else "待埋设"
        conj_msg = f"（共轭绑定 {conj_id}）" if conj_id else ""
        msg = f"OK {pid} [{a.type}{('·' + a.line) if getattr(a, 'line', None) else ''}] {ch_msg}建立{conj_msg}"
    elif a.action == "verify":
        p = next((x for x in items if x["id"] == a.id), None)
        if not p:
            die(f"承诺台账中没有 {a.id}")
        target_state = getattr(a, "state", None)
        plant_ch = getattr(a, "plant_ch", None)
        resolved_ch = getattr(a, "resolved_ch", None)
        if not target_state and resolved_ch is None:
            die("核定必须指定 --state planted|planned 或 --resolved-ch <章号>")
        if resolved_ch is not None:
            if resolved_ch < 1:
                die("--resolved-ch 必须是 >= 1 的有效章号")
            was_anchor_missing = bool(p.get("chapter_anchor_missing"))
            if plant_ch is not None:
                if plant_ch < 1 or plant_ch > resolved_ch:
                    die("--plant-ch 必须是 >= 1 且不晚于 --resolved-ch 的有效章号")
                p["created_ch"] = plant_ch
                p.pop("planted_chapter_id", None)
                p.setdefault("plant_evidence", [])
                if "author_verified" not in p["plant_evidence"]:
                    p["plant_evidence"].append("author_verified")
            elif was_anchor_missing:
                p.pop("planted_chapter_id", None)
            if was_anchor_missing:
                p.pop("expected_chapter_id", None)
            p["status"] = "已兑现"
            p["plan_state"] = "planted"
            p["resolved_ch"] = resolved_ch
            p.pop("resolved_chapter_id", None)
            p.pop("dropped_ch", None)
            p.pop("resolve_unverified", None)
            p.pop("raw_resolved_ch", None)
            p.pop("chapter_anchor_missing", None)
            p.pop("sync_warnings", None)
            p.setdefault("resolve_evidence", [])
            if "author_verified" not in p["resolve_evidence"]:
                p["resolve_evidence"].append("author_verified")
            if getattr(a, "note", None):
                p["verify_note"] = a.note
            msg = f"OK {a.id} 已核定为第{resolved_ch}章实际兑现"
        elif target_state == "planted":
            if plant_ch is None or plant_ch < 1:
                die("核定为已埋设必须指定 --plant-ch <章号>（>= 1）")
            p["created_ch"] = plant_ch
            p["plan_state"] = "planted"
            p["resolved_ch"] = None
            p.pop("planted_chapter_id", None)
            p.pop("expected_chapter_id", None)
            p.pop("resolved_chapter_id", None)
            p.pop("dropped_ch", None)
            p.pop("resolve_unverified", None)
            p.pop("raw_resolved_ch", None)
            p.pop("resolve_evidence", None)
            p.pop("chapter_anchor_missing", None)
            p.pop("raw_created_ch", None)
            p.pop("raw_status", None)
            p.pop("raw_studio_status", None)
            p.pop("sync_warnings", None)
            if p.get("status") not in OPEN_STATES:
                has_prog = any(as_int(e.get("ch")) is not None for e in p.get("progress", []))
                p["status"] = "推进中" if has_prog else "开放"
            p.setdefault("plant_evidence", [])
            if "author_verified" not in p["plant_evidence"]:
                p["plant_evidence"].append("author_verified")
            if getattr(a, "note", None):
                p["verify_note"] = a.note
            msg = f"OK {a.id} 已核定为第{plant_ch}章已埋设"
        else:  # planned
            if plant_ch is not None and plant_ch < 1:
                die("--plant-ch 必须是 >= 1 的有效章号")
            p["plan_state"] = "planned"
            p["resolved_ch"] = None
            if plant_ch is not None:
                p["created_ch"] = plant_ch
            elif p.get("raw_created_ch") is not None or p.get("status") in ("悬置", "待核"):
                p["created_ch"] = None
            p.pop("planted_chapter_id", None)
            p.pop("expected_chapter_id", None)
            p.pop("resolved_chapter_id", None)
            p.pop("dropped_ch", None)
            p.pop("resolve_unverified", None)
            p.pop("raw_resolved_ch", None)
            p.pop("resolve_evidence", None)
            p.pop("chapter_anchor_missing", None)
            p.pop("raw_created_ch", None)
            p.pop("raw_status", None)
            p.pop("raw_studio_status", None)
            p.pop("sync_warnings", None)
            if p.get("status") not in OPEN_STATES:
                p["status"] = "开放"
            if getattr(a, "note", None):
                p["verify_note"] = a.note
            msg = f"OK {a.id} 已核定为待埋设（planned）"
    else:
        p = next((x for x in items if x["id"] == a.id), None)
        if not p:
            die(f"承诺台账中没有 {a.id}")
        if promise_needs_verify(p):
            die(
                f"{a.id} 当前处于待核状态（plan_state={promise_plan_state(p)}），不能直接 {a.action}；"
                f"请先执行 `promise verify {book_dir} {a.id} --state planted --plant-ch <章号>` 或 `--state planned` 显式核定"
            )
        if p.get("status") not in OPEN_STATES:
            die(f"{a.id} 状态为 {p.get('status')}，不能再 {a.action}")
        cur_plan_state = promise_plan_state(p)
        if cur_plan_state == "planned" and a.action in ("touch", "resolve"):
            plant_ch = getattr(a, "plant_ch", None)
            if plant_ch is None:
                die(
                    f"{a.id} 当前为待埋设（plan_state=planned），执行 {a.action} 必须先通过 --plant-ch <章号> 确认实际埋设章"
                )
            if plant_ch < 1 or plant_ch > a.ch:
                die("--plant-ch 必须是 >= 1 且不晚于 --ch 的有效章号")
            p["created_ch"] = plant_ch
            p["plan_state"] = "planted"
            p.pop("planted_chapter_id", None)
            p.setdefault("plant_evidence", [])
            if "cli_plant_ch" not in p["plant_evidence"]:
                p["plant_evidence"].append("cli_plant_ch")
        if a.action == "touch":
            if getattr(a, "line", None):
                if a.line not in PROMISE_LINES:
                    die(f"--line 只能是 {'/'.join(PROMISE_LINES)}")
                p["line"] = a.line
            if getattr(a, "cover", None) is not None:
                if a.cover:
                    p["surface_cover"] = a.cover
                else:
                    p.pop("surface_cover", None)
            if getattr(a, "truth", None) is not None:
                if a.truth:
                    p["true_meaning"] = a.truth
                else:
                    p.pop("true_meaning", None)
            if getattr(a, "stage", None) is not None:
                p["current_stage"] = int(a.stage)
                stages = p.setdefault("motif_stages", {})
                if getattr(a, "motif_state", None):
                    stages[str(int(a.stage))] = a.motif_state
            if getattr(a, "motif_state", None):
                p["motif_state"] = a.motif_state
            p.setdefault("progress", []).append({"ch": a.ch, "note": a.note or ""})
            p["status"] = "推进中"
            if "plan_state" in p:
                p["plan_state"] = "planted"
            stage_msg = f"（母题第{p['current_stage']}阶：{p.get('motif_state') or '已进阶'}）" if getattr(a, "stage", None) is not None else ""
            msg = f"OK {a.id} 第{a.ch}章推进{stage_msg}"
        elif a.action == "resolve":
            p["status"] = "已兑现"
            p["resolved_ch"] = a.ch
            p.pop("resolved_chapter_id", None)
            p.pop("dropped_ch", None)
            p.pop("resolve_unverified", None)
            p.pop("raw_resolved_ch", None)
            if "plan_state" in p:
                p["plan_state"] = "planted"
            p.setdefault("resolve_evidence", [])
            if "cli_resolve" not in p["resolve_evidence"]:
                p["resolve_evidence"].append("cli_resolve")
            if a.note:
                p["resolve_note"] = a.note
            msg = f"OK {a.id} 第{a.ch}章兑现"
        elif a.action == "reschedule":
            if not (a.note or "").strip():
                die("延期必须写 --note（用什么强化让读者继续等，如\"第 30 章再露一角\"）")
            old = p.get("window")
            p["window"] = parse_window(a.window)
            p.pop("expected_chapter_id", None)
            p.setdefault("progress", []).append({"ch": None, "note": f"延期 {old}→{p['window']}：{a.note}"})
            msg = f"OK {a.id} 延期到第 {p['window'][0]}–{p['window'][1]} 章"
        elif a.action == "drop":
            if not (a.compensation or "").strip():
                die("承诺作废必须写 --compensation（给读者的交代或替代兑现）")
            p["status"] = "作废"
            p["dropped_ch"] = a.ch
            p["resolved_ch"] = None
            p["compensation"] = a.compensation
            msg = f"OK {a.id} 第{a.ch}章作废，补偿：{a.compensation}"
    write_json(book_dir / PROMISES, data)
    print(msg)


def cmd_know(a):
    book_dir = Path(a.book_dir)
    load(book_dir)
    data = ledger(book_dir, KNOWLEDGE)
    items = data["items"]
    if a.action == "list":
        for k in items:
            if a.who and a.who not in k.get("known_by", []) and a.who not in k.get("unknown_to", []):
                continue
            subj = " [主观偏差]" if k.get("subjective") else ""
            print(f"{k['id']} 第{k.get('since_ch')}章{subj} 知道:{','.join(k.get('known_by', [])) or '无'} "
                  f"不知道:{','.join(k.get('unknown_to', [])) or '无'}  {k['fact']}")
        return
    if a.action == "add":
        kid = next_id(items, "K")
        rec = {"id": kid, "fact": a.fact, "since_ch": a.ch,
               "known_by": split_names(a.known_by), "unknown_to": split_names(a.unknown_to),
               "log": []}
        if getattr(a, "subjective", False) or "[主观偏差]" in (a.fact or ""):
            rec["subjective"] = True
        items.append(rec)
        msg = f"OK {kid} 第{a.ch}章登记" + (" [主观偏差]" if rec.get("subjective") else "")
    else:  # learn
        k = next((x for x in items if x["id"] == a.id), None)
        if not k:
            die(f"知情台账中没有 {a.id}")
        if a.who in k.get("unknown_to", []):
            k["unknown_to"].remove(a.who)
        if a.who not in k.setdefault("known_by", []):
            k["known_by"].append(a.who)
        k.setdefault("log", []).append({"ch": a.ch, "who": a.who})
        msg = f"OK {a.id} 第{a.ch}章 {a.who} 得知"
    write_json(book_dir / KNOWLEDGE, data)
    print(msg)


def cmd_fact(a):
    book_dir = Path(a.book_dir)
    load(book_dir)
    data = read_json(book_dir / FACTS, {"facts": {}})
    facts = data.setdefault("facts", {})
    if a.action == "get":
        f = facts.get(a.key)
        if not f:
            die(f"知识台账中没有「{a.key}」", 1)
        print(f"{a.key} = {f['value']}（第{f.get('ch')}章，来源：{f.get('source') or '未注'}，类别：{f.get('category') or '未分'}）")
        return
    if a.action == "list":
        for k, f in facts.items():
            if a.category and f.get("category") != a.category:
                continue
            print(f"{k} = {f['value']}  [{f.get('category') or '未分'}] 第{f.get('ch')}章 来源：{f.get('source') or '未注'}")
        return
    old = facts.get(a.key)
    if old and old["value"] != a.value and not a.override:
        print(f"CONFLICT 「{a.key}」已记为 {old['value']}（第{old.get('ch')}章），本次为 {a.value}。"
              "若是剧情内的合理变化请加 --override 并在正文交代原因。", file=sys.stderr)
        sys.exit(1)
    entry = {"value": a.value, "ch": a.ch, "source": a.source or "", "category": a.category or ""}
    if old and old["value"] != a.value:
        entry["history"] = old.get("history", []) + [{k: old[k] for k in ("value", "ch", "source") if k in old}]
    facts[a.key] = entry
    write_json(book_dir / FACTS, data)
    print(f"OK {a.key} = {a.value}")


def cmd_reader_now(a):
    book_dir = Path(a.book_dir)
    d = load(book_dir)
    print("\n".join(reader_now_lines(book_dir, d, a.seq, a.top)))


def cmd_plight(a):
    """主角四维高压处境账（头顶恶规、身边暗箭、兜里短板、唯一生门）。"""
    book_dir = Path(a.book_dir)
    d = load(book_dir)
    cur_u = open_unit(d)
    last_closed_end = max(
        [as_int(u.get("end")) or 0 for u in d.get("units", []) if u.get("status") == "closed"],
        default=0,
    )
    base_next_ch = max(current_chapter(d) + 1, last_closed_end + 1)
    effective_ch = max(base_next_ch, as_int(cur_u.get("start")) or 1) if cur_u else base_next_ch
    if a.clear:
        old_pl = d.get("plight")
        if old_pl and any(old_pl.get(k) for k in ("overhead", "peers", "shortfall", "leverage")):
            prev_since = as_int(old_pl.get("since_ch")) or 1
            if prev_since < effective_ch:
                snap = {k: old_pl[k] for k in ("overhead", "peers", "shortfall", "leverage") if old_pl.get(k)}
                snap["since_ch"] = prev_since
                snap["until_ch"] = effective_ch - 1
                d.setdefault("plight_history", []).append(snap)
        d.pop("plight", None)
        d["plight_cleared_ch"] = effective_ch
        save(book_dir, d)
        print("OK 已清空主角处境账")
        return
    updates = {k: getattr(a, k) for k in ("overhead", "peers", "shortfall", "leverage") if getattr(a, k) is not None}
    if updates:
        old_pl = dict(d.get("plight") or {})
        old_fields = {k: old_pl[k] for k in ("overhead", "peers", "shortfall", "leverage") if old_pl.get(k)}
        prev_since = as_int(old_pl.get("since_ch")) or 1
        if old_fields and prev_since < effective_ch:
            d.setdefault("plight_history", []).append(
                {**old_fields, "since_ch": prev_since, "until_ch": effective_ch - 1}
            )
        pl = d.setdefault("plight", {})
        cleared_ch = as_int(d.get("plight_cleared_ch"))
        if not old_fields or prev_since < effective_ch:
            pl["since_ch"] = max(effective_ch, cleared_ch or 1) if not old_fields else effective_ch
        else:
            pl.setdefault("since_ch", effective_ch)
        d.pop("plight_cleared_ch", None)
        for k, v in updates.items():
            if v.strip():
                pl[k] = v.strip()
            else:
                pl.pop(k, None)
        if not any(pl.get(k) for k in ("overhead", "peers", "shortfall", "leverage")):
            d.pop("plight", None)
        save(book_dir, d)
        lines = plight_lines(d)
        print("OK 主角处境已更新：\n" + "\n".join(lines) if lines else "OK 主角处境为空")
        return
    lines = plight_lines(d)
    print("\n".join(["## 主角当下处境（四维挤压）"] + (lines or ["- （未登记，用 plight --overhead/--peers/--shortfall/--leverage 设置）"])))


def dormant_old_accounts(
    book_dir: Path,
    d: dict,
    ref_seq: int,
    *,
    min_gap: int = 10,
    limit: int = 3,
) -> list[str]:
    """零负担翻旧账唤醒：从既有台账与人物卡自动捞出沉睡 >=min_gap 章的故人、旧物与前尘留痕。"""
    if ref_seq <= min_gap:
        return []
    candidates: list[tuple[int, str]] = []
    cutoff = ref_seq - min_gap

    # 1. 沉睡故人（建卡角色在早期场景卡或正文出现过，但近 min_gap 章未再露面）
    char_dir = book_dir / L("characters")
    if char_dir.is_dir():
        chs = sorted(d.get("chapters", []), key=lambda x: as_int(x.get("seq")) or 0)
        text_cache: dict[int, str] = {}
        for ch in chs:
            seq = as_int(ch.get("seq"))
            if seq is None or seq >= ref_seq:
                continue
            parts = []
            sp = scene_path(book_dir, seq)
            if sp.is_file():
                parts.append(sp.read_text("utf-8", errors="ignore"))
            cf = chapter_file(book_dir, ch)
            if cf and cf.is_file():
                parts.append(cf.read_text("utf-8", errors="ignore"))
            if parts:
                text_cache[seq] = "\n".join(parts)
        for cp in sorted(char_dir.glob("*.md")):
            if cp.stem.endswith("-采访"):
                continue
            last_seen = 0
            for seq, txt in text_cache.items():
                if cp.stem in txt:
                    last_seen = max(last_seen, seq)
            if 0 < last_seen <= cutoff:
                gap = ref_seq - last_seen
                candidates.append((gap + 2, f"故人「{cp.stem}」（上次露面第{last_seen}章，已沉睡{gap}章）"))

    # 2. 沉睡旧物与旧承诺（已埋且开放，严格不泄未揭晓里层真相）
    for p in ledger(book_dir, PROMISES).get("items", []):
        if p.get("status") not in OPEN_STATES or p.get("type") == "暂定决策":
            continue
        if is_dropped(p) or promise_needs_verify(p) or promise_plan_state(p) == "planned":
            continue
        last_t = promise_last_touch(p)
        if last_t is not None and 0 < last_t <= cutoff:
            gap = ref_seq - last_t
            label = p.get("surface_cover") or p.get("content") or ""
            candidates.append((gap + 1, f"旧物/旧账「{label[:26]}」（{p['id']}，已沉睡{gap}章）"))

    # 3. 早期前尘留痕（失去/旧伤/欠债/抵押/诺言等状态事件）
    ev_items = read_json(book_dir / EVENTS, {"events": []}).get("events", [])
    for ev in ev_items:
        ev_ch = as_int(ev.get("ch") if ev.get("ch") is not None else ev.get("chapter"))
        if ev_ch is None or not (0 < ev_ch <= cutoff):
            continue
        attr = str(ev.get("attr") or ev.get("attribute") or "")
        new_val = str(ev.get("new") or "")
        reason = str(ev.get("reason") or "")
        ev_blob = f"{attr} {new_val} {reason}"
        if any(k in ev_blob for k in ("失去", "伤", "欠", "债", "诺", "痕", "裂", "抵押", "当掉", "毁", "断", "丢")):
            ent = str(ev.get("entity") or "主角")
            val = (new_val or reason)[:24]
            gap = ref_seq - ev_ch
            candidates.append((gap, f"前尘留痕「{ent}·{attr}：{val}」（第{ev_ch}章）"))

    candidates.sort(key=lambda pair: (-pair[0], pair[1]))
    seen: set[str] = set()
    out: list[str] = []
    for _, line in candidates:
        if line not in seen:
            seen.add(line)
            out.append(line)
        if len(out) >= max(1, limit):
            break
    return out
