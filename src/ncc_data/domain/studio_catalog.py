"""Stateless studio catalog: codex groups, commons cards, market playbooks, pipeline presets.

No database, no network, and no copyrighted text. Cards are original working notes
derived from NCC's own narrative method.
"""

import copy
import re

from ncc_shared.capabilities import (
    CAPABILITIES,
    project_commons_card_for_role,
    project_playbook_for_role,
    studio_compat_commons_cards,
    studio_compat_playbooks,
)
from ncc_shared.errors import require

# Exact Unicode Script=Han ranges matching ECMAScript /\p{Script=Han}/gu (including U+3007 〇 and U+3005 々).
_HAN_RE = re.compile(
    "["
    "\u2e80-\u2e99\u2e9b-\u2ef3\u2f00-\u2fd5\u3005\u3007\u3021-\u3029\u3038-\u303b"
    "\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufa6d\ufa70-\ufad9"
    "\U00016fe2-\U00016fe3\U00016ff0-\U00016ff6"
    "\U00020000-\U0002a6df\U0002a700-\U0002b81d\U0002b820-\U0002cead"
    "\U0002ceb0-\U0002ebe0\U0002ebf0-\U0002ee5d\U0002f800-\U0002fa1d"
    "\U00030000-\U0003134a\U00031350-\U00033479"
    "]"
)


def count_han_chars(text: str | None) -> int:
    """Count CJK Ideographs (汉字), matching CLI han_words and frontend countHanChars."""
    if not text:
        return 0
    return len(_HAN_RE.findall(text))


def _pos_int(data: dict | None, default: int = 0) -> int:
    value = (data or {}).get("position", default)
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return value


def ordered_book_chapters(volumes: list[dict], chapters: list[dict]) -> list[dict]:
    """Order chapters across the whole book and attach 1-based `book_order`.

    Loose chapters (no valid volume `parent_id`) appear before volume-grouped chapters,
    matching VolumeRail. Volumes sort by `(position, id)`, chapters within each container
    sort by `(position, id)`. Flat legacy books without volumes and with positive positions
    preserve explicit gaps (e.g. a single chapter at position=4 stays chapter 4).
    """
    sorted_vols = sorted(
        volumes or [],
        key=lambda v: (_pos_int(v.get("data") if "data" in v else v), str(v.get("id") or "")),
    )
    vol_rank = {str(v["id"]): idx for idx, v in enumerate(sorted_vols) if v.get("id")}

    def sort_key(ch: dict):
        data = ch.get("data") if isinstance(ch.get("data"), dict) else ch
        parent_id = str(data.get("parent_id") or "")
        group = vol_rank.get(parent_id, -1)
        pos = _pos_int(data, 0)
        return (group, pos, str(ch.get("id") or ""))

    ordered = [dict(ch) for ch in sorted(chapters or [], key=sort_key)]
    has_volumes = bool(vol_rank) or any(
        bool((c.get("data") if isinstance(c.get("data"), dict) else c).get("parent_id"))
        for c in ordered
    )
    raw_positions = [
        _pos_int(c.get("data") if isinstance(c.get("data"), dict) else c, 0) for c in ordered
    ]
    legacy_one_based = not has_volumes and bool(raw_positions) and min(raw_positions) >= 1
    for idx, ch in enumerate(ordered):
        raw_pos = raw_positions[idx]
        ch["book_order"] = max(idx + 1, raw_pos) if legacy_one_based else idx + 1
    return ordered

COMMONS_CATEGORIES = tuple(copy.deepcopy(item) for item in CAPABILITIES["commons_categories"])

CODEX_GROUPS = tuple(copy.deepcopy(item) for item in CAPABILITIES["codex_groups"])

PIPELINE_PRESETS = tuple(copy.deepcopy(item) for item in CAPABILITIES["pipeline_presets"])

_PLAYBOOK_FIELDS = (
    "id",
    "name",
    "core_hook",
    "pacing_3_10_30",
    "hook_mix",
    "midgame_trap",
    "poison_list",
    "target_words_band",
)

