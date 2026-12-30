"""Unit tests for narrative mastery substrate, 3D routing, exemplars, and 4 micro-craft mechanical detectors."""

from __future__ import annotations

import json
import re

from ncc_data.domain.studio_catalog import catalog_payload
from ncc_shared.capabilities import CAPABILITIES, WRITER_GUARD_WORDS
from ncc_shared.craft import CraftEngine
from ncc_shared.quality.mechanical import deep_syntax_findings, han_count


def test_narrative_substrate_and_24_exemplars_iron_rule_9_clean():
    engine = CraftEngine()
    stats = engine.stats()
    assert stats["macro_containers"] == 6
    assert stats["genre_grammars"] == 5
    assert stats["platform_envelopes"] == 4
    assert stats["pacing_gears"] == 5
    assert stats["classical_knives"] == 12
    assert stats["micro_laws"] == 9
    assert stats["turn_taking_tactics"] == 7
    assert stats["transition_cuts"] == 6
    assert stats["aesthetic_registers"] == 8
    assert stats["polyphony_frameworks"] == 4
    assert stats["conjugate_topologies"] == 4
    assert stats["chronotopes"] == 6
    assert stats["prose_exemplars"] == 42

    # All 42 exemplars' writer_safe payloads must contain ZERO WRITER_GUARD_WORDS
    writer_exs = engine.query_prose_exemplars("", role="writer", top_k=42)
    assert len(writer_exs) == 42
    for ex in writer_exs:
        assert "reviewer_only" not in ex
        blob = json.dumps(ex.get("writer_safe") or {}, ensure_ascii=False)
        for word in WRITER_GUARD_WORDS:
            assert not re.search(re.escape(word), blob, flags=re.IGNORECASE), f"{ex['id']} leaked {word}"

    # Reader receives empty outputs everywhere
    assert engine.query_prose_exemplars("审讯", role="reader") == []
    assert engine.query_narrative_matrix("all", role="reader")["sections"] == {}
    assert engine.build_pov_filter({"name": "林晚", "desire": "保住老屋"}, role="reader") == []


def test_3d_orthogonal_narrative_routing_and_dual_grammar():
    engine = CraftEngine()
    # Zhihu / short story -> triple_reversal_short + full_draft_polish
    rt_short = engine.infer_narrative_route(
        {"title": "退婚夜", "genre_tags": ["都市", "悬疑"], "route": {"format": "商业短故事", "platform": "知乎盐言", "delivery": "整稿"}}
    )
    assert rt_short["container"]["id"] == "triple_reversal_short"
    assert rt_short["platform_envelope"]["id"] == "full_draft_polish"

    # Literary full draft -> kishotenketsu_four_corner
    rt_lit = engine.infer_narrative_route(
        {"title": "老屋", "genre_tags": ["文学", "家庭"], "route": {"format": "中篇", "platform": "文学期刊", "delivery": "整稿"}}
    )
    assert rt_lit["container"]["id"] == "kishotenketsu_four_corner"

    # Explicit dual grammar override (primary + secondary)
    rt_dual = engine.infer_narrative_route(
        {
            "title": "长安疑案",
            "genre_tags": ["历史", "悬疑"],
            "route": {
                "format": "单本长篇",
                "platform": "起点",
                "delivery": "连载",
                "container": "ticking_vessel",
                "grammar": "mystery_clue_core,realism_era_core",
            },
        }
    )
    assert rt_dual["container"]["id"] == "ticking_vessel"
    assert rt_dual["primary_grammar"]["id"] == "mystery_clue_core"
    assert rt_dual["secondary_grammar"]["id"] == "realism_era_core"


