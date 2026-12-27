"""Slice 2 unit tests: compiled capabilities, mechanical precheck parity, continuity scoring, and ledger projections."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from ncc_data.application.knowledge.workspace_sync import (
    EVENTS_PATH,
    FACTS_PATH,
    KNOWLEDGE_PATH,
    apply_plight_to_book_state,
    apply_units_to_book_state,
    extract_plight_from_book_state,
    extract_units_from_book_state,
    project_plight_for_view,
    project_three_ledgers_for_view,
    project_units_for_view,
)
from ncc_data.creation.gateway import ChatProvider
from ncc_data.creation.isolation import CAPABILITY_HASH, WRITER_GUARD_WORDS
from ncc_data.domain.studio_catalog import MARKET_PLAYBOOKS, PUBLIC_COMMONS_CARDS, catalog_payload
from ncc_shared.capabilities import (
    CAPABILITIES,
    COMPILED_CAPABILITY_HASH,
    LEGACY_STAGE_PROMPTS,
    STAGE_ROLE_MAP,
    domain_cards_for_role,
    project_commons_card_for_role,
    project_playbook_for_role,
    stage_system_prompt,
)
from ncc_shared.errors import DomainError
from ncc_shared.quality.mechanical import run_mechanical_precheck
from ncc_shared.quality.policy import POLICY_HASH
from ncc_shared.quality.scoring import evaluate_continuity_report

PINNED_POLICY_HASH = "64633ae314d2460042c3aa2a5ba19ce66700a0b96563bec379299f5e31578ca3"


def test_compiled_capabilities_inventory_and_iron_rule_9_guards():
    assert POLICY_HASH == PINNED_POLICY_HASH
    assert len(COMPILED_CAPABILITY_HASH) == 64
    assert len(CAPABILITY_HASH) == 64
    assert len(CAPABILITIES["roles"]) == 12
    assert len(CAPABILITIES["market_playbooks"]) == 7
    assert len(CAPABILITIES["commons_cards"]) == 24
    assert len(CAPABILITIES["domain_cards"]) == 24
    assert STAGE_ROLE_MAP["judge_continuity"] == "continuity"
    assert STAGE_ROLE_MAP["judge"] == "pulse"

    # Writer and editor compiled prompts must NEVER contain WRITER_GUARD_WORDS
    for stage in ("write", "revise"):
        prompt = stage_system_prompt(stage, compiled=True)
        for word in WRITER_GUARD_WORDS:
            assert word.lower() not in prompt.lower(), f"{stage} prompt leaked {word}"

    # Backward-compatible Studio catalog projection matches 7 playbooks & 24 cards
    cat = catalog_payload()
    assert len(cat["market_playbooks"]) == 7 == len(MARKET_PLAYBOOKS)
    assert len(cat["commons_cards"]) == 24 == len(PUBLIC_COMMONS_CARDS)

    # Role-scoped visibility for playbooks, commons cards, and 24 domain cards
    pb_writer = project_playbook_for_role("xuanhuan-slow-longevity", "writer")
    assert pb_writer is not None
    assert "poison_list" not in pb_writer
    assert "midgame_trap" not in pb_writer
    assert project_playbook_for_role("xuanhuan-slow-longevity", "reader") is None
    pb_outliner = project_playbook_for_role("xuanhuan-slow-longevity", "outliner")
    assert pb_outliner is not None and pb_outliner["planner_only"]["plight_model"]

    card_writer = project_commons_card_for_role("routine-choice-cost", "writer")
    assert card_writer is not None
    assert "pitfalls" not in card_writer
    assert card_writer["structure"] and card_writer["ai_prompt_hint"]
    assert project_commons_card_for_role("routine-choice-cost", "reader") is None

    assert domain_cards_for_role("writer") == []
    assert domain_cards_for_role("editor") == []
    assert domain_cards_for_role("reader") == []
    assert len(domain_cards_for_role("continuity")) == 24
    assert len(domain_cards_for_role("outliner")) == 24
    assert len(domain_cards_for_role("scholar")) == 24


@pytest.mark.asyncio
async def test_role_compiler_fallback_only_reverts_templates_never_isolation_gate():
    captured_systems: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_systems.append(body["messages"][0]["content"])
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": json.dumps({"text": "干净正文。", "data": {}, "claims": []}, ensure_ascii=False)}}],
                "usage": {"total_tokens": 50},
            },
        )

    settings_legacy = SimpleNamespace(
        model_url="https://mock.local/v1",
        model_key="sk-unit",
        writer_model="mock-w",
        judge_model="mock-j",
        second_judge_model="",
        model_timeout=10.0,
        role_compiler_enabled=False,
    )
    provider = ChatProvider(settings_legacy, transport=httpx.MockTransport(handler))
    res, _ = await provider.call("write", {"objective": "写一段雨夜场景", "sources": []}, 4000)
    assert res["text"] == "干净正文。"
    assert captured_systems == [LEGACY_STAGE_PROMPTS["write"]]

    # Even with role_compiler_enabled=False, pre-send byte isolation MUST still block WRITER_GUARD_WORDS / secret sections!
    with pytest.raises(DomainError) as exc_info:
        await provider.call(
            "write",
            {"objective": "写一段", "guidance": "请满足可判定率0.8与评分阈值"},
            4000,
        )
    assert exc_info.value.code == "outbound_isolation_blocked"
    assert len(captured_systems) == 1  # zero HTTP call sent


def test_mechanical_precheck_matches_chapter_check_rules_verbatim():
    repo_root = Path(__file__).resolve().parents[3]
    scripts_dir = str(repo_root / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    from ncclib.quality import chapter_check

    # 1. Clean prose passes
    clean_text = (
        "渡口寒风卷着细雪扑在石阶上。沈砚把旧铜片放回袖袋，回头看了眼亮着微光的柴门。\n"
        "「今晚不开船。」老艄公把篙往岸边一横，「上头封了水路。」\n"
        "沈砚没有争辩，解下腰间钱袋放在石墩上，转身朝上游渡桥走去。"
    )
    res_clean = run_mechanical_precheck(clean_text)
    assert res_clean["status"] == "ready"
    assert res_clean["pass"] is True
    assert res_clean["problems"] == []

    # 2. A-level block pattern + level1 words + engineering term + truncation
    bad_text = (
        "这仿佛不是风雪，而是命运的齿轮开始转动。他不由得瞳孔微缩，心中一凛，深吸一口气。\n"
        "场景卡里写的细节在这里展开，最后一句还没写完"
    )
    res_bad = run_mechanical_precheck(bad_text)
    assert res_bad["status"] == "blocked"
    assert any("不是A，而是B" in p for p in res_bad["problems"])
    assert any("工程词漏进叙述" in p for p in res_bad["problems"])
    assert any("结尾像是截断了" in p for p in res_bad["problems"])

    # Direct parity with chapter_check helpers
    cc_hard, cc_soft = chapter_check.degeneration_findings(bad_text)
    assert cc_hard == [p for p in res_bad["problems"] if "A 级" not in p]
    assert cc_soft == [w for w in res_bad["warnings"] if w.startswith("元信息")]

    # 3. Ancient era anachronism + honorific misuse + lunar conflict warnings
    ancient_text = "初一的满月照在客栈檐角。我令尊今日来访，还带了手机过来。"
    res_anc = run_mechanical_precheck(ancient_text, era="古代")
    assert any("时代错置词" in w for w in res_anc["warnings"])
    assert any("敬称用在自己身上" in w for w in res_anc["warnings"])
    assert any("月相与日期可能不符" in w for w in res_anc["warnings"])


def test_evaluate_continuity_report_verdicts_and_quote_grounding():
    prose = "沈砚推开破庙木门，看见案上放着半枚焦痕铜片。"

    ok_raw = {
        "hard": "pass",
        "coverage": "complete",
        "decidable": 0.95,
        "observations": [],
        "summary": "设定、视角与承诺均无硬伤。",
        "suggestions": [],
    }
    ev_ok = evaluate_continuity_report(POLICY_HASH, prose, ok_raw)
    assert ev_ok["verdict"] == "pass"

    fail_raw = {
        "hard": "fail",
        "coverage": "complete",
        "decidable": 0.9,
        "observations": [{"severity": "critical", "quote": "半枚焦痕铜片", "reason": "与设定冲突"}],
        "summary": "存在关键设定冲突。",
        "suggestions": ["核对铜片来源"],
    }
    ev_fail = evaluate_continuity_report(POLICY_HASH, prose, fail_raw)
    assert ev_fail["verdict"] == "blocked"

    unk_raw = {
        "hard": "unknown",
        "coverage": "complete",
        "decidable": 0.9,
        "observations": [],
        "summary": "缺少前文依据无法判定。",
        "suggestions": [],
    }
    assert evaluate_continuity_report(POLICY_HASH, prose, unk_raw)["verdict"] == "incomplete"

    low_dec = {**ok_raw, "decidable": 0.6}
    assert evaluate_continuity_report(POLICY_HASH, prose, low_dec)["verdict"] == "incomplete"

    hallucinated_quote = {
        **fail_raw,
        "hard": "pass",
        "observations": [{"severity": "minor", "quote": "正文里根本不存在的句子", "reason": "幻觉引文"}],
    }
    assert evaluate_continuity_report(POLICY_HASH, prose, hallucinated_quote)["verdict"] == "incomplete"


def test_plight_units_sync_and_three_ledgers_temporal_and_secret_projections():
    seq_to_cid = {1: "ch-1", 4: "ch-4", 8: "ch-8", 10: "ch-10"}
    book_state = {
        "plight": {
            "overhead": "第8章才出现的未来税令压力",
            "peers": "同僚暗中拆台",
            "since_ch": 8,
        },
        "plight_history": [
            {
                "overhead": "第1章初始封城恶规",
                "shortfall": "盘缠告罄",
                "since_ch": 1,
                "until_ch": 7,
            }
        ],
        "units": [
            {
                "id": "U1",
                "start": 1,
                "end": 7,
                "title": "第一单元·破局",
                "status": "closed",
                "countdown": "三日封城期限",
                "arc_ch": 4,
                "closed_at": "2026-12-01T00:00:00",
            },
            {
                "id": "U2",
                "start": 8,
                "end": None,
                "title": "第二单元·未来卷局",
                "status": "open",
                "countdown": "未来皇城大考倒计时",
            },
        ],
    }

    plight = extract_plight_from_book_state(book_state, seq_to_chapter_id=seq_to_cid)
    units = extract_units_from_book_state("scope-1", book_state, seq_to_chapter_id=seq_to_cid)
    assert plight["current"]["since_chapter_id"] == "ch-8"
    assert units[0]["arc_chapter_id"] == "ch-4"

    # Writer at ch 3 sees ONLY historical ch1..7 plight and U1 (with future closure & arc_ch=4 hidden!)
    pl_w3 = project_plight_for_view(plight, role="writer", cutoff_order=3, book_orders={"ch-1": 1, "ch-4": 4, "ch-8": 8})
    assert pl_w3["current"]["overhead"] == "第1章初始封城恶规"
    assert "未来税令压力" not in json.dumps(pl_w3, ensure_ascii=False)

    u_w3 = project_units_for_view(units, role="writer", cutoff_order=3, book_orders={"ch-1": 1, "ch-4": 4, "ch-8": 8})
    assert len(u_w3) == 1 and u_w3[0]["id"] == "U1"
    assert u_w3[0]["end"] is None and u_w3[0]["status"] == "open"
    assert "arc_ch" not in u_w3[0]

    # Dynamic chapter reorder shifts anchored chapters automatically
    reordered = {"ch-1": 2, "ch-4": 5, "ch-8": 3}
    target_state: dict = {}
    apply_plight_to_book_state(target_state, plight, chapter_orders=reordered)
    apply_units_to_book_state(target_state, units, chapter_orders=reordered)
    assert target_state["plight"]["since_ch"] == 3
    assert target_state["units"][0]["start"] == 2
    assert target_state["units"][0]["arc_ch"] == 5

    # Three ledgers temporal + secret projection
    raw_ledgers = {
        FACTS_PATH: json.dumps(
            {
                "facts": {
                    "盐价": {
                        "value": "二十文（第6章涨价后）",
                        "ch": 6,
                        "source": "第6章账本",
                        "category": "物价",
                        "history": [{"value": "八文（第1章原价）", "ch": 1, "source": "第1章集市"}],
                    },
                    "未来地名": {"value": "北溟关", "ch": 9, "source": ""},
                }
            },
            ensure_ascii=False,
        ),
        KNOWLEDGE_PATH: json.dumps(
            {
                "items": [
                    {
                        "id": "K-0001",
                        "fact": "掌柜私藏边军密信",
                        "since_ch": 1,
                        "known_by": ["读者", "掌柜", "沈砚"],
                        "unknown_to": [],
                        "log": [{"ch": 5, "who": "沈砚"}],
                    },
                    {
                        "id": "K-0002",
                        "fact": "CNRY_AUTHOR_ONLY_SECRET 幕后主谋真实身份",
                        "since_ch": 1,
                        "known_by": ["幕后主谋"],
                        "unknown_to": ["读者", "沈砚"],
                        "log": [],
                    },
                    {
                        "id": "K-0003",
                        "fact": "第8章未来阴谋",
                        "since_ch": 8,
                        "known_by": ["读者"],
                        "unknown_to": ["沈砚"],
                        "log": [],
                    },
                ]
            },
            ensure_ascii=False,
        ),
        EVENTS_PATH: json.dumps(
            {
                "events": [
                    {"entity": "沈砚", "chapter": 2, "attribute": "失去", "old": "旧玉佩", "new": "碎裂"},
                    {"entity": "绝密反派", "chapter": 2, "attribute": "动作", "old": "", "new": "CNRY_SECRET_EVENT"},
                    {"entity": "沈砚", "chapter": 7, "attribute": "获得", "old": "", "new": "未来战利品"},
                ]
            },
            ensure_ascii=False,
        ),
    }

    # Writer at ch 3: gets ch1 historical salt price (8文), K-0001 with 沈砚 reverted to unknown_to, hides K-0002/K-0003 & secret/future events!
    w_proj = project_three_ledgers_for_view(
        raw_ledgers,
        role="writer",
        actions={"read", "secret"},
        cutoff_order=3,
        secret_entity_names={"绝密反派"},
    )
    assert len(w_proj["facts"]) == 1 and w_proj["facts"][0]["value"] == "八文（第1章原价）"
    assert len(w_proj["knowledge"]) == 1 and w_proj["knowledge"][0]["id"] == "K-0001"
    assert "沈砚" in w_proj["knowledge"][0]["unknown_to"] and "沈砚" not in w_proj["knowledge"][0]["known_by"]
    assert len(w_proj["events"]) == 1 and w_proj["events"][0]["entity"] == "沈砚"
    assert "CNRY_AUTHOR_ONLY_SECRET" not in json.dumps(w_proj, ensure_ascii=False)
    assert "CNRY_SECRET_EVENT" not in json.dumps(w_proj, ensure_ascii=False)

    # Continuity with secret permission at ch 3 sees K-0002 (since_ch=1 <= 3) for POV audit, but NEVER K-0003 (since_ch=8 > 3)!
    c_proj = project_three_ledgers_for_view(
        raw_ledgers,
        role="continuity",
        actions={"read", "secret"},
        cutoff_order=3,
        secret_entity_names={"绝密反派"},
    )
    assert {k["id"] for k in c_proj["knowledge"]} == {"K-0001", "K-0002"}
    assert "K-0003" not in {k["id"] for k in c_proj["knowledge"]}

    # Non-secret member even with role="author" NEVER sees author-only secrets or secret-entity events!
    ns_proj = project_three_ledgers_for_view(
        raw_ledgers,
        role="author",
        actions={"read"},
        cutoff_order=None,
        secret_entity_names={"绝密反派"},
    )
    assert "CNRY_AUTHOR_ONLY_SECRET" not in json.dumps(ns_proj, ensure_ascii=False)
    assert "CNRY_SECRET_EVENT" not in json.dumps(ns_proj, ensure_ascii=False)


def test_worker_continuity_trigger_matrix_and_route_candidate_hard_gate_veto():
    from ncc_data.creation.worker import Worker

    worker = Worker(
        factory=None,
        settings=SimpleNamespace(
            writer_model="w",
            judge_model="j",
            second_judge_model="",
            independent_continuity=False,
        ),
        provider=SimpleNamespace(),
    )

    # 1. _should_run_independent_continuity matrix
    def _row(ic=None):
        return SimpleNamespace(payload={"independent_continuity": ic} if ic is not None else {})

    # Non-chapter target never triggers prose continuity
    assert (
        worker._should_run_independent_continuity(
            _row(True), {"studio_review": {"independent_continuity": "always"}}, target_kind="character", cutoff_order=1, is_key_chapter=True, has_payoff=True
        )
        is False
    )
    # Default off preserves behavior invariance even on ch 1
    assert (
        worker._should_run_independent_continuity(
            _row(), {}, target_kind="chapter", cutoff_order=1, is_key_chapter=True, has_payoff=True
        )
        is False
    )
    # Auto mode enables on opening (<=3), key chapter, or payoff chapter, but NOT ordinary ch 5
    auto_cfg = {"studio_review": {"independent_continuity": "auto"}}
    assert worker._should_run_independent_continuity(_row(), auto_cfg, target_kind="chapter", cutoff_order=2, is_key_chapter=False, has_payoff=False) is True
    assert worker._should_run_independent_continuity(_row(), auto_cfg, target_kind="chapter", cutoff_order=5, is_key_chapter=True, has_payoff=False) is True
    assert worker._should_run_independent_continuity(_row(), auto_cfg, target_kind="chapter", cutoff_order=5, is_key_chapter=False, has_payoff=True) is True
    assert worker._should_run_independent_continuity(_row(), auto_cfg, target_kind="chapter", cutoff_order=5, is_key_chapter=False, has_payoff=False) is False
    # Explicit override always wins on chapter targets
    assert worker._should_run_independent_continuity(_row(True), {}, target_kind="chapter", cutoff_order=5, is_key_chapter=False, has_payoff=False) is True
    assert worker._should_run_independent_continuity(_row(False), {"studio_review": {"independent_continuity": "always"}}, target_kind="chapter", cutoff_order=1, is_key_chapter=True, has_payoff=True) is False

    # 2. route_candidate hard-gate veto: continuity=fail or continuity=unknown vetoes pulse 95.0 qualified!
    for cont_verdict, cont_hard, expected_state in (
        ("blocked", "fail", "waiting"),
        ("incomplete", "unknown", "waiting"),
        ("pass", "pass", "qualified"),
    ):
        row = SimpleNamespace(state="running", payload={"max_revisions": 0})
        progress = {"revisions": 0, "stage": "judge"}
        result = {
            "candidates": [
                {
                    "text": "第四章正文。",
                    "evaluation": {"score": "95.0", "verdict": "qualified", "report": {"hard": "pass"}},
                    "continuity_evaluation": {"verdict": cont_verdict, "report": {"hard": cont_hard}},
                }
            ]
        }
        worker.route_candidate(row, progress, result)
        assert row.state == expected_state, (cont_verdict, cont_hard, row.state)


@pytest.mark.asyncio
async def test_accept_task_continuity_hard_gate_veto_and_dual_assessment_archive(monkeypatch):
    from ncc_data.creation import worker_stages
    from ncc_data.persistence.models import Assessment
    from ncc_shared.serialization import digest

    prose = "第四章完整正文，沈砚按剑静候。"
    prose_sha = digest(prose)

    async def _run_case(*, cont_verdict: str, cont_hard: str, cont_sha: str = prose_sha, automatic: bool = True):
        pulse_id = "asmt-pulse"
        cont_id = "asmt-cont"
        pulse_row = Assessment(
            id=pulse_id,
            scope_id="sc-1",
            actor_id="u-1",
            entity_id="ch-4",
            content_hash=prose_sha,
            dependency_version=1,
            scheme="P1",
            policy_hash=POLICY_HASH,
            evaluator="chat:mock-judge",
            report={"score": "95.0", "verdict": "qualified", "job_id": "job-1"},
            score=95,
            verdict="qualified",
        )
        cont_row = Assessment(
            id=cont_id,
            scope_id="sc-1",
            actor_id="u-1",
            entity_id="ch-4",
            content_hash=cont_sha,
            dependency_version=1,
            scheme="continuity",
            policy_hash=POLICY_HASH,
            evaluator="chat:mock-judge",
            report={"verdict": cont_verdict, "report": {"hard": cont_hard}, "job_id": "job-1"},
            score=None,
            verdict=cont_verdict,
        )
        added: list = []

        class _FakeDB:
            async def get(self, model, pk):
                if model is Assessment:
                    return {pulse_id: pulse_row, cont_id: cont_row}.get(pk)
                return None

            def add(self, obj):
                added.append(obj)

        job_row = SimpleNamespace(
            id="job-1",
            scope_id="sc-1",
            actor_id="u-1",
            kind="creation",
            state="qualified" if cont_verdict == "pass" else "waiting",
            payload={
                "mode": "create",
                "scheme": "P1",
                "kind": "chapter",
                "name": "第四章",
                "entity_id": "ch-4",
                "expected": "sc-1:1",
                "base_version": 1,
                "policy_hash": POLICY_HASH,
                "requires_secret": False,
                "delegation_id": "del-1",
                "independent_continuity": True,
            },
            result={
                "plan_valid": True,
                "selected": 0,
                "packet": {"entity_ids": ["ch-4"]},
                "candidates": [
                    {
                        "text": prose,
                        "data": {},
                        "claims": [],
                        "hash": prose_sha,
                        "scheme": "P1",
                        "assessment_id": pulse_id,
                        "evaluation": {"score": "95.0", "verdict": "qualified", "report": {"hard": "pass"}},
                        "continuity_assessment_id": cont_id,
                        "continuity_evaluation": {"verdict": cont_verdict, "report": {"hard": cont_hard}},
                    }
                ],
            },
            updated_at=None,
        )
        scope = SimpleNamespace(id="sc-1", version=1, owner_id="u-1", config={})
        deleg = SimpleNamespace(id="del-1", remaining=3, authorization={"note": "trial"})

        class _FakeSvc:
            db = _FakeDB()
            actor = SimpleNamespace(id="u-1")

            async def job(self, scope_id, job_id, action="read", lock=False):
                return job_row

            async def entity(self, scope_id, entity_id):
                return {"id": "ch-4", "kind": "chapter", "data": {"key_chapter": False}, "version": "sc-1:1", "text": "旧稿"}

            async def create_change(self, scope_id, change_in):
                return {"id": "chg-1"}

            async def adopt(self, scope_id, chg_id, key, receipt_extra=None):
                return {"version": 2, "entity_id": "ch-4"}

        async def _fake_authorize(db, actor, sid, action, lock=False):
            return scope, {"read", "edit", "adopt", "assess", "secret"}

        async def _fake_audit(service, sc, acts, row, check_drift=True):
            return {
                "legacy_unverified": False,
                "same_scope_secret_denied": False,
                "has_cross_scope_revocation": False,
                "drifted_code": None,
                "drifted_detail": None,
            }

        async def _fake_deleg(service, sc, did, eid, schemes):
            return deleg, "author_trial"

        async def _fake_vols(service, sc):
            return [], [{"id": f"ch-{i}", "book_order": i} for i in range(1, 5)]

        monkeypatch.setattr(worker_stages, "authorize", _fake_authorize)
        monkeypatch.setattr(worker_stages, "audit_creation_job", _fake_audit)
        monkeypatch.setattr(worker_stages, "checked_delegation", _fake_deleg)
        monkeypatch.setattr(worker_stages, "_scope_volumes_and_chapters", _fake_vols)

        receipt = await worker_stages.accept_task(_FakeSvc(), "sc-1", "job-1", "k-1", automatic=automatic)
        return receipt, added, job_row

    # 1) continuity=fail + pulse=95 -> hard_gate (both automatic & manual)
    for auto in (True, False):
        with pytest.raises(DomainError) as exc:
            await _run_case(cont_verdict="blocked", cont_hard="fail", automatic=auto)
        assert exc.value.code == "hard_gate" and exc.value.status == 409

    # 2) continuity=unknown + pulse=95 -> hard_gate (both automatic & manual)
    for auto in (True, False):
        with pytest.raises(DomainError) as exc:
            await _run_case(cont_verdict="incomplete", cont_hard="unknown", automatic=auto)
        assert exc.value.code == "hard_gate" and exc.value.status == 409

    # 3) stale continuity content_hash (64-char SHA mismatch) -> hard_gate
    with pytest.raises(DomainError) as exc_stale:
        await _run_case(cont_verdict="pass", cont_hard="pass", cont_sha="0" * 64, automatic=True)
    assert exc_stale.value.code == "hard_gate" and exc_stale.value.status == 409

    # 4) continuity=pass + pulse=95 -> succeeds and archives BOTH continuity & P1 Assessments!
    receipt, added, job_row = await _run_case(cont_verdict="pass", cont_hard="pass", automatic=True)
    assert receipt["version"] == 2
    assert job_row.state == "applied"
    archived_schemes = {obj.scheme for obj in added if isinstance(obj, Assessment)}
    assert archived_schemes == {"continuity", "P1"}


def test_c01_three_ledgers_fail_closed_when_restricted_role_lacks_cutoff():
    from ncc_data.application.knowledge.workspace_sync import (
        EVENTS_PATH,
        FACTS_PATH,
        KNOWLEDGE_PATH,
        project_three_ledgers_for_view,
    )

    raw_ledgers = {
        FACTS_PATH: json.dumps({"facts": {"米价": {"value": "五十文", "ch": 5, "source": "ch5"}}}, ensure_ascii=False),
        KNOWLEDGE_PATH: json.dumps(
            {"items": [{"id": "K-1", "fact": "未来线索", "since_ch": 5, "known_by": ["读者"], "unknown_to": []}]},
            ensure_ascii=False,
        ),
        EVENTS_PATH: json.dumps(
            {"events": [{"entity": "沈砚", "chapter": 5, "attribute": "境界", "old": "一", "new": "二"}]},
            ensure_ascii=False,
        ),
    }
    for restricted_role in ("writer", "reader", "continuity"):
        proj = project_three_ledgers_for_view(
            raw_ledgers, role=restricted_role, actions={"read", "secret"}, cutoff_order=None
        )
        assert proj["facts"] == []
        assert proj["knowledge"] == []
        assert proj["events"] == []
        assert proj["cutoff_order"] is None

    # Author unrestricted view with cutoff_order=None still sees full ledgers
    author_proj = project_three_ledgers_for_view(
        raw_ledgers, role="author", actions={"read", "secret"}, cutoff_order=None
    )
    assert len(author_proj["facts"]) == 1
    assert len(author_proj["knowledge"]) == 1
    assert len(author_proj["events"]) == 1


def test_m01_scope_config_digest_and_stale_studio_book_guard():
    from ncc_data.application.knowledge.workspace_sync import (
        canonical_founding_digest,
        canonical_plight_digest,
        canonical_units_digest,
        record_studio_book_guard,
    )
    from ncc_data.creation.worker_stages import creation_scope_config_digest

    cfg_base = {
        "founding": {"soul_question": "何为正道？", "contract_main": "权谋"},
        "studio_market": {"playbook_id": "urban-system"},
        "studio_plight": {"current": {"overhead": "封城令", "since_ch": 1}, "history": []},
        "studio_units": [{"id": "U1", "start": 1, "title": "破局"}],
        "studio_review": {"independent_continuity": "off"},
    }
    d0 = creation_scope_config_digest(cfg_base)
    assert d0 == creation_scope_config_digest({**cfg_base, "unrelated_key": "ignored"})
    assert creation_scope_config_digest({**cfg_base, "studio_review": {"independent_continuity": "always"}}) != d0
    assert (
        creation_scope_config_digest(
            {**cfg_base, "studio_plight": {"current": {"overhead": "追杀令", "since_ch": 1}, "history": []}}
        )
        != d0
    )

    # Studio book guard tracks pre-edit digests for stale CLI push detection
    p0 = {"current": {"overhead": "旧困境", "since_ch": 1}, "history": []}
    p1 = {"current": {"overhead": "新困境", "since_ch": 1}, "history": []}
    p2 = {"current": {"overhead": "CLI最新困境", "since_ch": 1}, "history": []}
    d_p0 = canonical_plight_digest(p0)
    d_p1 = canonical_plight_digest(p1)
    d_p2 = canonical_plight_digest(p2)
    cfg: dict = {}
    record_studio_book_guard(cfg, "plight", d_p0, d_p1)
    assert d_p0 in cfg["_studio_book_guard"]["plight"]["stale"]
    assert d_p1 not in cfg["_studio_book_guard"]["plight"]["stale"]
    assert d_p2 not in cfg["_studio_book_guard"]["plight"]["stale"]

    # Units and founding canonical digests are deterministic and sensitive to edits
    assert canonical_units_digest([{"id": "U1", "start": 1, "title": "甲"}]) != canonical_units_digest(
        [{"id": "U1", "start": 1, "title": "乙"}]
    )
    assert canonical_founding_digest({"soul_question": "甲"}) != canonical_founding_digest({"soul_question": "乙"})


def test_m02_reconcile_plight_and_units_rebinds_edited_chapter_anchors():
    from ncc_data.application.knowledge.workspace_sync import (
        project_plight_for_view,
        project_units_for_view,
        reconcile_studio_plight,
        reconcile_studio_units,
    )

    book_orders = {"ch-1": 1, "ch-2": 2, "ch-3": 3, "ch-5": 5}
    # Author edits since_ch from 3 -> 5 while UI payload still carries stale since_chapter_id="ch-3"
    rec_plight = reconcile_studio_plight(
        {
            "current": {
                "overhead": "钦差封锁",
                "since_ch": 5,
                "since_chapter_id": "ch-3",
            },
            "history": [{"overhead": "县衙征税", "since_ch": 1}],
        },
        book_orders=book_orders,
    )
    assert rec_plight["current"]["since_ch"] == 5
    assert rec_plight["current"]["since_chapter_id"] == "ch-5"
    assert rec_plight["history"][0]["since_chapter_id"] == "ch-1"
    proj_p = project_plight_for_view(rec_plight, role="author", book_orders=book_orders)
    assert proj_p["current"]["since_ch"] == 5

    # Studio-created unit without start_chapter_id / studio_id gets auto-bound, and edited start rebinds!
    rec_units = reconcile_studio_units(
        "scope-1",
        [
            {"id": "U1", "start": 2, "title": "自动绑锚"},
            {"id": "U2", "start": 5, "start_chapter_id": "ch-3", "title": "手改章号重绑"},
        ],
        existing_units=[],
        book_orders=book_orders,
    )
    assert rec_units[0]["studio_id"]
    assert rec_units[0]["start_chapter_id"] == "ch-2"
    assert rec_units[1]["start"] == 5
    assert rec_units[1]["start_chapter_id"] == "ch-5"
    # After reorder where ch-2 moves to order 4, U1 tracks its anchor dynamically
    reordered_orders = {"ch-1": 1, "ch-3": 2, "ch-5": 3, "ch-2": 4}
    proj_u = project_units_for_view(rec_units, role="author", book_orders=reordered_orders)
    assert proj_u[0]["start"] == 4
    assert proj_u[1]["start"] == 3


def test_m03_secret_entity_name_suffix_stripping_hides_public_name_events():
    from ncc_data.application.knowledge.workspace_sync import (
        EVENTS_PATH,
        expand_secret_entity_names,
        project_three_ledgers_for_view,
    )

    expanded = expand_secret_entity_names({"周衡（秘密：叛军内应）", "暗卫 // 作者秘密：影阁"})
    assert {"周衡", "周衡（秘密：叛军内应）", "暗卫"} <= expanded

    raw_ledgers = {
        EVENTS_PATH: json.dumps(
            {
                "events": [
                    {"entity": "沈砚", "chapter": 1, "attribute": "位置", "old": "城外", "new": "入城"},
                    {"entity": "周衡", "chapter": 1, "attribute": "密谋", "old": "", "new": "CNRY_ZHOU_SECRET"},
                ]
            },
            ensure_ascii=False,
        )
    }
    w_proj = project_three_ledgers_for_view(
        raw_ledgers,
        role="writer",
        actions={"read", "secret"},
        cutoff_order=2,
        secret_entity_names={"周衡（秘密：叛军内应）"},
    )
    assert [e["entity"] for e in w_proj["events"]] == ["沈砚"]
    assert "CNRY_ZHOU_SECRET" not in json.dumps(w_proj, ensure_ascii=False)

    ns_proj = project_three_ledgers_for_view(
        raw_ledgers,
        role="author",
        actions={"read"},
        cutoff_order=None,
        secret_entity_names={"周衡（秘密：叛军内应）"},
    )
    assert [e["entity"] for e in ns_proj["events"]] == ["沈砚"]


def test_m02_minor_domain_cards_matcher_and_stage_playbook_projection():
    from ncc_data.creation.isolation import sanitize_producer_guidance_for_stage
    from ncc_shared.capabilities import match_domain_cards_for_role

    corpus = "边军奇谋断粮道与守城之战，同时打破资源垄断重构经济与朝堂政治格局。"
    outliner_cards = match_domain_cards_for_role("outliner", corpus)
    cont_cards = match_domain_cards_for_role("continuity", corpus)
    assert len(outliner_cards) >= 2 and len(outliner_cards) <= 4
    assert "A08" in {c["id"] for c in outliner_cards}
    assert {c["id"] for c in outliner_cards} == {c["id"] for c in cont_cards}
    for forbidden_role in ("writer", "editor", "reader", "pulse"):
        assert match_domain_cards_for_role(forbidden_role, corpus) == []

    scope_cfg = {"studio_market": {"playbook_id": "xuanhuan-slow-longevity"}}
    plan_pg = sanitize_producer_guidance_for_stage({}, stage="plan", scope_config=scope_cfg)
    assert plan_pg is not None and "planner_only" in plan_pg["playbook"]
    assert "reviewer_only" in plan_pg["playbook"]
    assert plan_pg["playbook"]["poison_list"]

    cont_pg = sanitize_producer_guidance_for_stage({}, stage="judge_continuity", scope_config=scope_cfg)
    assert cont_pg is not None
    assert "reviewer_only" in cont_pg["playbook"]
    assert "planner_only" not in cont_pg["playbook"]

    write_pg = sanitize_producer_guidance_for_stage(
        {"playbook": {"id": "xuanhuan-slow-longevity", "name": "玄幻慢热长生流", "target_words_band": [3000, 4500]}},
        stage="write",
        scope_config=scope_cfg,
    )
    assert write_pg is not None
    assert set(write_pg["playbook"].keys()) == {"id", "name", "target_words_band"}
