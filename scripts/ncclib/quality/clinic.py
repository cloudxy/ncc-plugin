"""倒列场景删留审计、五轮分层非破坏改稿状态机、平庸章阻断与九大症状急救门诊（M6）。"""

from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

from ncc_shared.craft import CraftEngine
from ncc_shared.quality.mechanical import QUOTED, burstiness, deep_syntax_findings, strip_md

from ..foundation.core import (
    EVENTS,
    PROMISES,
    WORK,
    L,
    chapter_file,
    die,
    find_ch,
    han_words,
    ledger,
    load,
    now,
    read_json,
    scene_path,
    unit_for_chapter,
    write_json,
)
from ..narrative.ledgers import chapter_touches, promise_overdue
from ..narrative.routing import default_route_of
from ..narrative.schemes import weave_summary

FIVE_PASSES = (
    (1, "v1-初稿", "v2-结构", "第一轮·结构与因果：核对开篇悬念与终局代价支点，执行倒列场景删并补"),
    (2, "v2-结构", "v3-人声", "第二轮·人物视角与配角自主性：清除视角越界心理，执行遮名对白测试"),
    (3, "v3-人声", "v4-呼吸", "第三轮·场景进出与详略呼吸：晚进早出砍寒暄赶路，压成带质感概述"),
    (4, "v4-呼吸", "v5-句法", "第四轮·朗读气口、句法顿挫与动词温度：破均质句长、去平衡对偶与翻译腔"),
    (5, "v5-句法", "v6-定稿", "第五轮·事实台账与标点错字销账：核对年份工龄、左右耳伤势与道具位置"),
)

_PLEASANTRY_RE = re.compile(r"(?:寒暄|吃了吗|天气不错|早安|泡了杯茶|一路走来|下楼|推门而出|穿好衣服|走回宿舍)")


def _load_events(book_dir: Path) -> list[dict]:
    data = read_json(book_dir / EVENTS, {"events": []})
    return list(data.get("events") or []) if isinstance(data, dict) else []


def _event_ch(e: dict):
    return e.get("chapter") if e.get("chapter") is not None else e.get("ch")


def _event_attr(e: dict) -> str:
    return str(e.get("attribute") or e.get("attr") or "")


