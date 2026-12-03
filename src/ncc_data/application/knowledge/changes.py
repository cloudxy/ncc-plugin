import copy
import json

from sqlalchemy import func, insert, or_, select
from sqlalchemy import text as sql_text
from sqlalchemy.orm import attributes

from ncc_data.application.knowledge.queries import QueryService, ResolvedDefinition, safe_int_position
from ncc_data.application.security import authorize
from ncc_data.domain.contracts import ChangeInput, DefinitionInput, FactInput
from ncc_data.domain.definitions import SYSTEM_SCOPE
from ncc_data.domain.validation import validate_definition, validate_values
from ncc_data.persistence.models import (
    Attachment,
    Audit,
    ChangeSet,
    Definition,
    Entity,
    Fact,
    Receipt,
    Revision,
    uid,
    utcnow,
)
from ncc_shared.errors import DomainError, require
from ncc_shared.quality.policy import POLICY_HASH
from ncc_shared.serialization import digest, jsonable, search_tokens


_VOLUME_KINDS = frozenset({"volume", "卷"})
_CHAPTER_KINDS = frozenset({"chapter", "章节"})
_STRUCTURAL_ORDER_KINDS = tuple(_VOLUME_KINDS | _CHAPTER_KINDS)
_FORESHADOW_KINDS = frozenset({"foreshadow", "伏笔", "暗线", "悬念"})


def _is_ref_id_candidate(val: object) -> bool:
    return isinstance(val, str) and len(val) == 36 and val.count("-") == 4


def _collect_data_ref_candidates(data: dict | None, out: set[str]) -> None:
    if not isinstance(data, dict):
        return
    for val in data.values():
        if _is_ref_id_candidate(val):
            out.add(val)  # type: ignore[arg-type]
        elif isinstance(val, list):
            for elem in val:
                if _is_ref_id_candidate(elem):
                    out.add(elem)  # type: ignore[arg-type]


