"""Stage-scoped whitelist serialization, pre-send byte gate, frozen input provenance, and job access redaction.

Implements Slice 1b (Topic 2): real model outbound byte isolation, immutable frozen_inputs vs mutable progress,
pinned-revision selection merge verification, legacy unverified job handling, and cross-scope revocation
redaction of derived job artifacts.
"""

from __future__ import annotations

import copy
import json
import re
from typing import Any

from ncc_data.domain.studio_catalog import (
    _DROPPED_STATUSES,
    _RESOLVED_STATUSES,
    is_foreshadow_visible_at_cutoff,
    resolve_foreshadow_chapters,
)
from ncc_shared.capabilities import (
    COMPILED_CAPABILITY_HASH,
    flatten_market_playbook,
    project_playbook_for_role,
)
from ncc_shared.capabilities import (
    STAGE_ROLE_MAP as COMPILED_STAGE_ROLE_MAP,
)
from ncc_shared.capabilities import (
    WRITER_GUARD_WORDS as COMPILED_WRITER_GUARD_WORDS,
)
from ncc_shared.errors import DomainError, require
from ncc_shared.serialization import digest

# Synchronized with workflow/registry/rules.json review_words (values + memory_extra)
WRITER_GUARD_WORDS: tuple[str, ...] = COMPILED_WRITER_GUARD_WORDS

ISOLATION_CAPABILITY_VERSION = 2
STAGE_ROLE_MAP: dict[str, str] = dict(COMPILED_STAGE_ROLE_MAP)
CAPABILITY_HASH: str = digest(
    {
        "isolation_version": ISOLATION_CAPABILITY_VERSION,
        "compiled_capability_hash": COMPILED_CAPABILITY_HASH,
        "writer_guard_words": list(WRITER_GUARD_WORDS),
        "stage_role_map": STAGE_ROLE_MAP,
    }
)

_SECRET_SECTION_RE = re.compile(r"(?:^|\n)[ \t]*##\s*作者秘密[^\n]*(?:\n.*)?$", re.DOTALL)
_SECRET_HEADING_RE = re.compile(r"(?:^|\n|\\n|\")[ \t]*##\s*作者秘密(?:\s|\\n|\"|$)")
_NAME_SECRET_SUFFIX_RE = re.compile(
    r"(?:\s*[（(【\[][^（）()【】\[\]]*(?:作者秘密|秘密|剧透|真相|底牌|隐藏)[^（）()【】\[\]]*[）)\]】]|\s*//[^\n]*$)"
)
_SCORE_TOKEN_RE = re.compile(
    r"(?:(?:P[1-5])\s*[:：=]?\s*\d+(?:\.\d+)?\s*(?:分|[/／]\s*(?:5|100))?|\d+(?:\.\d+)?\s*(?:分|[/／]\s*(?:5|100))|score\s*[:=]\s*\d+(?:\.\d+)?|chat:[A-Za-z0-9_.:/-]+|fixture:[A-Za-z0-9_.:/-]+)",
    re.IGNORECASE,
)

CHAPTER_KINDS = frozenset({"chapter", "章节"})
SCENE_KINDS = frozenset({"scene", "场景"})
OUTLINE_KINDS = frozenset({"outline", "大纲", "细纲", "主线"})
FORESHADOW_KINDS = frozenset({"foreshadow", "伏笔", "暗线", "悬念"})
WRITER_FORBIDDEN_KINDS = OUTLINE_KINDS | {"暗线"}
NON_CHAPTER_OUTLINER_KINDS = OUTLINE_KINDS | {"volume", "卷", "支线", "剧情"}

WRITER_PUBLIC_CURRENT_DATA_KEYS = frozenset(
    {
        "pov",
        "target_words",
        "plotline",
        "position",
        "status",
        "key_chapter",
        "parent_id",
        "line_type",
        "planted_chapter",
        "expected_chapter",
    }
)

RESTRICTED_PROSE_STAGES = frozenset({"write", "revise", "reader"})
PROSE_JUDGE_STAGES = frozenset({"judge", "judge_continuity", "judge_second", "judge_revision"})


def is_chapter_target(kind: str | None) -> bool:
    return (kind or "").strip() in CHAPTER_KINDS