PUBLIC_COMMONS_CARDS = studio_compat_commons_cards()

MARKET_PLAYBOOKS = studio_compat_playbooks()


def catalog_payload():
    return {
        "codex_groups": [copy.deepcopy(item) for item in CODEX_GROUPS],
        "commons_categories": [copy.deepcopy(item) for item in COMMONS_CATEGORIES],
        "commons_cards": [copy.deepcopy(item) for item in PUBLIC_COMMONS_CARDS],
        "market_playbooks": [copy.deepcopy(item) for item in MARKET_PLAYBOOKS],
        "pipeline_presets": [copy.deepcopy(item) for item in PIPELINE_PRESETS],
        "narrative_craft_index": copy.deepcopy(CAPABILITIES.get("narrative_craft_index") or {}),
    }


def commons_card(card_id, *, role: str | None = None):
    if role is not None:
        return project_commons_card_for_role(card_id, role)
    return next((copy.deepcopy(item) for item in PUBLIC_COMMONS_CARDS if item["id"] == card_id), None)


def market_playbook(playbook_id, *, role: str | None = None):
    if role is not None:
        return project_playbook_for_role(playbook_id, role)
    return next((copy.deepcopy(item) for item in MARKET_PLAYBOOKS if item["id"] == playbook_id), None)


def producer_guidance(payload, scope_config=None):
    """Public card and playbook text for the model. Tokens and secrets are not read here."""
    cards = []
    for card_id in payload.get("builtin_commons_ids") or []:
        card = commons_card(card_id)
        require(card is not None, "commons_card", f"未知的内置公共陈列卡：{card_id}")
        cards.append(card)
    market = {}
    if isinstance(scope_config, dict):
        raw = scope_config.get("studio_market") or {}
        market = raw if isinstance(raw, dict) else {}
    playbook_id = (payload.get("market_playbook_id") or market.get("playbook_id") or "").strip()
    playbook = None
    if playbook_id:
        playbook = market_playbook(playbook_id)
        require(playbook is not None, "market_playbook", f"未知的赛道母本：{playbook_id}")
    return {
        "guidance": payload.get("guidance") or "",
        "beat_outline": payload.get("beat_outline") or "",
        "cards": cards,
        "playbook": playbook,
        "market_config": market,
    }


_RESOLVED_STATUSES = {"resolved", "已兑现", "兑现", "已回收", "完全兑现"}
_DROPPED_STATUSES = {"dropped", "abandoned", "作废", "已作废", "放弃"}
_UNPLANTED_STATUSES = {"planned", "待埋设", "未埋设"}
_UNKNOWN_STATUSES = {"unknown", "待核", "待核定", "未知"}
_REMINDER_STATUSES = {"due_soon", "临期预警", "overdue", "超期未回收"}
_ACTIVE_STATUSES = {"active", "推进中"}
_PLANTED_EXPLICIT_STATUSES = {"已埋设"}
_LEGACY_SUSPENDED_STATUSES = {"悬置"}
_PLANTED_STATUSES = _ACTIVE_STATUSES | _PLANTED_EXPLICIT_STATUSES | _REMINDER_STATUSES


def _pos_ch_int(value) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if value >= 1 else None


def _clean_anchor_id(value) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


def _clean_anchor_list(value) -> list[str]:
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for item in value:
        cid = _clean_anchor_id(item)
        if cid and cid not in out:
            out.append(cid)
    return out


