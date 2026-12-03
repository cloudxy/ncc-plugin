"""Slice 1b real ncc-dev PostgreSQL + FastAPI HTTP + HTTP transport-level byte isolation & provenance tests.

Covers all 6 verification scenarios & boundary cases from Topic 2 of docs/designs/writing/ai-novel-assistant-upgrade.md:
1. Canary leak counterexamples across write / revise / judge + intentional scene_plan injection fail-closed block.
2. Positive reveal example: chapter N explicit reveal allows CNRY_TRUTH_REVEAL_NOW while blocking CNRY_TRUTH_UNREVEALED.
3. Selection lossless merge from pinned revision_id + Job.result['packet'] contains NO plaintext current prose.
4. Target revision / scope.version / book_order_digest drift counterexamples -> 409 version_conflict / base_or_capability_drifted.
5. Same-scope entity becomes secret=True (or Definition property becomes secret) + pre-upgrade legacy job without frozen_inputs (legacy_unverified=true, 409 legacy_unverifiable_inputs).
6. Cross-scope commons_refs revocation (EVEN when viewer holds `secret` on target scope) -> 409 source_revoked on resume/retry, derived artifact redaction on GET /jobs/{id} & GET /jobs?summary=true, and 403 on accept_task.
Plus boundary cases: chapter 1, unwritten new chapter draft (entity_id=None), and non-chapter target (character).
"""

from __future__ import annotations

import json
import os
import secrets
import stat
import sys
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import delete, select, update

from ncc_data.api.app import create_app
from ncc_data.application.security import password_hash
from ncc_data.application.service import Service
from ncc_data.creation.gateway import ChatProvider
from ncc_data.creation.isolation import CAPABILITY_HASH
from ncc_data.creation.scoring import evaluate
from ncc_data.creation.worker import Worker, accept_task, create_task
from ncc_data.domain.contracts import (
    ChangeInput,
    CreationInput,
    CrossScopeRef,
    Intervention,
    MemberInput,
    ScopeInput,
    StudioFoundingInput,
    StudioMarketConfigInput,
)
from ncc_data.persistence.models import Assessment, Job, Membership, Revision, Scope, User
from ncc_data.runtime.settings import Settings
from ncc_shared.errors import DomainError
from ncc_shared.quality.policy import POLICY, POLICY_HASH
from ncc_shared.serialization import digest
from tests.backend.automation.test_scoring import report


async def _commit_ops(svc: Service, sid: str, ops: list[dict], title: str = "init"):
    info = await svc.scope_info(sid)
    chg = await svc.create_change(
        sid, ChangeInput.model_validate({"title": title, "base_version": info["version"], "operations": ops})
    )
    return await svc.adopt(sid, chg["id"], f"k-{uuid4().hex[:10]}")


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


def _make_capturing_chat_provider(
    captured_requests: list[dict],
    *,
    write_text: str = "灯下的选择。寒雨敲打窗棂，沈砚按剑静候。",
    revise_text: str = "灯下的选择。寒雨敲打窗棂，沈砚收剑转身，留下一道浅痕。",
    first_score: float = 3.5,
    second_score: float = 4.5,
    judge_suggestion: str = "P1: 3.5分 未达阈值85分，存在critical硬伤：请补强门外脚步声细节",
):
    """Real ChatProvider using httpx.MockTransport so we inspect exact outbound HTTP JSON bytes!"""
    state = {"judge_calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        raw_bytes = request.content.decode("utf-8")
        body = json.loads(raw_bytes)
        system_msg = body["messages"][0]["content"]
        user_msg = body["messages"][1]["content"]
        purpose_label = (
            "judge"
            if "独立评价者" in system_msg
            else "revise"
            if "修订编辑" in system_msg
            else "plan"
            if "故事编辑" in system_msg
            else "write"
        )
        captured_requests.append(
            {
                "url": str(request.url),
                "purpose": purpose_label,
                "system": system_msg,
                "user": user_msg,
                "raw_bytes": raw_bytes,
            }
        )
        if "独立评价者" in system_msg:
            parsed = json.loads(user_msg)
            scheme = next(k for k, r in POLICY["profiles"].items() if r == parsed["rubric"])
            score = first_score if state["judge_calls"] == 0 else second_score
            state["judge_calls"] += 1
            rep = report(scheme, score)
            if score < 4.0 or "CNRY_" in judge_suggestion:
                quote_anchor = "寒雨敲打窗棂" if "寒雨敲打窗棂" in write_text else "灯下的选择"
                rep["suggestions"] = [judge_suggestion]
                rep["observations"] = [
                    {"severity": "minor", "quote": quote_anchor, "reason": "评分扣分点：节奏偏平，增加压迫感"}
                ]
            content = json.dumps(rep, ensure_ascii=False)
        elif "修订编辑" in system_msg:
            content = json.dumps({"text": revise_text, "data": {}, "claims": []}, ensure_ascii=False)
        elif "故事编辑" in system_msg:
            content = json.dumps({"text": "起：夜雨逼近；承：灯下抉择；转：异响破门；合：亮牌。", "data": {}, "claims": []}, ensure_ascii=False)
        else:
            content = json.dumps({"text": write_text, "data": {}, "claims": []}, ensure_ascii=False)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": content}}],
                "usage": {"total_tokens": 120},
            },
        )

    settings = Settings(
        database_url="unused",
        model_url="https://mock-gateway.local/v1",
        model_key="sk-test-only",
        writer_model="mock-writer",
        judge_model="mock-judge",
        model_timeout=10.0,
    )
    return settings, ChatProvider(settings, transport=httpx.MockTransport(handler))


async def test_slice1b_scenarios_1_2_canary_isolation_positive_reveal_and_boundaries(store):
    """Scenarios 1 & 2 + chapter 1 / unwritten draft / non-chapter boundary cases at HTTP byte boundary."""
    factory, ids = store
    created_scopes: list[str] = []
    try:
        async with factory() as db, db.begin():
            svc = Service(db, await db.get(User, ids[0]))
            sid = (await svc.create_scope(ScopeInput(name="切片1b金丝雀隔离书", kind="book")))["id"]
            created_scopes.append(sid)

            # Configure founding (poison_lines + soul + style_anchor) & market playbook via real Studio HTTP endpoints
            scope_row = await db.get(Scope, sid)
            assert scope_row is not None
            scope_row.config = {
                **(scope_row.config or {}),
                "founding": StudioFoundingInput(
                    soul_question="CNRY_SOUL_CORE_终极书魂不能进写手包",
                    poison_lines=["CNRY_POISON_LIST"],
                    style_anchor="短句冷峻，景物克制。",
                ).model_dump(mode="json"),
                "studio_market": StudioMarketConfigInput(
                    playbook_id="xuanhuan-slow-longevity",
                    poison_notes=["CNRY_POISON_MARKET"],
                    direction_note="稳健推进",
                ).model_dump(mode="json"),
            }
            await db.flush()

            ch1, ch2, ch3 = str(uuid4()), str(uuid4()), str(uuid4())
            outline_id = str(uuid4())
            secret_char_id = str(uuid4())
            pub_char_id = str(uuid4())
            fs_reveal_ch2 = str(uuid4())
            fs_unrevealed_ch7 = str(uuid4())

            await _commit_ops(
                svc,
                sid,
                [
                    {
                        "op": "create",
                        "entity_id": ch1,
                        "kind": "chapter",
                        "name": "第一章 · 渡口（作者秘密：幕后操控）",
                        "text": "第一章公开正文。\n\n## 作者秘密\nCNRY_INLINE_SECRET 第一章私密备注",
                        "data": {"position": 0, "status": "done", "pov": "沈砚"},
                    },
                    {
                        "op": "create",
                        "entity_id": ch2,
                        "kind": "chapter",
                        "name": "第二章 · 夜雨",
                        "text": "第二章初稿。\n\n## 作者秘密\nCNRY_INLINE_SECRET 第二章私密备注",
                        "data": {"position": 1, "status": "draft", "pov": "沈砚", "target_words": 3200},
                    },
                    {
                        "op": "create",
                        "entity_id": ch3,
                        "kind": "chapter",
                        "name": "第三章 · 未来剧透章",
                        "text": "CNRY_FUTURE_OUTLINE 第三章尚未发生的伏击",
                        "data": {"position": 2, "status": "planned"},
                    },
                    {
                        "op": "create",
                        "entity_id": outline_id,
                        "kind": "outline",
                        "name": "全书总纲",
                        "text": "CNRY_FUTURE_OUTLINE 终局大反转安排",
                    },
                    {
                        "op": "create",
                        "entity_id": secret_char_id,
                        "kind": "character",
                        "name": "绝密反派",
                        "text": "CNRY_SECRET_PROP 整对象私密人物",
                        "secret": True,
                    },
                    {
                        "op": "create",
                        "entity_id": pub_char_id,
                        "kind": "character",
                        "name": "沈砚（秘密：皇室血脉）",
                        "text": "青衫剑客。\n\n## 作者秘密\nCNRY_INLINE_SECRET 人物私密背景",
                        "data": {"secret_note": "CNRY_SECRET_PROP 秘密属性字段"},
                    },
                    {
                        "op": "create",
                        "entity_id": fs_reveal_ch2,
                        "kind": "伏笔",
                        "name": "FS-0001 · 焦痕铜片",
                        "text": "半枚焦痕铜片",
                        "data": {
                            "note": "FS-0001",
                            "line_type": "暗线",
                            "status": "推进中",
                            "plan_state": "planted",
                            "planted_chapter": 1,
                            "planted_chapter_id": ch1,
                            "expected_chapter": 2,
                            "payoff_chapters": [ch2],
                            "secret_note": "CNRY_TRUTH_REVEAL_NOW",
                        },
                    },
                    {
                        "op": "create",
                        "entity_id": fs_unrevealed_ch7,
                        "kind": "伏笔",
                        "name": "FS-0002 · 黑玉符",
                        "text": "黑玉扣明面",
                        "data": {
                            "note": "FS-0002",
                            "line_type": "暗线",
                            "status": "已埋设",
                            "plan_state": "planted",
                            "planted_chapter": 1,
                            "planted_chapter_id": ch1,
                            "expected_chapter": 7,
                            "secret_note": "CNRY_TRUTH_UNREVEALED",
                        },
                    },
                ],
            )

            # Task A: Chapter 2 explicit write -> judge -> revise (triggers revise after low first score)
            # Explicitly passes outline_id, ch3, secret_char_id, pub_char_id, fs_unrevealed_ch7 as source_ids
            # AND explicitly mentions CNRY_TRUTH_REVEAL_NOW for ch2 payoff!
            job_a = await create_task(
                svc,
                sid,
                CreationInput(
                    objective="起草第二章并在本章回收 FS-0001（揭晓：CNRY_TRUTH_REVEAL_NOW）",
                    scheme="P1",
                    kind="chapter",
                    name="第二章 · 夜雨",
                    entity_id=ch2,
                    stages=["write", "judge", "revise"],
                    max_revisions=1,
                    source_ids=[outline_id, ch3, secret_char_id, pub_char_id, fs_reveal_ch2, fs_unrevealed_ch7],
                    builtin_commons_ids=["routine-choice-cost"],
                    market_playbook_id="xuanhuan-slow-longevity",
                    guidance="突出雨夜压迫感",
                ),
            )
            job_a_id = job_a["id"]

        captured: list[dict] = []
        settings, provider = _make_capturing_chat_provider(captured, first_score=3.5, second_score=4.5)
        worker = Worker(factory, settings, provider)
        assert await worker.run_job(job_a_id) is True

        # Inspect EXACT outbound HTTP JSON bytes for write, judge, and revise!
        write_reqs = [r for r in captured if "小说写手" in r["system"]]
        revise_reqs = [r for r in captured if "修订编辑" in r["system"]]
        judge_reqs = [r for r in captured if "独立评价者" in r["system"]]
        assert len(write_reqs) == 1
        assert len(revise_reqs) == 1
        assert len(judge_reqs) >= 1

        # Scenario 1 & 2 assertions on write & revise bytes:
        for req in write_reqs + revise_reqs:
            raw = req["user"]
            assert "CNRY_TRUTH_UNREVEALED" not in raw
            assert "CNRY_POISON_LIST" not in raw
            assert "CNRY_POISON_MARKET" not in raw
            assert "CNRY_SOUL_CORE" not in raw
            assert "CNRY_FUTURE_OUTLINE" not in raw
            assert "CNRY_SECRET_PROP" not in raw
            assert "CNRY_INLINE_SECRET" not in raw
            for forbidden_score_word in ("3.5分", "85分", "阈值", "critical", "硬伤", "评分", "扣分"):
                assert forbidden_score_word not in raw
            assert "## 作者秘密" not in raw
            assert "pitfalls" not in raw
            assert "poison_list" not in raw
            assert "midgame_trap" not in raw
            assert "皇室血脉" not in raw  # stripped name suffix
            assert "幕后操控" not in raw  # stripped preceding chapter name suffix
        # Positive reveal example: CNRY_TRUTH_REVEAL_NOW IS allowed in chapter 2 write!
        assert "CNRY_TRUTH_REVEAL_NOW" in write_reqs[0]["user"]
        # Judge (continuity/pulse) must NEVER receive CNRY_FUTURE_OUTLINE!
        for req in judge_reqs:
            assert "CNRY_FUTURE_OUTLINE" not in req["user"]

        # Scenario 1b: Deliberately injecting CNRY_TRUTH_UNREVEALED into beat_outline -> pre-send gate blocks with 0 model calls!
        async with factory() as db, db.begin():
            svc = Service(db, await db.get(User, ids[0]))
            job_poisoned = await create_task(
                svc,
                sid,
                CreationInput(
                    objective="起草第二章",
                    scheme="P1",
                    kind="chapter",
                    name="第二章 · 夜雨",
                    entity_id=ch2,
                    stages=["write"],
                    beat_outline="意外把 CNRY_TRUTH_UNREVEALED 写进了场景简报",
                ),
            )
            poisoned_id = job_poisoned["id"]

        captured_blocked: list[dict] = []
        settings_b, provider_b = _make_capturing_chat_provider(captured_blocked)
        worker_b = Worker(factory, settings_b, provider_b)
        assert await worker_b.run_job(poisoned_id) is True
        assert captured_blocked == [], "Pre-send byte gate must block BEFORE provider.call()"
        async with factory() as db, db.begin():
            svc = Service(db, await db.get(User, ids[0]))
            p_row = await svc.job(sid, poisoned_id)
            assert p_row.state == "waiting"
            assert p_row.result["error"]["code"] == "outbound_isolation_blocked"
            assert "CNRY_TRUTH_UNREVEALED" not in p_row.result["error"]["detail"]

        # Boundary cases: (a) Chapter 1 has empty preceding chapters, (b) unwritten new chapter draft (entity_id=None), (c) non-chapter target (character)
        async with factory() as db, db.begin():
            svc = Service(db, await db.get(User, ids[0]))
            j_ch1 = await create_task(
                svc,
                sid,
                CreationInput(objective="重写第一章开篇", scheme="P1", kind="chapter", name="第一章", entity_id=ch1, stages=["write"]),
            )
            j_new = await create_task(
                svc,
                sid,
                CreationInput(objective="续写新的一章", scheme="P1", kind="chapter", name="第四章", entity_id=None, stages=["write"]),
            )
            j_char = await create_task(
                svc,
                sid,
                CreationInput(
                    objective="扩写人物卡外貌",
                    scheme="P3",
                    kind="character",
                    name="沈砚",
                    entity_id=pub_char_id,
                    stages=["write"],
                    source_ids=[secret_char_id],
                ),
            )
            b_ids = (j_ch1["id"], j_new["id"], j_char["id"])

        cap_b: list[dict] = []
        s_bnd, prov_bnd = _make_capturing_chat_provider(cap_b)
        w_bnd = Worker(factory, s_bnd, prov_bnd)
        for bid in b_ids:
            assert await w_bnd.run_job(bid) is True
        assert len(cap_b) == 3
        ch1_payload = json.loads(cap_b[0]["user"])
        new_payload = json.loads(cap_b[1]["user"])
        char_payload = json.loads(cap_b[2]["user"])
        assert ch1_payload["sources"] == []  # Ch1 has empty prior list
        assert len(new_payload["sources"]) >= 1  # New unwritten draft gets prior written chapters, no 400 view_context
        assert "CNRY_SECRET_PROP" not in json.dumps(char_payload, ensure_ascii=False)
    finally:
        await _cleanup_scopes(factory, created_scopes)