class ChangeService(QueryService):
    async def change(self, scope_id, change_id, action="read", lock=False):
        scope, actions = await authorize(self.db, self.actor, scope_id, action, lock=lock)
        row = await self.db.get(ChangeSet, change_id)
        require(row is not None and row.scope_id == scope_id, "not_found", "变更不存在", 404)
        require(row.actor_id == self.actor.id or "secret" in actions, "not_found", "变更不可访问", 404)
        require(
            not row.validation.get("requires_secret", True) or "secret" in actions,
            "not_found",
            "变更不可访问",
            404,
        )
        return scope, actions, row

    def change_json(self, row):
        return {
            "id": row.id,
            "title": row.title,
            "base_version": row.base_version,
            "draft_version": row.draft_version,
            "operations": row.operations,
            "state": row.state,
            "validation": row.validation,
            "applied_version": row.applied_version,
            "created_at": row.created_at.isoformat(),
        }

    async def create_change(self, scope_id, value: ChangeInput):
        scope, actions = await authorize(self.db, self.actor, scope_id, "edit")
        require(
            value.base_version == scope.version,
            "version_conflict",
            "内容范围已变化，请刷新后比较",
            409,
            current_version=scope.version,
        )
        operations = [op.model_dump(mode="json", exclude_none=True) for op in value.operations]
        for op in operations:
            if op["op"] == "create":
                op["entity_id"] = op.get("entity_id") or uid()
        row = ChangeSet(
            scope_id=scope_id,
            actor_id=self.actor.id,
            title=value.title,
            base_version=value.base_version,
            operations=operations,
            validation={"requires_secret": "secret" in actions},
        )
        self.db.add(row)
        await self.db.flush()
        return self.change_json(row)

    async def edit_change(self, scope_id, change_id, value):
        scope, _, row = await self.change(scope_id, change_id, "edit", lock=True)
        require(row.state not in {"applied", "withdrawn"}, "change_state", "已采用/撤销的变更不可编辑", 409)
        require(row.draft_version == value.draft_version, "precondition", "草稿版本已变化", 412)
        require(value.base_version == scope.version, "version_conflict", "范围版本已变化", 409)
        operations = [op.model_dump(mode="json", exclude_none=True) for op in value.operations]
        for op in operations:
            if op["op"] == "create":
                op["entity_id"] = op.get("entity_id") or uid()
        row.title, row.operations, row.base_version = value.title, operations, value.base_version
        row.draft_version += 1
        row.state, row.validation, row.approved_hash, row.approver_id = (
            "draft",
            {"requires_secret": row.validation.get("requires_secret", True)},
            None,
            None,
        )
        return self.change_json(row)

    def approval_digest(self, row):
        return digest(
            {
                "operations": row.operations,
                "base": row.base_version,
                "draft": row.draft_version,
                "policy": POLICY_HASH,
                "contract": 1,
            }
        )

    def _expire_cached_entities(self) -> None:
        for obj in list(self.db.identity_map.values()):
            if isinstance(obj, Entity):
                self.db.expire(obj)

    async def validate_change(self, scope_id, change_id):
        scope, actions, row = await self.change(scope_id, change_id, "edit", lock=True)
        require(row.state != "applied", "change_state", "已采用变更无需重复预检", 409)
        report = {"valid": False, "errors": [], "impacts": []}
        if row.base_version != scope.version:
            report["errors"] = [
                {"code": "version_conflict", "detail": "范围版本已变化", "current_version": scope.version}
            ]
        else:
            nested = await self.db.begin_nested()
            try:
                report["impacts"] = await self._operations(scope, row, actions_override=actions)
                await self.db.flush()
                report["valid"] = True
            except DomainError as exc:
                report["errors"] = [{"code": exc.code, "detail": exc.detail, **exc.extra}]
            finally:
                await nested.rollback()
                self._expire_cached_entities()
            await self.db.refresh(scope)
            await self.db.refresh(row)
        row.validation = {
            "requires_secret": row.validation.get("requires_secret", True),
            **report,
            "fingerprint": self.approval_digest(row),
            "checked_version": scope.version,
        }
        row.state = "validated" if report["valid"] else "draft"
        return self.change_json(row)

    async def approve_change(self, scope_id, change_id):
        scope, _, row = await self.change(scope_id, change_id, "adopt", lock=True)
        require(
            row.state == "validated" and row.validation.get("valid"), "not_validated", "请先完成预检", 409
        )
        require(row.base_version == scope.version, "version_conflict", "批准依据已过期", 409)
        require(
            row.validation.get("fingerprint") == self.approval_digest(row),
            "stale_validation",
            "草稿或规则已变化",
            409,
        )
        if scope.config.get("separate_approval"):
            require(row.actor_id != self.actor.id, "separate_approval", "此范围要求另一位批准者", 403)
        row.approved_hash, row.approver_id, row.state = self.approval_digest(row), self.actor.id, "approved"
        return self.change_json(row)

    async def apply_change(self, scope_id, change_id, key, receipt_extra=None):
        require(isinstance(key, str) and 1 <= len(key) <= 128, "idempotency", "采用操作必须提供幂等键")
        scope, actions, row = await self.change(scope_id, change_id, "adopt", lock=True)
        request_hash = digest({"change": row.id, "draft": row.draft_version, "ops": row.operations})
        receipt = await self.db.scalar(
            select(Receipt).where(
                Receipt.scope_id == scope_id, Receipt.actor_id == self.actor.id, Receipt.key == key
            )
        )
        if receipt:
            require(
                receipt.request_hash == request_hash, "idempotency_reuse", "同一幂等键不能用于不同内容", 409
            )
            return receipt.result
        if row.state == "applied":
            return {"change_id": row.id, "version": row.applied_version, "already_applied": True}
        require(
            row.state == "approved" and row.approved_hash == self.approval_digest(row),
            "approval_required",
            "采用需要有效批准",
            409,
        )
        require(
            row.base_version == scope.version,
            "version_conflict",
            "范围已变化，请重新比较与预检",
            409,
            current_version=scope.version,
        )
        # Recheck the approver's current privileges, even when a different actor applies it.
        from ncc_data.persistence.models import User

        approver = await self.db.get(User, row.approver_id)
        require(approver is not None and approver.active, "approval_revoked", "批准者已不可用", 403)
        await authorize(self.db, approver, scope_id, "adopt")
        impacts = await self._operations(scope, row, actions_override=actions)
        row.state, row.applied_version = "applied", scope.version
        result = {"change_id": row.id, "version": scope.version, "impacts": impacts}
        extra = getattr(self, "_receipt_extra", None) or receipt_extra
        if extra:
            self._receipt_extra = None
            result = {**result, **extra}
        self.db.add(
            Receipt(
                scope_id=scope_id, actor_id=self.actor.id, key=key, request_hash=request_hash, result=result
            )
        )
        self.db.add(
            Audit(
                scope_id=scope_id,
                actor_id=self.actor.id,
                action="change.apply",
                version=scope.version,
                detail={"change_id": row.id, "title": row.title, "operations_hash": digest(row.operations)},
            )
        )
        await self.db.flush()
        return result

    async def adopt(self, scope_id, change_id, key, receipt_extra=None):
        """A single author action; not an alternative business write path."""
        _, _, row = await self.change(scope_id, change_id, "adopt")
        if row.state == "applied":
            return await self.apply_change(scope_id, change_id, key, receipt_extra=receipt_extra)
        result = await self.validate_change(scope_id, change_id)
        require(
            result["validation"]["valid"],
            "validation_failed",
            "变更预检未通过",
            409,
            errors=result["validation"]["errors"],
        )
        await self.approve_change(scope_id, change_id)
        return await self.apply_change(scope_id, change_id, key, receipt_extra=receipt_extra)

    async def commit_change(
        self,
        scope_id,
        value: ChangeInput,
        key: str | None = None,
        *,
        receipt_extra: dict | None = None,
        _preauthorized: tuple | None = None,
        _preloaded_raw: dict | None = None,
        _preloaded_defs: dict | None = None,
        _receipt_checked: bool = False,
    ):
        """Atomic one-step validate + approve + apply within a single transaction.

        Never leaves an orphan draft ChangeSet on version conflict or validation failure.
        """
        if _preauthorized is not None:
            scope, actions = _preauthorized
            require("edit" in actions and "adopt" in actions, "forbidden", "当前范围未授予此操作", 403)
        else:
            scope, actions = await authorize(self.db, self.actor, scope_id, "edit", lock=True)
            require("adopt" in actions, "forbidden", "当前范围未授予此操作", 403)

        payload_json = value.model_dump(mode="json")
        request_hash = digest({"commit": 1, "payload": payload_json})
        explicit_key = (key or "").strip() if key is not None else ""
        require(len(explicit_key) <= 128, "idempotency", "幂等键长度不能超过128字符")
        effective_key = (
            explicit_key
            if explicit_key
            else (
                "commit:"
                + digest({"scope": scope_id, "actor": self.actor.id, "payload": payload_json})[:64]
            )
        )
        if not _receipt_checked:
            receipt = await self.db.scalar(
                select(Receipt).where(
                    Receipt.scope_id == scope_id,
                    Receipt.actor_id == self.actor.id,
                    Receipt.key == effective_key,
                )
            )
            if receipt is not None:
                require(
                    receipt.request_hash == request_hash,
                    "idempotency_reuse",
                    "同一幂等键不能用于不同内容",
                    409,
                )
                return receipt.result

        require(
            value.base_version == scope.version,
            "version_conflict",
            "内容范围已变化，请刷新后比较",
            409,
            current_version=scope.version,
        )
        require(
            not scope.config.get("separate_approval"),
            "separate_approval",
            "此范围要求另一位批准者",
            403,
        )
        operations = [op.model_dump(mode="json", exclude_none=True) for op in value.operations]
        for op in operations:
            if op["op"] == "create":
                op["entity_id"] = op.get("entity_id") or uid()

        needs_savepoint = any(
            op["op"] not in {"create", "update", "retire"} for op in operations
        )
        row_id = uid()
        row = ChangeSet(
            id=row_id,
            scope_id=scope_id,
            actor_id=self.actor.id,
            title=value.title,
            base_version=value.base_version,
            draft_version=1,
            operations=operations,
            state="draft",
            validation={"requires_secret": "secret" in actions},
        )

        if needs_savepoint:
            nested = await self.db.begin_nested()
            try:
                self.db.add(row)
                impacts = await self._operations(
                    scope,
                    row,
                    actions_override=actions,
                    preloaded_raw=_preloaded_raw,
                    preloaded_defs=_preloaded_defs,
                )
                fp = self.approval_digest(row)
                row.validation = {
                    "requires_secret": "secret" in actions,
                    "valid": True,
                    "errors": [],
                    "impacts": impacts,
                    "fingerprint": fp,
                    "checked_version": row.base_version,
                }
                row.approved_hash = fp
                row.approver_id = self.actor.id
                row.state = "applied"
                row.applied_version = scope.version
                result = {"change_id": row.id, "version": scope.version, "impacts": impacts}
                if receipt_extra:
                    result = {**result, **receipt_extra}
                self.db.add(
                    Receipt(
                        scope_id=scope_id,
                        actor_id=self.actor.id,
                        key=effective_key,
                        request_hash=request_hash,
                        result=result,
                    )
                )
                self.db.add(
                    Audit(
                        scope_id=scope_id,
                        actor_id=self.actor.id,
                        action="change.apply",
                        version=scope.version,
                        detail={
                            "change_id": row.id,
                            "title": row.title,
                            "operations_hash": digest(row.operations),
                        },
                    )
                )
                await self.db.flush()
            except BaseException:
                await nested.rollback()
                self._expire_cached_entities()
                await self.db.refresh(scope)
                raise
            else:
                await nested.commit()
            return result

        # Fast atomic path for pure entity create/update/retire batches:
        # _operations validates all operations in memory before mutating ORM/DB state,
        # so any DomainError leaves zero orphan ChangeSet and zero SAVEPOINT overhead.
        impacts = await self._operations(
            scope,
            row,
            actions_override=actions,
            preloaded_raw=_preloaded_raw,
            preloaded_defs=_preloaded_defs,
            defer_scope_bump=True,
        )
        fp = self.approval_digest(row)
        row.validation = {
            "requires_secret": "secret" in actions,
            "valid": True,
            "errors": [],
            "impacts": impacts,
            "fingerprint": fp,
            "checked_version": row.base_version,
        }
        row.approved_hash = fp
        row.approver_id = self.actor.id
        row.state = "applied"
        row.applied_version = scope.version
        self.db.add(row)
        result = {"change_id": row.id, "version": scope.version, "impacts": impacts}
        if receipt_extra:
            result = {**result, **receipt_extra}
        self.db.add(
            Receipt(
                scope_id=scope_id,
                actor_id=self.actor.id,
                key=effective_key,
                request_hash=request_hash,
                result=result,
            )
        )
        self.db.add(
            Audit(
                scope_id=scope_id,
                actor_id=self.actor.id,
                action="change.apply",
                version=scope.version,
                detail={
                    "change_id": row.id,
                    "title": row.title,
                    "operations_hash": digest(row.operations),
                },
            )
        )
        await self.db.flush()
        return result

    async def _save_body(self, scope, identity, body, change_id):
        content_hash = digest(body)
        row = await self.db.scalar(
            select(Revision).where(
                Revision.scope_id == scope.id,
                Revision.entity_id == identity.id,
                Revision.version == scope.version,
            )
        )
        if row is None:
            self.db.add(
                Revision(
                    scope_id=scope.id,
                    entity_id=identity.id,
                    version=scope.version,
                    body=body,
                    content_hash=content_hash,
                    change_id=change_id,
                )
            )
        else:
            # Coalesce multiple operations before the transaction commits; never edit a committed revision.
            row.body, row.content_hash = body, content_hash
        if identity.scope_id == scope.id:
            identity.name, identity.data, identity.text = body["name"], body["data"], body["text"]
            identity.current_version, identity.secret, identity.deleted = (
                scope.version,
                body["secret"],
                body["deleted"],
            )
            identity.search_vector = func.to_tsvector(
                "simple", search_tokens(body["name"] + " " + body["text"])
            )
        await self.db.flush()

    async def _validate_refs(
        self,
        scope,
        spec,
        data,
        actions,
        previous_data=None,
        *,
        resolve_ref=None,
    ):
        ref_fn = resolve_ref or (lambda ref_id: self.reference(scope, ref_id, secret="secret" in actions))
        for key, value in data.items():
            rule = spec["properties"][key]
            if rule.get("secret") and "secret" not in actions:
                require(
                    previous_data is not None and key in previous_data and previous_data[key] == value,
                    "secret_field",
                    "无权编辑秘密属性",
                    403,
                    field=key,
                )
                continue
            if rule["type"] in {"reference", "references"}:
                refs = value if rule["type"] == "references" else [value]
                for ref in refs:
                    obj = await ref_fn(ref)
                    require(
                        not rule.get("kinds") or obj["kind"] in rule["kinds"],
                        "reference_type",
                        "引用对象类型不符",
                        field=key,
                    )
            if rule["type"] == "attachment":
                attachment = await self.db.get(Attachment, value)
                require(
                    attachment is not None and attachment.scope_id == scope.id,
                    "attachment",
                    "附件不属于当前范围",
                )

    async def _operations(
        self,
        scope,
        change,
        *,
        actions_override=None,
        preloaded_raw: dict | None = None,
        preloaded_defs: dict | None = None,
        defer_scope_bump: bool = False,
    ):
        if actions_override is not None:
            actions = actions_override
            require("edit" in actions, "forbidden", "当前范围未授予此操作", 403)
        else:
            _, actions = await authorize(self.db, self.actor, scope.id, "edit")

        target_version = scope.version + 1
        if not defer_scope_bump:
            scope.version = target_version
            await self.db.flush()

        impacts = []
        # Publish definitions first, then stage all identities/revisions so cyclic and forward
        # references are validated against the complete transaction, never against row order.
        ordered = sorted(change.operations, key=lambda op: 0 if op["op"] in {"definition", "adopt"} else 1)
        meta_ops = [op for op in ordered if op["op"] in {"definition", "adopt"}]
        content_ops = [op for op in ordered if op["op"] not in {"definition", "adopt"}]

        for op in meta_ops:
            action = op["op"]
            if action == "definition":
                require("admin" in actions, "definition_permission", "发布定义需要范围管理权限", 403)
                require("secret" in actions, "definition_permission", "发布定义需要完整范围权限", 403)
                value = DefinitionInput.model_validate(op.get("definition"))
                validate_definition(value.spec)
                exists = await self.db.scalar(
                    select(Definition).where(
                        Definition.scope_id == scope.id,
                        Definition.key == value.key,
                        Definition.version == value.version,
                    )
                )
                require(exists is None, "definition_version", "定义版本已存在，不得覆盖", 409)
                definition = Definition(
                    scope_id=scope.id, key=value.key, version=value.version, spec=value.spec
                )
                self.db.add(definition)
                await self.db.flush()
                config = copy.deepcopy(scope.config)
                config.setdefault("definitions", {})[value.key] = definition.id
                scope.config = config
                impacts.append({"kind": "definition", "key": value.key, "version": value.version})
            elif action == "adopt":
                target, target_actions = await authorize(self.db, self.actor, op.get("target_scope"), "read")
                require(
                    "export" in target_actions and "secret" in target_actions,
                    "share_permission",
                    "完整范围采用需要来源导出与秘密内容权限",
                    403,
                )
                require(target.id != scope.id, "adoption", "不能采用自身")
                pin = op.get("target_version")
                require(isinstance(pin, int) and 0 <= pin <= target.version, "adoption", "采用版本无效")
                config = copy.deepcopy(scope.config)
                config.setdefault("adoptions", {})[target.id] = pin
                scope.config = config
                impacts.append({"kind": "adoption", "scope_id": target.id, "version": pin})

        if not content_ops:
            if defer_scope_bump:
                scope.version = target_version
            return impacts

        # Batch preload referenced Entity, latest Revision, and Definition rows
        preload_ids: set[str] = set()
        create_kinds: set[str] = set()
        for op in content_ops:
            eid = op.get("entity_id")
            if isinstance(eid, str) and eid:
                preload_ids.add(eid)
            if op["op"] == "create" and isinstance(op.get("kind"), str) and op["kind"]:
                create_kinds.add(op["kind"])
            _collect_data_ref_candidates(op.get("data"), preload_ids)
            if op["op"] in {"fact", "name"} and isinstance(op.get("fact"), dict):
                fdict = op["fact"]
                for fk in ("object_id", "chapter_id"):
                    fv = fdict.get(fk)
                    if isinstance(fv, str) and fv:
                        preload_ids.add(fv)
                fsrc = fdict.get("source")
                if isinstance(fsrc, dict) and isinstance(fsrc.get("entity_id"), str) and fsrc["entity_id"]:
                    preload_ids.add(fsrc["entity_id"])

        entities_by_id: dict[str, Entity] = {}
        if preload_ids:
            loaded_entities = (
                await self.db.scalars(select(Entity).where(Entity.id.in_(preload_ids)))
            ).all()
            entities_by_id = {e.id: e for e in loaded_entities}

        # Use pre-bump revision limit so lineage lookup matches committed baseline
        as_of_baseline = target_version - 1
        current_by_id: dict[str, dict] = {}
        if preloaded_raw:
            for k, v in preloaded_raw.items():
                current_by_id[k] = copy.deepcopy(v)
        missing_rev_ids = set(entities_by_id.keys()) - set(current_by_id.keys())
        if missing_rev_ids:
            rev_stmt = (await self.revision_query(scope, as_of=as_of_baseline)).where(
                Revision.entity_id.in_(missing_rev_ids)
            )
            for r in (await self.db.scalars(rev_stmt)).all():
                current_by_id[r.entity_id] = {
                    **r.body,
                    "id": r.entity_id,
                    "revision": r.id,
                    "version": f"{r.scope_id}:{r.version}",
                    "content_hash": r.content_hash,
                }

        # Preload second-degree reference targets (e.g. existing parent_id not touched in op.data)
        extra_ref_ids: set[str] = set()
        for cur_obj in current_by_id.values():
            _collect_data_ref_candidates(cur_obj.get("data"), extra_ref_ids)
        extra_ref_ids -= preload_ids
        if extra_ref_ids:
            more_entities = (
                await self.db.scalars(select(Entity).where(Entity.id.in_(extra_ref_ids)))
            ).all()
            if more_entities:
                for e in more_entities:
                    entities_by_id[e.id] = e
                more_rev_stmt = (await self.revision_query(scope, as_of=as_of_baseline)).where(
                    Revision.entity_id.in_({e.id for e in more_entities})
                )
                for r in (await self.db.scalars(more_rev_stmt)).all():
                    current_by_id[r.entity_id] = {
                        **r.body,
                        "id": r.entity_id,
                        "revision": r.id,
                        "version": f"{r.scope_id}:{r.version}",
                        "content_hash": r.content_hash,
                    }

        # Batch preload Definitions (from preloaded_defs & session identity map first, then 1 query if needed)
        defs_by_id: dict[str, Definition] = dict(preloaded_defs) if preloaded_defs else {}
        pinned_defs: dict[str, str] = dict((scope.config or {}).get("definitions") or {})
        needed_def_ids = {
            obj.get("definition_id") for obj in current_by_id.values() if obj.get("definition_id")
        } | {did for did in pinned_defs.values() if did} | {
            op["definition_id"] for op in content_ops if isinstance(op.get("definition_id"), str)
        }
        for obj in self.db.identity_map.values():
            if isinstance(obj, Definition) and obj.id in needed_def_ids:
                defs_by_id[obj.id] = obj
        missing_def_ids = needed_def_ids - set(defs_by_id.keys())
        unpinned_create_kinds = {k for k in create_kinds if k not in pinned_defs}
        if missing_def_ids or unpinned_create_kinds:
            def_clauses = []
            if missing_def_ids:
                def_clauses.append(Definition.id.in_(missing_def_ids))
            if unpinned_create_kinds:
                def_clauses.append(
                    (Definition.scope_id == SYSTEM_SCOPE)
                    & (Definition.version == 1)
                    & Definition.key.in_(unpinned_create_kinds)
                )
            for d in (await self.db.scalars(select(Definition).where(or_(*def_clauses)))).all():
                defs_by_id[d.id] = d

        defs_by_key: dict[str, ResolvedDefinition] = {}
        for d in defs_by_id.values():
            if d.scope_id == SYSTEM_SCOPE and d.version == 1 and d.key not in pinned_defs:
                defs_by_key[d.key] = ResolvedDefinition(d)
        for k, did in pinned_defs.items():
            if did in defs_by_id:
                defs_by_key[k] = ResolvedDefinition(defs_by_id[did])

        async def _get_def_by_key(kind_key: str) -> ResolvedDefinition:
            if kind_key in defs_by_key:
                return defs_by_key[kind_key]
            resolved = await self.definition(scope, kind_key)
            defs_by_key[kind_key] = resolved
            return resolved

        async def _get_def_by_id(def_id: str | None) -> ResolvedDefinition | None:
            if not def_id:
                return None
            d = defs_by_id.get(def_id)
            if d is None:
                d = await self.db.get(Definition, def_id)
                if d is not None:
                    defs_by_id[def_id] = d
            return ResolvedDefinition(d) if d is not None else None

        lineage_ids = {sid for sid, _ in await self.lineage(scope, as_of=as_of_baseline)} | {scope.id}
        foreign_ref_cache: dict[tuple[str, bool], dict] = {}

        async def _fast_ref(ref_id: str, *, allow_secret: bool | None = None) -> dict:
            sec_ok = ("secret" in actions) if allow_secret is None else (allow_secret and "secret" in actions)
            cur = current_by_id.get(ref_id)
            ent = entities_by_id.get(ref_id)
            if cur is not None and (ent is None or ent.scope_id in lineage_ids):
                require(not cur.get("deleted"), "reference", "引用对象已停用")
                require(not cur.get("secret") or sec_ok, "reference", "引用不可访问")
                return cur
            ck = (ref_id, sec_ok)
            if ck in foreign_ref_cache:
                return foreign_ref_cache[ck]
            resolved = await self.reference(scope, ref_id, secret=sec_ok)
            foreign_ref_cache[ck] = resolved
            return resolved

        staged = {}
        for op in content_ops:
            if op["op"] != "create":
                continue
            entity_id = op["entity_id"]
            exists_in_db = entity_id in entities_by_id or (await self.db.get(Entity, entity_id) is not None)
            require(
                entity_id not in staged and not exists_in_db,
                "identity_exists",
                "对象身份已存在或在同批重复",
                409,
            )
            staged[entity_id] = op

        new_entities: dict[str, Entity] = {}
        dirty_entities: dict[str, tuple[Entity, dict]] = {}
        pending_revisions: dict[str, dict] = {}
        flushed_revisions: dict[str, dict] = {}
        pending_name_facts: list[Fact] = []
        book_order_to_chapter_id: dict[int, str] | None = None

        async def _book_order_to_chapter_id() -> dict[int, str]:
            nonlocal book_order_to_chapter_id
            if book_order_to_chapter_id is not None:
                return book_order_to_chapter_id
            from ncc_data.domain.studio_catalog import ordered_book_chapters

            rev_stmt = await self.revision_query(scope, as_of=as_of_baseline)
            rows = (
                await self.db.scalars(
                    rev_stmt.where(
                        Revision.body["kind"].astext.in_(_STRUCTURAL_ORDER_KINDS)
                    )
                )
            ).all()
            merged: dict[str, dict] = {}
            for r in rows:
                b = r.body
                if not b.get("deleted"):
                    merged[r.entity_id] = {**b, "id": r.entity_id}
            for eid, cur in current_by_id.items():
                if cur.get("kind") in _STRUCTURAL_ORDER_KINDS:
                    if cur.get("deleted"):
                        merged.pop(eid, None)
                    else:
                        merged[eid] = cur
            vols = [v for v in merged.values() if v.get("kind") in _VOLUME_KINDS]
            chs = [c for c in merged.values() if c.get("kind") in _CHAPTER_KINDS]
            ordered = ordered_book_chapters(vols, chs)
            book_order_to_chapter_id = {
                int(c["book_order"]): str(c["id"]) for c in ordered if c.get("id")
            }
            return book_order_to_chapter_id

        def _stage_save_body(identity: Entity, body_val: dict) -> None:
            eid = identity.id
            body_copy = copy.deepcopy(body_val)
            content_hash = digest(body_copy)
            existing_rev = pending_revisions.get(eid) or flushed_revisions.get(eid)
            rev_id = existing_rev["id"] if existing_rev else uid()
            pending_revisions[eid] = {
                "id": rev_id,
                "created_at": utcnow(),
                "scope_id": scope.id,
                "entity_id": eid,
                "version": target_version,
                "body": jsonable(body_copy),
                "content_hash": content_hash,
                "change_id": change.id,
            }
            current_by_id[eid] = {
                **body_copy,
                "id": eid,
                "revision": rev_id,
                "version": f"{scope.id}:{target_version}",
                "content_hash": content_hash,
            }
            if identity.scope_id == scope.id:
                if eid in new_entities:
                    identity.name = body_copy["name"]
                    identity.data = body_copy["data"]
                    identity.text = body_copy["text"]
                    identity.current_version = target_version
                    identity.secret = body_copy["secret"]
                    identity.deleted = body_copy["deleted"]
                    identity.search_vector = func.to_tsvector(
                        "simple", search_tokens(body_copy["name"] + " " + body_copy["text"])
                    )
                else:
                    dirty_entities[eid] = (identity, body_copy)

        async def _flush_pending_writes() -> None:
            nonlocal defer_scope_bump
            if defer_scope_bump:
                scope.version = target_version
                defer_scope_bump = False
            if new_entities:
                self.db.add_all(list(new_entities.values()))
                new_entities.clear()
                await self.db.flush()
            if pending_revisions:
                to_insert = []
                for eid, rev_payload in list(pending_revisions.items()):
                    if eid in flushed_revisions:
                        rev_row = await self.db.get(Revision, rev_payload["id"])
                        if rev_row is not None:
                            rev_row.body = rev_payload["body"]
                            rev_row.content_hash = rev_payload["content_hash"]
                    else:
                        to_insert.append(rev_payload)
                        flushed_revisions[eid] = rev_payload
                pending_revisions.clear()
                if to_insert:
                    await self.db.execute(insert(Revision), to_insert)
            if dirty_entities:
                update_rows = []
                synced_pairs = list(dirty_entities.values())
                dirty_entities.clear()
                for ent, bval in synced_pairs:
                    recalc_ts = (
                        ent.search_vector is None
                        or ent.name != bval["name"]
                        or ent.text != bval["text"]
                    )
                    update_rows.append(
                        jsonable(
                            {
                                "id": ent.id,
                                "name": bval["name"],
                                "data": bval["data"],
                                "text": bval["text"],
                                "secret": bool(bval["secret"]),
                                "deleted": bool(bval["deleted"]),
                                "recalc_ts": recalc_ts,
                                "tokens": (
                                    search_tokens(bval["name"] + " " + bval["text"]) if recalc_ts else ""
                                ),
                            }
                        )
                    )
                await self.db.execute(
                    sql_text(
                        """
                        UPDATE ncc_entity AS e
                        SET name = v.name,
                            data = v.data,
                            text = v.text,
                            current_version = :ver,
                            secret = v.secret,
                            deleted = v.deleted,
                            search_vector = CASE
                                WHEN v.recalc_ts THEN to_tsvector('simple', v.tokens)
                                ELSE e.search_vector
                            END
                        FROM jsonb_to_recordset(CAST(:rows AS jsonb)) AS v(
                            id text,
                            name text,
                            data jsonb,
                            text text,
                            secret boolean,
                            deleted boolean,
                            recalc_ts boolean,
                            tokens text
                        )
                        WHERE e.id = v.id
                        """
                    ),
                    {"ver": target_version, "rows": json.dumps(update_rows, ensure_ascii=False)},
                )
                for ent, bval in synced_pairs:
                    attributes.set_committed_value(ent, "name", bval["name"])
                    attributes.set_committed_value(ent, "data", copy.deepcopy(bval["data"]))
                    attributes.set_committed_value(ent, "text", bval["text"])
                    attributes.set_committed_value(ent, "current_version", target_version)
                    attributes.set_committed_value(ent, "secret", bool(bval["secret"]))
                    attributes.set_committed_value(ent, "deleted", bool(bval["deleted"]))
            if pending_name_facts:
                self.db.add_all(pending_name_facts)
                pending_name_facts.clear()

        for op in content_ops:
            action = op["op"]
            entity_id = op.get("entity_id")
            require(entity_id, "entity_id", "操作必须指定对象")
            if action == "create":
                if staged:
                    max_chapter_pos: int | None = None
                    for pending_id, pending in list(staged.items()):
                        require(
                            pending.get("kind") and pending.get("name"), "entity", "创建必须指定类型和名称"
                        )
                        pending_def = await _get_def_by_key(pending["kind"])
                        require(not pending_def.spec.get("relation"), "kind", "关系类型不能直接作为对象类型")
                        pending_body = {
                            "kind": pending["kind"],
                            "name": pending["name"],
                            "data": copy.deepcopy(pending.get("data", {})),
                            "text": pending.get("text", ""),
                            "secret": pending.get("secret", False),
                            "deleted": False,
                            "definition_id": pending_def.id,
                        }
                        if pending["kind"] in {"chapter", "章节"} and "position" not in pending_body["data"]:
                            if max_chapter_pos is None:
                                from ncc_data.domain.contracts import Query

                                latest = await self.entities(
                                    scope.id,
                                    Query(
                                        kind=pending["kind"],
                                        sort="position",
                                        descending=True,
                                        limit=1,
                                        as_of=as_of_baseline,
                                    ),
                                )
                                max_chapter_pos = max(
                                    [safe_int_position(i["data"].get("position"), 0) for i in latest["items"]]
                                    + [0]
                                )
                            max_chapter_pos += 1
                            pending_body["data"]["position"] = max_chapter_pos
                        validate_values(pending_def.spec, pending_body["data"])
                        pending_entity = Entity(
                            id=pending_id,
                            scope_id=scope.id,
                            kind=pending["kind"],
                            current_version=target_version,
                            name=pending_body["name"],
                            data=pending_body["data"],
                            text=pending_body["text"],
                            secret=pending_body["secret"],
                            deleted=False,
                            search_vector=func.to_tsvector(
                                "simple",
                                search_tokens(pending_body["name"] + " " + pending_body["text"]),
                            ),
                        )
                        entities_by_id[pending_id] = pending_entity
                        new_entities[pending_id] = pending_entity
                        _stage_save_body(pending_entity, pending_body)
                    staged.clear()
                require(op.get("kind") and op.get("name"), "entity", "创建必须指定类型和名称")
                definition = await _get_def_by_key(op["kind"])
                require(not definition.spec.get("relation"), "kind", "关系类型不能直接作为对象类型")
                staged_body = current_by_id[entity_id]
                previous = staged_body
                body = {
                    k: copy.deepcopy(staged_body[k])
                    for k in ("kind", "name", "data", "text", "secret", "deleted", "definition_id")
                }
                identity = entities_by_id[entity_id]
            elif action in {"update", "retire", "restore"}:
                previous = current_by_id.get(entity_id)
                require(previous is not None, "not_found", "对象不存在或不属于当前视图", 404)
                require(not previous.get("secret") or "secret" in actions, "not_found", "对象不可访问", 404)
                identity = entities_by_id.get(entity_id) or await self.db.get(Entity, entity_id)
                if identity is not None:
                    entities_by_id[entity_id] = identity
                body = {
                    k: copy.deepcopy(previous[k])
                    for k in ("kind", "name", "data", "text", "secret", "deleted", "definition_id")
                }
                require(op.get("expected"), "precondition_required", "修改必须携带读取时的版本", 428)
                require(
                    op["expected"] == previous["version"],
                    "precondition",
                    "对象版本已变化，请三方比较",
                    412,
                    current_version=previous["version"],
                )
                definition = await _get_def_by_id(body["definition_id"])
                if op.get("definition_id"):
                    require("secret" in actions, "definition_upgrade", "定义升级需要完整属性权限", 403)
                    adopted = await _get_def_by_key(body["kind"])
                    require(
                        adopted.id == op["definition_id"],
                        "definition_upgrade",
                        "只能显式升级到当前采用的同类型定义",
                    )
                    body["definition_id"], definition = adopted.id, adopted

            if action in {"create", "update", "retire", "restore"}:
                if action == "restore":
                    await _flush_pending_writes()
                    require("secret" in actions, "restore_permission", "历史恢复需要完整范围权限", 403)
                    old = await self.revision(scope.id, entity_id, op.get("revision_id"))
                    body = {
                        k: copy.deepcopy(old[k])
                        for k in ("kind", "name", "data", "text", "secret", "deleted", "definition_id")
                    }
                    definition = await _get_def_by_id(body["definition_id"])
                if action == "update":
                    if op.get("reactivate"):
                        body["deleted"] = False
                    for field in ("name", "text", "secret"):
                        if field in op:
                            body[field] = op[field]
                    body["data"].update(op.get("data", {}))
                    for key in op.get("unset", []):
                        require(
                            not definition.spec["properties"].get(key, {}).get("secret")
                            or "secret" in actions,
                            "secret_field",
                            "无权删除秘密属性",
                            403,
                            field=key,
                        )
                        body["data"].pop(key, None)
                if action == "retire":
                    body["deleted"] = True
                if (
                    body["kind"] in _FORESHADOW_KINDS
                    and action in {"create", "update"}
                    and body["data"].get("plan_state") != "unknown"
                    and body["data"].get("status") not in {"悬置", "待核"}
                    and not body["data"].get("chapter_anchor_missing")
                ):
                    op_data = op.get("data") or {}
                    op_unset = set(op.get("unset") or [])
                    spec_props = definition.spec.get("properties", {})
                    for num_key, id_key in (
                        ("planted_chapter", "planted_chapter_id"),
                        ("expected_chapter", "expected_chapter_id"),
                    ):
                        if id_key not in spec_props or id_key in op_data:
                            continue
                        if num_key in op_unset and num_key not in op_data:
                            body["data"].pop(id_key, None)
                        elif num_key in op_data:
                            num_val = op_data.get(num_key)
                            if isinstance(num_val, int) and not isinstance(num_val, bool) and num_val >= 1:
                                seq_map = await _book_order_to_chapter_id()
                                matched_id = seq_map.get(num_val)
                                if matched_id:
                                    body["data"][id_key] = matched_id
                                else:
                                    body["data"].pop(id_key, None)
                            else:
                                body["data"].pop(id_key, None)
                require(
                    not body["secret"] or "secret" in actions, "secret_field", "无权创建或修改秘密内容", 403
                )
                validate_values(definition.spec, body["data"])
                await self._validate_refs(
                    scope,
                    definition.spec,
                    body["data"],
                    actions,
                    previous.get("data") if action != "create" else None,
                    resolve_ref=lambda r: _fast_ref(r, allow_secret="secret" in actions),
                )
                parent_id = body["data"].get("parent_id")
                visited = {entity_id}
                while parent_id:
                    require(
                        parent_id not in visited and len(visited) < 100, "hierarchy_cycle", "层级关系形成循环"
                    )
                    visited.add(parent_id)
                    parent = await _fast_ref(parent_id, allow_secret=True)
                    parent_id = parent.get("data", {}).get("parent_id")
                _stage_save_body(identity, body)
                if body["kind"] in _STRUCTURAL_ORDER_KINDS:
                    book_order_to_chapter_id = None
                if action == "create" or body["name"] != previous["name"]:
                    pending_name_facts.append(
                        Fact(
                            scope_id=scope.id,
                            subject_id=entity_id,
                            predicate="name",
                            category="name",
                            value={"label": body["name"], "language": "zh", "context": "default"},
                            recorded_from=target_version,
                            source={"kind": "author", "change_id": change.id},
                            change_id=change.id,
                        )
                    )
                impacts.append(
                    {
                        "kind": action,
                        "entity_id": entity_id,
                        "name": body["name"],
                        "review_stale": action == "update" and "text" in op,
                    }
                )
            elif action in {"fact", "name"}:
                await _flush_pending_writes()
                await self.db.flush()
                value = FactInput.model_validate(op.get("fact"))
                if action == "name":
                    require(value.category == "name", "name", "名称记录必须使用name类别")
                await self._assert_fact(scope, entity_id, value, change.id, actions)
                impacts.append({"kind": value.category, "entity_id": entity_id, "predicate": value.predicate})
                await self.db.flush()
            elif action == "retract":
                await _flush_pending_writes()
                await self.db.flush()
                old = await self.db.get(Fact, op.get("fact_id"))
                require(not old or not old.secret or "secret" in actions, "not_found", "事实不可访问", 404)
                active_ids = {f.id for f in await self.raw_facts(scope)}
                require(
                    old is not None and old.id in active_ids and old.subject_id == entity_id,
                    "fact",
                    "事实不存在或已撤回",
                )
                if old.scope_id == scope.id:
                    old.recorded_to = scope.version
                else:
                    self.db.add(
                        Fact(
                            scope_id=scope.id,
                            subject_id=entity_id,
                            predicate=old.predicate,
                            category="retraction",
                            value={},
                            recorded_from=scope.version,
                            supersedes=old.id,
                            source={"kind": "author", "change_id": change.id},
                            change_id=change.id,
                        )
                    )
                impacts.append({"kind": "retraction", "fact_id": old.id})
                await self.db.flush()
            else:
                raise DomainError("operation", "未知变更操作")

        await _flush_pending_writes()
        if not defer_scope_bump:
            await self.db.flush()
        return impacts

    async def _assert_fact(self, scope, subject_id, value, change_id, actions):
        subject = await self.reference(scope, subject_id, secret="secret" in actions)
        value.secret |= bool(subject.get("secret"))
        require(not value.secret or "secret" in actions, "secret_field", "无权编辑秘密关系", 403)
        require(
            value.source.get("kind") in {"author", "text", "reference", "ai", "inference"},
            "source",
            "事实必须说明来源类型",
        )
        if value.category == "relation":
            require(value.object_id, "relation", "已确认关系必须有已解析目标")
        if value.object_id:
            target = await self.reference(scope, value.object_id, secret="secret" in actions)
            value.secret |= bool(target.get("secret"))
        if value.chapter_id:
            chapter = await self.reference(scope, value.chapter_id, secret="secret" in actions)
            value.secret |= bool(chapter.get("secret"))
            require(
                chapter["kind"] in {"chapter", "章节", "scene", "场景"}, "chapter", "叙述锚点必须是章节或场景"
            )
        if value.world_from is not None or value.world_to is not None:
            require(
                value.calendar
                and (value.world_to is None or value.world_from is None or value.world_to > value.world_from),
                "world_interval",
                "时间区间必须有历法，终点大于起点（半开区间）",
            )
        if value.category == "belief":
            require(
                value.value.get("stance") in {"knows", "suspects", "misbelieves", "unaware", "denies"},
                "belief",
                "角色认知必须有信念状态",
            )
            require(value.value.get("proposition"), "belief", "认知必须针对明确命题")
        if value.source.get("entity_id"):
            source = await self.reference(scope, value.source["entity_id"], secret="secret" in actions)
            value.secret |= bool(source.get("secret"))
            if value.source.get("revision") == "$change":
                revision = await self.db.get(Revision, source["revision"])
                require(revision.change_id == change_id, "source_revision", "当前变更未产生该来源修订")
                value.source = {**value.source, "revision": source["revision"]}
            else:
                require(
                    value.source.get("revision") == source["revision"], "source_revision", "来源修订已过期"
                )
            quote = value.source.get("quote")
            require(quote and quote in source["text"], "source_quote", "来源证据不可定位")
        active = await self.raw_facts(scope)
        if value.supersedes:
            old = next((f for f in active if f.id == value.supersedes), None)
            require(not old or not old.secret or "secret" in actions, "not_found", "事实不可访问", 404)
            require(
                old is not None and old.subject_id == subject_id and old.predicate == value.predicate,
                "supersedes",
                "修正必须绑定同一对象及命题的有效事实",
            )
            if old.scope_id == scope.id:
                old.recorded_to = scope.version
            active = [f for f in active if f.id != old.id]
        if value.category == "relation":
            definition = await self.definition(scope, "rel:" + value.predicate)
            spec = definition.spec
            subject = await self.reference(scope, subject_id)
            require(
                not spec.get("source_kinds") or subject["kind"] in spec["source_kinds"],
                "relation_type",
                "关系起点类型不符",
            )
            require(
                not spec.get("target_kinds") or target["kind"] in spec["target_kinds"],
                "relation_type",
                "关系终点类型不符",
            )
            others = [f for f in active if f.category == "relation" and f.predicate == value.predicate]
            if spec.get("exclusive_target"):
                for f in others:
                    if f.object_id != value.object_id:
                        continue
                    same_calendar = f.calendar == value.calendar
                    overlap = (
                        f.world_to is None or value.world_from is None or f.world_to > value.world_from
                    ) and (value.world_to is None or f.world_from is None or value.world_to > f.world_from)
                    require(
                        same_calendar and not overlap,
                        "exclusive_relation",
                        "排他关系时间重叠或历法无法比较",
                        409,
                        fact_id=f.id,
                    )
            if spec.get("acyclic"):
                edges = {}
                for f in others:
                    edges.setdefault(f.subject_id, []).append(f.object_id)
                todo, seen = [value.object_id], set()
                while todo:
                    node = todo.pop()
                    require(node != subject_id, "relation_cycle", "关系形成循环")
                    if node not in seen:
                        seen.add(node)
                        todo.extend(edges.get(node, []))
        self.db.add(
            Fact(
                scope_id=scope.id,
                subject_id=subject_id,
                change_id=change_id,
                recorded_from=scope.version,
                **value.model_dump(exclude={"predicate"}),
                predicate=value.predicate,
            )
        )
