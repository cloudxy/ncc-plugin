"""Unit tests for storytelling spine upgrade (S1–S5): 6 storytelling exemplars and compiled stage prompts."""

from __future__ import annotations

import json
import re

from ncc_shared.capabilities import CAPABILITIES, WRITER_GUARD_WORDS
from ncc_shared.craft import CraftEngine


def test_storytelling_exemplars_ex37_to_ex42_and_iron_rule_9():
    engine = CraftEngine()
    assert engine.stats()["prose_exemplars"] == 42

    all_exs = engine.query_prose_exemplars("", role="writer", top_k=42)
    by_id = {ex["id"]: ex for ex in all_exs}
    for num in range(37, 43):
        ex_id = f"EX-{num:02d}"
        assert ex_id in by_id, f"missing {ex_id}"
        item = by_id[ex_id]
        assert "reviewer_only" not in item
        blob = json.dumps(item.get("writer_safe") or {}, ensure_ascii=False)
        for word in WRITER_GUARD_WORDS:
            assert not re.search(re.escape(word), blob, flags=re.IGNORECASE), f"{ex_id} leaked {word}"

    # Verify targeted retrieval hits the new storytelling exemplars
    for hint, expected_id in (
        ("灵堂 陌生人 勾魂", "EX-37"),
        ("黑皮手套 卖关子", "EX-38"),
        ("压弹簧 明退暗扣", "EX-39"),
        ("废牌 翻旧账 拔萝卜带泥", "EX-40"),
        ("喜酒 席面 杀机", "EX-41"),
        ("说书腔调 人间真细节", "EX-42"),
    ):
        hits = engine.query_prose_exemplars(hint, role="writer", top_k=3)
        assert any(h["id"] == expected_id for h in hits), f"hint {hint!r} did not hit {expected_id}: {[h['id'] for h in hits]}"

    # Reader isolation remains intact
    assert engine.query_prose_exemplars("喜酒 杀机", role="reader", top_k=3) == []


def test_compiled_stage_prompts_embed_storytelling_spine_and_writer_isolation():
    prompts = CAPABILITIES["stage_prompts"]
    assert "讲戏脉络" in prompts["plan"]
    assert "翻旧账" in prompts["plan"]

    assert "老主编听故事五道生死问" in prompts["judge_plan"]
    assert "和稀泥" in prompts["judge_plan"]

    assert "说书腔调" in prompts["write"]
    assert "讲戏脉络" in prompts["write"]
    for word in WRITER_GUARD_WORDS:
        assert not re.search(re.escape(word), prompts["write"], flags=re.IGNORECASE), f"write prompt leaked {word}"
        assert not re.search(re.escape(word), prompts["revise"], flags=re.IGNORECASE), f"revise prompt leaked {word}"