def test_cadence_collision_pov_filter_spatial_blocking_and_two_tier_writer_block():
    engine = CraftEngine()
    cad = engine.analyze_batch_cadence(
        [
            {"seq": 1, "hook": {"type": "绝境悬刀钩", "intensity": 5}},
            {"seq": 2, "hook": {"type": "绝境悬刀钩", "intensity": 4}},
            {"seq": 3, "hook": {"type": "绝境悬刀钩", "intensity": 5}},
        ]
    )
    assert cad["high_pressure_streak"] == 3
    assert any("满格高压" in w for w in cad["warnings"])
    assert any("连续重复" in w for w in cad["warnings"])

    cols = engine.detect_scene_collision([(2, "酒桌鸿门宴"), (5, "家宴试探")], "今晚又是一场鸿门宴")
    assert cols and cols[0]["archetype"] == "宴席酒局"

    pov_lines = engine.build_pov_filter(
        {"name": "周账房", "desire": "补平亏空", "fear": "查账抄家", "detail": "袖口磨白、算盘珠"},
        era="古代",
        role="writer",
    )
    assert len(pov_lines) >= 2 and any("周账房" in ln for ln in pov_lines)

    blk = engine.build_spatial_blocking(["周账房", "管事", "小会计"], terrain_hint="雅间屏风与唯一出口")
    assert "主攻/施压" in blk["triangle"] and len(blk["elements"]) == 4

    # Regular chapter -> Tier 1 (<= 380 Han chars, no external exemplar paragraph bleed)
    regular_block = engine.assemble_writer_craft_block(
        {"title": "旧厂", "genre_tags": ["现实", "权谋"], "era": "近现代", "route": {"delivery": "连载", "platform": "起点"}},
        "## 场景 1\n- 视角：周账房\n- 目标：保住账册\n- 翻转：从被动到反制",
        pov_profile={"name": "周账房", "desire": "保住账册", "fear": "追责"},
        scene_chars=["周账房", "管事", "小会计"],
        motif_states=["旧算盘（第2阶：断了一颗珠子）"],
        include_exemplar=False,
    )
    reg_text = "\n".join(regular_block)
    assert "语感参照" not in reg_text
    assert han_count(reg_text) <= 460

    # Key chapter with P1 local exemplar -> P1 takes priority over built-in P2
    key_block = engine.assemble_writer_craft_block(
        {"title": "旧厂", "genre_tags": ["现实"], "era": "现代", "route": {"delivery": "连载", "platform": "起点"}},
        "## 场景 1\n- 视角：周账房\n- 目标：高潮亮牌",
        include_exemplar=True,
        local_exemplars=[
            {
                "id": "LOCAL-01",
                "before": "他很生气地看着对方。",
                "after": "他把搪瓷缸重重磕在铁桌上，茶沫顺着裂缝渗下去。",
                "moves": ["用磕缸动作替代生气标签"],
            }
        ],
    )
    key_text = "\n".join(key_block)
    assert "本书作者改稿切片" in key_text
    assert "搪瓷缸" in key_text
    assert han_count(key_text) <= 660


def test_four_micro_craft_detectors_positive_and_clean_negative():
    # 1. MRU inversion
    warns, meta = deep_syntax_findings("他愤怒地抽出了铁棍，因为刚才听见窗外玻璃碎了。")
    assert meta["mru_inversions"] and any("MRU因果倒装" in w for w in warns)

    # 2. Exposition manual dump
    dump = (
        "在这个世界上，修为分为九重天，每一重都要耗费海量资源。"
        "所谓灵脉是指天地灵气聚集之所，由五大宗门垄断。"
        "众所周知，没有灵根的普通人一生都进不了内门。"
    )
    warns2, meta2 = deep_syntax_findings(dump)
    assert meta2["exposition_manuals"] >= 1 and any("设定说明书旁白" in w for w in warns2)

    # 3. Ping-pong + pseudo-info dialogue
    pp = "\n".join(["“你知道的，自从三年前旧厂改制，账本一直锁着。”"] + ["“你去了吗？”\n“我去了。”" for _ in range(4)])
    warns3, meta3 = deep_syntax_findings(pp)
    assert meta3["pseudo_info_dialogues"] >= 1 and meta3["ping_pong_runs"] >= 1
    assert any("乒乓对白/伪科普台词" in w for w in warns3)

    # 4. Lazy transition
    warns4, meta4 = deep_syntax_findings("城南铺子关了门。与此同时，另一边码头灯火通明。画面一转，官船已经靠岸。")
    assert meta4["lazy_transitions"] and any("懒惰转场套话" in w for w in warns4)

    # Clean prose -> zero false positives on all 4 new detectors
    clean = "门槛比昨日潮，他抬脚进了屋，把蓝布账本搁在桌上。\n“桐油还没出山。”管事没抬头。\n他只把白条推过去半寸。"
    _, meta_clean = deep_syntax_findings(clean)
    assert not meta_clean["mru_inversions"]
    assert meta_clean["exposition_manuals"] == 0
    assert meta_clean["ping_pong_runs"] == 0 and meta_clean["pseudo_info_dialogues"] == 0
    assert not meta_clean["lazy_transitions"]


def test_studio_catalog_and_capabilities_share_narrative_craft_index():
    assert "narrative_craft_index" in CAPABILITIES
    nci = CAPABILITIES["narrative_craft_index"]
    assert len(nci["macro_containers"]) == 6
    assert len(nci["genre_grammars"]) == 5
    cat = catalog_payload()
    assert "narrative_craft_index" in cat
    assert len(cat["market_playbooks"]) == 7
    assert len(cat["commons_cards"]) == 24