def role_projection_for_target(kind: str | None, *, stage: str = "write") -> str:
    """Resolve effective role projection for a target entity kind and stage."""
    clean_kind = (kind or "").strip()
    if stage == "plan":
        return "outliner"
    if stage == "judge_plan":
        return "story-editor"
    if stage == "reader":
        return "reader"
    if clean_kind in CHAPTER_KINDS or clean_kind in SCENE_KINDS:
        return "writer" if stage in {"write", "revise"} else "continuity"
    if clean_kind in NON_CHAPTER_OUTLINER_KINDS:
        return "outliner"
    return "worldbuilder"


def strip_inline_secret_sections(text: str | None) -> tuple[str, bool]:
    """Remove `## 作者秘密` section and everything following it in restricted views."""
    raw = text or ""
    if not raw:
        return "", False
    cleaned, count = _SECRET_SECTION_RE.subn("", raw)
    if count:
        return cleaned.rstrip(), True
    return raw, False


def stamp_isolated_evaluation(
    evaluation: dict,
    *,
    capability_hash: str = CAPABILITY_HASH,
    sources_digest: str | None = None,
) -> dict:
    """Stamp an evaluation produced under sanitized visible sources."""
    out = copy.deepcopy(evaluation) if isinstance(evaluation, dict) else {}
    out["isolation_capability_hash"] = capability_hash
    if sources_digest is not None:
        out["visible_sources_sha256"] = sources_digest
    return out


def is_isolated_evaluation_verified(
    evaluation: Any,
    *,
    capability_hash: str = CAPABILITY_HASH,
    expected_sources_digest: str | None = None,
) -> bool:
    """Return True iff `evaluation` carries the current isolation stamp (and matches visible sources when present)."""
    if not isinstance(evaluation, dict):
        return False
    if evaluation.get("isolation_capability_hash") != capability_hash:
        return False
    if expected_sources_digest is not None and evaluation.get("visible_sources_sha256") is not None:
        if evaluation.get("visible_sources_sha256") != expected_sources_digest:
            return False
    return True


def inline_secret_section_start(text: str | None) -> int | None:
    """Return the first index where an inline `## 作者秘密` heading starts, or None."""
    raw = text or ""
    if not raw:
        return None
    match = _SECRET_SECTION_RE.search(raw)
    if match is None:
        return None
    start = match.start()
    if start < len(raw) and raw[start] == "\n":
        start += 1
    return start


def check_selection_not_in_secret_zone(
    text: str,
    selection_start: int,
    selection_end: int,
) -> None:
    """Reject any selection that enters or crosses an inline `## 作者秘密` protected block."""
    secret_start = inline_secret_section_start(text)
    if secret_start is not None and selection_end > secret_start:
        raise DomainError(
            "selection_in_secret_section",
            "选段进入或跨越作者秘密正文区块，已安全拦截；请仅选择公开正文区域",
            409,
        )


def verify_candidate_selection_slice(
    original_text: str,
    candidate_text: str,
    *,
    selection_start: int,
    selection_end: int,
) -> str:
    """Verify an existing candidate preserves untouched public prefix/suffix and never crosses secret zones."""
    check_selection_not_in_secret_zone(original_text, selection_start, selection_end)
    prefix = original_text[:selection_start]
    suffix = original_text[selection_end:]
    suffix_len = len(suffix)
    require(
        isinstance(candidate_text, str)
        and len(candidate_text) >= selection_start + suffix_len
        and candidate_text.startswith(prefix)
        and (suffix_len == 0 or candidate_text.endswith(suffix)),
        "selection_baseline_corrupted",
        "旧候选选段边界与固定修订前后文不一致，已终止选段修订",
        409,
    )
    cand_end = len(candidate_text) - suffix_len
    check_selection_not_in_secret_zone(candidate_text, selection_start, cand_end)
    return candidate_text[selection_start:cand_end]


def strip_name_secret_suffix(name: str | None) -> tuple[str, bool]:
    """Remove private parenthetical/comment suffixes from entity names in restricted views."""
    raw = (name or "").strip()
    if not raw:
        return "", False
    cleaned = _NAME_SECRET_SUFFIX_RE.sub("", raw).strip()
    return (cleaned or raw), cleaned != raw


