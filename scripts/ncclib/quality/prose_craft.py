"""四步场景感官组装、双角色对戏沙盒、遮名对白盲测、深层句法去AI与作者改稿蒸馏（M3/M4/M5）。"""

from __future__ import annotations

import difflib
import json
import re
import statistics
import sys
from collections import Counter
from pathlib import Path

from ncc_shared.craft import CraftEngine
from ncc_shared.quality.mechanical import (
    HAN_RE,
    QUOTED,
    analyze_chinese_prosody,
    burstiness,
    deep_syntax_findings,
    han_count,
    strip_md,
)

from ..foundation.core import (
    AUTHOR_DIR,
    STYLE_ANCHOR,
    WORK,
    L,
    book_root,
    chapter_file,
    die,
    find_ch,
    load,
    now,
    read_json,
    scene_path,
    section,
    split_names,
    write_json,
    writer_input_problems,
)

_FILLER_TOKENS = (
    "缓缓",
    "微微",
    "轻轻",
    "淡淡",
    "不禁",
    "不由得",
    "仿佛",
    "一丝",
    "一抹",
    "突然",
    "其实",
    "十分",
    "非常",
    "有些",
    "竟然",
)
_MASK_LABELS = ("甲", "乙", "丙", "丁", "戊", "己", "庚", "辛")


def _resolve_target_text(book_or_file: Path, seq: int | None):
    if book_or_file.is_file():
        return book_or_file, None, {}, book_or_file.read_text(encoding="utf-8")
    if (book_or_file / "book.json").is_file():
        d = load(book_or_file)
        if seq is None:
            die("传入书目录时需要提供章号 seq")
        c = find_ch(d, seq)
        p = chapter_file(book_or_file, c)
        return p, book_or_file, d, p.read_text(encoding="utf-8")
    die(f"找不到正文文件或书目录：{book_or_file}")


def writer_sensory_lines(book_dir: Path, book_data: dict, card_text: str) -> list[str]:
    """为写手包生成已过铁律九脱敏的四步感官锚点（仅在场景卡显式挂载或路线开启时调用）。"""
    m_bundle = re.search(r"(?:场景包|感官包)[：:]\s*([^\n]+)", card_text)
    bundle = m_bundle.group(1).strip() if m_bundle else ""
    if not bundle and not book_data.get("route"):
        return []
    hint = bundle or " ".join(re.findall(r"(?:地点|目标|两难|冲突)[：:]\s*([^\n]+)", card_text)[:3])
    if not hint.strip():
        return []
    genre = (book_data.get("genre_tags") or [""])[0]
    engine = CraftEngine()
    asm = engine.assemble_scene_sensory(hint, genre=genre, bundle_name=bundle, role="writer")
    lines: list[str] = []
    for slot, item in (asm.get("steps") or {}).items():
        anchor = item.get("sensory_anchors") or ""
        state = item.get("state_and_interaction") or ""
        if anchor or state:
            text = f"- 感官锚点[{slot}]：{anchor}" + (f"；器物交互：{state}" if state else "")
            if not writer_input_problems(book_data, text):
                lines.append(text)
    return lines[:4]


def _cmd_assemble(a):
    book_dir = Path(a.book_dir)
    d = load(book_dir)
    rt = d.get("route") or {}
    hint = (a.scene or "").strip()
    if not hint and a.seq is not None:
        cp = scene_path(book_dir, a.seq)
        if cp.is_file():
            hint = cp.read_text(encoding="utf-8")[:500]
    hint = hint or "谈判交锋"
    genre = a.genre or ((d.get("genre_tags") or [""])[0])
    engine = CraftEngine()
    asm = engine.assemble_scene_sensory(hint, genre=genre, bundle_name=a.bundle or "", role="writer")
    lex = engine.query_lexicon(
        hint,
        platform=rt.get("platform") or "",
        delivery=rt.get("delivery") or "连载",
        era=d.get("era") or "",
        role="writer",
    )
    payload = {"sensory_assembly": asm, "register_lexicon": lex}
    if getattr(a, "json", False):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    print(f"# 四步场景感官与语域组装卡（语域：{lex.get('register')}）")
    if asm.get("bundle"):
        print(f"- 场景组合包：{asm['bundle']}")
    print(f"- 组装法则：{asm.get('assembly_tip')}")
    for slot, item in (asm.get("steps") or {}).items():
        print(f"## {slot}（{item.get('id')} {item.get('name')}）")
        if item.get("sensory_anchors"):
            print(f"- 感官锚点：{item['sensory_anchors']}")
        if item.get("state_and_interaction"):
            print(f"- 状态与交互：{item['state_and_interaction']}")
        if item.get("real_replacement"):
            print(f"- 正面落笔示范：{item['real_replacement']}")
    print("## 分生态语域弹药")
    print(f"- 推荐强动词：{'、'.join(lex.get('strong_verbs') or [])}")
    print(f"- 语域提示：{lex.get('craft_tip')}")
    if lex.get("era_note"):
        print(f"- 时代口径：{lex['era_note']}")


