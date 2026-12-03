"""Slice 1a real PostgreSQL (ncc-dev) integration & CLI working-copy tests.

Covers all 5 counterexample families from docs/designs/writing/ai-novel-assistant-upgrade.md:
1. Legacy synthesized created_ch=1 / status=悬置 + Studio unplanted (no synthetic created_ch=1)
2. Real written Ch 1 planted vs planning-only registration
3. Missing actual payoff / legacy synthesized resolved_ch=10 + explicit verify/resolve
4. Missing/retired chapter anchor + conflicting fields
5. Multi-volume /studio/reorder dynamic recomputation + permission isolation (author/writer/reader & non-secret member) + 2-round idempotency
"""

from __future__ import annotations

import base64
import json
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import delete, update

from ncc_data.api.app import create_app
from ncc_data.application.service import Service
from ncc_data.domain.contracts import ChangeInput, MemberInput, ScopeInput
from ncc_data.persistence.models import Job, Membership, User, uid
from ncc_data.runtime.settings import Settings
from ncc_shared.errors import DomainError
from ncc_shared.serialization import digest
from ncc_shared.workspace import scan_files

REPO_ROOT = Path(__file__).resolve().parents[3]
NCC_STATE = str(REPO_ROOT / "scripts" / "cli" / "ncc_state.py")

CARD_TMPL = """# ch-{seq:04d} 场景卡

## 场景 1
- 视角：林渊
- 目标：查明边城暗记来源
- 两难：掀桌暴露底牌或隐忍丢掉人证
- 情感：压抑警觉
- 盲区：不知道暗记背后另有买家
- 阻碍：掌柜遮掩旧账
- 翻转：逼出关键物证
- 画面：冷灶铁灰味与残火微光
- 风险：引来城卫封锁客栈
- 默认写法：直接质问掌柜拿到答案
- 变化：锁定下一步行动
- 必保：{must}
"""


async def _cleanup_scopes(factory, scope_ids: list[str]) -> None:
    if not scope_ids:
        return
    async with factory() as db, db.begin():
        await db.execute(
            update(Job)
            .where(Job.scope_id.in_(scope_ids), Job.state.in_(["queued", "running", "paused", "waiting"]))
            .values(state="cancelled", cancel_requested=True, lease_token=None, lease_until=None)
        )
        await db.execute(delete(Membership).where(Membership.scope_id.in_(scope_ids)))


async def _commit_ops(svc: Service, sid: str, operations: list[dict], title: str = "Slice1a变更") -> dict:
    info = await svc.scope_info(sid)
    change = await svc.create_change(
        sid, ChangeInput(title=title, base_version=info["version"], operations=operations)
    )
    return await svc.adopt(sid, change["id"], f"s1a-{change['id']}")


def _run_cli(*args):
    return subprocess.run(
        [sys.executable, NCC_STATE, *map(str, args)],
        capture_output=True,
        text=True,
    )


def _write_snapshot_to_dir(book_dir: Path, snapshot: dict) -> dict[str, bytes]:
    file_map = {f["path"]: base64.b64decode(f["base64"]) for f in snapshot["files"]}
    for rel, raw in file_map.items():
        dest = book_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(raw)
    return file_map


