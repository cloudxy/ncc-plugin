"""跨平台书目录排他锁与写后事务化候选台账抽取入账（M8）。"""

from __future__ import annotations

import contextlib
import json
import os
import re
from pathlib import Path

from ..assets.hybrid_recall import extract_alias_groups
from ..foundation.core import (
    EVENTS,
    FACTS,
    HAN,
    OPEN_STATES,
    PROMISES,
    WORK,
    L,
    chapter_file,
    die,
    find_ch,
    ledger,
    load,
    now,
    read_json,
    save,
    write_json,
)

_STATE_PATTERNS = (
    ("损毁", re.compile(r"([\u4e00-\u9fff]{2,6})(?:摔碎|折断|撕碎|烧毁|裂成|砸烂|毁了)")),
    ("受伤", re.compile(r"([\u4e00-\u9fff]{2,4})(?:受了伤|骨折|流血|负伤|震伤|失聪|断了一根)")),
    ("易手", re.compile(r"(?:交出|递给|夺走|收进|扣下|拿走)了?([\u4e00-\u9fff]{2,8})")),
)


@contextlib.contextmanager
def book_file_lock(book_dir: Path):
    """跨平台排他文件锁（释放时自动清理临时锁文件，不污染工作区快照）。"""
    lock_path = book_dir / WORK / ".book.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(lock_path, "a+", encoding="utf-8")
    try:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        yield lock_path
    finally:
        try:
            if os.name == "nt":
                import msvcrt

                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        finally:
            fh.close()
            lock_path.unlink(missing_ok=True)


def _candidate_path(book_dir: Path, seq: int) -> Path:
    return book_dir / WORK / "候选入账" / f"ch-{seq:04d}.json"


def _cmd_extract(a):
    book_dir = Path(a.book_dir)
    d = load(book_dir)
    seq = int(a.seq)
    c = find_ch(d, seq)
    p = chapter_file(book_dir, c)
    raw = p.read_text(encoding="utf-8")

    # 1. 已知角色与别名命中
    cdir = book_dir / L("characters")
    known_chars = [x.stem for x in sorted(cdir.glob("*.md")) if not x.stem.endswith("-采访")] if cdir.is_dir() else []
    alias_lookup = extract_alias_groups(book_dir)
    alias_mentions = []
    for name in sorted(alias_lookup):
        if name in raw:
            alias_mentions.append({"mention": name, "group": sorted(alias_lookup[name])})

    # 2. 候选新专名（双引号/书名号或高频称谓且未建卡）
    lex_text = (book_dir / L("lexicon")).read_text(encoding="utf-8") if (book_dir / L("lexicon")).is_file() else ""
    facts = read_json(book_dir / FACTS, {"facts": {}}).get("facts", {})
    named_cands = []
    for m in re.finditer(r"([\u4e00-\u9fff]{2,3})(?:主任|掌门|长老|公子|小姐|师兄|先生|厂长|队长)", raw):
        cand = m.group(0)
        if cand not in known_chars and cand not in lex_text and cand not in facts and cand not in named_cands:
            named_cands.append(cand)

    # 3. 器物与伤势状态事件候选
    event_cands = []
    for attr, pat in _STATE_PATTERNS:
        for m in pat.finditer(raw):
            ent = m.group(1)
            snip = raw[max(0, m.start() - 8):min(len(raw), m.end() + 12)].replace("\n", " ")
            event_cands.append(
                {
                    "entity": ent,
                    "chapter": seq,
                    "attribute": attr,
                    "old": "原状",
                    "new": m.group(0),
                    "reason": f"第 {seq} 章自动抽取候选",
                    "evidence": snip.strip(),
                }
            )
            if len(event_cands) >= 6:
                break

    # 4. 开放承诺推进候选
    promises = ledger(book_dir, PROMISES)["items"]
    promise_cands = []
    for pr in promises:
        if pr.get("status") not in OPEN_STATES:
            continue
        content = str(pr.get("content") or "")
        grams = [
            seg[i : i + 2]
            for seg in re.findall(r"[\u4e00-\u9fff]{2,}", content)
            for i in range(len(seg) - 1)
        ]
        hits = [g for g in dict.fromkeys(grams) if g in raw]
        if len(hits) >= 2:
            promise_cands.append(
                {
                    "id": pr["id"],
                    "content": content,
                    "matched_keywords": hits[:4],
                    "note": f"第 {seq} 章正文命中关键词（{'、'.join(hits[:3])}）",
                }
            )

    # 5. 章末续写状态候选
    last_lines = [ln.strip() for ln in raw.splitlines() if HAN.search(ln)]
    end_hint = last_lines[-1][:60] if last_lines else ""

    bundle = {
        "seq": seq,
        "file": str(p.relative_to(book_dir)),
        "extracted_at": now(),
        "new_entity_candidates": named_cands[:10],
        "alias_mentions": alias_mentions[:12],
        "event_candidates": event_cands,
        "promise_touch_candidates": promise_cands[:8],
        "chapter_end_candidate": {"next": end_hint},
        "applied": False,
    }
    dest = _candidate_path(book_dir, seq)
    write_json(dest, bundle)
    if getattr(a, "json", False):
        print(json.dumps(bundle, ensure_ascii=False, indent=2))
        return
    print(f"OK 候选入账已抽取：{dest.relative_to(book_dir)}")
    print(
        f"  新专名候选 {len(bundle['new_entity_candidates'])}｜别名提及 {len(bundle['alias_mentions'])}｜"
        f"状态事件候选 {len(bundle['event_candidates'])}｜承诺推进候选 {len(bundle['promise_touch_candidates'])}"
    )
    print(f"  审阅后确认入账：autocommit apply {book_dir} {seq} --confirm")