def resolve_foreshadow_chapters(
    data: dict | None,
    *,
    book_orders: dict[str, int] | None = None,
    written_chapter_ids: set[str] | None = None,
) -> dict:
    """Resolve dynamic chapter orders and anchor health for a foreshadow data payload.

    Never falls back to chapter 1 or ``max_seq`` when an anchored chapter ID is missing.
    """
    data = data or {}
    planted_id = _clean_anchor_id(data.get("planted_chapter_id"))
    expected_id = _clean_anchor_id(data.get("expected_chapter_id"))
    resolved_id = _clean_anchor_id(data.get("resolved_chapter_id"))
    actual_ids = _clean_anchor_list(data.get("actual_chapters"))
    observed_ids = _clean_anchor_list(data.get("observed_chapters"))
    payoff_ids = _clean_anchor_list(data.get("payoff_chapters"))

    planted_anchor_missing = False
    expected_anchor_missing = False
    resolved_anchor_missing = False

    if book_orders is not None:
        if planted_id and planted_id not in book_orders:
            planted_anchor_missing = True
        if actual_ids and not any(cid in book_orders for cid in actual_ids):
            planted_anchor_missing = True
        if expected_id and expected_id not in book_orders:
            expected_anchor_missing = True
        if resolved_id and resolved_id not in book_orders:
            resolved_anchor_missing = True
        has_valid_explicit_resolved = bool(
            resolved_id
            and resolved_id in book_orders
            and (written_chapter_ids is None or resolved_id in written_chapter_ids)
        )
        if (
            payoff_ids
            and not has_valid_explicit_resolved
            and any(cid not in book_orders for cid in payoff_ids)
        ):
            resolved_anchor_missing = True

        has_any_anchor = bool(planted_id or expected_id or resolved_id or actual_ids or payoff_ids)
        stored_missing = bool(data.get("chapter_anchor_missing")) and not has_any_anchor
        anchor_missing = (
            planted_anchor_missing
            or expected_anchor_missing
            or resolved_anchor_missing
            or stored_missing
        )
    else:
        anchor_missing = bool(data.get("chapter_anchor_missing"))

    raw_planted = _pos_ch_int(data.get("planted_chapter"))
    raw_expected = _pos_ch_int(data.get("expected_chapter"))

    if book_orders is not None:
        if planted_id:
            planted_ch = book_orders.get(planted_id)
        elif actual_ids:
            if written_chapter_ids is not None:
                written_actual = [
                    book_orders[cid]
                    for cid in actual_ids
                    if cid in book_orders and cid in written_chapter_ids
                ]
                active_actual = [book_orders[cid] for cid in actual_ids if cid in book_orders]
                planted_ch = min(written_actual) if written_actual else (min(active_actual) if active_actual else None)
            else:
                active_actual = [book_orders[cid] for cid in actual_ids if cid in book_orders]
                planted_ch = min(active_actual) if active_actual else None
        elif observed_ids:
            if written_chapter_ids is not None:
                written_obs = [
                    book_orders[cid]
                    for cid in observed_ids
                    if cid in book_orders and cid in written_chapter_ids
                ]
                active_obs = [book_orders[cid] for cid in observed_ids if cid in book_orders]
                planted_ch = min(written_obs) if written_obs else (min(active_obs) if active_obs else raw_planted)
            else:
                active_obs = [book_orders[cid] for cid in observed_ids if cid in book_orders]
                planted_ch = min(active_obs) if active_obs else raw_planted
        else:
            planted_ch = raw_planted

        if expected_id:
            expected_ch = book_orders.get(expected_id)
        else:
            expected_ch = raw_expected

        if resolved_id:
            if written_chapter_ids is not None:
                resolved_ch = (
                    book_orders.get(resolved_id)
                    if resolved_id in written_chapter_ids
                    else None
                )
            else:
                resolved_ch = book_orders.get(resolved_id)
        elif payoff_ids:
            # Multi-stage payoff_chapters: fail closed if ANY payoff anchor is missing from
            # book_orders (never fall back to an earlier surviving stage chapter to prematurely
            # authorize full truth). Otherwise use the final (latest) payoff chapter, and ONLY
            # authorize it if that final payoff chapter itself is already written.
            if resolved_anchor_missing:
                resolved_ch = None
            else:
                active_payoff = [(book_orders[cid], cid) for cid in payoff_ids if cid in book_orders]
                if active_payoff:
                    final_order, final_cid = max(active_payoff, key=lambda pair: pair[0])
                    if written_chapter_ids is None or final_cid in written_chapter_ids:
                        resolved_ch = final_order
                    else:
                        resolved_ch = None
                else:
                    resolved_ch = None
        else:
            resolved_ch = None
    else:
        planted_ch = None if anchor_missing and planted_id else raw_planted
        expected_ch = raw_expected
        resolved_ch = None

    has_written_planted_anchor = False
    has_written_resolved_anchor = False
    if written_chapter_ids is not None:
        if planted_id:
            has_written_planted_anchor = planted_id in written_chapter_ids and (
                book_orders is None or planted_id in book_orders
            )
        elif actual_ids:
            has_written_planted_anchor = any(
                cid in written_chapter_ids and (book_orders is None or cid in book_orders)
                for cid in actual_ids
            )
        elif observed_ids:
            has_written_planted_anchor = any(
                cid in written_chapter_ids and (book_orders is None or cid in book_orders)
                for cid in observed_ids
            )

        if resolved_id:
            has_written_resolved_anchor = resolved_id in written_chapter_ids and (
                book_orders is None or resolved_id in book_orders
            )
        elif payoff_ids:
            if resolved_anchor_missing:
                has_written_resolved_anchor = False
            elif book_orders is not None:
                active_payoff = [(book_orders[cid], cid) for cid in payoff_ids if cid in book_orders]
                if active_payoff:
                    _, final_cid = max(active_payoff, key=lambda pair: pair[0])
                    has_written_resolved_anchor = final_cid in written_chapter_ids
            else:
                has_written_resolved_anchor = all(cid in written_chapter_ids for cid in payoff_ids)
    elif book_orders is not None:
        has_written_planted_anchor = bool(
            (planted_id and planted_id in book_orders)
            or (not planted_id and any(cid in book_orders for cid in actual_ids))
            or (not planted_id and not actual_ids and any(cid in book_orders for cid in observed_ids))
        )
        has_written_resolved_anchor = bool(
            (resolved_id and resolved_id in book_orders)
            or (not resolved_id and payoff_ids and not resolved_anchor_missing)
        )

    return {
        "planted_chapter": planted_ch,
        "expected_chapter": expected_ch,
        "resolved_chapter": resolved_ch,
        "planted_chapter_id": planted_id,
        "expected_chapter_id": expected_id,
        "resolved_chapter_id": resolved_id,
        "planted_anchor_missing": planted_anchor_missing,
        "expected_anchor_missing": expected_anchor_missing,
        "resolved_anchor_missing": resolved_anchor_missing,
        "chapter_anchor_missing": anchor_missing,
        "has_written_planted_anchor": has_written_planted_anchor,
        "has_written_resolved_anchor": has_written_resolved_anchor,
    }