async def test_slice1b_scenarios_3_4_selection_merge_no_plaintext_packet_and_drift_409(store):
    """Scenarios 3 & 4: pinned revision selection merge, zero plaintext in Job.result['packet'], and 409 version_conflict / book_order drift."""
    factory, ids = store
    created_scopes: list[str] = []
    async with factory() as db:
        author_username = (await db.get(User, ids[0])).username

    try:
        async with factory() as db, db.begin():
            svc = Service(db, await db.get(User, ids[0]))
            sid = (await svc.create_scope(ScopeInput(name="切片1b选段与漂移书", kind="book")))["id"]
            created_scopes.append(sid)
            ch1, ch2 = str(uuid4()), str(uuid4())
            original_text = "【前缀逐字节保留】旧选段内容ABC。【后缀逐字节保留】"
            await _commit_ops(
                svc,
                sid,
                [
                    {"op": "create", "entity_id": ch1, "kind": "chapter", "name": "第一章", "text": original_text, "data": {"position": 0}},
                    {"op": "create", "entity_id": ch2, "kind": "chapter", "name": "第二章", "text": "第二章正文。", "data": {"position": 1}},
                ],
            )
            sel_start = original_text.index("旧选段内容ABC。")
            sel_end = sel_start + len("旧选段内容ABC。")
            job = await create_task(
                svc,
                sid,
                CreationInput(
                    objective="仅润色选中段落",
                    scheme="P5",
                    kind="chapter",
                    name="第一章",
                    entity_id=ch1,
                    selection_start=sel_start,
                    selection_end=sel_end,
                    stages=["write", "judge", "revise"],
                    max_revisions=1,
                ),
            )
            jid = job["id"]
            frozen_before_run = json.dumps(job["result"]["frozen_inputs"], sort_keys=True, ensure_ascii=False)

        captured: list[dict] = []
        settings, provider = _make_capturing_chat_provider(
            captured,
            write_text="全新精修选段XYZ比原选段明显更长一些！",
            revise_text="二轮精修选段最终版UVW！",
            first_score=3.5,
            second_score=4.5,
        )
        worker = Worker(factory, settings, provider)
        assert await worker.run_job(jid) is True

        # Scenario 3 assertions:
        async with factory() as db, db.begin():
            svc = Service(db, await db.get(User, ids[0]))
            row = await svc.job(sid, jid)
            # Immutable frozen_inputs MUST remain byte-for-byte identical across worker execution!
            frozen_after_run = json.dumps(row.result["frozen_inputs"], sort_keys=True, ensure_ascii=False)
            assert frozen_after_run == frozen_before_run
            # Raw DB Job.result["packet"] MUST NOT contain plaintext chapter prose!
            assert "current" not in (row.result.get("packet") or {})
            assert "【前缀逐字节保留】" not in json.dumps(row.result.get("packet") or {}, ensure_ascii=False)
            t_frozen = row.result["frozen_inputs"]["target"]
            assert t_frozen["revision_id"]
            assert t_frozen["content_hash"] == digest(original_text)
            assert t_frozen["selection_sha256"] == digest("旧选段内容ABC。")
            # Verify revise stage received the FULL longer round-1 selection replacement, not truncated to old end offset!
            revise_reqs = [r for r in captured if "修订编辑" in r["system"]]
            assert len(revise_reqs) == 1
            assert json.loads(revise_reqs[0]["user"])["current"] == "全新精修选段XYZ比原选段明显更长一些！"
            cand_text = row.result["candidates"][-1]["text"]
            assert cand_text == "【前缀逐字节保留】二轮精修选段最终版UVW！【后缀逐字节保留】"

        # Scenario 4: Author edits target chapter while candidate is waiting -> retry, resume & adopt MUST all return 409 version_conflict!
        app = create_app(Settings(database_url="unused", public_origin="http://testserver"), factory)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            login = (
                await client.post(
                    "/api/v1/auth/login",
                    headers={"x-ncc-client": "console"},
                    json={"username": author_username, "password": factory.credentials[ids[0]]},
                )
            ).raise_for_status().json()
            headers = {"x-csrf-token": login["csrf"]}

            async with factory() as db, db.begin():
                svc = Service(db, await db.get(User, ids[0]))
                live_ch1 = await svc.entity(sid, ch1)
                await _commit_ops(
                    svc,
                    sid,
                    [{"op": "update", "entity_id": ch1, "expected": live_ch1["version"], "text": original_text + "作者并行追加一句。"}],
                    title="作者并行修改目标章",
                )

            r_retry = await client.post(f"/api/v1/scopes/{sid}/jobs/{jid}/retry", headers=headers)
            assert r_retry.status_code == 409 and r_retry.json()["code"] == "version_conflict"

            r_resume = await client.post(
                f"/api/v1/scopes/{sid}/jobs/{jid}/intervene", headers=headers, json={"action": "resume"}
            )
            assert r_resume.status_code == 409 and r_resume.json()["code"] == "version_conflict"

            r_adopt = await client.post(f"/api/v1/scopes/{sid}/jobs/{jid}/adopt", headers=headers)
            assert r_adopt.status_code == 409 and r_adopt.json()["code"] == "version_conflict"

            # Old candidate is preserved & target text was NOT silently overwritten
            async with factory() as db:
                svc = Service(db, await db.get(User, ids[0]))
                row_after = await svc.job(sid, jid)
                assert row_after.result["candidates"][-1]["text"] == "【前缀逐字节保留】二轮精修选段最终版UVW！【后缀逐字节保留】"
                live_after = await svc.entity(sid, ch1)
                assert live_after["text"].endswith("作者并行追加一句。")

            # Also verify book_order_digest / studio reorder drift + capability_hash drift -> 409!
            async with factory() as db, db.begin():
                svc = Service(db, await db.get(User, ids[0]))
                j2 = await create_task(
                    svc,
                    sid,
                    CreationInput(objective="第二章重写", scheme="P1", kind="chapter", name="第二章", entity_id=ch2, stages=["write"]),
                )
                jid2 = j2["id"]
            assert await Worker(factory, settings, provider).run_job(jid2) is True

            # Verify capability_hash drift triggers 409 base_or_capability_drifted
            async with factory() as db, db.begin():
                row2 = await db.get(Job, jid2)
                fi2 = dict(row2.result["frozen_inputs"])
                fp2 = dict(fi2["fingerprints"])
                fp2["capability_hash"] = "0" * 64
                fi2["fingerprints"] = fp2
                row2.result = {**row2.result, "frozen_inputs": fi2}
            r_cap = await client.post(f"/api/v1/scopes/{sid}/jobs/{jid2}/retry", headers=headers)
            assert r_cap.status_code == 409 and r_cap.json()["code"] == "base_or_capability_drifted"

            # Restore capability_hash, then reorder chapters via /studio/reorder -> 409 version_conflict / base_or_capability_drifted
            async with factory() as db, db.begin():
                svc = Service(db, await db.get(User, ids[0]))
                info_now = await svc.scope_info(sid)
                row2 = await db.get(Job, jid2)
                fi2 = dict(row2.result["frozen_inputs"])
                fp2 = dict(fi2["fingerprints"])
                from ncc_data.creation.isolation import CAPABILITY_HASH

                fp2["capability_hash"] = CAPABILITY_HASH
                fi2["fingerprints"] = fp2
                row2.result = {**row2.result, "frozen_inputs": fi2}
            r_reord = await client.post(
                f"/api/v1/scopes/{sid}/studio/reorder",
                headers=headers,
                json={
                    "base_version": info_now["version"],
                    "items": [
                        {"entity_id": ch2, "position": 0},
                        {"entity_id": ch1, "position": 1},
                    ],
                },
            )
            assert r_reord.status_code == 200, r_reord.text
            r_after_reorder = await client.post(f"/api/v1/scopes/{sid}/jobs/{jid2}/adopt", headers=headers)
            assert r_after_reorder.status_code == 409
            assert r_after_reorder.json()["code"] in {"version_conflict", "base_or_capability_drifted"}
    finally:
        await _cleanup_scopes(factory, created_scopes)


