"""Pure deterministic bidirectional mapping helpers for working copies, settings, founding, and promises."""

import json
import re
from pathlib import PurePosixPath
from uuid import NAMESPACE_URL, uuid5

from ncc_data.domain.studio_catalog import (
    _ACTIVE_STATUSES,
    _DROPPED_STATUSES,
    _LEGACY_SUSPENDED_STATUSES,
    _PLANTED_EXPLICIT_STATUSES,
    _REMINDER_STATUSES,
    _RESOLVED_STATUSES,
    _UNKNOWN_STATUSES,
    _UNPLANTED_STATUSES,
    resolve_foreshadow_chapters,
)
from ncc_shared.errors import require
from ncc_shared.serialization import digest

PROMISES_PATH = "06-台账/承诺台账.json"
OPLOG_PATH = ".ncc/操作日志.jsonl"
MASTER_OUTLINE_PATH = "02-大纲/总纲.md"
SCENE_DIR = "02-大纲/场景卡"
CHAPTER_OUTLINE_DIR = "02-大纲/章纲"
PROSE_DIR = "04-正文"
SETTINGS_DIR = "01-设定"
CHARACTERS_DIR = "01-设定/人物卡"
CATEGORIES_DIR = "01-设定/类目"
STYLE_ANCHOR_PATH = "03-文风/文风基准.md"

STRUCTURAL_KINDS = frozenset(
    {
        "chapter",
        "章节",
        "volume",
        "卷",
        "outline",
        "大纲",
        "细纲",
        "scene",
        "场景",
        "主线",
        "支线",
        "剧情",
        "foreshadow",
        "伏笔",
        "暗线",
        "悬念",
    }
)
EXCLUDED_SETTING_KINDS = STRUCTURAL_KINDS | {"legacy-file", "公共母本", "市场风向"}
CORE_SETTING_PATH_KINDS = {
    "01-设定/世界观圣经.md": "法则",
    "01-设定/力量体系.md": "境界",
    "01-设定/规则表.md": "制度",
}
CATEGORY_ALIASES = {
    "门派": "宗门",
    "帮派": "势力",
    "法器": "法宝",
    "兵器": "武器",
    "地域": "地点",
    "城邦": "城池",
}

WORKSPACE_BOUNDARIES = {
    "bidirectional": [
        "章节身份、全书顺序（含多卷与调序）、标题、正文、关键章标记、章尾钩文本与章节定稿状态（planned / draft / review / done）",
        "章节细纲（CLI 场景卡/章纲 <-> 工作台 beat_outline；后台新增或非场景卡细纲输出至 02-大纲/章纲/ch-NNNN.md）",
        "总纲（02-大纲/总纲.md <-> 工作台 outline 实体）",
        "立书档案（书魂四问与弧光、类型主副契约与毒点、写作模式 <-> book.json；文风基准 <-> 03-文风/文风基准.md）",
        "作品设定与资料卡（01-设定/人物卡、01-设定/类目/* 与核心设定文档 <-> /materials 实体，角色采访原件独立保留）",
        "伏笔与明暗灰线（06-台账/承诺台账.json <-> 工作台 伏笔 实体，里层真义入私有字段 secret_note）",
    ],
    "cli_file_only": [
        "book.json 中的 plight 四维处境历史、units 倒计时与复盘门禁、chapter.length/mood/end 硬检细节",
        "06-台账/知情台账.json、知识台账.json、状态事件.json 原件保留但不在看板投影为伏笔",
        "06-台账/承诺台账.json 中的暂定决策（内部流程项，不投影为读者向伏笔）",
    ],
    "studio_only": [
        "跨范围公共陈列卡挂载（commons_refs）、在线 AI 拆合工序候选与校准授权（Delegation/Calibration）",
    ],
}

_STUDIO_META_RE = re.compile(r"^\s*<!--\s*ncc-studio:\s*(\{[^\n]*?\})\s*-->\s*\n?")
_SECRET_SECTION_RE = re.compile(r"(?:^|\n)##\s*作者秘密\s*\n(.*)$", re.DOTALL)


def safe_path(value):
    p = PurePosixPath(value)
    require(
        value
        and not p.is_absolute()
        and ".." not in p.parts
        and "\\" not in value
        and not any(
            part in {".git", ".env", ".ncc-database.json", ".ncc-database-state.json"} for part in p.parts
        ),
        "workspace_path",
        "工作副本路径无效",
    )
    return p.as_posix()


def _safe_segment(value: str, fallback: str = "未命名") -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", (value or "").strip()).strip(" ._")
    if not cleaned or cleaned in {".", ".."}:
        return fallback
    if cleaned.endswith("-采访"):
        cleaned = f"{cleaned}_卡"
    return cleaned[:80]


def _is_setting_md_path(path: str) -> bool:
    return (
        isinstance(path, str)
        and path.startswith(SETTINGS_DIR + "/")
        and path.endswith(".md")
        and not path.endswith("-采访.md")
    )


def _has_nonempty_founding(founding: dict | None) -> bool:
    if not isinstance(founding, dict):
        return False
    return any(bool(v) for v in founding.values())


_KNOWN_CHAPTER_STATUSES = frozenset(
    {
        "",
        "done",
        "已定稿",
        "review",
        "reviewing",
        "checking",
        "revising",
        "待审",
        "planned",
        "pending",
        "规划中",
        "draft",
        "drafted",
        "drafting",
        "草稿",
    }
)


def _cli_chapter_status_from_studio(studio_status: str, text: str, old: dict) -> str:
    raw = (studio_status or "").strip()
    s = raw.lower()
    if raw and s not in _KNOWN_CHAPTER_STATUSES:
        return raw
    has_text = bool((text or "").strip())
    old_status = str(old.get("status") or "").strip()
    text_sha = digest((text or "").encode("utf-8"))[:16] if has_text else ""
    same_sha = old.get("sha", "") == text_sha
    if s in {"done", "已定稿"}:
        return "done"
    if s in {"review", "reviewing", "checking", "revising", "待审"}:
        if old_status in {"reviewing", "checking", "revising"} and same_sha:
            return old_status
        return "reviewing"
    if s in {"planned", "pending", "规划中"} and not has_text:
        if old_status in {"planned", "pending"} and same_sha:
            return old_status
        return "planned"
    if has_text:
        if old_status in {"drafted", "drafting"} and same_sha:
            return old_status
        return "drafted"
    if s in {"draft", "drafted", "drafting", "草稿"}:
        return "drafted"
    return old_status if old_status in {"planned", "pending"} else "planned"


def _studio_chapter_status_from_cli(cli_status: str) -> str:
    s = (cli_status or "").strip().lower()
    if s in {"done", "已定稿"}:
        return "done"
    if s in {"reviewing", "checking", "revising", "review", "待审"}:
        return "review"
    if s in {"planned", "pending", "规划中"}:
        return "planned"
    if s in {"drafted", "drafting", "draft", "草稿", ""}:
        return "draft"
    return str(cli_status or "draft")