def _cmd_reverse_audit(a):
    book_dir = Path(a.book_dir)
    d = load(book_dir)
    chs = sorted(d.get("chapters") or [], key=lambda c: c.get("seq", 0))
    if not chs:
        die("book.json 中尚无已登记章节，无法生成倒列场景删留表")
    lo = int(a.from_ch or chs[0]["seq"])
    hi = int(a.to_ch or chs[-1]["seq"])
    selected = [c for c in chs if lo <= c["seq"] <= hi]
    if not selected:
        die(f"第 {lo}–{hi} 章范围内没有章节")

    promises = ledger(book_dir, PROMISES)["items"]
    events = _load_events(book_dir)

    # 先按正序计算各章信号，再倒序从末场往前审计
    meta_by_seq: dict[int, dict] = {}
    for c in selected:
        seq = c["seq"]
        touches = chapter_touches(promises, seq)
        ch_events = [e for e in events if _event_ch(e) == seq]
        card_p = scene_path(book_dir, seq)
        card_txt = card_p.read_text(encoding="utf-8") if card_p.is_file() else ""
        body_p = book_dir / c.get("file", "")
        body_txt = body_p.read_text(encoding="utf-8") if body_p.is_file() else ""
        u = unit_for_chapter(d, seq)
        is_arc = bool(c.get("key") or (u and u.get("arc_ch") == seq))
        opening_250 = strip_md(body_txt)[:250]
        pleasantry_hits = len(_PLEASANTRY_RE.findall(opening_250))
        quote_cnt = len(QUOTED.findall(body_txt))
        meta_by_seq[seq] = {
            "seq": seq,
            "key": bool(c.get("key")),
            "arc": is_arc,
            "tension": c.get("tension") or "",
            "touches": touches,
            "events": ch_events,
            "pleasantry_opening": pleasantry_hits >= 2 and not touches,
            "quiet_gravity": bool((ch_events or is_arc or any(k == "建立" for _, k in touches)) and quote_cnt <= 3),
            "props_or_time": (c.get("end") or {}).get("time") or (c.get("end") or {}).get("place") or "未记",
            "card_present": bool(card_txt),
        }

    rows = []
    reversed_seqs = [c["seq"] for c in reversed(selected)]
    for idx, seq in enumerate(reversed_seqs):
        m = meta_by_seq[seq]
        prev_seq = reversed_seqs[idx + 1] if idx + 1 < len(reversed_seqs) else None
        prev_m = meta_by_seq.get(prev_seq) if prev_seq is not None else None
        delta_parts = [f"{pid}({act})" for pid, act in m["touches"]]
        delta_parts += [f"{e.get('entity')}.{_event_attr(e)}={e.get('new')}" for e in m["events"][:2]]
        delta_desc = "；".join(delta_parts) if delta_parts else "无不可逆事实或承诺变动"

        rulers: list[str] = []
        verdict = "保留"
        if m["quiet_gravity"]:
            verdict = "坚决保留（安静重力场戏）"
            rulers.append("标尺3：虽安静无吵架，但改写后文重力场，千金不换")
        elif not m["touches"] and not m["events"] and not m["key"]:
            verdict = "疑似空转，建议合并或删去"
            rulers.append("标尺1：零承诺与状态增量，与邻场互换无损")
        if m["pleasantry_opening"]:
            rulers.append("标尺2：章首寒暄赶路过长，压成一句带质感概述晚进早出")
        if m["key"] and prev_m and not prev_m["events"] and not prev_m["touches"]:
            rulers.append(f"标尺4：关键转折前第 {prev_seq} 章缺少代价/失血支点，注意补足铺垫")

        rows.append(
            {
                "seq": seq,
                "irreversible_delta": delta_desc,
                "time_place": m["props_or_time"],
                "verdict": verdict,
                "rulers": rulers,
            }
        )

    lines = [
        f"# 倒列场景删留审计表（第 {hi} 章倒推至第 {lo} 章）",
        "",
        "> 破除前情护短：从末场倒推，按四把标尺（互换无损即合并、纯寒暄压概述、安静重力场戏保护、转折前补失血支点）裁决去留。",
        "",
        "| 倒序章号 | 不可逆事实 / 承诺变化 | 时空推移 | 删留裁决 | 标尺说明 |",
        "|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| 第 {r['seq']} 章 | {r['irreversible_delta']} | {r['time_place']} | {r['verdict']} | "
            f"{'；'.join(r['rulers']) or '正常推进'} |"
        )
    text = "\n".join(lines) + "\n"
    if getattr(a, "write", False):
        dest = book_dir / L("reviews") / "倒列场景删留表.md"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8")
        print(f"OK 倒列场景删留表已写入：{dest.relative_to(book_dir)}")
    elif getattr(a, "json", False):
        print(json.dumps({"range": [lo, hi], "rows": rows}, ensure_ascii=False, indent=2))
    else:
        print(text)


def _pass_state_path(book_dir: Path) -> Path:
    return book_dir / WORK / "五轮改稿" / "current.json"


def _snapshot_scope(book_dir: Path, d: dict, scope: str, target_dir: Path) -> list[str]:
    target_dir.mkdir(parents=True, exist_ok=True)
    chs = d.get("chapters") or []
    m_ch = re.fullmatch(r"ch-(\d+)", scope)
    if m_ch:
        seq = int(m_ch.group(1))
        selected = [c for c in chs if c.get("seq") == seq]
    else:
        selected = list(chs)
    copied: list[str] = []
    for c in selected:
        src = book_dir / c.get("file", "")
        if src.is_file():
            dst = target_dir / src.name
            shutil.copy2(src, dst)
            copied.append(src.name)
    return copied


def _cmd_pass_init(a):
    book_dir = Path(a.book_dir)
    d = load(book_dir)
    scope = (a.scope or "full").strip()
    run_id = now().replace(":", "").replace("-", "").replace(" ", "_")[:15]
    run_dir = book_dir / WORK / "五轮改稿" / run_id
    snap_dir = run_dir / "v1-初稿"
    copied = _snapshot_scope(book_dir, d, scope, snap_dir)
    state = {
        "run_id": run_id,
        "scope": scope,
        "current_pass": 1,
        "completed": False,
        "started_at": now(),
        "snapshots": {"v1-初稿": str(snap_dir.relative_to(book_dir))},
        "files_backed_up": copied,
        "notes": [],
    }
    write_json(_pass_state_path(book_dir), state)
    print(f"OK 五轮改稿初始化完成（run={run_id}，范围={scope}，已备份 {len(copied)} 个初稿文件到 {snap_dir.relative_to(book_dir)}）")
    print(f"  当前轮次：{FIVE_PASSES[0][3]}")