def _cmd_dialogue_box(a):
    book_dir = Path(a.book_dir)
    d = load(book_dir)
    names = split_names(a.chars)
    if len(names) < 2:
        die("prose dialogue-box 需要 --chars 至少两名角色（用逗号分隔）")
    profiles = []
    for name in names:
        cp = book_dir / L("characters") / f"{name}.md"
        if cp.is_file():
            raw = cp.read_text(encoding="utf-8")
            profiles.append(
                {
                    "name": name,
                    "desire": section(raw, "欲望") or "（待补）",
                    "fear": section(raw, "恐惧") or "（待补）",
                    "voice": section(raw, "声音") or "（待补四维声口：句长/职业词/施压方式/失态小动作）",
                    "detail": section(raw, "标志细节") or "（待补旧癖或磨损细节）",
                    "defense": section(raw, "防御机制") or section(raw, "面具与阴影") or "",
                    "relations": section(raw, "关系") or "",
                }
            )
        else:
            profiles.append(
                {
                    "name": name,
                    "desire": "（未建人物卡，按场上当下利益填）",
                    "fear": "（未建人物卡，写清他最怕失去的筹码）",
                    "voice": "（定义句长、口癖禁忌、施压方式与失态动作）",
                    "detail": "（绑定一件随身物件或职业习惯）",
                    "defense": "",
                    "relations": "",
                }
            )
    prof_map = {p["name"]: p for p in profiles}
    engine = CraftEngine()
    constellation_tensions = engine.build_constellation_tension(prof_map, names, role="writer")
    tactic_hint = (getattr(a, "tactic", "") or "").strip()
    matrix = engine.query_narrative_matrix("turns", tactic_hint or (a.conflict or ""), role="writer")
    tactics = (matrix.get("sections") or {}).get("turn_taking_tactics") or []
    if not tactics:
        tactics = (engine.query_narrative_matrix("turns", "", role="writer").get("sections") or {}).get("turn_taking_tactics") or []
    picked_tactics = tactics[:2]
    payload = {
        "book": d.get("title"),
        "chars": profiles,
        "conflict": a.conflict or "争夺不可兼得的有限筹码",
        "prop_anchor": a.prop or "桌上的一份关键文书或日常器物",
        "narrative_distance": a.distance or "近贴自由间接",
        "turn_taking_tactics": picked_tactics,
        "constellation_tensions": constellation_tensions,
        "subtext_rules": [
            "表层话术：双方都拿体面理由或规矩说事，绝不直接喊出“我恨你/你太自私”",
            "底层意图：每句台词都在试探底牌、推卸代价或逼对方先亮筹码",
            "道具支点：把情绪落到交互器物状态变化上（推回、按住、折角、倒满、扣下）",
            "叙述距离：删去“他心想/他觉得”，让视线挑选和叙述语调直接带出视角人物偏见与内心沉默",
            "反乒乓对话：禁止一问一答等长轮流接球，每两三轮用沉默、错位答非所问或器物动作打断节拍",
        ],
    }
    if getattr(a, "json", False):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    print(f"# 双角色即兴对戏沙盒：{ ' vs '.join(names) }")
    print(f"- 冲突焦点：{payload['conflict']}")
    print(f"- 交互道具支点：{payload['prop_anchor']}")
    print(f"- 叙述距离档位：{payload['narrative_distance']}")
    if picked_tactics:
        print("## 推荐话轮博弈招式")
        for tac in picked_tactics:
            print(f"- [{tac.get('id')} {tac.get('name')}] {tac.get('writer_safe')}")
    if constellation_tensions:
        print("## 人物共轭星座与镜像张力")
        for ct_line in constellation_tensions:
            print(f"- {ct_line}")
    for prof in profiles:
        print(f"## {prof['name']}")
        print(f"- 欲望：{prof['desire']}")
        print(f"- 恐惧：{prof['fear']}")
        print(f"- 声口指纹：{prof['voice']}")
        print(f"- 标志细节：{prof['detail']}")
    print("## 双层潜台词试戏纪律（先试撞 300 字再入正文）")
    for r in payload["subtext_rules"]:
        print(f"- {r}")


def _cmd_blind_voice(a):
    path, book_dir, d, raw = _resolve_target_text(Path(a.target), a.seq)
    known_names: list[str] = []
    if book_dir is not None:
        cdir = book_dir / L("characters")
        if cdir.is_dir():
            known_names = [p.stem for p in sorted(cdir.glob("*.md")) if not p.stem.endswith("-采访")]

    paras = [p.strip() for p in strip_md(raw).splitlines() if p.strip()]
    turns: list[tuple[str, str]] = []
    for p in paras:
        quotes = [m.group(0)[1:-1].strip() for m in QUOTED.finditer(p) if len(HAN_RE.findall(m.group(0))) >= 2]
        if not quotes:
            continue
        outside = QUOTED.sub(" ", p)
        speaker = ""
        for nm in known_names:
            if nm and nm in outside:
                speaker = nm
                break
        if not speaker:
            m_sp = re.search(r"([\u4e00-\u9fff]{2,3})(?:道|说|问|笑|冷声|低声|叹|沉声|摆手|抬头|看着)", outside)
            speaker = m_sp.group(1) if m_sp else "未具名说话人"
        for q in quotes:
            turns.append((speaker, q))

    speakers = list(dict.fromkeys(sp for sp, _ in turns))
    mask_map = {
        sp: f"说话人{_MASK_LABELS[i]}" if i < len(_MASK_LABELS) else f"说话人{i + 1}"
        for i, sp in enumerate(speakers)
    }

    stats: dict[str, dict] = {}
    for sp in speakers:
        lines = [q for s, q in turns if s == sp]
        lens = [len(HAN_RE.findall(x)) for x in lines]
        q_rate = sum(1 for x in lines if "？" in x or "?" in x) / max(len(lines), 1)
        ex_rate = sum(1 for x in lines if "！" in x or "!" in x) / max(len(lines), 1)
        stats[sp] = {
            "mask": mask_map[sp],
            "turns": len(lines),
            "avg_han": round(statistics.mean(lens), 1) if lens else 0.0,
            "question_rate": round(q_rate, 2),
            "exclaim_rate": round(ex_rate, 2),
        }

    warnings: list[str] = []
    named_stats = [(sp, st) for sp, st in stats.items() if sp != "未具名说话人" and st["turns"] >= 2]
    for i in range(len(named_stats)):
        for j in range(i + 1, len(named_stats)):
            sp_a, st_a = named_stats[i]
            sp_b, st_b = named_stats[j]
            if abs(st_a["avg_han"] - st_b["avg_han"]) <= 2.5 and abs(st_a["question_rate"] - st_b["question_rate"]) <= 0.15:
                warnings.append(
                    f"声口雷同风险：{sp_a}（均长 {st_a['avg_han']} 字）与 {sp_b}（均长 {st_b['avg_han']} 字）节奏接近，建议强化职业语汇、句长差或施压习惯"
                )
    # 乒乓对白对称度与伪科普台词检测
    bare_quote_run = 0
    max_bare_run = 0
    for p in paras:
        outside_han = len(HAN_RE.findall(QUOTED.sub("", p)))
        if p and p[0] in "“「『\"" and outside_han <= 4:
            bare_quote_run += 1
            max_bare_run = max(max_bare_run, bare_quote_run)
        else:
            bare_quote_run = 0
    if max_bare_run >= 6:
        warnings.append(f"乒乓对白风险：存在连续 {max_bare_run} 段纯引号无动作/沉默打断的均质问答，建议插入器物动作或错位话轮")
    pseudo_info_re = re.compile(r"(?:你知道的|你应该记得|正如你所知|众所周知)[，,][^”」』\"]{2,25}(?:三年前|去年|当年|一直|规则|规矩)")
    pseudo_hits = [q[:36] for _, q in turns if pseudo_info_re.search(q)]
    if pseudo_hits:
        warnings.append(f"伪科普台词风险：命中 {len(pseudo_hits)} 处“你知道的…”式向读者解释背景的对白（如「{pseudo_hits[0]}」）")

    masked_quiz = []
    for sp, q in turns[:16]:
        masked_q = q
        for nm in speakers:
            if nm and nm != "未具名说话人":
                masked_q = masked_q.replace(nm, "[人名]")
        masked_quiz.append({"mask": mask_map[sp], "line": masked_q})

    payload = {
        "file": str(path),
        "total_turns": len(turns),
        "speaker_stats": stats,
        "warnings": warnings,
        "blind_quiz": masked_quiz,
    }
    if getattr(a, "json", False):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    print(f"# 遮名对白盲测：{path.name}（提取对白 {len(turns)} 句，角色 {len(speakers)} 位）")
    for sp, st in stats.items():
        print(
            f"- {st['mask']}（对应：{sp}）：{st['turns']} 句，均长 {st['avg_han']} 字，"
            f"问句占比 {st['question_rate']}，感叹占比 {st['exclaim_rate']}"
        )
    if warnings:
        print("## 声口区分告警")
        for w in warnings:
            print(f"- {w}")
    print("## 盲读台词抽样（捂住姓名，看能否一眼认出谁在说话）")
    for row in masked_quiz[:10]:
        print(f"- [{row['mask']}] “{row['line']}”")


def _cmd_deep_check(a):
    path, book_dir, d, raw = _resolve_target_text(Path(a.target), a.seq)
    rt = (d.get("route") or {}) if d else {}
    cliches = CraftEngine().cliche_blacklist()
    warns, meta = deep_syntax_findings(
        raw,
        delivery=rt.get("delivery") or "连载",
        platform=rt.get("platform") or "",
        era=d.get("era") or "",
        extra_cliches=cliches,
    )
    rhythm = burstiness(raw) or {}
    payload = {
        "file": str(path),
        "han_words": han_count(raw),
        "rhythm": rhythm,
        "deep_syntax": meta,
        "warnings": warns,
        "pass": meta["total_issues"] == 0,
    }
    if getattr(a, "json", False):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"# 深层去 AI 句法四刀体检：{path.name}（{payload['han_words']} 字｜问题合计 {meta['total_issues']} 处）")
        if rhythm:
            print(
                f"- 句长起伏参考：共 {rhythm['sentences']} 句，均长 {rhythm['mean_len']} 字，"
                f"变异系数 CV={rhythm['cv']}，15–35 字中段占比 {rhythm['mid_band_share']}"
            )
        if warns:
            for w in warns:
                print(f"- [待修] {w}")
        else:
            print("- 结论：未检出均质句长、平衡对偶、安全隐喻或段尾强行升华病灶。")
    if getattr(a, "strict", False) and meta["total_issues"] > 0:
        sys.exit(1)


def _cmd_learn_diff(a):
    book_dir = Path(a.book_dir)
    d = load(book_dir)
    draft_path = Path(a.draft)
    rev_path = Path(a.revised)
    if not draft_path.is_file():
        die(f"找不到 AI 初稿文件：{draft_path}")
    if not rev_path.is_file():
        die(f"找不到作者改定稿文件：{rev_path}")

    draft_raw = draft_path.read_text(encoding="utf-8")
    rev_raw = rev_path.read_text(encoding="utf-8")
    draft_han = han_count(draft_raw)
    rev_han = han_count(rev_raw)
    delta_ratio = round((rev_han - draft_han) / max(draft_han, 1), 3)

    deleted_fillers = Counter()
    for tok in _FILLER_TOKENS:
        diff_cnt = draft_raw.count(tok) - rev_raw.count(tok)
        if diff_cnt > 0:
            deleted_fillers[tok] = diff_cnt

    draft_r = burstiness(draft_raw) or {"mean_len": 0, "cv": 0}
    rev_r = burstiness(rev_raw) or {"mean_len": 0, "cv": 0}

    draft_lines = [ln.strip() for ln in strip_md(draft_raw).splitlines() if ln.strip()]
    rev_lines = [ln.strip() for ln in strip_md(rev_raw).splitlines() if ln.strip()]
    sm = difflib.SequenceMatcher(None, draft_lines, rev_lines)
    sample_pairs: list[dict[str, str]] = []
    local_slice_candidates: list[dict[str, object]] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "replace" and i1 < i2 and j1 < j2:
            if len(sample_pairs) < 3:
                sample_pairs.append({"before": draft_lines[i1][:90], "after": rev_lines[j1][:90]})
            before_blk = "\n".join(draft_lines[i1:i2]).strip()[:380]
            after_blk = "\n".join(rev_lines[j1:j2]).strip()[:380]
            if han_count(before_blk) >= 20 and han_count(after_blk) >= 20:
                move_tag = "去修饰提动词" if any(tok in before_blk and tok not in after_blk for tok in _FILLER_TOKENS) else (
                    "压缩凝练去水" if han_count(after_blk) < han_count(before_blk) else "画面与话轮精修"
                )
                local_slice_candidates.append(
                    {
                        "id": f"LOCAL-{now()[:10]}-{len(local_slice_candidates) + 1:02d}",
                        "scene_type": "本书作者改稿高光切片",
                        "title": move_tag,
                        "before": before_blk,
                        "after": after_blk,
                        "moves": [f"{move_tag}（源自 {draft_path.name} → {rev_path.name}）"],
                        "created_at": now(),
                    }
                )
        if len(sample_pairs) >= 3 and len(local_slice_candidates) >= 3:
            break

    distilled_habits: list[str] = []
    if delta_ratio <= -0.08:
        distilled_habits.append(f"偏好紧凑压缩（本轮净压缩 {abs(delta_ratio) * 100:.1f}%），先删过场概述再留动作。")
    if deleted_fillers:
        top_del = "、".join(f"「{k}」(-{v})" for k, v in deleted_fillers.most_common(5))
        distilled_habits.append(f"高频删去软修饰词：{top_del}，改用更直接的动词与动作落点。")
    if rev_r["cv"] > draft_r["cv"] + 0.05:
        distilled_habits.append(
            f"主动拉大句长起伏（CV 由 {draft_r['cv']} 升至 {rev_r['cv']}），长短句错落更明显。"
        )
    if draft_lines and rev_lines and draft_lines[-1] != rev_lines[-1]:
        distilled_habits.append("倾向重写段尾/章末收束句，偏好具体画面或未尽台词收尾。")
    if not distilled_habits:
        distilled_habits.append("以局部措辞微调为主，整体句段结构与初稿相近。")

    applied = False
    if getattr(a, "apply", False):
        block_lines = [
            f"### 蒸馏记录（{now()[:10]}｜{draft_path.name} -> {rev_path.name}）",
            *[f"- {h}" for h in distilled_habits],
        ]
        for pair in sample_pairs[:2]:
            block_lines.append(f"- 改法示例：「{pair['before']}」 → 「{pair['after']}」")
        block_text = "\n".join(block_lines)
        guard_errs = writer_input_problems(d, block_text)
        if guard_errs:
            die("改稿蒸馏内容触发写手隔离校验，未写入文风基准：" + "；".join(guard_errs))
        anchor_path = book_dir / STYLE_ANCHOR
        anchor_path.parent.mkdir(parents=True, exist_ok=True)
        existing = anchor_path.read_text(encoding="utf-8") if anchor_path.is_file() else "# 文风基准\n"
        header = "## 作者改稿蒸馏（自动提炼）"
        if header not in existing:
            existing = existing.rstrip() + f"\n\n{header}\n"
        anchor_path.write_text(existing.rstrip() + "\n\n" + block_text + "\n", encoding="utf-8")

        growth_path = book_root(book_dir) / AUTHOR_DIR / "成长档案.json"
        growth = read_json(growth_path, {"records": []})
        growth.setdefault("records", []).append(
            {
                "at": now(),
                "kind": "learn_diff",
                "book": d.get("title") or book_dir.name,
                "compression_ratio": delta_ratio,
                "cv_before": draft_r["cv"],
                "cv_after": rev_r["cv"],
                "deleted_fillers": dict(deleted_fillers),
            }
        )
        write_json(growth_path, growth)

        # P1 本书自有高光切片回流：经铁律九核验后写入 .ncc/文风切片/exemplars.json（供 pack 优先回流）
        local_saved = 0
        if local_slice_candidates:
            ex_path = book_dir / WORK / "文风切片" / "exemplars.json"
            ex_store = read_json(ex_path, {"items": []})
            items = list(ex_store.get("items") or [])
            for cand in local_slice_candidates:
                blob = f"{cand['before']}\n{cand['after']}"
                if not writer_input_problems(d, blob):
                    items.append(cand)
                    local_saved += 1
            ex_store["items"] = items[-12:]
            ex_store["updated_at"] = now()
            write_json(ex_path, ex_store)
        applied = True

    payload = {
        "draft_han": draft_han,
        "revised_han": rev_han,
        "compression_ratio": delta_ratio,
        "deleted_fillers": dict(deleted_fillers),
        "rhythm_before": draft_r,
        "rhythm_after": rev_r,
        "habits": distilled_habits,
        "sample_pairs": sample_pairs,
        "applied_to_style_anchor": applied,
        "local_exemplars_saved": local_saved if applied else 0,
    }
    if getattr(a, "json", False):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    print(f"# 作者改稿文笔蒸馏：{draft_path.name} ({draft_han} 字) → {rev_path.name} ({rev_han} 字)")
    for h in distilled_habits:
        print(f"- {h}")
    for pair in sample_pairs:
        print(f"- 对比：「{pair['before']}」 → 「{pair['after']}」")
    if applied:
        print(f"OK 已通过铁律九校验并写入 {STYLE_ANCHOR} 与成长档案")