def foreshadow_lifecycle(
    data,
    max_written_chapter,
    *,
    book_orders: dict[str, int] | None = None,
    written_chapter_ids: set[str] | None = None,
):
    """Evaluate both planting state and due/overdue reminder state independently.

    Returns ``{"planted": bool, "due_state": str, "alert_state": str}`` where:
    - ``planted`` is True iff the foreshadow/hidden line has actually been planted in the text
      and is not yet resolved/dropped/unknown (explicit ``待埋设`` / ``planned`` / ``unknown`` /
      ``待核`` / missing chapter anchor / future ``planted_chapter`` keeps ``planted=False``).
    - ``due_state`` is ``"overdue"``, ``"due_soon"``, or ``"none"`` based on ``expected_chapter``
      relative to ``max_written_chapter`` (suppressed for resolved/dropped/unknown/future rows).
    - ``alert_state`` is one of ``"resolved"``, ``"dropped"``, ``"unknown"``, ``"overdue"``,
      ``"due_soon"``, ``"active"``, or ``"planned"``.
    """
    data = data or {}
    status = str(data.get("status") or "").strip()
    plan_state = str(data.get("plan_state") or "").strip()
    resolved = resolve_foreshadow_chapters(
        data, book_orders=book_orders, written_chapter_ids=written_chapter_ids
    )
    anchor_missing = resolved["chapter_anchor_missing"]
    planted_ch = resolved["planted_chapter"]
    expected = resolved["expected_chapter"]
    written = max_written_chapter if isinstance(max_written_chapter, int) and not isinstance(max_written_chapter, bool) else 0

    if status in _DROPPED_STATUSES:
        if plan_state == "unknown" or anchor_missing or bool(data.get("resolve_unverified")):
            return {"planted": False, "due_state": "none", "alert_state": "unknown"}
        return {"planted": False, "due_state": "none", "alert_state": "dropped"}

    if status in _RESOLVED_STATUSES:
        if anchor_missing or plan_state == "unknown" or bool(data.get("resolve_unverified")):
            return {"planted": False, "due_state": "none", "alert_state": "unknown"}
        return {"planted": False, "due_state": "none", "alert_state": "resolved"}

    if (
        anchor_missing
        or plan_state == "unknown"
        or bool(data.get("resolve_unverified"))
        or status in _UNKNOWN_STATUSES
        or status in _LEGACY_SUSPENDED_STATUSES
    ):
        return {"planted": False, "due_state": "none", "alert_state": "unknown"}

    planted_ok = planted_ch is not None
    expected_ok = expected is not None

    if planted_ok and written < planted_ch:
        return {"planted": False, "due_state": "none", "alert_state": "planned"}

    planted_id = resolved["planted_chapter_id"]
    if (
        written_chapter_ids is not None
        and planted_id
        and planted_id not in written_chapter_ids
        and status not in _ACTIVE_STATUSES
    ):
        return {"planted": False, "due_state": "none", "alert_state": "planned"}

    if plan_state == "planned" or status in _UNPLANTED_STATUSES:
        is_planted = False
    elif plan_state == "planted":
        is_planted = (written >= planted_ch) if planted_ok else True
    elif planted_ok:
        is_planted = written >= planted_ch
    elif status in _PLANTED_STATUSES:
        is_planted = True
    elif expected_ok and status == "":
        is_planted = True
    elif status and status not in _PLANTED_STATUSES:
        return {"planted": False, "due_state": "none", "alert_state": "unknown"}
    else:
        is_planted = False

    if expected_ok and written > expected:
        due_state = "overdue"
    elif expected_ok and 0 <= expected - written <= 3:
        due_state = "due_soon"
    else:
        due_state = "none"

    if due_state != "none":
        alert_state = due_state
    elif is_planted:
        alert_state = "active"
    else:
        alert_state = "planned"

    return {"planted": is_planted, "due_state": due_state, "alert_state": alert_state}