def _cmd_pass_advance(a):
    book_dir = Path(a.book_dir)
    d = load(book_dir)
    sp = _pass_state_path(book_dir)
    if not sp.is_file():
        die("尚未启动五轮改稿：先运行 clinic pass-init <书目录>")
    state = read_json(sp, {})
    if state.get("completed"):
        die("当前五轮改稿已全部完结；如需新一轮，请运行 clinic pass-init")
    if not (a.location or "").strip() or not (a.change or "").strip() or not (a.cause or "").strip():
        die("修订手记三项必填：--location（位置）、--change（改了什么）、--cause（治哪条病因）")

    cur = int(state.get("current_pass", 1))
    _, _, next_snap_label, pass_desc = FIVE_PASSES[cur - 1]
    run_dir = book_dir / WORK / "五轮改稿" / state["run_id"]
    snap_dir = run_dir / next_snap_label
    copied = _snapshot_scope(book_dir, d, state["scope"], snap_dir)
    state["snapshots"][next_snap_label] = str(snap_dir.relative_to(book_dir))
    state["notes"].append(
        {
            "pass": cur,
            "pass_name": pass_desc,
            "at": now(),
            "location": a.location.strip(),
            "change": a.change.strip(),
            "cause": a.cause.strip(),
            "snapshot": str(snap_dir.relative_to(book_dir)),
            "backed_up_count": len(copied),
        }
    )
    if cur >= 5:
        state["completed"] = True
        state["finished_at"] = now()
    else:
        state["current_pass"] = cur + 1
    write_json(sp, state)
    if state["completed"]:
        print(f"OK 第 5 轮定稿完成，已留档 {snap_dir.relative_to(book_dir)}；v1-初稿原件完整保留。")
    else:
        print(f"OK 第 {cur} 轮完成并留档 {snap_dir.relative_to(book_dir)} → 进入第 {cur + 1} 轮：{FIVE_PASSES[cur][3]}")


def _cmd_pass_status(a):
    book_dir = Path(a.book_dir)
    sp = _pass_state_path(book_dir)
    if not sp.is_file():
        print("尚未启动五轮改稿（运行 clinic pass-init <书目录> 开始）")
        return
    state = read_json(sp, {})
    if getattr(a, "json", False):
        print(json.dumps(state, ensure_ascii=False, indent=2))
        return
    status = "已完结" if state.get("completed") else f"进行中：第 {state.get('current_pass')} 轮"
    print(f"# 五轮改稿状态（run={state.get('run_id')}｜范围={state.get('scope')}｜{status}）")
    if not state.get("completed"):
        cur = int(state.get("current_pass", 1))
        print(f"- 本轮任务：{FIVE_PASSES[cur - 1][3]}")
    print("- 已留档版本：" + "、".join(f"{k}({v})" for k, v in (state.get("snapshots") or {}).items()))
    for n in state.get("notes") or []:
        print(f"  - 第 {n['pass']} 轮 [{n['location']}] {n['change']}（病因：{n['cause']}）")


