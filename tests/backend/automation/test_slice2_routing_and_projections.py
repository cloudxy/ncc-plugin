"""Slice 2 real PostgreSQL (ncc-dev) + FastAPI HTTP + ChatProvider (HTTP & CLI OAuth) integration tests.

Verifies:
1. Independent mechanical_precheck -> judge_continuity -> judge_pulse substeps over HTTP & CLI OAuth,
   writing separate immutable Assessment rows (`scheme='continuity'` + `scheme='P1'`) with full 64-char SHA-256.
2. Hard-gate veto: `continuity=fail` AND `continuity=unknown`/`decidable<0.8` paired with `pulse` 95.0 (`qualified`)
   strictly block `qualified` routing, `accept_task(automatic=True)` (`409 hard_gate`), and manual `accept_task`.
3. `capability_hash` drift returns `409 base_or_capability_drifted`; `role_compiler_enabled=False` reverts ONLY
   prompt templates while Slice 1b `verify_outbound_bytes` remains enforced.
4. `plight` & `units` bidirectional `workspace_commit` <-> Studio PUT <-> `workspace_snapshot` 2-round idempotency,
   `/studio/reorder` dynamic recalculation, future plight/unit outbound byte blocking, and authorized read-only
   temporal + `secret` projections for `知识台账`, `知情台账`, and `状态事件`.
"""

from __future__ import annotations

import base64
import json
import secrets
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import delete, select, update

from ncc_data.api.app import create_app
from ncc_data.application.knowledge.workspace_sync import EVENTS_PATH, FACTS_PATH, KNOWLEDGE_PATH
from ncc_data.application.service import Service
from ncc_data.creation.gateway import ChatProvider
from ncc_data.creation.isolation import CAPABILITY_HASH
from ncc_data.creation.worker import Worker, accept_task, create_task
from ncc_data.domain.contracts import (
    ChangeInput,
    CreationInput,
    DelegationInput,
    Intervention,
    MemberInput,
    ScopeInput,
)
from ncc_data.persistence.models import Assessment, Job, Membership, User, uid
from ncc_data.runtime.settings import Settings
from ncc_shared.capabilities import LEGACY_STAGE_PROMPTS
from ncc_shared.errors import DomainError
from ncc_shared.quality.policy import POLICY, POLICY_HASH
from ncc_shared.serialization import digest
from tests.backend.automation.test_scoring import report


async def _commit_ops(svc: Service, sid: str, ops: list[dict], title: str = "init"):
    info = await svc.scope_info(sid)
    chg = await svc.create_change(
        sid, ChangeInput.model_validate({"title": title, "base_version": info["version"], "operations": ops})
    )
    return await svc.adopt(sid, chg["id"], f"s2-{uuid4().hex[:10]}")


async def _cleanup_scopes(factory, scope_ids: list[str]):
    if not scope_ids:
        return
    async with factory() as db, db.begin():
        await db.execute(
            update(Job)
            .where(Job.scope_id.in_(scope_ids), Job.state.in_(["queued", "running", "paused", "waiting"]))
            .values(state="cancelled", cancel_requested=True, lease_token=None, lease_until=None)
        )
        await db.execute(delete(Membership).where(Membership.scope_id.in_(scope_ids)))