def _parse_setting_markdown(raw_text: str, path: str) -> dict:
    text = (raw_text or "").lstrip("\ufeff")
    meta_id: str | None = None
    meta_kind: str | None = None
    m_meta = _STUDIO_META_RE.match(text)
    if m_meta:
        try:
            meta = json.loads(m_meta.group(1))
            if isinstance(meta, dict):
                if isinstance(meta.get("id"), str) and meta["id"].strip():
                    meta_id = meta["id"].strip()
                if isinstance(meta.get("kind"), str) and meta["kind"].strip():
                    meta_kind = meta["kind"].strip()
        except ValueError:
            pass
        rest = text[m_meta.end() :]
    else:
        rest = text

    secret_note = ""
    m_sec = _SECRET_SECTION_RE.search(rest)
    if m_sec:
        secret_note = m_sec.group(1).strip()
        rest = rest[: m_sec.start()]

    lines = rest.splitlines()
    idx = 0
    while idx < len(lines) and not lines[idx].strip():
        idx += 1
    stem = PurePosixPath(path).stem
    if idx < len(lines) and lines[idx].strip().startswith("# "):
        raw_heading = lines[idx].strip()[2:].strip()
        parts = PurePosixPath(path).parts
        if meta_id is None and len(parts) >= 4 and parts[0] == SETTINGS_DIR and parts[1] == "类目":
            cat = parts[2]
            if raw_heading.startswith(f"{cat}："):
                raw_heading = raw_heading[len(cat) + 1 :].strip() or stem
        name = (raw_heading or stem)[:512]
        body_text = "\n".join(lines[idx + 1 :]).strip()
    else:
        name = stem[:512]
        body_text = rest.strip()
    return {
        "meta_id": meta_id,
        "meta_kind": meta_kind,
        "name": name,
        "text": body_text,
        "secret_note": secret_note,
    }


def _render_setting_markdown(
    entity_id: str,
    kind: str,
    name: str,
    text: str,
    secret_note: str = "",
) -> bytes:
    meta = json.dumps({"id": entity_id, "kind": kind}, ensure_ascii=False, separators=(",", ":"))
    parts = [f"<!-- ncc-studio: {meta} -->", f"# {name}"]
    clean_body = (text or "").strip()
    if clean_body:
        parts.extend(["", clean_body])
    clean_secret = (secret_note or "").strip()
    if clean_secret:
        parts.extend(["", "## 作者秘密", "", clean_secret])
    return ("\n".join(parts) + "\n").encode("utf-8")


def _infer_setting_kind(path: str, meta_kind: str | None, defined_keys: set[str]) -> tuple[str, str | None]:
    if meta_kind and meta_kind in defined_keys and meta_kind not in EXCLUDED_SETTING_KINDS:
        return meta_kind, None
    if path in CORE_SETTING_PATH_KINDS:
        mapped_core = CORE_SETTING_PATH_KINDS[path]
        return (mapped_core if mapped_core in defined_keys else "source"), None
    if path.startswith(CHARACTERS_DIR + "/"):
        return ("人物" if "人物" in defined_keys else "character"), None
    if path.startswith(CATEGORIES_DIR + "/"):
        parts = PurePosixPath(path).parts
        if len(parts) >= 4:
            cat = parts[2]
            if cat in defined_keys and cat not in EXCLUDED_SETTING_KINDS:
                return cat, None
            aliased = CATEGORY_ALIASES.get(cat)
            if aliased and aliased in defined_keys:
                return aliased, None
            return "source", f"原设定类目：{cat}"
    return "source", None


def _extract_founding_from_files(legacy: dict, raw_files: dict[str, bytes], existing_founding: dict | None) -> dict:
    prev = existing_founding if isinstance(existing_founding, dict) else {}
    soul = legacy.get("soul") if isinstance(legacy.get("soul"), dict) else {}
    contract = legacy.get("contract") if isinstance(legacy.get("contract"), dict) else {}
    raw_arc = str(soul.get("arc") or "").strip()
    soul_arc = raw_arc if raw_arc in {"正向", "负向", "平弧"} else ""
    raw_status = str(soul.get("status") or "").strip()
    soul_status = raw_status if raw_status in {"暂定", "确定"} else ""
    raw_mode = str(legacy.get("mode") or "").strip()
    writing_mode = raw_mode if raw_mode in {"建筑师", "混合", "园丁"} else ""
    extras = [
        str(x).strip()[:120]
        for x in (contract.get("extras") if isinstance(contract.get("extras"), list) else [])
        if str(x).strip()
    ][:12]
    poisons = [
        str(x).strip()[:400]
        for x in (contract.get("poison") if isinstance(contract.get("poison"), list) else [])
        if str(x).strip()
    ][:30]
    if STYLE_ANCHOR_PATH in raw_files:
        try:
            style_anchor = raw_files[STYLE_ANCHOR_PATH].decode("utf-8-sig").strip()[:4000]
        except UnicodeError:
            style_anchor = str(prev.get("style_anchor") or "")[:4000]
    else:
        style_anchor = str(prev.get("style_anchor") or "")[:4000]
    return {
        "soul_question": str(soul.get("question") or "")[:1000],
        "soul_answer": str(soul.get("answer") or "")[:1000],
        "soul_injustice": str(soul.get("injustice") or "")[:1000],
        "soul_ending": str(soul.get("ending") or "")[:1000],
        "soul_arc": soul_arc,
        "soul_status": soul_status,
        "contract_main": str(contract.get("main") or "")[:500],
        "contract_extras": extras,
        "contract_audience": str(contract.get("audience") or "")[:500],
        "poison_lines": poisons,
        "writing_mode": writing_mode,
        "style_anchor": style_anchor,
    }


def _promise_code_from_note(data: dict) -> str | None:
    note = str((data or {}).get("note") or "").strip()
    m = re.match(r"^((?:P|FS)-\d{4,})\b", note)
    return m.group(1) if m else None


def _next_promise_id(items: list[dict], prefix: str = "FS") -> str:
    hi = 0
    for it in items:
        m = re.fullmatch(rf"{prefix}-(\d+)", str(it.get("id") or ""))
        if m:
            hi = max(hi, int(m.group(1)))
    return f"{prefix}-{hi + 1:04d}"


_VALID_CLI_STATUSES = frozenset({"开放", "推进中", "已兑现", "作废"})
_PROMISE_ID_TOKEN_RE = re.compile(r"\b((?:P|FS|O|M|D|S)-\d{4,})\b")


def _pos_ch(value) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if value >= 1 else None


def _clean_id(value) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


def _clean_id_list(value) -> list[str]:
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for item in value:
        cid = _clean_id(item)
        if cid and cid not in out:
            out.append(cid)
    return out


def _evidence_set(value) -> set[str]:
    if isinstance(value, str) and value.strip():
        return {value.strip()}
    if isinstance(value, list):
        return {str(v).strip() for v in value if isinstance(v, str) and str(v).strip()}
    return set()


def _parse_flag_int(argv: list[str], flag: str) -> int | None:
    for idx, tok in enumerate(argv):
        if tok == flag and idx + 1 < len(argv):
            try:
                val = int(argv[idx + 1])
                return val if val >= 1 else None
            except ValueError:
                return None
        if tok.startswith(flag + "="):
            try:
                val = int(tok.split("=", 1)[1])
                return val if val >= 1 else None
            except ValueError:
                return None
    return None


def _parse_oplog_promise_evidence(raw_files: dict[str, bytes]) -> dict[str, dict]:
    """Extract verifiable promise write-back/resolve/verify evidence from .ncc/操作日志.jsonl.

    Note: ``promise add --ch N`` is only a planning registration and is NOT treated as
    proof that prose planting occurred.
    """
    raw = raw_files.get(OPLOG_PATH)
    if not raw:
        return {}
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeError:
        return {}
    out: dict[str, dict] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        argv = row.get("argv") if isinstance(row, dict) else None
        if not isinstance(argv, list) or len(argv) < 3 or argv[0] != "promise":
            continue
        action = argv[1]
        if action not in {"touch", "resolve", "verify"}:
            continue
        # argv shape: ["promise", action, book_dir, pid, ...]
        pid = None
        for tok in argv[2:]:
            if isinstance(tok, str) and _PROMISE_ID_TOKEN_RE.fullmatch(tok.strip()):
                pid = tok.strip()
                break
        if not pid:
            continue
        rec = out.setdefault(
            pid,
            {
                "touched_chs": set(),
                "resolved_chs": set(),
                "verified_plant_chs": set(),
                "verified_resolved_chs": set(),
                "verified_planned": False,
            },
        )
        ch = _parse_flag_int(argv, "--ch")
        plant_ch = _parse_flag_int(argv, "--plant-ch")
        resolved_ch = _parse_flag_int(argv, "--resolved-ch")
        if action == "touch":
            if ch is not None:
                rec["touched_chs"].add(ch)
            if plant_ch is not None:
                rec["verified_plant_chs"].add(plant_ch)
        elif action == "resolve":
            if ch is not None:
                rec["resolved_chs"].add(ch)
            if plant_ch is not None:
                rec["verified_plant_chs"].add(plant_ch)
        elif action == "verify":
            if plant_ch is not None:
                rec["verified_plant_chs"].add(plant_ch)
            if resolved_ch is not None:
                rec["verified_resolved_chs"].add(resolved_ch)
            if "--state" in argv:
                s_idx = argv.index("--state")
                if s_idx + 1 < len(argv) and argv[s_idx + 1] == "planned":
                    rec["verified_planned"] = True
    return out