def book_order_digest(ordered_chapters: list[dict]) -> str:
    """Deterministic fingerprint of canonical book chapter ordering."""
    return digest(
        [
            {"id": c.get("id"), "book_order": c.get("book_order"), "revision": c.get("revision")}
            for c in (ordered_chapters or [])
        ]
    )


def verify_selection_baseline(
    original_text: str,
    *,
    expected_content_hash: str,
    selection_start: int,
    selection_end: int,
    expected_selection_sha256: str,
) -> str:
    """Verify immutable pinned revision prose & selection hashes before slicing or merging."""
    require(
        digest(original_text) == expected_content_hash,
        "selection_baseline_corrupted",
        "固定目标修订原文哈希不匹配，已终止选段读取或拼接",
        409,
    )
    require(
        isinstance(selection_start, int)
        and isinstance(selection_end, int)
        and 0 <= selection_start < selection_end <= len(original_text),
        "selection_baseline_corrupted",
        "选段起止偏移超出固定目标修订边界，已终止拼接",
        409,
    )
    segment = original_text[selection_start:selection_end]
    require(
        digest(segment) == expected_selection_sha256,
        "selection_baseline_corrupted",
        "选段内容哈希与冻结基线不一致，已终止拼接",
        409,
    )
    return segment


def merge_selection_text(
    original_text: str,
    new_slice: str,
    *,
    expected_content_hash: str,
    selection_start: int,
    selection_end: int,
    expected_selection_sha256: str,
) -> str:
    """Verify pinned target baseline and losslessly splice `new_slice` between prefix and suffix."""
    verify_selection_baseline(
        original_text,
        expected_content_hash=expected_content_hash,
        selection_start=selection_start,
        selection_end=selection_end,
        expected_selection_sha256=expected_selection_sha256,
    )
    return original_text[:selection_start] + new_slice + original_text[selection_end:]


def sanitize_properties_for_stage(spec_properties: dict | None, *, stage: str) -> dict:
    """Strip secret property descriptors & secret defaults (mirrors view_spec); narrow for write/revise."""
    out: dict[str, dict] = {}
    for key, rule in (spec_properties or {}).items():
        if not isinstance(rule, dict):
            continue
        if rule.get("secret"):
            continue
        cleaned = copy.deepcopy(rule)
        cleaned.pop("secret", None)
        if stage in RESTRICTED_PROSE_STAGES:
            # Expose only safe public descriptor keys needed for structured output
            narrowed = {
                k: v
                for k, v in cleaned.items()
                if k in {"type", "label", "enum", "minimum", "maximum", "max_length"}
            }
            out[key] = narrowed
        else:
            out[key] = cleaned
    return out


def sanitize_current_data_for_stage(
    current_data: dict | None,
    spec_properties: dict | None,
    *,
    stage: str,
    target_kind: str | None = None,
) -> dict:
    """Whitelist public current_data for restricted prose stages and strip secret properties."""
    props = spec_properties or {}
    raw = current_data if isinstance(current_data, dict) else {}
    cleaned: dict[str, Any] = {}
    for key, val in raw.items():
        if props.get(key, {}).get("secret"):
            continue
        if key == "secret_note":
            continue
        if stage in RESTRICTED_PROSE_STAGES and is_chapter_target(target_kind):
            if key not in WRITER_PUBLIC_CURRENT_DATA_KEYS:
                continue
        if isinstance(val, str) and stage in RESTRICTED_PROSE_STAGES:
            val, _ = strip_inline_secret_sections(val)
        cleaned[key] = copy.deepcopy(val)
    return cleaned