def _make_slice2_chat_provider(
    captured: list[dict],
    *,
    write_text: str = "灯下的选择。寒雨敲打窗棂，沈砚将半枚焦痕铜片收入袖中，推门步入夜雾。",
    continuity_reply: dict | None = None,
    pulse_score: float = 4.75,
    role_compiler_enabled: bool = True,
):
    """Real ChatProvider via httpx.MockTransport inspecting compiled role prompts and packets."""

    def handler(request: httpx.Request) -> httpx.Response:
        raw_bytes = request.content.decode("utf-8")
        body = json.loads(raw_bytes)
        system_msg = body["messages"][0]["content"]
        user_msg = body["messages"][1]["content"]
        parsed = json.loads(user_msg)
        if "连续性硬伤审计" in system_msg:
            role = "continuity"
            rep = continuity_reply or {
                "hard": "pass",
                "coverage": "complete",
                "decidable": 0.95,
                "observations": [],
                "summary": "连续性与视角纪律核验通过。",
                "suggestions": [],
            }
            content = json.dumps(rep, ensure_ascii=False)
        elif "独立评价者" in system_msg:
            role = "story-editor" if "story-editor" in system_msg else "pulse"
            scheme = next(k for k, r in POLICY["profiles"].items() if r == parsed["rubric"])
            # 4.75 / 5.0 => 95.0 score!
            content = json.dumps(report(scheme, pulse_score), ensure_ascii=False)
        elif "修订编辑" in system_msg:
            role = "editor"
            content = json.dumps({"text": write_text, "data": {}, "claims": []}, ensure_ascii=False)
        elif "故事编辑" in system_msg:
            role = "outliner"
            content = json.dumps(
                {"text": "起：夜雨逼近；承：灯下抉择；转：铜片显踪；合：破门出击。", "data": {}, "claims": []},
                ensure_ascii=False,
            )
        else:
            role = "writer"
            content = json.dumps({"text": write_text, "data": {}, "claims": []}, ensure_ascii=False)

        captured.append({"role": role, "system": system_msg, "user": user_msg, "parsed": parsed})
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": content}}], "usage": {"total_tokens": 110}},
        )

    settings = Settings(
        database_url="unused",
        model_url="https://mock-gateway.local/v1",
        model_key="sk-slice2-test",
        writer_model="mock-writer",
        judge_model="mock-judge",
        model_timeout=10.0,
        role_compiler_enabled=role_compiler_enabled,
    )
    return settings, ChatProvider(settings, transport=httpx.MockTransport(handler))