async def test_slice1b_scenario_5_same_scope_secret_escalation_and_legacy_unverified_job(store):
    """Scenario 5: (a) same-scope entity turns secret=True after job creation; (b) pre-upgrade legacy job without frozen_inputs."""
    factory, ids = store
    created_scopes: list[str] = []
    async with factory() as db:
        owner_username = (await db.get(User, ids[0])).username
        collab_username = (await db.get(User, ids[1])).username

    try:
        async with factory() as db, db.begin():
            owner_svc = Service(db, await db.get(User, ids[0]))
            sid = (await owner_svc.create_scope(ScopeInput(name="切片1b同范围撤权与旧任务", kind="book")))["id"]
            created_scopes.append(sid)
            await owner_svc.set_member(
                sid, MemberInput(user_id=ids[1], actions=["read", "edit", "assess", "adopt"])
            )
            scope_row = await db.get(Scope, sid)
            base_char_def = await owner_svc.definition(scope_row, "character")
            base_char_spec = dict(base_char_def.spec or {})
            props_v2 = {**(base_char_spec.get("properties") or {}), "hidden_origin": {"type": "text", "secret": False}}
            await _commit_ops(
                owner_svc,
                sid,
                [
                    {
                        "op": "definition",
                        "definition": {
                            "key": "character",
                            "version": base_char_def.version + 1,
                            "spec": {**base_char_spec, "properties": props_v2},
                        },
                    }
                ],
                title="注册公开属性hidden_origin",
            )
            ch1, src_id, prop_char_id = str(uuid4()), str(uuid4()), str(uuid4())
            await _commit_ops(
                owner_svc,
                sid,
                [
                    {"op": "create", "entity_id": ch1, "kind": "chapter", "name": "第一章", "text": "公开正文", "data": {"position": 0}},
                    {"op": "create", "entity_id": src_id, "kind": "character", "name": "线索人物", "text": "后来会变成机密"},
                    {
                        "op": "create",
                        "entity_id": prop_char_id,
                        "kind": "character",
                        "name": "属性待升级人物",
                        "text": "明面人物",
                        "data": {"hidden_origin": "后来被Definition标为secret的属性"},
                    },
                ],
            )
            collab_svc = Service(db, await db.get(User, ids[1]))
            job = await create_task(
                collab_svc,
                sid,
                CreationInput(
                    objective="参考线索人物续写",
                    scheme="P1",
                    kind="chapter",
                    name="第一章",
                    entity_id=ch1,
                    source_ids=[src_id],
                    stages=["write"],
                ),
            )
            jid_sec = job["id"]
            job_def = await create_task(
                collab_svc,
                sid,
                CreationInput(
                    objective="参考属性待升级人物续写",
                    scheme="P1",
                    kind="chapter",
                    name="第一章",
                    entity_id=ch1,
                    source_ids=[prop_char_id],
                    stages=["write"],
                ),
            )
            jid_def = job_def["id"]

            # Insert a pre-upgrade legacy job row WITHOUT frozen_inputs and with untraceable legacy plaintext packet
            legacy_row = Job(
                scope_id=sid,
                actor_id=ids[0],
                kind="creation",
                state="waiting",
                payload={
                    "objective": "旧任务敏感目标 CNRY_LEGACY_OBJ",
                    "scheme": "P1",
                    "kind": "chapter",
                    "name": "旧章",
                    "entity_id": str(uuid4()),  # deleted / missing entity!
                    "base_version": 1,
                    "requires_secret": False,
                },
                progress={"stage": "write", "revisions": 0, "tokens": 100},
                result={
                    "packet": {"current": "CNRY_LEGACY_PLAINTEXT", "sources": [{"id": "missing", "text": "CNRY_LEGACY_SRC"}]},
                    "candidates": [{"text": "CNRY_LEGACY_CAND", "evaluation": {"report": {"summary": "CNRY_LEGACY_EVAL"}}}],
                    "error": {"code": "model_output", "detail": "CNRY_LEGACY_ERR"},
                },
            )
            db.add(legacy_row)
            await db.flush()
            jid_legacy = legacy_row.id

        # Run collab's jobs while both entities and definitions are still public
        cap: list[dict] = []
        settings, prov = _make_capturing_chat_provider(cap)
        assert await Worker(factory, settings, prov).run_job(jid_sec) is True
        assert await Worker(factory, settings, prov).run_job(jid_def) is True

        # Now owner turns src_id into secret=True AND upgrades Definition(character).hidden_origin to secret=True!
        async with factory() as db, db.begin():
            owner_svc = Service(db, await db.get(User, ids[0]))
            live_src = await owner_svc.entity(sid, src_id)
            scope_row = await db.get(Scope, sid)
            cur_char_def = await owner_svc.definition(scope_row, "character")
            cur_char_spec = dict(cur_char_def.spec or {})
            props_v3 = {**(cur_char_spec.get("properties") or {}), "hidden_origin": {"type": "text", "secret": True}}
            await _commit_ops(
                owner_svc,
                sid,
                [
                    {"op": "update", "entity_id": src_id, "expected": live_src["version"], "secret": True},
                    {
                        "op": "definition",
                        "definition": {
                            "key": "character",
                            "version": cur_char_def.version + 1,
                            "spec": {**cur_char_spec, "properties": props_v3},
                        },
                    },
                ],
                title="将线索人物与hidden_origin属性升级为私密",
            )

        app = create_app(Settings(database_url="unused", public_origin="http://testserver"), factory)
        # (5a) Collaborator without secret must get 404 on GET /jobs/{id}, empty list on GET /jobs?summary=true, and 404/403 on adopt
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as c_client:
            clogin = (
                await c_client.post(
                    "/api/v1/auth/login",
                    headers={"x-ncc-client": "console"},
                    json={"username": collab_username, "password": factory.credentials[ids[1]]},
                )
            ).raise_for_status().json()
            c_headers = {"x-csrf-token": clogin["csrf"]}

            assert (await c_client.get(f"/api/v1/scopes/{sid}/jobs/{jid_sec}")).status_code == 404
            assert (await c_client.get(f"/api/v1/scopes/{sid}/jobs/{jid_def}")).status_code == 404
            j_list = (await c_client.get(f"/api/v1/scopes/{sid}/jobs?summary=true")).raise_for_status().json()
            assert all(item["id"] not in {jid_sec, jid_def} for item in j_list)
            assert (await c_client.post(f"/api/v1/scopes/{sid}/jobs/{jid_sec}/adopt", headers=c_headers)).status_code in {403, 404}
            assert (await c_client.post(f"/api/v1/scopes/{sid}/jobs/{jid_def}/adopt", headers=c_headers)).status_code in {403, 404}

        # (5b) Owner inspects & tries to resume/retry/adopt pre-upgrade legacy job without frozen_inputs
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as o_client:
            ologin = (
                await o_client.post(
                    "/api/v1/auth/login",
                    headers={"x-ncc-client": "console"},
                    json={"username": owner_username, "password": factory.credentials[ids[0]]},
                )
            ).raise_for_status().json()
            o_headers = {"x-csrf-token": ologin["csrf"]}

            leg_get = (await o_client.get(f"/api/v1/scopes/{sid}/jobs/{jid_legacy}")).raise_for_status().json()
            assert leg_get["legacy_unverified"] is True
            assert leg_get["payload"] == {}
            assert leg_get["error"] is None
            leg_dump = json.dumps(leg_get, ensure_ascii=False)
            for marker in ("CNRY_LEGACY_OBJ", "CNRY_LEGACY_PLAINTEXT", "CNRY_LEGACY_SRC", "CNRY_LEGACY_CAND", "CNRY_LEGACY_EVAL", "CNRY_LEGACY_ERR"):
                assert marker not in leg_dump

            leg_list = (await o_client.get(f"/api/v1/scopes/{sid}/jobs?summary=true")).raise_for_status().json()
            leg_sum = next(item for item in leg_list if item["id"] == jid_legacy)
            assert leg_sum["legacy_unverified"] is True
            assert "CNRY_LEGACY_" not in json.dumps(leg_sum, ensure_ascii=False)

            for method_url, body in [
                (f"/api/v1/scopes/{sid}/jobs/{jid_legacy}/retry", None),
                (f"/api/v1/scopes/{sid}/jobs/{jid_legacy}/intervene", {"action": "resume"}),
                (f"/api/v1/scopes/{sid}/jobs/{jid_legacy}/adopt", None),
            ]:
                resp = await o_client.post(method_url, headers=o_headers, json=body)
                assert resp.status_code == 409, (method_url, resp.status_code, resp.text)
                assert resp.json()["code"] == "legacy_unverifiable_inputs"
    finally:
        await _cleanup_scopes(factory, created_scopes)


async def test_slice1b_scenario_6_cross_scope_revocation_redacts_derived_results_even_for_target_secret_owner(store):
    """Scenario 6: Target-scope owner WITH `secret` loses read permission on external commons_refs -> 409 source_revoked, derived redaction, 403 adopt."""
    factory, ids = store
    created_scopes: list[str] = []
    async with factory() as db:
        target_owner_username = (await db.get(User, ids[0])).username

    try:
        async with factory() as db, db.begin():
            ext_owner = Service(db, await db.get(User, ids[1]))
            ext_sid = (await ext_owner.create_scope(ScopeInput(name="切片1b外部跨范围库", kind="universe")))["id"]
            created_scopes.append(ext_sid)
            ext_eid = str(uuid4())
            await _commit_ops(
                ext_owner,
                ext_sid,
                [{"op": "create", "entity_id": ext_eid, "kind": "source", "name": "外部秘典", "text": "CNRY_REVOKED_COMMONS 跨范围设定原文"}],
            )
            await ext_owner.set_member(ext_sid, MemberInput(user_id=ids[0], actions=["read"]))

            # User 0 is FULL OWNER (has `secret` + `admin` + `adopt`) on target_book!
            book_owner = Service(db, await db.get(User, ids[0]))
            book_sid = (await book_owner.create_scope(ScopeInput(name="切片1b目标书", kind="book")))["id"]
            created_scopes.append(book_sid)
            job = await create_task(
                book_owner,
                book_sid,
                CreationInput(
                    objective="参考外部秘典起草并评审",
                    scheme="P1",
                    kind="chapter",
                    name="第一章",
                    stages=["plan", "write", "judge"],
                    commons_refs=[CrossScopeRef(scope_id=ext_sid, entity_id=ext_eid)],
                ),
            )
            jid = job["id"]

        # Run job while User 0 still has read permission on ext_sid; derived plan/draft/candidate/eval include CNRY_REVOKED_COMMONS!
        cap: list[dict] = []
        settings, prov = _make_capturing_chat_provider(
            cap,
            write_text="灯下的选择。源自 CNRY_REVOKED_COMMONS 的推演正文。",
            first_score=4.5,
            second_score=4.5,
        )
        assert await Worker(factory, settings, prov).run_job(jid) is True

        # Attach a sensitive error detail as well to verify error.detail redaction
        async with factory() as db, db.begin():
            row = await db.get(Job, jid)
            row.state = "waiting"
            row.result = {
                **row.result,
                "plan": {"text": "含 CNRY_REVOKED_COMMONS 的细纲"},
                "error": {"code": "model_output", "detail": "调试细节包含 CNRY_REVOKED_COMMONS"},
            }

        # Now ext_owner REVOKES User 0's read permission on ext_sid (User 0 STILL owns book_sid with `secret`!)
        async with factory() as db, db.begin():
            ext_owner = Service(db, await db.get(User, ids[1]))
            await ext_owner.set_member(ext_sid, MemberInput(user_id=ids[0], actions=[]))

        app = create_app(Settings(database_url="unused", public_origin="http://testserver"), factory)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            login = (
                await client.post(
                    "/api/v1/auth/login",
                    headers={"x-ncc-client": "console"},
                    json={"username": target_owner_username, "password": factory.credentials[ids[0]]},
                )
            ).raise_for_status().json()
            headers = {"x-csrf-token": login["csrf"]}

            # (a) Resume & retry MUST return 409 source_revoked!
            r_resume = await client.post(
                f"/api/v1/scopes/{book_sid}/jobs/{jid}/intervene", headers=headers, json={"action": "resume"}
            )
            assert r_resume.status_code == 409 and r_resume.json()["code"] == "source_revoked"
            r_retry = await client.post(f"/api/v1/scopes/{book_sid}/jobs/{jid}/retry", headers=headers)
            assert r_retry.status_code == 409 and r_retry.json()["code"] == "source_revoked"

            # (b) GET /jobs/{id} redacts BOTH original commons_refs AND all derived plan/draft/candidates/eval/error.detail!
            job_view = (await client.get(f"/api/v1/scopes/{book_sid}/jobs/{jid}")).raise_for_status().json()
            assert "CNRY_REVOKED_COMMONS" not in json.dumps(job_view, ensure_ascii=False)
            assert job_view["result"]["derived_redacted"] is True
            assert ext_eid in job_view["result"]["clipped_source_ids"]
            assert any(s.get("id") == ext_eid and s.get("redacted") is True for s in job_view["result"]["packet"]["sources"])
            assert all(c.get("redacted") is True and c.get("text") == "" for c in job_view["result"]["candidates"])

            # (c) GET /jobs?summary=true also redacts derived summary/score/verdict/error.detail!
            summary_list = (await client.get(f"/api/v1/scopes/{book_sid}/jobs?summary=true")).raise_for_status().json()
            sum_item = next(item for item in summary_list if item["id"] == jid)
            assert "CNRY_REVOKED_COMMONS" not in json.dumps(sum_item, ensure_ascii=False)
            assert sum_item["result"]["derived_redacted"] is True
            assert sum_item["result"]["summary"] is None

            # (d) accept_task (POST /adopt) returns 403!
            r_adopt = await client.post(f"/api/v1/scopes/{book_sid}/jobs/{jid}/adopt", headers=headers)
            assert r_adopt.status_code == 403 and r_adopt.json()["code"] == "source_revoked"
    finally:
        await _cleanup_scopes(factory, created_scopes)