def sanitize_producer_guidance_for_stage(
    raw_guidance: dict | None,
    *,
    stage: str,
    scope_config: dict | None = None,
) -> dict | None:
    """Stage-scoped whitelist projection for producer_guidance, playbooks, cards, and founding."""
    if not isinstance(raw_guidance, dict):
        raw_guidance = {}
    founding = (
        (scope_config.get("founding") or scope_config.get("studio_founding"))
        if isinstance(scope_config, dict)
        else None
    )
    founding = founding if isinstance(founding, dict) else {}
    raw_pb = raw_guidance.get("playbook")
    pb_id = (
        str(raw_pb.get("id") or "").strip()
        if isinstance(raw_pb, dict)
        else ""
    )
    if not pb_id and isinstance(scope_config, dict):
        mkt_cfg = scope_config.get("studio_market")
        if isinstance(mkt_cfg, dict):
            pb_id = str(mkt_cfg.get("playbook_id") or "").strip()

    if stage in {"plan", "judge_plan"}:
        out = copy.deepcopy(raw_guidance)
        if founding:
            out["founding"] = copy.deepcopy(founding)
        if pb_id:
            role_pb = project_playbook_for_role(pb_id, STAGE_ROLE_MAP.get(stage, "outliner"))
            if role_pb:
                out["playbook"] = {**flatten_market_playbook(role_pb), **role_pb}
        return out or None

    if stage in {"write", "revise"}:
        guidance_text, _ = strip_inline_secret_sections(str(raw_guidance.get("guidance") or ""))
        beat_outline, _ = strip_inline_secret_sections(str(raw_guidance.get("beat_outline") or ""))
        safe_cards = []
        for card in raw_guidance.get("cards") or []:
            if not isinstance(card, dict):
                continue
            # Writer/editor ONLY receives writer_safe fields (`structure`, `ai_prompt_hint`), NEVER `pitfalls`!
            safe_cards.append(
                {
                    "id": card.get("id"),
                    "name": card.get("name"),
                    "category": card.get("category"),
                    "structure": copy.deepcopy(card.get("structure") or []),
                    "ai_prompt_hint": str(card.get("ai_prompt_hint") or ""),
                }
            )
        safe_playbook = None
        playbook = raw_guidance.get("playbook")
        if isinstance(playbook, dict):
            # Never feed poison_list, midgame_trap, planner_only, or reviewer_only to write/revise
            projected_w = project_playbook_for_role(str(playbook.get("id") or ""), "writer")
            safe_playbook = projected_w or {
                "id": playbook.get("id"),
                "name": playbook.get("name"),
                "target_words_band": copy.deepcopy(playbook.get("target_words_band")),
            }
        market_cfg = raw_guidance.get("market_config")
        safe_market = None
        if isinstance(market_cfg, dict):
            # Strip poison_notes completely
            direction, _ = strip_inline_secret_sections(str(market_cfg.get("direction_note") or ""))
            safe_market = {
                "target_min_words": market_cfg.get("target_min_words"),
                "target_max_words": market_cfg.get("target_max_words"),
                "direction_note": direction,
            }
        out: dict[str, Any] = {}
        if guidance_text:
            out["guidance"] = guidance_text
        if beat_outline:
            out["beat_outline"] = beat_outline
        if safe_cards:
            out["cards"] = safe_cards
        if safe_playbook:
            out["playbook"] = safe_playbook
        if safe_market and any(v is not None and v != "" for v in safe_market.values()):
            out["market_config"] = safe_market
        style_anchor = str(founding.get("style_anchor") or "").strip()
        if style_anchor:
            style_clean, _ = strip_inline_secret_sections(style_anchor)
            out["style_anchor"] = style_clean
        return out or None

    if stage in PROSE_JUDGE_STAGES:
        if pb_id:
            role_pb = project_playbook_for_role(pb_id, STAGE_ROLE_MAP.get(stage, "pulse"))
            if role_pb:
                return {"playbook": role_pb}
        return None

    # reader gets ZERO production materials
    if stage == "reader":
        return None
    return None


def _strip_review_terms(text: str) -> str:
    cleaned = _SCORE_TOKEN_RE.sub("", text or "")
    for word in WRITER_GUARD_WORDS:
        cleaned = re.sub(re.escape(word), "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ：:;；,，。")
    return cleaned