async def test_slice2_independent_continuity_pulse_and_hard_gate_veto(store):
    """Covers decoupled continuity+pulse Assessments, continuity=fail/unknown + pulse=95 veto, and CLI OAuth."""
    factory, ids = store
    created_scopes: list[str] = []
    try:
        async with factory() as db, db.begin():
            svc = Service(db, await db.get(User, ids[0]))
            sid = (await svc.create_scope(ScopeInput(name="切片2独立评审书", kind="book")))["id"]
            created_scopes.append(sid)
            ch4_id = str(uuid4())
            # Put 4 chapters so ch4 has book_order=4 (>3, eligible for auto-adoption if qualified!)
            ops = [
                {
                    "op": "create",
                    "entity_id": str(uuid4()),
                    "kind": "chapter",
                    "name": f"第{idx}章",
                    "text": f"第{idx}章正文。",
                    "data": {"position": idx - 1, "status": "done"},
                }
                for idx in (1, 2, 3)
            ]
            ops.append(
                {
                    "op": "create",
                    "entity_id": ch4_id,
                    "kind": "chapter",
                    "name": "第四章 · 暗夜铜片",
                    "text": "第四章旧草稿。",
                    "data": {"position": 3, "status": "draft"},
                }
            )
            await _commit_ops(svc, sid, ops)

            # Grant author_trial delegation covering ch4 so automatic adoption is exercised directly
            deleg = await svc.create_delegation(
                sid,
                DelegationInput(
                    target_ids=[ch4_id],
                    schemes=["P1", "P2", "P5"],
                    hours=12,
                    count=5,
                    mode="author_trial",
                    note="切片2硬伤否决验证",
                ),
            )
            deleg_id = deleg["id"]

            # Job 1: continuity=FAIL + pulse=95.0 (qualified) -> MUST VETO both qualified & auto-adoption & manual adopt!
            job_fail = await create_task(
                svc,
                sid,
                CreationInput(
                    objective="起草第四章",
                    scheme="P1",
                    kind="chapter",
                    name="第四章 · 暗夜铜片",
                    entity_id=ch4_id,
                    delegation_id=deleg_id,
                    max_revisions=0,
                    independent_continuity=True,
                ),
            )
            jid_fail = job_fail["id"]

        cap_fail: list[dict] = []
        s_fail, p_fail = _make_slice2_chat_provider(
            cap_fail,
            continuity_reply={
                "hard": "fail",
                "coverage": "complete",
                "decidable": 0.95,
                "observations": [
                    {"severity": "critical", "quote": "半枚焦痕铜片", "reason": "铜片在前章已毁，此处出现冲突"}
                ],
                "summary": "发现致命设定矛盾。",
                "suggestions": ["将铜片改为旧残片印记"],
            },
            pulse_score=4.5,  # 90.0 score (qualified under P1 threshold 80)
        )
        assert await Worker(factory, s_fail, p_fail).run_job(jid_fail) is True

        # Verify decoupled fresh roles ran in order: outliner -> story-editor -> writer -> continuity -> pulse
        roles_run = [c["role"] for c in cap_fail]
        assert roles_run == ["outliner", "story-editor", "writer", "continuity", "pulse"]
        cont_req = next(c for c in cap_fail if c["role"] == "continuity")
        pulse_req = next(c for c in cap_fail if c["role"] == "pulse")
        assert "mechanical_precheck" in cont_req["parsed"]
        assert "mechanical_precheck" in pulse_req["parsed"]
        # Pulse MUST NOT see continuity's verdict (independent blind evaluation)
        assert "铜片在前章已毁" not in pulse_req["user"]

        async with factory() as db, db.begin():
            svc = Service(db, await db.get(User, ids[0]))
            row_fail = await svc.job(sid, jid_fail)
            # Even though pulse scored 90.0 (qualified), continuity=fail vetoed qualified & auto-adoption!
            assert row_fail.state == "waiting"
            cand = row_fail.result["candidates"][-1]
            assert cand["evaluation"]["verdict"] == "qualified"
            assert cand["continuity_evaluation"]["verdict"] == "blocked"
            assert cand["mechanical_precheck"]["status"] == "ready"
            assert row_fail.result.get("auto_hold", {}).get("code") == "hard_gate"

            # Verify two separate immutable Assessment rows exist in PostgreSQL
            cont_row = await db.get(Assessment, cand["continuity_assessment_id"])
            pulse_row = await db.get(Assessment, cand["assessment_id"])
            assert cont_row is not None and cont_row.scheme == "continuity" and cont_row.score is None
            assert cont_row.verdict == "blocked"
            assert cont_row.content_hash == digest(cand["text"]) and len(cont_row.content_hash) == 64
            assert cont_row.policy_hash == POLICY_HASH
            assert cont_row.report["capability_hash"] == CAPABILITY_HASH
            assert pulse_row is not None and pulse_row.scheme == "P1" and pulse_row.verdict == "qualified"

            # Manual accept_task MUST also reject with 409 hard_gate!
            with pytest.raises(DomainError) as exc_manual:
                await accept_task(svc, sid, jid_fail, f"man-{uuid4().hex[:8]}", automatic=False)
            assert exc_manual.value.code == "hard_gate" and exc_manual.value.status == 409

            # Job 2: continuity=UNKNOWN (decidable < 0.8) + pulse=90.0 (qualified) -> MUST ALSO VETO!
            job_unk = await create_task(
                svc,
                sid,
                CreationInput(
                    objective="起草第四章未知硬伤反例",
                    scheme="P1",
                    kind="chapter",
                    name="第四章 · 暗夜铜片",
                    entity_id=ch4_id,
                    delegation_id=deleg_id,
                    max_revisions=0,
                    independent_continuity=True,
                ),
            )
            jid_unk = job_unk["id"]

        cap_unk: list[dict] = []
        s_unk, p_unk = _make_slice2_chat_provider(
            cap_unk,
            continuity_reply={
                "hard": "unknown",
                "coverage": "complete",
                "decidable": 0.65,
                "observations": [],
                "summary": "缺少关键前情依据，无法判定。",
                "suggestions": [],
            },
            pulse_score=4.5,
        )
        assert await Worker(factory, s_unk, p_unk).run_job(jid_unk) is True
        async with factory() as db, db.begin():
            svc = Service(db, await db.get(User, ids[0]))
            row_unk = await svc.job(sid, jid_unk)
            assert row_unk.state == "waiting"
            assert row_unk.result.get("auto_hold", {}).get("code") == "hard_gate"
            with pytest.raises(DomainError) as exc_unk:
                await accept_task(svc, sid, jid_unk, f"unk-{uuid4().hex[:8]}", automatic=True)
            assert exc_unk.value.code == "hard_gate" and exc_unk.value.status == 409

            # Job 3: continuity=PASS + pulse=90.0 -> auto-adopts cleanly AND archives both Assessments!
            job_pass = await create_task(
                svc,
                sid,
                CreationInput(
                    objective="起草第四章双通过正例",
                    scheme="P1",
                    kind="chapter",
                    name="第四章 · 暗夜铜片",
                    entity_id=ch4_id,
                    delegation_id=deleg_id,
                    max_revisions=0,
                    independent_continuity=True,
                ),
            )
            jid_pass = job_pass["id"]

        cap_pass: list[dict] = []
        s_pass, p_pass = _make_slice2_chat_provider(cap_pass, pulse_score=4.5)
        assert await Worker(factory, s_pass, p_pass).run_job(jid_pass) is True
        async with factory() as db, db.begin():
            svc = Service(db, await db.get(User, ids[0]))
            row_pass = await svc.job(sid, jid_pass)
            assert row_pass.state == "applied"
            summary_list = await svc.jobs(sid, summary=True)
            pass_summary = next(j for j in summary_list if j["id"] == jid_pass)
            assert pass_summary["result"]["continuity_verdict"] == "pass"
            assert pass_summary["result"]["mechanical_status"] == "ready"
            applied_assessments = (
                await db.scalars(
                    select(Assessment).where(
                        Assessment.scope_id == sid,
                        Assessment.entity_id == ch4_id,
                        Assessment.scheme == "continuity",
                    )
                )
            ).all()
            assert any((a.report or {}).get("applied_from") for a in applied_assessments)

        # Job 4: CLI OAuth runner compatibility for independent continuity + pulse!
        cli_calls: list[tuple[str, str]] = []

        def fake_cli_runner(provider_name, model, system, prompt, timeout, env):
            cli_calls.append((provider_name, system))
            parsed = json.loads(prompt)
            if "连续性硬伤审计" in system:
                return json.dumps(
                    {
                        "hard": "pass",
                        "coverage": "complete",
                        "decidable": 0.9,
                        "observations": [],
                        "summary": "CLI OAuth 连续性审计通过。",
                        "suggestions": [],
                    },
                    ensure_ascii=False,
                )
            if "独立评价者" in system:
                scheme = next(k for k, r in POLICY["profiles"].items() if r == parsed["rubric"])
                return json.dumps(report(scheme, 4.5), ensure_ascii=False)
            return json.dumps(
                {"text": "灯下的选择。寒雨敲打窗棂，沈砚步入渡口。", "data": {}, "claims": []},
                ensure_ascii=False,
            )

        async with factory() as db, db.begin():
            svc = Service(db, await db.get(User, ids[0]))
            job_cli = await create_task(
                svc,
                sid,
                CreationInput(
                    objective="CLI OAuth 通道验证",
                    scheme="P1",
                    kind="chapter",
                    name="第四章 · 暗夜铜片",
                    entity_id=ch4_id,
                    stages=["write", "judge"],
                    independent_continuity=True,
                ),
            )
            jid_cli = job_cli["id"]
            jrow = await db.get(Job, jid_cli)
            jrow.result = {
                **jrow.result,
                "model_route": {
                    "source": "registry",
                    "by_purpose": {
                        p: {
                            "configuration_id": "sub-grok",
                            "name": "GROK 订阅",
                            "base_url": "",
                            "auth_ref": "NCC_MODEL_KEY",
                            "model_key": "grok-3",
                            "transport": "cli_oauth",
                            "cli_provider": "grok",
                        }
                        for p in ("plan", "write", "revise", "judge")
                    },
                    "second_judge_model": "",
                },
            }
            await db.flush()

        s_cli = Settings(database_url="unused", model_timeout=10)
        p_cli = ChatProvider(s_cli, cli_runner=fake_cli_runner)
        assert await Worker(factory, s_cli, p_cli).run_job(jid_cli) is True
        assert len(cli_calls) == 3  # write -> continuity -> pulse
        assert any("连续性硬伤审计" in sys_p for _, sys_p in cli_calls)
        assert any("独立评价者" in sys_p for _, sys_p in cli_calls)
    finally:
        await _cleanup_scopes(factory, created_scopes)