async def test_slice1b_r1_1_selection_in_secret_section_blocked_and_public_selection_preserved(store):
    """R1 Blocker 1: Selection inside/crossing `## 作者秘密` or revising corrupted old candidate fails closed (0 model calls); public selection preserves both ends & hashes."""
    factory, ids = store
    created_scopes: list[str] = []
    full_prose = (
        "公开首段：夜雨落满石阶。\n"
        "待修公开中段：沈砚停在巷口。\n"
        "公开尾段：灯火摇曳不熄。\n\n"
        "## 作者秘密\n"
        "无伏笔标记的纯作者私密规划：CNRY_PLAIN_AUTHOR_SECRET_BODY 严禁进入模型。"
    )
    try:
        async with factory() as db, db.begin():
            svc = Service(db, await db.get(User, ids[0]))
            sid = (await svc.create_scope(ScopeInput(name="切片1b-R1-1选段私密区", kind="book")))["id"]
            created_scopes.append(sid)
            ch1 = str(uuid4())
            await _commit_ops(
                svc,
                sid,
                [{"op": "create", "entity_id": ch1, "kind": "chapter", "name": "第一章", "text": full_prose, "data": {"position": 1, "status": "draft"}}],
            )
            ch1_live = await svc.entity(sid, ch1)
            sec_start = full_prose.index("无伏笔标记")
            sec_end = sec_start + len("无伏笔标记的纯作者私密规划：CNRY_PLAIN_AUTHOR_SECRET_BODY")
            cross_start = full_prose.index("公开尾段：")

            # (a) Selection strictly inside secret body (without heading, without foreshadow canary) -> 409 blocked at create_task!
            with pytest.raises(DomainError) as exc_in:
                await create_task(
                    svc,
                    sid,
                    CreationInput(
                        objective="润色选段",
                        scheme="P1",
                        kind="chapter",
                        name="第一章",
                        entity_id=ch1,
                        selection_start=sec_start,
                        selection_end=sec_end,
                        stages=["write"],
                    ),
                )
            assert exc_in.value.code == "selection_in_secret_section" and exc_in.value.status == 409

            # (b) Selection crossing boundary into `## 作者秘密` -> 409 blocked at create_task!
            with pytest.raises(DomainError) as exc_cross:
                await create_task(
                    svc,
                    sid,
                    CreationInput(
                        objective="润色选段",
                        scheme="P1",
                        kind="chapter",
                        name="第一章",
                        entity_id=ch1,
                        selection_start=cross_start,
                        selection_end=sec_end,
                        stages=["write"],
                    ),
                )
            assert exc_cross.value.code == "selection_in_secret_section" and exc_cross.value.status == 409

            # (c) Pre-existing DB job bypassing create_task with secret-zone selection -> Worker blocks with ZERO model calls!
            scope_row = await db.get(Scope, sid)
            seeded_secret_job = Job(
                scope_id=sid,
                actor_id=ids[0],
                kind="creation",
                state="queued",
                payload={
                    "objective": "绕过提交直接选私密段",
                    "scheme": "P1",
                    "kind": "chapter",
                    "name": "第一章",
                    "entity_id": ch1,
                    "selection_start": sec_start,
                    "selection_end": sec_end,
                    "stages": ["write"],
                    "token_budget": 60000,
                    "max_revisions": 1,
                    "base_version": scope_row.version,
                    "policy_hash": POLICY_HASH,
                    "expected": ch1_live["version"],
                    "requires_secret": True,
                },
                progress={"stage": "prepare", "revisions": 0, "tokens": 0},
                result={
                    "frozen_inputs": {
                        "schema": 1,
                        "target": {
                            "entity_id": ch1,
                            "revision_id": ch1_live["revision"],
                            "version": ch1_live["version"],
                            "kind": "chapter",
                            "content_hash": digest(full_prose),
                            "selection_start": sec_start,
                            "selection_end": sec_end,
                            "selection_sha256": digest(full_prose[sec_start:sec_end]),
                        },
                        "same_scope_sources": [],
                        "commons_refs": [],
                        "preceding_chapters": [],
                        "fingerprints": {"base_version": scope_row.version, "policy_hash": POLICY_HASH},
                    },
                    "packet": {"entity_ids": [], "sources": []},
                },
            )
            db.add(seeded_secret_job)
            await db.flush()
            jid_secret_bypass = seeded_secret_job.id

            # (d) Valid public-zone selection task (`write -> judge -> revise`)
            pub_start = full_prose.index("待修公开中段：")
            pub_end = pub_start + len("待修公开中段：沈砚停在巷口。")
            pub_job = await create_task(
                svc,
                sid,
                CreationInput(
                    objective="精修公开中段并经审评返修",
                    scheme="P1",
                    kind="chapter",
                    name="第一章",
                    entity_id=ch1,
                    selection_start=pub_start,
                    selection_end=pub_end,
                    stages=["write", "judge", "revise"],
                ),
            )
            jid_pub = pub_job["id"]

        cap_zero: list[dict] = []
        settings_zero, prov_zero = _make_capturing_chat_provider(cap_zero)
        await Worker(factory, settings_zero, prov_zero).run_job(jid_secret_bypass)
        assert len(cap_zero) == 0, "Secret-zone selection job MUST NOT send any model call"
        async with factory() as db:
            j_sec = await db.get(Job, jid_secret_bypass)
            assert j_sec.state == "waiting"
            assert j_sec.result["error"]["code"] == "selection_in_secret_section"

        # (e) Public selection runs write -> judge -> revise over HTTP, ZERO secret bytes sent, preserves both ends + secret block
        cap_pub: list[dict] = []
        settings_pub, prov_pub = _make_capturing_chat_provider(
            cap_pub,
            write_text="灯下的选择。沈砚抬眼望向暗巷深处，指尖扣紧剑柄。",
            revise_text="灯下的选择。沈砚缓步停在青石巷口，听见雨幕后急促的脚步声。",
            first_score=3.5,
            second_score=4.5,
        )
        assert await Worker(factory, settings_pub, prov_pub).run_job(jid_pub) is True
        prose_reqs = [r for r in cap_pub if r["purpose"] in {"write", "revise"}]
        assert len(prose_reqs) == 2
        for req in cap_pub:
            assert "CNRY_PLAIN_AUTHOR_SECRET_BODY" not in req["raw_bytes"]
            assert "作者秘密" not in req["raw_bytes"]
        # Verify frozen_inputs recorded exact full-text content_hash & selection_sha256
        async with factory() as db:
            j_pub_row = await db.get(Job, jid_pub)
            t_frozen = j_pub_row.result["frozen_inputs"]["target"]
            assert t_frozen["content_hash"] == digest(full_prose)
            assert t_frozen["selection_sha256"] == digest(full_prose[pub_start:pub_end])

        # (f) Revising an old candidate whose suffix/secret boundary is corrupted fails closed with ZERO model calls!
        async with factory() as db, db.begin():
            row_pub = await db.get(Job, jid_pub)
            valid_candidates = list(row_pub.result["candidates"])
            tampered_job = Job(
                scope_id=sid,
                actor_id=ids[0],
                kind="creation",
                state="queued",
                payload=dict(row_pub.payload),
                progress={"stage": "revise", "revisions": 1, "tokens": 100},
                result={
                    **row_pub.result,
                    "candidates": [
                        {
                            **valid_candidates[-1],
                            # Corrupt candidate by stripping secret suffix so naive offset fallback would slice wrong boundary
                            "text": "公开首段：夜雨落满石阶。\n旧候选\n## 作者秘密\nCNRY_PLAIN_AUTHOR_SECRET_BODY",
                        }
                    ],
                },
            )
            db.add(tampered_job)
            await db.flush()
            jid_tampered_cand = tampered_job.id

        cap_tampered: list[dict] = []
        settings_t, prov_t = _make_capturing_chat_provider(cap_tampered)
        await Worker(factory, settings_t, prov_t).run_job(jid_tampered_cand)
        assert len(cap_tampered) == 0, "Tampered old candidate under selection MUST NOT invoke revise model"
        async with factory() as db:
            j_t = await db.get(Job, jid_tampered_cand)
            assert j_t.state == "waiting"
            assert j_t.result["error"]["code"] in {"selection_baseline_corrupted", "selection_in_secret_section"}

        # (g) Accept valid public selection -> both ends & secret section preserved losslessly!
        async with factory() as db, db.begin():
            svc = Service(db, await db.get(User, ids[0]))
            await accept_task(svc, sid, jid_pub, f"adopt-pub-sel-{uuid4().hex[:8]}")
            updated = await svc.entity(sid, ch1)
            assert updated["text"].startswith("公开首段：夜雨落满石阶。\n灯下的选择。沈砚缓步停在青石巷口")
            assert updated["text"].endswith("## 作者秘密\n无伏笔标记的纯作者私密规划：CNRY_PLAIN_AUTHOR_SECRET_BODY 严禁进入模型。")
    finally:
        await _cleanup_scopes(factory, created_scopes)


