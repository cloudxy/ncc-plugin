"""Slice 1b pure unit tests: stage whitelist serialization, pre-send byte gate, selection merge, and gateway guard."""

from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest

from ncc_data.creation.gateway import ChatProvider
from ncc_data.creation.isolation import (
    CAPABILITY_HASH,
    WRITER_GUARD_WORDS,
    check_selection_not_in_secret_zone,
    collect_isolation_canaries,
    filter_source_entity_for_stage,
    inline_secret_section_start,
    is_isolated_evaluation_verified,
    merge_selection_text,
    redact_assessment_report,
    redact_derived_job_result,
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
from ncc_data.domain.studio_catalog import market_playbook, producer_guidance
from ncc_shared.errors import DomainError
from ncc_shared.serialization import digest


def test_strip_inline_secret_sections_and_name_suffix():
    prose = "寒夜落雪，少年按剑而立。\n\n## 作者秘密\nCNRY_INLINE_SECRET 绝密后手不能给写手看"
    cleaned, stripped = strip_inline_secret_sections(prose)
    assert stripped is True
    assert cleaned == "寒夜落雪，少年按剑而立。"
    assert "CNRY_INLINE_SECRET" not in cleaned

    name, name_stripped = strip_name_secret_suffix("玄铁令牌（作者秘密：其实属于镇北王）")
    assert name_stripped is True
    assert name == "玄铁令牌"


def test_properties_and_current_data_stage_whitelist():
    props = {
        "pov": {"type": "text", "label": "视角"},
        "target_words": {"type": "integer", "label": "目标字数", "minimum": 0},
        "beat_outline": {"type": "text", "label": "细纲"},
        "secret_note": {"type": "text", "label": "作者秘密", "secret": True, "default": "CNRY_SECRET_PROP"},
    }
    w_props = sanitize_properties_for_stage(props, stage="write")
    assert "pov" in w_props and "target_words" in w_props
    assert "secret_note" not in w_props
    assert "CNRY_SECRET_PROP" not in json.dumps(w_props, ensure_ascii=False)

    w_data = sanitize_current_data_for_stage(
        {
            "pov": "沈砚",
            "target_words": 3200,
            "beat_outline": "不应该留在写手 current_data",
            "secret_note": "CNRY_SECRET_PROP",
        },
        props,
        stage="write",
        target_kind="chapter",
    )
    assert w_data == {"pov": "沈砚", "target_words": 3200}


def test_producer_guidance_strips_poison_and_pitfalls_for_writer_and_keeps_for_planner():
    pb = market_playbook("xuanhuan-slow-longevity")
    assert pb is not None
    scope_cfg = {
        "studio_founding": {
            "soul_question": "CNRY_SOUL_QUESTION_秘密书魂",
            "poison_lines": ["CNRY_POISON_LIST"],
            "style_anchor": "短句冷峻，白描克制。",
        },
        "studio_market": {
            "playbook_id": pb["id"],
            "poison_notes": ["CNRY_POISON_MARKET"],
            "direction_note": "前三章稳扎稳打",
        },
    }
    raw_pg = producer_guidance(
        {
            "builtin_commons_ids": ["routine-choice-cost"],
            "market_playbook_id": pb["id"],
            "guidance": "突出代价感\n## 作者秘密\nCNRY_INLINE_SECRET",
            "beat_outline": "雨夜对峙",
        },
        scope_cfg,
    )

    plan_pg = sanitize_producer_guidance_for_stage(raw_pg, stage="plan", scope_config=scope_cfg)
    assert plan_pg is not None
    assert "CNRY_POISON_LIST" in json.dumps(plan_pg, ensure_ascii=False)
    assert plan_pg["playbook"]["poison_list"]
    assert plan_pg["cards"][0]["pitfalls"]

    write_pg = sanitize_producer_guidance_for_stage(raw_pg, stage="write", scope_config=scope_cfg)
    assert write_pg is not None
    serialized = json.dumps(write_pg, ensure_ascii=False)
    assert "CNRY_POISON_LIST" not in serialized
    assert "CNRY_POISON_MARKET" not in serialized
    assert "CNRY_SOUL_QUESTION_秘密书魂" not in serialized
    assert "CNRY_INLINE_SECRET" not in serialized
    assert "poison_list" not in serialized
    assert "midgame_trap" not in serialized
    assert "pitfalls" not in serialized
    assert write_pg["cards"][0]["structure"]
    assert write_pg["cards"][0]["ai_prompt_hint"]
    assert write_pg["style_anchor"] == "短句冷峻，白描克制。"


def test_revision_directives_strip_scores_thresholds_and_guard_words():
    directives = sanitize_revision_directives(
        suggestions=[
            "P1: 3.5分 未达阈值85分，chat:deepseek-judge 判定存在critical硬伤：补强雨夜动机",
            "可判定率不足，按审稿清单扣分，删去重复铺垫",
        ],
        observations=[
            {"severity": "major", "quote": "他突然赢了", "reason": "评分扣分点：缺乏代价铺垫"}
        ],
    )
    dumped = json.dumps(directives, ensure_ascii=False)
    for word in WRITER_GUARD_WORDS:
        assert word not in dumped, (word, dumped)
    assert "chat:deepseek-judge" not in dumped
    assert "3.5" not in dumped
    assert "85" not in dumped
    assert any(d["quote"] == "他突然赢了" and "缺乏代价铺垫" in d["action"] for d in directives)
    assert any("补强雨夜动机" in d["action"] for d in directives)


def test_pre_send_byte_gate_blocks_canaries_and_allows_explicit_chapter_reveal():
    ch1, ch5, ch10 = "ch-1", "ch-5", "ch-10"
    orders = {ch1: 1, ch5: 5, ch10: 10}
    written = {ch1, ch5}
    foreshadows = [
        {
            "id": "fs-reveal-now",
            "name": "FS-0001 · 焦痕铜片",
            "deleted": False,
            "data": {
                "note": "FS-0001",
                "status": "推进中",
                "plan_state": "planted",
                "planted_chapter": 1,
                "planted_chapter_id": ch1,
                "expected_chapter": 5,
                "payoff_chapters": [ch5],
                "secret_note": "CNRY_TRUTH_REVEAL_NOW",
            },
        },
        {
            "id": "fs-unrevealed",
            "name": "FS-0002 · 黑玉符",
            "deleted": False,
            "data": {
                "note": "FS-0002",
                "status": "已埋设",
                "plan_state": "planted",
                "planted_chapter": 1,
                "planted_chapter_id": ch1,
                "expected_chapter": 10,
                "secret_note": "CNRY_TRUTH_UNREVEALED",
            },
        },
    ]
    canaries = collect_isolation_canaries(
        foreshadow_entities=foreshadows,
        book_orders=orders,
        written_chapter_ids=written,
        cutoff_order=5,
        target_entity_id=ch5,
        target_plan_text="本章回收 FS-0001",
        scope_config={"studio_founding": {"poison_lines": ["CNRY_POISON_LIST"]}},
        future_outline_texts=["CNRY_FUTURE_OUTLINE"],
    )
    assert "fs-reveal-now" in canaries["allowed_reveal_ids"]
    assert "CNRY_TRUTH_REVEAL_NOW" not in canaries["unrevealed_truths"]
    assert "CNRY_TRUTH_UNREVEALED" in canaries["unrevealed_truths"]

    # Positive example: chapter 5 write packet carrying CNRY_TRUTH_REVEAL_NOW passes!
    audit = verify_outbound_bytes(
        "write",
        {"objective": "第5章揭晓：CNRY_TRUTH_REVEAL_NOW", "sources": []},
        canaries=canaries,
    )
    assert audit["blocked"] is False

    # Negative examples: each forbidden canary blocks fail-closed without echoing the secret!
    for bad_payload, secret_marker in [
        ({"scene_plan": "意外混入 CNRY_TRUTH_UNREVEALED"}, "CNRY_TRUTH_UNREVEALED"),
        ({"guidance": "避免 CNRY_POISON_LIST"}, "CNRY_POISON_LIST"),
        ({"current": "正文\n## 作者秘密\nCNRY_INLINE_SECRET"}, "CNRY_INLINE_SECRET"),
        ({"revision_notes": ["达到评分阈值 CNRY_SCORE_THRESHOLD"]}, "CNRY_SCORE_THRESHOLD"),
        ({"sources": [{"text": "包含 CNRY_FUTURE_OUTLINE"}]}, "CNRY_FUTURE_OUTLINE"),
    ]:
        with pytest.raises(DomainError) as exc_info:
            verify_outbound_bytes("write", bad_payload, canaries=canaries)
        assert exc_info.value.code == "outbound_isolation_blocked"
        assert exc_info.value.status == 409
        assert secret_marker not in exc_info.value.detail

    # Judge (continuity/pulse) also blocks CNRY_FUTURE_OUTLINE
    with pytest.raises(DomainError) as exc_judge:
        verify_outbound_bytes("judge", {"sources": ["CNRY_FUTURE_OUTLINE"]}, canaries=canaries)
    assert exc_judge.value.code == "outbound_isolation_blocked"


def test_selection_baseline_verification_and_lossless_merge():
    original = "前段文字。\n目标旧段落。\n后段文字。"
    start = original.index("目标旧段落。")
    end = start + len("目标旧段落。")
    c_hash = digest(original)
    s_hash = digest(original[start:end])

    seg = verify_selection_baseline(
        original,
        expected_content_hash=c_hash,
        selection_start=start,
        selection_end=end,
        expected_selection_sha256=s_hash,
    )
    assert seg == "目标旧段落。"

    merged = merge_selection_text(
        original,
        "全新精修段落！",
        expected_content_hash=c_hash,
        selection_start=start,
        selection_end=end,
        expected_selection_sha256=s_hash,
    )
    assert merged == "前段文字。\n全新精修段落！\n后段文字。"

    # Tampered original fails closed with 409 selection_baseline_corrupted
    with pytest.raises(DomainError) as exc:
        merge_selection_text(
            original + "漂移",
            "新段落",
            expected_content_hash=c_hash,
            selection_start=start,
            selection_end=end,
            expected_selection_sha256=s_hash,
        )
    assert exc.value.code == "selection_baseline_corrupted"
    assert exc.value.status == 409


def test_filter_source_entity_blocks_outlines_future_chapters_and_unplanted_foreshadows():
    ch1, ch5 = "ch-1", "ch-5"
    orders = {ch1: 1, ch5: 5}
    written = {ch1}

    # Outline blocked for chapter write/judge
    assert (
        filter_source_entity_for_stage(
            {"id": "out-1", "kind": "outline", "name": "总纲", "text": "CNRY_FUTURE_OUTLINE"},
            stage="write",
            target_kind="chapter",
            cutoff_order=1,
            book_orders=orders,
            written_chapter_ids=written,
        )
        is None
    )
    assert (
        filter_source_entity_for_stage(
            {"id": "out-1", "kind": "大纲", "name": "卷纲", "text": "CNRY_FUTURE_OUTLINE"},
            stage="judge",
            target_kind="chapter",
            cutoff_order=1,
            book_orders=orders,
            written_chapter_ids=written,
        )
        is None
    )
    # Non-chapter target (character) does NOT apply chapter cutoff filtering
    char_res = filter_source_entity_for_stage(
        {"id": "out-1", "kind": "outline", "name": "总纲", "text": "公开大纲"},
        stage="write",
        target_kind="character",
        cutoff_order=None,
        book_orders=orders,
        written_chapter_ids=written,
    )
    assert char_res is not None

    # Secret entity always blocked in write
    assert (
        filter_source_entity_for_stage(
            {"id": "s-1", "kind": "character", "name": "幕后黑手", "text": "秘密", "secret": True},
            stage="write",
            target_kind="character",
            cutoff_order=None,
            book_orders=orders,
            written_chapter_ids=written,
        )
        is None
    )


def test_redact_derived_job_result_strips_all_derived_fields():
    raw = {
        "plan": {"text": "含 CNRY_REVOKED_COMMONS 的细纲"},
        "draft": {"text": "含 CNRY_REVOKED_COMMONS 的草稿"},
        "candidates": [
            {
                "text": "含 CNRY_REVOKED_COMMONS 的候选正文",
                "evaluation": {"score": "90.0", "report": {"summary": "引文 CNRY_REVOKED_COMMONS"}},
                "hash": "abc",
            }
        ],
        "error": {"code": "model_output", "detail": "错误里提到了 CNRY_REVOKED_COMMONS"},
    }
    redacted = redact_derived_job_result(raw, clipped_source_ids=["ext-1"])
    dumped = json.dumps(redacted, ensure_ascii=False)
    assert "CNRY_REVOKED_COMMONS" not in dumped
    assert redacted["derived_redacted"] is True
    assert redacted["clipped_source_ids"] == ["ext-1"]
    assert redacted["candidates"][0]["redacted"] is True


@pytest.mark.asyncio
async def test_gateway_direct_call_enforces_outbound_byte_gate():
    called = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    settings = SimpleNamespace(
        model_url="https://gateway.example.com/v1",
        model_key="sk-test",
        writer_model="writer-m",
        judge_model="judge-m",
        second_judge_model="",
        model_timeout=5.0,
    )
    provider = ChatProvider(settings, transport=httpx.MockTransport(handler))
    with pytest.raises(DomainError) as exc:
        await provider.call("write", {"objective": "写一章", "notes": "检查评分阈值"}, 24000)
    assert exc.value.code == "outbound_isolation_blocked"
    assert called is False


def test_verify_outbound_bytes_blocks_json_escaped_quotes_and_newlines():
    quoted_multiline_truth = '掌柜低声："魔尊封印就在地窖"\n第三夜必启封\\秘印'
    quoted_poison = '毒点："强行降智"\n第二行禁区'
    quoted_soul = '书魂："谁有资格裁决"\n绝不妥协'
    quoted_future = '卷二大纲："主角假死脱身"\n后续反转'
    canaries = {
        "unrevealed_truths": [quoted_multiline_truth],
        "poison_lines": [quoted_poison],
        "soul_lines": [quoted_soul],
        "future_markers": [quoted_future],
        "allowed_reveal_ids": [],
    }
    # Verify json.dumps really escapes quotes/newlines so naive `needle in payload_text` would have missed it!
    for label, packet, secret in [
        ("truth", {"current": f"正文里混入{quoted_multiline_truth}结尾"}, quoted_multiline_truth),
        ("poison", {"guidance": f"提醒：{quoted_poison}"}, quoted_poison),
        ("soul", {"objective": f"引用：{quoted_soul}"}, quoted_soul),
        ("future", {"sources": [{"text": f"提前提及：{quoted_future}"}]}, quoted_future),
    ]:
        dumped = json.dumps(packet, ensure_ascii=False)
        assert secret not in dumped, f"{label} should be JSON-escaped in raw payload"
        with pytest.raises(DomainError) as exc:
            verify_outbound_bytes("write", packet, canaries=canaries)
        assert exc.value.code == "outbound_isolation_blocked"
        assert exc.value.status == 409
        assert secret not in exc.value.detail
        assert "魔尊封印" not in exc.value.detail

    # Also verify judge catches JSON-escaped multi-line future outline marker
    with pytest.raises(DomainError) as exc_j:
        verify_outbound_bytes("judge", {"sources": [f"前情：{quoted_future}"]}, canaries=canaries)
    assert exc_j.value.code == "outbound_isolation_blocked"


def test_selection_secret_zone_guard_and_candidate_boundary_verification():
    full_text = "公开首段。\n待修公开中段。\n公开尾段。\n\n## 作者秘密\n无伏笔标记的纯作者秘密正文。"
    secret_start = inline_secret_section_start(full_text)
    assert secret_start is not None

    # 1) Public middle paragraph is allowed and lossless merge preserves untouched suffix including secret block
    pub_start = full_text.index("待修公开中段。")
    pub_end = pub_start + len("待修公开中段。")
    check_selection_not_in_secret_zone(full_text, pub_start, pub_end)
    c_hash = digest(full_text)
    s_hash = digest(full_text[pub_start:pub_end])
    merged = merge_selection_text(
        full_text,
        "精修后的公开中段。",
        expected_content_hash=c_hash,
        selection_start=pub_start,
        selection_end=pub_end,
        expected_selection_sha256=s_hash,
    )
    assert merged.startswith("公开首段。\n精修后的公开中段。\n公开尾段。")
    assert merged.endswith("## 作者秘密\n无伏笔标记的纯作者秘密正文。")

    # 2) Selection strictly inside secret body (without heading!) MUST fail closed
    sec_body_start = full_text.index("无伏笔标记")
    sec_body_end = sec_body_start + len("无伏笔标记的纯作者秘密")
    with pytest.raises(DomainError) as exc_in:
        check_selection_not_in_secret_zone(full_text, sec_body_start, sec_body_end)
    assert exc_in.value.code == "selection_in_secret_section"
    assert exc_in.value.status == 409

    # 3) Selection crossing boundary into secret heading/body MUST fail closed
    with pytest.raises(DomainError) as exc_cross:
        check_selection_not_in_secret_zone(full_text, full_text.index("公开尾段。"), sec_body_end)
    assert exc_cross.value.code == "selection_in_secret_section"

    # 4) Old candidate revision check: valid candidate extracts cleanly; tampered suffix or injected secret heading blocks!
    assert (
        verify_candidate_selection_slice(
            full_text, merged, selection_start=pub_start, selection_end=pub_end
        )
        == "精修后的公开中段。"
    )
    bad_cand_suffix = "公开首段。\n精修后的公开中段。\n篡改了尾段"
    with pytest.raises(DomainError) as exc_bad:
        verify_candidate_selection_slice(
            full_text, bad_cand_suffix, selection_start=pub_start, selection_end=pub_end
        )
    assert exc_bad.value.code == "selection_baseline_corrupted"

    bad_cand_secret = full_text[:pub_start] + "改写\n## 作者秘密\n偷渡" + full_text[pub_end:]
    with pytest.raises(DomainError) as exc_sec:
        verify_candidate_selection_slice(
            full_text, bad_cand_secret, selection_start=pub_start, selection_end=pub_end
        )
    assert exc_sec.value.code == "selection_in_secret_section"


def test_redact_assessment_report_strips_sensitive_evaluation_content():
    raw = {
        "score": "90.0",
        "verdict": "qualified",
        "requires_secret": False,
        "report": {
            "summary": "包含 CNRY_SECRET_QUOTE 的评审摘要",
            "suggestions": ["建议参考 CNRY_SECRET_QUOTE"],
            "observations": [{"severity": "minor", "quote": "CNRY_SECRET_QUOTE", "reason": "依据"}],
        },
        "dimensions": {"P1": {"score": 4.5, "evidence": ["CNRY_SECRET_QUOTE"], "reason": "充分"}},
    }
    redacted = redact_assessment_report(raw, reason="source_revoked", clipped_source_ids=["ext-1"])
    dumped = json.dumps(redacted, ensure_ascii=False)
    assert "CNRY_SECRET_QUOTE" not in dumped
    assert redacted["redacted"] is True
    assert redacted["derived_redacted"] is True
    assert redacted["reason"] == "source_revoked"
    assert "verdict" not in redacted
    assert "score" not in redacted
    assert redacted["clipped_source_ids"] == ["ext-1"]


def test_judge_stage_strips_inline_secret_sections_and_byte_gate_blocks_secret_heading():
    ent = {
        "id": "ch-1",
        "kind": "chapter",
        "name": "第一章（作者秘密：幕后真相）",
        "text": "第一章可见正文。\n\n## 作者秘密\nCNRY_JUDGE_INLINE_SECRET 审稿也不可见",
        "data": {"note": "公开备注\n## 作者秘密\n内部隐藏"},
    }
    filtered = filter_source_entity_for_stage(
        ent,
        stage="judge",
        target_kind="chapter",
        cutoff_order=2,
        book_orders={"ch-1": 1, "ch-2": 2},
        written_chapter_ids={"ch-1"},
    )
    assert filtered is not None
    assert filtered["name"] == "第一章"
    assert "CNRY_JUDGE_INLINE_SECRET" not in filtered["text"]
    assert "作者秘密" not in filtered["text"]
    assert "内部隐藏" not in filtered["data"]["note"]

    with pytest.raises(DomainError) as exc:
        verify_outbound_bytes("judge", {"sources": ["前章可见。\n\n## 作者秘密\n偷渡内容"]})
    assert exc.value.code == "outbound_isolation_blocked"

    dirs = sanitize_revision_directives(
        ["请补强节奏\n## 作者秘密\n不可外泄"],
        [{"quote": "公开引文\n## 作者秘密\n不可外泄", "reason": "补强动作"}],
    )
    dumped = json.dumps(dirs, ensure_ascii=False)
    assert "不可外泄" not in dumped
    assert "作者秘密" not in dumped


def test_public_common_sentence_sharing_phrase_with_secret_block_is_not_blocked():
    """Regression for Codex workflow audit #1: common everyday phrases inside `## 作者秘密`
    must NEVER false-positive block a public draft that independently uses the same phrase.
    """
    raw_ch1 = (
        "渡口残灯未灭，寒风卷雪。\n\n"
        "## 作者秘密\n"
        "明天一早就出发。\n"
        "暗桩真身其实是边城主簿周衡。"
    )
    visible_ch1, stripped = strip_inline_secret_sections(raw_ch1)
    assert stripped is True
    assert "明天一早就出发。" not in visible_ch1
    assert "周衡" not in visible_ch1

    public_draft = "沈砚收起行囊，对同伴低声道：「明天一早就出发。」"
    canaries = collect_isolation_canaries(
        foreshadow_entities=[],
        book_orders={"ch-1": 1, "ch-2": 2},
        written_chapter_ids={"ch-1"},
        cutoff_order=2,
    )
    for stage in ("write", "judge", "revise", "judge_revision"):
        res = verify_outbound_bytes(
            stage,
            {"content": public_draft, "sources": [visible_ch1]},
            canaries=canaries,
        )
        assert res["blocked"] is False

    # Provenance stamp verification helper for isolated evaluations
    legacy_eval = {"verdict": "revise", "score": 3.5, "report": {"suggestions": ["补充周衡动机"]}}
    assert is_isolated_evaluation_verified(legacy_eval) is False
    stamped = stamp_isolated_evaluation(legacy_eval, sources_digest=digest([visible_ch1]))
    assert stamped["isolation_capability_hash"] == CAPABILITY_HASH
    assert is_isolated_evaluation_verified(stamped, expected_sources_digest=digest([visible_ch1])) is True
    assert is_isolated_evaluation_verified(stamped, expected_sources_digest=digest(["other"])) is False