async def test_slice2_capability_drift_and_template_rollback_safety(store):
    """Verifies capability_hash 409 drift and role_compiler_enabled=False preserving Slice 1b isolation."""
    factory, ids = store
    created_scopes: list[str] = []
    try:
        async with factory() as db, db.begin():
            svc = Service(db, await db.get(User, ids[0]))
            sid = (await svc.create_scope(ScopeInput(name="切片2漂移与回滚书", kind="book")))["id"]
            created_scopes.append(sid)
            ch1_id = str(uuid4())
            await _commit_ops(
                svc,
                sid,
                [
                    {
                        "op": "create",
                        "entity_id": ch1_id,
                        "kind": "chapter",
                        "name": "第一章",
                        "text": "第一章公开内容。",
                        "data": {"position": 0, "status": "draft"},
                    }
                ],
            )
            job_drift = await create_task(
                svc,
                sid,
                CreationInput(objective="漂移测试", scheme="P1", kind="chapter", name="第一章", entity_id=ch1_id, stages=["write"]),
            )
            jid_drift = job_drift["id"]
            # Pause & simulate capability_hash upgrade drift
            await svc.intervene(sid, jid_drift, Intervention(action="pause"))
            jrow = await db.get(Job, jid_drift)
            frozen = dict(jrow.result["frozen_inputs"])
            frozen["fingerprints"] = {**frozen["fingerprints"], "capability_hash": "f" * 64}
            jrow.result = {**jrow.result, "frozen_inputs": frozen}
            await db.flush()
            with pytest.raises(DomainError) as exc_drift:
                await svc.intervene(sid, jid_drift, Intervention(action="resume"))
            assert exc_drift.value.code == "base_or_capability_drifted" and exc_drift.value.status == 409

            # Template rollback flag: role_compiler_enabled=False reverts ONLY templates, NOT byte gate!
            job_ok = await create_task(
                svc,
                sid,
                CreationInput(objective="回滚开关正常起草", scheme="P1", kind="chapter", name="第一章", entity_id=ch1_id, stages=["write"]),
            )
            job_blocked = await create_task(
                svc,
                sid,
                CreationInput(
                    objective="回滚开关拦截审稿词",
                    scheme="P1",
                    kind="chapter",
                    name="第一章",
                    entity_id=ch1_id,
                    stages=["write"],
                    guidance="请按审稿清单与可判定率打分",
                ),
            )
            jid_ok, jid_blk = job_ok["id"], job_blocked["id"]

        cap_ok: list[dict] = []
        s_ok, p_ok = _make_slice2_chat_provider(cap_ok, role_compiler_enabled=False)
        assert await Worker(factory, s_ok, p_ok).run_job(jid_ok) is True
        assert len(cap_ok) == 1
        assert cap_ok[0]["system"] == LEGACY_STAGE_PROMPTS["write"]

        cap_blk: list[dict] = []
        s_blk, p_blk = _make_slice2_chat_provider(cap_blk, role_compiler_enabled=False)
        assert await Worker(factory, s_blk, p_blk).run_job(jid_blk) is True
        assert cap_blk == [], "role_compiler_enabled=False MUST NEVER disable pre-send byte gate!"
        async with factory() as db, db.begin():
            svc = Service(db, await db.get(User, ids[0]))
            blk_row = await svc.job(sid, jid_blk)
            assert blk_row.state == "waiting"
            assert blk_row.result["error"]["code"] == "outbound_isolation_blocked"
    finally:
        await _cleanup_scopes(factory, created_scopes)