def sanitize_revision_directives(
    suggestions: list | None,
    observations: list | None = None,
) -> list[dict[str, str]]:
    """Convert raw judge suggestions/observations into sanitized revise directives.

    Keeps ONLY concrete quote + action; strips dimension scores, thresholds, evaluator identity,
    WRITER_GUARD_WORDS, and inline secret headings.
    """
    directives: list[dict[str, str]] = []
    for obs in observations or []:
        if not isinstance(obs, dict):
            continue
        raw_quote, _ = strip_inline_secret_sections(str(obs.get("quote") or ""))
        quote = raw_quote.strip()
        raw_reason, _ = strip_inline_secret_sections(str(obs.get("reason") or ""))
        action = _strip_review_terms(raw_reason)
        if quote or action:
            directives.append({"quote": quote, "action": action or "按上下文与角色逻辑定向修正此段"})
    for sug in suggestions or []:
        if not isinstance(sug, str):
            continue
        raw_sug, _ = strip_inline_secret_sections(sug)
        action = _strip_review_terms(raw_sug)
        if action:
            directives.append({"quote": "", "action": action})
    return directives


def collect_isolation_canaries(
    *,
    foreshadow_entities: list[dict],
    book_orders: dict[str, int],
    written_chapter_ids: set[str],
    cutoff_order: int | None,
    target_entity_id: str | None = None,
    target_plan_text: str = "",
    scope_config: dict | None = None,
    playbook: dict | None = None,
    future_outline_texts: list[str] | None = None,
) -> dict[str, list[str]]:
    """Collect forbidden unrevealed truths, poison list entries, soul lines, and future outline markers."""
    unrevealed_truths: list[str] = []
    allowed_reveal_ids: set[str] = set()
    plan_text = target_plan_text or ""

    for fs in foreshadow_entities or []:
        if fs.get("deleted"):
            continue
        data = fs.get("data") or {}
        secret_note = str(data.get("secret_note") or "").strip()
        if len(secret_note) < 2:
            continue
        status = str(data.get("status") or "").strip()
        resolved = resolve_foreshadow_chapters(
            data, book_orders=book_orders, written_chapter_ids=written_chapter_ids
        )
        # Dropped or anchor-missing or unverified-resolve NEVER release secret_note
        if (
            status in _DROPPED_STATUSES
            or resolved["chapter_anchor_missing"]
            or bool(data.get("resolve_unverified"))
            or str(data.get("plan_state") or "").strip() in {"planned", "unknown"}
        ):
            unrevealed_truths.append(secret_note)
            continue

        # Check explicit reveal authorization at target chapter cutoff_order:
        # 1) Verified resolved at or before cutoff_order
        # 2) Payoff chapter explicitly includes target_entity_id
        # 3) Explicit reveal in target chapter (expected_chapter == cutoff_order or payoff_chapters contains target_entity_id)
        #    AND plan/objective explicitly names this foreshadow code/name for payoff
        resolved_ch = resolved["resolved_chapter"]
        payoff_ids = data.get("payoff_chapters") if isinstance(data.get("payoff_chapters"), list) else []
        code_note = str(data.get("note") or "").strip()
        fs_name = str(fs.get("name") or "").strip()
        explicitly_scheduled_here = bool(
            (target_entity_id and target_entity_id in payoff_ids)
            or (
                cutoff_order is not None
                and resolved["expected_chapter"] == cutoff_order
                and (
                    (code_note and code_note in plan_text)
                    or (fs_name and fs_name in plan_text)
                    or (fs.get("id") and str(fs["id"]) in plan_text)
                )
            )
            or (
                target_entity_id
                and str(data.get("resolved_chapter_id") or "").strip() == target_entity_id
            )
        )
        already_revealed = bool(
            cutoff_order is not None
            and status in _RESOLVED_STATUSES
            and resolved_ch is not None
            and resolved_ch <= cutoff_order
            and resolved["has_written_resolved_anchor"]
        )
        if already_revealed or explicitly_scheduled_here:
            allowed_reveal_ids.add(str(fs.get("id") or ""))
        else:
            unrevealed_truths.append(secret_note)

    poison_lines: list[str] = []
    soul_lines: list[str] = []
    if isinstance(scope_config, dict):
        founding = scope_config.get("founding") or scope_config.get("studio_founding")
        if isinstance(founding, dict):
            for item in founding.get("poison_lines") or []:
                s = str(item or "").strip()
                if len(s) >= 2:
                    poison_lines.append(s)
            for key in ("soul_question", "soul_answer", "soul_injustice", "soul_ending"):
                s = str(founding.get(key) or "").strip()
                if len(s) >= 4:
                    soul_lines.append(s)
        market = scope_config.get("studio_market")
        if isinstance(market, dict):
            for item in market.get("poison_notes") or []:
                s = str(item or "").strip()
                if len(s) >= 2:
                    poison_lines.append(s)
    if isinstance(playbook, dict):
        for item in playbook.get("poison_list") or []:
            s = str(item or "").strip()
            if len(s) >= 2:
                poison_lines.append(s)
        trap = str(playbook.get("midgame_trap") or "").strip()
        if len(trap) >= 4:
            poison_lines.append(trap)

    future_markers = [
        str(t).strip()
        for t in (future_outline_texts or [])
        if isinstance(t, str) and len(t.strip()) >= 4
    ]
    if isinstance(scope_config, dict) and cutoff_order is not None:
        plight_cfg = scope_config.get("studio_plight")
        if isinstance(plight_cfg, dict):
            candidates_pl = [plight_cfg.get("current"), *(plight_cfg.get("history") or [])]
            for snap in candidates_pl:
                if not isinstance(snap, dict):
                    continue
                s_cid = str(snap.get("since_chapter_id") or "").strip()
                s_ch = (
                    book_orders.get(s_cid)
                    if (s_cid and s_cid in book_orders)
                    else snap.get("since_ch")
                )
                if isinstance(s_ch, int) and not isinstance(s_ch, bool) and s_ch > cutoff_order:
                    for fk in ("overhead", "peers", "shortfall", "leverage"):
                        s = str(snap.get(fk) or "").strip()
                        if len(s) >= 4:
                            future_markers.append(s)
        for u in scope_config.get("studio_units") or []:
            if not isinstance(u, dict):
                continue
            u_cid = str(u.get("start_chapter_id") or "").strip()
            u_start = (
                book_orders.get(u_cid)
                if (u_cid and u_cid in book_orders)
                else u.get("start")
            )
            if isinstance(u_start, int) and not isinstance(u_start, bool) and u_start > cutoff_order:
                for fk in ("countdown", "milestone", "title"):
                    s = str(u.get(fk) or "").strip()
                    if len(s) >= 4:
                        future_markers.append(s)

    return {
        "unrevealed_truths": list(dict.fromkeys(unrevealed_truths)),
        "poison_lines": list(dict.fromkeys(poison_lines)),
        "soul_lines": list(dict.fromkeys(soul_lines)),
        "future_markers": list(dict.fromkeys(future_markers)),
        "allowed_reveal_ids": sorted(allowed_reveal_ids),
    }


