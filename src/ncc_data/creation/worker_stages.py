"""Creation task submission, explicit stage transitions, candidate assembly, and acceptance."""

from sqlalchemy import select

from ncc_data.application.security import authorize
from ncc_data.creation.isolation import (
    CAPABILITY_HASH,
    CHAPTER_KINDS,
    ISOLATION_CAPABILITY_VERSION,
    STAGE_ROLE_MAP,
    book_order_digest,
    check_selection_not_in_secret_zone,
    is_chapter_target,
    redact_assessment_report,
    role_projection_for_target,
    strip_inline_secret_sections,
)
from ncc_data.creation.model_route import ensure_job_route, purpose_slot
from ncc_data.domain.contracts import ChangeInput, CreationInput
from ncc_data.domain.creation import creation_scheme
from ncc_data.domain.studio_catalog import ordered_book_chapters, producer_guidance
from ncc_data.persistence.models import (
    Assessment,
    Audit,
    Calibration,
    Delegation,
    Job,
    Revision,
    uid,
    utcnow,
)
from ncc_shared.errors import DomainError, require
from ncc_shared.quality.policy import POLICY_HASH
from ncc_shared.serialization import digest


async def checked_delegation(service, scope, delegation_id, entity_id, schemes):
    row = await service.db.get(Delegation, delegation_id) if delegation_id else None
    require(
        row
        and row.scope_id == scope.id
        and row.actor_id == service.actor.id
        and not row.revoked
        and row.expires_at > utcnow()
        and row.remaining > 0
        and entity_id in row.target_ids
        and set(schemes) <= set(row.schemes),
        "delegation",
        "没有覆盖此对象及方案的有效托管授权",
        403,
    )
    authorization = row.authorization or {}
    mode = authorization.get("mode", "calibrated")
    require(mode in {"calibrated", "author_trial"}, "delegation", "未知授权模式", 403)
    require(
        authorization.get("policy_hash") == POLICY_HASH,
        "delegation_policy",
        "评分策略已变化，须重新授权",
        409,
    )
    if mode == "author_trial":
        require(
            scope.owner_id == service.actor.id and authorization.get("note", "").strip(),
            "owner_only",
            "试运行授权须保留作品所有者的明确依据",
            403,
        )
    return row, mode


def validate_stage_order(stages, *, has_outline, has_current):
    """Reject an explicit pipeline that cannot be executed in the given order."""
    require(isinstance(stages, list) and stages, "stages", "创作工序不能为空")
    require(len(stages) == len(set(stages)), "stages", "创作工序不能重复")
    allowed = {"plan", "judge_plan", "write", "judge", "revise"}
    require(set(stages) <= allowed, "stages", "存在未知创作工序")
    index = {name: pos for pos, name in enumerate(stages)}
    if "plan" in index and "judge_plan" in index:
        require(index["plan"] < index["judge_plan"], "stages", "结构审校必须排在细纲推演之后")
    if "plan" in index and "write" in index:
        require(index["plan"] < index["write"], "stages", "正文起草必须排在细纲推演之后")
    if "plan" in index and "revise" in index:
        require(index["plan"] < index["revise"], "stages", "定向返修必须排在细纲推演之后")
    if "judge_plan" in index and "write" in index:
        require(index["judge_plan"] < index["write"], "stages", "正文起草必须排在结构审校之后")
    if "judge_plan" in index and "revise" in index:
        require(index["judge_plan"] < index["revise"], "stages", "定向返修必须排在结构审校之后")
    if "write" in index and "judge" in index:
        require(index["write"] < index["judge"], "stages", "品质审评必须排在正文起草之后")
    if "write" in index and "revise" in index:
        require(index["write"] < index["revise"], "stages", "定向返修必须排在正文起草之后")
        require("judge" in index, "stages", "起草后自动返修需要先勾选质量审评，以依据审评意见返修")
    if "judge" in index and "revise" in index:
        if "write" in index:
            require(index["judge"] < index["revise"], "stages", "自动返修必须排在品质审评之后")
        else:
            require(index["revise"] < index["judge"], "stages", "复评必须排在定向返修之后")
    if "judge" in index and stages != ["judge"]:
        require("write" in stages or "revise" in stages, "stages", "品质审评需要排在起草或返修之后")
    if "judge_plan" in index and "plan" not in index:
        require(has_outline or has_current, "stages", "结构审校需要已有细纲或当前文本")
    if stages == ["judge"]:
        require(has_current, "assessment_target", "单独评分需要已有内容对象")
    if "revise" in index and "write" not in index:
        require(has_current, "revision_target", "不经过正文起草的定向返修需要已有正文对象")


def explicit_transition(stages, stage, *, qualified, revisions, max_revisions):
    """Next step for an explicit pipeline. Default jobs never call this."""
    position = stages.index(stage)
    nxt = stages[position + 1] if position + 1 < len(stages) else None
    if stage == "plan":
        if nxt == "judge_plan":
            return {"next_stage": "judge_plan"}
        if "write" in stages:
            return {"next_stage": "write"}
        if "revise" in stages:
            return {"next_stage": "revise", "prepare_revise_from_plan": True}
        return {"terminal": "waiting", "attach_plan": True}
    if stage == "judge_plan":
        if not qualified and "plan" in stages and revisions < max_revisions:
            return {"next_stage": "plan", "retry_plan": True}
        if "write" in stages:
            if qualified:
                return {"next_stage": "write"}
            return {"terminal": "waiting", "attach_plan": True}
        if "revise" in stages:
            if qualified:
                return {"next_stage": "revise", "prepare_revise_from_plan": True}
            return {"terminal": "waiting", "attach_plan": True}
        return {"terminal": "qualified" if qualified else "waiting", "attach_plan": True}
    if stage in {"write", "revise"}:
        if nxt == "judge" or (stage == "revise" and "judge" in stages):
            return {"next_stage": "judge"}
        if nxt == "revise":
            return {"next_stage": "revise", "attach_draft": True}
        return {"terminal": "waiting", "attach_draft": True}
    if stage == "judge":
        if stages == ["judge"]:
            return {"terminal": "succeeded", "attach_judged": True}
        later = stages[position + 1 :]
        if not qualified and "revise" in later and revisions < max_revisions:
            return {"next_stage": "revise", "attach_judged": True, "count_revision": True}
        return {"terminal": "qualified" if qualified else "waiting", "attach_judged": True}
    return {"terminal": "waiting"}


def begin_explicit_stage(payload, result, packet):
    """Enter the first requested stage. Plan-only and write-only do not invent the other half."""
    first = payload["stages"][0]
    outline = (payload.get("beat_outline") or "").strip() or str(
        (packet.get("current_data") or {}).get("beat_outline") or ""
    )
    if first == "write":
        if outline:
            packet["scene_plan"] = outline
            result["packet"] = {**result["packet"], "scene_plan": outline}
        return "write"
    if first == "judge":
        result["draft"] = {"text": packet.get("current") or "", "data": {}, "claims": []}
        return "judge"
    if first == "judge_plan":
        result["plan"] = {"text": outline or packet.get("current") or "", "data": {}, "claims": []}
        return "judge_plan"
    if first == "revise":
        notes = [item for item in (payload.get("guidance"), payload.get("objective")) if item]
        packet["revision_notes"] = notes
        result["packet"] = {**result["packet"], "revision_notes": notes}
        return "revise"
    return "plan"


def _append_plan_candidate(result, assessment_id=None):
    plan = result.get("plan") or {}
    text = plan.get("text") or ""
    candidate = {
        "text": text,
        "data": plan.get("data") or {},
        "claims": plan.get("claims") or [],
        "artifact": "plan",
        "hash": digest(text),
    }
    if result.get("plan_evaluation"):
        candidate["evaluation"] = result["plan_evaluation"]
        pinned = assessment_id or result.get("plan_assessment_id")
        if pinned:
            candidate["assessment_id"] = pinned
    result.setdefault("candidates", []).append(candidate)
    result["selected"] = len(result["candidates"]) - 1


def _append_draft_candidate(result):
    draft = result.get("draft") or {}
    text = draft.get("text") or ""
    result.setdefault("candidates", []).append({**draft, "artifact": "draft", "hash": digest(text)})
    result["selected"] = len(result["candidates"]) - 1