def is_foreshadow_visible_at_cutoff(
    data: dict | None,
    cutoff_order: int | None,
    *,
    book_orders: dict[str, int] | None = None,
    written_chapter_ids: set[str] | None = None,
    role: str = "reader",
) -> bool:
    """Fail-closed visibility check for foreshadows in restricted (writer/reader) views."""
    if role == "author":
        return True
    if cutoff_order is None:
        return False
    data = data or {}
    status = str(data.get("status") or "").strip()
    plan_state = str(data.get("plan_state") or "").strip()
    resolved = resolve_foreshadow_chapters(
        data, book_orders=book_orders, written_chapter_ids=written_chapter_ids
    )
    if resolved["chapter_anchor_missing"]:
        return False
    if plan_state in {"planned", "unknown"}:
        return False
    if status in (_UNPLANTED_STATUSES | _UNKNOWN_STATUSES | _LEGACY_SUSPENDED_STATUSES):
        return False
    if bool(data.get("resolve_unverified")):
        return False
    if (
        status
        and status not in (_RESOLVED_STATUSES | _DROPPED_STATUSES | _ACTIVE_STATUSES | _PLANTED_EXPLICIT_STATUSES)
        and plan_state != "planted"
    ):
        return False
    planted_ch = resolved["planted_chapter"]
    if planted_ch is None or planted_ch <= 0 or planted_ch > cutoff_order:
        return False
    planted_id = resolved["planted_chapter_id"]
    if written_chapter_ids is not None and planted_id and planted_id not in written_chapter_ids:
        return False
    return True


def foreshadow_alert_state(data, max_written_chapter):
    """Compare a foreshadow row with the latest written chapter index."""
    return foreshadow_lifecycle(data, max_written_chapter)["alert_state"]