async def test_slice2_plight_units_roundtrip_reorder_and_three_ledgers_permissions(store):
    """Verifies bidirectional plight/units sync, reorder recalculation, future-plight byte gate, and 3-ledger permissions."""
    factory, ids = store
    created_scopes: list[str] = []
    suffix = secrets.token_urlsafe(5)
    async with factory() as db:
        author_username = (await db.get(User, ids[0])).username
        member_username = (await db.get(User, ids[1])).username
    try:
        ch1_id, ch2_id, ch3_id = uid(), uid(), uid()
        book_json = {
            "schema_version": 4,
            "title": f"台账同步书-{suffix}",
            "mode": "混合",
            "writing_mode": "serial",
            "stage": "serial",
            "soul": {"question": "守规还是救人", "answer": "", "injustice": "", "ending": "", "status": "暂定", "deadline": "", "arc": "正向"},
            "contract": {"main": "权谋", "extras": [], "poison": ["反派降智"], "signing": {}, "audience": ""},
            "chapters": [
                {"seq": 1, "title": "第一章", "file": "04-正文/第0001章.md", "studio_id": ch1_id, "status": "done", "key": True},
                {"seq": 2, "title": "第二章", "file": "04-正文/第0002章.md", "studio_id": ch2_id, "status": "draft", "key": False},
                {"seq": 3, "title": "第三章", "file": "04-正文/第0003章.md", "studio_id": ch3_id, "status": "planned", "key": False},
            ],
            "volumes": [{"n": 1, "start": 1, "end": None, "status": "open"}],
            "plight": {
                "overhead": "CNRY_FUTURE_PLIGHT 第三章才降临的钦差查账",
                "peers": "同僚落井下石",
                "since_ch": 3,
            },
            "plight_history": [
                {"overhead": "第一章边城封锁令", "shortfall": "粮草见底", "since_ch": 1, "until_ch": 2}
            ],
            "units": [
                {"id": "U1", "start": 1, "end": 2, "title": "第一单元·守城", "status": "closed", "countdown": "三日断粮"},
                {"id": "U2", "start": 3, "end": None, "title": "第二单元·进京", "status": "open", "countdown": "CNRY_FUTURE_UNIT 钦差七日后抵城"},
            ],
            "published_upto": 0,
        }
        files_in = {
            "book.json": (json.dumps(book_json, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
            "04-正文/第0001章.md": "第一章公开正文。\n".encode(),
            "04-正文/第0002章.md": "第二章草稿。\n".encode(),
            "04-正文/第0003章.md": b"",
            FACTS_PATH: (
                json.dumps(
                    {
                        "facts": {
                            "粮价": {
                                "value": "五十文（第3章飙升）",
                                "ch": 3,
                                "source": "第3章市集",
                                "category": "经济",
                                "history": [{"value": "十文（第1章原价）", "ch": 1, "source": "第1章税簿"}],
                            }
                        }
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n"
            ).encode("utf-8"),
            KNOWLEDGE_PATH: (
                json.dumps(
                    {
                        "items": [
                            {
                                "id": "K-0001",
                                "fact": "城门暗道在西角楼下",
                                "since_ch": 1,
                                "known_by": ["读者", "沈砚"],
                                "unknown_to": [],
                                "log": [{"ch": 3, "who": "沈砚"}],
                            },
                            {
                                "id": "K-0002",
                                "fact": "CNRY_AUTHOR_SECRET_KNOW 城主实为叛军内应",
                                "since_ch": 1,
                                "known_by": ["城主"],
                                "unknown_to": ["读者", "沈砚"],
                                "log": [],
                            },
                        ]
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n"
            ).encode("utf-8"),
            EVENTS_PATH: (
                json.dumps(
                    {
                        "events": [
                            {"entity": "沈砚", "chapter": 1, "attribute": "失去", "old": "令牌", "new": "遗落"},
                            {"entity": "绝密人物", "chapter": 1, "attribute": "密谋", "old": "", "new": "CNRY_SECRET_EV"},
                            {"entity": "沈砚", "chapter": 3, "attribute": "获得", "old": "", "new": "CNRY_FUTURE_EV"},
                        ]
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n"
            ).encode("utf-8"),
        }

        async with factory() as db, db.begin():
            svc = Service(db, await db.get(User, ids[0]))
            sid = (await svc.create_scope(ScopeInput(name=f"切片2台账书-{suffix}", kind="book")))["id"]
            created_scopes.append(sid)
            await svc.set_member(sid, MemberInput(user_id=ids[1], actions=["read"]))
            secret_char_id = str(uuid4())
            await _commit_ops(
                svc,
                sid,
                [
                    {
                        "op": "create",
                        "entity_id": secret_char_id,
                        "kind": "character",
                        "name": "绝密人物（秘密：叛军内应）",
                        "text": "隐藏",
                        "secret": True,
                    }
                ],
                title="建私密实体",
            )
            info = await svc.scope_info(sid)
            commit1 = await svc.workspace_commit(
                sid,
                {
                    "format": "ncc.workspace/1",
                    "base_version": info["version"],
                    "request_id": f"s2-init-{suffix}",
                    "files": [
                        {"path": p, "base64": base64.b64encode(raw).decode(), "sha256": digest(raw)}
                        for p, raw in sorted(files_in.items(), key=lambda x: (x[0] != "book.json", x[0]))
                    ],
                },
            )
            assert commit1["version"] > info["version"]

            # Pull snapshot and re-commit unchanged -> 2-round idempotency!
            snap1 = await svc.workspace_snapshot(sid)
            pulled_book = json.loads(
                base64.b64decode(next(f["base64"] for f in snap1["files"] if f["path"] == "book.json")).decode("utf-8")
            )
            assert pulled_book["plight"]["overhead"].startswith("CNRY_FUTURE_PLIGHT")
            assert len(pulled_book["units"]) == 2 and pulled_book["units"][1]["id"] == "U2"
            commit2 = await svc.workspace_commit(
                sid,
                {
                    "format": "ncc.workspace/1",
                    "base_version": snap1["version"],
                    "request_id": f"s2-idem-{suffix}",
                    "files": snap1["files"],
                },
            )
            assert commit2.get("unchanged") is True

        app = create_app(Settings(database_url="unused", public_origin="http://testserver"), factory)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as a_client, httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as m_client:
            login_a = await a_client.post(
                "/api/v1/auth/login",
                headers={"x-ncc-client": "console"},
                json={"username": author_username, "password": factory.credentials[ids[0]]},
            )
            headers_a = {"x-csrf-token": login_a.json()["csrf"]}
            await m_client.post(
                "/api/v1/auth/login",
                headers={"x-ncc-client": "console"},
                json={"username": member_username, "password": factory.credentials[ids[1]]},
            )

            # Author sees full plight, units, and 3 ledgers (including K-0002)
            l_author = (await a_client.get(f"/api/v1/scopes/{sid}/studio/ledgers")).raise_for_status().json()
            assert l_author["authority"] == "file_readonly_projection"
            assert l_author["plight"]["current"]["since_ch"] == 3
            assert len(l_author["units"]) == 2
            assert {k["id"] for k in l_author["knowledge"]} == {"K-0001", "K-0002"}

            # Writer / reader at ch1: strictly isolated from ch3 plight/unit/fact override/future event/author secret!
            for role in ("writer", "reader"):
                l_r = (
                    await a_client.get(f"/api/v1/scopes/{sid}/studio/ledgers?role={role}&chapter_id={ch1_id}")
                ).raise_for_status().json()
                blob = json.dumps(l_r, ensure_ascii=False)
                for forbidden in ("CNRY_FUTURE_PLIGHT", "CNRY_FUTURE_UNIT", "CNRY_AUTHOR_SECRET_KNOW", "CNRY_SECRET_EV", "CNRY_FUTURE_EV", "五十文"):
                    assert forbidden not in blob, f"{role} leaked {forbidden}"
                assert l_r["plight"]["current"]["overhead"] == "第一章边城封锁令"
                assert len(l_r["units"]) == 1 and l_r["units"][0]["id"] == "U1"
                assert l_r["facts"][0]["value"] == "十文（第1章原价）"
                assert "沈砚" in l_r["knowledge"][0]["unknown_to"]

            # Non-secret member sees ZERO author secrets or secret-entity events
            l_member = (await m_client.get(f"/api/v1/scopes/{sid}/studio/ledgers")).raise_for_status().json()
            m_blob = json.dumps(l_member, ensure_ascii=False)
            assert "CNRY_AUTHOR_SECRET_KNOW" not in m_blob
            assert "CNRY_SECRET_EV" not in m_blob

            # C-01: Restricted view with non-chapter entity_id MUST fail closed (400/404), never leak future ledgers!
            bad_ledger_res = await a_client.get(
                f"/api/v1/scopes/{sid}/studio/ledgers?role=reader&chapter_id={secret_char_id}"
            )
            assert bad_ledger_res.status_code in {400, 404}
            assert "CNRY_FUTURE_EV" not in bad_ledger_res.text
            bad_ov_res = await a_client.get(
                f"/api/v1/scopes/{sid}/studio/overview?role=writer&chapter_id={secret_char_id}"
            )
            assert bad_ov_res.status_code in {400, 404}

            # M-02: PUT /studio/plight editing since_ch while echoing stale since_chapter_id rebinds anchor
            upd_plight = await a_client.put(
                f"/api/v1/scopes/{sid}/studio/plight",
                headers=headers_a,
                json={
                    "current": {
                        "overhead": "CNRY_FUTURE_PLIGHT 第三章钦差查账",
                        "since_ch": 2,
                        "since_chapter_id": ch3_id,
                    },
                    "history": [{"overhead": "第一章边城封锁令", "since_ch": 1}],
                },
            )
            assert upd_plight.status_code == 200, upd_plight.text
            assert upd_plight.json()["plight"]["current"]["since_chapter_id"] == ch2_id

            # M-01: Stale CLI book.json push from pre-PUT snapshot is rejected with 409 version_conflict!
            async with factory() as db, db.begin():
                svc_stale = Service(db, await db.get(User, ids[0]))
                with pytest.raises(DomainError) as stale_exc:
                    await svc_stale.workspace_commit(
                        sid,
                        {
                            "format": "ncc.workspace/1",
                            "base_version": snap1["version"],
                            "request_id": f"s2-stale-{suffix}",
                            "files": snap1["files"],
                        },
                    )
                assert stale_exc.value.code == "version_conflict" and stale_exc.value.status == 409

            # Restore plight to ch3 before reorder check
            restore_plight = await a_client.put(
                f"/api/v1/scopes/{sid}/studio/plight",
                headers=headers_a,
                json={
                    "current": {
                        "overhead": "CNRY_FUTURE_PLIGHT 第三章钦差查账",
                        "since_ch": 3,
                    },
                    "history": [{"overhead": "第一章边城封锁令", "since_ch": 1}],
                },
            )
            assert restore_plight.status_code == 200, restore_plight.text
            assert restore_plight.json()["plight"]["current"]["since_chapter_id"] == ch3_id

            # PUT /studio/plight & /studio/units + /studio/reorder dynamically updates anchored chapter order!
            ov = (await a_client.get(f"/api/v1/scopes/{sid}/studio/overview")).raise_for_status().json()
            assert ov["ledger_summary"]["authority"] == "file_readonly_projection"
            base_ver = (await a_client.get(f"/api/v1/scopes/{sid}")).json()["version"]
            # Move ch3 ahead of ch2 (now ch1=1, ch3=2, ch2=3)
            await a_client.post(
                f"/api/v1/scopes/{sid}/studio/reorder",
                headers=headers_a,
                json={
                    "base_version": base_ver,
                    "items": [
                        {"entity_id": ch1_id, "position": 1},
                        {"entity_id": ch3_id, "position": 2},
                        {"entity_id": ch2_id, "position": 3},
                    ],
                },
            )
            l_after_reorder = (await a_client.get(f"/api/v1/scopes/{sid}/studio/ledgers")).raise_for_status().json()
            # Since ch3 moved to book_order=2, anchored plight.since_ch and U2.start both recalculate to 2!
            assert l_after_reorder["plight"]["current"]["since_ch"] == 2
            assert l_after_reorder["units"][1]["start"] == 2

        # Pre-send byte gate blocks future plight/unit strings if injected into ch1 write beat_outline!
        async with factory() as db, db.begin():
            svc = Service(db, await db.get(User, ids[0]))
            j_future = await create_task(
                svc,
                sid,
                CreationInput(
                    objective="起草第一章",
                    scheme="P1",
                    kind="chapter",
                    name="第一章",
                    entity_id=ch1_id,
                    stages=["write"],
                    beat_outline="误把 CNRY_FUTURE_PLIGHT 第三章才降临的钦差查账 写进第一章",
                ),
            )
            jid_fut = j_future["id"]
        cap_fut: list[dict] = []
        s_fut, p_fut = _make_slice2_chat_provider(cap_fut)
        assert await Worker(factory, s_fut, p_fut).run_job(jid_fut) is True
        assert cap_fut == [], "Pre-send byte gate must block future plight marker before provider.call()"
        async with factory() as db, db.begin():
            svc = Service(db, await db.get(User, ids[0]))
            row_fut = await svc.job(sid, jid_fut)
            assert row_fut.state == "waiting"
            assert row_fut.result["error"]["code"] == "outbound_isolation_blocked"

        # M-01: Mutating studio_review while a job is paused triggers 409 base_or_capability_drifted on resume!
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as drift_client:
            lg = await drift_client.post(
                "/api/v1/auth/login",
                headers={"x-ncc-client": "console"},
                json={"username": author_username, "password": factory.credentials[ids[0]]},
            )
            hdr = {"x-csrf-token": lg.json()["csrf"]}
            rv = await drift_client.put(
                f"/api/v1/scopes/{sid}/studio/review-config",
                headers=hdr,
                json={"independent_continuity": "always"},
            )
            assert rv.status_code == 200
            intv = await drift_client.post(
                f"/api/v1/scopes/{sid}/jobs/{jid_fut}/intervene",
                headers=hdr,
                json={"action": "retry", "note": "尝试带配置漂移续跑"},
            )
            assert intv.status_code == 409
            assert intv.json()["detail"]["code"] == "base_or_capability_drifted"
    finally:
        await _cleanup_scopes(factory, created_scopes)
