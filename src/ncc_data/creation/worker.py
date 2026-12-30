"""Durable orchestration: external calls outside transactions, every continuation fenced."""

import asyncio
import copy
import os
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import and_, or_, select

from ncc_data.application.knowledge.workspace_sync import (
    project_plight_for_view,
    project_three_ledgers_for_view,
    project_units_for_view,
)
from ncc_data.application.model_settings import snapshot_model_route
from ncc_data.application.security import authorize
from ncc_data.application.service import Service
from ncc_data.creation.gateway import ChatProvider
from ncc_data.creation.isolation import (
    CAPABILITY_HASH,
    FORESHADOW_KINDS,
    OUTLINE_KINDS,
    PROSE_JUDGE_STAGES,
    RESTRICTED_PROSE_STAGES,
    check_selection_not_in_secret_zone,
    collect_isolation_canaries,
    filter_source_entity_for_stage,
    is_chapter_target,
    is_isolated_evaluation_verified,
    merge_selection_text,
    sanitize_current_data_for_stage,
    sanitize_producer_guidance_for_stage,
    sanitize_properties_for_stage,
    sanitize_revision_directives,
    stamp_isolated_evaluation,
    strip_inline_secret_sections,
    strip_name_secret_suffix,
    verify_candidate_selection_slice,
    verify_outbound_bytes,
    verify_selection_baseline,
)
from ncc_data.creation.model_route import ensure_job_route, materialize_one, purpose_slot
from ncc_data.creation.scoring import disagreement, evaluate, evaluate_continuity
from ncc_data.creation.worker_stages import (
    _append_draft_candidate,
    _append_judged_candidate,
    _append_plan_candidate,
    _apply_explicit,
    _needs_revision_judge,
    _scope_volumes_and_chapters,
    _studio_inputs,
    accept_task,
    audit_creation_job,
    begin_explicit_stage,
    checked_delegation,
    create_task,
    explicit_transition,
    read_cross_scope_entity,
    reconstruct_verified_legacy_frozen_inputs,
    validate_stage_order,
)
from ncc_data.domain.contracts import ChangeInput, CreationInput
from ncc_data.domain.creation import creation_scheme
from ncc_data.domain.definitions import SYSTEM_SCOPE
from ncc_data.domain.studio_catalog import producer_guidance
from ncc_data.persistence.models import (
    Assessment,
    ImportRun,
    Job,
    Revision,
    Scope,
    User,
    uid,
    utcnow,
)
from ncc_shared.capabilities import match_domain_cards_for_role
from ncc_shared.craft import CraftEngine
from ncc_shared.errors import DomainError, require
from ncc_shared.quality.mechanical import run_mechanical_precheck
from ncc_shared.quality.policy import POLICY, POLICY_HASH
from ncc_shared.serialization import digest

__all__ = [
    "ChangeInput",
    "CreationInput",
    "Worker",
    "_append_draft_candidate",
    "_append_judged_candidate",
    "_append_plan_candidate",
    "_apply_explicit",
    "_needs_revision_judge",
    "_scope_volumes_and_chapters",
    "_studio_inputs",
    "accept_task",
    "begin_explicit_stage",
    "checked_delegation",
    "create_task",
    "explicit_transition",
    "validate_stage_order",
]


