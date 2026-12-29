"""Authenticated direct PostgreSQL access shared by read-only MCP and the full CLI."""

from contextlib import asynccontextmanager

from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError

from ncc_data.application.security import authenticate, authorize
from ncc_data.application.service import Service
from ncc_data.domain.access import DirectChange
from ncc_data.domain.contracts import ChangeInput, Query, StateQuery
from ncc_data.persistence.database import database
from ncc_data.persistence.models import Receipt
from ncc_shared.errors import DomainError, require
from ncc_shared.serialization import digest, jsonable

READ_OPERATIONS = frozenset(
    {
        "scopes",
        "scope",
        "definitions",
        "search",
        "entity",
        "facts",
        "history",
        "revision",
        "character_timeline",
        "foreshadowing_debt",
        "information_asymmetry",
    }
)


class DataAccess:
    def __init__(self, settings, token="", factory=None):
        self.settings, self.token = settings, token
        self.engine = None
        if factory is None:
            try:
                self.engine, factory = database(settings.database_url)
            except SQLAlchemyError:
                raise DomainError(
                    "database_configuration", "数据库连接配置无效；连接凭据不会输出", 503
                ) from None
        self.factory = factory

    async def close(self):
        if self.engine is not None:
            await self.engine.dispose()

    @asynccontextmanager
    async def transaction(self, readonly=True, authenticated=True):
        if authenticated:
            require(
                bool(self.token),
                "credential_required",
                "请在config/.env配置范围凭据NCC_API_TOKEN；MCP可使用专用NCC_MCP_TOKEN",
                401,
            )
        try:
            async with self.factory() as db, db.begin():
                if readonly:
                    await db.execute(text("SET TRANSACTION READ ONLY"))
                await db.execute(text("SET LOCAL statement_timeout = '15000ms'"))
                actor = None
                if authenticated:
                    actor, session = await authenticate(db, self.token)
                    require(session.kind == "cli", "credential_kind", "直接数据操作必须使用独立范围凭据", 403)
                yield db, Service(db, actor) if actor else None
        except SQLAlchemyError:
            raise DomainError(
                "database_unavailable",
                "数据库连接或操作失败，请核查既定连接、迁移状态与权限；连接凭据不会输出",
                503,
            ) from None

    async def status(self):
        async with self.transaction(authenticated=False) as (db, _):
            row = (
                await db.execute(
                    text(
                        "SELECT current_database(), current_setting('transaction_read_only'), to_regclass('public.ncc_scope') IS NOT NULL"
                    )
                )
            ).one()
            return {
                "configured": True,
                "connected": True,
                "database": row[0],
                "read_only": row[1] == "on",
                "schema_ready": row[2],
                "profile": self.settings.profile,
            }

    async def read(self, operation, scope_id=None, entity_id=None, revision_id=None, query=None):
        require(operation in READ_OPERATIONS, "read_operation", "此通道仅支持已登记的读取操作")
        require(operation == "scopes" or bool(scope_id), "scope_required", "读取需要明确作品/资料范围")
        if operation in {"entity", "history", "revision"}:
            require(bool(entity_id), "entity_required", "读取需要对象ID")
        if operation == "revision":
            require(bool(revision_id), "revision_required", "读取需要修订ID")
        raw_query = dict(query or {})
        parsed = (
            None
            if operation in {"character_timeline", "foreshadowing_debt", "information_asymmetry"}
            else (StateQuery if operation == "facts" else Query).model_validate(raw_query)
        )
        async with self.transaction() as (_, service):
            if operation == "scopes":
                result = await service.scopes()
            elif operation == "scope":
                result = await service.scope_info(scope_id)
            elif operation == "definitions":
                result = await service.definitions(scope_id)
            elif operation == "search":
                result = await service.entities(scope_id, parsed)
            elif operation == "entity":
                result = await service.entity(scope_id, entity_id, parsed)
            elif operation == "facts":
                result = await service.facts(scope_id, parsed)
            elif operation == "history":
                result = await service.history(scope_id, entity_id)
            elif operation == "revision":
                result = await service.revision(scope_id, entity_id, revision_id)
            elif operation == "character_timeline":
                name = str(raw_query.get("name") or "").strip()
                require(bool(name), "character_required", "查询人物轨迹需要提供角色名")
                ent_res = await service.entities(scope_id, Query(q=name, limit=20))
                items = ent_res.get("items") or []
                matched = [
                    it
                    for it in items
                    if name in str(it.get("name") or "") or name in str(it.get("data") or "")
                ]
                fact_rows = []
                for ent in matched[:5]:
                    eid = ent.get("id")
                    if eid:
                        fres = await service.facts(scope_id, StateQuery(subject_id=eid, limit=50))
                        fact_rows.extend(fres.get("items") or [])
                result = {"character": name, "entities": matched[:5], "timeline_facts": fact_rows[:80]}
            elif operation == "foreshadowing_debt":
                cur_ch = raw_query.get("current_chapter")
                ent_res = await service.entities(
                    scope_id, Query(kinds=["foreshadow", "伏笔", "暗线", "悬念"], limit=200)
                )
                open_items, overdue_items = [], []
                for it in ent_res.get("items") or []:
                    data = it.get("data") or {}
                    st = str(data.get("status") or "开放")
                    if st in {"已兑现", "resolved", "已作废", "dropped"}:
                        continue
                    open_items.append(it)
                    exp = data.get("expected_chapter")
                    if isinstance(cur_ch, int) and isinstance(exp, int) and cur_ch > exp:
                        overdue_items.append(it)
                result = {
                    "current_chapter": cur_ch,
                    "open_count": len(open_items),
                    "overdue_count": len(overdue_items),
                    "open_items": open_items[:50],
                    "overdue_items": overdue_items[:30],
                }
            else:
                cutoff = raw_query.get("cutoff_chapter")
                fres = await service.facts(scope_id, StateQuery(limit=200))
                items = fres.get("items") or []
                author_truth, reader_known, character_known = [], [], []
                for row in items:
                    cat = str(row.get("category") or "")
                    vis = str(row.get("visibility") or "public")
                    if vis != "public":
                        author_truth.append(row)
                    else:
                        reader_known.append(row)
                    if cat in {"knowledge", "知情", "认知"}:
                        character_known.append(row)
                result = {
                    "cutoff_chapter": cutoff,
                    "author_truth_count": len(author_truth),
                    "reader_known_count": len(reader_known),
                    "character_known_count": len(character_known),
                    "author_truth": author_truth[:40],
                    "reader_known": reader_known[:40],
                    "character_known": character_known[:40],
                }
            return jsonable(result)

    async def apply(self, scope_id, payload):
        value = DirectChange.model_validate(payload)
        original_hash = digest(value.model_dump(mode="json", exclude={"request_id"}))
        async with self.transaction(readonly=False) as (db, service):
            await authorize(db, service.actor, scope_id, "adopt", lock=True)
            await authorize(db, service.actor, scope_id, "edit")
            previous = await db.scalar(
                select(Receipt).where(
                    Receipt.scope_id == scope_id,
                    Receipt.actor_id == service.actor.id,
                    Receipt.key == value.request_id,
                )
            )
            if previous is not None:
                require(
                    previous.result.get("direct_input_hash") == original_hash,
                    "idempotency_reuse",
                    "同一请求ID不能用于不同变更",
                    409,
                )
                await service.change(scope_id, previous.result["change_id"], "adopt")
                return jsonable(previous.result)
            change = await service.create_change(
                scope_id, ChangeInput.model_validate(value.model_dump(exclude={"request_id"}))
            )
            extra = {
                "request_id": value.request_id,
                "direct_input_hash": original_hash,
                "entity_ids": [op["entity_id"] for op in change["operations"] if op.get("entity_id")],
            }
            service._receipt_extra = extra
            result = await service.adopt(scope_id, change["id"], value.request_id)
            receipt = await db.scalar(
                select(Receipt).where(
                    Receipt.scope_id == scope_id,
                    Receipt.actor_id == service.actor.id,
                    Receipt.key == value.request_id,
                )
            )
            result = {**result, **extra}
            if receipt is not None and receipt.result != result:
                receipt.result = result
            return jsonable(result)