def _iter_string_values(value: Any, out: list[str]) -> None:
    """Recursively collect all decoded string keys/values so JSON escaping cannot hide markers."""
    if isinstance(value, str):
        out.append(value.replace("\r\n", "\n"))
    elif isinstance(value, dict):
        for k, v in value.items():
            if isinstance(k, str):
                out.append(k.replace("\r\n", "\n"))
            _iter_string_values(v, out)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _iter_string_values(item, out)


def _contains_marker(needle: str, payload_text: str, decoded_strings: list[str]) -> bool:
    if not needle:
        return False
    if needle in payload_text:
        return True
    escaped = json.dumps(needle, ensure_ascii=False)[1:-1]
    if escaped and escaped in payload_text:
        return True
    norm = needle.replace("\r\n", "\n")
    return any(norm in s for s in decoded_strings)


def verify_outbound_bytes(
    stage: str,
    packet: dict,
    *,
    canaries: dict[str, list[str]] | None = None,
    enforce_guard_words: bool = True,
) -> dict:
    """Fail-closed pre-send byte gate run immediately before provider.call().

    Checks BOTH JSON-serialized bytes (including JSON-escaped quotes/newlines) AND decoded string values.
    Never echoes forbidden secret strings in DomainError detail.
    """
    payload_text = json.dumps(packet, ensure_ascii=False)
    decoded_strings: list[str] = []
    _iter_string_values(packet, decoded_strings)
    canaries = canaries or {}

    if stage in RESTRICTED_PROSE_STAGES:
        if _SECRET_HEADING_RE.search(payload_text) or any(
            _SECRET_HEADING_RE.search(s) for s in decoded_strings
        ):
            raise DomainError(
                "outbound_isolation_blocked",
                "发送前字节闸门拦截：检测到未剥离的私密正文区块，已阻断模型调用",
                409,
            )
        for truth in canaries.get("unrevealed_truths") or []:
            if len(truth) >= 2 and _contains_marker(truth, payload_text, decoded_strings):
                raise DomainError(
                    "outbound_isolation_blocked",
                    "发送前字节闸门拦截：检测到未揭晓伏笔真相，已阻断模型调用",
                    409,
                )
        for poison in canaries.get("poison_lines") or []:
            if len(poison) >= 2 and _contains_marker(poison, payload_text, decoded_strings):
                raise DomainError(
                    "outbound_isolation_blocked",
                    "发送前字节闸门拦截：检测到受限毒点清单内容，已阻断模型调用",
                    409,
                )
        for soul in canaries.get("soul_lines") or []:
            if len(soul) >= 4 and _contains_marker(soul, payload_text, decoded_strings):
                raise DomainError(
                    "outbound_isolation_blocked",
                    "发送前字节闸门拦截：检测到书魂原文泄露，已阻断模型调用",
                    409,
                )
        if enforce_guard_words:
            for word in WRITER_GUARD_WORDS:
                if _contains_marker(word, payload_text, decoded_strings):
                    raise DomainError(
                        "outbound_isolation_blocked",
                        "发送前字节闸门拦截：检测到审稿判据词或评分阈值，已阻断模型调用",
                        409,
                    )
        for marker in canaries.get("future_markers") or []:
            if len(marker) >= 4 and _contains_marker(marker, payload_text, decoded_strings):
                raise DomainError(
                    "outbound_isolation_blocked",
                    "发送前字节闸门拦截：检测到未来章节或大纲剧透，已阻断模型调用",
                    409,
                )
    elif stage in PROSE_JUDGE_STAGES:
        if _SECRET_HEADING_RE.search(payload_text) or any(
            _SECRET_HEADING_RE.search(s) for s in decoded_strings
        ):
            raise DomainError(
                "outbound_isolation_blocked",
                "发送前字节闸门拦截：审稿请求包含未剥离的私密正文区块，已阻断模型调用",
                409,
            )
        for marker in canaries.get("future_markers") or []:
            if len(marker) >= 4 and _contains_marker(marker, payload_text, decoded_strings):
                raise DomainError(
                    "outbound_isolation_blocked",
                    "发送前字节闸门拦截：审稿请求包含未来大纲或未写章节内容，已阻断模型调用",
                    409,
                )

    return {
        "stage": stage,
        "checked_bytes": len(payload_text.encode("utf-8")),
        "blocked": False,
        "allowed_reveal_ids": list(canaries.get("allowed_reveal_ids") or []),
    }