async def test_slice1a_foreshadow_legacy_evidence_permissions_and_cli_pack_isolation(store):
    """End-to-end DB + HTTP + CLI test for legacy synthesized values, real ch1 vs planned, unverified resolve, conflict, and permissions."""
    factory, ids = store
    suffix = secrets.token_urlsafe(6)
    created_scopes: list[str] = []

    async with factory() as db:
        author_username = (await db.get(User, ids[0])).username
        reader_username = (await db.get(User, ids[1])).username

    try:
        ch_ids = {seq: uid() for seq in range(1, 11)}
        ch1_id = ch_ids[1]
        ch10_id = ch_ids[10]

        with tempfile.TemporaryDirectory(prefix="ncc-s1a-legacy-") as tmp:
            book_dir = Path(tmp) / "历史反例书"
            r = _run_cli("init", book_dir, "--title", f"历史反例书-{suffix}", "--genre", "仙侠", "--mode", "混合")
            assert r.returncode == 0, r.stdout + r.stderr

            # Ch 1 and Ch 3..10 have written prose; Ch 2 is planned/unwritten
            (book_dir / "04-正文").mkdir(parents=True, exist_ok=True)
            for seq in range(1, 11):
                r_add = _run_cli("chapter", "add", book_dir, seq, "--file", f"04-正文/第{seq:04d}章.md")
                assert r_add.returncode == 0, r_add.stdout + r_add.stderr
                text = "" if seq == 2 else (f"第{seq}章铁炉冷火映雪阶，少年拾起残印。" * 210)
                (book_dir / f"04-正文/第{seq:04d}章.md").write_text(text, "utf-8")

            # Bind studio_ids onto book.json so chapters keep deterministic IDs on initial import
            book_json = json.loads((book_dir / "book.json").read_text("utf-8"))
            for ch in book_json["chapters"]:
                ch["studio_id"] = ch_ids[ch["seq"]]
                ch["status"] = "planned" if ch["seq"] == 2 else "done"
            (book_dir / "book.json").write_text(json.dumps(book_json, ensure_ascii=False, indent=2) + "\n", "utf-8")

            # Seed legacy 06-台账/承诺台账.json with all counterexamples
            legacy_promises = {
                "items": [
                    {
                        "id": "FS-0001",
                        "type": "伏笔",
                        "line": "暗线",
                        "content": "旧合成1章悬置",
                        "surface_cover": "旧合成明面铜环",
                        "true_meaning": "CNRY_LEGACY_SUSPENDED_TRUTH",
                        "strength": 5,
                        "created_ch": 1,
                        "status": "悬置",
                        "progress": [],
                        "resolved_ch": None,
                    },
                    {
                        "id": "FS-0002",
                        "type": "伏笔",
                        "line": "暗线",
                        "content": "真实第1章已埋",
                        "surface_cover": "真实第1章焦痕铁片",
                        "true_meaning": "CNRY_REAL_CH1_TRUTH",
                        "strength": 5,
                        "created_ch": 1,
                        "planted_chapter_id": ch1_id,
                        "window": [1, 8],
                        "status": "开放",
                        "progress": [],
                        "resolved_ch": None,
                    },
                    {
                        "id": "FS-0003",
                        "type": "伏笔",
                        "line": "暗线",
                        "content": "仅计划登记第1章",
                        "surface_cover": "计划登记未写明面",
                        "true_meaning": "CNRY_PLAN_ONLY_TRUTH",
                        "strength": 4,
                        "created_ch": 1,
                        "window": [1, 6],
                        "status": "开放",
                        "progress": [],
                        "resolved_ch": None,
                    },
                    {
                        "id": "FS-0004",
                        "type": "伏笔",
                        "line": "暗线",
                        "content": "旧桥接合成回收第10章",
                        "surface_cover": "合成回收冰裂玉",
                        "true_meaning": "CNRY_UNVERIFIED_RESOLVE_TRUTH",
                        "strength": 5,
                        "created_ch": 1,
                        "window": [1, 10],
                        "status": "已兑现",
                        "progress": [],
                        "resolved_ch": 10,
                    },
                    {
                        "id": "FS-0005",
                        "type": "伏笔",
                        "line": "暗线",
                        "content": "矛盾字段冲突条目",
                        "surface_cover": "冲突暗记",
                        "true_meaning": "CNRY_CONFLICT_TRUTH",
                        "strength": 4,
                        "created_ch": 1,
                        "status": "悬置",
                        "progress": [],
                        "resolved_ch": 5,
                        "dropped_ch": 6,
                    },
                ]
            }
            (book_dir / "06-台账/承诺台账.json").write_text(
                json.dumps(legacy_promises, ensure_ascii=False, indent=2) + "\n", "utf-8"
            )

            local_files = scan_files(book_dir)
            commit_files = [
                {"path": p, "base64": base64.b64encode(raw).decode(), "sha256": digest(raw)}
                for p, raw in sorted(local_files.items(), key=lambda x: (x[0] != "book.json", x[0]))
            ]
            async with factory() as db, db.begin():
                svc = Service(db, await db.get(User, ids[0]))
                sid = (await svc.create_scope(ScopeInput(name=f"Slice1a历史-{suffix}", kind="book")))["id"]
                created_scopes.append(sid)
                # Grant read-only (no secret, no export) to ids[1]
                await svc.set_member(sid, MemberInput(user_id=ids[1], actions=["read"]))
                res = await svc.workspace_commit(
                    sid,
                    {
                        "format": "ncc.workspace/1",
                        "base_version": 0,
                        "files": commit_files,
                        "request_id": f"s1a-import-{suffix}",
                        "title": "导入历史反例书",
                    },
                )
                assert res["coverage"]["typed_foreshadows"] == 5

                # Add a Studio-native active/推进中 foreshadow without planted_chapter + a Studio-native dropped + Studio-native unverified resolved
                fs_studio_active_id = uid()
                fs_studio_dropped_id = uid()
                fs_studio_res_no_ev_id = uid()
                await _commit_ops(
                    svc,
                    sid,
                    [
                        {
                            "op": "create",
                            "entity_id": fs_studio_active_id,
                            "kind": "伏笔",
                            "name": "工作台明确推进暗线",
                            "text": "明确推进明面",
                            "data": {"status": "active", "line_type": "暗线", "expected_chapter": 12},
                        },
                        {
                            "op": "create",
                            "entity_id": fs_studio_dropped_id,
                            "kind": "伏笔",
                            "name": "工作台明确作废暗线",
                            "text": "作废明面",
                            "data": {"status": "dropped", "line_type": "暗线", "expected_chapter": 9},
                        },
                        {
                            "op": "create",
                            "entity_id": fs_studio_res_no_ev_id,
                            "kind": "伏笔",
                            "name": "工作台缺实证回收",
                            "text": "缺实证回收明面",
                            "data": {
                                "status": "已兑现",
                                "line_type": "暗线",
                                "expected_chapter": 10,
                                "secret_note": "CNRY_STUDIO_RES_NO_EV_TRUTH",
                            },
                        },
                    ],
                    title="新增工作台原生伏笔状态",
                )

                # Permission isolation: non-secret member is rejected from workspace_snapshot / workspace_commit (403)
                non_secret_svc = Service(db, await db.get(User, ids[1]))
                with pytest.raises(DomainError) as exc_snap:
                    await non_secret_svc.workspace_snapshot(sid)
                assert exc_snap.value.status == 403
                with pytest.raises(DomainError) as exc_commit:
                    await non_secret_svc.workspace_commit(
                        sid,
                        {
                            "format": "ncc.workspace/1",
                            "base_version": 2,
                            "files": [],
                            "request_id": f"forbid-{suffix}",
                        },
                    )
                assert exc_commit.value.status == 403

            # Verify Studio HTTP projections across author, writer, reader, and non-secret member
            app = create_app(Settings(database_url="unused", public_origin="http://testserver"), factory)
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            ) as author_client, httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            ) as member_client:
                a_login = await author_client.post(
                    "/api/v1/auth/login",
                    headers={"x-ncc-client": "console"},
                    json={"username": author_username, "password": factory.credentials[ids[0]]},
                )
                a_headers = {"x-csrf-token": a_login.json()["csrf"]}
                await member_client.post(
                    "/api/v1/auth/login",
                    headers={"x-ncc-client": "console"},
                    json={"username": reader_username, "password": factory.credentials[ids[1]]},
                )

                ov_author = (await author_client.get(f"/api/v1/scopes/{sid}/studio/overview")).raise_for_status().json()
                fs_by_name = {f["name"]: f for f in ov_author["foreshadows"]}
                fs1 = next(f for n, f in fs_by_name.items() if n.startswith("FS-0001"))
                fs2 = next(f for n, f in fs_by_name.items() if n.startswith("FS-0002"))
                fs3 = next(f for n, f in fs_by_name.items() if n.startswith("FS-0003"))
                fs4 = next(f for n, f in fs_by_name.items() if n.startswith("FS-0004"))
                fs5 = next(f for n, f in fs_by_name.items() if n.startswith("FS-0005"))

                assert fs1["status"] == "待核" and fs1["plan_state"] == "unknown" and fs1["planted"] is False
                assert fs2["status"] == "已埋设" and fs2["plan_state"] == "planted" and fs2["planted"] is True
                assert fs3["status"] == "待埋设" and fs3["plan_state"] == "planned" and fs3["planted"] is False
                assert fs4["plan_state"] == "unknown" and fs4["resolve_unverified"] is True and fs4["planted"] is False
                assert fs5["status"] == "待核" and fs5["plan_state"] == "unknown" and fs5["planted"] is False
                assert ov_author["diagnostics"]["unverified_foreshadow_count"] >= 3

                # Both writer AND reader overviews at ch 10 MUST only expose fs2 (real ch1 planted), hiding unknown/planned/unverified!
                for role in ("writer", "reader"):
                    ov_r = (
                        await author_client.get(f"/api/v1/scopes/{sid}/studio/overview?role={role}&chapter_id={ch10_id}")
                    ).raise_for_status().json()
                    visible_ids = {f["id"] for f in ov_r["foreshadows"]}
                    assert fs2["id"] in visible_ids
                    for hidden_id in (fs1["id"], fs3["id"], fs4["id"], fs5["id"], fs_studio_res_no_ev_id):
                        assert hidden_id not in visible_ids, f"{role} should not see {hidden_id}"
                    raw_blob = json.dumps(ov_r, ensure_ascii=False)
                    for canary in (
                        "CNRY_LEGACY_SUSPENDED_TRUTH",
                        "CNRY_REAL_CH1_TRUTH",
                        "CNRY_PLAN_ONLY_TRUTH",
                        "CNRY_UNVERIFIED_RESOLVE_TRUTH",
                        "CNRY_CONFLICT_TRUTH",
                        "CNRY_STUDIO_RES_NO_EV_TRUTH",
                    ):
                        assert canary not in raw_blob

                    # Direct /entities/search & /entities/{id} also enforce the exact same fail-closed isolation
                    search_r = (
                        await author_client.post(
                            f"/api/v1/scopes/{sid}/entities/search",
                            headers=a_headers,
                            json={"role": role, "chapter_id": ch10_id, "kind": "伏笔"},
                        )
                    ).raise_for_status().json()
                    search_ids = {it["id"] for it in search_r["items"]}
                    assert fs2["id"] in search_ids
                    assert fs1["id"] not in search_ids and fs3["id"] not in search_ids and fs4["id"] not in search_ids
                    assert (
                        await author_client.get(f"/api/v1/scopes/{sid}/entities/{fs1['id']}?role={role}&chapter_id={ch10_id}")
                    ).status_code == 404

                # Non-secret member sees zero secret_note even on author-role overview
                ov_member = (await member_client.get(f"/api/v1/scopes/{sid}/studio/overview")).raise_for_status().json()
                assert "CNRY_" not in json.dumps(ov_member, ensure_ascii=False)

            # Pull workspace_snapshot back to CLI directory & verify CLI consumers (pack, reader-now, promise gates)
            async with factory() as db, db.begin():
                svc = Service(db, await db.get(User, ids[0]))
                snap1 = await svc.workspace_snapshot(sid)
            _write_snapshot_to_dir(book_dir, snap1)

            pulled_items = {
                it["id"]: it
                for it in json.loads((book_dir / "06-台账/承诺台账.json").read_text("utf-8"))["items"]
            }
            # Studio active/推进中 mapped to CLI 推进中 (NOT 悬置!) and did NOT synthesize created_ch=1
            p_active = next(it for it in pulled_items.values() if it.get("studio_id") == fs_studio_active_id)
            assert p_active["status"] == "推进中"
            assert p_active["created_ch"] is None
            # Studio dropped mapped to CLI 作废 with resolved_ch=None
            p_dropped = next(it for it in pulled_items.values() if it.get("studio_id") == fs_studio_dropped_id)
            assert p_dropped["status"] == "作废"
            assert p_dropped["resolved_ch"] is None
            # Studio resolved without payoff evidence -> resolved_ch=None, resolve_unverified=True
            p_res_no_ev = next(it for it in pulled_items.values() if it.get("studio_id") == fs_studio_res_no_ev_id)
            assert p_res_no_ev["resolved_ch"] is None
            assert p_res_no_ev["resolve_unverified"] is True
            # Legacy FS-0004 synthesized resolved_ch=10 -> resolved_ch=None, raw_resolved_ch=10, resolve_unverified=True
            assert pulled_items["FS-0004"]["resolved_ch"] is None
            assert pulled_items["FS-0004"]["raw_resolved_ch"] == 10
            assert pulled_items["FS-0004"]["resolve_unverified"] is True
            # Legacy FS-0001 -> unknown, raw preserved
            assert pulled_items["FS-0001"]["plan_state"] == "unknown"
            assert pulled_items["FS-0001"]["raw_created_ch"] == 1
            # Real Ch 1 FS-0002 -> planted; Planning-only FS-0003 -> planned
            assert pulled_items["FS-0002"]["plan_state"] == "planted"
            assert pulled_items["FS-0003"]["plan_state"] == "planned"

            # CLI reader-now at ch 2: shows FS-0002 (real ch1 planted), hides FS-0001 (unknown) & FS-0003 (planned) from waiting
            rn2 = _run_cli("reader-now", book_dir, 2)
            assert rn2.returncode == 0, rn2.stdout + rn2.stderr
            waiting_section = rn2.stdout.split("**在等什么")[1].split("**情绪在哪")[0]
            assert "FS-0002" in waiting_section
            assert "FS-0001" not in waiting_section
            assert "FS-0003" not in waiting_section
            assert "FS-0004" not in waiting_section

            # CLI pack at ch 2: injects FS-0002 surface_cover ONLY, isolates ALL truths, hides FS-0001/FS-0003 surface_cover
            (book_dir / "02-大纲/场景卡").mkdir(parents=True, exist_ok=True)
            (book_dir / "02-大纲/场景卡/ch-0002.md").write_text(
                CARD_TMPL.format(seq=2, must="提及 FS-0001 FS-0002 FS-0003"), "utf-8"
            )
            assert _run_cli("scene", "review", book_dir, 2, "--result", "pass", "--by", "author").returncode == 0
            r_pack2 = _run_cli("pack", book_dir, 2)
            assert r_pack2.returncode == 0, r_pack2.stdout + r_pack2.stderr
            pack2_txt = (book_dir / ".ncc/写手包/ch-0002.md").read_text("utf-8")
            assert "真实第1章焦痕铁片" in pack2_txt
            assert "旧合成明面铜环" not in pack2_txt
            assert "计划登记未写明面" not in pack2_txt
            assert "CNRY_" not in pack2_txt

            # CLI pack at ch 10 MUST reject leaking CNRY_UNVERIFIED_RESOLVE_TRUTH (FS-0004 is resolve_unverified!)
            (book_dir / "02-大纲/场景卡/ch-0010.md").write_text(
                CARD_TMPL.format(seq=10, must="试图写入 CNRY_UNVERIFIED_RESOLVE_TRUTH"), "utf-8"
            )
            assert _run_cli("scene", "review", book_dir, 10, "--result", "pass", "--by", "author").returncode == 0
            r_pack10_bad = _run_cli("pack", book_dir, 10)
            assert r_pack10_bad.returncode != 0
            assert "未核实或未埋设伏笔真相" in (r_pack10_bad.stdout + r_pack10_bad.stderr)

            # CLI touch blocked on unknown (FS-0001) and blocked without --plant-ch on planned (FS-0003)
            assert _run_cli("promise", "touch", book_dir, "FS-0001", "--ch", "2").returncode != 0
            assert _run_cli("promise", "touch", book_dir, "FS-0003", "--ch", "2").returncode != 0

            # 2-round idempotency on mixed state set (commit unchanged snap1 -> unchanged=True, then snap2 -> unchanged=True)
            async with factory() as db, db.begin():
                svc = Service(db, await db.get(User, ids[0]))
                noop1 = await svc.workspace_commit(
                    sid,
                    {
                        "format": "ncc.workspace/1",
                        "base_version": snap1["version"],
                        "files": snap1["files"],
                        "request_id": f"s1a-idem-1-{suffix}",
                    },
                )
                assert noop1.get("unchanged") is True
                assert noop1["version"] == snap1["version"]
                snap2 = await svc.workspace_snapshot(sid)
                noop2 = await svc.workspace_commit(
                    sid,
                    {
                        "format": "ncc.workspace/1",
                        "base_version": snap2["version"],
                        "files": snap2["files"],
                        "request_id": f"s1a-idem-2-{suffix}",
                    },
                )
                assert noop2.get("unchanged") is True
                assert noop2["version"] == snap2["version"]
    finally:
        await _cleanup_scopes(factory, created_scopes)