def _cmd_apply(a):
    book_dir = Path(a.book_dir)
    seq = int(a.seq)
    if not getattr(a, "confirm", False):
        die("autocommit apply 写入真实台账必须显式传入 --confirm（防止未经作者确认改账）")
    cp = _candidate_path(book_dir, seq)
    if not cp.is_file():
        die(f"找不到候选入账文件：{cp}（先运行 autocommit extract）")

    with book_file_lock(book_dir):
        d = load(book_dir)
        c = find_ch(d, seq)
        bundle = read_json(cp, {})

        # 事务化追加状态事件
        ev_data = read_json(book_dir / EVENTS, {"events": []})
        events = ev_data.setdefault("events", [])
        added_events = 0
        existing_sigs = {(e.get("entity"), e.get("chapter"), e.get("attribute"), e.get("new")) for e in events}
        for cand in bundle.get("event_candidates") or []:
            sig = (cand.get("entity"), cand.get("chapter"), cand.get("attribute"), cand.get("new"))
            if sig not in existing_sigs:
                events.append({**cand, "at": now()})
                existing_sigs.add(sig)
                added_events += 1
        write_json(book_dir / EVENTS, ev_data)

        # 事务化追加承诺推进
        pr_data = read_json(book_dir / PROMISES, {"items": []})
        touched_promises = 0
        for pc in bundle.get("promise_touch_candidates") or []:
            pr = next((x for x in pr_data["items"] if x.get("id") == pc.get("id")), None)
            if not pr:
                continue
            prog = pr.setdefault("progress", [])
            if not any(e.get("ch") == seq for e in prog):
                prog.append({"ch": seq, "note": pc.get("note") or f"第 {seq} 章自动确认推进", "at": now()})
                touched_promises += 1
        write_json(book_dir / PROMISES, pr_data)

        # 若章节尚无 end.next，则补齐章末续写提示
        end_cand = (bundle.get("chapter_end_candidate") or {}).get("next") or ""
        if end_cand and not (c.get("end") or {}).get("next"):
            c.setdefault("end", {})["next"] = end_cand
        save(book_dir, d)

        bundle["applied"] = True
        bundle["applied_at"] = now()
        write_json(cp, bundle)

    print(
        f"OK autocommit apply 第 {seq} 章完成（状态事件 +{added_events}，承诺推进 +{touched_promises}，排他锁已释放）"
    )


def cmd_autocommit(a):
    if a.action == "extract":
        _cmd_extract(a)
    elif a.action == "apply":
        _cmd_apply(a)
    else:
        die(f"未知 autocommit 动作：{a.action}")