def filter_source_entity_for_stage(
    obj: dict,
    *,
    stage: str,
    target_kind: str | None,
    cutoff_order: int | None,
    book_orders: dict[str, int],
    written_chapter_ids: set[str],
    spec_properties: dict | None = None,
) -> dict | None:
    """Apply stage-specific entity/field/inline-secret redaction to a source entity.

    Returns None if the entity must be excluded for this stage.
    """
    if obj.get("deleted"):
        return None
    kind = str(obj.get("kind") or "").strip()
    is_restricted = stage in RESTRICTED_PROSE_STAGES
    is_prose_judge = stage in PROSE_JUDGE_STAGES
    chapter_scoped = is_chapter_target(target_kind)

    if is_restricted or is_prose_judge:
        if obj.get("secret"):
            return None
        if chapter_scoped and kind in WRITER_FORBIDDEN_KINDS:
            return None
        if chapter_scoped and cutoff_order is not None:
            if kind in CHAPTER_KINDS:
                ord_no = book_orders.get(obj.get("id") or "")
                if ord_no is None or ord_no > cutoff_order:
                    return None
            elif kind in SCENE_KINDS:
                ch_id = (obj.get("data") or {}).get("chapter_id")
                if ch_id:
                    ord_no = book_orders.get(ch_id)
                    if ord_no is None or ord_no > cutoff_order:
                        return None
            elif kind in FORESHADOW_KINDS:
                if not is_foreshadow_visible_at_cutoff(
                    obj.get("data") or {},
                    cutoff_order,
                    book_orders=book_orders,
                    written_chapter_ids=written_chapter_ids,
                    role="writer",
                ):
                    return None

    name = str(obj.get("name") or "")
    text = str(obj.get("text") or "")
    if is_restricted or is_prose_judge:
        name, _ = strip_name_secret_suffix(name)
        text, _ = strip_inline_secret_sections(text)

    props = spec_properties or {}
    raw_data = obj.get("data") if isinstance(obj.get("data"), dict) else {}
    safe_data: dict[str, Any] = {}
    for k, v in raw_data.items():
        if (is_restricted or is_prose_judge) and (props.get(k, {}).get("secret") or k == "secret_note"):
            continue
        if (is_restricted or is_prose_judge) and isinstance(v, str):
            v, _ = strip_inline_secret_sections(v)
        safe_data[k] = copy.deepcopy(v)

    return {
        "id": obj.get("id"),
        "revision": obj.get("revision"),
        "version": obj.get("version"),
        "content_hash": obj.get("content_hash"),
        "kind": kind,
        "name": name,
        "data": safe_data,
        "text": text[:16000],
    }