def _derive_file_written_seqs(raw_files: dict[str, bytes]) -> set[int]:
    written: set[int] = set()
    if "book.json" not in raw_files:
        return written
    try:
        book = json.loads(raw_files["book.json"].decode("utf-8-sig"))
    except (ValueError, UnicodeError):
        return written
    for ch in book.get("chapters") or []:
        seq = _pos_ch(ch.get("seq"))
        if seq is None:
            continue
        cpath = str(ch.get("file") or "").strip() or f"{PROSE_DIR}/第{seq:04d}章.md"
        if cpath in raw_files:
            try:
                if raw_files[cpath].decode("utf-8-sig").strip():
                    written.add(seq)
            except UnicodeError:
                written.add(seq)
    return written


def _cli_status_from_studio(
    studio_status: str,
    existing_status: str = "",
    *,
    has_progress: bool = False,
    planted_in_future: bool = False,
) -> str:
    """Strict top-down Studio -> CLI status mapping. Never silently emits legacy '悬置'."""
    s = (studio_status or "").strip()
    valid_existing = existing_status if existing_status in _VALID_CLI_STATUSES else ""
    if s in _RESOLVED_STATUSES:
        return "已兑现"
    if s in _DROPPED_STATUSES:
        return "作废"
    if s in _UNPLANTED_STATUSES or planted_in_future:
        return "开放"
    if s in _ACTIVE_STATUSES or has_progress:
        return "推进中"
    if s in _PLANTED_EXPLICIT_STATUSES:
        return "推进中" if has_progress else "开放"
    return valid_existing or "开放"


def _studio_status_from_cli(
    cli_status: str,
    has_progress: bool = False,
    *,
    plan_state: str = "",
    has_planted_evidence: bool | None = None,
) -> str:
    """Strict top-down CLI -> Studio status mapping preserving planned/unknown/planted semantics."""
    s = (cli_status or "").strip()
    ps = (plan_state or "").strip()
    if s == "已兑现":
        return "已兑现"
    if s == "作废":
        return "已作废"
    if ps == "unknown":
        return "待核"
    if s in _LEGACY_SUSPENDED_STATUSES or s in _UNKNOWN_STATUSES or s == "":
        if has_progress:
            return "推进中"
        if ps == "planned":
            return "待埋设"
        if has_planted_evidence is True or ps == "planted":
            return "已埋设"
        return "待核"
    if ps == "planned":
        return "待埋设"
    if s == "推进中" or has_progress:
        return "推进中"
    if s == "开放":
        if has_planted_evidence is False and ps != "planted":
            return "待埋设"
        return "已埋设"
    return "待核"


def project_settings_to_files(
    files: dict[str, bytes],
    settings_entities: list[dict],
    scope_config: dict | None,
    actions: set[str] | frozenset[str],
) -> None:
    active_setting_ids = {s["id"] for s in settings_entities}
    saved_legacy_settings = (scope_config or {}).get("legacy_settings") or {}
    for mapped_path, mapped_eid in saved_legacy_settings.items():
        if mapped_eid not in active_setting_ids and _is_setting_md_path(mapped_path):
            files.pop(mapped_path, None)

    used_setting_paths: set[str] = set()
    sorted_settings = sorted(
        settings_entities,
        key=lambda s: (int((s.get("data") or {}).get("position", 0) or 0), s.get("name") or "", s["id"]),
    )
    for s in sorted_settings:
        sdata = s.get("data") or {}
        preferred_setting = sdata.get("legacy_path")
        chosen_setting: str | None = None
        if (
            isinstance(preferred_setting, str)
            and _is_setting_md_path(preferred_setting)
            and preferred_setting not in used_setting_paths
        ):
            chosen_setting = safe_path(preferred_setting)
        if not chosen_setting:
            safe_name = _safe_segment(s.get("name") or "", "设定")
            if s["kind"] in {"人物", "character"}:
                base_p = f"{CHARACTERS_DIR}/{safe_name}.md"
                chosen_setting = (
                    base_p
                    if base_p not in used_setting_paths
                    else f"{CHARACTERS_DIR}/{safe_name}-{s['id'][:6]}.md"
                )
            else:
                safe_kind = _safe_segment(s["kind"], "其他")
                base_p = f"{CATEGORIES_DIR}/{safe_kind}/{safe_name}.md"
                chosen_setting = (
                    base_p
                    if base_p not in used_setting_paths
                    else f"{CATEGORIES_DIR}/{safe_kind}/{safe_name}-{s['id'][:6]}.md"
                )
        used_setting_paths.add(chosen_setting)
        s_secret = str(sdata.get("secret_note") or "").strip() if "secret" in actions else ""
        s_text = (s.get("text") or "").strip()
        keep_existing = False
        if chosen_setting in files:
            try:
                parsed_cur = _parse_setting_markdown(files[chosen_setting].decode("utf-8"), chosen_setting)
                if (
                    parsed_cur["name"] == s["name"]
                    and parsed_cur["text"] == s_text
                    and parsed_cur["secret_note"] == s_secret
                    and (parsed_cur["meta_id"] in {None, s["id"]})
                    and (parsed_cur["meta_kind"] in {None, s["kind"]})
                ):
                    keep_existing = True
            except UnicodeError:
                keep_existing = False
        if not keep_existing:
            files[chosen_setting] = _render_setting_markdown(
                s["id"], s["kind"], s["name"], s_text, s_secret
            )


def apply_founding_to_state(state: dict, files: dict[str, bytes], founding: dict) -> None:
    soul = dict(state.get("soul") or {})
    soul["question"] = founding.get("soul_question", soul.get("question", ""))
    soul["answer"] = founding.get("soul_answer", soul.get("answer", ""))
    soul["injustice"] = founding.get("soul_injustice", soul.get("injustice", ""))
    soul["ending"] = founding.get("soul_ending", soul.get("ending", ""))
    if founding.get("soul_arc"):
        soul["arc"] = founding["soul_arc"]
    else:
        soul.setdefault("arc", "")
    if founding.get("soul_status"):
        soul["status"] = founding["soul_status"]
    else:
        soul.setdefault("status", "未填")
    soul.setdefault("deadline", "")
    state["soul"] = soul

    contract = dict(state.get("contract") or {})
    contract["main"] = founding.get("contract_main", contract.get("main", ""))
    contract["extras"] = list(founding.get("contract_extras") or [])
    contract["audience"] = founding.get("contract_audience", contract.get("audience", ""))
    contract["poison"] = list(founding.get("poison_lines") or [])
    contract.setdefault("signing", {})
    state["contract"] = contract

    if founding.get("writing_mode"):
        state["mode"] = founding["writing_mode"]

    style_anchor = str(founding.get("style_anchor") or "").strip()
    if style_anchor:
        existing_style = ""
        if STYLE_ANCHOR_PATH in files:
            try:
                existing_style = files[STYLE_ANCHOR_PATH].decode("utf-8").strip()
            except UnicodeError:
                existing_style = ""
        if existing_style != style_anchor:
            files[STYLE_ANCHOR_PATH] = (style_anchor + "\n").encode("utf-8")