def _cmd_mediocrity_check(a):
    book_dir = Path(a.book_dir)
    d = load(book_dir)
    seq = int(a.seq)
    rt = default_route_of(d)
    c = find_ch(d, seq)
    body_p = chapter_file(book_dir, c)
    raw = body_p.read_text(encoding="utf-8")

    promises = ledger(book_dir, PROMISES)["items"]
    touches = chapter_touches(promises, seq)
    events = [e for e in _load_events(book_dir) if _event_ch(e) == seq]
    rhythm = burstiness(raw) or {"cv": 0.0}
    quotes = QUOTED.findall(raw)
    u = unit_for_chapter(d, seq)
    is_arc_or_key = bool(c.get("key") or (u and u.get("arc_ch") == seq))

    if rt["delivery"] != "连载":
        result = {
            "seq": seq,
            "delivery": rt["delivery"],
            "mediocre": False,
            "reason": "当前为非连载交稿模式（整稿/试写），豁免连载平庸鸡肋章阻断，改走五轮修订与倒列删留",
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    # 标尺 3 保护：有不可逆状态变化、关键章、弧光显影章，或场景卡显式标注「闲笔蓄势/G2/省笔/春秋笔法/物候起兴/肉身时间锚」，绝不误判为平庸水章
    card_p = scene_path(book_dir, seq)
    card_txt = card_p.read_text(encoding="utf-8") if card_p.is_file() else ""
    explicit_quiet_gear = bool(re.search(r"叙事档位[^\n：:]*[：:][^\n]*(?:闲笔蓄势|G2)", card_txt))
    literary_restraint_exempt = bool(re.search(r"(?:省笔|计白当黑|春秋笔法|物候起兴|肉身时间锚)", card_txt))
    quiet_protected = bool(
        events
        or is_arc_or_key
        or any(act in ("建立", "兑现") for _, act in touches)
        or (explicit_quiet_gear and (touches or "关系" in card_txt or "母题" in card_txt))
        or literary_restraint_exempt
    )
    cadence = CraftEngine().analyze_batch_cadence(d.get("chapters") or [], delivery=rt["delivery"])
    reasons: list[str] = []
    if not quiet_protected:
        if not touches:
            reasons.append("零读者向承诺建立/推进/兑现")
        if not events:
            reasons.append("零不可逆人物/器物状态变化")
        if rhythm.get("cv", 0.0) < 0.30:
            reasons.append(f"句长起伏偏平（CV={rhythm.get('cv', 0.0)} < 0.30）")
        if len(quotes) < 2:
            reasons.append("缺少正面交锋对白与潜台词拉扯")

    mediocre = (not quiet_protected) and len(reasons) >= 3
    result = {
        "seq": seq,
        "delivery": rt["delivery"],
        "han_words": han_words(raw),
        "explicit_quiet_gear": explicit_quiet_gear,
        "quiet_gravity_protected": quiet_protected,
        "mediocre": mediocre,
        "reasons": reasons,
        "cadence_warnings": cadence.get("warnings", []),
        "prescription": (
            "建议至少补足两项：1) 增加一件器物易手/损毁或不可逆代价；2) 切入有潜台词的筹码交锋；3) 打破均质句长并落钩"
            if mediocre
            else "通过：本章具备实质推进、不可逆变化或受保护的安静重力场"
        ),
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if mediocre:
        sys.exit(1)


def _cmd_rescue(a):
    book_dir = Path(a.book_dir)
    d = load(book_dir)
    rt = default_route_of(d)
    pb_res = CraftEngine().query_playbooks(a.symptom, delivery=rt["delivery"], role="story-editor")

    chs = d.get("chapters") or []
    cur_seq = max([c["seq"] for c in chs] or [1])
    promises = ledger(book_dir, PROMISES)["items"]
    overdue = [p for p in promises if promise_overdue(p, cur_seq)]
    weave = weave_summary(book_dir, d, max(1, cur_seq - 10), cur_seq)
    recent_ai = 0
    if chs:
        last_p = book_dir / chs[-1].get("file", "")
        if last_p.is_file():
            _, dm = deep_syntax_findings(
                last_p.read_text(encoding="utf-8"),
                delivery=rt["delivery"],
                platform=rt.get("platform") or "",
                era=d.get("era") or "",
            )
            recent_ai = dm["total_issues"]

    diagnostics = [
        f"当前路线：{rt['format']} / {rt.get('platform') or '未限定'} / 交稿={rt['delivery']}",
        f"逾期未兑现承诺：{len(overdue)} 条",
        f"近 10 章三线失衡告警：{len(weave['strand_warnings'])} 条",
        f"最新章深层 AI 句法问题：{recent_ai} 处",
    ]
    payload = {
        "symptom": a.symptom,
        "book_vitals": diagnostics,
        "matched_playbooks": pb_res.get("playbooks") or [],
        "prescriptions": pb_res.get("prescriptions") or [],
        "blast_radius_rule": "最小改动半径原则：连载期已发布章绝不大动前文骨架，优先从门面简介、下一章首 500 字回弹或局部单场切口止血。",
    }
    if getattr(a, "json", False):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    print(f"# 症状急救门诊：{a.symptom}")
    print("## 本书当下体征")
    for line in diagnostics:
        print(f"- {line}")
    print("## 命中急救剧本")
    for pb in payload["matched_playbooks"]:
        print(f"- [{pb.get('playbook_id')}] {pb.get('title')}：{pb.get('summary')}")
    if payload["prescriptions"]:
        print("## 靶向手术处方")
        for pr in payload["prescriptions"]:
            print(f"- {pr.get('title')}：{pr.get('snippet')[:150]}")
    print(f"- 手术纪律：{payload['blast_radius_rule']}")


def cmd_clinic(a):
    act = a.action
    if act == "reverse-audit":
        _cmd_reverse_audit(a)
    elif act == "pass-init":
        _cmd_pass_init(a)
    elif act == "pass-advance":
        _cmd_pass_advance(a)
    elif act == "pass-status":
        _cmd_pass_status(a)
    elif act == "mediocrity-check":
        _cmd_mediocrity_check(a)
    elif act == "rescue":
        _cmd_rescue(a)
    else:
        die(f"未知 clinic 动作：{act}")