def _append_judged_candidate(result, assessment_id, evaluation, scheme, content):
    result.setdefault("candidates", []).append(
        {
            **result.get("draft", {}),
            "assessment_id": assessment_id,
            "evaluation": evaluation,
            "hash": digest(content),
            "scheme": scheme,
        }
    )
    result["selected"] = len(result["candidates"]) - 1


def _apply_explicit(row, progress, result, decision, *, assessment_id=None, evaluation=None, scheme=None, content=""):
    if decision.get("retry_plan"):
        progress["revisions"] = progress.get("revisions", 0) + 1
        progress["stage"] = "plan"
        feedback = (result.get("plan_evaluation") or {}).get("report", {}).get("suggestions", [])
        result["packet"] = {**result["packet"], "plan_feedback": feedback}
        return
    if decision.get("prepare_revise_from_plan"):
        notes = [item for item in (row.payload.get("guidance"), row.payload.get("objective")) if item]
        plan_text = (result.get("plan") or {}).get("text") or ""
        result["packet"] = {
            **result["packet"],
            "scene_plan": plan_text,
            "revision_notes": result["packet"].get("revision_notes") or notes,
        }
    if decision.get("attach_plan"):
        _append_plan_candidate(result, assessment_id)
    elif decision.get("attach_draft"):
        _append_draft_candidate(result)
    elif decision.get("attach_judged") and assessment_id is not None:
        _append_judged_candidate(result, assessment_id, evaluation, scheme, content)
    if decision.get("count_revision"):
        progress["revisions"] = progress.get("revisions", 0) + 1
    if decision.get("next_stage"):
        progress["stage"] = decision["next_stage"]
        return
    row.state = decision.get("terminal") or "waiting"


async def _scope_volumes_and_chapters(service, scope):
    stmt = (await service.revision_query(scope)).where(
        Revision.body["deleted"].as_boolean().is_(False),
        Revision.body["kind"].astext.in_(["volume", "卷", "chapter", "章节"]),
    )
    rows = (await service.db.scalars(stmt.order_by(Revision.entity_id))).all()
    volumes, chapters = [], []
    for r in rows:
        body = r.body or {}
        entry = {
            "id": r.entity_id,
            "revision": r.id,
            "version": f"{r.scope_id}:{r.version}",
            "kind": body.get("kind") or "",
            "name": body.get("name") or "",
            "text": body.get("text") or "",
            "data": body.get("data") or {},
            "secret": bool(body.get("secret")),
        }
        if entry["kind"] in {"volume", "卷"}:
            volumes.append(entry)
        else:
            chapters.append(entry)
    return volumes, ordered_book_chapters(volumes, chapters)


def _needs_revision_judge(row, progress):
    stages = row.payload.get("stages") or []
    if row.payload.get("mode") == "assess" or stages == ["judge"]:
        return False
    return bool(
        row.payload.get("scheme") == "P5"
        or progress.get("revised_prose")
        or progress.get("revisions", 0) > 0
    )


def _studio_inputs(payload):
    return bool(
        payload.get("stages")
        or payload.get("commons_refs")
        or payload.get("builtin_commons_ids")
        or payload.get("market_playbook_id")
        or (payload.get("guidance") or "").strip()
        or (payload.get("beat_outline") or "").strip()
    )


def _is_scoped_credential(actor, payload: dict | None) -> bool:
    return bool((payload or {}).get("credential_id") or getattr(actor, "_credential_id", None))


def _copy_actor_without_scope_lock(service, payload):
    """Return a Service for cross-scope reads: scoped credentials stay locked to their own scope."""
    import copy

    if _is_scoped_credential(service.actor, payload):
        return service
    viewer = copy.copy(service.actor)
    for attr in ("_access_scope", "_access_actions"):
        if hasattr(viewer, attr):
            delattr(viewer, attr)
    return type(service)(service.db, viewer)


async def read_cross_scope_entity(service, payload, scope_id, entity_id, revision_id=None):
    """Live + pinned revision read for a cross-scope reference using the actor's live permissions."""
    if (
        _is_scoped_credential(service.actor, payload)
        and hasattr(service.actor, "_access_scope")
        and service.actor._access_scope != scope_id
    ):
        raise DomainError("forbidden", "范围凭据无权读取跨范围引用", 403)
    reader_svc = _copy_actor_without_scope_lock(service, payload)
    live = await reader_svc.entity(scope_id, entity_id)
    require(not live.get("deleted"), "not_found", "引用对象已停用", 404)
    if revision_id:
        pinned = await reader_svc.revision(scope_id, entity_id, revision_id)
        require(not pinned.get("deleted"), "not_found", "引用对象已停用", 404)
        # Re-apply latest live definition's secret property rules onto pinned revision data
        live_spec_props = (live.get("definition_spec") or {}).get("properties") or {}
        if live_spec_props and isinstance(pinned.get("data"), dict):
            cleaned_data = {
                k: v
                for k, v in pinned["data"].items()
                if not live_spec_props.get(k, {}).get("secret")
            }
            pinned = {**pinned, "data": cleaned_data}
        return pinned
    return live


def creation_scope_config_digest(scope_config: dict | None) -> str:
    """Deterministic fingerprint of creation-affecting Scope.config sections."""
    cfg = scope_config if isinstance(scope_config, dict) else {}
    return digest(
        {
            "founding": cfg.get("founding") or cfg.get("studio_founding") or {},
            "studio_market": cfg.get("studio_market") or {},
            "studio_plight": cfg.get("studio_plight") or {},
            "studio_units": cfg.get("studio_units") or [],
            "studio_review": cfg.get("studio_review") or {},
        }
    )


