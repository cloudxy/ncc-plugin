"""Unit tests for Slice 1a bidirectional foreshadow lifecycle and evidence contract (no DB)."""

import json
import unittest
from uuid import uuid4

from ncc_data.application.knowledge.workspace_sync import (
    OPLOG_PATH,
    PROMISES_PATH,
    _cli_status_from_studio,
    _studio_status_from_cli,
    collect_promise_operations,
    project_foreshadows_to_promises,
)
from ncc_data.domain.definitions import PROPERTIES, merge_system_properties
from ncc_data.domain.studio_catalog import (
    foreshadow_lifecycle,
    is_foreshadow_visible_at_cutoff,
    ordered_book_chapters,
    resolve_foreshadow_chapters,
)
from ncc_data.domain.validation import validate_definition, validate_values
from ncc_shared.quality.policy import POLICY, POLICY_HASH
from ncc_shared.serialization import digest


def _load_promises(files: dict[str, bytes]) -> dict[str, dict]:
    doc = json.loads(files[PROMISES_PATH].decode("utf-8"))
    return {it["id"]: it for it in doc["items"]}


class ForeshadowDefinitionCompatTest(unittest.TestCase):
    def test_new_foreshadow_properties_stay_compatible_and_policy_unchanged(self):
        self.assertLessEqual(len(PROPERTIES), 70)
        self.assertEqual(POLICY_HASH, digest(POLICY))
        required_keys = {
            "plan_state",
            "planted_chapter_id",
            "expected_chapter_id",
            "resolved_chapter_id",
            "resolve_unverified",
            "chapter_anchor_missing",
        }
        self.assertTrue(required_keys <= set(PROPERTIES))
        spec = {"label": "伏笔", "domain": "叙事生产", "properties": PROPERTIES, "required": []}
        validate_definition(spec)
        validate_values(
            spec,
            {
                "status": "已埋设",
                "plan_state": "planted",
                "planted_chapter": 1,
                "planted_chapter_id": str(uuid4()),
                "expected_chapter_id": str(uuid4()),
                "resolved_chapter_id": str(uuid4()),
                "resolve_unverified": False,
                "chapter_anchor_missing": False,
            },
        )
        old_stored = {"label": "伏笔", "domain": "叙事生产", "properties": {"status": {"type": "text", "label": "状态"}}, "required": []}
        merged = merge_system_properties(old_stored)
        for key in required_keys:
            self.assertIn(key, merged["properties"])