class Worker:
    def __init__(
        self, factory, settings, provider=None, *, actor_ids=None, scope_ids=None, job_ids=None
    ):
        self.factory, self.settings = factory, settings
        self.provider = provider or ChatProvider(settings)
        self.actor_ids = set(actor_ids) if actor_ids is not None else None
        self.scope_ids = set(scope_ids) if scope_ids is not None else None
        self.job_ids = set(job_ids) if job_ids is not None else None

    async def claim(self, *, job_id=None):
        async with self.factory() as db, db.begin():
            now = utcnow()
            allowed_actors = (
                self.actor_ids
                if self.actor_ids is not None
                else getattr(self.factory, "_test_actor_ids", None)
            )
            stmt = select(Job).where(
                Job.cancel_requested.is_(False),
                Job.attempts < 3,
                or_(Job.state == "queued", and_(Job.state == "running", Job.lease_until < now)),
            )
            if job_id is not None:
                stmt = stmt.where(Job.id == job_id)
            elif self.job_ids is not None:
                stmt = stmt.where(Job.id.in_(self.job_ids))
            if allowed_actors is not None:
                stmt = stmt.where(Job.actor_id.in_(allowed_actors))
            if self.scope_ids is not None:
                stmt = stmt.where(Job.scope_id.in_(self.scope_ids))
            row = await db.scalar(stmt.order_by(Job.created_at).with_for_update(skip_locked=True).limit(1))
            if not row:
                return None
            row.state, row.lease_token, row.lease_until = "running", uid(), now + timedelta(minutes=10)
            row.attempts += 1
            row.updated_at = now
            return row.id, row.lease_token

    async def fenced(self, db, job_id, token):
        row = await db.scalar(
            select(Job).where(Job.id == job_id).with_for_update().execution_options(populate_existing=True)
        )
        require(
            row
            and row.lease_token == token
            and row.state == "running"
            and not row.cancel_requested
            and row.lease_until > utcnow(),
            "lease_lost",
            "任务已暂停、撤销或由其他执行者接管",
            409,
        )
        actor = await db.get(User, row.actor_id)
        require(actor and actor.active, "actor_revoked", "任务操作者已失效", 403)
        if row.payload.get("allowed_actions") is not None:
            actor._access_scope, actor._access_actions = row.scope_id, set(row.payload["allowed_actions"])
        if row.payload.get("credential_id"):
            from ncc_data.persistence.models import Session

            credential = await db.get(Session, row.payload["credential_id"])
            require(
                credential and not credential.revoked and credential.expires_at > utcnow(),
                "credential_revoked",
                "任务凭据已撤销",
                403,
            )
        required_action = (
            "export"
            if row.kind == "export"
            else "assess"
            if row.kind == "creation" and row.payload.get("mode") == "assess"
            else "edit"
        )
        _, actions = await authorize(db, actor, row.scope_id, required_action)
        if row.kind == "creation":
            await authorize(db, actor, row.scope_id, "assess")
        require(
            not row.payload.get("requires_secret") or "secret" in actions,
            "permission_revoked",
            "任务所需秘密内容权限已撤销",
            403,
        )
        row.lease_until, row.updated_at = utcnow() + timedelta(minutes=10), utcnow()
        return row, Service(db, actor)

    async def run_once(self, *, job_id=None):
        claimed = await self.claim(job_id=job_id)
        if not claimed:
            return False
        job_id, token = claimed
        self.last_usage = None
        try:
            async with self.factory() as db, db.begin():
                row, service = await self.fenced(db, job_id, token)
                kind = row.kind
                if kind == "index":
                    row.result = {
                        "covered_version": row.payload["version"],
                        "note": "事务写入已维护当前检索投影",
                    }
                    row.state = "succeeded"
                    row.lease_token, row.lease_until, row.updated_at = None, None, utcnow()
                elif kind == "export":
                    fmt = row.payload["format"]
                    if fmt in {"manuscript_md", "txt", "epub"}:
                        data, media_type, _, filename, meta = await service.export_manuscript(
                            row.scope_id,
                            row.payload["version"],
                            fmt,
                            volume_id=row.payload.get("volume_id"),
                            only_done=bool(row.payload.get("only_done")),
                            author=row.payload.get("author") or "",
                        )
                        uploaded = await service.upload(
                            row.scope_id,
                            filename,
                            media_type,
                            data,
                            purpose="export",
                            limit=256 * 1024 * 1024,
                            requires_secret=False,
                        )
                        result = {**uploaded, **meta}
                    else:
                        data, media_type, ext = await service.export_bytes(
                            row.scope_id, row.payload["version"], fmt
                        )
                        result = await service.upload(
                            row.scope_id,
                            f"ncc-export-v{row.payload['version']}.{ext}",
                            media_type,
                            data,
                            purpose="export",
                            limit=256 * 1024 * 1024,
                        )
                    row.result, row.state = result, "succeeded"
                    row.lease_token, row.lease_until, row.updated_at = None, None, utcnow()
                elif kind == "import":
                    await self.import_batch(db, row, service)
                elif kind != "creation":
                    raise DomainError("job_kind", "未知任务类型")
            if kind == "creation":
                await self.creation(job_id, token)
        except DomainError as exc:
            async with self.factory() as db, db.begin():
                row = await db.get(Job, job_id)
                if row and row.lease_token == token and row.state == "running":
                    self.account_usage(row)
                    row.state = "waiting" if exc.status in {403, 409, 422} else "failed"
                    next_result = {**row.result, "error": {"code": exc.code, "detail": exc.detail}}
                    if isinstance(exc.extra, dict) and exc.extra.get("clipped_source_ids"):
                        next_result["clipped_source_ids"] = sorted(
                            set([*(next_result.get("clipped_source_ids") or []), *exc.extra["clipped_source_ids"]])
                        )
                    row.result = next_result
                    row.lease_token, row.lease_until = None, None
                    row.updated_at = utcnow()
        except Exception:
            async with self.factory() as db, db.begin():
                row = await db.get(Job, job_id)
                if row and row.lease_token == token and row.state == "running":
                    self.account_usage(row)
                    row.state = "failed"
                    row.result = {
                        **row.result,
                        "error": {
                            "code": "worker_failure",
                            "detail": "任务失败，原件和已提交回执保留；请检查受控运行日志",
                        },
                    }
                    row.lease_token, row.lease_until = None, None
                    row.updated_at = utcnow()
        return True

    async def run_job(self, job_id: str) -> bool:
        return await self.run_once(job_id=job_id)

    def account_usage(self, row):
        entry = getattr(self, "last_usage", None)
        if entry and entry[0] == row.id and row.progress.get("usage_id") != entry[1]:
            row.progress = {
                **row.progress,
                "tokens": row.progress.get("tokens", 0) + entry[2]["tokens"],
                "usage_id": entry[1],
                "usage_kind": entry[2]["kind"],
            }

    async def import_batch(self, db, row, service):
        imported = await db.get(ImportRun, row.payload["import_id"])
        info = await service.scope_info(row.scope_id)
        require(
            info["version"] == row.payload["expected_version"],
            "version_conflict",
            "批次间内容变化，暂停导入以重新对账",
            409,
        )
        start = row.progress["committed"]
        batch_index = row.progress.get("batch", 0)
        operations = imported.plan["batches"][batch_index]
        change = await service.create_change(
            row.scope_id,
            ChangeInput(
                title=f"导入{imported.id}/{start}", base_version=info["version"], operations=operations
            ),
        )
        receipt = await service.adopt(row.scope_id, change["id"], f"import:{imported.id}:{start}")
        end = start + len(operations)
        row.progress = {**row.progress, "committed": end, "batch": batch_index + 1}
        row.payload = {**row.payload, "expected_version": receipt["version"]}
        row.result = {**row.result, "last_receipt": receipt, "unmapped_retained": imported.plan["warnings"]}
        row.state = "succeeded" if end == len(imported.plan["rows"]) else "queued"
        if row.state == "queued":
            row.attempts = 0
        row.lease_token, row.lease_until, row.updated_at = None, None, utcnow()
        imported.state = row.state

    async def _read_cross_scope_source(self, service, payload, scope_id, entity_id, revision_id=None):
        return await read_cross_scope_entity(service, payload, scope_id, entity_id, revision_id=revision_id)

    async def _load_scope_isolation_context(self, service, scope, ordered_chapters, cutoff_order, target_kind):
        """Load foreshadow entities & future outline markers from the scope for the pre-send byte gate."""
        book_orders = {c["id"]: c["book_order"] for c in ordered_chapters}
        written_chapter_ids = {c["id"] for c in ordered_chapters if (c.get("text") or "").strip()}
        stmt = (await service.revision_query(scope)).where(
            Revision.body["deleted"].as_boolean().is_(False),
            Revision.body["kind"].astext.in_(list(FORESHADOW_KINDS | OUTLINE_KINDS)),
        )
        rows = (await service.db.scalars(stmt.order_by(Revision.entity_id))).all()
        foreshadows: list[dict] = []
        future_outline_texts: list[str] = []
        for r in rows:
            body = r.body or {}
            kind = str(body.get("kind") or "").strip()
            entry = {
                "id": r.entity_id,
                "kind": kind,
                "name": body.get("name") or "",
                "text": body.get("text") or "",
                "data": body.get("data") or {},
                "deleted": bool(body.get("deleted")),
            }
            if kind in FORESHADOW_KINDS:
                foreshadows.append(entry)
            if kind in OUTLINE_KINDS and is_chapter_target(target_kind):
                for snippet in (entry["name"], entry["text"]):
                    if isinstance(snippet, str) and len(snippet.strip()) >= 4:
                        future_outline_texts.append(snippet.strip())
        if is_chapter_target(target_kind) and cutoff_order is not None:
            for ch in ordered_chapters:
                if (ch.get("book_order") or 0) > cutoff_order:
                    for snippet in (ch.get("name") or "", ch.get("text") or ""):
                        if isinstance(snippet, str) and len(snippet.strip()) >= 4:
                            future_outline_texts.append(snippet.strip())
                    bo = str((ch.get("data") or {}).get("beat_outline") or "").strip()
                    if len(bo) >= 4:
                        future_outline_texts.append(bo)
        return book_orders, written_chapter_ids, foreshadows, future_outline_texts

    async def _materialize_stage_sources(
        self,
        service,
        scope,
        row,
        frozen: dict,
        *,
        stage: str,
        target_kind: str,
        cutoff_order: int | None,
        book_orders: dict[str, int],
        written_chapter_ids: set[str],
    ) -> tuple[list[dict], list[str], dict]:
        """Re-materialize pinned same-scope, cross-scope, and preceding sources with stage whitelist redaction."""
        model_sources: list[dict] = []
        clipped: list[str] = []
        stats = {"stripped_secret_fields": 0, "stripped_inline_sections": 0, "clipped_future_sources": 0}
        def_cache: dict[str, dict] = {}

        async def _props_for_kind(kind_name: str) -> dict:
            if kind_name not in def_cache:
                try:
                    defn = await service.definition(scope, kind_name)
                    def_cache[kind_name] = (defn.spec or {}).get("properties") or {}
                except DomainError:
                    def_cache[kind_name] = {}
            return def_cache[kind_name]

        # 1. Explicit same_scope_sources (from pinned revision_id, checked against live entity)
        for entry in frozen.get("same_scope_sources") or []:
            eid = entry.get("entity_id")
            rev_id = entry.get("revision_id")
            if not eid:
                continue
            try:
                raw_live = await service.raw_entity(scope, eid)
                if raw_live.get("deleted"):
                    continue
                pinned = await service.revision(scope.id, eid, rev_id) if rev_id else await service.entity(scope.id, eid)
                # Ensure live secret flag is respected even if pinned revision was non-secret
                if raw_live.get("secret"):
                    pinned = {**pinned, "secret": True}
            except DomainError:
                continue
            props = await _props_for_kind(str(pinned.get("kind") or ""))
            filtered = filter_source_entity_for_stage(
                pinned,
                stage=stage,
                target_kind=target_kind,
                cutoff_order=cutoff_order,
                book_orders=book_orders,
                written_chapter_ids=written_chapter_ids,
                spec_properties=props,
            )
            if filtered is None:
                stats["clipped_future_sources"] += 1
                continue
            raw_pinned_text = str(pinned.get("text") or "")
            if filtered.get("text") != raw_pinned_text[:16000]:
                stats["stripped_inline_sections"] += 1
            model_sources.append(filtered)

        # 2. Cross-scope commons_refs (live permission + latest Definition + pinned revision)
        for ref in frozen.get("commons_refs") or []:
            ref_sid = ref.get("scope_id")
            ref_eid = ref.get("entity_id")
            ref_rev = ref.get("revision_id")
            if not ref_sid or not ref_eid:
                continue
            try:
                obj = await self._read_cross_scope_source(
                    service, row.payload, ref_sid, ref_eid, revision_id=ref_rev
                )
            except DomainError:
                clipped.append(str(ref_eid))
                continue
            spec_props = (obj.get("definition_spec") or {}).get("properties") or {}
            filtered = filter_source_entity_for_stage(
                obj,
                stage=stage,
                target_kind=target_kind,
                cutoff_order=None,  # cross-scope commons cards are not chapter-ordered in target book
                book_orders=book_orders,
                written_chapter_ids=written_chapter_ids,
                spec_properties=spec_props,
            )
            if filtered is None:
                stats["stripped_secret_fields"] += 1
                continue
            filtered["scope_id"] = ref_sid
            filtered["readonly"] = True
            filtered["content_hash"] = ref.get("content_hash") or obj.get("content_hash")
            model_sources.append(filtered)

        # 3. Preceding chapters (strictly before target chapter; empty for chapter 1)
        if cutoff_order is None or cutoff_order > 1:
            for pre in frozen.get("preceding_chapters") or []:
                eid = pre.get("entity_id")
                rev_id = pre.get("revision_id")
                if not eid:
                    continue
                if cutoff_order is not None and pre.get("book_order") is not None and pre["book_order"] >= cutoff_order:
                    stats["clipped_future_sources"] += 1
                    continue
                try:
                    raw_live = await service.raw_entity(scope, eid)
                    if raw_live.get("deleted") or raw_live.get("secret"):
                        continue
                    pinned = await service.revision(scope.id, eid, rev_id) if rev_id else await service.entity(scope.id, eid)
                except DomainError:
                    continue
                full_text = pinned.get("text") or ""
                if stage in RESTRICTED_PROSE_STAGES or stage in PROSE_JUDGE_STAGES:
                    full_text, stripped = strip_inline_secret_sections(full_text)
                    if stripped:
                        stats["stripped_inline_sections"] += 1
                tail_text = full_text[-8000:]
                ch_name = str(pinned.get("name") or "")
                if stage in RESTRICTED_PROSE_STAGES or stage in PROSE_JUDGE_STAGES:
                    ch_name, _ = strip_name_secret_suffix(ch_name)
                model_sources.append(
                    {
                        "id": eid,
                        "revision": pinned.get("revision"),
                        "name": ch_name,
                        "text": tail_text,
                    }
                )

        return model_sources, clipped, stats

    def _should_run_independent_continuity(
        self,
        row,
        scope_config: dict | None,
        *,
        target_kind: str,
        cutoff_order: int | None,
        is_key_chapter: bool,
        has_payoff: bool,
    ) -> bool:
        if not is_chapter_target(target_kind):
            return False
        explicit = (row.payload or {}).get("independent_continuity")
        if explicit is True:
            return True
        if explicit is False:
            return False
        review_cfg = (scope_config or {}).get("studio_review") if isinstance(scope_config, dict) else None
        mode = str((review_cfg or {}).get("independent_continuity") or "off").strip().lower()
        if mode == "always":
            return True
        if mode == "auto":
            return bool(
                (cutoff_order is not None and cutoff_order <= 3)
                or is_key_chapter
                or has_payoff
            )
        return bool(getattr(self.settings, "independent_continuity", False))

    async def _load_stage_ledger_context(
        self,
        service,
        scope,
        actions,
        *,
        stage: str,
        cutoff_order: int | None,
        book_orders: dict[str, int],
    ) -> dict:
        """Build authorized temporal context (contract, plight, units, three ledgers) for planning/review stages."""
        if stage in RESTRICTED_PROSE_STAGES:
            return {}
        cfg = scope.config if isinstance(scope.config, dict) else {}
        ctx: dict = {}
        founding = cfg.get("founding") or cfg.get("studio_founding")
        if isinstance(founding, dict):
            contract_ctx: dict = {}
            for k in ("contract_main", "contract_extras", "contract_audience", "poison_lines"):
                v = founding.get(k)
                if v:
                    contract_ctx[k] = copy.deepcopy(v)
            if contract_ctx:
                ctx["contract_context"] = contract_ctx

        view_role = "author" if stage in {"plan", "judge_plan"} else "continuity"
        plight_view = project_plight_for_view(
            cfg.get("studio_plight"),
            role=view_role,
            cutoff_order=cutoff_order,
            book_orders=book_orders,
        )
        if plight_view.get("current"):
            ctx["plight_context"] = plight_view["current"]

        units_view = project_units_for_view(
            cfg.get("studio_units"),
            role=view_role,
            cutoff_order=cutoff_order,
            book_orders=book_orders,
        )
        if units_view:
            ctx["unit_context"] = units_view[-1]

        raw_ledgers, secret_names = await service.load_three_ledgers_and_secrets(scope)
        if raw_ledgers:
            projected = project_three_ledgers_for_view(
                raw_ledgers,
                role=view_role,
                actions=actions,
                cutoff_order=cutoff_order,
                secret_entity_names=secret_names,
            )
            if projected["facts"] or projected["knowledge"] or projected["events"]:
                ctx["ledger_context"] = {
                    "facts": projected["facts"][:30],
                    "knowledge": projected["knowledge"][:20],
                    "events": projected["events"][-20:],
                }
        return ctx

    async def _read_pinned_target(self, service, scope, frozen: dict) -> tuple[dict | None, str]:
        """Read immutable pinned target revision from DB and verify content_hash (+ selection_sha256)."""
        t_meta = frozen.get("target")
        if not isinstance(t_meta, dict) or not t_meta.get("entity_id"):
            return None, ""
        pinned = await service.revision(scope.id, t_meta["entity_id"], t_meta["revision_id"])
        original_text = pinned.get("text") or ""
        if t_meta.get("selection_start") is not None:
            verify_selection_baseline(
                original_text,
                expected_content_hash=t_meta["content_hash"],
                selection_start=t_meta["selection_start"],
                selection_end=t_meta["selection_end"],
                expected_selection_sha256=t_meta["selection_sha256"],
            )
            check_selection_not_in_secret_zone(
                original_text,
                t_meta["selection_start"],
                t_meta["selection_end"],
            )
        elif t_meta.get("content_hash"):
            require(
                digest(original_text) == t_meta["content_hash"],
                "selection_baseline_corrupted",
                "固定目标修订原文哈希不匹配，已终止执行",
                409,
            )
        return pinned, original_text

    async def creation(self, job_id, token):
        while True:
            async with self.factory() as db, db.begin():
                row, service = await self.fenced(db, job_id, token)
                scope, actions = await authorize(
                    db,
                    service.actor,
                    row.scope_id,
                    "assess" if row.payload.get("mode") == "assess" else "edit",
                )
                audit = await audit_creation_job(
                    service, scope, actions, row, check_drift=True, runtime_settings=self.settings
                )
                require(
                    not audit["legacy_unverified"],
                    "legacy_unverifiable_inputs",
                    "该历史任务缺少可完整核实的冻结来源，禁止续跑；请重新发起新任务",
                    409,
                )
                require(
                    not audit["same_scope_secret_denied"],
                    "forbidden",
                    "输入秘密权限已变化",
                    403,
                )
                if audit["has_cross_scope_revocation"]:
                    raise DomainError(
                        "source_revoked",
                        "跨范围引用权限已撤销，禁止按旧快照续跑；请重新发起新任务",
                        409,
                        clipped_source_ids=audit["revoked_commons_ids"],
                    )
                if audit["drifted_code"]:
                    raise DomainError(audit["drifted_code"], audit["drifted_detail"] or "创作基线已变化", 409)
                require(
                    row.payload["policy_hash"] == POLICY_HASH,
                    "policy_changed",
                    "评分策略已更新，请重新发起",
                    409,
                )
                progress, result = dict(row.progress), copy.deepcopy(row.result)
                if "model_route" not in result:
                    result["model_route"] = await snapshot_model_route(db, self.settings)
                result["model_route"] = ensure_job_route(result["model_route"])
                if "runtime_flags" not in result:
                    result["runtime_flags"] = {
                        "role_compiler_enabled": bool(getattr(self.settings, "role_compiler_enabled", True)),
                        "independent_continuity_default": bool(
                            getattr(self.settings, "independent_continuity", False)
                        ),
                    }
                if "frozen_inputs" not in result:
                    frozen, packet_meta = await reconstruct_verified_legacy_frozen_inputs(
                        service, scope, row.payload, result.get("packet"), model_route=result["model_route"]
                    )
                    result["frozen_inputs"] = frozen
                    result["packet"] = packet_meta
                else:
                    frozen = result["frozen_inputs"]
                    result.setdefault(
                        "packet",
                        {
                            "entity_ids": [
                                *(s["entity_id"] for s in (frozen.get("same_scope_sources") or []) if s.get("entity_id")),
                                *(p["entity_id"] for p in (frozen.get("preceding_chapters") or []) if p.get("entity_id")),
                            ],
                            "next_position": (frozen.get("prompt_meta") or {}).get("next_position", 0),
                            "sources": [
                                *(
                                    {
                                        "id": ref["entity_id"],
                                        "scope_id": ref["scope_id"],
                                        "revision": ref.get("revision_id"),
                                        "version": ref.get("version"),
                                        "content_hash": ref.get("content_hash"),
                                        "readonly": True,
                                    }
                                    for ref in (frozen.get("commons_refs") or [])
                                ),
                            ],
                        },
                    )
                # Never persist plaintext `current` or `sources[].text` inside Job.result["packet"]
                result["packet"].pop("current", None)
                result["packet"].pop("current_data", None)

                pinned_target, original_target_text = await self._read_pinned_target(service, scope, frozen)
                target_kind = (frozen.get("target") or {}).get("kind") or row.payload.get("kind") or "chapter"
                _, ordered_chapters = await _scope_volumes_and_chapters(service, scope)
                if is_chapter_target(target_kind):
                    t_id = (frozen.get("target") or {}).get("entity_id")
                    t_match = next((c["book_order"] for c in ordered_chapters if c["id"] == t_id), None) if t_id else None
                    cutoff_order = t_match if t_match is not None else ((max((c["book_order"] for c in ordered_chapters), default=0)) + 1)
                else:
                    cutoff_order = None

                stage = progress.get("stage", "prepare")
                if stage == "prepare":
                    ephemeral_prep_packet = {
                        "current": original_target_text,
                        "current_data": (pinned_target or {}).get("data") or {},
                    }
                    if row.payload.get("stages"):
                        stored_meta = copy.deepcopy(result["packet"])
                        stage = begin_explicit_stage(row.payload, result, ephemeral_prep_packet)
                        # Preserve clean metadata-only packet (no plaintext current)
                        result["packet"] = {
                            **stored_meta,
                            **{
                                k: v
                                for k, v in (result.get("packet") or {}).items()
                                if k in {"plan_feedback", "revision_notes", "scene_plan"}
                            },
                        }
                    elif row.payload.get("mode") == "assess":
                        result["draft"] = {"text": original_target_text, "data": {}, "claims": []}
                        stage = "judge"
                    else:
                        stage = "plan" if row.payload["scheme"] == "P1" else "write"

                # Single clear rule for persisted legacy/unverified judge reports:
                # Before entering `revise` or `judge_second`, if the candidate's evaluation was not
                # produced under current isolation capability, invalidate it and reuse the existing
                # `judge` stage on sanitized visible sources (or fall back to explicit author guidance
                # when explicit `stages` omits `judge`).
                if (
                    stage in {"revise", "judge_second"}
                    and result.get("candidates")
                    and result["candidates"][-1].get("artifact") != "plan"
                ):
                    prev_cand = result["candidates"][-1]
                    if row.payload.get("selection_start") is not None:
                        verify_candidate_selection_slice(
                            original_target_text,
                            prev_cand.get("text") or "",
                            selection_start=row.payload["selection_start"],
                            selection_end=row.payload["selection_end"],
                        )
                    prev_ev = prev_cand.get("evaluation")
                    if not is_isolated_evaluation_verified(prev_ev):
                        prev_cand["evaluation"] = None
                        prev_cand.pop("second_evaluation", None)
                        prev_cand.pop("revision_evaluation", None)
                        prev_cand.pop("continuity_evaluation", None)
                        prev_cand.pop("continuity_assessment_id", None)
                        result.pop("pending_continuity", None)
                        result["revision_prior_evaluation"] = None
                        explicit_stages = row.payload.get("stages") or []
                        if not explicit_stages or "judge" in explicit_stages:
                            if stage == "revise" and progress.get("revisions", 0) > 0:
                                progress["revisions"] = progress["revisions"] - 1
                            result["draft"] = {
                                "text": prev_cand.get("text") or "",
                                "data": copy.deepcopy(prev_cand.get("data") or {}),
                                "claims": copy.deepcopy(prev_cand.get("claims") or []),
                            }
                            stage = "judge"
                            progress["rejudge_legacy_for_revise"] = True
                        else:
                            prev_cand["legacy_evaluation_invalidated"] = True

                book_orders, written_chapter_ids, foreshadows, future_outline_texts = (
                    await self._load_scope_isolation_context(service, scope, ordered_chapters, cutoff_order, target_kind)
                )
                model_sources, clipped_ids, redaction_stats = await self._materialize_stage_sources(
                    service,
                    scope,
                    row,
                    frozen,
                    stage=stage,
                    target_kind=target_kind,
                    cutoff_order=cutoff_order,
                    book_orders=book_orders,
                    written_chapter_ids=written_chapter_ids,
                )
                if clipped_ids:
                    raise DomainError(
                        "source_revoked",
                        "跨范围引用权限已撤销，禁止按旧快照续跑；请重新发起新任务",
                        409,
                        clipped_source_ids=clipped_ids,
                    )
                sources = [s["text"] for s in model_sources]
                scheme = row.payload["scheme"]
                budget = row.payload["token_budget"] - progress.get("tokens", 0)
                if scheme == "P5" and stage not in {"judge_plan", "judge_revision"}:
                    scheme = creation_scheme(row.payload)

                definition = await service.definition(scope, row.payload["kind"])
                spec_props = (definition.spec or {}).get("properties") or {}
                raw_pg = producer_guidance(row.payload, scope.config) if _studio_inputs(row.payload) else {}
                playbook_obj = raw_pg.get("playbook") if isinstance(raw_pg, dict) else None
                if playbook_obj is None and isinstance(scope.config, dict):
                    mkt = scope.config.get("studio_market") or {}
                    pb_id = (mkt.get("playbook_id") or "").strip() if isinstance(mkt, dict) else ""
                    if pb_id:
                        from ncc_data.domain.studio_catalog import market_playbook

                        playbook_obj = market_playbook(pb_id)

                target_plan_text = "\n".join(
                    filter(
                        None,
                        [
                            row.payload.get("objective") or "",
                            row.payload.get("beat_outline") or "",
                            (result.get("plan") or {}).get("text") or "",
                            str(((pinned_target or {}).get("data") or {}).get("beat_outline") or ""),
                        ],
                    )
                )
                canaries = collect_isolation_canaries(
                    foreshadow_entities=foreshadows,
                    book_orders=book_orders,
                    written_chapter_ids=written_chapter_ids,
                    cutoff_order=cutoff_order,
                    target_entity_id=(frozen.get("target") or {}).get("entity_id"),
                    target_plan_text=target_plan_text,
                    scope_config=scope.config,
                    playbook=playbook_obj,
                    future_outline_texts=future_outline_texts,
                )

                role_compiler_on = bool(getattr(self.settings, "role_compiler_enabled", True))
                founding_cfg = (
                    (scope.config.get("founding") or scope.config.get("studio_founding") or {})
                    if isinstance(scope.config, dict)
                    else {}
                )
                contract_main_text = str(founding_cfg.get("contract_main") or "") if isinstance(founding_cfg, dict) else ""
                reviewer_pg_in = raw_pg or ({"playbook": playbook_obj} if isinstance(playbook_obj, dict) else {})

                if stage in {"plan", "write", "revise"}:
                    purpose = stage
                    safe_name = row.payload["name"]
                    if stage in RESTRICTED_PROSE_STAGES:
                        safe_name, _ = strip_name_secret_suffix(safe_name)
                    safe_objective = row.payload["objective"]
                    if stage in RESTRICTED_PROSE_STAGES:
                        safe_objective, _ = strip_inline_secret_sections(safe_objective)
                    if row.payload.get("selection_start") is not None:
                        start, end = row.payload["selection_start"], row.payload["selection_end"]
                        check_selection_not_in_secret_zone(original_target_text, start, end)
                        current_for_model = original_target_text[start:end]
                    else:
                        if stage in RESTRICTED_PROSE_STAGES:
                            current_for_model, stripped_cur = strip_inline_secret_sections(original_target_text)
                            if stripped_cur:
                                redaction_stats["stripped_inline_sections"] += 1
                        else:
                            current_for_model = original_target_text
                    packet = {
                        "objective": safe_objective,
                        "kind": row.payload["kind"],
                        "name": safe_name,
                        "current": current_for_model,
                        "current_data": sanitize_current_data_for_stage(
                            (pinned_target or {}).get("data") or {},
                            spec_props,
                            stage=stage,
                            target_kind=target_kind,
                        ),
                        "sources": model_sources,
                        "properties": sanitize_properties_for_stage(spec_props, stage=stage),
                    }
                    stage_pg_source = reviewer_pg_in if (stage == "plan" and role_compiler_on) else raw_pg
                    stage_pg = sanitize_producer_guidance_for_stage(
                        stage_pg_source, stage=stage, scope_config=scope.config
                    )
                    if stage_pg:
                        packet["producer_guidance"] = stage_pg
                    if result.get("plan") and purpose != "plan":
                        packet["scene_plan"] = result["plan"]["text"]
                    elif result["packet"].get("scene_plan") and purpose != "plan":
                        packet["scene_plan"] = result["packet"]["scene_plan"]
                    if result["packet"].get("plan_feedback") and purpose == "plan":
                        packet["plan_feedback"] = result["packet"]["plan_feedback"]
                    if purpose == "revise":
                        if (
                            result.get("candidates")
                            and result["candidates"][-1].get("artifact") != "plan"
                            and is_isolated_evaluation_verified(result["candidates"][-1].get("evaluation"))
                        ):
                            prev_cand = result["candidates"][-1]
                            prev_text = prev_cand["text"]
                            if row.payload.get("selection_start") is not None:
                                start, end = row.payload["selection_start"], row.payload["selection_end"]
                                packet["current"] = verify_candidate_selection_slice(
                                    original_target_text,
                                    prev_text,
                                    selection_start=start,
                                    selection_end=end,
                                )
                            else:
                                packet["current"], _ = strip_inline_secret_sections(prev_text)
                            ev_report = (prev_cand.get("evaluation") or {}).get("report") or {}
                            cont_report = (prev_cand.get("continuity_evaluation") or {}).get("report") or {}
                            merged_suggestions = [
                                *(cont_report.get("suggestions") or []),
                                *(ev_report.get("suggestions") or []),
                            ]
                            merged_observations = [
                                *(cont_report.get("observations") or []),
                                *(ev_report.get("observations") or []),
                            ]
                            directives = sanitize_revision_directives(
                                merged_suggestions,
                                merged_observations,
                            )
                            packet["revision_directives"] = directives
                            result["revision_before"] = prev_text
                            result["revision_prior_evaluation"] = prev_cand.get("evaluation")
                        else:
                            if result.get("candidates") and result["candidates"][-1].get("artifact") != "plan":
                                prev_text = result["candidates"][-1].get("text") or original_target_text
                                if row.payload.get("selection_start") is not None:
                                    start, end = row.payload["selection_start"], row.payload["selection_end"]
                                    packet["current"] = verify_candidate_selection_slice(
                                        original_target_text,
                                        prev_text,
                                        selection_start=start,
                                        selection_end=end,
                                    )
                                else:
                                    packet["current"], _ = strip_inline_secret_sections(prev_text)
                            else:
                                prev_text = original_target_text
                            raw_notes = result["packet"].get("revision_notes") or [
                                item for item in (row.payload.get("guidance"), row.payload.get("objective")) if item
                            ]
                            directives = sanitize_revision_directives(raw_notes)
                            packet["revision_directives"] = directives
                            result["revision_before"] = prev_text
                            result["revision_prior_evaluation"] = None
                    if row.payload.get("selection_start") is not None:
                        packet["scope"] = "仅返回选中段落的新文本；上下文只用于保持衔接"
                    if stage == "plan":
                        plan_ctx = await self._load_stage_ledger_context(
                            service,
                            scope,
                            actions,
                            stage=stage,
                            cutoff_order=cutoff_order,
                            book_orders=book_orders,
                        )
                        for ck in ("plight_context", "unit_context", "ledger_context"):
                            if ck in plan_ctx:
                                packet[ck] = plan_ctx[ck]
                        if role_compiler_on:
                            plan_corpus = "\n".join(
                                filter(
                                    None,
                                    [
                                        safe_objective,
                                        row.payload.get("beat_outline") or "",
                                        contract_main_text,
                                        current_for_model[:2000],
                                    ],
                                )
                            )
                            matched_cards = match_domain_cards_for_role("outliner", plan_corpus)
                            if matched_cards:
                                packet["domain_cards"] = matched_cards
                            book_stub = {
                                "title": scope.name,
                                "route": ((scope.config or {}).get("route") or {}) if isinstance(scope.config, dict) else {},
                                "soul": founding_cfg if isinstance(founding_cfg, dict) else {},
                            }
                            plan_craft = CraftEngine().assemble_brief_craft_lines(
                                "outliner",
                                book_stub,
                                current_scene_text=plan_corpus[:600],
                            )
                            if plan_craft:
                                packet["narrative_craft"] = plan_craft
                    elif stage == "write" and role_compiler_on and is_chapter_target(target_kind):
                        book_stub = {
                            "title": scope.name,
                            "route": ((scope.config or {}).get("route") or {}) if isinstance(scope.config, dict) else {},
                            "soul": founding_cfg if isinstance(founding_cfg, dict) else {},
                        }
                        scene_src = str(packet.get("scene_plan") or safe_objective or "")[:800]
                        craft_lines = CraftEngine().assemble_writer_craft_block(
                            book_stub,
                            scene_src,
                            include_exemplar=False,
                        )
                        forbidden_tokens = tuple(canaries.get("forbidden_strings") or ())
                        safe_lines = [
                            ln for ln in craft_lines if not any(tok and tok in ln for tok in forbidden_tokens)
                        ]
                        if safe_lines:
                            packet["craft_guidance"] = safe_lines
                    gate_stage = stage
                    active_substage = None
                elif stage == "judge_plan":
                    purpose = "judge_plan" if isinstance(self.provider, ChatProvider) else "judge"
                    scheme = "P2"
                    packet = {
                        "objective": row.payload["objective"],
                        "content": result["plan"]["text"],
                        "sources": sources,
                        "rubric": POLICY["profiles"][scheme],
                        "scale": "0无有效完成;3基本可用;4良好;5有锚定依据的突出表现",
                    }
                    jp_ctx = await self._load_stage_ledger_context(
                        service,
                        scope,
                        actions,
                        stage=stage,
                        cutoff_order=cutoff_order,
                        book_orders=book_orders,
                    )
                    packet.update(jp_ctx)
                    if role_compiler_on:
                        jp_pg = sanitize_producer_guidance_for_stage(
                            reviewer_pg_in, stage="judge_plan", scope_config=scope.config
                        )
                        if jp_pg and jp_pg.get("playbook"):
                            packet["playbook_context"] = jp_pg["playbook"]
                        jp_corpus = "\n".join(
                            filter(
                                None,
                                [
                                    row.payload.get("objective") or "",
                                    result["plan"].get("text") or "",
                                    contract_main_text,
                                ],
                            )
                        )
                        matched_cards = match_domain_cards_for_role("story-editor", jp_corpus)
                        if matched_cards:
                            packet["domain_cards"] = matched_cards
                    gate_stage = stage
                    active_substage = "judge_plan"
                else:
                    judge_objective, _ = strip_inline_secret_sections(row.payload["objective"])
                    judge_content, _ = strip_inline_secret_sections(result["draft"]["text"])
                    draft_hash = digest(result["draft"]["text"])
                    mech_band = None
                    if is_chapter_target(target_kind):
                        mkt_cfg = (scope.config or {}).get("studio_market") or {}
                        lo_w = mkt_cfg.get("target_min_words") if isinstance(mkt_cfg, dict) else None
                        hi_w = mkt_cfg.get("target_max_words") if isinstance(mkt_cfg, dict) else None
                        if isinstance(lo_w, int) and isinstance(hi_w, int) and 0 < lo_w <= hi_w:
                            mech_band = [lo_w, hi_w]
                        elif isinstance(playbook_obj, dict) and isinstance(playbook_obj.get("target_words_band"), list):
                            mech_band = list(playbook_obj["target_words_band"])
                    mech_report = None
                    if stage == "judge" and is_chapter_target(target_kind):
                        progress["substage"] = "mechanical_precheck"
                        mech_report = run_mechanical_precheck(judge_content, target_band=mech_band)
                        result["mechanical_precheck"] = mech_report

                    is_key_ch = bool(((pinned_target or {}).get("data") or {}).get("key_chapter"))
                    run_cont = stage == "judge" and self._should_run_independent_continuity(
                        row,
                        scope.config,
                        target_kind=target_kind,
                        cutoff_order=cutoff_order,
                        is_key_chapter=is_key_ch,
                        has_payoff=bool(canaries.get("allowed_reveal_ids")),
                    )
                    pending_cont = result.get("pending_continuity")
                    has_fresh_cont = (
                        isinstance(pending_cont, dict)
                        and pending_cont.get("content_hash") == draft_hash
                        and bool(pending_cont.get("assessment_id"))
                    )
                    if run_cont and not has_fresh_cont:
                        purpose = "judge_continuity"
                        gate_stage = "judge_continuity"
                        active_substage = "judge_continuity"
                        packet = {
                            "objective": judge_objective,
                            "content": judge_content,
                            "sources": sources,
                            "role": "continuity",
                        }
                        if result.get("plan") and result["plan"].get("text"):
                            packet["scene_plan"] = strip_inline_secret_sections(result["plan"]["text"])[0]
                        elif result["packet"].get("scene_plan"):
                            packet["scene_plan"] = strip_inline_secret_sections(result["packet"]["scene_plan"])[0]
                        if mech_report is not None:
                            packet["mechanical_precheck"] = mech_report
                        cont_ctx = await self._load_stage_ledger_context(
                            service,
                            scope,
                            actions,
                            stage="judge_continuity",
                            cutoff_order=cutoff_order,
                            book_orders=book_orders,
                        )
                        packet.update(cont_ctx)
                        if role_compiler_on:
                            cont_pg = sanitize_producer_guidance_for_stage(
                                reviewer_pg_in, stage="judge_continuity", scope_config=scope.config
                            )
                            if cont_pg and cont_pg.get("playbook"):
                                packet["playbook_context"] = cont_pg["playbook"]
                            cont_corpus = "\n".join(
                                filter(
                                    None,
                                    [
                                        judge_objective,
                                        judge_content[:4000],
                                        contract_main_text,
                                    ],
                                )
                            )
                            matched_cards = match_domain_cards_for_role("continuity", cont_corpus)
                            if matched_cards:
                                packet["domain_cards"] = matched_cards
                    else:
                        purpose = "judge_secondary" if stage == "judge_second" else "judge"
                        gate_stage = stage
                        active_substage = "judge_pulse" if (stage == "judge" and run_cont) else stage
                        if stage == "judge_revision":
                            scheme = "P5"
                        packet = {
                            "objective": judge_objective,
                            "content": judge_content,
                            "sources": sources,
                            "rubric": POLICY["profiles"][scheme],
                            "scale": "0无有效完成;3基本可用;4良好;5有锚定依据的突出表现",
                        }
                        if stage == "judge" and mech_report is not None:
                            packet["mechanical_precheck"] = mech_report
                        if stage == "judge":
                            judge_ctx = await self._load_stage_ledger_context(
                                service,
                                scope,
                                actions,
                                stage="judge",
                                cutoff_order=cutoff_order,
                                book_orders=book_orders,
                            )
                            packet.update(judge_ctx)
                        if role_compiler_on:
                            pulse_pg = sanitize_producer_guidance_for_stage(
                                reviewer_pg_in, stage=gate_stage, scope_config=scope.config
                            )
                            if pulse_pg and pulse_pg.get("playbook"):
                                packet["playbook_context"] = pulse_pg["playbook"]
                        if stage == "judge_revision":
                            judge_before, _ = strip_inline_secret_sections(
                                result.get("revision_before", original_target_text)
                            )
                            raw_prior = result.get("revision_prior_evaluation")
                            if is_isolated_evaluation_verified(raw_prior, expected_sources_digest=digest(sources)):
                                safe_prior_issues = raw_prior
                            else:
                                # Never inherit unverified pre-isolation/legacy judge reports into judge_revision.
                                safe_prior_issues = None
                                if raw_prior is not None:
                                    result["revision_prior_evaluation"] = None
                            packet.update(
                                before=judge_before,
                                requested_scope=row.payload.get("selection_start"),
                                prior_issues=safe_prior_issues,
                            )

                # Pre-send fail-closed byte gate right before provider.call()
                # Never mutate immutable `frozen_inputs`; record redaction diagnostics in mutable `result`.
                gate_audit = verify_outbound_bytes(gate_stage, packet, canaries=canaries)
                result["redaction_audit"] = {**gate_audit, **redaction_stats, "stage": gate_stage}

                resolved = materialize_one(purpose_slot(result["model_route"], purpose), self.settings)
                row.result = result
                next_progress = {**progress, "stage": stage}
                if active_substage:
                    next_progress["substage"] = active_substage
                else:
                    next_progress.pop("substage", None)
                row.progress = next_progress
            # No database session/lock is kept across model I/O.
            require(budget >= 256, "token_budget", "任务预算不足，已有用量和成果保留，请明确新任务预算", 409)
            self.provider.route = resolved
            if isinstance(self.provider, ChatProvider):
                slot_key = (
                    purpose_slot(result["model_route"], purpose).get("model_key")
                    or purpose_slot(result["model_route"], "judge").get("model_key")
                    or purpose_slot(result["model_route"], "write").get("model_key")
                    or ""
                )
                call_evaluator = "chat:" + slot_key
                self.provider.identity = call_evaluator
            elif stage == "judge_second":
                sec_key = purpose_slot(result["model_route"], "judge_secondary").get("model_key") or ""
                call_evaluator = ("chat:" + sec_key) if sec_key else self.provider.identity
            else:
                call_evaluator = self.provider.identity
            try:
                response, usage = await self.provider.call(purpose, packet, budget)
            finally:
                self.provider.route = None
            self.last_usage = (job_id, uid(), usage)
            async with self.factory() as db, db.begin():
                row, service = await self.fenced(db, job_id, token)
                progress, result = dict(row.progress), copy.deepcopy(row.result)
                progress["tokens"] = progress.get("tokens", 0) + usage["tokens"]
                progress["usage_kind"] = usage["kind"]
                progress["usage_id"] = self.last_usage[1]
                if progress["tokens"] > row.payload["token_budget"]:
                    row.progress = progress
                    row.result = {
                        **result,
                        "error": {"code": "token_budget", "detail": "预算已耗尽，保留已提交候选和实际用量"},
                    }
                    row.state, row.lease_token, row.lease_until = "waiting", None, None
                    return
                if purpose not in {"judge", "judge_secondary", "judge_continuity", "judge_plan"}:
                    if not (
                        isinstance(response.get("text"), str)
                        and 0 < len(response["text"]) <= 2_000_000
                        and isinstance(response.get("data", {}), dict)
                        and isinstance(response.get("claims", []), list)
                    ):
                        row.progress = progress
                        row.result = {
                            **result,
                            "error": {
                                "code": "model_output",
                                "detail": "模型返回无效成果；本次用量已记录，原稿保留",
                            },
                        }
                        row.state, row.lease_token, row.lease_until = "waiting", None, None
                        return
                    if stage == "plan":
                        result["plan"] = response
                        if row.payload.get("stages"):
                            _apply_explicit(
                                row,
                                progress,
                                result,
                                explicit_transition(
                                    row.payload["stages"],
                                    stage,
                                    qualified=True,
                                    revisions=progress.get("revisions", 0),
                                    max_revisions=row.payload["max_revisions"],
                                ),
                            )
                        else:
                            progress["stage"] = "judge_plan"
                    else:
                        if row.payload.get("selection_start") is not None:
                            scope_now, _ = await authorize(db, service.actor, row.scope_id, "edit")
                            t_meta = (result.get("frozen_inputs") or {}).get("target") or {}
                            _, pinned_original = await self._read_pinned_target(service, scope_now, result["frozen_inputs"])
                            response["text"] = merge_selection_text(
                                pinned_original,
                                response["text"],
                                expected_content_hash=t_meta["content_hash"],
                                selection_start=t_meta["selection_start"],
                                selection_end=t_meta["selection_end"],
                                expected_selection_sha256=t_meta["selection_sha256"],
                            )
                        if row.payload["kind"] in {"chapter", "章节"} and not row.payload.get("entity_id"):
                            next_pos = (
                                (result.get("frozen_inputs") or {}).get("prompt_meta", {}).get("next_position")
                                if isinstance(result.get("frozen_inputs"), dict)
                                else result.get("packet", {}).get("next_position", 0)
                            )
                            response["data"] = {
                                **response.get("data", {}),
                                "position": next_pos if next_pos is not None else 0,
                            }
                        if stage == "revise":
                            progress["revised_prose"] = True
                        else:
                            progress["revised_prose"] = False
                        result["draft"] = response
                        if row.payload.get("stages"):
                            _apply_explicit(
                                row,
                                progress,
                                result,
                                explicit_transition(
                                    row.payload["stages"],
                                    stage,
                                    qualified=True,
                                    revisions=progress.get("revisions", 0),
                                    max_revisions=row.payload["max_revisions"],
                                ),
                            )
                        else:
                            progress["stage"] = "judge"
                elif purpose == "judge_continuity":
                    content = result["draft"]["text"]
                    eval_content = strip_inline_secret_sections(content)[0]
                    cont_evaluation = stamp_isolated_evaluation(
                        evaluate_continuity(eval_content, response, sources),
                        sources_digest=digest(sources),
                    )
                    frozen_meta = result.get("frozen_inputs") if isinstance(result.get("frozen_inputs"), dict) else {}
                    assessment_provenance = {
                        "job_id": row.id,
                        "entity_id": row.payload.get("entity_id"),
                        "same_scope_sources": [
                            {"entity_id": s.get("entity_id"), "revision_id": s.get("revision_id")}
                            for s in (frozen_meta.get("same_scope_sources") or [])
                            if isinstance(s, dict) and s.get("entity_id")
                        ],
                        "preceding_chapters": [
                            {"entity_id": p.get("entity_id"), "revision_id": p.get("revision_id")}
                            for p in (frozen_meta.get("preceding_chapters") or [])
                            if isinstance(p, dict) and p.get("entity_id")
                        ],
                        "commons_refs": [
                            {
                                "scope_id": ref.get("scope_id"),
                                "entity_id": ref.get("entity_id"),
                                "revision_id": ref.get("revision_id"),
                            }
                            for ref in (frozen_meta.get("commons_refs") or [])
                            if isinstance(ref, dict) and ref.get("scope_id") and ref.get("entity_id")
                        ],
                    }
                    cont_assessment = Assessment(
                        scope_id=row.scope_id,
                        actor_id=row.actor_id,
                        entity_id=row.payload.get("entity_id"),
                        content_hash=digest(content),
                        dependency_version=row.payload["base_version"],
                        scheme="continuity",
                        policy_hash=POLICY_HASH,
                        evaluator=call_evaluator,
                        report={
                            **cont_evaluation,
                            "role": "continuity",
                            "capability_hash": CAPABILITY_HASH,
                            "requires_secret": row.payload.get("requires_secret", False),
                            "job_id": row.id,
                            "provenance": assessment_provenance,
                        },
                        score=None,
                        verdict=cont_evaluation["verdict"],
                    )
                    db.add(cont_assessment)
                    await db.flush()
                    result["pending_continuity"] = {
                        "content_hash": digest(content),
                        "assessment_id": cont_assessment.id,
                        "evaluation": cont_evaluation,
                    }
                    progress["stage"] = "judge"
                    progress["substage"] = "judge_pulse"
                else:
                    content = result["plan"]["text"] if stage == "judge_plan" else result["draft"]["text"]
                    eval_content = content if stage == "judge_plan" else strip_inline_secret_sections(content)[0]
                    evaluation = stamp_isolated_evaluation(
                        evaluate(scheme, eval_content, response, sources),
                        sources_digest=digest(sources),
                    )
                    frozen_meta = result.get("frozen_inputs") if isinstance(result.get("frozen_inputs"), dict) else {}
                    assessment_provenance = {
                        "job_id": row.id,
                        "entity_id": row.payload.get("entity_id"),
                        "same_scope_sources": [
                            {"entity_id": s.get("entity_id"), "revision_id": s.get("revision_id")}
                            for s in (frozen_meta.get("same_scope_sources") or [])
                            if isinstance(s, dict) and s.get("entity_id")
                        ],
                        "preceding_chapters": [
                            {"entity_id": p.get("entity_id"), "revision_id": p.get("revision_id")}
                            for p in (frozen_meta.get("preceding_chapters") or [])
                            if isinstance(p, dict) and p.get("entity_id")
                        ],
                        "commons_refs": [
                            {
                                "scope_id": ref.get("scope_id"),
                                "entity_id": ref.get("entity_id"),
                                "revision_id": ref.get("revision_id"),
                            }
                            for ref in (frozen_meta.get("commons_refs") or [])
                            if isinstance(ref, dict) and ref.get("scope_id") and ref.get("entity_id")
                        ],
                    }
                    assessment = Assessment(
                        scope_id=row.scope_id,
                        actor_id=row.actor_id,
                        entity_id=row.payload.get("entity_id"),
                        content_hash=digest(content),
                        dependency_version=row.payload["base_version"],
                        scheme=scheme,
                        policy_hash=POLICY_HASH,
                        evaluator=call_evaluator,
                        report={
                            **evaluation,
                            "capability_hash": CAPABILITY_HASH,
                            "role": "story-editor" if stage == "judge_plan" else "pulse",
                            "requires_secret": row.payload.get("requires_secret", False),
                            "job_id": row.id,
                            "provenance": assessment_provenance,
                        },
                        score=Decimal(evaluation["score"]) if evaluation.get("score") is not None else None,
                        verdict=evaluation["verdict"],
                    )
                    db.add(assessment)
                    await db.flush()
                    qualified = evaluation["verdict"] == "qualified"
                    if row.payload.get("stages") and stage == "judge_plan":
                        result["plan_evaluation"] = evaluation
                        result["plan_valid"] = qualified
                        result["plan_assessment_id"] = assessment.id
                        _apply_explicit(
                            row,
                            progress,
                            result,
                            explicit_transition(
                                row.payload["stages"],
                                stage,
                                qualified=qualified,
                                revisions=progress.get("revisions", 0),
                                max_revisions=row.payload["max_revisions"],
                            ),
                            assessment_id=assessment.id,
                            evaluation=evaluation,
                            scheme=scheme,
                            content=content,
                        )
                    elif stage == "judge_plan":
                        result["plan_evaluation"] = evaluation
                        result["plan_valid"] = qualified
                        if qualified:
                            progress["stage"] = "write"
                        elif progress.get("revisions", 0) < row.payload["max_revisions"]:
                            progress["revisions"] = progress.get("revisions", 0) + 1
                            progress["stage"] = "plan"
                            result["packet"] = {
                                **result["packet"],
                                "plan_feedback": evaluation.get("report", {}).get("suggestions", []),
                            }
                        else:
                            row.state = "waiting"
                    elif stage == "judge_second":
                        candidate = result["candidates"][-1]
                        candidate["second_evaluation"] = evaluation
                        candidate["second_assessment_id"] = assessment.id
                        candidate["disputed"] = disagreement(candidate["evaluation"], evaluation)
                        if candidate["disputed"]:
                            row.state = "waiting"
                            result["error"] = {
                                "code": "assessment_disagreement",
                                "detail": "评价分歧超阈值，需争议复核；没有平均放行",
                            }
                        elif _needs_revision_judge(row, progress):
                            progress["stage"] = "judge_revision"
                        else:
                            self.route_candidate(row, progress, result)
                    elif stage == "judge_revision":
                        candidate = result["candidates"][-1]
                        candidate["revision_evaluation"] = evaluation
                        candidate["revision_assessment_id"] = assessment.id
                        if evaluation["verdict"] != "qualified":
                            candidate["revision_hold"] = True
                        self.route_candidate(row, progress, result)
                    else:
                        if progress.pop("rejudge_legacy_for_revise", False) and result.get("candidates"):
                            pending_cont = result.pop("pending_continuity", None)
                            progress.pop("substage", None)
                            refreshed = result["candidates"][-1]
                            refreshed["assessment_id"] = assessment.id
                            refreshed["evaluation"] = evaluation
                            refreshed["legacy_evaluation_refreshed"] = True
                            if result.get("mechanical_precheck") is not None:
                                refreshed["mechanical_precheck"] = copy.deepcopy(result["mechanical_precheck"])
                            if (
                                isinstance(pending_cont, dict)
                                and pending_cont.get("content_hash") == digest(content)
                                and pending_cont.get("assessment_id")
                            ):
                                refreshed["continuity_assessment_id"] = pending_cont["assessment_id"]
                                refreshed["continuity_evaluation"] = pending_cont["evaluation"]
                            if purpose_slot(result["model_route"], "judge_secondary").get("model_key"):
                                progress["stage"] = "judge_second"
                            else:
                                self.route_candidate(row, progress, result)
                        else:
                            pending_cont = result.pop("pending_continuity", None)
                            progress.pop("substage", None)
                            candidate = {
                                **result["draft"],
                                "assessment_id": assessment.id,
                                "evaluation": evaluation,
                                "hash": digest(content),
                                "scheme": scheme,
                                "revised_prose": bool(progress.get("revised_prose")),
                            }
                            if result.get("mechanical_precheck") is not None:
                                candidate["mechanical_precheck"] = copy.deepcopy(result["mechanical_precheck"])
                            if (
                                isinstance(pending_cont, dict)
                                and pending_cont.get("content_hash") == digest(content)
                                and pending_cont.get("assessment_id")
                            ):
                                candidate["continuity_assessment_id"] = pending_cont["assessment_id"]
                                candidate["continuity_evaluation"] = pending_cont["evaluation"]
                            result.setdefault("candidates", []).append(candidate)
                            result["selected"] = len(result["candidates"]) - 1
                            if row.payload.get("mode") == "assess":
                                row.state = "succeeded"
                            elif purpose_slot(result["model_route"], "judge_secondary").get("model_key"):
                                progress["stage"] = "judge_second"
                            elif _needs_revision_judge(row, progress):
                                progress["stage"] = "judge_revision"
                            else:
                                self.route_candidate(row, progress, result)
                row.progress, row.result = progress, result
                row.updated_at = utcnow()
                if row.state != "running":
                    if (
                        row.state in {"qualified", "waiting"}
                        and row.payload.get("delegation_id")
                        and "auto_hold" not in row.result
                    ):
                        nested = await db.begin_nested()
                        try:
                            await accept_task(service, row.scope_id, row.id, "auto:" + row.id, automatic=True)
                        except DomainError as exc:
                            await nested.rollback()
                            await db.refresh(row)
                            row.result = {**row.result, "auto_hold": {"code": exc.code, "detail": exc.detail}}
                        else:
                            await nested.commit()
                    row.lease_token, row.lease_until = None, None
                    row.updated_at = utcnow()
                    return

    def route_candidate(self, row, progress, result):
        candidate = result["candidates"][-1]
        cont_ev = candidate.get("continuity_evaluation")
        continuity_ok = True
        if isinstance(cont_ev, dict):
            cont_hard = (cont_ev.get("report") or {}).get("hard") if isinstance(cont_ev.get("report"), dict) else cont_ev.get("hard")
            continuity_ok = bool(cont_ev.get("verdict") == "pass" and cont_hard == "pass")
        qualified = bool(
            candidate["evaluation"]["verdict"] == "qualified"
            and continuity_ok
            and not candidate.get("revision_hold")
            and not candidate.get("disputed")
            and (
                not candidate.get("second_evaluation")
                or candidate["second_evaluation"].get("verdict") == "qualified"
            )
        )
        if row.payload.get("stages"):
            decision = explicit_transition(
                row.payload["stages"],
                "judge",
                qualified=qualified,
                revisions=progress.get("revisions", 0),
                max_revisions=row.payload["max_revisions"],
            )
            decision = {k: v for k, v in decision.items() if k != "attach_judged"}
            _apply_explicit(row, progress, result, decision)
            return
        if qualified:
            row.state = "qualified"
        elif progress.get("revisions", 0) < row.payload["max_revisions"]:
            progress["revisions"] = progress.get("revisions", 0) + 1
            progress["stage"] = "revise"
        else:
            row.state = "waiting"

    async def record_heartbeat(self) -> None:
        async with self.factory() as db, db.begin():
            scope = await db.scalar(
                select(Scope)
                .where(Scope.id == SYSTEM_SCOPE)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if scope is None:
                return
            config = dict(scope.config or {})
            config["worker_heartbeat"] = {
                "updated_at": utcnow().isoformat(),
                "pid": os.getpid(),
            }
            scope.config = config

    async def _heartbeat_loop(self, interval: float = 12.0) -> None:
        while True:
            await asyncio.sleep(interval)
            try:
                await self.record_heartbeat()
            except Exception:
                pass

    async def run(self, once=False):
        await self.record_heartbeat()
        if once:
            return await self.run_once()
        beat_task = asyncio.create_task(self._heartbeat_loop(12.0))
        try:
            while True:
                worked = await self.run_once()
                if not worked:
                    await asyncio.sleep(1)
        finally:
            beat_task.cancel()
            try:
                await beat_task
            except asyncio.CancelledError:
                pass