async def build_frozen_inputs(
    service,
    scope,
    payload: dict,
    *,
    target: dict | None = None,
    ordered_chapters: list[dict] | None = None,
    model_route: dict | None = None,
) -> tuple[dict, dict]:
    """Freeze immutable input provenance manifest (`frozen_inputs`) and metadata-only `packet_meta`.

    NEVER stores plaintext chapter prose or source text in `frozen_inputs` or `packet_meta`.
    """
    if ordered_chapters is None:
        _, ordered_chapters = await _scope_volumes_and_chapters(service, scope)
    if target is None and payload.get("entity_id"):
        target = await service.entity(scope.id, payload["entity_id"])

    target_kind = (target or {}).get("kind") or payload.get("kind") or "chapter"
    target_meta = None
    if target is not None:
        t_text = target.get("text") or ""
        sel_start = payload.get("selection_start")
        sel_end = payload.get("selection_end")
        sel_sha = digest(t_text[sel_start:sel_end]) if (sel_start is not None and sel_end is not None) else None
        target_meta = {
            "entity_id": target["id"],
            "revision_id": target["revision"],
            "version": target["version"],
            "kind": target_kind,
            "content_hash": digest(t_text),
            "selection_start": sel_start,
            "selection_end": sel_end,
            "selection_sha256": sel_sha,
        }

    same_scope_sources: list[dict] = []
    packet_sources_meta: list[dict] = []
    entity_ids: list[str] = []
    role_proj = role_projection_for_target(target_kind, stage="write")
    for eid in payload.get("source_ids") or []:
        obj = await service.entity(scope.id, eid)
        c_hash = obj.get("content_hash") or digest(obj.get("text") or "")
        same_scope_sources.append(
            {
                "entity_id": eid,
                "revision_id": obj["revision"],
                "version": obj["version"],
                "content_hash": c_hash,
                "role_projection": role_proj,
            }
        )
        packet_sources_meta.append(
            {
                "id": eid,
                "revision": obj["revision"],
                "version": obj["version"],
                "content_hash": c_hash,
                "readonly": True,
            }
        )
        entity_ids.append(eid)

    commons_refs_frozen: list[dict] = []
    for ref in payload.get("commons_refs") or []:
        ref_sid = ref["scope_id"] if isinstance(ref, dict) else ref.scope_id
        ref_eid = ref["entity_id"] if isinstance(ref, dict) else ref.entity_id
        obj = await read_cross_scope_entity(service, payload, ref_sid, ref_eid, revision_id=None)
        c_hash = obj.get("content_hash") or digest(obj.get("text") or "")
        commons_refs_frozen.append(
            {
                "scope_id": ref_sid,
                "entity_id": ref_eid,
                "revision_id": obj["revision"],
                "version": obj["version"],
                "content_hash": c_hash,
            }
        )
        packet_sources_meta.append(
            {
                "id": ref_eid,
                "scope_id": ref_sid,
                "revision": obj["revision"],
                "version": obj["version"],
                "content_hash": c_hash,
                "readonly": True,
            }
        )

    # Canonical preceding chapters (strictly prior in book order; empty for ch 1; all prior for unwritten new chapter)
    if target and target.get("kind") in {"chapter", "章节"}:
        target_index = next((idx for idx, c in enumerate(ordered_chapters) if c["id"] == target["id"]), None)
        prior_candidates = ordered_chapters[:target_index] if target_index is not None else []
        next_position = target.get("data", {}).get("position", 0)
    else:
        prior_candidates = ordered_chapters
        loose_positions = [
            int((c.get("data") or {}).get("position", 0))
            for c in ordered_chapters
            if not (c.get("data") or {}).get("parent_id")
            and isinstance((c.get("data") or {}).get("position", 0), int)
            and not isinstance((c.get("data") or {}).get("position", 0), bool)
        ]
        next_position = (max(loose_positions) + 1) if loose_positions else (0 if ordered_chapters else 1)

    preceding_chapters: list[dict] = []
    picked_prev: list[tuple[dict, dict]] = []
    for cand in reversed(prior_candidates):
        try:
            full = await service.entity(scope.id, cand["id"])
        except DomainError:
            continue
        picked_prev.append((cand, full))
        if len(picked_prev) >= 3:
            break
    picked_prev.reverse()
    for cand, full in picked_prev:
        visible_full, _ = strip_inline_secret_sections(full.get("text") or "")
        tail = visible_full[-8000:]
        t_hash = digest(tail)
        preceding_chapters.append(
            {
                "entity_id": full["id"],
                "revision_id": full["revision"],
                "book_order": cand.get("book_order"),
                "tail_sha256": t_hash,
            }
        )
        packet_sources_meta.append(
            {
                "id": full["id"],
                "revision": full["revision"],
                "version": full["version"],
                "content_hash": full.get("content_hash") or t_hash,
                "preceding": True,
            }
        )
        entity_ids.append(full["id"])

    frozen = {
        "schema": 1,
        "packet_epoch": 1,
        "target": target_meta,
        "same_scope_sources": same_scope_sources,
        "commons_refs": commons_refs_frozen,
        "preceding_chapters": preceding_chapters,
        "fingerprints": {
            "base_version": scope.version,
            "book_order_digest": book_order_digest(ordered_chapters),
            "scope_config_digest": creation_scope_config_digest(scope.config),
            "policy_hash": payload.get("policy_hash") or POLICY_HASH,
            "capability_hash": CAPABILITY_HASH,
            "role_profile_version": ISOLATION_CAPABILITY_VERSION,
            "stage_role_map": dict(STAGE_ROLE_MAP),
            "model_route": ensure_job_route(model_route) if model_route else None,
        },
        "prompt_meta": {
            "objective_hash": digest(payload.get("objective") or ""),
            "guidance_hash": digest(payload.get("guidance") or ""),
            "beat_outline_hash": digest(payload.get("beat_outline") or ""),
            "next_position": next_position,
        },
    }
    packet_meta = {
        "entity_ids": entity_ids,
        "next_position": next_position,
        "sources": packet_sources_meta,
    }
    return frozen, packet_meta


async def _entity_requires_secret_live(service, scope, entity_id: str, pinned_revision_id: str | None = None) -> tuple[bool, bool, dict | None]:
    """Check whether a same-scope entity currently requires `secret` permission under live entity + latest Definition.

    Returns `(exists_and_active, requires_secret, live_raw)`.
    """
    try:
        live_raw = await service.raw_entity(scope, entity_id)
    except DomainError:
        return False, False, None
    if live_raw.get("deleted"):
        return False, bool(live_raw.get("secret")), live_raw
    if live_raw.get("secret"):
        return True, True, live_raw
    # Check latest Definition for any property on live or pinned data that is now secret: true
    try:
        defn = await service.definition(scope, live_raw["kind"])
        props = (defn.spec or {}).get("properties") or {}
    except DomainError:
        props = {}
    secret_keys = {k for k, rule in props.items() if isinstance(rule, dict) and rule.get("secret")}
    if secret_keys:
        live_data = live_raw.get("data") or {}
        if any(k in live_data for k in secret_keys):
            return True, True, live_raw
        if pinned_revision_id:
            rev_row = await service.db.get(Revision, pinned_revision_id)
            if rev_row is not None and isinstance(rev_row.body, dict):
                rev_data = rev_row.body.get("data") or {}
                if any(k in rev_data for k in secret_keys):
                    return True, True, live_raw
    return True, False, live_raw


async def _find_revision_by_version(service, entity_id: str, version_str: str | None) -> Revision | None:
    """Resolve an exact historical Revision row from a `scope_id:version` string."""
    if not isinstance(version_str, str) or ":" not in version_str:
        return None
    rev_scope, ver_part = version_str.rsplit(":", 1)
    if not rev_scope or not ver_part.isdigit():
        return None
    return await service.db.scalar(
        select(Revision).where(
            Revision.entity_id == entity_id,
            Revision.scope_id == rev_scope,
            Revision.version == int(ver_part),
        )
    )


def _classify_and_verify_legacy_same_scope_source(
    item: dict,
    rev_row: Revision,
    *,
    declared_sources: set[str],
    seen_explicit: set[str],
) -> tuple[bool, bool]:
    """Classify a same-scope legacy packet source (`is_preceding`) and verify its text window against `rev_row`.

    Legacy `worker.py` stored:
    - explicit `source_ids` with `text[:16000]`
    - auto-included preceding chapters with `text[-8000:]`
    Returns `(is_valid, is_preceding)`.
    """
    item_eid = str(item.get("id") or "")
    body = rev_row.body if isinstance(rev_row.body, dict) else {}
    rev_kind = str(body.get("kind") or "").strip()
    rev_text = str(body.get("text") or "")

    if item.get("preceding") is True:
        is_preceding = True
    elif item_eid in declared_sources:
        # If an explicit source chapter was also auto-included as a preceding chapter,
        # the first occurrence is explicit ([:16000]) and the second occurrence is preceding ([-8000:]).
        is_preceding = rev_kind in CHAPTER_KINDS and item_eid in seen_explicit
    else:
        is_preceding = rev_kind in CHAPTER_KINDS

    if item.get("text") is not None:
        item_text = item.get("text")
        if not isinstance(item_text, str):
            return False, is_preceding
        if is_preceding:
            visible_rev, _ = strip_inline_secret_sections(rev_text)
            if item_text not in {rev_text[-8000:], visible_rev[-8000:]}:
                return False, is_preceding
        else:
            if item_text != rev_text[:16000]:
                return False, is_preceding
    return True, is_preceding


async def reconstruct_verified_legacy_frozen_inputs(
    service,
    scope,
    payload: dict,
    legacy_packet: dict | None,
    *,
    model_route: dict | None = None,
) -> tuple[dict, dict]:
    """Reconstruct frozen_inputs exclusively from verified historical Revision rows (never live mutated entities)."""
    require(
        isinstance(legacy_packet, dict) and isinstance(legacy_packet.get("sources"), list),
        "legacy_unverifiable_inputs",
        "该历史任务缺少可完整核实的冻结来源，禁止续跑；请重新发起新任务",
        409,
    )
    _, ordered_chapters = await _scope_volumes_and_chapters(service, scope)
    order_by_id = {c["id"]: c.get("book_order") for c in ordered_chapters}

    target_id = payload.get("entity_id")
    target_kind = payload.get("kind") or "chapter"
    target_meta = None
    if target_id:
        target_rev = await _find_revision_by_version(service, target_id, payload.get("expected"))
        require(
            target_rev is not None and isinstance(target_rev.body, dict),
            "legacy_unverifiable_inputs",
            "该历史任务缺少可核实的目标历史修订，禁止续跑；请重新发起新任务",
            409,
        )
        t_body = target_rev.body
        t_text = str(t_body.get("text") or "")
        if legacy_packet.get("current") is not None:
            require(
                legacy_packet.get("current") == t_text,
                "legacy_unverifiable_inputs",
                "该历史任务正文与目标历史修订不一致，禁止续跑；请重新发起新任务",
                409,
            )
        target_kind = str(t_body.get("kind") or target_kind)
        sel_start = payload.get("selection_start")
        sel_end = payload.get("selection_end")
        sel_sha = None
        if sel_start is not None or sel_end is not None:
            require(
                isinstance(sel_start, int)
                and isinstance(sel_end, int)
                and 0 <= sel_start < sel_end <= len(t_text),
                "legacy_unverifiable_inputs",
                "该历史任务选段偏移无效，禁止续跑；请重新发起新任务",
                409,
            )
            check_selection_not_in_secret_zone(t_text, sel_start, sel_end)
            sel_sha = digest(t_text[sel_start:sel_end])
        target_meta = {
            "entity_id": target_id,
            "revision_id": target_rev.id,
            "version": f"{target_rev.scope_id}:{target_rev.version}",
            "kind": target_kind,
            "content_hash": digest(t_text),
            "selection_start": sel_start,
            "selection_end": sel_end,
            "selection_sha256": sel_sha,
        }

    same_scope_sources: list[dict] = []
    commons_refs_frozen: list[dict] = []
    preceding_chapters: list[dict] = []
    packet_sources_meta: list[dict] = []
    entity_ids: list[str] = []
    declared_sources = set(payload.get("source_ids") or [])
    declared_commons = {
        (ref["scope_id"], ref["entity_id"])
        for ref in (payload.get("commons_refs") or [])
        if isinstance(ref, dict) and ref.get("scope_id") and ref.get("entity_id")
    }
    verified_same: set[str] = set()
    verified_commons: set[tuple[str, str]] = set()
    seen_explicit: set[str] = set()
    seen_preceding: set[str] = set()
    role_proj = role_projection_for_target(target_kind, stage="write")

    for item in legacy_packet.get("sources") or []:
        require(
            isinstance(item, dict) and item.get("id") and item.get("revision"),
            "legacy_unverifiable_inputs",
            "该历史任务存在缺少历史修订标识的来源，禁止续跑；请重新发起新任务",
            409,
        )
        item_eid = str(item["id"])
        item_rev = str(item["revision"])
        item_sid = item.get("scope_id")
        if item_sid and item_sid != scope.id:
            obj = await read_cross_scope_entity(service, payload, item_sid, item_eid, revision_id=item_rev)
            c_hash = obj.get("content_hash") or digest(obj.get("text") or "")
            commons_refs_frozen.append(
                {
                    "scope_id": item_sid,
                    "entity_id": item_eid,
                    "revision_id": item_rev,
                    "version": obj.get("version"),
                    "content_hash": c_hash,
                }
            )
            packet_sources_meta.append(
                {
                    "id": item_eid,
                    "scope_id": item_sid,
                    "revision": item_rev,
                    "version": obj.get("version"),
                    "content_hash": c_hash,
                    "readonly": True,
                }
            )
            verified_commons.add((item_sid, item_eid))
        else:
            rev_row = await service.db.get(Revision, item_rev)
            require(
                rev_row is not None
                and rev_row.entity_id == item_eid
                and isinstance(rev_row.body, dict)
                and not rev_row.body.get("deleted"),
                "legacy_unverifiable_inputs",
                "该历史任务同范围来源修订无法核实，禁止续跑；请重新发起新任务",
                409,
            )
            text_ok, is_preceding = _classify_and_verify_legacy_same_scope_source(
                item,
                rev_row,
                declared_sources=declared_sources,
                seen_explicit=seen_explicit,
            )
            require(
                text_ok,
                "legacy_unverifiable_inputs",
                "该历史任务同范围来源内容与历史修订不符，禁止续跑；请重新发起新任务",
                409,
            )
            c_hash = rev_row.content_hash or digest(str(rev_row.body.get("text") or ""))
            if is_preceding:
                if item_eid not in seen_preceding:
                    seen_preceding.add(item_eid)
                    visible_full, _ = strip_inline_secret_sections(str(rev_row.body.get("text") or ""))
                    tail_sha = digest(visible_full[-8000:])
                    preceding_chapters.append(
                        {
                            "entity_id": item_eid,
                            "revision_id": rev_row.id,
                            "book_order": order_by_id.get(item_eid),
                            "tail_sha256": tail_sha,
                        }
                    )
                    packet_sources_meta.append(
                        {
                            "id": item_eid,
                            "revision": rev_row.id,
                            "version": f"{rev_row.scope_id}:{rev_row.version}",
                            "content_hash": c_hash,
                            "preceding": True,
                        }
                    )
            else:
                seen_explicit.add(item_eid)
                same_scope_sources.append(
                    {
                        "entity_id": item_eid,
                        "revision_id": rev_row.id,
                        "version": f"{rev_row.scope_id}:{rev_row.version}",
                        "content_hash": c_hash,
                        "role_projection": role_proj,
                    }
                )
                packet_sources_meta.append(
                    {
                        "id": item_eid,
                        "revision": rev_row.id,
                        "version": f"{rev_row.scope_id}:{rev_row.version}",
                        "content_hash": c_hash,
                        "readonly": True,
                    }
                )
                verified_same.add(item_eid)
            if item_eid not in entity_ids:
                entity_ids.append(item_eid)

    require(
        declared_sources <= verified_same and declared_commons <= verified_commons,
        "legacy_unverifiable_inputs",
        "该历史任务存在未冻结历史修订的来源，禁止续跑；请重新发起新任务",
        409,
    )

    frozen = {
        "schema": 1,
        "packet_epoch": 1,
        "target": target_meta,
        "same_scope_sources": same_scope_sources,
        "commons_refs": commons_refs_frozen,
        "preceding_chapters": preceding_chapters,
        "fingerprints": {
            "base_version": payload.get("base_version"),
            "book_order_digest": book_order_digest(ordered_chapters),
            "scope_config_digest": creation_scope_config_digest(scope.config),
            "policy_hash": payload.get("policy_hash") or POLICY_HASH,
            "capability_hash": CAPABILITY_HASH,
            "role_profile_version": ISOLATION_CAPABILITY_VERSION,
            "stage_role_map": dict(STAGE_ROLE_MAP),
            "model_route": ensure_job_route(model_route) if model_route else None,
        },
        "prompt_meta": {
            "objective_hash": digest(payload.get("objective") or ""),
            "guidance_hash": digest(payload.get("guidance") or ""),
            "beat_outline_hash": digest(payload.get("beat_outline") or ""),
            "next_position": legacy_packet.get("next_position", 0),
        },
    }
    packet_meta = {
        "entity_ids": entity_ids,
        "next_position": legacy_packet.get("next_position", 0),
        "sources": packet_sources_meta,
    }
    return frozen, packet_meta


async def audit_creation_job(
    service,
    scope,
    actions: set[str] | list[str],
    row: Job,
    *,
    check_drift: bool = False,
    runtime_settings=None,
) -> dict:
    """Single source of truth for real-time job provenance, secret permission, cross-scope revocation, and drift checks."""
    action_set = set(actions)
    payload = row.payload if isinstance(row.payload, dict) else {}
    result = row.result if isinstance(row.result, dict) else {}
    frozen = result.get("frozen_inputs")

    requires_secret = bool(payload.get("requires_secret"))
    revoked_commons_ids: list[str] = []
    drifted_code: str | None = None
    drifted_detail: str | None = None

    # --- Branch B: Pre-upgrade legacy job (no frozen_inputs) ---
    if not (isinstance(frozen, dict) and frozen.get("schema")):
        legacy_unverified = False
        if payload.get("base_version") is None:
            legacy_unverified = True

        legacy_packet = result.get("packet")
        if not isinstance(legacy_packet, dict) or not isinstance(legacy_packet.get("sources"), list):
            legacy_unverified = True

        # Trace target entity against its pinned historical `expected` revision (never live mutable revision alone)
        target_id = payload.get("entity_id")
        target_rev: Revision | None = None
        live_target_raw: dict | None = None
        if target_id:
            target_rev = await _find_revision_by_version(service, target_id, payload.get("expected"))
            if target_rev is None or not isinstance(target_rev.body, dict):
                legacy_unverified = True
            exists, sec, live_target_raw = await _entity_requires_secret_live(
                service, scope, target_id, pinned_revision_id=target_rev.id if target_rev else None
            )
            requires_secret |= sec
            if not exists:
                legacy_unverified = True
            if isinstance(legacy_packet, dict) and legacy_packet.get("current") is not None:
                if target_rev is None or (target_rev.body or {}).get("text") != legacy_packet.get("current"):
                    legacy_unverified = True
            if payload.get("selection_start") is not None and target_rev is not None:
                t_text = str((target_rev.body or {}).get("text") or "")
                s_start, s_end = payload.get("selection_start"), payload.get("selection_end")
                if not (isinstance(s_start, int) and isinstance(s_end, int) and 0 <= s_start < s_end <= len(t_text)):
                    legacy_unverified = True
                else:
                    try:
                        check_selection_not_in_secret_zone(t_text, s_start, s_end)
                    except DomainError:
                        legacy_unverified = True
        elif isinstance(legacy_packet, dict) and legacy_packet.get("current"):
            legacy_unverified = True

        # Trace all pinned source revisions inside legacy_packet["sources"]
        declared_sources = {str(x) for x in (payload.get("source_ids") or [])}
        seen_explicit_same: set[str] = set()
        verified_same_revs: dict[str, tuple[str, dict | None]] = {}
        verified_commons_revs: dict[tuple[str, str], str] = {}
        if isinstance(legacy_packet, dict) and isinstance(legacy_packet.get("sources"), list):
            for item in legacy_packet["sources"]:
                if not isinstance(item, dict) or not item.get("id") or not item.get("revision"):
                    legacy_unverified = True
                    continue
                item_eid = str(item["id"])
                item_rev = str(item["revision"])
                item_sid = item.get("scope_id")
                if item_sid and item_sid != row.scope_id:
                    ext_rev = await service.db.get(Revision, item_rev)
                    if (
                        ext_rev is None
                        or ext_rev.entity_id != item_eid
                        or not isinstance(ext_rev.body, dict)
                        or ext_rev.body.get("deleted")
                    ):
                        legacy_unverified = True
                    else:
                        verified_commons_revs[(str(item_sid), item_eid)] = item_rev
                        try:
                            await read_cross_scope_entity(
                                service, payload, item_sid, item_eid, revision_id=item_rev
                            )
                        except DomainError:
                            revoked_commons_ids.append(item_eid)
                else:
                    rev_row = await service.db.get(Revision, item_rev)
                    if (
                        rev_row is None
                        or rev_row.entity_id != item_eid
                        or not isinstance(rev_row.body, dict)
                        or rev_row.body.get("deleted")
                    ):
                        legacy_unverified = True
                    elif item.get("content_hash") and rev_row.content_hash != item.get("content_hash"):
                        legacy_unverified = True
                    else:
                        text_ok, is_preceding = _classify_and_verify_legacy_same_scope_source(
                            item,
                            rev_row,
                            declared_sources=declared_sources,
                            seen_explicit=seen_explicit_same,
                        )
                        if not text_ok:
                            legacy_unverified = True
                        else:
                            if not is_preceding:
                                seen_explicit_same.add(item_eid)
                            exists, sec, live_src = await _entity_requires_secret_live(
                                service, scope, item_eid, pinned_revision_id=item_rev
                            )
                            requires_secret |= sec
                            if not exists:
                                legacy_unverified = True
                            verified_same_revs[item_eid] = (item_rev, live_src)

        # Every declared same-scope source_id MUST have a verified historical Revision in legacy_packet["sources"]
        for eid in payload.get("source_ids") or []:
            exists, sec, _ = await _entity_requires_secret_live(service, scope, eid)
            requires_secret |= sec
            if not exists or str(eid) not in verified_same_revs:
                legacy_unverified = True

        # Every declared cross-scope commons_ref MUST have a verified historical Revision in legacy_packet["sources"]
        for ref in payload.get("commons_refs") or []:
            ref_sid = ref.get("scope_id") if isinstance(ref, dict) else None
            ref_eid = ref.get("entity_id") if isinstance(ref, dict) else None
            if not ref_sid or not ref_eid:
                legacy_unverified = True
                continue
            key_pair = (str(ref_sid), str(ref_eid))
            if key_pair not in verified_commons_revs:
                legacy_unverified = True
                # Still check live cross-scope access so revocation is also detected
                try:
                    await read_cross_scope_entity(service, payload, ref_sid, ref_eid, revision_id=None)
                except DomainError:
                    if str(ref_eid) not in revoked_commons_ids:
                        revoked_commons_ids.append(str(ref_eid))

        if any(result.get(k) for k in ("candidates", "plan", "draft")) and not isinstance(legacy_packet, dict):
            legacy_unverified = True

        if legacy_unverified:
            drifted_code = "legacy_unverifiable_inputs"
            drifted_detail = "该历史任务缺少可完整核实的冻结来源，禁止续跑或采用；请重新发起新任务"
        elif check_drift:
            if scope.version != payload.get("base_version"):
                drifted_code = "version_conflict"
                drifted_detail = "历史任务基线版本已变化，保留已有候选供比较，请重新发起新任务"
            elif target_rev is not None and live_target_raw is not None and live_target_raw.get("revision") != target_rev.id:
                drifted_code = "version_conflict"
                drifted_detail = "历史任务目标修订已漂移，保留已有候选供比较，请重新发起新任务"
            elif payload.get("policy_hash") != POLICY_HASH:
                drifted_code = "base_or_capability_drifted"
                drifted_detail = "评分策略已变化，请重新发起新任务"
            else:
                for pinned_rev_id, live_src in verified_same_revs.values():
                    if live_src is None or live_src.get("revision") != pinned_rev_id:
                        drifted_code = "version_conflict"
                        drifted_detail = "历史任务引用资料已变化，请重新发起新任务"
                        break

        same_scope_secret_denied = bool(requires_secret and "secret" not in action_set)
        return {
            "legacy_unverified": legacy_unverified,
            "requires_secret": requires_secret,
            "same_scope_secret_denied": same_scope_secret_denied,
            "revoked_commons_ids": sorted(set(revoked_commons_ids)),
            "has_cross_scope_revocation": bool(revoked_commons_ids),
            "drifted_code": drifted_code,
            "drifted_detail": drifted_detail,
        }

    # --- Branch A: Modern job with immutable frozen_inputs ---
    target_meta = frozen.get("target")
    same_scope_entries: list[tuple[str, str | None]] = []
    if isinstance(target_meta, dict) and target_meta.get("entity_id"):
        same_scope_entries.append((str(target_meta["entity_id"]), target_meta.get("revision_id")))
    for src in frozen.get("same_scope_sources") or []:
        if isinstance(src, dict) and src.get("entity_id"):
            same_scope_entries.append((str(src["entity_id"]), src.get("revision_id")))
    for pre in frozen.get("preceding_chapters") or []:
        if isinstance(pre, dict) and pre.get("entity_id"):
            same_scope_entries.append((str(pre["entity_id"]), pre.get("revision_id")))

    live_target_raw = None
    seen_eids: set[str] = set()
    for eid, rev_id in same_scope_entries:
        if eid in seen_eids:
            continue
        seen_eids.add(eid)
        exists, sec, live_raw = await _entity_requires_secret_live(service, scope, eid, pinned_revision_id=rev_id)
        requires_secret |= sec
        if isinstance(target_meta, dict) and eid == target_meta.get("entity_id"):
            live_target_raw = live_raw
        if not exists and check_drift and drifted_code is None:
            drifted_code = "version_conflict"
            drifted_detail = "创作引用的目标或资料对象已停用，保留已有候选供比较，请重新发起新任务"

    # Re-evaluate cross-scope commons_refs (even when actor holds `secret` on target scope!)
    for ref in frozen.get("commons_refs") or []:
        if not isinstance(ref, dict):
            continue
        ref_sid = ref.get("scope_id")
        ref_eid = ref.get("entity_id")
        ref_rev = ref.get("revision_id")
        if not ref_sid or not ref_eid:
            continue
        try:
            await read_cross_scope_entity(service, payload, ref_sid, ref_eid, revision_id=ref_rev)
        except DomainError:
            revoked_commons_ids.append(str(ref_eid))

    if check_drift and drifted_code is None:
        fp = frozen.get("fingerprints") if isinstance(frozen.get("fingerprints"), dict) else {}
        if scope.version != payload.get("base_version"):
            drifted_code = "version_conflict"
            drifted_detail = "创作基线或目标修订已变化，保留已有候选供比较，请重新发起新任务"
        elif (
            isinstance(target_meta, dict)
            and target_meta.get("revision_id")
            and live_target_raw is not None
            and live_target_raw.get("revision") != target_meta.get("revision_id")
        ):
            drifted_code = "version_conflict"
            drifted_detail = "目标修订已漂移，保留已有候选供比较，请重新发起新任务"
        elif fp.get("policy_hash") != POLICY_HASH or payload.get("policy_hash") != POLICY_HASH:
            drifted_code = "base_or_capability_drifted"
            drifted_detail = "评分策略已变化，保留已有候选供比较，请重新发起新任务"
        elif fp.get("capability_hash") and fp.get("capability_hash") != CAPABILITY_HASH:
            drifted_code = "base_or_capability_drifted"
            drifted_detail = "能力隔离契约已升级，保留已有候选供比较，请重新发起新任务"
        elif fp.get("scope_config_digest") and fp.get("scope_config_digest") != creation_scope_config_digest(
            scope.config
        ):
            drifted_code = "base_or_capability_drifted"
            drifted_detail = "范围创作配置（立书/市场/困境/单元/审评开关）已变化，保留已有候选供比较，请重新发起新任务"
        elif runtime_settings is not None and isinstance(result.get("runtime_flags"), dict):
            rf = result["runtime_flags"]
            cur_rc = bool(getattr(runtime_settings, "role_compiler_enabled", True))
            cur_ic = bool(getattr(runtime_settings, "independent_continuity", False))
            if "role_compiler_enabled" in rf and bool(rf["role_compiler_enabled"]) != cur_rc:
                drifted_code = "base_or_capability_drifted"
                drifted_detail = "角色编译开关已变化，保留已有候选供比较，请重新发起新任务"
            elif (
                "independent_continuity_default" in rf
                and bool(rf["independent_continuity_default"]) != cur_ic
            ):
                drifted_code = "base_or_capability_drifted"
                drifted_detail = "独立连续性审评默认开关已变化，保留已有候选供比较，请重新发起新任务"
        if drifted_code is None and fp.get("book_order_digest"):
            _, current_ordered = await _scope_volumes_and_chapters(service, scope)
            if book_order_digest(current_ordered) != fp["book_order_digest"]:
                drifted_code = "base_or_capability_drifted"
                drifted_detail = "全书卷章顺序已变化，保留已有候选供比较，请重新发起新任务"

    same_scope_secret_denied = bool(requires_secret and "secret" not in action_set)
    return {
        "legacy_unverified": False,
        "requires_secret": requires_secret,
        "same_scope_secret_denied": same_scope_secret_denied,
        "revoked_commons_ids": sorted(set(revoked_commons_ids)),
        "has_cross_scope_revocation": bool(revoked_commons_ids),
        "drifted_code": drifted_code,
        "drifted_detail": drifted_detail,
    }


async def audit_assessment_row(
    service,
    scope,
    actions: set[str] | list[str],
    row: Assessment,
) -> tuple[bool, dict]:
    """Real-time permission and cross-scope revocation gate for derived Assessment reads.

    Returns `(visible, projected_report)`. Untraceable legacy reports default to redacting sensitive content.
    """
    action_set = set(actions)
    report = row.report if isinstance(row.report, dict) else {}
    prov = report.get("provenance") if isinstance(report.get("provenance"), dict) else None
    job_id = report.get("job_id") or (prov.get("job_id") if prov else None)

    if isinstance(job_id, str) and job_id:
        job_row = await service.db.get(Job, job_id)
        if job_row is not None and job_row.scope_id == scope.id:
            if job_row.payload.get("requires_secret") and "secret" not in action_set:
                return False, {}
            audit = await audit_creation_job(service, scope, action_set, job_row, check_drift=False)
            if audit["same_scope_secret_denied"]:
                return False, {}
            if audit["has_cross_scope_revocation"]:
                return True, redact_assessment_report(
                    report, reason="source_revoked", clipped_source_ids=audit["revoked_commons_ids"]
                )
            if audit["legacy_unverified"]:
                return True, redact_assessment_report(report, reason="legacy_unverified")
            return True, report

    if prov is not None:
        requires_secret = bool(report.get("requires_secret"))
        same_entries: list[tuple[str, str | None]] = []
        if prov.get("entity_id"):
            same_entries.append((str(prov["entity_id"]), None))
        elif row.entity_id:
            same_entries.append((str(row.entity_id), None))
        for key in ("same_scope_sources", "preceding_chapters"):
            for item in prov.get(key) or []:
                if isinstance(item, dict) and item.get("entity_id"):
                    same_entries.append((str(item["entity_id"]), item.get("revision_id")))
        seen: set[str] = set()
        for eid, rev_id in same_entries:
            if eid in seen:
                continue
            seen.add(eid)
            _, sec, _ = await _entity_requires_secret_live(service, scope, eid, pinned_revision_id=rev_id)
            requires_secret |= sec
        if requires_secret and "secret" not in action_set:
            return False, {}
        revoked_ids: list[str] = []
        for ref in prov.get("commons_refs") or []:
            if not isinstance(ref, dict) or not ref.get("scope_id") or not ref.get("entity_id"):
                continue
            try:
                await read_cross_scope_entity(
                    service,
                    {"allowed_actions": sorted(action_set)},
                    ref["scope_id"],
                    ref["entity_id"],
                    revision_id=ref.get("revision_id"),
                )
            except DomainError:
                revoked_ids.append(str(ref["entity_id"]))
        if revoked_ids:
            return True, redact_assessment_report(
                report, reason="source_revoked", clipped_source_ids=revoked_ids
            )
        return True, report

    # Untraceable legacy Assessment row (no job_id and no provenance): enforce live entity secret check,
    # and hide sensitive report content by default.
    requires_secret = bool(report.get("requires_secret", True))
    if row.entity_id:
        _, sec, _ = await _entity_requires_secret_live(service, scope, row.entity_id)
        requires_secret |= sec
    if requires_secret and "secret" not in action_set:
        return False, {}
    return True, redact_assessment_report(report, reason="untraceable_legacy_report")


async def create_task(service, scope_id, value: CreationInput):
    scope, actions = await authorize(service.db, service.actor, scope_id, "assess", lock=True)
    if value.mode != "assess":
        await authorize(service.db, service.actor, scope_id, "edit")
    target = await service.entity(scope_id, value.entity_id) if value.entity_id else None
    payload = value.model_dump(mode="json")
    payload["kind"] = target["kind"] if target else value.kind
    if value.scheme == "P5":
        payload["content_scheme"] = creation_scheme(payload)
    require(value.mode != "assess" or target, "assessment_target", "单独评分需要已有内容对象")
    if value.delegation_id:
        require(
            not value.stages,
            "delegation_stages",
            "自动定稿托管须执行完整标准审评流程，不能与显式拆分工序同时传入",
        )
        await authorize(service.db, service.actor, scope_id, "adopt")
        require(
            value.mode == "create" and target,
            "delegation_target",
            "自动定稿须选择已有对象，单独评分不采用正文",
        )
        schemes = {value.scheme, creation_scheme(payload)}
        await checked_delegation(service, scope, value.delegation_id, value.entity_id, schemes)
    if value.selection_start is not None or value.selection_end is not None:
        require(
            target
            and value.selection_start is not None
            and value.selection_end is not None
            and 0 <= value.selection_start < value.selection_end <= len(target["text"]),
            "selection",
            "选段边界超出当前正文",
        )
        check_selection_not_in_secret_zone(target["text"], value.selection_start, value.selection_end)
    if value.stages:
        stored_outline = ""
        if target:
            stored_outline = str((target.get("data") or {}).get("beat_outline") or "")
        has_outline = bool(
            value.beat_outline.strip()
            or stored_outline.strip()
            or (target and str(target.get("text") or "").strip())
        )
        validate_stage_order(value.stages, has_outline=has_outline, has_current=target is not None)
    if value.stages or value.builtin_commons_ids or value.market_playbook_id:
        producer_guidance(payload, scope.config)
    requires_secret = "secret" in actions
    for source in value.source_ids:
        source_entity = await service.entity(scope_id, source)
        requires_secret |= bool(source_entity.get("secret"))
    for ref in value.commons_refs:
        # Read permission, including secret, is enforced by the same entity gate as this book.
        commons_entity = await read_cross_scope_entity(service, payload, ref.scope_id, ref.entity_id)
        requires_secret |= bool(commons_entity.get("secret"))
    payload.update(
        base_version=scope.version,
        policy_hash=POLICY_HASH,
        capability_hash=CAPABILITY_HASH,
        expected=target["version"] if target else None,
        requires_secret=requires_secret,
        allowed_actions=sorted(actions),
        credential_id=getattr(service.actor, "_credential_id", None),
    )
    frozen_inputs, packet_meta = await build_frozen_inputs(service, scope, payload, target=target)
    row = Job(
        scope_id=scope_id,
        actor_id=service.actor.id,
        kind="creation",
        payload=payload,
        progress={"stage": "prepare", "revisions": 0, "tokens": 0},
        result={"frozen_inputs": frozen_inputs, "packet": packet_meta},
    )
    service.db.add(row)
    await service.db.flush()
    return await service.serialize_job(row)


async def accept_task(service, scope_id, job_id, key, automatic=False):
    row = await service.job(scope_id, job_id, "adopt", lock=True)
    require(row.kind == "creation", "job_kind", "不是创作任务")
    require(row.payload.get("mode") != "assess", "assessment_only", "单独评分任务不产生待采用文本")
    if row.state == "applied":
        return row.result["receipt"]
    require(row.state in {"waiting", "qualified"}, "job_state", "任务尚未达到可选择状态", 409)
    candidates = row.result.get("candidates", [])
    index = row.result.get("selected", len(candidates) - 1)
    require(candidates and 0 <= index < len(candidates), "candidate", "没有可采用候选")
    candidate = candidates[index]
    require(
        candidate.get("second_evaluation", {}).get("verdict") not in {"blocked", "incomplete"},
        "hard_gate",
        "附加评价存在严重问题或缺证据，不能采用",
        409,
    )
    cont_eval_meta = candidate.get("continuity_evaluation")
    if isinstance(cont_eval_meta, dict):
        cont_meta_hard = (
            (cont_eval_meta.get("report") or {}).get("hard")
            if isinstance(cont_eval_meta.get("report"), dict)
            else cont_eval_meta.get("hard")
        )
        require(
            cont_eval_meta.get("verdict") == "pass" and cont_meta_hard == "pass",
            "hard_gate",
            "连续性硬伤未通过或结论待核，不能采用",
            409,
        )
    assessment = (
        await service.db.get(Assessment, candidate["assessment_id"]) if candidate.get("assessment_id") else None
    )
    continuity_row = (
        await service.db.get(Assessment, candidate["continuity_assessment_id"])
        if candidate.get("continuity_assessment_id")
        else None
    )
    scope, actions = await authorize(service.db, service.actor, scope_id, "adopt")
    audit = await audit_creation_job(service, scope, actions, row, check_drift=True)
    require(
        not audit["legacy_unverified"],
        "legacy_unverifiable_inputs",
        "该历史任务缺少可完整核实的冻结来源，禁止采用；请重新发起新任务",
        409,
    )
    require(
        not audit["same_scope_secret_denied"],
        "forbidden",
        "秘密内容权限已变化",
        403,
    )
    require(
        not audit["has_cross_scope_revocation"],
        "source_revoked",
        "跨范围引用权限已撤销，禁止采用衍生结果",
        403,
    )
    if audit["drifted_code"]:
        raise DomainError(audit["drifted_code"], audit["drifted_detail"] or "创作基线已变化", 409)
    require(
        scope.version == row.payload["base_version"],
        "version_conflict",
        "作者或其他任务已修改资料，需重新比较/复评",
        409,
    )
    stages = row.payload.get("stages") or []
    route_snap = ensure_job_route(row.result.get("model_route"))
    requires_second = bool(
        candidate.get("artifact") != "plan"
        and purpose_slot(route_snap, "judge_secondary").get("model_key")
    )
    requires_revision_p5 = bool(
        candidate.get("artifact") != "plan"
        and (
            row.payload.get("scheme") == "P5"
            or candidate.get("revised_prose")
            or ("revise" in stages and "judge" in stages and "write" not in stages)
        )
    )
    if assessment is None:
        # An explicit plan or unjudged draft can be accepted manually by the author, never when judge was requested or auto-adopting.
        require(
            not automatic
            and (
                candidate.get("artifact") == "plan"
                or (bool(stages) and "judge" not in stages)
            ),
            "hard_gate",
            "硬伤未通过或评分不完整，不能采用",
            409,
        )
    else:
        require(
            assessment.policy_hash == POLICY_HASH
            and assessment.verdict not in {"blocked", "incomplete"}
            and not candidate.get("disputed")
            and candidate.get("revision_evaluation", {}).get("verdict") not in {"blocked", "incomplete"},
            "hard_gate",
            "硬伤未通过或评分不完整，不能采用",
            409,
        )
        require(
            assessment.content_hash == digest(candidate["text"]), "stale_assessment", "候选与评分版本不一致", 409
        )
        requires_continuity = bool(
            candidate.get("artifact") != "plan"
            and (
                candidate.get("continuity_assessment_id")
                or candidate.get("continuity_evaluation")
                or (
                    row.payload.get("independent_continuity") is True
                    and is_chapter_target(row.payload.get("kind"))
                )
            )
        )
        if requires_continuity:
            cont_row_hard = (
                ((continuity_row.report or {}).get("report") or {}).get("hard")
                if continuity_row is not None and isinstance(continuity_row.report, dict)
                else None
            )
            require(
                continuity_row is not None
                and continuity_row.scheme == "continuity"
                and continuity_row.policy_hash == POLICY_HASH
                and continuity_row.content_hash == digest(candidate["text"])
                and continuity_row.verdict == "pass"
                and cont_row_hard == "pass",
                "hard_gate",
                "连续性硬伤未通过或结论待核，不能采用",
                409,
            )
        if candidate.get("artifact") != "plan":
            if requires_second:
                second_row = (
                    await service.db.get(Assessment, candidate["second_assessment_id"])
                    if candidate.get("second_assessment_id")
                    else None
                )
                require(
                    second_row is not None
                    and second_row.policy_hash == POLICY_HASH
                    and second_row.content_hash == digest(candidate["text"])
                    and second_row.verdict not in {"blocked", "incomplete"}
                    and not candidate.get("disputed"),
                    "hard_gate",
                    "缺少必需的第二评价或存在评价分歧，不能采用",
                    409,
                )
            if requires_revision_p5:
                rev_row = (
                    await service.db.get(Assessment, candidate["revision_assessment_id"])
                    if candidate.get("revision_assessment_id")
                    else None
                )
                require(
                    rev_row is not None
                    and rev_row.scheme == "P5"
                    and rev_row.policy_hash == POLICY_HASH
                    and rev_row.content_hash == digest(candidate["text"])
                    and rev_row.verdict not in {"blocked", "incomplete"},
                    "hard_gate",
                    "缺少必需的 P5 修订质量评价或存在硬伤，不能采用",
                    409,
                )
    require(
        not row.payload.get("requires_secret") or "secret" in actions, "forbidden", "秘密内容权限已变化", 403
    )
    if row.payload["scheme"] == "P1" and not stages:
        require(row.result.get("plan_valid"), "story_gate", "场景计划尚未通过故事审", 409)
    elif row.payload["scheme"] == "P1" and "judge_plan" in stages and assessment is not None:
        require(row.result.get("plan_valid"), "story_gate", "场景计划尚未通过故事审", 409)
    auto_decision = None
    if automatic:
        require(
            not stages and candidate.get("artifact") != "plan",
            "delegation_stages",
            "显式拆分工序或纯细纲候选不能自动采用",
            409,
        )
        require(assessment is not None and assessment.verdict == "qualified", "quality", "未达自动采用质量线")
        delegation, mode = await checked_delegation(
            service,
            scope,
            row.payload.get("delegation_id"),
            row.payload.get("entity_id"),
            {assessment.scheme, row.payload["scheme"]},
        )
        extra_reports = []
        if requires_second or candidate.get("second_evaluation") or candidate.get("second_assessment_id"):
            # Secondary identity is recorded on its immutable assessment, not inferred from UI configuration.
            second = (
                await service.db.get(Assessment, candidate.get("second_assessment_id"))
                if candidate.get("second_assessment_id")
                else None
            )
            require(
                second is not None
                and second.policy_hash == POLICY_HASH
                and second.content_hash == digest(candidate["text"])
                and second.verdict == "qualified"
                and not candidate.get("disputed"),
                "quality",
                "第二评价尚未达到自动采用质量线",
                409,
            )
            extra_reports.append((second.scheme, second.evaluator))
        if requires_revision_p5 or candidate.get("revision_assessment_id"):
            revision_report = (
                await service.db.get(Assessment, candidate["revision_assessment_id"])
                if candidate.get("revision_assessment_id")
                else None
            )
            require(
                revision_report is not None
                and revision_report.scheme == "P5"
                and revision_report.policy_hash == POLICY_HASH
                and revision_report.content_hash == digest(candidate["text"])
                and revision_report.verdict == "qualified",
                "calibration",
                "修订执行质量尚未达标",
                409,
            )
            extra_reports.append((revision_report.scheme, revision_report.evaluator))
        if mode == "calibrated":
            for checked_scheme, evaluator in [(assessment.scheme, assessment.evaluator), *extra_reports]:
                trusted = await service.db.scalar(
                    select(Calibration.id).where(
                        Calibration.scope_id == scope_id,
                        Calibration.policy_hash == POLICY_HASH,
                        Calibration.scheme == checked_scheme,
                        Calibration.evaluator == evaluator,
                        Calibration.active.is_(True),
                    )
                )
                require(trusted, "calibration", "当前方案或附加评价器尚未校准，保留作者审核", 409)
        target = await service.entity(scope_id, row.payload["entity_id"])
        chapter_book_order = 99
        if target.get("kind") in {"chapter", "章节"}:
            _, ordered_chapters = await _scope_volumes_and_chapters(service, scope)
            matched = next((c for c in ordered_chapters if c["id"] == target["id"]), None)
            chapter_book_order = matched["book_order"] if matched else 99
        require(
            not target.get("data", {}).get("key_chapter") and chapter_book_order > 3,
            "key_chapter",
            "关键章保留作者版本选择",
            409,
        )
        delegation.remaining -= 1
        auto_decision = {
            "delegation_id": delegation.id,
            "mode": mode,
            "calibration": "verified" if mode == "calibrated" else "unverified",
            "policy_hash": POLICY_HASH,
            "note": delegation.authorization.get("note", ""),
        }
    operations = []
    entity_id = row.payload.get("entity_id") or row.result.setdefault("new_entity_id", uid())
    target_body = (
        await service.entity(scope_id, row.payload["entity_id"]) if row.payload.get("entity_id") else None
    )
    effective_kind = (target_body or {}).get("kind") or row.payload.get("kind")
    plan_into_chapter = candidate.get("artifact") == "plan" and effective_kind in {"chapter", "章节"}
    plan_into_outline = candidate.get("artifact") == "plan" and effective_kind in {
        "outline",
        "大纲",
        "细纲",
        "主线",
        "支线",
        "剧情",
    }
    if plan_into_chapter:
        if row.payload.get("entity_id"):
            # Keep the chapter prose. The adopted outline lives in beat_outline.
            operations.append(
                {
                    "op": "update",
                    "entity_id": entity_id,
                    "expected": row.payload["expected"],
                    "data": {"beat_outline": candidate["text"]},
                }
            )
        else:
            _, ordered_chapters = await _scope_volumes_and_chapters(service, scope)
            loose_positions = [
                int((c.get("data") or {}).get("position", 0))
                for c in ordered_chapters
                if not (c.get("data") or {}).get("parent_id")
                and isinstance((c.get("data") or {}).get("position", 0), int)
                and not isinstance((c.get("data") or {}).get("position", 0), bool)
            ]
            next_pos = (max(loose_positions) + 1) if loose_positions else 0
            operations.append(
                {
                    "op": "create",
                    "entity_id": entity_id,
                    "kind": row.payload["kind"],
                    "name": row.payload["name"],
                    "text": "",
                    "data": {
                        **candidate.get("data", {}),
                        "status": (candidate.get("data") or {}).get("status") or "draft",
                        "position": next_pos,
                        "beat_outline": candidate["text"],
                    },
                }
            )
    elif row.payload.get("entity_id"):
        extra_data = dict(candidate.get("data", {}))
        if plan_into_outline:
            extra_data.setdefault("beat_outline", candidate["text"])
        operations.append(
            {
                "op": "update",
                "entity_id": entity_id,
                "expected": row.payload["expected"],
                "text": candidate["text"],
                "data": extra_data,
            }
        )
    else:
        extra_data = dict(candidate.get("data", {}))
        if plan_into_outline:
            extra_data.setdefault("beat_outline", candidate["text"])
        operations.append(
            {
                "op": "create",
                "entity_id": entity_id,
                "kind": row.payload["kind"],
                "name": row.payload["name"],
                "text": candidate["text"],
                "data": extra_data,
            }
        )
    frozen_inputs = row.result.get("frozen_inputs") if isinstance(row.result, dict) else None
    frozen_ids: set[str] = set()
    if isinstance(frozen_inputs, dict):
        for s in frozen_inputs.get("same_scope_sources") or []:
            if isinstance(s, dict) and s.get("entity_id"):
                frozen_ids.add(str(s["entity_id"]))
        for p in frozen_inputs.get("preceding_chapters") or []:
            if isinstance(p, dict) and p.get("entity_id"):
                frozen_ids.add(str(p["entity_id"]))
    allowed = set(row.result.get("packet", {}).get("entity_ids", [])) | frozen_ids | {entity_id}
    pending = []
    claim_rows = [] if plan_into_chapter else candidate.get("claims", [])[:100]
    for claim in claim_rows:
        quote = claim.get("quote", "")
        if not quote or quote not in candidate["text"] or claim.get("object_id") not in allowed | {None}:
            pending.append({"claim": claim, "reason": "证据不足或身份尚未解析"})
            continue
        category = claim.get("category", "fact")
        if row.payload["scheme"] == "P2" or candidate.get("artifact") == "plan":
            category = "plan"
        if category not in {"fact", "relation", "belief", "plan", "reveal"}:
            pending.append({"claim": claim, "reason": "类别需要确认"})
            continue
        operations.append(
            {
                "op": "fact",
                "entity_id": entity_id,
                "fact": {
                    "predicate": claim.get("predicate", "mentioned"),
                    "category": category,
                    "value": claim.get("value", {}),
                    "object_id": claim.get("object_id"),
                    "chapter_id": entity_id if row.payload["kind"] in {"chapter", "章节"} else None,
                    "source": {"kind": "text", "entity_id": entity_id, "revision": "$change", "quote": quote},
                },
            }
        )
    change = await service.create_change(
        scope_id,
        ChangeInput(
            title="采用创作成果：" + row.payload["name"], base_version=scope.version, operations=operations
        ),
    )
    result = await service.adopt(
        scope_id,
        change["id"],
        key,
        receipt_extra={"entity_id": entity_id},
    )
    if continuity_row is not None:
        service.db.add(
            Assessment(
                scope_id=scope_id,
                actor_id=service.actor.id,
                entity_id=entity_id,
                content_hash=continuity_row.content_hash,
                dependency_version=result["version"],
                scheme=continuity_row.scheme,
                policy_hash=continuity_row.policy_hash,
                evaluator=continuity_row.evaluator,
                report={
                    **continuity_row.report,
                    "applied_from": continuity_row.id,
                    "job_id": (continuity_row.report or {}).get("job_id") or row.id,
                },
                score=None,
                verdict=continuity_row.verdict,
            )
        )
    if assessment is not None:
        service.db.add(
            Assessment(
                scope_id=scope_id,
                actor_id=service.actor.id,
                entity_id=entity_id,
                content_hash=assessment.content_hash,
                dependency_version=result["version"],
                scheme=assessment.scheme,
                policy_hash=assessment.policy_hash,
                evaluator=assessment.evaluator,
                report={
                    **assessment.report,
                    "applied_from": assessment.id,
                    "job_id": (assessment.report or {}).get("job_id") or row.id,
                },
                score=assessment.score,
                verdict=assessment.verdict,
            )
        )
    row.state = "applied"
    row.updated_at = utcnow()
    row.result = {
        **row.result,
        "new_entity_id": entity_id,
        "receipt": result,
        "pending_claims": pending,
        "author_plan_adopted": candidate.get("artifact") == "plan" and assessment is None,
        "author_quality_override": False if assessment is None else assessment.verdict != "qualified",
        "automatic_adoption": auto_decision,
    }
    if auto_decision:
        service.db.add(
            Audit(
                scope_id=scope_id,
                actor_id=service.actor.id,
                action="creation.auto_adopt",
                version=result["version"],
                detail={"job_id": row.id, **auto_decision},
            )
        )
    return result