def _append_warning(warnings: list[str], message: str) -> None:
    if message and message not in warnings:
        warnings.append(message)


def project_foreshadows_to_promises(
    files: dict[str, bytes],
    foreshadows: list[dict],
    scope_config: dict | None,
    max_seq: int,
    *,
    chapter_orders: dict[str, int] | None = None,
    written_chapter_ids: set[str] | None = None,
    max_written_chapter: int | None = None,
) -> None:
    p_doc = (
        json.loads(files[PROMISES_PATH].decode("utf-8"))
        if PROMISES_PATH in files
        else {"items": []}
    )
    p_items = list(p_doc.get("items") or [])
    by_pid = {str(it.get("id")): it for it in p_items if it.get("id")}
    by_studio_id = {str(it.get("studio_id")): it for it in p_items if it.get("studio_id")}
    mapped_promises = (scope_config or {}).get("legacy_promises") or {}
    inv_promises = {v: k for k, v in mapped_promises.items()}
    oplog_ev = _parse_oplog_promise_evidence(files)
    written_seqs_known = bool(
        (chapter_orders is not None and written_chapter_ids is not None)
        or "book.json" in files
    )
    written_seqs = (
        {chapter_orders[cid] for cid in written_chapter_ids if cid in chapter_orders}
        if chapter_orders is not None and written_chapter_ids is not None
        else _derive_file_written_seqs(files)
    )
    max_written = (
        max_written_chapter
        if isinstance(max_written_chapter, int) and not isinstance(max_written_chapter, bool)
        else (
            max(written_seqs)
            if written_seqs
            else (0 if written_seqs_known else (max_seq if isinstance(max_seq, int) else 0))
        )
    )

    for fs in sorted(foreshadows, key=lambda x: (int((x.get("data") or {}).get("position", 0)), x["id"])):
        fdata = fs.get("data") or {}
        pid = (
            inv_promises.get(fs["id"])
            or _promise_code_from_note(fdata)
            or (by_studio_id[fs["id"]]["id"] if fs["id"] in by_studio_id else None)
        )
        target = by_pid.get(pid) if pid else by_studio_id.get(fs["id"])
        line_type = fdata.get("line_type") or (
            "暗线" if fs["kind"] in {"暗线", "伏笔", "foreshadow"} else "明线"
        )
        raw_status = str(fdata.get("status") or "").strip()
        secret_truth = str(fdata.get("secret_note") or "").strip()
        clean_title = re.sub(r"^(?:P|FS)-\d{4,}\s*·\s*", "", fs["name"]).strip() or fs["name"]
        public_desc = (fs.get("text") or "").strip() or clean_title

        existing_status = str((target or {}).get("status") or "").strip()
        valid_existing = existing_status if existing_status in _VALID_CLI_STATUSES else ""
        existing_progress = [
            e for e in ((target or {}).get("progress") or []) if isinstance(e, dict)
        ]
        has_real_progress = any(_pos_ch(e.get("ch")) is not None for e in existing_progress)

        merged_for_resolve = dict(fdata)
        fdata_planted_ch = _pos_ch(fdata.get("planted_chapter"))
        fdata_expected_ch = _pos_ch(fdata.get("expected_chapter"))
        fdata_plan_state_pre = str(fdata.get("plan_state") or "").strip()
        if target:
            tgt_planted_id = _clean_id(target.get("planted_chapter_id"))
            if (
                not _clean_id(merged_for_resolve.get("planted_chapter_id"))
                and tgt_planted_id
                and fdata_planted_ch is not None
                and raw_status not in _UNPLANTED_STATUSES
                and fdata_plan_state_pre != "planned"
                and (chapter_orders is None or chapter_orders.get(tgt_planted_id) == fdata_planted_ch)
            ):
                merged_for_resolve["planted_chapter_id"] = tgt_planted_id
            tgt_expected_id = _clean_id(target.get("expected_chapter_id"))
            if (
                not _clean_id(merged_for_resolve.get("expected_chapter_id"))
                and tgt_expected_id
                and fdata_expected_ch is not None
                and (chapter_orders is None or chapter_orders.get(tgt_expected_id) == fdata_expected_ch)
            ):
                merged_for_resolve["expected_chapter_id"] = tgt_expected_id
            tgt_resolved_id = _clean_id(target.get("resolved_chapter_id"))
            if (
                not _clean_id(merged_for_resolve.get("resolved_chapter_id"))
                and tgt_resolved_id
                and raw_status in _RESOLVED_STATUSES
            ):
                merged_for_resolve["resolved_chapter_id"] = tgt_resolved_id
        resolved_info = resolve_foreshadow_chapters(
            merged_for_resolve,
            book_orders=chapter_orders,
            written_chapter_ids=written_chapter_ids,
        )
        planted_id = resolved_info["planted_chapter_id"]
        expected_id = resolved_info["expected_chapter_id"]
        resolved_id = resolved_info["resolved_chapter_id"]
        planted_ch = resolved_info["planted_chapter"]
        expected_ch = resolved_info["expected_chapter"]
        anchor_missing = resolved_info["chapter_anchor_missing"]
        planted_anchor_missing = resolved_info["planted_anchor_missing"]
        resolved_anchor_missing = resolved_info["resolved_anchor_missing"]

        ev_key = pid or (target["id"] if target else "")
        ev_op = oplog_ev.get(ev_key) or {}
        target_resolve_ev = _evidence_set((target or {}).get("resolve_evidence"))
        target_plant_ev = _evidence_set((target or {}).get("plant_evidence"))

        # Independent verifiable actual payoff chapter (NEVER falls back to expected_chapter, max_seq, or unverified prose scan)
        verified_resolved_ch: int | None = None
        if not resolved_anchor_missing:
            if resolved_info["resolved_chapter"] is not None and (
                written_chapter_ids is None or resolved_info["has_written_resolved_anchor"]
            ):
                verified_resolved_ch = resolved_info["resolved_chapter"]
            if verified_resolved_ch is None and ev_op.get("verified_resolved_chs"):
                cand = max(ev_op["verified_resolved_chs"])
                if not written_seqs_known or cand in written_seqs:
                    verified_resolved_ch = cand
            if verified_resolved_ch is None and ev_op.get("resolved_chs"):
                cand = max(ev_op["resolved_chs"])
                if not written_seqs_known or cand in written_seqs:
                    verified_resolved_ch = cand
            if (
                verified_resolved_ch is None
                and target
                and target_resolve_ev
                and not target.get("resolve_unverified")
                and not fdata.get("resolve_unverified")
                and _pos_ch(target.get("resolved_ch")) is not None
            ):
                cand = _pos_ch(target.get("resolved_ch"))
                if not written_seqs_known or cand in written_seqs:
                    verified_resolved_ch = cand

        existing_raw_resolved = _pos_ch((target or {}).get("resolved_ch")) or _pos_ch(
            (target or {}).get("raw_resolved_ch")
        )
        existing_dropped = _pos_ch((target or {}).get("dropped_ch"))
        fdata_plan_state = str(fdata.get("plan_state") or "").strip()

        has_conflict = bool(
            (existing_raw_resolved is not None and existing_dropped is not None)
            or (raw_status in _DROPPED_STATUSES and verified_resolved_ch is not None)
            or (raw_status in _UNPLANTED_STATUSES and (verified_resolved_ch is not None or resolved_id or fdata.get("payoff_chapters")))
            or (raw_status in _LEGACY_SUSPENDED_STATUSES and (existing_raw_resolved is not None or existing_dropped is not None))
        )

        planted_in_future = bool(
            planted_ch is not None and max_written is not None and planted_ch > max_written and not has_real_progress
        )
        planted_anchor_unwritten = bool(
            written_chapter_ids is not None
            and planted_id
            and not planted_anchor_missing
            and planted_id not in written_chapter_ids
            and not has_real_progress
        )

        warnings: list[str] = []
        if anchor_missing:
            _append_warning(warnings, "章节锚点遗失，已按未知待核隔离，请重新绑定章节")
        if has_conflict:
            _append_warning(warnings, "状态与章节字段存在冲突，已保留原值并按未知待核隔离")

        # Strict 6-level Studio -> CLI mapping
        resolve_unverified = False
        resolved_ch_out: int | None = None
        dropped_ch_out: int | None = existing_dropped
        raw_resolved_out: int | None = _pos_ch((target or {}).get("raw_resolved_ch"))

        if raw_status in _RESOLVED_STATUSES:
            new_status = "已兑现"
            dropped_ch_out = None
            if verified_resolved_ch is not None and not resolved_anchor_missing and not has_conflict:
                resolved_ch_out = verified_resolved_ch
                resolve_unverified = False
                new_plan_state = "unknown" if (anchor_missing or fdata_plan_state == "unknown") else "planted"
            else:
                resolved_ch_out = None
                if existing_raw_resolved is not None and raw_resolved_out is None:
                    raw_resolved_out = existing_raw_resolved
                resolve_unverified = True
                new_plan_state = "unknown"
                _append_warning(warnings, "已兑现状态缺少可验证的实际回收章，已禁止以计划章或旧数值兜底")
        elif raw_status in _DROPPED_STATUSES:
            new_status = "作废"
            resolved_ch_out = None
            resolve_unverified = bool(has_conflict and existing_raw_resolved is not None)
            if has_conflict or anchor_missing or fdata_plan_state == "unknown":
                new_plan_state = "unknown"
            elif fdata_plan_state in {"planned", "planted"}:
                new_plan_state = fdata_plan_state
            elif target and target.get("plan_state") in {"planned", "planted", "unknown"}:
                new_plan_state = target["plan_state"]
            else:
                new_plan_state = "planted" if (planted_ch is not None and not planted_in_future) else "planned"
        elif raw_status in _UNPLANTED_STATUSES or planted_in_future or planted_anchor_unwritten:
            new_status = "开放"
            resolved_ch_out = None
            new_plan_state = "unknown" if (anchor_missing or has_conflict or fdata_plan_state == "unknown") else "planned"
        elif raw_status in _ACTIVE_STATUSES or has_real_progress:
            new_status = "推进中"
            resolved_ch_out = None
            if anchor_missing or has_conflict or fdata_plan_state == "unknown":
                new_plan_state = "unknown"
            else:
                new_plan_state = "planted"
                if planted_ch is None:
                    _append_warning(warnings, "推进中伏笔缺少明确埋设章号")
        elif raw_status in _PLANTED_EXPLICIT_STATUSES:
            new_status = "推进中" if has_real_progress else "开放"
            resolved_ch_out = None
            if anchor_missing or has_conflict or fdata_plan_state == "unknown":
                new_plan_state = "unknown"
            elif planted_ch is not None or resolved_info["has_written_planted_anchor"] or target_plant_ev:
                new_plan_state = "planted"
            else:
                new_plan_state = "unknown"
                _append_warning(warnings, "已埋设伏笔缺少明确埋设章号或章节锚点，已标记待核")
        else:
            # Priority 6: reminder tags, empty, legacy 悬置, 待核, or unknown status
            new_status = valid_existing or "开放"
            resolved_ch_out = None
            if existing_raw_resolved is not None and raw_resolved_out is None:
                raw_resolved_out = existing_raw_resolved
            if (
                anchor_missing
                or has_conflict
                or fdata_plan_state == "unknown"
                or raw_status in _UNKNOWN_STATUSES
                or raw_status in _LEGACY_SUSPENDED_STATUSES
            ):
                new_plan_state = "unknown"
                if (
                    raw_status in _UNKNOWN_STATUSES | _LEGACY_SUSPENDED_STATUSES
                    and not anchor_missing
                    and not has_conflict
                ):
                    _append_warning(warnings, f"状态「{raw_status}」缺乏可靠事实证据，已保留原值待作者核定")
            elif (
                fdata_plan_state == "planted"
                or resolved_info["has_written_planted_anchor"]
                or has_real_progress
                or bool(ev_op.get("verified_plant_chs"))
                or bool(target_plant_ev)
            ):
                new_plan_state = "planted"
                if raw_status in _REMINDER_STATUSES or (raw_status and raw_status not in _VALID_CLI_STATUSES):
                    _append_warning(warnings, f"非常规工作台状态「{raw_status}」已保留原值并维持既有实证状态")
            elif fdata_plan_state == "planned":
                new_plan_state = "planned"
            else:
                new_plan_state = "unknown"
                _append_warning(
                    warnings,
                    f"工作台状态「{raw_status or '空'}」未知且缺埋设实证，已标记待核",
                )
            if existing_raw_resolved is not None and new_plan_state == "unknown":
                resolve_unverified = True

        # Determine created_ch without EVER fabricating 1
        existing_created = _pos_ch((target or {}).get("created_ch"))
        raw_created_out = _pos_ch((target or {}).get("raw_created_ch"))
        if planted_anchor_missing:
            if raw_created_out is None:
                raw_created_out = existing_created or _pos_ch(fdata.get("planted_chapter"))
            created_ch_out = existing_created  # preserve existing value or None; never synthesize 1
        elif planted_ch is not None:
            created_ch_out = planted_ch
            if new_plan_state == "unknown" and raw_created_out is None:
                raw_created_out = planted_ch
        elif new_plan_state == "unknown" and existing_created is not None:
            created_ch_out = existing_created
            if raw_created_out is None:
                raw_created_out = existing_created
        else:
            created_ch_out = None

        def _compute_window(existing_win):
            if expected_ch is None:
                return existing_win if isinstance(existing_win, list) and len(existing_win) >= 2 else None
            if isinstance(existing_win, list) and existing_win and _pos_ch(existing_win[0]) is not None:
                low = min(_pos_ch(existing_win[0]), expected_ch)
            elif created_ch_out is not None:
                low = min(created_ch_out, expected_ch)
            else:
                low = expected_ch
            return [low, expected_ch]

        if target is not None:
            if existing_status and existing_status not in _VALID_CLI_STATUSES and not target.get("raw_status"):
                target["raw_status"] = existing_status
            target["status"] = new_status
            target["plan_state"] = new_plan_state
            target["studio_id"] = fs["id"]
            if line_type in {"明线", "暗线", "灰线"}:
                target["line"] = line_type
            target["created_ch"] = created_ch_out
            win_val = _compute_window(target.get("window"))
            if win_val is not None:
                target["window"] = win_val
            if secret_truth:
                target["true_meaning"] = secret_truth
            target["resolved_ch"] = resolved_ch_out
            if dropped_ch_out is not None and new_status == "作废":
                target["dropped_ch"] = dropped_ch_out
            elif new_status == "已兑现":
                target.pop("dropped_ch", None)
            rec = target
        else:
            prefix = (
                "FS"
                if line_type in {"暗线", "灰线"} or fs["kind"] in {"伏笔", "暗线", "foreshadow"}
                else "P"
            )
            new_id = pid or _next_promise_id(p_items, prefix)
            rec = {
                "id": new_id,
                "studio_id": fs["id"],
                "type": "伏笔" if prefix == "FS" else "悬念",
                "line": line_type if line_type in {"明线", "暗线", "灰线"} else "暗线",
                "content": clean_title,
                "surface_cover": public_desc if public_desc != clean_title else "",
                "true_meaning": secret_truth,
                "strength": (
                    int(fdata["strength"])
                    if isinstance(fdata.get("strength"), int) and not isinstance(fdata.get("strength"), bool) and 1 <= fdata["strength"] <= 5
                    else 3
                ),
                "created_ch": created_ch_out,
                "window": _compute_window(None),
                "desire": None,
                "status": new_status,
                "plan_state": new_plan_state,
                "progress": [],
                "resolved_ch": resolved_ch_out,
            }
            if dropped_ch_out is not None and new_status == "作废":
                rec["dropped_ch"] = dropped_ch_out
            p_items.append(rec)
            by_pid[new_id] = rec

        # Sync anchor IDs and diagnostic metadata cleanly
        for k_id, v_id in (
            ("planted_chapter_id", planted_id),
            ("expected_chapter_id", expected_id),
            ("resolved_chapter_id", resolved_id),
        ):
            if v_id:
                rec[k_id] = v_id
            else:
                rec.pop(k_id, None)

        if resolve_unverified:
            rec["resolve_unverified"] = True
        else:
            rec.pop("resolve_unverified", None)

        if anchor_missing:
            rec["chapter_anchor_missing"] = True
        else:
            rec.pop("chapter_anchor_missing", None)

        if raw_created_out is not None and (new_plan_state == "unknown" or anchor_missing):
            rec["raw_created_ch"] = raw_created_out
        else:
            rec.pop("raw_created_ch", None)

        if raw_resolved_out is not None and (resolve_unverified or new_plan_state == "unknown"):
            rec["raw_resolved_ch"] = raw_resolved_out
        else:
            rec.pop("raw_resolved_ch", None)

        if raw_status and raw_status not in (
            _RESOLVED_STATUSES
            | _DROPPED_STATUSES
            | _UNPLANTED_STATUSES
            | _ACTIVE_STATUSES
            | _PLANTED_EXPLICIT_STATUSES
            | _UNKNOWN_STATUSES
        ):
            rec["raw_studio_status"] = raw_status
        else:
            rec.pop("raw_studio_status", None)

        if warnings:
            rec["sync_warnings"] = warnings
        else:
            rec.pop("sync_warnings", None)

    p_doc["items"] = p_items
    files[PROMISES_PATH] = (json.dumps(p_doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def collect_setting_operations(
    *,
    scope_id: str,
    changed_paths: set[str],
    deleted_paths: set[str],
    raw_files: dict[str, bytes],
    old_files: dict[str, bytes],
    existing_by_id: dict[str, dict],
    existing_settings_by_path: dict[str, dict],
    setting_mapping: dict[str, str],
    defined_keys: set[str],
) -> list[dict]:
    ops: list[dict] = []
    for path in sorted(changed_paths):
        if not _is_setting_md_path(path):
            continue
        if path in deleted_paths or path not in raw_files:
            old_meta_id = None
            if path in old_files:
                old_meta_id = _parse_setting_markdown(
                    old_files[path].decode("utf-8", errors="ignore"), path
                )["meta_id"]
            target_eid = (
                setting_mapping.pop(path, None)
                or old_meta_id
                or (existing_settings_by_path[path]["id"] if path in existing_settings_by_path else None)
            )
            if (
                target_eid
                and target_eid in existing_by_id
                and existing_by_id[target_eid]["kind"] not in EXCLUDED_SETTING_KINDS
                and not existing_by_id[target_eid].get("deleted")
            ):
                old_set = existing_by_id[target_eid]
                ops.append({"op": "retire", "entity_id": target_eid, "expected": old_set["version"]})
            continue
        try:
            raw_md = raw_files[path].decode("utf-8-sig")
        except UnicodeError:
            continue
        parsed = _parse_setting_markdown(raw_md, path)
        inferred_kind, note_hint = _infer_setting_kind(path, parsed["meta_kind"], defined_keys)
        sid_cand = parsed["meta_id"]
        if sid_cand and sid_cand in existing_by_id and existing_by_id[sid_cand]["kind"] in EXCLUDED_SETTING_KINDS:
            sid_cand = None
        seid = (
            sid_cand
            or setting_mapping.get(path)
            or (existing_settings_by_path[path]["id"] if path in existing_settings_by_path else None)
            or str(uuid5(NAMESPACE_URL, f"{scope_id}:setting:{path}"))
        )
        setting_mapping[path] = seid
        old_set = existing_by_id.get(seid)
        effective_kind = old_set["kind"] if old_set else inferred_kind
        sdata = dict(old_set["data"]) if old_set else {}
        sdata["legacy_path"] = path
        if note_hint and not sdata.get("note"):
            sdata["note"] = note_hint
        unset_keys: list[str] = []
        if parsed["secret_note"]:
            sdata["secret_note"] = parsed["secret_note"]
        elif "secret_note" in sdata:
            sdata.pop("secret_note", None)
            unset_keys.append("secret_note")
        if (
            old_set
            and not old_set.get("deleted")
            and old_set["name"] == parsed["name"]
            and old_set["text"] == parsed["text"]
            and old_set["data"] == sdata
            and not unset_keys
        ):
            continue
        s_op = {
            "op": "update" if old_set else "create",
            "entity_id": seid,
            "kind": effective_kind,
            "name": parsed["name"],
            "data": sdata,
            "text": parsed["text"],
        }
        if unset_keys and old_set:
            s_op["unset"] = unset_keys
        if old_set:
            s_op["expected"] = old_set["version"]
            s_op["reactivate"] = bool(old_set.get("deleted"))
        ops.append(s_op)
    return ops


def collect_promise_operations(
    *,
    scope_id: str,
    raw_files: dict[str, bytes],
    changed_paths: set[str],
    existing_by_id: dict[str, dict],
    promise_mapping: dict[str, str],
    chapter_orders: dict[str, int] | None = None,
    written_chapter_ids: set[str] | None = None,
    written_seqs: set[int] | None = None,
    seq_to_chapter_id: dict[int, str] | None = None,
) -> tuple[list[dict], int]:
    ops: list[dict] = []
    typed_foreshadows = 0
    if PROMISES_PATH in raw_files and (PROMISES_PATH in changed_paths or not promise_mapping):
        p_doc = json.loads(raw_files[PROMISES_PATH].decode("utf-8-sig"))
        oplog_ev = _parse_oplog_promise_evidence(raw_files)
        eff_written_seqs_known = bool(
            written_seqs is not None
            or (chapter_orders is not None and written_chapter_ids is not None)
            or "book.json" in raw_files
        )
        eff_written_seqs = (
            set(written_seqs)
            if written_seqs is not None
            else (
                {chapter_orders[cid] for cid in written_chapter_ids if cid in chapter_orders}
                if chapter_orders is not None and written_chapter_ids is not None
                else _derive_file_written_seqs(raw_files)
            )
        )
        max_written = (
            max(eff_written_seqs)
            if eff_written_seqs
            else (0 if eff_written_seqs_known else None)
        )

        for idx, p in enumerate(p_doc.get("items") or []):
            pid = str(p.get("id") or "").strip()
            if not pid or p.get("type") == "暂定决策":
                continue
            fid = (
                p.get("studio_id")
                or promise_mapping.get(pid)
                or str(uuid5(NAMESPACE_URL, scope_id + ":promise:" + pid))
            )
            promise_mapping[pid] = fid
            typed_foreshadows += 1
            old_fs = existing_by_id.get(fid)
            old_data = dict(old_fs["data"]) if old_fs else {}
            line = p.get("line") or (
                "灰线"
                if p.get("type") in {"期权", "母题"}
                else "暗线"
                if p.get("type") == "伏笔"
                else "明线"
            )

            cli_status = str(p.get("status") or "").strip()
            raw_plan_state = str(p.get("plan_state") or "").strip()
            created_ch = _pos_ch(p.get("created_ch"))
            resolved_ch = _pos_ch(p.get("resolved_ch"))
            dropped_ch = _pos_ch(p.get("dropped_ch"))
            window = p.get("window")
            expected_ch = (
                _pos_ch(window[1])
                if isinstance(window, list) and len(window) >= 2
                else None
            )
            progress = [e for e in (p.get("progress") or []) if isinstance(e, dict)]
            progress_chs = [_pos_ch(e.get("ch")) for e in progress if _pos_ch(e.get("ch")) is not None]
            has_real_progress = bool(progress_chs)

            # Respect explicit anchor edits/clears in CLI JSON: never resurrect a stale old_data anchor ID
            # when CLI updated or cleared the chapter number (e.g. via promise verify/reschedule/edit).
            cli_planted_id = _clean_id(p.get("planted_chapter_id"))
            old_planted_id = _clean_id(old_data.get("planted_chapter_id"))
            if cli_planted_id:
                planted_id = cli_planted_id
            elif old_planted_id and created_ch is not None and (
                chapter_orders is None or chapter_orders.get(old_planted_id) == created_ch
            ):
                planted_id = old_planted_id
            elif created_ch is not None and seq_to_chapter_id and (
                bool(p.get("plant_evidence")) or raw_plan_state == "planted"
            ):
                planted_id = seq_to_chapter_id.get(created_ch)
            else:
                planted_id = None

            cli_expected_id = _clean_id(p.get("expected_chapter_id"))
            old_expected_id = _clean_id(old_data.get("expected_chapter_id"))
            if cli_expected_id:
                expected_id = cli_expected_id
            elif old_expected_id and expected_ch is not None and (
                chapter_orders is None or chapter_orders.get(old_expected_id) == expected_ch
            ):
                expected_id = old_expected_id
            else:
                expected_id = None

            ev_op = oplog_ev.get(pid) or {}
            plant_ev = _evidence_set(p.get("plant_evidence"))
            resolve_ev = _evidence_set(p.get("resolve_evidence"))

            cli_resolved_id = _clean_id(p.get("resolved_chapter_id"))
            old_resolved_id = _clean_id(old_data.get("resolved_chapter_id"))
            cli_non_resolved_clean = bool(
                cli_status != "已兑现"
                and not p.get("chapter_anchor_missing")
                and not p.get("resolve_unverified")
            )
            cli_explicit_verify_resolved = bool(
                cli_status == "已兑现"
                and not p.get("chapter_anchor_missing")
                and not p.get("resolve_unverified")
                and resolved_ch is not None
                and ("author_verified" in resolve_ev or bool(ev_op.get("verified_resolved_chs")))
            )
            if cli_resolved_id:
                resolved_id = cli_resolved_id
            elif (
                not cli_non_resolved_clean
                and old_resolved_id
                and resolved_ch is not None
                and (chapter_orders is None or chapter_orders.get(old_resolved_id) == resolved_ch)
            ):
                resolved_id = old_resolved_id
            elif (
                cli_explicit_verify_resolved
                and seq_to_chapter_id
                and (not eff_written_seqs_known or resolved_ch in eff_written_seqs)
            ):
                resolved_id = seq_to_chapter_id.get(resolved_ch)
            else:
                resolved_id = None

            cli_explicit_verify_planted = bool(
                not p.get("chapter_anchor_missing")
                and ("author_verified" in plant_ev or bool(ev_op.get("verified_plant_chs")))
            )
            cli_explicit_verify_planned = bool(
                not p.get("chapter_anchor_missing")
                and (
                    (raw_plan_state == "planned" and cli_status in {"开放", "作废"})
                    or bool(ev_op.get("verified_planned"))
                )
            )
            raw_actual_ids = _clean_id_list(p.get("actual_chapters"))
            if raw_actual_ids:
                actual_ids = raw_actual_ids
            else:
                old_actual_ids = _clean_id_list(old_data.get("actual_chapters"))
                if cli_explicit_verify_planned:
                    actual_ids = []
                elif cli_explicit_verify_planted and chapter_orders is not None:
                    actual_ids = [cid for cid in old_actual_ids if cid in chapter_orders]
                else:
                    actual_ids = old_actual_ids
            raw_observed_ids = _clean_id_list(p.get("observed_chapters"))
            if raw_observed_ids:
                observed_ids = raw_observed_ids
            else:
                old_observed_ids = _clean_id_list(old_data.get("observed_chapters"))
                if (
                    (cli_explicit_verify_planted or cli_explicit_verify_planned or cli_explicit_verify_resolved)
                    and chapter_orders is not None
                ):
                    observed_ids = [cid for cid in old_observed_ids if cid in chapter_orders]
                else:
                    observed_ids = old_observed_ids
            raw_payoff_ids = _clean_id_list(p.get("payoff_chapters"))
            if raw_payoff_ids:
                payoff_ids = raw_payoff_ids
            else:
                old_payoff_ids = _clean_id_list(old_data.get("payoff_chapters"))
                if cli_non_resolved_clean:
                    payoff_ids = []
                elif cli_explicit_verify_resolved and resolved_id and chapter_orders is not None:
                    payoff_ids = [cid for cid in old_payoff_ids if cid in chapter_orders]
                else:
                    payoff_ids = old_payoff_ids

            merged_anchor_data = {
                **old_data,
                "planted_chapter": created_ch,
                "expected_chapter": expected_ch,
                "planted_chapter_id": planted_id,
                "expected_chapter_id": expected_id,
                "resolved_chapter_id": resolved_id,
                "actual_chapters": actual_ids,
                "observed_chapters": observed_ids,
                "payoff_chapters": payoff_ids,
                "chapter_anchor_missing": bool(p.get("chapter_anchor_missing")),
            }
            resolved_info = resolve_foreshadow_chapters(
                merged_anchor_data,
                book_orders=chapter_orders,
                written_chapter_ids=written_chapter_ids,
            )
            anchor_missing = resolved_info["chapter_anchor_missing"]
            planted_anchor_missing = resolved_info["planted_anchor_missing"]
            resolved_anchor_missing = resolved_info["resolved_anchor_missing"]
            effective_planted_ch = (
                resolved_info["planted_chapter"]
                if not planted_anchor_missing
                else created_ch
            )
            effective_expected_ch = (
                resolved_info["expected_chapter"]
                if not resolved_info["expected_anchor_missing"]
                else expected_ch
            )

            has_conflict = bool(
                (cli_status in (_LEGACY_SUSPENDED_STATUSES | _UNKNOWN_STATUSES) and (resolved_ch is not None or dropped_ch is not None))
                or (resolved_ch is not None and dropped_ch is not None)
                or (cli_status == "作废" and resolved_ch is not None)
                or (cli_status == "已兑现" and dropped_ch is not None)
                or (raw_plan_state == "planned" and (resolved_ch is not None or cli_status == "已兑现"))
                or (cli_status in {"开放", "推进中"} and (resolved_ch is not None or dropped_ch is not None))
            )

            # Independent planting evidence (created_ch <= max_written ALONE and free-text review scans are NEVER sufficient)
            has_verified_planted = bool(
                has_real_progress
                or resolved_info["has_written_planted_anchor"]
                or bool(ev_op.get("touched_chs"))
                or bool(ev_op.get("verified_plant_chs"))
                or bool(plant_ev)
                or (
                    old_fs is not None
                    and not old_fs.get("deleted")
                    and old_data.get("plan_state") == "planted"
                    and not anchor_missing
                    and not has_conflict
                    and raw_plan_state not in {"planned", "unknown"}
                )
            )

            # Independent resolution evidence: ONLY the exact evidence-matched written chapter authorizes resolution!
            # Never prefer a stale/synthesized resolved_ch over oplog or an unwritten payoff anchor.
            has_verified_resolved = False
            verified_resolve_ch: int | None = None
            if cli_status == "已兑现" and not resolved_anchor_missing and not has_conflict and not p.get("resolve_unverified"):
                if resolved_info["resolved_chapter"] is not None and (
                    written_chapter_ids is None or resolved_info["has_written_resolved_anchor"]
                ):
                    has_verified_resolved = True
                    verified_resolve_ch = resolved_info["resolved_chapter"]
                elif ev_op.get("verified_resolved_chs"):
                    cand = max(ev_op["verified_resolved_chs"])
                    if not eff_written_seqs_known or cand in eff_written_seqs:
                        has_verified_resolved = True
                        verified_resolve_ch = cand
                elif ev_op.get("resolved_chs"):
                    cand = max(ev_op["resolved_chs"])
                    if not eff_written_seqs_known or cand in eff_written_seqs:
                        has_verified_resolved = True
                        verified_resolve_ch = cand
                elif resolve_ev and resolved_ch is not None:
                    if not eff_written_seqs_known or resolved_ch in eff_written_seqs:
                        has_verified_resolved = True
                        verified_resolve_ch = resolved_ch
                elif (
                    old_fs is not None
                    and not old_fs.get("deleted")
                    and old_data.get("resolve_unverified") is not True
                    and resolved_info["has_written_resolved_anchor"]
                    and resolved_info["resolved_chapter"] is not None
                ):
                    has_verified_resolved = True
                    verified_resolve_ch = resolved_info["resolved_chapter"]

            planted_in_future = bool(
                effective_planted_ch is not None
                and max_written is not None
                and effective_planted_ch > max_written
                and not has_real_progress
            )
            planted_anchor_unwritten = bool(
                written_chapter_ids is not None
                and planted_id
                and not planted_anchor_missing
                and planted_id not in written_chapter_ids
                and not has_real_progress
            )

            # Classify Studio status & plan_state strictly per CLI -> Studio contract
            resolve_unverified_flag = False
            if has_conflict or anchor_missing:
                plan_state_out = "unknown"
                studio_status = "待核"
                resolve_unverified_flag = bool(
                    p.get("resolve_unverified")
                    or cli_status == "已兑现"
                    or resolved_ch is not None
                    or resolved_anchor_missing
                )
            elif cli_status == "已兑现":
                studio_status = "已兑现"
                if has_verified_resolved:
                    plan_state_out = "planted"
                    resolve_unverified_flag = False
                else:
                    plan_state_out = "unknown"
                    resolve_unverified_flag = True
            elif cli_status == "作废":
                studio_status = "已作废"
                if raw_plan_state in {"planned", "planted", "unknown"}:
                    plan_state_out = raw_plan_state
                else:
                    plan_state_out = "planted" if has_verified_planted else "planned"
            elif raw_plan_state == "unknown":
                studio_status = "待核"
                plan_state_out = "unknown"
                resolve_unverified_flag = bool(p.get("resolve_unverified"))
            elif cli_status in (_LEGACY_SUSPENDED_STATUSES | _UNKNOWN_STATUSES) or cli_status == "":
                if has_real_progress:
                    studio_status = "推进中"
                    plan_state_out = "planted"
                elif has_verified_planted and not planted_in_future and not planted_anchor_unwritten:
                    studio_status = "已埋设"
                    plan_state_out = "planted"
                elif raw_plan_state == "planned" or planted_in_future or planted_anchor_unwritten or ev_op.get("verified_planned"):
                    studio_status = "待埋设"
                    plan_state_out = "planned"
                else:
                    studio_status = "待核"
                    plan_state_out = "unknown"
            elif raw_plan_state == "planned":
                studio_status = "待埋设"
                plan_state_out = "planned"
            elif cli_status == "推进中" or has_real_progress:
                studio_status = "推进中"
                plan_state_out = "planted"
            elif cli_status == "开放":
                if (raw_plan_state == "planted" or has_verified_planted) and not planted_in_future and not planted_anchor_unwritten:
                    studio_status = "已埋设"
                    plan_state_out = "planted"
                else:
                    studio_status = "待埋设"
                    plan_state_out = "planned"
            else:
                studio_status = "待核"
                plan_state_out = "unknown"

            cover = str(p.get("surface_cover") or "").strip()
            content = str(p.get("content") or "").strip()
            comp = str(p.get("compensation") or "").strip()
            truth = str(p.get("true_meaning") or "").strip()
            fname = f"{pid} · {(cover or content)[:60]}" if (cover or content) else pid
            ftext = cover or content
            if studio_status in _DROPPED_STATUSES and comp:
                ftext = f"{ftext}\n补偿交代：{comp}".strip()

            fdata = {
                **old_data,
                "position": idx,
                "status": studio_status,
                "plan_state": plan_state_out,
                "line_type": line,
                "note": pid,
            }
            unset_keys: list[str] = []

            def _set_or_unset(key: str, val):
                if val is not None:
                    fdata[key] = val
                elif key in fdata:
                    fdata.pop(key, None)
                    unset_keys.append(key)

            _set_or_unset("planted_chapter", effective_planted_ch)
            _set_or_unset("expected_chapter", effective_expected_ch)
            _set_or_unset("planted_chapter_id", planted_id)
            _set_or_unset("expected_chapter_id", expected_id)

            # Bind resolved_chapter_id & payoff_chapters ONLY when verified (or preserve existing dangling anchor)
            if has_verified_resolved:
                resolved_cid_out = resolved_id
                if not resolved_cid_out and verified_resolve_ch is not None and seq_to_chapter_id:
                    resolved_cid_out = seq_to_chapter_id.get(verified_resolve_ch)
                _set_or_unset("resolved_chapter_id", resolved_cid_out)
                active_payoffs = [
                    cid for cid in payoff_ids if chapter_orders is None or cid in chapter_orders
                ]
                if resolved_cid_out and (chapter_orders is None or resolved_cid_out in chapter_orders):
                    if resolved_cid_out not in active_payoffs:
                        active_payoffs.append(resolved_cid_out)
                if active_payoffs:
                    fdata["payoff_chapters"] = active_payoffs
            else:
                # Preserve existing resolved_chapter_id if anchor is missing (so missing-anchor detection persists)
                _set_or_unset("resolved_chapter_id", resolved_id if resolved_anchor_missing else None)
                if "payoff_chapters" in fdata:
                    fdata.pop("payoff_chapters", None)
                    unset_keys.append("payoff_chapters")

            # Filter actual_chapters / observed_chapters to active chapters so reference validation never fails
            if "actual_chapters" in fdata:
                if plan_state_out == "planned" and cli_explicit_verify_planned:
                    fdata.pop("actual_chapters", None)
                    unset_keys.append("actual_chapters")
                elif chapter_orders is not None:
                    active_actual = [cid for cid in actual_ids if cid in chapter_orders]
                    if active_actual:
                        fdata["actual_chapters"] = active_actual
                    else:
                        fdata.pop("actual_chapters", None)
                        unset_keys.append("actual_chapters")

            if "observed_chapters" in fdata and chapter_orders is not None:
                active_observed = [cid for cid in observed_ids if cid in chapter_orders]
                if active_observed:
                    fdata["observed_chapters"] = active_observed
                else:
                    fdata.pop("observed_chapters", None)
                    unset_keys.append("observed_chapters")

            _set_or_unset("resolve_unverified", True if resolve_unverified_flag else None)
            _set_or_unset("chapter_anchor_missing", True if anchor_missing else None)

            if isinstance(p.get("strength"), int) and not isinstance(p.get("strength"), bool) and 0 <= p["strength"] <= 5:
                fdata["strength"] = p["strength"]
            if truth:
                fdata["secret_note"] = truth

            if (
                old_fs
                and not old_fs.get("deleted")
                and old_fs["name"] == fname
                and old_fs["text"] == ftext
                and old_fs["data"] == fdata
                and not unset_keys
            ):
                continue
            fs_op = {
                "op": "update" if old_fs else "create",
                "entity_id": fid,
                "kind": old_fs["kind"] if old_fs else "伏笔",
                "name": fname,
                "data": fdata,
                "text": ftext,
            }
            if unset_keys and old_fs:
                fs_op["unset"] = sorted(set(unset_keys))
            if old_fs:
                fs_op["expected"] = old_fs["version"]
                fs_op["reactivate"] = bool(old_fs.get("deleted"))
            ops.append(fs_op)
    else:
        typed_foreshadows = len(promise_mapping)
    return ops, typed_foreshadows