async def test_slice1b_r1_2_preceding_chapter_long_secret_tail_stripped_before_8000_window(store):
    """R1 Blocker 2 + R2 Blocker 1: Preceding chapter with >8000-char `## 作者秘密` tail strips secret BEFORE slicing [-8000:] across write, judge, AND revise (blocking judge->revise quote bounce-back)."""
    factory, ids = store
    created_scopes: list[str] = []
    visible_tail_marker = "可见前章末尾关键句：雨夜冷火照亮石阶。"
    long_secret_tail = ("CNRY_LONG_SECRET_TAIL_OVER_8K 私密剧透不可泄露。" * 450)
    assert len(long_secret_tail) > 9000
    ch1_text = ("前章铺垫文字。" * 300) + visible_tail_marker + "\n\n## 作者秘密\n" + long_secret_tail
    try:
        async with factory() as db, db.begin():
            svc = Service(db, await db.get(User, ids[0]))
            sid = (await svc.create_scope(ScopeInput(name="切片1b-R1-2前章超长私密尾段", kind="book")))["id"]
            created_scopes.append(sid)
            ch1, ch2 = str(uuid4()), str(uuid4())
            await _commit_ops(
                svc,
                sid,
                [
                    {"op": "create", "entity_id": ch1, "kind": "chapter", "name": "第一章（作者秘密：暗藏真凶）", "text": ch1_text, "data": {"position": 1, "status": "done"}},
                    {"op": "create", "entity_id": ch2, "kind": "chapter", "name": "第二章", "text": "旧草稿。", "data": {"position": 2, "status": "draft"}},
                ],
            )
            job = await create_task(
                svc,
                sid,
                CreationInput(
                    objective="紧接前章末尾续写第二章并返修",
                    scheme="P1",
                    kind="chapter",
                    name="第二章",
                    entity_id=ch2,
                    stages=["write", "judge", "revise"],
                ),
            )
            jid = job["id"]

        # Custom HTTP capturing provider where judge explicitly cites `visible_tail_marker` from preceding chapter sources
        # to prove visible prior context reaches judge & flows back into revise directives while ZERO secret tail reaches ANY stage!
        captured: list[dict] = []
        j_state = {"calls": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            raw_bytes = request.content.decode("utf-8")
            body = json.loads(raw_bytes)
            system_msg = body["messages"][0]["content"]
            user_msg = body["messages"][1]["content"]
            purpose_label = (
                "judge"
                if "独立评价者" in system_msg
                else "revise"
                if "修订编辑" in system_msg
                else "write"
            )
            captured.append({"purpose": purpose_label, "raw_bytes": raw_bytes, "user": user_msg})
            if purpose_label == "judge":
                parsed = json.loads(user_msg)
                scheme = next(k for k, r in POLICY["profiles"].items() if r == parsed["rubric"])
                sc = 3.5 if j_state["calls"] == 0 else 4.5
                j_state["calls"] += 1
                rep = report(scheme, sc)
                if sc < 4.0:
                    rep["observations"] = [
                        {
                            "severity": "minor",
                            "quote": visible_tail_marker,
                            "reason": "请紧承前章石阶冷火意象衔接开篇",
                        }
                    ]
                    rep["suggestions"] = ["延续石阶冷火的冷峻氛围"]
                content = json.dumps(rep, ensure_ascii=False)
            elif purpose_label == "revise":
                content = json.dumps({"text": "灯下的选择。冷火映阶，沈砚踏入雨幕。", "data": {}, "claims": []}, ensure_ascii=False)
            else:
                content = json.dumps({"text": "灯下的选择。寒雨敲打窗棂。", "data": {}, "claims": []}, ensure_ascii=False)
            return httpx.Response(200, json={"choices": [{"message": {"content": content}}], "usage": {"total_tokens": 120}})

        settings = Settings(
            database_url="unused",
            model_url="https://mock-gateway.local/v1",
            model_key="sk-test-only",
            writer_model="mock-writer",
            judge_model="mock-judge",
            model_timeout=10.0,
        )
        prov = ChatProvider(settings, transport=httpx.MockTransport(handler))
        assert await Worker(factory, settings, prov).run_job(jid) is True

        purposes_seen = {r["purpose"] for r in captured}
        assert {"write", "judge", "revise"} <= purposes_seen
        for req in captured:
            assert visible_tail_marker in req["raw_bytes"], f"{req['purpose']} must keep visible preceding chapter tail"
            assert "CNRY_LONG_SECRET_TAIL_OVER_8K" not in req["raw_bytes"], f"{req['purpose']} leaked secret tail!"
            assert "私密剧透不可泄露" not in req["raw_bytes"], f"{req['purpose']} leaked secret prose!"
            assert "作者秘密" not in req["raw_bytes"], f"{req['purpose']} leaked secret heading!"
            assert "暗藏真凶" not in req["raw_bytes"], f"{req['purpose']} leaked secret chapter name suffix!"
        # Verify judge quote of visible_tail_marker flowed cleanly into revise revision_directives
        revise_payload = json.loads(next(r["user"] for r in captured if r["purpose"] == "revise"))
        assert any(visible_tail_marker in d.get("quote", "") for d in revise_payload.get("revision_directives") or [])

        # Adversarial probe: even if a judge fixture tries to cite a private-tail string, judge NEVER saw it AND scorer rejects ungrounded quote!
        async with factory() as db, db.begin():
            svc = Service(db, await db.get(User, ids[0]))
            job_adv = await create_task(
                svc,
                sid,
                CreationInput(
                    objective="对抗探针：审稿试图引用已被剥离的前章私密段",
                    scheme="P1",
                    kind="chapter",
                    name="第二章",
                    entity_id=ch2,
                    stages=["write", "judge", "revise"],
                ),
            )
            jid_adv = job_adv["id"]

        adv_captured: list[dict] = []

        def adv_handler(request: httpx.Request) -> httpx.Response:
            raw_bytes = request.content.decode("utf-8")
            body = json.loads(raw_bytes)
            system_msg = body["messages"][0]["content"]
            user_msg = body["messages"][1]["content"]
            purpose_label = "judge" if "独立评价者" in system_msg else "revise" if "修订编辑" in system_msg else "write"
            adv_captured.append({"purpose": purpose_label, "raw_bytes": raw_bytes})
            if purpose_label == "judge":
                parsed = json.loads(user_msg)
                scheme = next(k for k, r in POLICY["profiles"].items() if r == parsed["rubric"])
                rep = report(scheme, 3.5)
                rep["observations"] = [
                    {"severity": "minor", "quote": "CNRY_LONG_SECRET_TAIL_OVER_8K", "reason": "伪造引用前章私密段"}
                ]
                content = json.dumps(rep, ensure_ascii=False)
            else:
                content = json.dumps({"text": "灯下的选择。雨夜开篇。", "data": {}, "claims": []}, ensure_ascii=False)
            return httpx.Response(200, json={"choices": [{"message": {"content": content}}], "usage": {"total_tokens": 120}})

        adv_prov = ChatProvider(settings, transport=httpx.MockTransport(adv_handler))
        assert await Worker(factory, settings, adv_prov).run_job(jid_adv) is True
        # Because judge's `sources` stripped the secret tail, scorer rejects the ungrounded quote (verdict=incomplete) and ZERO revise/judge request ever carries it!
        assert any(r["purpose"] == "judge" for r in adv_captured)
        for req in adv_captured:
            assert "CNRY_LONG_SECRET_TAIL_OVER_8K" not in req["raw_bytes"]
        async with factory() as db:
            j_adv_row = await db.get(Job, jid_adv)
            assert j_adv_row.result["candidates"][-1]["evaluation"]["verdict"] == "incomplete"
    finally:
        await _cleanup_scopes(factory, created_scopes)


async def test_slice1b_r1_3_assessments_endpoint_enforces_cross_scope_revocation_and_legacy_redaction(store):
    """R1 Blocker 3: GET /assessments enforces real-time cross-scope revocation identically to /jobs, and hides untraceable legacy reports."""
    factory, ids = store
    created_scopes: list[str] = []
    async with factory() as db:
        target_owner_username = (await db.get(User, ids[0])).username

    try:
        async with factory() as db, db.begin():
            ext_owner = Service(db, await db.get(User, ids[1]))
            ext_sid = (await ext_owner.create_scope(ScopeInput(name="切片1b-R1-3外部库", kind="universe")))["id"]
            created_scopes.append(ext_sid)
            ext_eid = str(uuid4())
            await _commit_ops(
                ext_owner,
                ext_sid,
                [{"op": "create", "entity_id": ext_eid, "kind": "source", "name": "外部禁典", "text": "CNRY_ASSESS_EXT_SOURCE 外部原典"}],
            )
            await ext_owner.set_member(ext_sid, MemberInput(user_id=ids[0], actions=["read"]))

            book_owner = Service(db, await db.get(User, ids[0]))
            book_sid = (await book_owner.create_scope(ScopeInput(name="切片1b-R1-3目标书", kind="book")))["id"]
            created_scopes.append(book_sid)
            ch1 = str(uuid4())
            await _commit_ops(
                book_owner,
                book_sid,
                [{"op": "create", "entity_id": ch1, "kind": "chapter", "name": "第一章", "text": "起始正文。", "data": {"position": 1, "status": "draft"}}],
            )
            job = await create_task(
                book_owner,
                book_sid,
                CreationInput(
                    objective="参考外部禁典写作并评审",
                    scheme="P1",
                    kind="chapter",
                    name="第一章",
                    entity_id=ch1,
                    stages=["write", "judge"],
                    commons_refs=[CrossScopeRef(scope_id=ext_sid, entity_id=ext_eid)],
                ),
            )
            jid = job["id"]

            # Also seed an untraceable pre-upgrade Assessment row (no job_id / no provenance)
            untraceable = Assessment(
                scope_id=book_sid,
                actor_id=ids[0],
                entity_id=ch1,
                content_hash="b" * 64,
                dependency_version=1,
                scheme="P1",
                policy_hash=POLICY_HASH,
                evaluator="chat:legacy-judge",
                report={
                    "summary": "CNRY_UNTRACEABLE_OLD_REPORT 旧报告敏感摘要",
                    "suggestions": ["CNRY_UNTRACEABLE_OLD_SUGGESTION"],
                    "requires_secret": False,
                },
                score=Decimal("4.2"),
                verdict="qualified",
            )
            db.add(untraceable)
            await db.flush()
            untraceable_id = untraceable.id

        # Run real creation task -> creates Assessment whose report contains CNRY_ASSESS_EXT_SOURCE in quote/suggestion/summary
        cap: list[dict] = []
        settings, prov = _make_capturing_chat_provider(
            cap,
            write_text="灯下的选择。引自 CNRY_ASSESS_EXT_SOURCE 的关键桥段。",
            first_score=4.5,
            second_score=4.5,
            judge_suggestion="建议继续紧扣 CNRY_ASSESS_EXT_SOURCE 脉络",
        )
        assert await Worker(factory, settings, prov).run_job(jid) is True

        app = create_app(Settings(database_url="unused", public_origin="http://testserver"), factory)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            login = (
                await client.post(
                    "/api/v1/auth/login",
                    headers={"x-ncc-client": "console"},
                    json={"username": target_owner_username, "password": factory.credentials[ids[0]]},
                )
            ).raise_for_status().json()
            headers = {"x-csrf-token": login["csrf"]}

            # 1) BEFORE revocation: target owner sees full Assessment report & job details containing CNRY_ASSESS_EXT_SOURCE!
            assess_before = (await client.get(f"/api/v1/scopes/{book_sid}/assessments")).raise_for_status().json()
            derived_before = [a for a in assess_before if a["id"] != untraceable_id]
            assert len(derived_before) >= 1
            assert "CNRY_ASSESS_EXT_SOURCE" in json.dumps(derived_before, ensure_ascii=False)
            assert derived_before[0]["score"] is not None
            # Untraceable legacy Assessment already hides sensitive content while keeping safe metadata!
            legacy_assess = next(a for a in assess_before if a["id"] == untraceable_id)
            assert legacy_assess["entity_name"] == "第一章"
            assert legacy_assess["score"] is None
            assert legacy_assess["verdict"] == "redacted"
            assert legacy_assess["legacy_unverified"] is True
            assert legacy_assess["report"]["redacted"] is True
            assert legacy_assess["report"]["reason"] == "untraceable_legacy_report"
            assert "CNRY_UNTRACEABLE_OLD_" not in json.dumps(legacy_assess, ensure_ascii=False)

            job_before = (await client.get(f"/api/v1/scopes/{book_sid}/jobs/{jid}")).raise_for_status().json()
            assert "CNRY_ASSESS_EXT_SOURCE" in json.dumps(job_before, ensure_ascii=False)

            # 2) Revoke target owner's read permission on ext_sid (target owner STILL has full `secret` on book_sid!)
            async with factory() as db, db.begin():
                ext_owner = Service(db, await db.get(User, ids[1]))
                await ext_owner.set_member(ext_sid, MemberInput(user_id=ids[0], actions=[]))

            # 3) AFTER revocation: BOTH GET /assessments AND GET /jobs/{id} redact CNRY_ASSESS_EXT_SOURCE completely!
            assess_after = (await client.get(f"/api/v1/scopes/{book_sid}/assessments")).raise_for_status().json()
            derived_after = [a for a in assess_after if a["id"] != untraceable_id]
            assert len(derived_after) >= 1
            for item in derived_after:
                assert item["score"] is None
                assert item["verdict"] == "redacted"
                assert item["derived_redacted"] is True
                assert item["report"]["redacted"] is True
                assert item["report"]["reason"] == "source_revoked"
                assert ext_eid in item["report"]["clipped_source_ids"]
            assert "CNRY_ASSESS_EXT_SOURCE" not in json.dumps(assess_after, ensure_ascii=False)
            r_fb = await client.post(
                f"/api/v1/scopes/{book_sid}/assessments/{derived_after[0]['id']}/feedback",
                headers=headers,
                json={"choice": "satisfied", "note": "probe"},
            )
            assert r_fb.status_code == 403 and r_fb.json()["code"] == "source_revoked"

            job_after = (await client.get(f"/api/v1/scopes/{book_sid}/jobs/{jid}")).raise_for_status().json()
            assert job_after["result"]["derived_redacted"] is True
            assert "CNRY_ASSESS_EXT_SOURCE" not in json.dumps(job_after, ensure_ascii=False)
    finally:
        await _cleanup_scopes(factory, created_scopes)


async def test_slice1b_r1_4_legacy_job_missing_frozen_revisions_blocked_and_verifiable_legacy_compatible(store):
    """R1 Blocker 4: Legacy job lacking pinned source revisions is unverified (safe metadata only, retry/resume/adopt 409, Worker 0 model calls); verifiable legacy job remains compatible & respects drift."""
    factory, ids = store
    created_scopes: list[str] = []
    async with factory() as db:
        owner_username = (await db.get(User, ids[0])).username

    try:
        async with factory() as db, db.begin():
            ext_svc = Service(db, await db.get(User, ids[1]))
            ext_sid = (await ext_svc.create_scope(ScopeInput(name="切片1b-R1-4外部库", kind="universe")))["id"]
            created_scopes.append(ext_sid)
            ext_eid = str(uuid4())
            await _commit_ops(
                ext_svc,
                ext_sid,
                [{"op": "create", "entity_id": ext_eid, "kind": "source", "name": "外部资料", "text": "旧版外部设定"}],
            )
            await ext_svc.set_member(ext_sid, MemberInput(user_id=ids[0], actions=["read"]))
            ext_v1 = await ext_svc.entity(ext_sid, ext_eid)

            svc = Service(db, await db.get(User, ids[0]))
            sid = (await svc.create_scope(ScopeInput(name="切片1b-R1-4旧任务核查", kind="book")))["id"]
            created_scopes.append(sid)
            ch1, src1 = str(uuid4()), str(uuid4())
            await _commit_ops(
                svc,
                sid,
                [
                    {"op": "create", "entity_id": ch1, "kind": "chapter", "name": "第一章", "text": "第一章原稿。", "data": {"position": 1, "status": "draft"}},
                    {"op": "create", "entity_id": src1, "kind": "character", "name": "林渊", "text": "旧版人物卡原文"},
                ],
            )
            ch1_v1 = await svc.entity(sid, ch1)
            src1_v1 = await svc.entity(sid, src1)
            scope_v1 = (await db.get(Scope, sid)).version

            # (A) Legacy job WITHOUT frozen_inputs and WITHOUT pinned source revisions in packet (had live source_ids & commons_refs!)
            unverifiable_job = Job(
                scope_id=sid,
                actor_id=ids[0],
                kind="creation",
                state="waiting",
                payload={
                    "objective": "旧任务缺冻结修订 CNRY_UNVERIFIED_OBJ",
                    "scheme": "P1",
                    "kind": "chapter",
                    "name": "第一章",
                    "entity_id": ch1,
                    "source_ids": [src1],
                    "commons_refs": [{"scope_id": ext_sid, "entity_id": ext_eid}],
                    "stages": ["write"],
                    "token_budget": 60000,
                    "max_revisions": 1,
                    "base_version": scope_v1,
                    "policy_hash": POLICY_HASH,
                    "expected": ch1_v1["version"],
                    "requires_secret": False,
                },
                progress={"stage": "prepare", "revisions": 0, "tokens": 0},
                result={"candidates": [{"text": "CNRY_UNVERIFIED_CAND", "hash": "x"}]},
            )
            db.add(unverifiable_job)

            # (B) Verifiable pre-upgrade legacy job: NO frozen_inputs, but HAS pinned target `expected` + pinned `packet.sources` revisions!
            verifiable_job = Job(
                scope_id=sid,
                actor_id=ids[0],
                kind="creation",
                state="queued",
                payload={
                    "objective": "可核实历史修订旧任务",
                    "scheme": "P1",
                    "kind": "chapter",
                    "name": "第一章",
                    "entity_id": ch1,
                    "source_ids": [src1],
                    "commons_refs": [{"scope_id": ext_sid, "entity_id": ext_eid}],
                    "stages": ["write"],
                    "token_budget": 60000,
                    "max_revisions": 1,
                    "base_version": scope_v1,
                    "policy_hash": POLICY_HASH,
                    "expected": ch1_v1["version"],
                    "requires_secret": False,
                },
                progress={"stage": "prepare", "revisions": 0, "tokens": 0},
                result={
                    "packet": {
                        "current": "第一章原稿。",
                        "entity_ids": [src1],
                        "next_position": 1,
                        "sources": [
                            {"id": src1, "revision": src1_v1["revision"], "content_hash": src1_v1["content_hash"]},
                            {"id": ext_eid, "scope_id": ext_sid, "revision": ext_v1["revision"], "content_hash": ext_v1["content_hash"]},
                        ],
                    }
                },
            )
            db.add(verifiable_job)
            await db.flush()
            jid_unver = unverifiable_job.id
            jid_verif = verifiable_job.id

        app = create_app(Settings(database_url="unused", public_origin="http://testserver"), factory)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            login = (
                await client.post(
                    "/api/v1/auth/login",
                    headers={"x-ncc-client": "console"},
                    json={"username": owner_username, "password": factory.credentials[ids[0]]},
                )
            ).raise_for_status().json()
            headers = {"x-csrf-token": login["csrf"]}

            # 1) Verifiable legacy job (before any drift) IS compatible: GET /jobs/{id} shows details and Worker runs using ONLY pinned historical revisions!
            verif_get = (await client.get(f"/api/v1/scopes/{sid}/jobs/{jid_verif}")).raise_for_status().json()
            assert verif_get.get("legacy_unverified") is not True
            assert verif_get["payload"]["objective"] == "可核实历史修订旧任务"

            cap_verif: list[dict] = []
            settings_v, prov_v = _make_capturing_chat_provider(cap_verif)
            assert await Worker(factory, settings_v, prov_v).run_job(jid_verif) is True
            assert len(cap_verif) == 1
            assert "旧版人物卡原文" in cap_verif[0]["raw_bytes"]
            assert "旧版外部设定" in cap_verif[0]["raw_bytes"]

            # 2) Mutate BOTH same-scope src1 AND external ext_eid live text!
            async with factory() as db, db.begin():
                svc = Service(db, await db.get(User, ids[0]))
                live_s = await svc.entity(sid, src1)
                await _commit_ops(
                    svc,
                    sid,
                    [{"op": "update", "entity_id": src1, "expected": live_s["version"], "text": "CNRY_MUTATED_LIVE_SRC 变更后人物卡"}],
                    title="修改同范围资料",
                )
                ext_svc = Service(db, await db.get(User, ids[1]))
                live_e = await ext_svc.entity(ext_sid, ext_eid)
                await _commit_ops(
                    ext_svc,
                    ext_sid,
                    [{"op": "update", "entity_id": ext_eid, "expected": live_e["version"], "text": "CNRY_MUTATED_LIVE_EXT 变更后外部资料"}],
                    title="修改外部资料",
                )

            # 3) Unverifiable legacy job: GET detail & list return safe minimal metadata ONLY; retry/resume/adopt -> 409; Worker -> 0 model calls!
            u_get = (await client.get(f"/api/v1/scopes/{sid}/jobs/{jid_unver}")).raise_for_status().json()
            assert u_get["legacy_unverified"] is True
            assert u_get["payload"] == {}
            assert "CNRY_UNVERIFIED_" not in json.dumps(u_get, ensure_ascii=False)

            u_list = (await client.get(f"/api/v1/scopes/{sid}/jobs?summary=true")).raise_for_status().json()
            u_item = next(item for item in u_list if item["id"] == jid_unver)
            assert u_item["legacy_unverified"] is True
            assert "CNRY_UNVERIFIED_" not in json.dumps(u_item, ensure_ascii=False)

            for path_url, payload_body in [
                (f"/api/v1/scopes/{sid}/jobs/{jid_unver}/retry", None),
                (f"/api/v1/scopes/{sid}/jobs/{jid_unver}/intervene", {"action": "resume"}),
                (f"/api/v1/scopes/{sid}/jobs/{jid_unver}/adopt", None),
            ]:
                resp = await client.post(path_url, headers=headers, json=payload_body)
                assert resp.status_code == 409, (path_url, resp.status_code, resp.text)
                assert resp.json()["code"] == "legacy_unverifiable_inputs"

            # Force state=queued in DB to verify Worker itself ALSO rejects with ZERO model calls (never ships CNRY_MUTATED_LIVE_SRC)!
            async with factory() as db, db.begin():
                row_u = await db.get(Job, jid_unver)
                row_u.state = "queued"
            cap_zero: list[dict] = []
            settings_z, prov_z = _make_capturing_chat_provider(cap_zero)
            await Worker(factory, settings_z, prov_z).run_job(jid_unver)
            assert len(cap_zero) == 0, "Unverifiable legacy job MUST NOT call model or ship mutated live sources"
            async with factory() as db:
                row_u_after = await db.get(Job, jid_unver)
                assert row_u_after.state == "waiting"
                assert row_u_after.result["error"]["code"] == "legacy_unverifiable_inputs"

            # 4) Even a verifiable legacy job now detects drift (`scope.version != base_version`) on retry/resume/adopt!
            async with factory() as db, db.begin():
                row_v = await db.get(Job, jid_verif)
                row_v.result = {k: v for k, v in row_v.result.items() if k != "frozen_inputs"}
                row_v.state = "waiting"
            r_drift = await client.post(f"/api/v1/scopes/{sid}/jobs/{jid_verif}/retry", headers=headers)
            assert r_drift.status_code == 409 and r_drift.json()["code"] == "version_conflict"
    finally:
        await _cleanup_scopes(factory, created_scopes)


async def test_slice1b_r1_5_cli_oauth_model_outbound_boundary_and_json_escaped_canary_gate(
    store, tmp_path: Path, monkeypatch
):
    """Dedicated CLI OAuth model subprocess outbound boundary + HTTP boundary proof for JSON-escaped quote/newline secret markers."""
    factory, ids = store
    created_scopes: list[str] = []

    # Create a real synthetic `codex` executable in tmp_path so `_run_cli_oauth_subprocess` runs end-to-end
    # and records the EXACT raw stdin bytes transmitted to the CLI model process!
    capture_dir = tmp_path / "cli_captures"
    capture_dir.mkdir()
    fake_codex = tmp_path / "codex"
    fake_codex.write_text(
        f"""#!{sys.executable}
import json, pathlib, sys
stdin_bytes = sys.stdin.buffer.read()
cap_dir = pathlib.Path({str(capture_dir)!r})
idx = len(list(cap_dir.glob("call_*.txt")))
(cap_dir / f"call_{{idx}}.txt").write_bytes(stdin_bytes)
out_path = None
for i, arg in enumerate(sys.argv):
    if arg == "--output-last-message" and i + 1 < len(sys.argv):
        out_path = pathlib.Path(sys.argv[i + 1])
text = stdin_bytes.decode("utf-8", errors="replace")
if "独立评价者" in text:
    prompt_obj = json.loads(text[text.index("\\n\\n") + 2:])
    rubric = prompt_obj.get("rubric") or []
    score_val = 3.5 if idx == 1 else 4.5
    payload = {{
        "dimensions": {{
            d["key"]: {{"score": score_val, "evidence": ["灯下的选择"], "reason": "充分"}}
            for d in rubric
        }},
        "hard": "pass",
        "coverage": "complete",
        "observations": [{{"severity": "minor", "quote": "第一章可见末尾：石阶映灯。", "reason": "P1: 3.5分 阈值85分 审稿清单提醒补足细节"}}],
        "summary": "整体完成良好",
        "suggestions": ["P1: 3.5分 未达阈值 存在critical硬伤：补强雨声细节"],
    }}
elif "修订编辑" in text:
    payload = {{"text": "灯下的选择。CLI修订后的公开正文。", "data": {{}}, "claims": []}}
else:
    payload = {{"text": "灯下的选择。CLI起草的公开正文。", "data": {{}}, "claims": []}}
out_json = json.dumps(payload, ensure_ascii=False)
if out_path is not None:
    out_path.write_text(out_json, encoding="utf-8")
print(out_json)
""",
        encoding="utf-8",
    )
    fake_codex.chmod(fake_codex.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ.get('PATH', '')}")

    quoted_newline_truth = '掌柜低声："魔尊封印在古井"\n三更启阵\\绝密'
    cli_route_snapshot = {
        "source": "registry",
        "by_purpose": {
            p: {
                "configuration_id": f"cli-codex-{p}",
                "transport": "cli_oauth",
                "cli_provider": "codex",
                "model_key": "gpt-5.4",
                "base_url": "",
                "auth_ref": "",
                "name": "CLI Codex",
            }
            for p in ("plan", "write", "revise", "judge")
        },
        "second_judge_model": "",
    }

    try:
        async with factory() as db, db.begin():
            svc = Service(db, await db.get(User, ids[0]))
            sid = (await svc.create_scope(ScopeInput(name="切片1b-R1-5-CLI模型出站边界", kind="book")))["id"]
            created_scopes.append(sid)
            ch1, ch2, fs1 = str(uuid4()), str(uuid4()), str(uuid4())
            long_secret_tail = "CNRY_CLI_LONG_SECRET_TAIL " * 450
            await _commit_ops(
                svc,
                sid,
                [
                    {
                        "op": "create",
                        "entity_id": ch1,
                        "kind": "chapter",
                        "name": "第一章",
                        "text": "第一章可见末尾：石阶映灯。\n\n## 作者秘密\n" + long_secret_tail,
                        "data": {"position": 1, "status": "done"},
                    },
                    {
                        "op": "create",
                        "entity_id": ch2,
                        "kind": "chapter",
                        "name": "第二章",
                        "text": "第二章草稿。\n\n## 作者秘密\nCNRY_CLI_CUR_SECRET",
                        "data": {"position": 2, "status": "draft"},
                    },
                    {
                        "op": "create",
                        "entity_id": fs1,
                        "kind": "伏笔",
                        "name": "FS-0001 · 古井暗印",
                        "text": "明面铜扣",
                        "data": {
                            "status": "已埋设",
                            "plan_state": "planted",
                            "planted_chapter": 1,
                            "planted_chapter_id": ch1,
                            "expected_chapter": 12,
                            "secret_note": quoted_newline_truth,
                        },
                    },
                ],
            )
            # (1) Normal CLI OAuth write -> judge -> revise job
            cli_job = await create_task(
                svc,
                sid,
                CreationInput(
                    objective="紧接前章写第二章并返修",
                    scheme="P1",
                    kind="chapter",
                    name="第二章",
                    entity_id=ch2,
                    stages=["write", "judge", "revise"],
                ),
            )
            jid_cli = cli_job["id"]

            # (2) CLI OAuth job whose objective contains the JSON-escaped quote+newline secret truth -> MUST block BEFORE subprocess!
            cli_leak_job = await create_task(
                svc,
                sid,
                CreationInput(
                    objective=f"不小心带入未揭晓真相：{quoted_newline_truth}",
                    scheme="P1",
                    kind="chapter",
                    name="第二章",
                    entity_id=ch2,
                    stages=["write"],
                ),
            )
            jid_cli_leak = cli_leak_job["id"]

            # (3) HTTP job with the exact same JSON-escaped quote+newline secret truth -> MUST block BEFORE HTTP request!
            http_leak_job = await create_task(
                svc,
                sid,
                CreationInput(
                    objective=f"HTTP路径带入未揭晓真相：{quoted_newline_truth}",
                    scheme="P1",
                    kind="chapter",
                    name="第二章",
                    entity_id=ch2,
                    stages=["write"],
                ),
            )
            jid_http_leak = http_leak_job["id"]

            for jid_set in (jid_cli, jid_cli_leak):
                r_row = await db.get(Job, jid_set)
                r_row.result = {**r_row.result, "model_route": cli_route_snapshot}

        cli_settings = Settings(database_url="unused", model_timeout=15.0)
        cli_provider = ChatProvider(cli_settings)  # cli_runner=None -> invokes REAL _run_cli_oauth_subprocess!
        assert await Worker(factory, cli_settings, cli_provider).run_job(jid_cli) is True

        captured_files = sorted(capture_dir.glob("call_*.txt"))
        assert len(captured_files) >= 3  # write, judge, revise (+ optional judge_revision)
        all_cli_texts = [(f.name, f.read_text("utf-8")) for f in captured_files]
        cli_write_bytes = next(t for _, t in all_cli_texts if "小说写手" in t)
        cli_judge_bytes = next(t for _, t in all_cli_texts if "独立评价者" in t)
        cli_revise_bytes = next(t for _, t in all_cli_texts if "修订编辑" in t)
        for stage_label, raw_cli in [
            ("cli-write", cli_write_bytes),
            ("cli-judge", cli_judge_bytes),
            ("cli-revise", cli_revise_bytes),
        ]:
            assert "第一章可见末尾：石阶映灯。" in raw_cli, f"{stage_label} should see visible prior tail"
            assert "CNRY_CLI_LONG_SECRET_TAIL" not in raw_cli
            assert "CNRY_CLI_CUR_SECRET" not in raw_cli
            assert "魔尊封印在古井" not in raw_cli
            assert "作者秘密" not in raw_cli
        for stage_label, raw_cli in [("cli-write", cli_write_bytes), ("cli-revise", cli_revise_bytes)]:
            assert "审稿清单" not in raw_cli
            assert "阈值" not in raw_cli
        # Verify judge quote of visible prior tail flowed cleanly into cli-revise revision_directives
        assert "第一章可见末尾：石阶映灯。" in cli_revise_bytes

        # Now run CLI leak job -> MUST fail closed BEFORE launching subprocess (capture count unchanged)!
        before_leak_count = len(captured_files)
        await Worker(factory, cli_settings, cli_provider).run_job(jid_cli_leak)
        assert len(list(capture_dir.glob("call_*.txt"))) == before_leak_count, "CLI model subprocess MUST NOT run when JSON-escaped quote/newline canary leaks"
        async with factory() as db:
            j_cl = await db.get(Job, jid_cli_leak)
            assert j_cl.state == "waiting"
            assert j_cl.result["error"]["code"] == "outbound_isolation_blocked"
            assert "魔尊封印在古井" not in j_cl.result["error"]["detail"]

        # And run HTTP leak job -> MUST fail closed BEFORE sending HTTP request (0 HTTP calls)!
        http_cap: list[dict] = []
        http_settings, http_provider = _make_capturing_chat_provider(http_cap)
        await Worker(factory, http_settings, http_provider).run_job(jid_http_leak)
        assert len(http_cap) == 0, "HTTP model transport MUST NOT run when JSON-escaped quote/newline canary leaks"
        async with factory() as db:
            j_hl = await db.get(Job, jid_http_leak)
            assert j_hl.state == "waiting"
            assert j_hl.result["error"]["code"] == "outbound_isolation_blocked"
            assert "魔尊封印在古井" not in j_hl.result["error"]["detail"]
    finally:
        await _cleanup_scopes(factory, created_scopes)


async def test_slice1b_r2_2_legacy_long_preceding_chapter_tail_window_verified_and_tamper_drift_blocked(store):
    """R2 Blocker 2: Real pre-upgrade legacy job with auto-included >8000-char preceding chapter (`text[-8000:]`) + explicit >16000-char source (`text[:16000]`) verifies cleanly; tampered text, missing revision, and drift all fail closed."""
    factory, ids = store
    created_scopes: list[str] = []
    async with factory() as db:
        owner_username = (await db.get(User, ids[0])).username

    long_ch1_prefix = "第一章远古开篇前缀_PREFIX_A_" * 400  # >7200 chars
    long_ch1_tail = ("第一章中段铺垫_" * 600) + "第一章尾窗真实可见标记_TAIL_MARKER_Z。"
    long_ch1_text = long_ch1_prefix + long_ch1_tail
    assert len(long_ch1_text) > 10000
    assert long_ch1_text[:8000] != long_ch1_text[-8000:]

    long_char_prefix = "人物设定前缀标记_CHAR_PREFIX_1_" + ("人物履历详述。" * 2600)  # >18200 chars
    long_char_tail = "人物设定末尾超16K标记_CHAR_TAIL_9。"
    long_char_text = long_char_prefix + long_char_tail
    assert len(long_char_text) > 17000

    try:
        async with factory() as db, db.begin():
            svc = Service(db, await db.get(User, ids[0]))
            sid = (await svc.create_scope(ScopeInput(name="切片1b-R2-2旧版前章尾窗兼容", kind="book")))["id"]
            created_scopes.append(sid)
            ch1, ch2, char1 = str(uuid4()), str(uuid4()), str(uuid4())
            await _commit_ops(
                svc,
                sid,
                [
                    {"op": "create", "entity_id": ch1, "kind": "chapter", "name": "第一章", "text": long_ch1_text, "data": {"position": 1, "status": "done"}},
                    {"op": "create", "entity_id": ch2, "kind": "chapter", "name": "第二章", "text": "第二章原稿。", "data": {"position": 2, "status": "draft"}},
                    {"op": "create", "entity_id": char1, "kind": "character", "name": "林渊", "text": long_char_text},
                ],
            )
            ch1_v1 = await svc.entity(sid, ch1)
            ch2_v1 = await svc.entity(sid, ch2)
            char1_v1 = await svc.entity(sid, char1)
            scope_v1 = (await db.get(Scope, sid)).version

            # (1) Real legacy format from baseline worker.py:325-381:
            # explicit `source_ids=[char1]` has `text[:16000]`; auto-included preceding `ch1` has `text[-8000:]` and NO `preceding` flag!
            legacy_valid = Job(
                scope_id=sid,
                actor_id=ids[0],
                kind="creation",
                state="queued",
                payload={
                    "objective": "真实旧版长前章尾窗可核实任务",
                    "scheme": "P1",
                    "kind": "chapter",
                    "name": "第二章",
                    "entity_id": ch2,
                    "source_ids": [char1],
                    "commons_refs": [],
                    "stages": ["write"],
                    "token_budget": 60000,
                    "max_revisions": 1,
                    "base_version": scope_v1,
                    "policy_hash": POLICY_HASH,
                    "expected": ch2_v1["version"],
                    "requires_secret": False,
                },
                progress={"stage": "prepare", "revisions": 0, "tokens": 0},
                result={
                    "packet": {
                        "current": "第二章原稿。",
                        "entity_ids": [char1, ch1],
                        "next_position": 2,
                        "sources": [
                            {"id": char1, "revision": char1_v1["revision"], "name": "林渊", "text": long_char_text[:16000]},
                            {"id": ch1, "revision": ch1_v1["revision"], "name": "第一章", "text": long_ch1_text[-8000:]},
                        ],
                    }
                },
            )
            # (2) Negative: preceding chapter text tampered (uses prefix instead of tail) -> MUST be legacy_unverified!
            legacy_tampered_tail = Job(
                scope_id=sid,
                actor_id=ids[0],
                kind="creation",
                state="waiting",
                payload=dict(legacy_valid.payload, objective="篡改前章尾窗 CNRY_TAMPER_OBJ"),
                progress={"stage": "prepare", "revisions": 0, "tokens": 0},
                result={
                    "candidates": [{"text": "CNRY_TAMPER_OBJ_CAND", "hash": "x"}],
                    "packet": {
                        "current": "第二章原稿。",
                        "entity_ids": [char1, ch1],
                        "next_position": 2,
                        "sources": [
                            {"id": char1, "revision": char1_v1["revision"], "name": "林渊", "text": long_char_text[:16000]},
                            {"id": ch1, "revision": ch1_v1["revision"], "name": "第一章", "text": long_ch1_text[:8000]},
                        ],
                    },
                },
            )
            # (3) Negative: preceding chapter missing `revision` -> MUST be legacy_unverified!
            legacy_missing_rev = Job(
                scope_id=sid,
                actor_id=ids[0],
                kind="creation",
                state="waiting",
                payload=dict(legacy_valid.payload, objective="缺修订号旧任务 CNRY_NOREV_OBJ"),
                progress={"stage": "prepare", "revisions": 0, "tokens": 0},
                result={
                    "candidates": [{"text": "CNRY_NOREV_OBJ_CAND", "hash": "x"}],
                    "packet": {
                        "current": "第二章原稿。",
                        "entity_ids": [char1, ch1],
                        "next_position": 2,
                        "sources": [
                            {"id": char1, "revision": char1_v1["revision"], "name": "林渊", "text": long_char_text[:16000]},
                            {"id": ch1, "name": "第一章", "text": long_ch1_text[-8000:]},
                        ],
                    },
                },
            )
            db.add_all([legacy_valid, legacy_tampered_tail, legacy_missing_rev])
            await db.flush()
            jid_valid = legacy_valid.id
            jid_tampered = legacy_tampered_tail.id
            jid_missing = legacy_missing_rev.id

        app = create_app(Settings(database_url="unused", public_origin="http://testserver"), factory)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            login = (
                await client.post(
                    "/api/v1/auth/login",
                    headers={"x-ncc-client": "console"},
                    json={"username": owner_username, "password": factory.credentials[ids[0]]},
                )
            ).raise_for_status().json()
            headers = {"x-csrf-token": login["csrf"]}

            # (1) Positive: real legacy long-chapter tail job is NOT misclassified as legacy_unverified, and runs cleanly!
            g_valid = (await client.get(f"/api/v1/scopes/{sid}/jobs/{jid_valid}")).raise_for_status().json()
            assert g_valid.get("legacy_unverified") is not True
            assert g_valid["payload"]["objective"] == "真实旧版长前章尾窗可核实任务"

            cap_ok: list[dict] = []
            settings_ok, prov_ok = _make_capturing_chat_provider(cap_ok)
            assert await Worker(factory, settings_ok, prov_ok).run_job(jid_valid) is True
            assert len(cap_ok) == 1
            assert "第一章尾窗真实可见标记_TAIL_MARKER_Z。" in cap_ok[0]["raw_bytes"]
            assert "人物设定前缀标记_CHAR_PREFIX_1_" in cap_ok[0]["raw_bytes"]

            # (2) & (3) Negative: tampered tail & missing revision are legacy_unverified, 409 on retry/resume/adopt, 0 model calls!
            for bad_jid, bad_marker in [(jid_tampered, "CNRY_TAMPER_OBJ"), (jid_missing, "CNRY_NOREV_OBJ")]:
                g_bad = (await client.get(f"/api/v1/scopes/{sid}/jobs/{bad_jid}")).raise_for_status().json()
                assert g_bad["legacy_unverified"] is True
                assert bad_marker not in json.dumps(g_bad, ensure_ascii=False)
                for url_p, body_p in [
                    (f"/api/v1/scopes/{sid}/jobs/{bad_jid}/retry", None),
                    (f"/api/v1/scopes/{sid}/jobs/{bad_jid}/intervene", {"action": "resume"}),
                    (f"/api/v1/scopes/{sid}/jobs/{bad_jid}/adopt", None),
                ]:
                    r_bad = await client.post(url_p, headers=headers, json=body_p)
                    assert r_bad.status_code == 409 and r_bad.json()["code"] == "legacy_unverifiable_inputs"
                async with factory() as db, db.begin():
                    r_row = await db.get(Job, bad_jid)
                    r_row.state = "queued"
                cap_zero: list[dict] = []
                s_z, p_z = _make_capturing_chat_provider(cap_zero)
                await Worker(factory, s_z, p_z).run_job(bad_jid)
                assert len(cap_zero) == 0

            # (4) Negative: drift after ch1 is updated -> legacy job with verified historical revisions now returns 409 version_conflict & 0 model calls!
            async with factory() as db, db.begin():
                svc = Service(db, await db.get(User, ids[0]))
                live_ch1 = await svc.entity(sid, ch1)
                await _commit_ops(
                    svc,
                    sid,
                    [{"op": "update", "entity_id": ch1, "expected": live_ch1["version"], "text": long_ch1_text + "后续改动。"}],
                    title="修改第一章引发历史基线漂移",
                )
                row_v = await db.get(Job, jid_valid)
                row_v.result = {k: v for k, v in row_v.result.items() if k != "frozen_inputs"}
                row_v.state = "waiting"
            r_drift = await client.post(f"/api/v1/scopes/{sid}/jobs/{jid_valid}/retry", headers=headers)
            assert r_drift.status_code == 409 and r_drift.json()["code"] == "version_conflict"
    finally:
        await _cleanup_scopes(factory, created_scopes)


async def test_slice1b_r3_resumed_legacy_job_invalidates_stale_evaluation_and_blocks_secret_reflux_http_and_cli(
    store, tmp_path: Path, monkeypatch
):
    """R3 Blocker: Resuming a verifiable legacy job (pinned historical revisions + tail window) at `revise` or `judge_revision`
    invalidates pre-isolation evaluation reports so heading-less secret quotes/suggestions NEVER leave over HTTP or CLI,
    while freshly generated public directives flow into `revise` and legacy tail-window compatibility stays intact."""
    factory, ids = store
    created_scopes: list[str] = []
    async with factory() as db:
        owner_username = (await db.get(User, ids[0])).username

    visible_tail = "第一章尾窗公开线索：渡口残灯未灭，青石阶上留有半枚铜钱。"
    secret_clause_1 = "暗桩真身其实是边城主簿周衡"
    secret_clause_2 = "第三夜子时将在北门劫囚"
    shared_daily_phrase = "明天一早就出发。"
    ch1_text = (
        ("第一章长文铺垫前情。" * 1100)
        + visible_tail
        + f"\n\n## 作者秘密\n{secret_clause_1}，{secret_clause_2}。\n{shared_daily_phrase}"
    )
    assert len(ch1_text) > 10000
    assert visible_tail in ch1_text[-8000:] and secret_clause_1 in ch1_text[-8000:]
    draft_v1 = f"灯下的选择。第二章初稿：沈砚独自走过长巷，雨声渐密。他对渡工说：「{shared_daily_phrase}」"

    # Build a real pre-upgrade evaluation produced by the baseline scorer against the unstripped legacy tail window
    # (NO `isolation_capability_hash`, heading-less secret quote grounded in ch1_text[-8000:]):
    legacy_raw_judge = report("P1", 3.5)
    legacy_raw_judge["observations"] = [
        {
            "severity": "minor",
            "quote": secret_clause_1,
            "reason": f"{secret_clause_1}的线索未在第二章铺陈",
        }
    ]
    legacy_raw_judge["suggestions"] = [f"补充{secret_clause_1}且{secret_clause_2}的伏笔呼应"]
    legacy_eval = evaluate("P1", draft_v1, legacy_raw_judge, [ch1_text[-8000:]])
    assert legacy_eval["verdict"] == "revise"
    assert "isolation_capability_hash" not in legacy_eval

    # Synthetic `codex` executable on PATH for real `_run_cli_oauth_subprocess` stdin capture
    capture_dir = tmp_path / "r3_cli_captures"
    capture_dir.mkdir()
    fake_codex = tmp_path / "codex"
    fake_codex.write_text(
        f"""#!{sys.executable}
import json, pathlib, sys
stdin_bytes = sys.stdin.buffer.read()
cap_dir = pathlib.Path({str(capture_dir)!r})
idx = len(list(cap_dir.glob("call_*.txt")))
(cap_dir / f"call_{{idx}}.txt").write_bytes(stdin_bytes)
out_path = None
for i, arg in enumerate(sys.argv):
    if arg == "--output-last-message" and i + 1 < len(sys.argv):
        out_path = pathlib.Path(sys.argv[i + 1])
text = stdin_bytes.decode("utf-8", errors="replace")
if "独立评价者" in text:
    prompt_obj = json.loads(text[text.index("\\n\\n") + 2:])
    rubric = prompt_obj.get("rubric") or []
    is_first_judge = idx == 0
    score_val = 3.5 if is_first_judge else 4.5
    payload = {{
        "dimensions": {{
            d["key"]: {{"score": score_val, "evidence": ["灯下的选择"], "reason": "可定位的公开依据"}}
            for d in rubric
        }},
        "hard": "pass",
        "coverage": "complete",
        "observations": [
            {{"severity": "minor", "quote": {visible_tail!r}, "reason": "紧承半枚铜钱线索强化开篇悬疑"}}
        ] if is_first_judge else [],
        "summary": "公开审评完成",
        "suggestions": ["紧承半枚铜钱线索推进第二章冲突"] if is_first_judge else [],
    }}
elif "修订编辑" in text:
    payload = {{"text": "灯下的选择。沈砚拾起青石阶上半枚铜钱，望向渡口未灭的残灯。「明天一早就出发。」", "data": {{}}, "claims": []}}
else:
    payload = {{"text": "灯下的选择。公开草稿。", "data": {{}}, "claims": []}}
out_json = json.dumps(payload, ensure_ascii=False)
if out_path is not None:
    out_path.write_text(out_json, encoding="utf-8")
print(out_json)
""",
        encoding="utf-8",
    )
    fake_codex.chmod(fake_codex.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ.get('PATH', '')}")

    cli_route_snapshot = {
        "source": "registry",
        "by_purpose": {
            p: {
                "configuration_id": f"cli-codex-{p}",
                "transport": "cli_oauth",
                "cli_provider": "codex",
                "model_key": "gpt-5.4",
                "base_url": "",
                "auth_ref": "",
                "name": "CLI Codex",
            }
            for p in ("plan", "write", "revise", "judge")
        },
        "second_judge_model": "",
    }

    try:
        async with factory() as db, db.begin():
            svc = Service(db, await db.get(User, ids[0]))
            sid = (await svc.create_scope(ScopeInput(name="切片1b-R3旧任务续跑修订防回流", kind="book")))["id"]
            created_scopes.append(sid)
            ch1, ch2 = str(uuid4()), str(uuid4())
            await _commit_ops(
                svc,
                sid,
                [
                    {"op": "create", "entity_id": ch1, "kind": "chapter", "name": "第一章", "text": ch1_text, "data": {"position": 1, "status": "done"}},
                    {"op": "create", "entity_id": ch2, "kind": "chapter", "name": "第二章", "text": "第二章初始草稿。", "data": {"position": 2, "status": "draft"}},
                ],
            )
            ch1_v1 = await svc.entity(sid, ch1)
            ch2_v1 = await svc.entity(sid, ch2)
            scope_v1 = (await db.get(Scope, sid)).version

            def _make_legacy_job(*, stage: str, objective: str, revised_prose: bool = False, route: dict | None = None):
                base_result = {
                    "packet": {
                        "current": "第二章初始草稿。",
                        "entity_ids": [ch1],
                        "next_position": 2,
                        "sources": [
                            {"id": ch1, "revision": ch1_v1["revision"], "name": "第一章", "text": ch1_text[-8000:]},
                        ],
                    },
                    "draft": {"text": draft_v1, "data": {}, "claims": []},
                    "candidates": [
                        {
                            "text": draft_v1,
                            "data": {},
                            "claims": [],
                            "evaluation": json.loads(json.dumps(legacy_eval, ensure_ascii=False)),
                            "hash": digest(draft_v1),
                            "scheme": "P1",
                            "revised_prose": revised_prose,
                        }
                    ],
                    "selected": 0,
                    "revision_before": "第二章初始草稿。",
                    "revision_prior_evaluation": json.loads(json.dumps(legacy_eval, ensure_ascii=False)),
                }
                if route is not None:
                    base_result["model_route"] = route
                return Job(
                    scope_id=sid,
                    actor_id=ids[0],
                    kind="creation",
                    state="queued",
                    payload={
                        "objective": objective,
                        "scheme": "P1",
                        "kind": "chapter",
                        "name": "第二章",
                        "entity_id": ch2,
                        "source_ids": [],
                        "commons_refs": [],
                        "stages": [],
                        "token_budget": 60000,
                        "max_revisions": 1,
                        "base_version": scope_v1,
                        "policy_hash": POLICY_HASH,
                        "expected": ch2_v1["version"],
                        "requires_secret": False,
                    },
                    progress={"stage": stage, "revisions": 1, "tokens": 100, "revised_prose": revised_prose},
                    result=base_result,
                )

            job_http = _make_legacy_job(stage="revise", objective="R3旧任务HTTP续跑修订")
            job_cli = _make_legacy_job(stage="revise", objective="R3旧任务CLI续跑修订", route=cli_route_snapshot)
            job_jr = _make_legacy_job(stage="judge_revision", objective="R3旧任务直入修订复审", revised_prose=True)
            # In real pipeline, a job enters `judge_revision` after revised draft passed primary `judge` while `revision_prior_evaluation` still holds the pre-revision legacy report:
            qualified_eval = evaluate("P1", draft_v1, report("P1", 4.5), [ch1_text[-8000:]])
            job_jr.result["candidates"][0]["evaluation"] = qualified_eval
            db.add_all([job_http, job_cli, job_jr])
            await db.flush()
            jid_http, jid_cli, jid_jr = job_http.id, job_cli.id, job_jr.id

        # 0) Legacy tail-window compatibility stays intact on GET /jobs/{id} (NOT misclassified as legacy_unverified)
        app = create_app(Settings(database_url="unused", public_origin="http://testserver"), factory)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            await client.post(
                "/api/v1/auth/login",
                headers={"x-ncc-client": "console"},
                json={"username": owner_username, "password": factory.credentials[ids[0]]},
            )
            g_http = (await client.get(f"/api/v1/scopes/{sid}/jobs/{jid_http}")).raise_for_status().json()
            assert g_http.get("legacy_unverified") is not True
            assert g_http["payload"]["objective"] == "R3旧任务HTTP续跑修订"

        # 1) Part A — HTTP boundary via real ChatProvider + httpx.MockTransport
        http_captured: list[dict] = []
        http_judge_calls = {"n": 0}

        def http_handler(request: httpx.Request) -> httpx.Response:
            raw_bytes = request.content.decode("utf-8")
            body = json.loads(raw_bytes)
            system_msg = body["messages"][0]["content"]
            user_msg = body["messages"][1]["content"]
            parsed = json.loads(user_msg)
            if "独立评价者" in system_msg:
                purpose = "judge_revision" if "prior_issues" in parsed else "judge"
                scheme = next(k for k, r in POLICY["profiles"].items() if r == parsed["rubric"])
                sc = 3.5 if (purpose == "judge" and http_judge_calls["n"] == 0) else 4.5
                if purpose == "judge":
                    http_judge_calls["n"] += 1
                rep = report(scheme, sc)
                if sc < 4.0:
                    rep["observations"] = [
                        {
                            "severity": "minor",
                            "quote": visible_tail,
                            "reason": "紧承半枚铜钱线索强化开篇悬疑",
                        }
                    ]
                    rep["suggestions"] = ["紧承半枚铜钱线索推进第二章冲突"]
                content = json.dumps(rep, ensure_ascii=False)
            elif "修订编辑" in system_msg:
                purpose = "revise"
                content = json.dumps(
                    {"text": f"灯下的选择。沈砚拾起青石阶上半枚铜钱，望向渡口未灭的残灯。「{shared_daily_phrase}」", "data": {}, "claims": []},
                    ensure_ascii=False,
                )
            else:
                purpose = "write"
                content = json.dumps({"text": "灯下的选择。公开草稿。", "data": {}, "claims": []}, ensure_ascii=False)
            http_captured.append({"purpose": purpose, "raw_bytes": raw_bytes, "parsed": parsed})
            return httpx.Response(200, json={"choices": [{"message": {"content": content}}], "usage": {"total_tokens": 120}})

        http_settings = Settings(
            database_url="unused",
            model_url="https://mock-gateway.local/v1",
            model_key="sk-test-only",
            writer_model="mock-writer",
            judge_model="mock-judge",
            model_timeout=10.0,
        )
        http_prov = ChatProvider(http_settings, transport=httpx.MockTransport(http_handler))
        assert await Worker(factory, http_settings, http_prov).run_job(jid_http) is True

        assert [r["purpose"] for r in http_captured] == ["judge", "revise", "judge", "judge_revision"]
        for req in http_captured:
            for forbidden_tok in (secret_clause_1, "边城主簿周衡", secret_clause_2, "作者秘密"):
                assert forbidden_tok not in req["raw_bytes"], f"HTTP {req['purpose']} leaked {forbidden_tok}"
            assert visible_tail in req["raw_bytes"], f"HTTP {req['purpose']} must keep visible preceding tail"

        http_revise = http_captured[1]["parsed"]
        assert "revision_notes" not in http_revise
        assert shared_daily_phrase in http_captured[0]["raw_bytes"]
        assert shared_daily_phrase in http_captured[1]["raw_bytes"]
        assert any(visible_tail in d.get("quote", "") for d in http_revise.get("revision_directives") or [])
        assert any("紧承半枚铜钱线索推进第二章冲突" in d.get("action", "") for d in http_revise.get("revision_directives") or [])

        http_jr = http_captured[3]["parsed"]
        assert isinstance(http_jr.get("prior_issues"), dict)
        assert http_jr["prior_issues"].get("isolation_capability_hash") == CAPABILITY_HASH
        assert visible_tail in json.dumps(http_jr["prior_issues"], ensure_ascii=False)
        assert secret_clause_1 not in json.dumps(http_jr["prior_issues"], ensure_ascii=False)

        async with factory() as db:
            row_http = await db.get(Job, jid_http)
            assert row_http.state == "qualified"
            assert row_http.result["candidates"][0].get("legacy_evaluation_refreshed") is True

        # 2) Part B — CLI OAuth subprocess boundary via real ChatProvider + `_run_cli_oauth_subprocess`
        cli_settings = Settings(database_url="unused", model_timeout=15.0)
        cli_prov = ChatProvider(cli_settings)
        assert await Worker(factory, cli_settings, cli_prov).run_job(jid_cli) is True

        cli_files = sorted(capture_dir.glob("call_*.txt"))
        assert len(cli_files) == 4, f"Expected judge->revise->judge->judge_revision CLI calls, got {len(cli_files)}"
        cli_texts = [f.read_text("utf-8") for f in cli_files]
        for idx, raw_cli in enumerate(cli_texts):
            for forbidden_tok in (secret_clause_1, "边城主簿周衡", secret_clause_2, "作者秘密"):
                assert forbidden_tok not in raw_cli, f"CLI call_{idx} leaked {forbidden_tok}"
            assert visible_tail in raw_cli, f"CLI call_{idx} must preserve visible preceding tail"
        assert "修订编辑" in cli_texts[1]
        assert "紧承半枚铜钱线索推进第二章冲突" in cli_texts[1]
        assert "prior_issues" in cli_texts[3] and CAPABILITY_HASH in cli_texts[3]

        # 3) Part C — Direct resume at `stage=judge_revision` drops unverified legacy `revision_prior_evaluation`
        jr_captured: list[dict] = []

        def jr_handler(request: httpx.Request) -> httpx.Response:
            raw_bytes = request.content.decode("utf-8")
            body = json.loads(raw_bytes)
            parsed = json.loads(body["messages"][1]["content"])
            jr_captured.append({"raw_bytes": raw_bytes, "parsed": parsed})
            scheme = next(k for k, r in POLICY["profiles"].items() if r == parsed["rubric"])
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": json.dumps(report(scheme, 4.5), ensure_ascii=False)}}], "usage": {"total_tokens": 90}},
            )

        jr_prov = ChatProvider(http_settings, transport=httpx.MockTransport(jr_handler))
        assert await Worker(factory, http_settings, jr_prov).run_job(jid_jr) is True
        assert len(jr_captured) == 1
        assert jr_captured[0]["parsed"]["prior_issues"] is None
        assert visible_tail in jr_captured[0]["raw_bytes"]
        for forbidden_tok in (secret_clause_1, "边城主簿周衡", secret_clause_2, "作者秘密"):
            assert forbidden_tok not in jr_captured[0]["raw_bytes"]
        async with factory() as db:
            row_jr = await db.get(Job, jid_jr)
            assert row_jr.state == "qualified"
            assert row_jr.result.get("revision_prior_evaluation") is None
    finally:
        await _cleanup_scopes(factory, created_scopes)