def redact_derived_job_result(result: dict, *, clipped_source_ids: list[str]) -> dict:
    """Redact all model-derived artifacts when any cross-scope reference has been revoked.

    Must run EVEN IF the viewer holds `secret` permission on the target scope!
    """
    out = copy.deepcopy(result) if isinstance(result, dict) else {}
    out["derived_redacted"] = True
    if clipped_source_ids:
        out["clipped_source_ids"] = sorted(set([*(out.get("clipped_source_ids") or []), *clipped_source_ids]))

    for key in (
        "plan",
        "draft",
        "revision_before",
        "revision_prior_evaluation",
        "plan_evaluation",
        "mechanical_precheck",
        "pending_continuity",
        "summary",
    ):
        if key in out:
            out[key] = {"redacted": True, "reason": "source_revoked"} if isinstance(out[key], dict) else "[已因跨范围来源撤权脱敏]"

    if isinstance(out.get("candidates"), list):
        redacted_cands = []
        for cand in out["candidates"]:
            if not isinstance(cand, dict):
                continue
            redacted_cands.append(
                {
                    "artifact": cand.get("artifact", "draft"),
                    "hash": cand.get("hash"),
                    "scheme": cand.get("scheme"),
                    "assessment_id": cand.get("assessment_id"),
                    "continuity_assessment_id": cand.get("continuity_assessment_id"),
                    "text": "",
                    "data": {},
                    "claims": [],
                    "redacted": True,
                    "reason": "source_revoked",
                }
            )
        out["candidates"] = redacted_cands

    if isinstance(out.get("error"), dict):
        out["error"] = {
            "code": out["error"].get("code") or "source_revoked",
            "detail": "跨范围引用权限已撤销，衍生内容与错误细节已脱敏",
        }
    return out


def redact_assessment_report(
    report: dict | None,
    *,
    reason: str,
    clipped_source_ids: list[str] | None = None,
) -> dict:
    """Strip quotes, summaries, suggestions, observations, scores, verdicts, and dimension evidence from derived/unverified assessments."""
    raw = report if isinstance(report, dict) else {}
    out: dict[str, Any] = {
        "redacted": True,
        "reason": reason,
        "derived_redacted": reason == "source_revoked",
        "legacy_unverified": reason in {"legacy_unverified", "untraceable_legacy_report"},
        "requires_secret": bool(raw.get("requires_secret", False)),
    }
    if clipped_source_ids:
        out["clipped_source_ids"] = sorted(set(clipped_source_ids))
    return out


def minimal_legacy_unverified_job(row) -> dict:
    """Safe minimal metadata projection for pre-upgrade jobs whose provenance cannot be fully verified."""
    progress = row.progress if isinstance(row.progress, dict) else {}
    stage = progress.get("stage")
    return {
        "id": row.id,
        "kind": row.kind,
        "state": row.state,
        "stage": stage,
        "progress": {"stage": stage} if stage is not None else {},
        "payload": {},
        "result": {"legacy_unverified": True},
        "error": None,
        "legacy_unverified": True,
        "attempts": row.attempts,
        "cancel_requested": row.cancel_requested,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }
