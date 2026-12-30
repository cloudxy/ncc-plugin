"""场景卡与故事审、知识点清单、写手包与派单头、字数检查点、审稿快照。"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from ncc_shared.craft import CraftEngine
from ..foundation.core import (BRIEF_DIR, HANDOFF_CFG, OPEN_STATES, ROLES, TECH_CFG, TRACK_PLAYBOOK, WORK, WRITER_GUARD, as_int, book_root, chars, current_chapter, ENTRY, ERAS, FACTS, KNOW_DIR, L, MATERIAL_HINT, PACK_BUDGET, PACK_DIR, PROMISES, SCENE_BATCH, SCENE_DIR, SCENE_KEY_REQUIRED, SCENE_REQUIRED, SEEDS, SNAPSHOT_DIR, STYLE_ANCHOR, WRITER_SEEDS, chapter_file, die, ensure_m3_fields, find_ch, han_words, knowledge_path, ledger, length_band, load, next_seq, normalize_domain, now, open_unit, plain, read_json, save, scene_path, section, sha16, unit_for_chapter)
from .ledgers import (
    dark_line_cooling,
    dormant_old_accounts,
    dropped_ch,
    focus_core,
    is_dropped,
    is_paid,
    is_promise_planted,
    is_unverified_resolve,
    paid_ch,
    promise_needs_verify,
    promise_plan_state,
    reader_now_lines,
)
from ..assets.materials import material_cards, material_refs
from ..assets.memory import handoff_slice, memory_slice
from ..foundation.core import writer_input_problems
from ..deconstruction.techniques import brief_lines, technique_cards, technique_refs, writer_lines


def scene_problems(book_dir: Path, seq: int, key: bool):
    p = scene_path(book_dir, seq)
    if not p.exists():
        return [f"缺场景卡: {SCENE_DIR}/ch-{seq:04d}.md（模板见 skills/ncc-write/references/scene-card.md）"], 0
    text = p.read_text("utf-8")
    blocks = re.split(r"^##\s*场景", text, flags=re.M)[1:]
    if not blocks:
        return ["场景卡里没有「## 场景」段"], 0
    problems = []
    if len(blocks) > 3:
        problems.append(f"一章 {len(blocks)} 场，超过 3 场（考虑拆章）")
    need = SCENE_REQUIRED + (SCENE_KEY_REQUIRED if key else ())
    for i, b in enumerate(blocks, 1):
        missing = [f for f in need if f not in b]
        if missing:
            problems.append(f"场景 {i} 缺: {'、'.join(missing)}" + ("（关键章用完整版）" if key else ""))
    refs = material_refs(text)
    if refs:
        lost = [r for r in refs if r not in material_cards(book_dir)]
        if lost:
            problems.append(f"引用的素材卡不存在: {'、'.join(lost)}（material list 查编号）")
    trefs = technique_refs(text)
    if trefs:
        lost = [r for r in trefs if r not in technique_cards(book_root(book_dir))]
        if lost:
            problems.append(f"引用的技法卡不存在: {'、'.join(lost)}（technique list 查编号）")
    problems += reveal_problems(book_dir, seq, blocks, text)
    return problems, len(blocks)


def scene_ready(book_dir: Path, c: dict):
    """返回 None 表示场景卡已过故事审且之后未改动，否则返回原因。"""
    sc = c.get("scenes") or {}
    if sc.get("review") != "passed":
        return "场景卡未过故事审（scene review --result pass）"
    if sc.get("sha") != sha16(scene_path(book_dir, c["seq"])):
        return "场景卡在故事审之后被改动，需要重审"
    return None


def cmd_scene(a):
    book_dir = Path(a.book_dir)
    d = load(book_dir)
    if a.action == "next":
        size = SCENE_BATCH.get(d.get("mode", "混合"), 3)
        chs = d.get("chapters", [])
        pending = [c["seq"] for c in chs if c.get("status") != "done" and (c.get("scenes") or {}).get("review") != "passed"]
        start = pending[0] if pending else max([c["seq"] for c in chs] or [0]) + 1
        batch = list(range(start, start + size))
        print(f"下一批场景卡：第 {batch[0]}–{batch[-1]} 章（{d.get('mode', '混合')}模式一批 {size} 章）")
        missing = [n for n in batch if n not in {c["seq"] for c in chs}]
        if missing:
            print(f"  先登记：{missing}（chapter add）")
        keys = [c["seq"] for c in chs if c["seq"] in batch and c.get("key")]
        if keys:
            print(f"  其中关键章 {keys}：场景卡须写完整版，由作者过目")
        return
    seqs = a.seq if isinstance(a.seq, list) else [a.seq]
    if a.action == "check":
        bad = False
        for seq in seqs:
            c = find_ch(d, seq)
            problems, n = scene_problems(book_dir, seq, c.get("key", False))
            if problems:
                bad = True
                print(f"SCENE ch{seq}: FAIL")
                for p in problems:
                    print(f"  - {p}")
            else:
                print(f"SCENE ch{seq}: {n} 场，格式完整")
        sys.exit(1 if bad else 0)
    # review（整批校验通过才写入）
    if a.by not in ("story-editor", "author"):
        die("--by 只能是 story-editor 或 author")
    results, errors = [], []
    for seq in seqs:
        c = find_ch(d, seq)
        problems, n = scene_problems(book_dir, seq, c.get("key", False))
        if a.result == "pass":
            if problems:
                errors += [f"ch{seq}: {p}" for p in problems]
            if c.get("key") and a.by != "author":
                errors.append(f"ch{seq} 是关键章，场景卡须由作者过目（--by author）")
        results.append((c, n))
    if errors:
        print("SCENE: 整批未写入")
        for e in errors:
            print(f"  - {e}")
        sys.exit(1)
    for c, n in results:
        c["scenes"] = {"count": n, "review": "passed" if a.result == "pass" else "revise", "by": a.by,
                       "at": now(), "note": a.note or "", "sha": sha16(scene_path(book_dir, c["seq"]))}
    save(book_dir, d)
    done_list = "、".join("ch" + str(c[0]["seq"]) for c in results)
    print(f"OK 场景卡故事审: {done_list} → "
          f"{'passed' if a.result == 'pass' else 'revise'}（{a.by}）")


BRIEF_TAIL = ("两难里的两个选项都不完全对。把人物的选择演出来，不要替他解释，也不要让任何人（包括叙述者）说出这场的意义。"
              "从视角人物能感知到的写起；他不知道的事，叙述也不知道。"
              "情绪落在选择、台词、物件和后果上；身体反应只写有后果的（手一抖摔了杯子、信封被攥皱），"
              "不用指尖、指节、喉结、呼吸、心跳这类小动作去标注情绪。写完删掉解释情绪、复述前情、结尾点题的句子。")


def knowledge_points(card: str):
    pts = []
    for m in re.finditer(r"知识[：:]\s*([^\n]+)", card):
        pts += [x.strip() for x in re.split(r"[；;、,，]", m.group(1)) if x.strip() and x.strip() not in ("无", "——", "-")]
    return pts


def knowledge_rows(book_dir: Path, seq: int):
    p = knowledge_path(book_dir, seq)
    if not p.exists():
        return None
    rows = []
    for line in p.read_text("utf-8").splitlines():
        t = line.strip()
        if not t.startswith("|") or set(t) <= {"|", "-", " ", ":"}:
            continue
        cells = [c.strip() for c in t.strip("|").split("|")]
        if cells and cells[0] == "知识点":
            continue
        rows.append(cells)
    return rows


def knowledge_problems(book_dir: Path, seq: int):
    rows = knowledge_rows(book_dir, seq)
    if rows is None:
        return [f"缺知识点清单: {KNOW_DIR}/ch-{seq:04d}.md（格式见 skills/ncc/references/domains/README.md 的「本章知识点清单格式」）"]
    if not rows:
        return ["知识点清单是空表"]
    problems = []
    for i, r in enumerate(rows, 1):
        if len(r) < 5:
            problems.append(f"第 {i} 行不足五栏（知识点｜学科｜写成什么｜来源｜状态）")
            continue
        point, dom, how, src, state = r[:5]
        if not normalize_domain(dom):
            problems.append(f"第 {i} 行「{point}」的学科「{dom}」不是 24 张卡之一")
        if state not in ("已核", "待核"):
            problems.append(f"第 {i} 行「{point}」的状态应为 已核 或 待核")
        elif state == "已核" and src in ("", "——", "-", "—"):
            problems.append(f"第 {i} 行「{point}」标了已核却没有来源")
        if not how:
            problems.append(f"第 {i} 行「{point}」缺\"写成什么\"")
        elif state == "待核" and re.search(r"\d|[一二两三四五六七八九十百千万半]+\s*(?:里|斤|两|年|月|天|日|夜|丈|尺|寸|度|公里|米|钱|文|贯|石|刻|时辰|人|兵|骑)", how):
            problems.append(f"第 {i} 行「{point}」是待核，写法里却有具体数字（宁缺律：改成可感的现象，如\"走到脚底起泡\"）")
    return problems


def knowledge_ready(book_dir: Path, seq: int):
    """场景卡标了知识点时，返回清单的问题；没标则返回空。"""
    card = scene_path(book_dir, seq)
    if not card.exists() or not knowledge_points(card.read_text("utf-8")):
        return []
    return knowledge_problems(book_dir, seq)


def cmd_knowledge(a):
    book_dir = Path(a.book_dir)
    d = load(book_dir)
    if a.action == "plan":
        need = []
        for seq in a.seq:
            find_ch(d, seq)
            card = scene_path(book_dir, seq)
            pts = knowledge_points(card.read_text("utf-8")) if card.exists() else []
            if pts:
                need.append(seq)
                print(f"第 {seq} 章：{'；'.join(pts)}")
            else:
                print(f"第 {seq} 章：场景卡没有标知识点")
        print(f"→ 派 scholar（一次）做第 {'、'.join(map(str, need))} 章的知识点清单" if need else "→ 这一批不派 scholar")
        return
    bad = False
    for seq in a.seq:
        problems = knowledge_problems(book_dir, seq)
        if problems:
            bad = True
            print(f"KNOWLEDGE ch{seq}: FAIL")
            for p in problems:
                print(f"  - {p}")
        else:
            rows = knowledge_rows(book_dir, seq)
            print(f"KNOWLEDGE ch{seq}: {len(rows)} 条，待核 {sum(1 for r in rows if r[4] == '待核')} 条")
    sys.exit(1 if bad else 0)


def cmd_era(a):
    if a.era not in ERAS:
        die(f"时代背景只能是 {'/'.join(ERAS)}")
    book_dir = Path(a.book_dir)
    d = ensure_m3_fields(load(book_dir))
    d["era"] = a.era
    save(book_dir, d)
    print(f"OK 时代背景={a.era}")


def cmd_study(a):
    book_dir = Path(a.book_dir)
    d = ensure_m3_fields(load(book_dir))
    if a.add:
        dom = normalize_domain(a.add)
        if not dom:
            die(f"「{a.add}」不是 24 张卡之一（见 skills/ncc/references/domains/README.md）")
        if dom not in d["study"]:
            d["study"].append(dom)
        save(book_dir, d)
    print("一书一深学：" + ("、".join(d["study"]) or "（未选）"))


REVEAL_LINE_RE = re.compile(
    r"^[ \t]*(?:[-*][ \t]*)?(?:伏笔回收|回收伏笔|揭晓伏笔|兑现承诺|本场兑现)[：:][ \t]*([^\n]*)$",
    re.M,
)
_REVEAL_NONE_HEAD = re.compile(
    r"^(?:无|暂无|没有|空|待填|待定|待排|待议|可选|示例|举例|样例|占位|批注|备注|说明|注|——|--|—|-)(?:$|[（(\[【：:，,；;\s—\-])"
)
_REVEAL_DISQUALIFIER = re.compile(
    r"(?:"
    r"例如|比如|示例|样例|举例|类似|形如|占位|模板|备选|候选|待选|待定|待排|待议|待核|待确认|[?？]"
    r"|模板说明|填写说明|格式说明|(?:^|[\s（(\[【，,：:])(?:批注|备注|注)(?:$|[：:\s—\-）)\]】，,；;])|(?:^|[\s（(\[【])说明(?:$|[：:\s—\-）)\]】])"
    r"|不回收|不揭晓|不兑现|不披露|不点破|不挑明|不说破|不拆穿|不公开|不亮底|不暴露|不揭|不收|(?:本[章场轮次]|暂|先)不破|只埋不收|有埋无收"
    r"|非本[章场轮次]|非(?:揭晓|回收|兑现|真义)|假揭晓|假回收|伪揭晓|伪回收|烟雾弹|障眼法|未触及真[义相]"
    r"|未回收|未揭晓|未兑现|尚未|暂未|暂不|先不|先勿|先别|决不|绝不|并不|并非|不是|不算|不可|不能|不得(?!不|已)|不要|不用|不必"
    r"|切勿|请勿|勿要|勿填|勿写|勿露|勿揭|勿收|切莫|莫要|莫写|莫露|莫揭|莫收"
    r"|可别|千万别|别写|别露|别揭|别收|别破|别点破|禁止|严禁|禁写|禁露|禁揭|禁收|禁披露|禁揭晓"
    r"|留到|留待|留给|留作|推迟|延后|延期|顺延|暂缓|搁置|押后|先压|先藏"
    r"|下[一]?[章场卷回次]|后[文续面]|日后|以后|将来|稍后|改日|择机|另[一]?[章场]|他章|隔章|跨章|卷末|终局|大结局"
    r"|(?:再|才|方|待|等)\s*(?:揭晓|回收|兑现|披露|点破|挑明|拆穿|亮底)"
    r"|第\s*[零〇一二三四五六七八九十百\d]+\s*[章场卷回]\s*(?:再|才|方|始|揭晓|回收|兑现|披露)"
    r"|(?:只|仅|先|只是|仅为)\s*(?:擦碰|推进|铺垫|暗示|露|写伪装|写明面)|擦碰(?:即可|不收|不揭|为主)"
    r")"
)
_PROMISE_ID_RE = re.compile(r"\b([A-Z]{1,4}-\d{4})\b")
_PAREN_SPAN_RE = re.compile(r"（[^（）]*）|\([^()]*\)|\[[^\[\]]*\]|【[^【】]*】")


def _strip_non_declarations(text: str) -> str:
    cleaned = re.sub(r"```.*?```", "", text, flags=re.S)
    cleaned = re.sub(r"<!--.*?-->", "", cleaned, flags=re.S)
    return cleaned


def _mask_parens(s: str) -> str:
    prev = None
    cur = s
    while prev != cur:
        prev = cur
        cur = _PAREN_SPAN_RE.sub(lambda m: " " * len(m.group(0)), cur)
    return cur


def _split_top_level(s: str, seps: set) -> list:
    masked = _mask_parens(s)
    parts = []
    start = 0
    for idx, ch in enumerate(masked):
        if ch in seps:
            parts.append(s[start:idx])
            start = idx + 1
    parts.append(s[start:])
    return parts


def _has_reveal_disqualifier(text: str) -> bool:
    if not text:
        return False
    if _REVEAL_DISQUALIFIER.search(text):
        return True
    if re.search(r"(?:^|[\s（(\[【，,：:])如\s*[\"“「『']?\s*$", text):
        return True
    return False


def declared_reveal_ids(card: str) -> list:
    """提取场景卡或章纲里显式、正向声明的本场有效回收承诺编号；忽略批注、占位、示例、否定与延后描述。"""
    cleaned = _strip_non_declarations(card)
    found = []
    for m in REVEAL_LINE_RE.finditer(cleaned):
        raw = re.sub(r"<[^>]*>", "", m.group(1)).strip()
        if not raw or _REVEAL_NONE_HEAD.match(raw):
            continue
        for clause in _split_top_level(raw, set("；;。｜|")):
            clause = clause.strip()
            if not clause or _REVEAL_NONE_HEAD.match(clause):
                continue
            for seg in _split_top_level(clause, set("，,")):
                seg = seg.strip()
                if not seg or _REVEAL_NONE_HEAD.match(seg):
                    continue
                masked_seg = _mask_parens(seg)
                matches = list(_PROMISE_ID_RE.finditer(masked_seg))
                if not matches:
                    continue
                group_prefix = seg[:matches[0].start()]
                group_suffix = seg[matches[-1].end():]
                if _has_reveal_disqualifier(group_prefix):
                    continue
                if len(matches) > 1 and _has_reveal_disqualifier(_mask_parens(group_suffix)):
                    continue
                for idx, hit in enumerate(matches):
                    pid = hit.group(1)
                    if pid.endswith("-0000"):
                        continue
                    prev_end = matches[idx - 1].end() if idx > 0 else 0
                    next_start = matches[idx + 1].start() if idx + 1 < len(matches) else len(seg)
                    before = seg[prev_end:hit.start()]
                    if idx > 0:
                        parts = _split_top_level(before, {"、"})
                        before = parts[-1] if parts else before
                    after = seg[hit.end():next_start]
                    if idx + 1 < len(matches):
                        after = _split_top_level(after, {"、"})[0]
                    if _has_reveal_disqualifier(before) or _has_reveal_disqualifier(after):
                        continue
                    if pid not in found:
                        found.append(pid)
    return found


def revealing_ids(card: str, items=None, seq: int = None) -> set:
    declared = set(declared_reveal_ids(card))
    if items is None:
        return declared
    by_id = {p["id"]: p for p in items if p.get("id")}
    valid = set()
    for pid in declared:
        p = by_id.get(pid)
        if not p or is_dropped(p):
            continue
        if promise_needs_verify(p) or promise_plan_state(p) == "planned":
            continue
        if seq is not None:
            created = as_int(p.get("created_ch"))
            if created is None or created > seq:
                continue
            if paid_ch(p) is not None and paid_ch(p) != seq:
                continue
        valid.add(pid)
    return valid


def reveal_problems(book_dir: Path, seq: int, blocks: list, full_text: str) -> list:
    items = ledger(book_dir, PROMISES)["items"]
    by_id = {p["id"]: p for p in items if p.get("id")}
    problems = []
    for i, b in enumerate(blocks, 1):
        for pid in declared_reveal_ids(b):
            p = by_id.get(pid)
            if not p:
                problems.append(f"场景 {i} 伏笔回收引用的承诺不存在: {pid}（promise list 查编号）")
            elif is_dropped(p):
                problems.append(f"场景 {i} 伏笔回收引用了已作废承诺: {pid}（作废承诺只写公开补偿，禁揭晓里层真相）")
            elif promise_needs_verify(p):
                problems.append(f"场景 {i} 伏笔回收编号 {pid} 处于待核状态，请先通过 promise verify 核定埋设/回收章")
            elif promise_plan_state(p) == "planned":
                problems.append(f"场景 {i} 伏笔回收编号 {pid} 尚未在正文埋设（plan_state=planned），不能提前回收")
            elif as_int(p.get("created_ch")) is None or as_int(p.get("created_ch")) > seq:
                problems.append(f"场景 {i} 伏笔回收编号 {pid} 在第 {p.get('created_ch')} 章才建立，不能提前回收")
            elif paid_ch(p) is not None and paid_ch(p) != seq:
                problems.append(f"场景 {i} 伏笔回收编号 {pid} 已在第 {paid_ch(p)} 章兑现，不能重复回收")
    for p in items:
        if is_dropped(p):
            truth = (p.get("true_meaning") or "").strip()
            if len(truth) >= 2 and truth in full_text:
                problems.append(f"承诺 {p['id']} 已作废，场景卡不得写入其未揭晓里层真相：{truth}")
    return problems


def truth_leaks(book_dir: Path, seq: int, text: str, allowed_ids: set = None) -> list:
    """铁律 9 延伸：未在本章揭晓（含已作废、待埋设、待核/缺回收实证或晚于本章才兑现）的伏笔，里层真相禁止混入写手包，防止剧透式笔法。"""
    allowed = allowed_ids or set()
    items = ledger(book_dir, PROMISES)["items"]
    leaks = []
    for p in items:
        truth = (p.get("true_meaning") or "").strip()
        if len(truth) < 2:
            continue
        if is_dropped(p):
            if truth in text:
                leaks.append(f"已作废伏笔未揭晓真相（{p['id']}）：{truth}")
            continue
        if promise_needs_verify(p) or promise_plan_state(p) == "planned":
            if truth in text:
                leaks.append(f"未核实或未埋设伏笔真相（{p['id']}）")
            continue
        pch = paid_ch(p)
        created = as_int(p.get("created_ch"))
        revealed_by_seq = (pch is not None and pch <= seq) or (
            p["id"] in allowed and created is not None and created <= seq and (pch is None or pch == seq)
        )
        if not revealed_by_seq and truth in text:
            leaks.append(f"未揭晓伏笔真相（{p['id']}）：{truth}")
    return leaks


def npc_sketches(card: str) -> list:
    out = []
    for m in re.finditer(r"配角(?:活人)?速写[：:]\s*([^\n]+)", card):
        val = m.group(1).strip()
        if val and val not in ("无", "——", "-"):
            out.append(val)
    return out


def _extract_story_pulse(card: str) -> str:
    """提取场景卡顶部或场内的「讲戏脉络」（说书人口气一口气串讲）；无则返回空字符串。"""
    parts = re.split(r"^##\s*场景", card, flags=re.M)
    preamble = parts[0] if parts else ""
    m_pre = re.search(r"(?:^[ \t]*[>*\-]?[ \t]*)?讲戏脉络[：:]\s*([^\n]+)", preamble, flags=re.M)
    if m_pre:
        val = m_pre.group(1).strip()
        if val and not val.startswith("<") and val not in ("无", "——", "-"):
            return val
    m_sec = re.search(r"^##\s*讲戏脉络\s*\n(.*?)(?=^##\s|\Z)", preamble, flags=re.M | re.S)
    if m_sec:
        val = " ".join(ln.lstrip("> -").strip() for ln in m_sec.group(1).splitlines() if ln.strip())
        if val and not val.startswith("<"):
            return val
    m_any = re.search(r"(?:^[ \t]*[>*\-]?[ \t]*)?讲戏脉络[：:]\s*([^\n]+)", card, flags=re.M)
    if m_any:
        val = m_any.group(1).strip()
        if val and not val.startswith("<") and val not in ("无", "——", "-"):
            return val
    return ""


def cmd_pack(a):
    book_dir = Path(a.book_dir)
    d = load(book_dir)
    c = find_ch(d, a.seq)
    why = scene_ready(book_dir, c)
    if why:
        die(f"不能组装写手包：{why}")
    card = scene_path(book_dir, a.seq).read_text("utf-8")
    blocks = re.split(r"^##\s*场景", card, flags=re.M)[1:]
    story_pulse = _extract_story_pulse(card)
    out = [f"# 第 {a.seq} 章 写手包", "", "> 由 ncc_state.py pack 组装。阅读顺序：写作简报 → 本书经验 → 作者刚说的 → 读者此刻 → 人物声音 → 可用材料 → 前情 → 前一章结尾 → 文风基准。", ""]

    prev = next((x for x in d.get("chapters", []) if x["seq"] == a.seq - 1), None)
    out += ["## 写作简报", ""]
    if story_pulse:
        out += [f"- **本章讲戏脉络（先顺着这口气入戏，勿照表格做填空题）**：{story_pulse}", ""]
    if prev and prev.get("hook") and prev["hook"].get("type"):
        hk = prev["hook"]
        hline = f"（定格：{hk['line']}）" if hk.get("line") else ""
        out += [f"- **章首 300 字秒接**：上一章停在「{hk['type']}·强度{hk.get('intensity')}{hline}」，本章开篇直接正面接住演下去，勿切镜头写无关寒暄或景物过渡。", ""]
    for i, b in enumerate(blocks, 1):
        body = b.split("\n", 1)[1] if "\n" in b else ""
        out += [f"### 场景 {i}", body.strip()]
        if "默认写法" in body:
            out.append("- 上面\"默认写法\"列的是这场最容易想到的走法：不要这样写。")
        if c.get("key") and "关键节拍" in body:
            out.append(f"- 关键节拍写 2–3 个版本，彼此走法不同，存到 {L('versions')}/，不要自己挑。")
        out += [f"- {BRIEF_TAIL}", ""]
    lo, hi, _ = length_band(book_dir, a.seq)
    out += ["### 篇幅", f"- 本章 {lo}–{hi} 字。分两段写：先把前半段（写到一个自然转场处）写进正文文件，"
            f"跑一次 `python3 {ENTRY} words {book_dir.resolve()} {a.seq}`，它会告诉你后半段大约还要多少字；"
            "再接着写后半段。只量这一次，不回头改前半段去追字数。",
            "- 简报里的事写完就停：不为凑字数加情节、加人物、加设定。写短了照实交回，由作者决定收不收。", ""]
    if a.note:
        out += ["### 经理的特别提醒（只写意图与材料）", a.note, ""]

    mem, shared, cut = memory_slice(book_dir, d, "writer", plain=True)
    if cut:
        print(f"提醒：写手经验省略 {cut} 条（超过预算，请整理记忆）", file=sys.stderr)
    said = handoff_slice(book_dir, d, "writer", seq=a.seq, plain=True)
    if mem or shared:
        out += ["## 本书经验（写成什么）", ""] + mem + shared + [""]
    if said:
        out += ["## 作者刚说的", ""] + said + [""]

    out += reader_now_lines(book_dir, d, a.seq, mask_truth=True) + [""]

    rows = knowledge_rows(book_dir, a.seq)
    if rows:
        out += ["## 本章知识点（scholar 已查；写成什么就照这个方向写）", ""]
        for r in rows:
            if len(r) >= 5:
                tail = "（待核：不写具体数字和术语，写可感的现象）" if r[4] == "待核" else ""
                out.append(f"- {r[0]}：{r[2]}{tail}")
        out.append("")

    out += ["## 人物声音", ""]
    names = []
    char_profiles: dict[str, dict[str, str]] = {}
    u = unit_for_chapter(d, a.seq)
    is_arc_beat = bool(c.get("key") or (u and u.get("arc_ch") == a.seq))
    arc_stage = (d.get("soul") or {}).get("arc_stage") or ""
    for p in sorted((book_dir / L("characters")).glob("*.md")):
        if p.stem.endswith("-采访") or p.stem not in card:
            continue
        names.append(p.stem)
        t = p.read_text("utf-8")
        char_profiles[p.stem] = {
            "name": p.stem,
            "desire": section(t, "欲望") or "",
            "fear": section(t, "恐惧") or "",
            "wound": section(t, "伤口") or "",
            "lie": section(t, "信错的那句话") or "",
            "contradiction": section(t, "内在矛盾") or "",
            "defense": section(t, "防御机制") or section(t, "面具与阴影") or "",
            "relations": section(t, "关系") or "",
            "voice": section(t, "声音") or "",
            "detail": section(t, "标志细节") or "",
        }
        out.append(f"### {p.stem}")
        for sec in ("欲望", "恐惧", "声音", "标志细节", "关系"):
            v = section(t, sec)
            if v and not v.startswith("<"):
                out.append(f"- {sec}：{v}")
        if is_arc_beat:
            lie = section(t, "信错的那句话")
            clash = section(t, "内在矛盾")
            is_protag = bool(section(t, "弧光"))
            cues = [x for x in (f"旧执念：{lie}" if lie and not lie.startswith("<") else "",
                                f"内在拉扯：{clash}" if clash and not clash.startswith("<") else "",
                                f"当前刻度：{arc_stage}" if (is_protag and arc_stage) else "") if x]
            if cues:
                out.append(f"- 行为反差张力（只通过动作与选择演出来，严禁内心独白点破）：{'；'.join(cues)}")
        out.append("")
    sketches = npc_sketches(card)
    if sketches:
        out.append("### 场内配角活人算盘（人人有私货，拒绝纯捧哏或无脑送人头）")
        out += [f"- {s}" for s in sketches] + [""]
    if not names and not sketches:
        out += ["（场景卡里没有出现已建卡的人物名）", ""]

    out += ["## 可用材料", ""]
    seeds = book_dir / SEEDS
    if seeds.exists():
        for line in seeds.read_text("utf-8").splitlines():
            m = re.match(r"^\|\s*(\d+)\s*\|[^|]*\|\s*([^|]+?)\s*\|", line)
            if m and m.group(1) in WRITER_SEEDS and m.group(2).strip():
                out.append(f"- 作者种子 #{m.group(1)}：{m.group(2).strip()}")
    mats = material_cards(book_dir)
    for r in material_refs(card):
        if r in mats:
            m = mats[r]
            out.append(f"- 素材 {r}：{m['内容']}（可用在：{m['可用处']}）{MATERIAL_HINT.get(m.get('可信级'), '')}")
    from ..quality.prose_craft import writer_sensory_lines
    out += writer_sensory_lines(book_dir, d, card)
    out += writer_lines(book_dir, card)
    promise_items = ledger(book_dir, PROMISES)["items"]
    rev_ids = revealing_ids(card, items=promise_items, seq=a.seq)
    for p in promise_items:
        if is_dropped(p):
            if (dropped_ch(p) == a.seq or p["id"] in card) and p.get("compensation"):
                out.append(f"- 承诺作废补偿交代（仅写公开替代交代，切勿透露作废前的原里层设定）：{p['compensation']}")
            continue
        # Fail-closed: planned / unknown / anchor-missing / unverified-resolve never inject truth or surface cover
        if promise_needs_verify(p) or promise_plan_state(p) == "planned":
            continue
        created = as_int(p.get("created_ch"))
        if created is None or created > a.seq:
            continue
        pch = paid_ch(p)
        revealing_here = (pch == a.seq) or (p["id"] in rev_ids)
        touched_here = (created == a.seq
                        or any(e.get("ch") == a.seq for e in p.get("progress", []))
                        or p["id"] in card)
        unrevealed_at_seq = p.get("status") in OPEN_STATES or ((pch or 0) > a.seq)
        if revealing_here and p.get("true_meaning"):
            rev_ids.add(p["id"])
            out.append(f"- 伏笔回收揭晓：{p['true_meaning']}（呼应第{created}章埋下的明面细节「{p.get('surface_cover') or p.get('content')}」）")
        elif touched_here and p.get("surface_cover") and unrevealed_at_seq and not revealing_here:
            out.append(f"- 明面细节埋设（当作寻常明线事物自然写出，切勿暗示深意）：{p['surface_cover']}")
    facts = read_json(book_dir / FACTS, {"facts": {}}).get("facts", {})
    for k, f in facts.items():
        if k in card:
            out.append(f"- {k} = {f['value']}（知识台账）")
    lex = book_dir / L("lexicon")
    if lex.exists():
        rows = [[x.strip() for x in line.strip().strip("|").split("|")] for line in lex.read_text("utf-8").splitlines()
                if line.strip().startswith("|") and not set(line.strip()) <= {"|", "-", " ", ":"}]
        head = rows[0] if rows else []
        col = head.index("读者已知") if "读者已知" in head else None
        for r in rows[1:]:
            if r and r[0] and r[0] in card:
                known = r[col] if col is not None and col < len(r) else ""
                out.append(f"- {r[0]}：读者目前知道「{known or '（未登记）'}」（设定词典；完整真相不进写手包）")
    out.append("")

    if not getattr(a, "no_craft", False):
        pov_m = re.search(r"视角[：:]\s*([^\n　\s（(]+)", card)
        pov_name = pov_m.group(1).strip() if pov_m else (names[0] if names else "")
        pov_profile = char_profiles.get(pov_name) or (char_profiles.get(names[0]) if names else None)
        motif_states: list[str] = []
        for p in promise_items:
            if p.get("type") == "母题" and p.get("status") in OPEN_STATES:
                if p.get("motif_state") or p.get("id") in card or (p.get("content") and p["content"][:4] in card):
                    st_no = p.get("current_stage") or 1
                    st_txt = p.get("motif_state") or p.get("content") or ""
                    if st_txt:
                        motif_states.append(f"{p.get('content', '')}（第{st_no}阶：{st_txt}）")
        style_p = book_dir / STYLE_ANCHOR
        has_style_anchor = bool(style_p.is_file() and style_p.read_text("utf-8").strip())
        route_delivery = (d.get("route") or {}).get("delivery") or "连载"
        include_exemplar = bool(
            getattr(a, "with_exemplar", False)
            or c.get("key")
            or route_delivery == "试写"
            or (a.seq <= 3 and not has_style_anchor)
        )
        local_ex_path = book_dir / WORK / "文风切片" / "exemplars.json"
        local_exemplars = read_json(local_ex_path, {"items": []}).get("items", []) if local_ex_path.is_file() else []
        craft_lines = CraftEngine().assemble_writer_craft_block(
            d,
            card,
            pov_profile=pov_profile,
            char_profiles=char_profiles,
            scene_chars=names,
            motif_states=motif_states,
            include_exemplar=include_exemplar,
            local_exemplars=local_exemplars,
            max_han=650,
        )
        safe_craft = [ln for ln in craft_lines if not writer_input_problems(d, ln)]
        if safe_craft:
            out += ["## 本场叙事与落笔工法", ""] + safe_craft + [""]

    out += ["## 前情", ""] + focus_core(book_dir, d, a.seq) + [""]
    if prev and (book_dir / prev.get("file", "")).is_file():
        tail = plain((book_dir / prev["file"]).read_text("utf-8")).strip()[-800:]
        out += ["## 前一章结尾（原文）", "", tail, ""]
    style = book_dir / STYLE_ANCHOR
    if style.exists() and style.read_text("utf-8").strip():
        out += ["## 文风基准（最后读）", "", style.read_text("utf-8").strip(), ""]

    text = "\n".join(out)
    problems = writer_input_problems(d, text) + truth_leaks(book_dir, a.seq, text, rev_ids)
    if problems:
        die("写手包内容不可见：" + "；".join(problems))
    size = len(re.findall(r"[\u4e00-\u9fff]", text))
    trimmed_note = ""
    if size > PACK_BUDGET:
        # 12k 硬预算优先级实裁：保护写作简报、读者此刻、本章知识点、本场叙事与落笔工法、文风基准；依次裁剪低优先级外围块
        protected_heads = ("## 写作简报", "## 读者此刻", "## 本章知识点", "## 本场叙事与落笔工法", "## 文风基准")
        sections_split = re.split(r"(?=^## )", text, flags=re.M)
        trim_order = ("## 前一章结尾", "## 前情", "## 可用材料", "## 人物声音")
        orig_size = size
        for target_head in trim_order:
            if size <= PACK_BUDGET:
                break
            for idx_s, blk in enumerate(sections_split):
                if blk.startswith(target_head) and not blk.startswith(protected_heads):
                    lines_b = blk.splitlines()
                    if target_head == "## 前一章结尾":
                        body_tail = "\n".join(lines_b[2:])
                        if len(body_tail) > 400:
                            sections_split[idx_s] = "\n".join(lines_b[:2] + [body_tail[-400:]]) + "\n"
                    else:
                        while len(lines_b) > 4 and len(re.findall(r"[\u4e00-\u9fff]", "".join(sections_split))) > PACK_BUDGET:
                            lines_b.pop()
                        sections_split[idx_s] = "\n".join(lines_b) + "\n（已按 12k 预算自动裁剪低优先级外围条目）\n"
                    text = "".join(sections_split)
                    size = len(re.findall(r"[\u4e00-\u9fff]", text))
                    break
        if size < orig_size:
            trimmed_note = f"，已从 {orig_size} 字自动精裁至预算内"
            print(f"提醒：写手包原 {orig_size} 字超 {PACK_BUDGET}，已保护核心块并自动精裁外围材料至 {size} 字", file=sys.stderr)
    dest = book_dir / PACK_DIR / f"ch-{a.seq:04d}.md"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text + "\n", "utf-8")
    c["pack"] = str(dest.relative_to(book_dir))
    save(book_dir, d)
    print(f"OK 写手包 {c['pack']}（{size} 字{trimmed_note}" + (f"，超过预算 {PACK_BUDGET}，请删减材料" if size > PACK_BUDGET else "") + "）")


def cmd_brief(a):
    """其余角色的派单头：本角色记忆、作者刚说的（按可见范围切）、技法参考。写手用 pack。"""
    book_dir = Path(a.book_dir)
    d = load(book_dir)
    role = a.role
    if role == "writer":
        die("写手用 pack：写手包里已经带了本书经验、作者刚说的和场景卡引用的文笔参考")
    if role not in ROLES:
        die(f"--role 只能是 {'/'.join(r for r in ROLES if r != 'writer')}")
    seqs = a.seq or []
    head = f"# 派单头：{role}" + (f"（第 {'、'.join(map(str, seqs))} 章）" if seqs else "") + (f"｜任务：{a.task}" if a.task else "")
    what = "这个画像的校准备注" if role == "reader" else "本角色的记忆、作者刚说的话、技法参考"
    out = [head, "", f"> 由 ncc_state.py brief 组装：{what}。任务材料按派单包的 inputs 读；角色定义见 agents/{role}.md。", ""]
    mem, shared, cut = memory_slice(book_dir, d, role, kinds=["校准"] if role == "reader" else None, persona=a.persona)
    out += ["## 本书记忆" if role != "reader" else "## 校准备注（来自真实读者数据）", ""] + (mem or ["- （无）"]) + [""]
    if shared:
        out += ["## 跨书经验", ""] + shared + [""]
    if cut:
        out += [f"> 还有 {cut} 条没放进来（超上限，单元整理时合并或归档）", ""]
    if HANDOFF_CFG["visibility"].get(role):
        said = handoff_slice(book_dir, d, role, seq=seqs[0] if seqs else None)
        out += ["## 作者刚说的（会话交接）", ""] + (said or ["- （无）"]) + [""]
    elif role != "reader":
        out += [f"> 不带会话交接：{HANDOFF_CFG['why_none']}", ""]
    if role in TECH_CFG["per_role"]:
        tl = brief_lines(book_dir, d, role, seqs)
        out += ["## 技法参考（借写法，不借事件链；推荐理由仍先从作者种子长出来）", ""] + (tl or ["- （拆书技法库暂无对应卡，见下方原生叙事与工法参考）"]) + [""]
    if role != "reader":
        ref_seq = seqs[0] if seqs else next_seq(d)
        recent_scenes = []
        for s_seq in range(max(1, ref_seq - 15), ref_seq):
            sp = scene_path(book_dir, s_seq)
            if sp.is_file():
                recent_scenes.append((s_seq, sp.read_text("utf-8")))
        cur_scene_txt = ""
        for s_seq in seqs[:2]:
            sp = scene_path(book_dir, s_seq)
            if sp.is_file():
                cur_scene_txt += "\n" + sp.read_text("utf-8")
        native_craft = CraftEngine().assemble_brief_craft_lines(
            role,
            d,
            recent_chapters=d.get("chapters") or [],
            recent_scenes=recent_scenes,
            current_scene_text=cur_scene_txt,
        )
        if native_craft:
            out += ["## 原生叙事与工法参考（按本书路由与当前场次自动匹配）", ""] + native_craft + [""]
    if role in ("outliner", "story-editor"):
        ref_seq = seqs[0] if seqs else next_seq(d)
        cool = dark_line_cooling(ledger(book_dir, PROMISES)["items"], ref_seq)
        if cool:
            out += ["## 暗线冷却预警（建议本批用一石二鸟明线遮眼法顺手擦碰）", ""]
            out += [f"- {p['id']} [{line}] 沉底 {gap} 章：{p['content']}"
                    + (f"（明面伪装：{p['surface_cover']}）" if p.get("surface_cover") else "") for p, line, gap in cool[:4]] + [""]
        dormant = dormant_old_accounts(book_dir, d, ref_seq)
        if dormant:
            out += ["## 翻旧账与草蛇灰线唤醒（本批破局或惹祸优先拿旧人旧物接扣子，少编一次性工具人）", ""]
            out += [f"- {item}" for item in dormant] + [""]
        if (book_dir / TRACK_PLAYBOOK).is_file():
            out += ["## 本书赛道白金母本", "", f"- 已生成专属赛道母本：`{TRACK_PLAYBOOK}`，排卡与故事审须对齐其核心爽感杠杆、配速与红线。", ""]
    if a.note:
        out += ["## 经理的特别提醒", a.note, ""]
    name = role + (f"-ch-{seqs[0]:04d}" if seqs else "") + (f"-{a.persona}" if a.persona else "") + (f"-{a.task}" if a.task and not seqs else "")
    dest = book_dir / BRIEF_DIR / f"{name}.md"
    dest.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(out)
    dest.write_text(text + "\n", "utf-8")
    print(f"OK 派单头 {dest.relative_to(book_dir)}（{chars([text])} 字）；派单包的 inputs 里放它的路径")


def cmd_words(a):
    """量字数。写前半段后量一次，给出后半段还剩多少（只量这一次，不据此回改前半段）。"""
    book_dir = Path(a.book_dir)
    d = load(book_dir)
    c = find_ch(d, a.seq)
    p = Path(a.file) if a.file else chapter_file(book_dir, c)
    if not p.is_file():
        die(f"找不到文件：{p}")
    n = han_words(p.read_text("utf-8"))
    lo, hi, src = length_band(book_dir, a.seq)
    print(f"第 {a.seq} 章现在 {n} 字；本章区间 {lo}–{hi} 字（来自{src}）")
    if n < lo:
        print(f"后半段大约还要 {lo - n}–{hi - n} 字。照简报写完就停，不为凑字数加内容。")
    elif n <= hi:
        print(f"已在区间内；后半段最多还能写 {hi - n} 字，简报里的事写完就停。")
    else:
        print(f"已超出上限 {n - hi} 字：后半段只收尾，不再展开。")


def paragraphs(text: str):
    return [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]


def cmd_review(a):
    book_dir = Path(a.book_dir)
    d = load(book_dir)
    c = find_ch(d, a.seq)
    body = book_dir / c.get("file", "")
    if not body.is_file():
        die(f"找不到第 {a.seq} 章正文：{c.get('file')}")
    snap = book_dir / SNAPSHOT_DIR / f"ch-{a.seq:04d}.md"
    if a.action == "plan":
        items = ledger(book_dir, PROMISES)["items"]
        payoff = [p["id"] for p in items if paid_ch(p) == a.seq and p.get("type") in ("爽点欠账", "名场面")]
        reasons = []
        if c.get("key"):
            reasons.append("关键章（另做成对比较）")
        if a.seq <= 3:
            reasons.append("开篇（查签约点）")
        if payoff:
            reasons.append(f"本章兑现 {payoff}（查欠·挣·超·证）")
        print(f"第 {a.seq} 章审稿计划：continuity 必派（硬伤层，含契约与毒点）")
        print("  pulse：" + ("派——" + "；".join(reasons) if reasons else "不派（常规章、无兑现）"))
        snap.parent.mkdir(parents=True, exist_ok=True)
        snap.write_text(body.read_text("utf-8"), "utf-8")
        print(f"  已存正文快照：{snap.relative_to(book_dir)}（修订后用 review delta 只看改动）")
        return
    # delta
    if not snap.exists():
        die("没有快照：先 review plan")
    old, new = paragraphs(snap.read_text("utf-8")), paragraphs(body.read_text("utf-8"))
    old_set = set(old)
    changed = [(i, p) for i, p in enumerate(new, 1) if p not in old_set]
    removed = len([p for p in old if p not in set(new)])
    if not changed and not removed:
        print(f"第 {a.seq} 章：快照之后没有改动")
    else:
        print(f"第 {a.seq} 章改动：{len(changed)} 段新增或修改，{removed} 段删除。复审只看这些段落与上次不通过的项：")
        for i, p in changed:
            print(f"\n[第 {i} 段]\n{p}")
    snap.write_text(body.read_text("utf-8"), "utf-8")