class ForeshadowStatusAndEvidenceTest(unittest.TestCase):
    def test_status_priority_fixes_active_dropped_unplanted_and_unknown(self):
        # Active/推进中 is NEVER swallowed by legacy existing_status="悬置"
        self.assertEqual(_cli_status_from_studio("推进中", "悬置"), "推进中")
        self.assertEqual(_cli_status_from_studio("active", "悬置"), "推进中")
        self.assertEqual(_cli_status_from_studio("已兑现", "悬置"), "已兑现")
        self.assertEqual(_cli_status_from_studio("resolved", "开放"), "已兑现")
        self.assertEqual(_cli_status_from_studio("已作废", "推进中"), "作废")
        self.assertEqual(_cli_status_from_studio("dropped", "推进中"), "作废")
        self.assertEqual(_cli_status_from_studio("待埋设", "推进中"), "开放")
        self.assertEqual(_cli_status_from_studio("overdue", "推进中"), "推进中")
        self.assertEqual(_cli_status_from_studio("未知状态", "悬置"), "开放")
        # Reverse mapping never promotes unverified 悬置 to 已埋设
        self.assertEqual(_studio_status_from_cli("悬置", has_progress=False), "待核")
        self.assertEqual(_studio_status_from_cli("悬置", has_progress=True), "推进中")
        self.assertEqual(_studio_status_from_cli("开放", has_progress=False, plan_state="planned"), "待埋设")
        self.assertEqual(_studio_status_from_cli("开放", has_progress=False, plan_state="unknown"), "待核")
        self.assertEqual(_studio_status_from_cli("作废", has_progress=False), "已作废")

    def test_counterexample_1_legacy_synthesized_created_ch_1_and_unplanted_studio(self):
        # (a) Studio unplanted without planted_chapter NEVER synthesizes created_ch=1 or status=悬置
        files: dict[str, bytes] = {}
        project_foreshadows_to_promises(
            files,
            [
                {
                    "id": "fs-planned",
                    "kind": "伏笔",
                    "name": "待埋设暗线",
                    "text": "明面线索",
                    "data": {"status": "待埋设", "line_type": "暗线", "expected_chapter": 10, "secret_note": "真相A"},
                }
            ],
            scope_config={},
            max_seq=5,
            max_written_chapter=5,
        )
        p = _load_promises(files)["FS-0001"]
        self.assertEqual(p["status"], "开放")
        self.assertEqual(p["plan_state"], "planned")
        self.assertIsNone(p["created_ch"])
        self.assertEqual(p["window"], [10, 10])

        # (b) Legacy CLI item with status="悬置", created_ch=1, no progress/actual_chapters -> plan_state="unknown" / Studio "待核"
        legacy_doc = {
            "items": [
                {
                    "id": "FS-0001",
                    "type": "伏笔",
                    "line": "暗线",
                    "content": "旧桥接合成第1章",
                    "surface_cover": "生锈铜钱",
                    "true_meaning": "绝密铜钱真相",
                    "created_ch": 1,
                    "status": "悬置",
                    "progress": [],
                    "resolved_ch": None,
                }
            ]
        }
        raw_files = {
            PROMISES_PATH: json.dumps(legacy_doc, ensure_ascii=False).encode("utf-8"),
        }
        ch1_id = str(uuid4())
        ops, cnt = collect_promise_operations(
            scope_id="scope-1",
            raw_files=raw_files,
            changed_paths={PROMISES_PATH},
            existing_by_id={},
            promise_mapping={},
            chapter_orders={ch1_id: 1},
            written_chapter_ids={ch1_id},
            written_seqs={1},
            seq_to_chapter_id={1: ch1_id},
        )
        self.assertEqual(cnt, 1)
        self.assertEqual(len(ops), 1)
        self.assertEqual(ops[0]["data"]["status"], "待核")
        self.assertEqual(ops[0]["data"]["plan_state"], "unknown")
        # Preserves raw value instead of overwriting
        self.assertEqual(ops[0]["data"]["planted_chapter"], 1)

    def test_counterexample_2_real_ch1_planted_vs_planning_only(self):
        ch1_id = str(uuid4())
        ch2_id = str(uuid4())
        doc = {
            "items": [
                {
                    "id": "FS-0001",
                    "type": "伏笔",
                    "line": "暗线",
                    "content": "真实第1章已埋",
                    "surface_cover": "残缺铁牌",
                    "true_meaning": "真相Real",
                    "created_ch": 1,
                    "planted_chapter_id": ch1_id,
                    "status": "开放",
                    "progress": [],
                    "resolved_ch": None,
                },
                {
                    "id": "FS-0002",
                    "type": "伏笔",
                    "line": "暗线",
                    "content": "仅计划登记第1章",
                    "surface_cover": "计划铜锁",
                    "true_meaning": "真相PlanOnly",
                    "created_ch": 1,
                    "status": "开放",
                    "progress": [],
                    "resolved_ch": None,
                },
                {
                    "id": "FS-0003",
                    "type": "伏笔",
                    "line": "暗线",
                    "content": "绑定未写第2章",
                    "surface_cover": "未写玉珏",
                    "true_meaning": "真相Unwritten",
                    "created_ch": 2,
                    "planted_chapter_id": ch2_id,
                    "status": "开放",
                    "progress": [],
                    "resolved_ch": None,
                },
            ]
        }
        raw_files = {PROMISES_PATH: json.dumps(doc, ensure_ascii=False).encode("utf-8")}
        ops, _ = collect_promise_operations(
            scope_id="scope-2",
            raw_files=raw_files,
            changed_paths={PROMISES_PATH},
            existing_by_id={},
            promise_mapping={},
            chapter_orders={ch1_id: 1, ch2_id: 2},
            written_chapter_ids={ch1_id},  # ch1 is written, ch2 is unwritten
            written_seqs={1},
            seq_to_chapter_id={1: ch1_id, 2: ch2_id},
        )
        by_note = {op["data"]["note"]: op["data"] for op in ops}
        self.assertEqual(by_note["FS-0001"]["plan_state"], "planted")
        self.assertEqual(by_note["FS-0001"]["status"], "已埋设")
        self.assertEqual(by_note["FS-0002"]["plan_state"], "planned")
        self.assertEqual(by_note["FS-0002"]["status"], "待埋设")
        self.assertEqual(by_note["FS-0003"]["plan_state"], "planned")
        self.assertEqual(by_note["FS-0003"]["status"], "待埋设")

    def test_counterexample_3_unverified_and_synthesized_resolved_ch(self):
        ch1_id, ch10_id = str(uuid4()), str(uuid4())
        # (a) Studio resolved with only expected_chapter=10 -> resolved_ch=None, resolve_unverified=True
        files: dict[str, bytes] = {}
        project_foreshadows_to_promises(
            files,
            [
                {
                    "id": "fs-res-no-ev",
                    "kind": "伏笔",
                    "name": "仅计划章回收",
                    "text": "明面",
                    "data": {"status": "已兑现", "expected_chapter": 10, "secret_note": "绝密回收真相"},
                }
            ],
            scope_config={},
            max_seq=10,
            chapter_orders={ch1_id: 1, ch10_id: 10},
            written_chapter_ids={ch1_id, ch10_id},
            max_written_chapter=10,
        )
        p = _load_promises(files)["FS-0001"]
        self.assertEqual(p["status"], "已兑现")
        self.assertIsNone(p["resolved_ch"])
        self.assertTrue(p["resolve_unverified"])
        self.assertEqual(p["plan_state"], "unknown")

        # (b) Legacy CLI 承诺台账 with status="已兑现", resolved_ch=10 and NO independent source -> resolve_unverified=True, raw_resolved_ch=10
        legacy_doc = {
            "items": [
                {
                    "id": "FS-0001",
                    "type": "伏笔",
                    "line": "暗线",
                    "content": "旧桥接合成回收10章",
                    "created_ch": 1,
                    "window": [1, 10],
                    "status": "已兑现",
                    "progress": [],
                    "resolved_ch": 10,
                    "true_meaning": "旧桥接绝密真相",
                }
            ]
        }
        raw_files = {PROMISES_PATH: json.dumps(legacy_doc, ensure_ascii=False).encode("utf-8")}
        ops, _ = collect_promise_operations(
            scope_id="scope-3",
            raw_files=raw_files,
            changed_paths={PROMISES_PATH},
            existing_by_id={},
            promise_mapping={},
            chapter_orders={ch1_id: 1, ch10_id: 10},
            written_chapter_ids={ch1_id, ch10_id},
            written_seqs={1, 10},
            seq_to_chapter_id={1: ch1_id, 10: ch10_id},
        )
        self.assertTrue(ops[0]["data"]["resolve_unverified"])
        self.assertEqual(ops[0]["data"]["plan_state"], "unknown")
        self.assertNotIn("payoff_chapters", ops[0]["data"])
        self.assertNotIn("resolved_chapter_id", ops[0]["data"])

        # Projecting back clears resolved_ch to None and preserves raw_resolved_ch=10
        files_back = dict(raw_files)
        fs_ent = {
            "id": ops[0]["entity_id"],
            "kind": ops[0]["kind"],
            "name": ops[0]["name"],
            "text": ops[0]["text"],
            "data": ops[0]["data"],
        }
        project_foreshadows_to_promises(
            files_back,
            [fs_ent],
            scope_config={"legacy_promises": {"FS-0001": fs_ent["id"]}},
            max_seq=10,
            chapter_orders={ch1_id: 1, ch10_id: 10},
            written_chapter_ids={ch1_id, ch10_id},
            max_written_chapter=10,
        )
        p_back = _load_promises(files_back)["FS-0001"]
        self.assertIsNone(p_back["resolved_ch"])
        self.assertEqual(p_back["raw_resolved_ch"], 10)
        self.assertTrue(p_back["resolve_unverified"])
        self.assertEqual(p_back["plan_state"], "unknown")

        # (c) Positive control: explicit oplog `promise resolve --ch 10` verifies resolution
        raw_with_oplog = {
            **raw_files,
            OPLOG_PATH: (
                json.dumps({"at": "2026-12-03T00:00:00Z", "actor": "author", "argv": ["promise", "resolve", "book", "FS-0001", "--ch", "10"]})
                + "\n"
            ).encode("utf-8"),
        }
        ops_ok, _ = collect_promise_operations(
            scope_id="scope-3b",
            raw_files=raw_with_oplog,
            changed_paths={PROMISES_PATH},
            existing_by_id={},
            promise_mapping={},
            chapter_orders={ch1_id: 1, ch10_id: 10},
            written_chapter_ids={ch1_id, ch10_id},
            written_seqs={1, 10},
            seq_to_chapter_id={1: ch1_id, 10: ch10_id},
        )
        self.assertNotIn("resolve_unverified", ops_ok[0]["data"])
        self.assertEqual(ops_ok[0]["data"]["plan_state"], "planted")
        self.assertEqual(ops_ok[0]["data"]["resolved_chapter_id"], ch10_id)
        self.assertEqual(ops_ok[0]["data"]["payoff_chapters"], [ch10_id])

        # (d) Codex R1-1a: Failed/stale review report mentioning "FS-0001 本章尚未回收" MUST NOT verify resolution or planting!
        raw_with_neg_review = {
            **raw_files,
            "05-审稿/ch-0010-审稿.md": "结论：fail\n- FS-0001 本章尚未回收，旧桥接数字不可信\n".encode("utf-8"),
        }
        ops_neg_rev, _ = collect_promise_operations(
            scope_id="scope-3c",
            raw_files=raw_with_neg_review,
            changed_paths={PROMISES_PATH},
            existing_by_id={},
            promise_mapping={},
            chapter_orders={ch1_id: 1, ch10_id: 10},
            written_chapter_ids={ch1_id, ch10_id},
            written_seqs={1, 10},
            seq_to_chapter_id={1: ch1_id, 10: ch10_id},
        )
        self.assertTrue(ops_neg_rev[0]["data"]["resolve_unverified"])
        self.assertEqual(ops_neg_rev[0]["data"]["plan_state"], "unknown")
        self.assertNotIn("payoff_chapters", ops_neg_rev[0]["data"])

        # (e) Codex R1-1b: Legacy JSON has resolved_ch=10 while oplog records actual resolve at ch 12 -> MUST NOT authorize ch 10!
        ch12_id = str(uuid4())
        raw_mismatch_oplog = {
            **raw_files,
            OPLOG_PATH: (
                json.dumps({"at": "2026-12-03T00:00:00Z", "actor": "author", "argv": ["promise", "resolve", "book", "FS-0001", "--ch", "12"]})
                + "\n"
            ).encode("utf-8"),
        }
        ops_mm, _ = collect_promise_operations(
            scope_id="scope-3d",
            raw_files=raw_mismatch_oplog,
            changed_paths={PROMISES_PATH},
            existing_by_id={},
            promise_mapping={},
            chapter_orders={ch1_id: 1, ch10_id: 10, ch12_id: 12},
            written_chapter_ids={ch1_id, ch10_id, ch12_id},
            written_seqs={1, 10, 12},
            seq_to_chapter_id={1: ch1_id, 10: ch10_id, 12: ch12_id},
        )
        self.assertEqual(ops_mm[0]["data"]["resolved_chapter_id"], ch12_id)
        self.assertEqual(ops_mm[0]["data"]["payoff_chapters"], [ch12_id])
        # Projecting back sets resolved_ch=12 (the real evidence chapter), NEVER 10!
        files_mm = dict(raw_mismatch_oplog)
        fs_mm = {
            "id": ops_mm[0]["entity_id"],
            "kind": ops_mm[0]["kind"],
            "name": ops_mm[0]["name"],
            "text": ops_mm[0]["text"],
            "data": ops_mm[0]["data"],
        }
        project_foreshadows_to_promises(
            files_mm,
            [fs_mm],
            scope_config={"legacy_promises": {"FS-0001": fs_mm["id"]}},
            max_seq=12,
            chapter_orders={ch1_id: 1, ch10_id: 10, ch12_id: 12},
            written_chapter_ids={ch1_id, ch10_id, ch12_id},
            max_written_chapter=12,
        )
        self.assertEqual(_load_promises(files_mm)["FS-0001"]["resolved_ch"], 12)

        # (f) Codex R1-1c + multi-payoff written chapters:
        # - [ch5_unwritten, ch10_written] -> ONLY ch 10 authorized, NEVER unwritten ch 5!
        # - [ch5_written, ch10_written] (both written, no explicit resolved_chapter_id) -> final ch 10, NEVER early stage ch 5!
        # - [ch5_written, ch10_unwritten] (early stage written, final ch 10 unwritten) -> None, NOT prematurely authorized!
        # - explicit resolved_chapter_id=ch8_written with payoff_chapters=[ch5_written, ch8_written] -> ch 8!
        ch5_id, ch8_id = str(uuid4()), str(uuid4())
        orders_multi = {ch1_id: 1, ch5_id: 5, ch8_id: 8, ch10_id: 10}
        resolved_multi = resolve_foreshadow_chapters(
            {"status": "已兑现", "payoff_chapters": [ch5_id, ch10_id]},
            book_orders=orders_multi,
            written_chapter_ids={ch1_id, ch10_id},  # ch5 unwritten, ch10 written
        )
        self.assertEqual(resolved_multi["resolved_chapter"], 10)
        self.assertTrue(resolved_multi["has_written_resolved_anchor"])

        resolved_both_written = resolve_foreshadow_chapters(
            {"status": "已兑现", "payoff_chapters": [ch5_id, ch10_id]},
            book_orders=orders_multi,
            written_chapter_ids={ch1_id, ch5_id, ch10_id},  # both ch5 & ch10 written
        )
        self.assertEqual(resolved_both_written["resolved_chapter"], 10)
        self.assertTrue(resolved_both_written["has_written_resolved_anchor"])

        resolved_early_only = resolve_foreshadow_chapters(
            {"status": "已兑现", "payoff_chapters": [ch5_id, ch10_id]},
            book_orders=orders_multi,
            written_chapter_ids={ch1_id, ch5_id},  # early ch5 written, final ch10 unwritten
        )
        self.assertIsNone(resolved_early_only["resolved_chapter"])
        self.assertFalse(resolved_early_only["has_written_resolved_anchor"])

        resolved_explicit_anchor = resolve_foreshadow_chapters(
            {"status": "已兑现", "resolved_chapter_id": ch8_id, "payoff_chapters": [ch5_id, ch8_id]},
            book_orders=orders_multi,
            written_chapter_ids={ch1_id, ch5_id, ch8_id},
        )
        self.assertEqual(resolved_explicit_anchor["resolved_chapter"], 8)
        self.assertTrue(resolved_explicit_anchor["has_written_resolved_anchor"])

        # If ALL payoff_chapters are unwritten -> resolved_chapter is None and has_written_resolved_anchor is False
        resolved_none_written = resolve_foreshadow_chapters(
            {"status": "已兑现", "payoff_chapters": [ch5_id]},
            book_orders=orders_multi,
            written_chapter_ids={ch1_id},
        )
        self.assertIsNone(resolved_none_written["resolved_chapter"])
        self.assertFalse(resolved_none_written["has_written_resolved_anchor"])

    def test_counterexample_4_missing_chapter_anchor_and_conflicts(self):
        ch1_id = str(uuid4())
        retired_id = str(uuid4())
        # Missing planted_chapter_id -> chapter_anchor_missing=True, plan_state="unknown", never falls back to 1
        files: dict[str, bytes] = {}
        project_foreshadows_to_promises(
            files,
            [
                {
                    "id": "fs-missing",
                    "kind": "伏笔",
                    "name": "遗失锚点伏笔",
                    "text": "明面",
                    "data": {
                        "status": "已埋设",
                        "planted_chapter": 4,
                        "planted_chapter_id": retired_id,
                        "line_type": "暗线",
                    },
                }
            ],
            scope_config={},
            max_seq=5,
            chapter_orders={ch1_id: 1},
            written_chapter_ids={ch1_id},
            max_written_chapter=1,
        )
        p = _load_promises(files)["FS-0001"]
        self.assertTrue(p["chapter_anchor_missing"])
        self.assertEqual(p["plan_state"], "unknown")
        self.assertIsNone(p["created_ch"])
        self.assertEqual(p["raw_created_ch"], 4)
        self.assertEqual(p["planted_chapter_id"], retired_id)

        # Lifecycle & visibility fail closed on missing anchor
        life = foreshadow_lifecycle(
            {"status": "已埋设", "planted_chapter": 4, "planted_chapter_id": retired_id},
            5,
            book_orders={ch1_id: 1},
            written_chapter_ids={ch1_id},
        )
        self.assertEqual(life, {"planted": False, "due_state": "none", "alert_state": "unknown"})
        self.assertFalse(
            is_foreshadow_visible_at_cutoff(
                {"status": "已埋设", "planted_chapter": 1, "planted_chapter_id": retired_id},
                5,
                book_orders={ch1_id: 1},
                written_chapter_ids={ch1_id},
                role="writer",
            )
        )

        # Contradictory fields (悬置 + resolved_ch + dropped_ch) -> unknown with warnings
        conflict_doc = {
            "items": [
                {
                    "id": "FS-0002",
                    "type": "伏笔",
                    "line": "暗线",
                    "content": "冲突条目",
                    "created_ch": 1,
                    "status": "悬置",
                    "progress": [],
                    "resolved_ch": 3,
                    "dropped_ch": 4,
                }
            ]
        }
        ops, _ = collect_promise_operations(
            scope_id="scope-4",
            raw_files={PROMISES_PATH: json.dumps(conflict_doc, ensure_ascii=False).encode("utf-8")},
            changed_paths={PROMISES_PATH},
            existing_by_id={},
            promise_mapping={},
            chapter_orders={ch1_id: 1},
            written_chapter_ids={ch1_id},
        )
        self.assertEqual(ops[0]["data"]["plan_state"], "unknown")
        self.assertEqual(ops[0]["data"]["status"], "待核")
        self.assertTrue(ops[0]["data"]["resolve_unverified"])

    def test_counterexample_5_multi_volume_reorder_and_roundtrip_idempotency(self):
        v1, v2 = str(uuid4()), str(uuid4())
        chs = [str(uuid4()) for _ in range(6)]
        # Initial order: v1 has chs[0..2] (1..3), v2 has chs[3..5] (4..6)
        vols_init = [{"id": v1, "position": 0}, {"id": v2, "position": 1}]
        chs_init = [
            {"id": chs[i], "position": i % 3, "parent_id": v1 if i < 3 else v2}
            for i in range(6)
        ]
        orders_init = {c["id"]: c["book_order"] for c in ordered_book_chapters(vols_init, chs_init)}
        all_written = set(chs)
        fs_data = {
            "status": "已埋设",
            "plan_state": "planted",
            "line_type": "暗线",
            "planted_chapter": 4,
            "planted_chapter_id": chs[3],
            "expected_chapter": 6,
            "secret_note": "卷二首章暗线真相",
        }
        # Before reorder: anchored at ch 4 -> hidden at ch 2
        self.assertEqual(resolve_foreshadow_chapters(fs_data, book_orders=orders_init)["planted_chapter"], 4)
        self.assertFalse(is_foreshadow_visible_at_cutoff(fs_data, 2, book_orders=orders_init, written_chapter_ids=all_written, role="reader"))
        self.assertFalse(is_foreshadow_visible_at_cutoff(fs_data, 2, book_orders=orders_init, written_chapter_ids=all_written, role="writer"))

        # Reorder v2 before v1 -> chs[3] becomes book_order=1 -> visible at ch 2!
        vols_swapped = [{"id": v2, "position": 0}, {"id": v1, "position": 1}]
        orders_swapped = {c["id"]: c["book_order"] for c in ordered_book_chapters(vols_swapped, chs_init)}
        self.assertEqual(orders_swapped[chs[3]], 1)
        self.assertEqual(resolve_foreshadow_chapters(fs_data, book_orders=orders_swapped)["planted_chapter"], 1)
        self.assertTrue(is_foreshadow_visible_at_cutoff(fs_data, 2, book_orders=orders_swapped, written_chapter_ids=all_written, role="reader"))
        self.assertTrue(is_foreshadow_visible_at_cutoff(fs_data, 2, book_orders=orders_swapped, written_chapter_ids=all_written, role="writer"))

        # Move chs[3] to last position (book_order=6) -> hidden at ch 3!
        chs_end = [
            {"id": chs[0], "position": 0, "parent_id": v1},
            {"id": chs[1], "position": 1, "parent_id": v1},
            {"id": chs[2], "position": 2, "parent_id": v1},
            {"id": chs[4], "position": 0, "parent_id": v2},
            {"id": chs[5], "position": 1, "parent_id": v2},
            {"id": chs[3], "position": 2, "parent_id": v2},
        ]
        orders_end = {c["id"]: c["book_order"] for c in ordered_book_chapters(vols_init, chs_end)}
        self.assertEqual(orders_end[chs[3]], 6)
        self.assertFalse(is_foreshadow_visible_at_cutoff(fs_data, 3, book_orders=orders_end, written_chapter_ids=all_written, role="reader"))
        self.assertFalse(is_foreshadow_visible_at_cutoff(fs_data, 3, book_orders=orders_end, written_chapter_ids=all_written, role="writer"))

        # Mixed-state 2-round idempotency check (ops == [] on round 2)
        retired_id = str(uuid4())
        mixed_cli = {
            "items": [
                {"id": "FS-0001", "type": "伏笔", "line": "暗线", "content": "已埋锚定", "surface_cover": "明面1", "true_meaning": "真相1", "created_ch": 1, "planted_chapter_id": chs[0], "window": [1, 5], "status": "开放", "plan_state": "planted", "progress": [], "resolved_ch": None},
                {"id": "FS-0002", "type": "伏笔", "line": "暗线", "content": "待埋计划", "surface_cover": "明面2", "true_meaning": "真相2", "created_ch": None, "window": [4, 8], "status": "开放", "plan_state": "planned", "progress": [], "resolved_ch": None},
                {"id": "FS-0003", "type": "伏笔", "line": "暗线", "content": "推进中", "surface_cover": "明面3", "true_meaning": "真相3", "created_ch": 2, "planted_chapter_id": chs[1], "window": [2, 6], "status": "推进中", "plan_state": "planted", "progress": [{"ch": 3, "note": "擦碰"}], "resolved_ch": None},
                {"id": "FS-0004", "type": "伏笔", "line": "暗线", "content": "实证兑现", "surface_cover": "明面4", "true_meaning": "真相4", "created_ch": 1, "planted_chapter_id": chs[0], "resolved_chapter_id": chs[4], "window": [1, 5], "status": "已兑现", "plan_state": "planted", "progress": [], "resolved_ch": 5, "resolve_evidence": ["author_verified"]},
                {"id": "FS-0005", "type": "伏笔", "line": "暗线", "content": "缺实证兑现", "surface_cover": "明面5", "true_meaning": "真相5", "created_ch": 1, "window": [1, 6], "status": "已兑现", "progress": [], "resolved_ch": 6},
                {"id": "FS-0006", "type": "伏笔", "line": "暗线", "content": "旧悬置无证据", "surface_cover": "明面6", "true_meaning": "真相6", "created_ch": 1, "status": "悬置", "progress": [], "resolved_ch": None},
                {"id": "FS-0007", "type": "伏笔", "line": "暗线", "content": "遗失锚点", "surface_cover": "明面7", "true_meaning": "真相7", "created_ch": 4, "planted_chapter_id": retired_id, "status": "开放", "progress": [], "resolved_ch": None},
                {"id": "FS-0008", "type": "伏笔", "line": "暗线", "content": "已作废", "surface_cover": "明面8", "true_meaning": "真相8", "created_ch": 1, "planted_chapter_id": chs[0], "status": "作废", "dropped_ch": 3, "compensation": "改走明线交代", "progress": [], "resolved_ch": None},
            ]
        }
        raw1 = {PROMISES_PATH: json.dumps(mixed_cli, ensure_ascii=False).encode("utf-8")}
        pmap: dict[str, str] = {}
        seq_map = {ord_no: cid for cid, ord_no in orders_init.items()}
        ops1, _ = collect_promise_operations(
            scope_id="scope-idem",
            raw_files=raw1,
            changed_paths={PROMISES_PATH},
            existing_by_id={},
            promise_mapping=pmap,
            chapter_orders=orders_init,
            written_chapter_ids=all_written,
            written_seqs={1, 2, 3, 4, 5, 6},
            seq_to_chapter_id=seq_map,
        )
        existing_1 = {
            op["entity_id"]: {
                "id": op["entity_id"],
                "kind": op["kind"],
                "name": op["name"],
                "text": op["text"],
                "data": dict(op["data"]),
                "version": "scope-idem:1",
                "deleted": False,
            }
            for op in ops1
        }
        # Snapshot 1
        snap1 = dict(raw1)
        project_foreshadows_to_promises(
            snap1,
            list(existing_1.values()),
            scope_config={"legacy_promises": dict(pmap)},
            max_seq=6,
            chapter_orders=orders_init,
            written_chapter_ids=all_written,
            max_written_chapter=6,
        )
        # Round 2 commit
        ops2, _ = collect_promise_operations(
            scope_id="scope-idem",
            raw_files=snap1,
            changed_paths={PROMISES_PATH},
            existing_by_id=existing_1,
            promise_mapping=dict(pmap),
            chapter_orders=orders_init,
            written_chapter_ids=all_written,
            written_seqs={1, 2, 3, 4, 5, 6},
            seq_to_chapter_id=seq_map,
        )
        self.assertEqual(ops2, [], f"Expected zero ops on round 2, got: {ops2}")

    def test_r2_1a_01_multistage_payoff_retired_final_chapter_fails_closed(self):
        ch1_id, ch5_id, ch10_retired_id = str(uuid4()), str(uuid4()), str(uuid4())
        # ch10_retired_id was retired and is no longer in book_orders; ch5_id is still active & written
        orders_after_retire = {ch1_id: 1, ch5_id: 5}
        written_after_retire = {ch1_id, ch5_id}
        fs_data = {
            "status": "已兑现",
            "plan_state": "planted",
            "line_type": "暗线",
            "planted_chapter": 1,
            "planted_chapter_id": ch1_id,
            "payoff_chapters": [ch5_id, ch10_retired_id],
            "secret_note": "CNRY_FINAL_CH10_TRUTH",
        }
        info = resolve_foreshadow_chapters(
            fs_data,
            book_orders=orders_after_retire,
            written_chapter_ids=written_after_retire,
        )
        self.assertTrue(info["resolved_anchor_missing"])
        self.assertTrue(info["chapter_anchor_missing"])
        self.assertIsNone(info["resolved_chapter"])
        self.assertFalse(info["has_written_resolved_anchor"])

        # Lifecycle & visibility must fail closed (unknown), NEVER authorize ch 5
        life = foreshadow_lifecycle(
            fs_data,
            5,
            book_orders=orders_after_retire,
            written_chapter_ids=written_after_retire,
        )
        self.assertEqual(life["alert_state"], "unknown")
        for role in ("writer", "reader"):
            self.assertFalse(
                is_foreshadow_visible_at_cutoff(
                    fs_data,
                    5,
                    book_orders=orders_after_retire,
                    written_chapter_ids=written_after_retire,
                    role=role,
                )
            )

        # Projection to CLI 承诺台账.json must NOT write resolved_ch=5
        files: dict[str, bytes] = {}
        project_foreshadows_to_promises(
            files,
            [
                {
                    "id": "fs-multistage-retired",
                    "kind": "伏笔",
                    "name": "两阶段兑现停用终章",
                    "text": "明面线索",
                    "data": fs_data,
                }
            ],
            scope_config={},
            max_seq=5,
            chapter_orders=orders_after_retire,
            written_chapter_ids=written_after_retire,
            max_written_chapter=5,
        )
        p = _load_promises(files)["FS-0001"]
        self.assertIsNone(p["resolved_ch"])
        self.assertTrue(p["resolve_unverified"])
        self.assertTrue(p["chapter_anchor_missing"])
        self.assertEqual(p["plan_state"], "unknown")

    def test_r2_1a_03_zero_written_chapters_never_bypasses_resolved_evidence_check(self):
        ch1_id, ch5_id = str(uuid4()), str(uuid4())
        orders = {ch1_id: 1, ch5_id: 5}
        empty_written: set[str] = set()
        cli_doc = {
            "items": [
                {
                    "id": "FS-0001",
                    "type": "伏笔",
                    "line": "暗线",
                    "content": "零已写章伪造回收实证",
                    "surface_cover": "铜镜明面",
                    "true_meaning": "CNRY_ZERO_WRITTEN_TRUTH",
                    "created_ch": 1,
                    "window": [1, 5],
                    "status": "已兑现",
                    "progress": [],
                    "resolved_ch": 5,
                    "resolve_evidence": ["author_verified"],
                }
            ]
        }
        raw_files = {
            PROMISES_PATH: json.dumps(cli_doc, ensure_ascii=False).encode("utf-8"),
            OPLOG_PATH: (
                json.dumps({"at": "2026-12-03T00:00:00Z", "actor": "author", "argv": ["promise", "resolve", "book", "FS-0001", "--ch", "5"]})
                + "\n"
            ).encode("utf-8"),
        }
        ops, _ = collect_promise_operations(
            scope_id="scope-zero-written",
            raw_files=raw_files,
            changed_paths={PROMISES_PATH},
            existing_by_id={},
            promise_mapping={},
            chapter_orders=orders,
            written_chapter_ids=empty_written,
            written_seqs=set(),
            seq_to_chapter_id={1: ch1_id, 5: ch5_id},
        )
        self.assertTrue(ops[0]["data"]["resolve_unverified"])
        self.assertEqual(ops[0]["data"]["plan_state"], "unknown")
        self.assertNotIn("resolved_chapter_id", ops[0]["data"])
        self.assertNotIn("payoff_chapters", ops[0]["data"])

        # Projection with chapter_orders + written_chapter_ids=set() must also refuse resolved_ch=5
        proj_files = dict(raw_files)
        fs_ent = {
            "id": ops[0]["entity_id"],
            "kind": ops[0]["kind"],
            "name": ops[0]["name"],
            "text": ops[0]["text"],
            "data": {"status": "已兑现", "line_type": "暗线", "expected_chapter": 5, "secret_note": "CNRY_ZERO_WRITTEN_TRUTH"},
        }
        project_foreshadows_to_promises(
            proj_files,
            [fs_ent],
            scope_config={"legacy_promises": {"FS-0001": fs_ent["id"]}},
            max_seq=5,
            chapter_orders=orders,
            written_chapter_ids=empty_written,
            max_written_chapter=0,
        )
        p_out = _load_promises(proj_files)["FS-0001"]
        self.assertIsNone(p_out["resolved_ch"])
        self.assertTrue(p_out["resolve_unverified"])
        self.assertEqual(p_out["plan_state"], "unknown")

        # File-only book.json context with 0 written chapters must also fail closed
        raw_book_zero = {
            **raw_files,
            "book.json": json.dumps({"title": "零正文书", "chapters": [{"seq": 1, "status": "planned"}, {"seq": 5, "status": "planned"}]}, ensure_ascii=False).encode("utf-8"),
        }
        ops_file_only, _ = collect_promise_operations(
            scope_id="scope-zero-file",
            raw_files=raw_book_zero,
            changed_paths={PROMISES_PATH},
            existing_by_id={},
            promise_mapping={},
        )
        self.assertTrue(ops_file_only[0]["data"]["resolve_unverified"])
        self.assertEqual(ops_file_only[0]["data"]["plan_state"], "unknown")

    def test_r3_1a_01_and_02_non_resolved_verify_and_standalone_resolve_unverified(self):
        ch1_id, ch2_id, ch_retired = str(uuid4()), str(uuid4()), str(uuid4())
        orders = {ch1_id: 1, ch2_id: 2}
        written = {ch1_id, ch2_id}

        # R3-1a-02 #4: standalone resolve_unverified=True with plan_state="planted" MUST return alert_state="unknown"
        life = foreshadow_lifecycle(
            {"status": "已兑现", "plan_state": "planted", "resolve_unverified": True},
            2,
            book_orders=orders,
            written_chapter_ids=written,
        )
        self.assertEqual(life, {"planted": False, "due_state": "none", "alert_state": "unknown"})

        # R3-1a-01: CLI verified back to planted / planned clears retired payoff_chapters, actual_chapters, observed_chapters
        fs1_id, fs2_id = str(uuid4()), str(uuid4())
        existing_by_id = {
            fs1_id: {
                "id": fs1_id,
                "kind": "伏笔",
                "name": "FS-0001 · 停用终章回退埋设",
                "text": "明面1",
                "version": "s:1",
                "deleted": False,
                "data": {
                    "status": "待核",
                    "plan_state": "unknown",
                    "line_type": "暗线",
                    "planted_chapter": 1,
                    "planted_chapter_id": ch1_id,
                    "resolved_chapter_id": ch_retired,
                    "payoff_chapters": [ch1_id, ch_retired],
                    "observed_chapters": [ch_retired],
                    "chapter_anchor_missing": True,
                    "resolve_unverified": True,
                },
            },
            fs2_id: {
                "id": fs2_id,
                "kind": "伏笔",
                "name": "FS-0002 · 停用实埋回退待埋",
                "text": "明面2",
                "version": "s:1",
                "deleted": False,
                "data": {
                    "status": "待核",
                    "plan_state": "unknown",
                    "line_type": "暗线",
                    "actual_chapters": [ch_retired],
                    "observed_chapters": [ch_retired],
                    "chapter_anchor_missing": True,
                },
            },
        }
        cli_doc = {
            "items": [
                {
                    "id": "FS-0001",
                    "studio_id": fs1_id,
                    "type": "伏笔",
                    "line": "暗线",
                    "content": "核定回已埋设",
                    "surface_cover": "明面1",
                    "created_ch": 1,
                    "status": "开放",
                    "plan_state": "planted",
                    "plant_evidence": ["author_verified"],
                    "progress": [],
                    "resolved_ch": None,
                },
                {
                    "id": "FS-0002",
                    "studio_id": fs2_id,
                    "type": "伏笔",
                    "line": "暗线",
                    "content": "核定回待埋设",
                    "surface_cover": "明面2",
                    "created_ch": None,
                    "status": "开放",
                    "plan_state": "planned",
                    "progress": [],
                    "resolved_ch": None,
                },
            ]
        }
        ops, _ = collect_promise_operations(
            scope_id="scope-r3",
            raw_files={PROMISES_PATH: json.dumps(cli_doc, ensure_ascii=False).encode("utf-8")},
            changed_paths={PROMISES_PATH},
            existing_by_id=existing_by_id,
            promise_mapping={"FS-0001": fs1_id, "FS-0002": fs2_id},
            chapter_orders=orders,
            written_chapter_ids=written,
            written_seqs={1, 2},
            seq_to_chapter_id={1: ch1_id, 2: ch2_id},
        )
        by_eid = {op["entity_id"]: op for op in ops}
        op1 = by_eid[fs1_id]
        self.assertEqual(op1["data"]["status"], "已埋设")
        self.assertEqual(op1["data"]["plan_state"], "planted")
        self.assertNotIn("payoff_chapters", op1["data"])
        self.assertNotIn("observed_chapters", op1["data"])
        self.assertNotIn("resolved_chapter_id", op1["data"])
        self.assertNotIn("chapter_anchor_missing", op1["data"])
        self.assertNotIn("resolve_unverified", op1["data"])
        self.assertIn("observed_chapters", op1.get("unset", []))
        self.assertIn("payoff_chapters", op1.get("unset", []))

        op2 = by_eid[fs2_id]
        self.assertEqual(op2["data"]["status"], "待埋设")
        self.assertEqual(op2["data"]["plan_state"], "planned")
        self.assertNotIn("actual_chapters", op2["data"])
        self.assertNotIn("observed_chapters", op2["data"])
        self.assertNotIn("chapter_anchor_missing", op2["data"])
        self.assertIn("actual_chapters", op2.get("unset", []))
        self.assertIn("observed_chapters", op2.get("unset", []))


if __name__ == "__main__":
    unittest.main()