async def test_slice1a_multivolume_reorder_and_missing_chapter_anchor(store):
    """Two-volume 6-chapter reorder (ch4 -> ch1 -> ch6) + retired chapter anchor -> unknown fail-closed + round-trip safe."""
    factory, ids = store
    suffix = secrets.token_urlsafe(6)
    created_scopes: list[str] = []

    async with factory() as db:
        author_username = (await db.get(User, ids[0])).username

    v1, v2 = uid(), uid()
    chs = [uid() for _ in range(6)]
    fs_anchor_id = uid()

    try:
        async with factory() as db, db.begin():
            svc = Service(db, await db.get(User, ids[0]))
            sid = (await svc.create_scope(ScopeInput(name=f"Slice1a重排-{suffix}", kind="book")))["id"]
            created_scopes.append(sid)
            ops = [
                {"op": "create", "entity_id": v1, "kind": "volume", "name": "第一卷", "data": {"position": 0}},
                {"op": "create", "entity_id": v2, "kind": "volume", "name": "第二卷", "data": {"position": 1}},
            ]
            for i in range(6):
                ops.append(
                    {
                        "op": "create",
                        "entity_id": chs[i],
                        "kind": "chapter",
                        "name": f"第{i + 1}章",
                        "text": f"正文内容第{i + 1}章。" * 10,
                        "data": {"position": i % 3, "parent_id": v1 if i < 3 else v2, "status": "done"},
                    }
                )
            # Foreshadow anchored to Vol 2 Ch 1 (chs[3], initially book_order=4)
            ops.append(
                {
                    "op": "create",
                    "entity_id": fs_anchor_id,
                    "kind": "伏笔",
                    "name": "卷二首章暗线",
                    "text": "卷二首章明面异象",
                    "data": {
                        "status": "已埋设",
                        "plan_state": "planted",
                        "line_type": "暗线",
                        "planted_chapter": 4,
                        "planted_chapter_id": chs[3],
                        "expected_chapter": 6,
                        "secret_note": "CNRY_REORDER_TRUTH",
                    },
                }
            )
            await _commit_ops(svc, sid, ops, title="两卷六章初始化")

        app = create_app(Settings(database_url="unused", public_origin="http://testserver"), factory)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            login = await client.post(
                "/api/v1/auth/login",
                headers={"x-ncc-client": "console"},
                json={"username": author_username, "password": factory.credentials[ids[0]]},
            )
            headers = {"x-csrf-token": login.json()["csrf"]}

            # 1) Initial: chs[3] is book_order=4 -> hidden at chs[1] (order 2)
            ov_r2_before = (
                await client.get(f"/api/v1/scopes/{sid}/studio/overview?role=reader&chapter_id={chs[1]}")
            ).raise_for_status().json()
            assert all(f["id"] != fs_anchor_id for f in ov_r2_before["foreshadows"])

            # 2) Reorder Volume 2 before Volume 1 -> chs[3] becomes book_order=1, chs[4] is book_order=2
            ver = (await client.get(f"/api/v1/scopes/{sid}")).raise_for_status().json()["version"]
            re1 = await client.post(
                f"/api/v1/scopes/{sid}/studio/reorder",
                headers={**headers, "idempotency-key": f"re1-{suffix}"},
                json={
                    "base_version": ver,
                    "items": [
                        {"entity_id": v2, "position": 0},
                        {"entity_id": v1, "position": 1},
                    ],
                },
            )
            assert re1.status_code == 200, re1.text

            ov_author_re1 = (await client.get(f"/api/v1/scopes/{sid}/studio/overview")).raise_for_status().json()
            fs_re1 = next(f for f in ov_author_re1["foreshadows"] if f["id"] == fs_anchor_id)
            assert fs_re1["planted_chapter"] == 1

            # At ch 2 (chs[4]): now visible to reader & writer (without secret_note); before ch 1 (at snapshot CLI reader-now 1): not yet before ch 1!
            for role in ("reader", "writer"):
                ov_vis = (
                    await client.get(f"/api/v1/scopes/{sid}/studio/overview?role={role}&chapter_id={chs[4]}")
                ).raise_for_status().json()
                assert any(f["id"] == fs_anchor_id for f in ov_vis["foreshadows"])
                assert "CNRY_REORDER_TRUTH" not in json.dumps(ov_vis, ensure_ascii=False)

            with tempfile.TemporaryDirectory(prefix="ncc-s1a-reorder-") as tmp:
                book_dir = Path(tmp) / "重排书"
                async with factory() as db, db.begin():
                    svc = Service(db, await db.get(User, ids[0]))
                    snap_re1 = await svc.workspace_snapshot(sid)
                _write_snapshot_to_dir(book_dir, snap_re1)
                p_re1 = json.loads((book_dir / "06-台账/承诺台账.json").read_text("utf-8"))["items"][0]
                assert p_re1["created_ch"] == 1
                rn2 = _run_cli("reader-now", book_dir, 2)
                assert rn2.returncode == 0 and p_re1["id"] in rn2.stdout
                rn1 = _run_cli("reader-now", book_dir, 1)
                assert rn1.returncode == 0 and p_re1["id"] not in rn1.stdout

            # 3) Move chs[3] back to book_order=6 (Vol 1 first, chs[3] at end of Vol 2)
            ver2 = (await client.get(f"/api/v1/scopes/{sid}")).raise_for_status().json()["version"]
            re2 = await client.post(
                f"/api/v1/scopes/{sid}/studio/reorder",
                headers={**headers, "idempotency-key": f"re2-{suffix}"},
                json={
                    "base_version": ver2,
                    "items": [
                        {"entity_id": v1, "position": 0},
                        {"entity_id": v2, "position": 1},
                        {"entity_id": chs[4], "position": 0, "include_parent": True, "parent_id": v2},
                        {"entity_id": chs[5], "position": 1, "include_parent": True, "parent_id": v2},
                        {"entity_id": chs[3], "position": 2, "include_parent": True, "parent_id": v2},
                    ],
                },
            )
            assert re2.status_code == 200, re2.text
            for role in ("reader", "writer"):
                ov_hidden = (
                    await client.get(f"/api/v1/scopes/{sid}/studio/overview?role={role}&chapter_id={chs[2]}")
                ).raise_for_status().json()
                assert all(f["id"] != fs_anchor_id for f in ov_hidden["foreshadows"])

            # 4) Retire chs[3] -> chapter_anchor_missing=True, plan_state="unknown", hidden from reader/writer, NEVER falls back to created_ch=1!
            ch3_ent = (await client.get(f"/api/v1/scopes/{sid}/entities/{chs[3]}")).raise_for_status().json()
            async with factory() as db, db.begin():
                svc = Service(db, await db.get(User, ids[0]))
                await _commit_ops(
                    svc,
                    sid,
                    [{"op": "retire", "entity_id": chs[3], "expected": ch3_ent["version"]}],
                    title="停用被锚定章节",
                )

            ov_missing = (await client.get(f"/api/v1/scopes/{sid}/studio/overview")).raise_for_status().json()
            fs_miss = next(f for f in ov_missing["foreshadows"] if f["id"] == fs_anchor_id)
            assert fs_miss["chapter_anchor_missing"] is True
            assert fs_miss["plan_state"] == "unknown"
            assert fs_miss["alert_state"] == "unknown"
            assert fs_miss["planted"] is False
            assert fs_miss["planted_chapter"] is None

            for role in ("reader", "writer"):
                ov_r_miss = (
                    await client.get(f"/api/v1/scopes/{sid}/studio/overview?role={role}&chapter_id={chs[5]}")
                ).raise_for_status().json()
                assert all(f["id"] != fs_anchor_id for f in ov_r_miss["foreshadows"])

            # Snapshot & commit round-trip survives missing anchor cleanly without falling back to created_ch=1 or crashing ref validation
            async with factory() as db, db.begin():
                svc = Service(db, await db.get(User, ids[0]))
                snap_miss = await svc.workspace_snapshot(sid)
                p_miss_raw = next(f for f in snap_miss["files"] if f["path"] == "06-台账/承诺台账.json")
                p_miss = json.loads(base64.b64decode(p_miss_raw["base64"]).decode("utf-8"))["items"][0]
                assert p_miss["chapter_anchor_missing"] is True
                assert p_miss["plan_state"] == "unknown"
                assert p_miss["created_ch"] is None
                assert p_miss["planted_chapter_id"] == chs[3]
                # Even editing the promise file and committing back succeeds cleanly (no reference error)
                p_miss_doc = json.loads(base64.b64decode(p_miss_raw["base64"]).decode("utf-8"))
                p_miss_doc["items"][0]["content"] = "卷二首章暗线（待重绑）"
                edited_bytes = (json.dumps(p_miss_doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
                await svc.workspace_commit(
                    sid,
                    {
                        "format": "ncc.workspace/1",
                        "base_version": snap_miss["version"],
                        "files": [
                            {
                                "path": "06-台账/承诺台账.json",
                                "base64": base64.b64encode(edited_bytes).decode(),
                                "sha256": digest(edited_bytes),
                            }
                        ],
                        "request_id": f"s1a-miss-commit-{suffix}",
                    },
                )
                snap_miss2 = await svc.workspace_snapshot(sid)
                noop_miss = await svc.workspace_commit(
                    sid,
                    {
                        "format": "ncc.workspace/1",
                        "base_version": snap_miss2["version"],
                        "files": snap_miss2["files"],
                        "request_id": f"s1a-miss-idem-{suffix}",
                    },
                )
                assert noop_miss.get("unchanged") is True
    finally:
        await _cleanup_scopes(factory, created_scopes)


async def test_slice1a_real_cli_database_bridge_consumption(store):
    """Real HTTP + ncc-dev + database_bridge.py working-copy path for Slice 1a foreshadow contract."""
    import os
    import socket
    import threading
    import time

    import uvicorn

    from ncc_shared.configuration import initialize

    factory, ids = store
    suffix = secrets.token_urlsafe(6)
    created_scopes: list[str] = []

    async with factory() as db:
        author_username = (await db.get(User, ids[0])).username

    # Pick an ephemeral localhost port for in-process FastAPI server backed by ncc-dev
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    origin = f"http://127.0.0.1:{port}"

    app = create_app(Settings(database_url="unused", public_origin=origin, profile="test"), factory)
    config_uv = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config_uv)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    try:
        for _ in range(50):
            if server.started:
                break
            time.sleep(0.05)
        assert server.started, "local test server failed to start"

        with httpx.Client(base_url=origin, timeout=60) as client:
            login = (
                client.post(
                    "/api/v1/auth/login",
                    headers={"x-ncc-client": "console"},
                    json={"username": author_username, "password": factory.credentials[ids[0]]},
                )
                .raise_for_status()
                .json()
            )
            headers = {"x-csrf-token": login["csrf"]}
            sid = (
                client.post("/api/v1/scopes", headers=headers, json={"name": f"Slice1a桥接-{suffix}"})
                .raise_for_status()
                .json()["id"]
            )
            created_scopes.append(sid)
            token = (
                client.post(
                    f"/api/v1/scopes/{sid}/tokens",
                    headers=headers,
                    json={"actions": ["read", "edit", "adopt", "export", "secret"], "hours": 1},
                )
                .raise_for_status()
                .json()["token"]
            )

            with tempfile.TemporaryDirectory(prefix="ncc-s1a-bridge-") as tmp:
                cfg_path = Path(tmp) / ".env"
                initialize(
                    cfg_path,
                    values={
                        "NCC_API_URL": origin,
                        "NCC_API_TOKEN": token,
                        "NCC_API_PROFILE": "test",
                        "NCC_TEST_PUBLIC_ORIGIN": origin,
                    },
                )
                env = {**os.environ, "NCC_CONFIG_FILE": str(cfg_path)}
                orig = Path(tmp) / "orig"
                work = Path(tmp) / "work"

                def run_cmd(cmd, expect_ok=True):
                    proc = subprocess.run(cmd, cwd=REPO_ROOT, env=env, text=True, capture_output=True)
                    if expect_ok:
                        assert proc.returncode == 0, (cmd, proc.stdout, proc.stderr)
                    return proc

                cli = [sys.executable, NCC_STATE]
                data_cli = [sys.executable, "-m", "ncc_data.cli", "--config", str(cfg_path), "--test", "workspace"]

                # Initialize legacy book with Ch 1 prose + legacy synthesized 悬置 promise
                run_cmd([*cli, "init", str(orig), "--title", f"桥接书-{suffix}", "--genre", "仙侠", "--mode", "混合"])
                run_cmd([*cli, "chapter", "add", str(orig), "1", "--file", "04-正文/第0001章.md"])
                (orig / "04-正文/第0001章.md").write_text("寒夜石桥独行。" * 210, "utf-8")
                (orig / "06-台账/承诺台账.json").write_text(
                    json.dumps(
                        {
                            "items": [
                                {
                                    "id": "FS-0001",
                                    "type": "伏笔",
                                    "line": "暗线",
                                    "content": "桥接旧悬置",
                                    "surface_cover": "桥接明面铁扣",
                                    "true_meaning": "CNRY_BRIDGE_TRUTH",
                                    "strength": 5,
                                    "created_ch": 1,
                                    "status": "悬置",
                                    "progress": [],
                                    "resolved_ch": None,
                                }
                            ]
                        },
                        ensure_ascii=False,
                        indent=2,
                    )
                    + "\n",
                    "utf-8",
                )

                # Import & bind working copy -> real .ncc-database.json activates database_bridge.py
                run_cmd([*data_cli, "import", str(orig), "--scope", sid])
                run_cmd([*data_cli, "bind", str(work), "--scope", sid])
                assert (work / ".ncc-database.json").is_file()

                # Through real bridge: promise touch on unknown FS-0001 is rejected!
                bad_touch = run_cmd([*cli, "promise", "touch", str(work), "FS-0001", "--ch", "1"], expect_ok=False)
                assert bad_touch.returncode != 0
                assert "promise verify" in (bad_touch.stdout + bad_touch.stderr)

                # Through real bridge: promise add --planned syncs to Studio as 待埋设 / plan_state=planned
                run_cmd(
                    [
                        *cli,
                        "promise",
                        "add",
                        str(work),
                        "--type",
                        "伏笔",
                        "--line",
                        "暗线",
                        "--content",
                        "桥接计划暗线",
                        "--ch",
                        "0",
                        "--planned",
                        "--window",
                        "4-9",
                        "--truth",
                        "CNRY_BRIDGE_PLANNED_TRUTH",
                    ]
                )
                # Through real bridge: promise verify FS-0001 promotes it to planted in Studio!
                run_cmd([*cli, "promise", "verify", str(work), "FS-0001", "--state", "planted", "--plant-ch", "1", "--note", "桥接核定"])

                ov = client.get(f"/api/v1/scopes/{sid}/studio/overview").raise_for_status().json()
                by_prefix = {f["name"].split(" ", 1)[0]: f for f in ov["foreshadows"]}
                assert by_prefix["FS-0001"]["status"] == "已埋设"
                assert by_prefix["FS-0001"]["plan_state"] == "planted"
                assert by_prefix["FS-0001"]["planted"] is True
                assert by_prefix["FS-0002"]["status"] == "待埋设"
                assert by_prefix["FS-0002"]["plan_state"] == "planned"
                assert by_prefix["FS-0002"]["planted"] is False

                # Writer/reader at ch 1 see FS-0001 (without secret_note), hide FS-0002!
                ch1_id = ov["chapters"][0]["id"]
                for role in ("writer", "reader"):
                    ov_r = client.get(f"/api/v1/scopes/{sid}/studio/overview?role={role}&chapter_id={ch1_id}").raise_for_status().json()
                    ids_r = {f["id"] for f in ov_r["foreshadows"]}
                    assert by_prefix["FS-0001"]["id"] in ids_r
                    assert by_prefix["FS-0002"]["id"] not in ids_r
                    assert "CNRY_BRIDGE_" not in json.dumps(ov_r, ensure_ascii=False)
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        await _cleanup_scopes(factory, created_scopes)


async def test_slice1a_anchored_edit_clear_and_missing_expected_anchor_verify(store):
    """Codex supplement regression: editing/clearing planted/expected chapters updates anchors & unblocks missing expected_chapter_id."""
    factory, ids = store
    suffix = secrets.token_urlsafe(6)
    created_scopes: list[str] = []

    async with factory() as db:
        author_username = (await db.get(User, ids[0])).username

    chs = [uid() for _ in range(6)]
    fs_valid_id = uid()
    fs_miss_exp_id = uid()
    retired_exp_id = uid()

    try:
        async with factory() as db, db.begin():
            svc = Service(db, await db.get(User, ids[0]))
            sid = (await svc.create_scope(ScopeInput(name=f"Slice1a锚点编辑-{suffix}", kind="book")))["id"]
            created_scopes.append(sid)
            ops = [
                {
                    "op": "create",
                    "entity_id": chs[i],
                    "kind": "chapter",
                    "name": f"第{i + 1}章",
                    "text": f"正文第{i + 1}章内容。" * 20,
                    "data": {"position": i + 1, "status": "done"},
                }
                for i in range(6)
            ]
            ops.append(
                {
                    "op": "create",
                    "entity_id": fs_valid_id,
                    "kind": "伏笔",
                    "name": "合法锚点伏笔",
                    "text": "明面线索",
                    "data": {
                        "status": "已埋设",
                        "plan_state": "planted",
                        "line_type": "暗线",
                        "planted_chapter": 1,
                        "planted_chapter_id": chs[0],
                        "expected_chapter": 4,
                        "expected_chapter_id": chs[3],
                        "secret_note": "CNRY_ANCHOR_EDIT_TRUTH",
                    },
                }
            )
            ops.append(
                {
                    "op": "create",
                    "entity_id": fs_miss_exp_id,
                    "kind": "伏笔",
                    "name": "遗失预计回收锚点伏笔",
                    "text": "预计回收锚点遗失",
                    "data": {
                        "status": "已埋设",
                        "plan_state": "planted",
                        "line_type": "暗线",
                        "planted_chapter": 1,
                        "planted_chapter_id": chs[0],
                        "expected_chapter": 4,
                        "expected_chapter_id": retired_exp_id,
                    },
                }
            )
            await _commit_ops(svc, sid, ops, title="初始化锚点编辑测试")

        app = create_app(Settings(database_url="unused", public_origin="http://testserver"), factory)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            login = await client.post(
                "/api/v1/auth/login",
                headers={"x-ncc-client": "console"},
                json={"username": author_username, "password": factory.credentials[ids[0]]},
            )
            headers = {"x-csrf-token": login.json()["csrf"]}

            # 0) Verify fs_miss_exp_id starts stuck in unknown because expected_chapter_id is missing
            ov0 = (await client.get(f"/api/v1/scopes/{sid}/studio/overview")).raise_for_status().json()
            f_valid0 = next(f for f in ov0["foreshadows"] if f["id"] == fs_valid_id)
            f_miss0 = next(f for f in ov0["foreshadows"] if f["id"] == fs_miss_exp_id)
            assert f_valid0["planted_chapter"] == 1 and f_valid0["expected_chapter"] == 4
            assert f_miss0["chapter_anchor_missing"] is True and f_miss0["alert_state"] == "unknown"

            # 1) Author edits valid-anchor foreshadow (matching ForeshadowBoard payload): planted 1->3, expected 4->6
            ver = (await client.get(f"/api/v1/scopes/{sid}")).raise_for_status().json()["version"]
            c1 = (
                await client.post(
                    f"/api/v1/scopes/{sid}/changes",
                    headers=headers,
                    json={
                        "title": "编辑已锚定伏笔章号",
                        "base_version": ver,
                        "operations": [
                            {
                                "op": "update",
                                "entity_id": fs_valid_id,
                                "expected": f_valid0["version"],
                                "data": {
                                    "status": "已埋设",
                                    "plan_state": "planted",
                                    "line_type": "暗线",
                                    "planted_chapter": 3,
                                    "planted_chapter_id": chs[2],
                                    "expected_chapter": 6,
                                    "expected_chapter_id": chs[5],
                                },
                            },
                            # 2) Author verifies missing expected_chapter_id item -> rebinds expected_chapter_id to chs[5]
                            {
                                "op": "update",
                                "entity_id": fs_miss_exp_id,
                                "expected": f_miss0["version"],
                                "data": {
                                    "status": "已埋设",
                                    "plan_state": "planted",
                                    "line_type": "暗线",
                                    "planted_chapter": 1,
                                    "planted_chapter_id": chs[0],
                                    "expected_chapter": 6,
                                    "expected_chapter_id": chs[5],
                                },
                                "unset": ["chapter_anchor_missing", "resolve_unverified"],
                            },
                        ],
                    },
                )
            ).raise_for_status().json()
            (
                await client.post(
                    f"/api/v1/scopes/{sid}/changes/{c1['id']}/adopt",
                    headers={**headers, "idempotency-key": f"edit-anchor-{suffix}"},
                    json={},
                )
            ).raise_for_status()

            ov1 = (await client.get(f"/api/v1/scopes/{sid}/studio/overview")).raise_for_status().json()
            f_valid1 = next(f for f in ov1["foreshadows"] if f["id"] == fs_valid_id)
            f_miss1 = next(f for f in ov1["foreshadows"] if f["id"] == fs_miss_exp_id)
            # New numbers MUST win (never overwritten by old ch1/ch4 IDs!)
            assert f_valid1["planted_chapter"] == 3 and f_valid1["planted_chapter_id"] == chs[2]
            assert f_valid1["expected_chapter"] == 6 and f_valid1["expected_chapter_id"] == chs[5]
            # Missing expected_chapter_id item is cleanly unblocked from 待核!
            assert f_miss1["chapter_anchor_missing"] is False
            assert f_miss1["plan_state"] == "planted"
            assert f_miss1["alert_state"] != "unknown"
            assert f_miss1["expected_chapter"] == 6 and f_miss1["expected_chapter_id"] == chs[5]

            # Working copy snapshot matches new values (3 & 6)
            async with factory() as db, db.begin():
                svc = Service(db, await db.get(User, ids[0]))
                snap1 = await svc.workspace_snapshot(sid)
            p1_raw = next(f for f in snap1["files"] if f["path"] == "06-台账/承诺台账.json")
            p1_items = {it["studio_id"]: it for it in json.loads(base64.b64decode(p1_raw["base64"]).decode("utf-8"))["items"]}
            assert p1_items[fs_valid_id]["created_ch"] == 3
            assert p1_items[fs_valid_id]["window"] == [3, 6]
            assert p1_items[fs_miss_exp_id]["plan_state"] == "planted"
            assert p1_items[fs_miss_exp_id]["window"] == [1, 6]
            assert "chapter_anchor_missing" not in p1_items[fs_miss_exp_id]

            # 3) Author clears planted_chapter & expected_chapter (unsetting both numeric & ID anchors) -> stays None!
            ver2 = (await client.get(f"/api/v1/scopes/{sid}")).raise_for_status().json()["version"]
            c2 = (
                await client.post(
                    f"/api/v1/scopes/{sid}/changes",
                    headers=headers,
                    json={
                        "title": "清空已锚定伏笔章号转为待埋",
                        "base_version": ver2,
                        "operations": [
                            {
                                "op": "update",
                                "entity_id": fs_valid_id,
                                "expected": f_valid1["version"],
                                "data": {"status": "待埋设", "plan_state": "planned", "line_type": "暗线"},
                                "unset": [
                                    "planted_chapter",
                                    "planted_chapter_id",
                                    "expected_chapter",
                                    "expected_chapter_id",
                                ],
                            }
                        ],
                    },
                )
            ).raise_for_status().json()
            (
                await client.post(
                    f"/api/v1/scopes/{sid}/changes/{c2['id']}/adopt",
                    headers={**headers, "idempotency-key": f"clear-anchor-{suffix}"},
                    json={},
                )
            ).raise_for_status()

            ov2 = (await client.get(f"/api/v1/scopes/{sid}/studio/overview")).raise_for_status().json()
            f_valid2 = next(f for f in ov2["foreshadows"] if f["id"] == fs_valid_id)
            assert f_valid2["planted_chapter"] is None and f_valid2["planted_chapter_id"] is None
            assert f_valid2["expected_chapter"] is None and f_valid2["expected_chapter_id"] is None
            assert f_valid2["plan_state"] == "planned" and f_valid2["alert_state"] == "planned"

            async with factory() as db, db.begin():
                svc = Service(db, await db.get(User, ids[0]))
                snap2 = await svc.workspace_snapshot(sid)
            p2_raw = next(f for f in snap2["files"] if f["path"] == "06-台账/承诺台账.json")
            p2_items = {it["studio_id"]: it for it in json.loads(base64.b64decode(p2_raw["base64"]).decode("utf-8"))["items"]}
            assert p2_items[fs_valid_id]["created_ch"] is None
            assert p2_items[fs_valid_id]["plan_state"] == "planned"
            assert "planted_chapter_id" not in p2_items[fs_valid_id]
            assert "expected_chapter_id" not in p2_items[fs_valid_id]
    finally:
        await _cleanup_scopes(factory, created_scopes)


async def test_slice1a_offpage_real_chapter_vs_planned_chapter_anchor_preservation(store):
    """Codex final blocker: off-page real chapter keeps chapter ID anchor across reorder; not-yet-existing planned chapter stays unanchored."""
    factory, ids = store
    created_scopes: list[str] = []
    suffix = secrets.token_urlsafe(6)
    async with factory() as db:
        author_username = (await db.get(User, ids[0])).username

    try:
        app = create_app(Settings(database_url="unused", public_origin="http://testserver"), factory)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            login = await client.post(
                "/api/v1/auth/login",
                headers={"x-ncc-client": "console"},
                json={"username": author_username, "password": factory.credentials[ids[0]]},
            )
            assert login.status_code == 200
            headers = {"x-csrf-token": login.json()["csrf"]}
            scope_res = (
                await client.post(
                    "/api/v1/scopes",
                    headers=headers,
                    json={"name": f"切片1a分页锚点-{suffix}", "kind": "book"},
                )
            ).raise_for_status().json()
            sid = scope_res["id"]
            base_ver = scope_res["version"]
            created_scopes.append(sid)

            v1 = uid()
            chs = [uid() for _ in range(6)]
            fs_edit_id = uid()
            fs_create_id = uid()
            ops = [
                {"op": "create", "entity_id": v1, "kind": "volume", "name": "第一卷", "data": {"position": 0, "status": "draft"}},
            ]
            for idx, cid in enumerate(chs, 1):
                ops.append(
                    {
                        "op": "create",
                        "entity_id": cid,
                        "kind": "chapter",
                        "name": f"第{idx}章",
                        "text": f"第{idx}章正文已写内容。" * 20,
                        "data": {"parent_id": v1, "position": idx - 1, "status": "done"},
                    }
                )
            ops.append(
                {
                    "op": "create",
                    "entity_id": fs_edit_id,
                    "kind": "伏笔",
                    "name": "待改至首页外真章",
                    "data": {
                        "line_type": "明线",
                        "status": "已埋设",
                        "planted_chapter": 1,
                        "planted_chapter_id": chs[0],
                        "expected_chapter": 2,
                        "expected_chapter_id": chs[1],
                    },
                }
            )
            c0 = (
                await client.post(
                    f"/api/v1/scopes/{sid}/changes",
                    headers=headers,
                    json={"title": "初始化6章", "base_version": base_ver, "operations": ops},
                )
            ).raise_for_status().json()
            ver = (
                await client.post(
                    f"/api/v1/scopes/{sid}/changes/{c0['id']}/adopt",
                    headers={**headers, "idempotency-key": f"seed-page-{suffix}"},
                    json={},
                )
            ).raise_for_status().json()["version"]

            # 1) Verify page 1 with limit=3 truncates chapters so at least 3 real written chapters are strictly OFF page 1
            ov_p1 = (
                await client.get(f"/api/v1/scopes/{sid}/studio/overview?limit=3")
            ).raise_for_status().json()
            assert ov_p1["pagination"]["truncated"] is True
            p1_orders = {c["book_order"]: c["id"] for c in ov_p1["chapters"]}
            offpage_orders = [o for o in range(1, 7) if o not in p1_orders]
            assert len(offpage_orders) >= 2
            off_edit_order, off_create_order = offpage_orders[-2], offpage_orders[-1]
            off_edit_cid, off_create_cid = chs[off_edit_order - 1], chs[off_create_order - 1]

            # Pagination walk locates off-page real chapters while distinguishing not-yet-existing planned chapter 20
            all_orders = dict(p1_orders)
            pag = ov_p1["pagination"]
            while pag.get("truncated") and pag.get("next_offset") is not None:
                ov_next = (
                    await client.get(
                        f"/api/v1/scopes/{sid}/studio/overview?offset={pag['next_offset']}&limit={pag['limit']}"
                    )
                ).raise_for_status().json()
                for c in ov_next["chapters"]:
                    all_orders[c["book_order"]] = c["id"]
                pag = ov_next["pagination"]
            assert all_orders.get(off_edit_order) == off_edit_cid
            assert all_orders.get(off_create_order) == off_create_cid
            assert all_orders.get(20) is None

            # 2) Edit anchored foreshadow to off-page real chapter (planted) + not-yet-existing planned chapter 20 (expected)
            #    AND create a new foreshadow targeting another off-page real chapter (planted) + planned chapter 25 (expected),
            #    WITHOUT passing chapter IDs (simulating a page-1 client that unset old IDs) -> server resolves from full book order!
            ent_edit = (
                await client.get(f"/api/v1/scopes/{sid}/entities/{fs_edit_id}")
            ).raise_for_status().json()
            c1 = (
                await client.post(
                    f"/api/v1/scopes/{sid}/changes",
                    headers=headers,
                    json={
                        "title": "编辑与新增指向首页外真章及计划章",
                        "base_version": ver,
                        "operations": [
                            {
                                "op": "update",
                                "entity_id": fs_edit_id,
                                "expected": ent_edit["version"],
                                "data": {
                                    "status": "已埋设",
                                    "plan_state": "planted",
                                    "planted_chapter": off_edit_order,
                                    "expected_chapter": 20,
                                },
                                "unset": ["planted_chapter_id", "expected_chapter_id"],
                            },
                            {
                                "op": "create",
                                "entity_id": fs_create_id,
                                "kind": "伏笔",
                                "name": "新增首页外真章埋设",
                                "data": {
                                    "line_type": "暗线",
                                    "status": "已埋设",
                                    "planted_chapter": off_create_order,
                                    "expected_chapter": 25,
                                },
                            },
                        ],
                    },
                )
            ).raise_for_status().json()
            ver = (
                await client.post(
                    f"/api/v1/scopes/{sid}/changes/{c1['id']}/adopt",
                    headers={**headers, "idempotency-key": f"offpage-save-{suffix}"},
                    json={},
                )
            ).raise_for_status().json()["version"]

            ov1 = (await client.get(f"/api/v1/scopes/{sid}/studio/overview")).raise_for_status().json()
            f_edit = next(f for f in ov1["foreshadows"] if f["id"] == fs_edit_id)
            f_create = next(f for f in ov1["foreshadows"] if f["id"] == fs_create_id)
            # Off-page real chapters MUST be anchored to their real chapter IDs
            assert f_edit["planted_chapter"] == off_edit_order and f_edit["planted_chapter_id"] == off_edit_cid
            assert f_create["planted_chapter"] == off_create_order and f_create["planted_chapter_id"] == off_create_cid
            # Not-yet-existing planned chapters 20 & 25 MUST stay unanchored (no fake ID, no chapter_anchor_missing)
            assert f_edit["expected_chapter"] == 20 and f_edit["expected_chapter_id"] is None
            assert f_create["expected_chapter"] == 25 and f_create["expected_chapter_id"] is None
            assert f_edit["chapter_anchor_missing"] is False
            assert f_create["chapter_anchor_missing"] is False

            # 3) Reorder chapters: move off_create_cid -> book_order 1, off_edit_cid -> book_order 2
            remaining = [cid for cid in chs if cid not in {off_create_cid, off_edit_cid}]
            new_order = [off_create_cid, off_edit_cid, *remaining]
            re_res = (
                await client.post(
                    f"/api/v1/scopes/{sid}/studio/reorder",
                    headers={**headers, "idempotency-key": f"reorder-offpage-{suffix}"},
                    json={
                        "base_version": ver,
                        "items": [
                            {"entity_id": cid, "position": pos, "parent_id": v1, "include_parent": True}
                            for pos, cid in enumerate(new_order)
                        ],
                    },
                )
            ).raise_for_status().json()
            assert re_res["version"] > ver

            # After reorder: off-page anchored chapters follow their real chapter IDs (to 2 and 1),
            # while not-yet-existing planned chapters stay 20 & 25 without drifting or going unknown!
            ov2 = (await client.get(f"/api/v1/scopes/{sid}/studio/overview")).raise_for_status().json()
            f_edit2 = next(f for f in ov2["foreshadows"] if f["id"] == fs_edit_id)
            f_create2 = next(f for f in ov2["foreshadows"] if f["id"] == fs_create_id)
            assert f_edit2["planted_chapter"] == 2 and f_edit2["planted_chapter_id"] == off_edit_cid
            assert f_create2["planted_chapter"] == 1 and f_create2["planted_chapter_id"] == off_create_cid
            assert f_edit2["expected_chapter"] == 20 and f_edit2["expected_chapter_id"] is None
            assert f_create2["expected_chapter"] == 25 and f_create2["expected_chapter_id"] is None
            assert f_edit2["alert_state"] != "unknown" and f_create2["alert_state"] != "unknown"
    finally:
        await _cleanup_scopes(factory, created_scopes)


async def test_slice1a_chinese_volume_multivolume_and_foreshadow_aliases_anchor_reorder(store):
    """Legacy compat: Chinese 卷/章节 multi-volume ordering and all active foreshadow kind aliases keep exact anchors across volume reorder."""
    factory, ids = store
    created_scopes: list[str] = []
    suffix = secrets.token_urlsafe(6)
    async with factory() as db:
        author_username = (await db.get(User, ids[0])).username

    try:
        app = create_app(Settings(database_url="unused", public_origin="http://testserver"), factory)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            login = await client.post(
                "/api/v1/auth/login",
                headers={"x-ncc-client": "console"},
                json={"username": author_username, "password": factory.credentials[ids[0]]},
            )
            assert login.status_code == 200
            headers = {"x-csrf-token": login.json()["csrf"]}
            scope_res = (
                await client.post(
                    "/api/v1/scopes",
                    headers=headers,
                    json={"name": f"切片1a中文卷多卷别名-{suffix}", "kind": "book"},
                )
            ).raise_for_status().json()
            sid = scope_res["id"]
            base_ver = scope_res["version"]
            created_scopes.append(sid)

            # Use Chinese kind="卷" and kind="章节" across 2 volumes with overlapping local positions (0, 1) in each volume.
            # If changes.py missed kind="卷", ordered_book_chapters would treat chapters as loose and scramble ch2/ch3!
            v1, v2 = uid(), uid()
            c1, c2, c3, c4 = uid(), uid(), uid(), uid()
            fs_by_kind = {k: uid() for k in ("foreshadow", "伏笔", "暗线", "悬念")}
            ops = [
                {"op": "create", "entity_id": v1, "kind": "卷", "name": "卷一·边城", "data": {"position": 0, "status": "draft"}},
                {"op": "create", "entity_id": v2, "kind": "卷", "name": "卷二·王都", "data": {"position": 1, "status": "draft"}},
                {"op": "create", "entity_id": c1, "kind": "章节", "name": "第一章", "text": "卷一首章正文。" * 20, "data": {"parent_id": v1, "position": 0, "status": "done"}},
                {"op": "create", "entity_id": c2, "kind": "章节", "name": "第二章", "text": "卷一二章正文。" * 20, "data": {"parent_id": v1, "position": 1, "status": "done"}},
                {"op": "create", "entity_id": c3, "kind": "章节", "name": "第三章", "text": "卷二首章正文。" * 20, "data": {"parent_id": v2, "position": 0, "status": "done"}},
                {"op": "create", "entity_id": c4, "kind": "章节", "name": "第四章", "text": "卷二二章正文。" * 20, "data": {"parent_id": v2, "position": 1, "status": "done"}},
            ]
            # Seed all 4 valid foreshadow aliases targeting v2 chapters (book_order 3 and 4) without explicit IDs
            for idx, (fkind, fid) in enumerate(fs_by_kind.items()):
                target_order = 3 if idx % 2 == 0 else 4
                ops.append(
                    {
                        "op": "create",
                        "entity_id": fid,
                        "kind": fkind,
                        "name": f"别名测试-{fkind}",
                        "data": {
                            "line_type": "暗线" if fkind in {"foreshadow", "伏笔", "暗线"} else "明线",
                            "status": "已埋设",
                            "planted_chapter": target_order,
                            "expected_chapter": 20,
                        },
                    }
                )
            c0 = (
                await client.post(
                    f"/api/v1/scopes/{sid}/changes",
                    headers=headers,
                    json={"title": "中文卷与四伏笔别名初始化", "base_version": base_ver, "operations": ops},
                )
            ).raise_for_status().json()
            ver = (
                await client.post(
                    f"/api/v1/scopes/{sid}/changes/{c0['id']}/adopt",
                    headers={**headers, "idempotency-key": f"cn-vol-seed-{suffix}"},
                    json={},
                )
            ).raise_for_status().json()["version"]

            # Verify all 4 aliases resolved exact v2 chapter IDs (c3 for order 3, c4 for order 4) and left planned ch 20 unanchored
            ov0 = (await client.get(f"/api/v1/scopes/{sid}/studio/overview")).raise_for_status().json()
            fs0 = {f["id"]: f for f in ov0["foreshadows"]}
            assert fs0[fs_by_kind["foreshadow"]]["planted_chapter"] == 3
            assert fs0[fs_by_kind["foreshadow"]]["planted_chapter_id"] == c3
            assert fs0[fs_by_kind["伏笔"]]["planted_chapter"] == 4
            assert fs0[fs_by_kind["伏笔"]]["planted_chapter_id"] == c4
            assert fs0[fs_by_kind["暗线"]]["planted_chapter"] == 3
            assert fs0[fs_by_kind["暗线"]]["planted_chapter_id"] == c3
            assert fs0[fs_by_kind["悬念"]]["planted_chapter"] == 4
            assert fs0[fs_by_kind["悬念"]]["planted_chapter_id"] == c4
            for fid in fs_by_kind.values():
                assert fs0[fid]["expected_chapter"] == 20
                assert fs0[fid]["expected_chapter_id"] is None

            # Update "悬念" alias from ch 4 -> ch 3 via update+unset to verify update path for non-"伏笔" aliases too
            ent_x = (
                await client.get(f"/api/v1/scopes/{sid}/entities/{fs_by_kind['悬念']}")
            ).raise_for_status().json()
            c1_upd = (
                await client.post(
                    f"/api/v1/scopes/{sid}/changes",
                    headers=headers,
                    json={
                        "title": "更新悬念至第三章",
                        "base_version": ver,
                        "operations": [
                            {
                                "op": "update",
                                "entity_id": fs_by_kind["悬念"],
                                "expected": ent_x["version"],
                                "data": {"planted_chapter": 3},
                                "unset": ["planted_chapter_id"],
                            }
                        ],
                    },
                )
            ).raise_for_status().json()
            ver = (
                await client.post(
                    f"/api/v1/scopes/{sid}/changes/{c1_upd['id']}/adopt",
                    headers={**headers, "idempotency-key": f"cn-vol-upd-{suffix}"},
                    json={},
                )
            ).raise_for_status().json()["version"]

            # Swap the two Chinese volumes: v2 -> position 0 (chapters c3=1, c4=2), v1 -> position 1 (chapters c1=3, c2=4)
            re_res = (
                await client.post(
                    f"/api/v1/scopes/{sid}/studio/reorder",
                    headers={**headers, "idempotency-key": f"cn-vol-reorder-{suffix}"},
                    json={
                        "base_version": ver,
                        "items": [
                            {"entity_id": v2, "position": 0},
                            {"entity_id": v1, "position": 1},
                        ],
                    },
                )
            ).raise_for_status().json()
            assert re_res["version"] > ver

            ov1 = (await client.get(f"/api/v1/scopes/{sid}/studio/overview")).raise_for_status().json()
            fs1 = {f["id"]: f for f in ov1["foreshadows"]}
            # All 4 aliases must follow their v2 chapters to book_order 1 (c3) and 2 (c4) cleanly!
            assert fs1[fs_by_kind["foreshadow"]]["planted_chapter"] == 1 and fs1[fs_by_kind["foreshadow"]]["planted_chapter_id"] == c3
            assert fs1[fs_by_kind["伏笔"]]["planted_chapter"] == 2 and fs1[fs_by_kind["伏笔"]]["planted_chapter_id"] == c4
            assert fs1[fs_by_kind["暗线"]]["planted_chapter"] == 1 and fs1[fs_by_kind["暗线"]]["planted_chapter_id"] == c3
            assert fs1[fs_by_kind["悬念"]]["planted_chapter"] == 1 and fs1[fs_by_kind["悬念"]]["planted_chapter_id"] == c3
            for fid in fs_by_kind.values():
                assert fs1[fid]["expected_chapter"] == 20 and fs1[fid]["expected_chapter_id"] is None
                assert fs1[fid]["chapter_anchor_missing"] is False
    finally:
        await _cleanup_scopes(factory, created_scopes)


async def test_slice1a_d5_rework_r2_1a_01_02_03_postgres_roundtrip(store):
    """Real ncc-dev PostgreSQL + CLI round-trip regression for R2-1a-01, R2-1a-02, and R2-1a-03."""
    factory, ids = store
    created_scopes: list[str] = []
    suffix = secrets.token_urlsafe(6)
    async with factory() as db:
        author_username = (await db.get(User, ids[0])).username

    try:
        async with factory() as db, db.begin():
            svc = Service(db, await db.get(User, ids[0]))
            scope = await svc.create_scope(ScopeInput(name=f"切片1a返工回归-{suffix}", kind="book"))
            sid = scope["id"]
            created_scopes.append(sid)

            chs = [str(uuid4()) for _ in range(10)]
            ops = [
                {
                    "op": "create",
                    "entity_id": chs[i],
                    "kind": "chapter",
                    "name": f"第{i + 1}章",
                    "text": f"第{i + 1}章已写正文内容。" * 25,
                    "data": {"position": i, "status": "done"},
                }
                for i in range(10)
            ]
            # R2-1a-01: Multi-stage payoff_chapters=[ch5, ch10] with ch10 later retired
            fs_r2_01 = str(uuid4())
            # R2-1a-02A: Retired planted_chapter_id + retired expected_chapter_id
            fs_r2_02a = str(uuid4())
            # R2-1a-02B: Healthy planted_chapter_id=ch4 + resolve_unverified=True -> verify --resolved-ch 9 --plant-ch 2
            fs_r2_02b = str(uuid4())
            retired_p, retired_e = str(uuid4()), str(uuid4())
            ops.extend(
                [
                    {
                        "op": "create",
                        "entity_id": fs_r2_01,
                        "kind": "伏笔",
                        "name": "两阶段兑现暗线",
                        "text": "明面铜钥",
                        "data": {
                            "line_type": "暗线",
                            "status": "已兑现",
                            "plan_state": "planted",
                            "planted_chapter": 1,
                            "planted_chapter_id": chs[0],
                            "payoff_chapters": [chs[4], chs[9]],
                            "secret_note": "CNRY_R2_01_FINAL_CH10_SECRET",
                        },
                    },
                    {
                        "op": "create",
                        "entity_id": fs_r2_02a,
                        "kind": "伏笔",
                        "name": "遗失埋设期望锚点暗线",
                        "text": "明面断玉",
                        "data": {
                            "line_type": "暗线",
                            "status": "待核",
                            "plan_state": "unknown",
                            "planted_chapter": 3,
                            "planted_chapter_id": retired_p,
                            "expected_chapter": 8,
                            "expected_chapter_id": retired_e,
                            "chapter_anchor_missing": True,
                            "resolve_unverified": True,
                            "secret_note": "CNRY_R2_02A_SECRET",
                        },
                    },
                    {
                        "op": "create",
                        "entity_id": fs_r2_02b,
                        "kind": "伏笔",
                        "name": "改写原锚点核定暗线",
                        "text": "明面残简",
                        "data": {
                            "line_type": "暗线",
                            "status": "已兑现",
                            "plan_state": "unknown",
                            "planted_chapter": 4,
                            "planted_chapter_id": chs[3],
                            "expected_chapter": 9,
                            "expected_chapter_id": chs[8],
                            "resolve_unverified": True,
                            "secret_note": "CNRY_R2_02B_SECRET",
                        },
                    },
                ]
            )
            await _commit_ops(svc, sid, ops, title="初始化十章与返工反例")

        app = create_app(Settings(database_url="unused", public_origin="http://testserver"), factory)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            (
                await client.post(
                    "/api/v1/auth/login",
                    headers={"x-ncc-client": "console"},
                    json={"username": author_username, "password": factory.credentials[ids[0]]},
                )
            ).raise_for_status()
            # --- R2-1a-01: Retire ch10 (chs[9]) -> must fail closed, NEVER fall back to ch5 ---
            ch10_ent = (await client.get(f"/api/v1/scopes/{sid}/entities/{chs[9]}")).raise_for_status().json()
            async with factory() as db, db.begin():
                svc = Service(db, await db.get(User, ids[0]))
                await _commit_ops(
                    svc,
                    sid,
                    [{"op": "retire", "entity_id": chs[9], "expected": ch10_ent["version"]}],
                    title="停用第10章终局兑现章",
                )

            ov_author = (await client.get(f"/api/v1/scopes/{sid}/studio/overview")).raise_for_status().json()
            fs01_ov = next(f for f in ov_author["foreshadows"] if f["id"] == fs_r2_01)
            assert fs01_ov["chapter_anchor_missing"] is True
            assert fs01_ov["plan_state"] == "unknown"
            assert fs01_ov["alert_state"] == "unknown"
            assert fs01_ov["resolved_chapter"] is None

            # Writer & reader at ch 5 and ch 9 must NOT see fs_r2_01 or leak CNRY_R2_01_FINAL_CH10_SECRET
            for role in ("writer", "reader"):
                for cutoff_cid in (chs[4], chs[8]):
                    ov_role = (
                        await client.get(f"/api/v1/scopes/{sid}/studio/overview?role={role}&chapter_id={cutoff_cid}")
                    ).raise_for_status().json()
                    assert all(f["id"] != fs_r2_01 for f in ov_role["foreshadows"])
                    assert "CNRY_R2_01_FINAL_CH10_SECRET" not in json.dumps(ov_role, ensure_ascii=False)

            # Snapshot -> CLI check + R2-1a-02 verify -> commit -> snapshot round-trip
            with tempfile.TemporaryDirectory(prefix="ncc-s1a-r2-") as tmp:
                book_dir = Path(tmp) / "返工验证书"
                async with factory() as db, db.begin():
                    svc = Service(db, await db.get(User, ids[0]))
                    snap0 = await svc.workspace_snapshot(sid)
                _write_snapshot_to_dir(book_dir, snap0)

                promises0 = json.loads((book_dir / "06-台账/承诺台账.json").read_text("utf-8"))["items"]
                by_studio = {it["studio_id"]: it for it in promises0}
                # R2-1a-01 in CLI snapshot: resolved_ch is None, plan_state unknown, ch 5 pack hides secret!
                assert by_studio[fs_r2_01]["resolved_ch"] is None
                assert by_studio[fs_r2_01]["resolve_unverified"] is True
                assert by_studio[fs_r2_01]["plan_state"] == "unknown"

                # R2-1a-02A & 02B + R2-1a-01 author verify recovery via CLI `promise verify --resolved-ch`
                pid_01 = by_studio[fs_r2_01]["id"]
                pid_02a = by_studio[fs_r2_02a]["id"]
                pid_02b = by_studio[fs_r2_02b]["id"]
                assert _run_cli("promise", "verify", book_dir, pid_02a, "--resolved-ch", "9", "--plant-ch", "1").returncode == 0
                assert _run_cli("promise", "verify", book_dir, pid_02b, "--resolved-ch", "9", "--plant-ch", "2").returncode == 0
                assert _run_cli("promise", "verify", book_dir, pid_01, "--resolved-ch", "9", "--plant-ch", "1").returncode == 0

                # Commit CLI directory back to Studio
                commit_files = [
                    {"path": p, "base64": base64.b64encode(raw).decode(), "sha256": digest(raw)}
                    for p, raw in sorted(scan_files(book_dir).items(), key=lambda x: (x[0] != "book.json", x[0]))
                ]
                async with factory() as db, db.begin():
                    svc = Service(db, await db.get(User, ids[0]))
                    res_commit = await svc.workspace_commit(
                        sid,
                        {
                            "format": "ncc.workspace/1",
                            "base_version": snap0["version"],
                            "files": commit_files,
                            "request_id": f"s1a-r2-verify-{suffix}",
                            "title": "CLI核定恢复往返提交",
                        },
                    )
                    assert res_commit["version"] > snap0["version"]

                ov_after = (await client.get(f"/api/v1/scopes/{sid}/studio/overview")).raise_for_status().json()
                fs_after = {f["id"]: f for f in ov_after["foreshadows"]}

                # R2-1a-02A cleanly exited 待核 with ch1 planted & ch9 resolved, stale anchors cleared
                assert fs_after[fs_r2_02a]["plan_state"] == "planted"
                assert fs_after[fs_r2_02a]["alert_state"] == "resolved"
                assert fs_after[fs_r2_02a]["planted_chapter"] == 1
                assert fs_after[fs_r2_02a]["planted_chapter_id"] == chs[0]
                assert fs_after[fs_r2_02a]["resolved_chapter"] == 9
                assert fs_after[fs_r2_02a]["resolved_chapter_id"] == chs[8]
                assert fs_after[fs_r2_02a]["expected_chapter_id"] is None
                assert not fs_after[fs_r2_02a]["chapter_anchor_missing"]
                assert not fs_after[fs_r2_02a]["resolve_unverified"]

                # R2-1a-02B updated planted_chapter from 4 -> 2 (NOT overwritten back to 4 by stale ch4_id!)
                assert fs_after[fs_r2_02b]["plan_state"] == "planted"
                assert fs_after[fs_r2_02b]["alert_state"] == "resolved"
                assert fs_after[fs_r2_02b]["planted_chapter"] == 2
                assert fs_after[fs_r2_02b]["planted_chapter_id"] == chs[1]
                assert fs_after[fs_r2_02b]["resolved_chapter"] == 9
                assert fs_after[fs_r2_02b]["resolved_chapter_id"] == chs[8]
                assert not fs_after[fs_r2_02b]["resolve_unverified"]

                # R2-1a-01 recovered cleanly after explicit author verify --resolved-ch 9
                assert fs_after[fs_r2_01]["plan_state"] == "planted"
                assert fs_after[fs_r2_01]["alert_state"] == "resolved"
                assert fs_after[fs_r2_01]["resolved_chapter"] == 9
                assert fs_after[fs_r2_01]["resolved_chapter_id"] == chs[8]
                assert not fs_after[fs_r2_01]["chapter_anchor_missing"]
                assert not fs_after[fs_r2_01]["resolve_unverified"]

                # Round-trip snapshot stays clean and preserves verified values
                async with factory() as db, db.begin():
                    svc = Service(db, await db.get(User, ids[0]))
                    snap1 = await svc.workspace_snapshot(sid)
                _write_snapshot_to_dir(book_dir, snap1)
                by_studio1 = {
                    it["studio_id"]: it
                    for it in json.loads((book_dir / "06-台账/承诺台账.json").read_text("utf-8"))["items"]
                }
                assert by_studio1[fs_r2_02a]["created_ch"] == 1 and by_studio1[fs_r2_02a]["resolved_ch"] == 9
                assert by_studio1[fs_r2_02b]["created_ch"] == 2 and by_studio1[fs_r2_02b]["resolved_ch"] == 9
                assert by_studio1[fs_r2_01]["resolved_ch"] == 9

        # --- R2-1a-03: Scope with planned chapters but ZERO written prose must NOT verify oplog resolution ---
        async with factory() as db, db.begin():
            svc = Service(db, await db.get(User, ids[0]))
            zero_scope = await svc.create_scope(ScopeInput(name=f"切片1a零正文书-{suffix}", kind="book"))
            zsid = zero_scope["id"]
            created_scopes.append(zsid)
            zchs = [str(uuid4()) for _ in range(5)]
            await _commit_ops(
                svc,
                zsid,
                [
                    {
                        "op": "create",
                        "entity_id": zchs[i],
                        "kind": "chapter",
                        "name": f"第{i + 1}章规划",
                        "text": "",
                        "data": {"position": i, "status": "planned"},
                    }
                    for i in range(5)
                ],
                title="五章全未写规划",
            )
            snap_z0 = await svc.workspace_snapshot(zsid)

        with tempfile.TemporaryDirectory(prefix="ncc-s1a-r2-zero-") as tmp_z:
            zdir = Path(tmp_z) / "零正文书"
            _write_snapshot_to_dir(zdir, snap_z0)
            (zdir / "06-台账/承诺台账.json").parent.mkdir(parents=True, exist_ok=True)
            (zdir / "06-台账/承诺台账.json").write_text(
                json.dumps(
                    {
                        "items": [
                            {
                                "id": "FS-0001",
                                "type": "伏笔",
                                "line": "暗线",
                                "content": "零正文书未写第5章回收",
                                "surface_cover": "白玉扣明面",
                                "true_meaning": "CNRY_R2_03_ZERO_PROSE_SECRET",
                                "created_ch": 1,
                                "window": [1, 5],
                                "status": "已兑现",
                                "progress": [],
                                "resolved_ch": 5,
                                "resolve_evidence": ["author_verified"],
                            }
                        ]
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            (zdir / ".ncc/操作日志.jsonl").parent.mkdir(parents=True, exist_ok=True)
            (zdir / ".ncc/操作日志.jsonl").write_text(
                json.dumps({"at": "2026-12-03T00:00:00Z", "actor": "author", "argv": ["promise", "resolve", "book", "FS-0001", "--ch", "5"]})
                + "\n",
                encoding="utf-8",
            )
            z_commit_files = [
                {"path": p, "base64": base64.b64encode(raw).decode(), "sha256": digest(raw)}
                for p, raw in sorted(scan_files(zdir).items(), key=lambda x: (x[0] != "book.json", x[0]))
            ]
            async with factory() as db, db.begin():
                svc = Service(db, await db.get(User, ids[0]))
                await svc.workspace_commit(
                    zsid,
                    {
                        "format": "ncc.workspace/1",
                        "base_version": snap_z0["version"],
                        "files": z_commit_files,
                        "request_id": f"s1a-r2-zero-{suffix}",
                        "title": "提交零正文书回收实证反例",
                    },
                )
                snap_z1 = await svc.workspace_snapshot(zsid)
            z_snap_files = _write_snapshot_to_dir(Path(tmp_z) / "零正文书回读", snap_z1)

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            (
                await client.post(
                    "/api/v1/auth/login",
                    headers={"x-ncc-client": "console"},
                    json={"username": author_username, "password": factory.credentials[ids[0]]},
                )
            ).raise_for_status()
            ov_z = (await client.get(f"/api/v1/scopes/{zsid}/studio/overview")).raise_for_status().json()
            assert len(ov_z["foreshadows"]) == 1
            fs_z = ov_z["foreshadows"][0]
            assert fs_z["plan_state"] == "unknown"
            assert fs_z["alert_state"] == "unknown"
            assert fs_z["resolve_unverified"] is True
            assert fs_z["resolved_chapter"] is None
            assert fs_z["resolved_chapter_id"] is None

        z_promises = json.loads(z_snap_files["06-台账/承诺台账.json"].decode("utf-8"))["items"]
        assert z_promises[0]["resolved_ch"] is None
        assert z_promises[0]["resolve_unverified"] is True
        assert z_promises[0]["plan_state"] == "unknown"
    finally:
        await _cleanup_scopes(factory, created_scopes)


async def test_slice1a_d5_rework_r3_1a_01_02_non_resolved_recovery_roundtrip(store):
    """Real ncc-dev PostgreSQL regression for R3-1a-01 (CLI verify --state planted/planned + observed_chapters) and R3-1a-02 (Studio modal recovery & standalone resolve_unverified)."""
    factory, ids = store
    created_scopes: list[str] = []
    suffix = secrets.token_urlsafe(6)
    async with factory() as db:
        author_username = (await db.get(User, ids[0])).username

    try:
        async with factory() as db, db.begin():
            svc = Service(db, await db.get(User, ids[0]))
            sid = (await svc.create_scope(ScopeInput(name=f"切片1a恢复闭环-{suffix}", kind="book")))["id"]
            created_scopes.append(sid)

            ch1, ch2, ch3, ch4_unwritten = str(uuid4()), str(uuid4()), str(uuid4()), str(uuid4())
            fs_cli_planted = str(uuid4())
            fs_cli_planned = str(uuid4())
            fs_studio_unverified = str(uuid4())
            fs_studio_retired_payoff = str(uuid4())
            await _commit_ops(
                svc,
                sid,
                [
                    {"op": "create", "entity_id": ch1, "kind": "chapter", "name": "第一章", "text": "第一章已写正文。" * 25, "data": {"position": 0, "status": "done"}},
                    {"op": "create", "entity_id": ch2, "kind": "chapter", "name": "第二章", "text": "第二章已写正文。" * 25, "data": {"position": 1, "status": "done"}},
                    {"op": "create", "entity_id": ch3, "kind": "chapter", "name": "第三章待停用", "text": "第三章已写正文。" * 25, "data": {"position": 2, "status": "done"}},
                    {"op": "create", "entity_id": ch4_unwritten, "kind": "chapter", "name": "第四章未写", "text": "", "data": {"position": 3, "status": "planned"}},
                    # (a) CLI verify --state planted target: multi-stage payoff_chapters + observed_chapters pointing to ch3 (to be retired)
                    {
                        "op": "create",
                        "entity_id": fs_cli_planted,
                        "kind": "伏笔",
                        "name": "CLI核定回已埋设暗线",
                        "text": "明面A",
                        "data": {
                            "line_type": "暗线",
                            "status": "已兑现",
                            "plan_state": "planted",
                            "planted_chapter": 1,
                            "planted_chapter_id": ch1,
                            "payoff_chapters": [ch1, ch3],
                            "observed_chapters": [ch3],
                            "secret_note": "CNRY_R3_CLI_PLANTED",
                        },
                    },
                    # (b) CLI verify --state planned target: actual_chapters + observed_chapters pointing to ch3 (to be retired)
                    {
                        "op": "create",
                        "entity_id": fs_cli_planned,
                        "kind": "伏笔",
                        "name": "CLI核定回待埋设暗线",
                        "text": "明面B",
                        "data": {
                            "line_type": "暗线",
                            "status": "已埋设",
                            "plan_state": "planted",
                            "actual_chapters": [ch3],
                            "observed_chapters": [ch3],
                            "secret_note": "CNRY_R3_CLI_PLANNED",
                        },
                    },
                    # (c) Standalone resolve_unverified=True with plan_state="planted" & unwritten resolved_chapter_id/payoff_chapters
                    {
                        "op": "create",
                        "entity_id": fs_studio_unverified,
                        "kind": "伏笔",
                        "name": "独立未核实回收暗线",
                        "text": "明面C",
                        "data": {
                            "line_type": "暗线",
                            "status": "已兑现",
                            "plan_state": "planted",
                            "planted_chapter": 1,
                            "planted_chapter_id": ch1,
                            "resolved_chapter_id": ch4_unwritten,
                            "payoff_chapters": [ch4_unwritten],
                            "resolve_unverified": True,
                            "secret_note": "CNRY_R3_STUDIO_UNVERIFIED",
                        },
                    },
                    # (d) Studio modal recovery target with retired payoff_chapters + observed_chapters
                    {
                        "op": "create",
                        "entity_id": fs_studio_retired_payoff,
                        "kind": "伏笔",
                        "name": "弹窗核定停用终章暗线",
                        "text": "明面D",
                        "data": {
                            "line_type": "暗线",
                            "status": "已兑现",
                            "plan_state": "planted",
                            "planted_chapter": 1,
                            "planted_chapter_id": ch1,
                            "payoff_chapters": [ch1, ch3],
                            "observed_chapters": [ch3],
                            "secret_note": "CNRY_R3_STUDIO_RETIRED",
                        },
                    },
                ],
                title="初始化R3恢复反例",
            )

        app = create_app(Settings(database_url="unused", public_origin="http://testserver"), factory)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            login = (
                await client.post(
                    "/api/v1/auth/login",
                    headers={"x-ncc-client": "console"},
                    json={"username": author_username, "password": factory.credentials[ids[0]]},
                )
            ).raise_for_status().json()
            headers = {"x-csrf-token": login["csrf"]}

            # Retire ch3 -> (a), (b), (d) become chapter_anchor_missing; (c) already has standalone resolve_unverified=True
            ch3_ent = (await client.get(f"/api/v1/scopes/{sid}/entities/{ch3}")).raise_for_status().json()
            async with factory() as db, db.begin():
                svc = Service(db, await db.get(User, ids[0]))
                await _commit_ops(svc, sid, [{"op": "retire", "entity_id": ch3, "expected": ch3_ent["version"]}], title="停用第三章")

            # Verify ALL FOUR are unknown in Studio overview (including standalone resolve_unverified (c)!)
            ov_pre = (await client.get(f"/api/v1/scopes/{sid}/studio/overview")).raise_for_status().json()
            pre_by_id = {f["id"]: f for f in ov_pre["foreshadows"]}
            for fid in (fs_cli_planted, fs_cli_planned, fs_studio_unverified, fs_studio_retired_payoff):
                assert pre_by_id[fid]["alert_state"] == "unknown", (fid, pre_by_id[fid])

            # --- Part 1 (R3-1a-01): CLI verify --state planted / planned + touch -> workspace_commit ---
            with tempfile.TemporaryDirectory(prefix="ncc-s1a-r3-") as tmp:
                bdir = Path(tmp) / "恢复闭环书"
                async with factory() as db, db.begin():
                    svc = Service(db, await db.get(User, ids[0]))
                    snap0 = await svc.workspace_snapshot(sid)
                _write_snapshot_to_dir(bdir, snap0)
                by_sid0 = {
                    it["studio_id"]: it
                    for it in json.loads((bdir / "06-台账/承诺台账.json").read_text("utf-8"))["items"]
                }
                pid_a = by_sid0[fs_cli_planted]["id"]
                pid_b = by_sid0[fs_cli_planned]["id"]

                assert _run_cli("promise", "verify", bdir, pid_a, "--state", "planted", "--plant-ch", "1").returncode == 0
                assert _run_cli("promise", "touch", bdir, pid_a, "--ch", "2", "--note", "核定后推进").returncode == 0
                assert _run_cli("promise", "verify", bdir, pid_b, "--state", "planned").returncode == 0

                commit_files = [
                    {"path": p, "base64": base64.b64encode(raw).decode(), "sha256": digest(raw)}
                    for p, raw in sorted(scan_files(bdir).items(), key=lambda x: (x[0] != "book.json", x[0]))
                ]
                async with factory() as db, db.begin():
                    svc = Service(db, await db.get(User, ids[0]))
                    res_c = await svc.workspace_commit(
                        sid,
                        {
                            "format": "ncc.workspace/1",
                            "base_version": snap0["version"],
                            "files": commit_files,
                            "request_id": f"s1a-r3-cli-{suffix}",
                            "title": "CLI核定回未兑现提交",
                        },
                    )
                    assert res_c["version"] > snap0["version"]

            # --- Part 2 (R3-1a-02): Studio modal recovery payload on (c) & (d) -> ZERO 409 & ZERO conflict on snapshot ---
            scope_ver = (await client.get(f"/api/v1/scopes/{sid}")).raise_for_status().json()["version"]
            ent_c = (await client.get(f"/api/v1/scopes/{sid}/entities/{fs_studio_unverified}")).raise_for_status().json()
            ent_d = (await client.get(f"/api/v1/scopes/{sid}/entities/{fs_studio_retired_payoff}")).raise_for_status().json()
            chg = (
                await client.post(
                    f"/api/v1/scopes/{sid}/changes",
                    headers=headers,
                    json={
                        "title": "弹窗核定恢复",
                        "base_version": scope_ver,
                        "operations": [
                            {
                                "op": "update",
                                "entity_id": fs_studio_unverified,
                                "expected": ent_c["version"],
                                "data": {"status": "待埋设", "plan_state": "planned"},
                                "unset": [
                                    "chapter_anchor_missing",
                                    "resolve_unverified",
                                    "resolved_chapter_id",
                                    "payoff_chapters",
                                    "actual_chapters",
                                    "observed_chapters",
                                    "planted_chapter",
                                    "planted_chapter_id",
                                    "expected_chapter",
                                    "expected_chapter_id",
                                ],
                            },
                            {
                                "op": "update",
                                "entity_id": fs_studio_retired_payoff,
                                "expected": ent_d["version"],
                                "data": {
                                    "status": "已埋设",
                                    "plan_state": "planted",
                                    "planted_chapter": 1,
                                    "planted_chapter_id": ch1,
                                },
                                "unset": [
                                    "chapter_anchor_missing",
                                    "resolve_unverified",
                                    "resolved_chapter_id",
                                    "payoff_chapters",
                                    "actual_chapters",
                                    "observed_chapters",
                                    "expected_chapter",
                                    "expected_chapter_id",
                                ],
                            },
                        ],
                    },
                )
            ).raise_for_status().json()
            (
                await client.post(
                    f"/api/v1/scopes/{sid}/changes/{chg['id']}/adopt",
                    headers={**headers, "idempotency-key": f"s1a-r3-studio-{suffix}"},
                    json={},
                )
            ).raise_for_status()

            ov_post = (await client.get(f"/api/v1/scopes/{sid}/studio/overview")).raise_for_status().json()
            post_by_id = {f["id"]: f for f in ov_post["foreshadows"]}
            assert post_by_id[fs_cli_planted]["alert_state"] == "active" and not post_by_id[fs_cli_planted]["chapter_anchor_missing"]
            assert post_by_id[fs_cli_planned]["alert_state"] == "planned" and not post_by_id[fs_cli_planned]["chapter_anchor_missing"]
            assert post_by_id[fs_studio_unverified]["alert_state"] == "planned" and not post_by_id[fs_studio_unverified]["resolve_unverified"]
            assert post_by_id[fs_studio_retired_payoff]["alert_state"] == "active" and not post_by_id[fs_studio_retired_payoff]["chapter_anchor_missing"]

            # Snapshot back to CLI -> NONE of the 4 recovered items bounce back to unknown/conflict!
            async with factory() as db, db.begin():
                svc = Service(db, await db.get(User, ids[0]))
                snap_post = await svc.workspace_snapshot(sid)
            with tempfile.TemporaryDirectory(prefix="ncc-s1a-r3-snap-") as tmp2:
                files_post = _write_snapshot_to_dir(Path(tmp2) / "回读", snap_post)
                p_post = {
                    it["studio_id"]: it
                    for it in json.loads(files_post["06-台账/承诺台账.json"].decode("utf-8"))["items"]
                }
                assert p_post[fs_cli_planted]["plan_state"] == "planted" and p_post[fs_cli_planted]["status"] == "推进中"
                assert p_post[fs_cli_planned]["plan_state"] == "planned" and p_post[fs_cli_planned]["status"] == "开放"
                assert p_post[fs_studio_unverified]["plan_state"] == "planned" and p_post[fs_studio_unverified]["status"] == "开放"
                assert p_post[fs_studio_retired_payoff]["plan_state"] == "planted" and p_post[fs_studio_retired_payoff]["status"] == "开放"
                for fid in (fs_cli_planted, fs_cli_planned, fs_studio_unverified, fs_studio_retired_payoff):
                    assert not p_post[fid].get("chapter_anchor_missing")
                    assert not p_post[fid].get("resolve_unverified")
    finally:
        await _cleanup_scopes(factory, created_scopes)