def _cmd_blocking(a):
    book_dir = Path(a.book_dir)
    load(book_dir)
    chars = split_names(a.chars) if getattr(a, "chars", "") else []
    terrain = (getattr(a, "terrain", "") or "").strip()
    conflict = (getattr(a, "conflict", "") or "").strip()
    if not chars and getattr(a, "seq", None) is not None:
        cp = scene_path(book_dir, a.seq)
        if cp.is_file():
            txt = cp.read_text(encoding="utf-8")
            cdir = book_dir / L("characters")
            if cdir.is_dir():
                chars = [p.stem for p in sorted(cdir.glob("*.md")) if not p.stem.endswith("-采访") and p.stem in txt]
            if not conflict:
                m_t = re.search(r"翻转[：:]\s*([^\n]+)", txt)
                conflict = m_t.group(1).strip() if m_t else ""
    if not chars:
        chars = ["主角", "核心对手", "旁观关键人"]
    blk = CraftEngine().build_spatial_blocking(chars, terrain_hint=terrain, conflict_hint=conflict, role="writer")
    if getattr(a, "json", False):
        print(json.dumps(blk, ensure_ascii=False, indent=2))
        return
    print(f"# 空间三角调度卡：{' / '.join(blk.get('characters') or chars)}")
    for el in blk.get("elements") or []:
        print(f"- {el}")
    chrono = blk.get("chronotope") or {}
    if chrono.get("name"):
        print(f"- 时空体诗学隐喻[{chrono['name']}]：{chrono.get('writer_safe') or ''}")


def _cmd_prosody(a):
    path, _, _, raw = _resolve_target_text(Path(a.target), getattr(a, "seq", None))
    res = analyze_chinese_prosody(raw)
    res["file"] = str(path)
    if getattr(a, "json", False):
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return
    print(f"# 汉语声律气口与语言肌理报告：{path.name}（{res['han_words']} 字｜结论：{res['verdict']}）")
    print(
        f"- 句数：{res['sentence_count']}｜短句落钉率(2–7字)：{res['short_landing_rate']}"
        f"｜奇偶句交错率：{res['odd_even_alternation_rate']}"
    )
    print(
        f"- 单音节骨相动词：{res['crisp_mono_verb_count']} 处（{res['crisp_mono_per_1k']}/千字）"
        f"｜四字套词：{res['plastic_idiom_count']} 处（{res['plastic_idiom_per_1k']}/千字）"
    )
    print(
        f"- 煽情同步过载句：{res['melodrama_overload_sentences']} 处"
        f"｜喂饭式满溢解释：{res['over_explained_hits']} 处"
    )
    if res["advice"]:
        print("## 调优建议")
        for adv in res["advice"]:
            print(f"- {adv}")
    else:
        print("- 汉语声律顿挫与克制留白俱佳。")


def cmd_prose(a):
    act = a.action
    if act == "assemble":
        _cmd_assemble(a)
    elif act == "dialogue-box":
        _cmd_dialogue_box(a)
    elif act == "blocking":
        _cmd_blocking(a)
    elif act == "prosody":
        _cmd_prosody(a)
    elif act == "blind-voice":
        _cmd_blind_voice(a)
    elif act == "deep-check":
        _cmd_deep_check(a)
    elif act == "learn-diff":
        _cmd_learn_diff(a)
    else:
        die(f"未知 prose 动作：{act}")
