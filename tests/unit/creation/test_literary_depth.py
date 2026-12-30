"""Unit tests for full-spectrum literary depth upgrade (L1–L10)."""

from __future__ import annotations

import json
import re

from ncc_shared.capabilities import CAPABILITIES, WRITER_GUARD_WORDS
from ncc_shared.craft import CraftEngine
from ncc_shared.quality.mechanical import (
    analyze_chinese_prosody,
    deep_syntax_findings,
    run_mechanical_precheck,
)


def test_all_new_literary_substrate_sections_and_36_exemplars_iron_rule_9_clean():
    engine = CraftEngine()
    stats = engine.stats()
    assert stats["aesthetic_registers"] == 8
    assert stats["polyphony_frameworks"] == 4
    assert stats["conjugate_topologies"] == 4
    assert stats["chronotopes"] == 6
    assert stats["classical_knives"] == 12
    assert stats["micro_laws"] == 9
    assert stats["prose_exemplars"] == 42

    # Verify Iron Rule 9 across every writer projection
    for cat in ("registers", "polyphony", "anthropology", "conjugate", "fugal", "chronotopes", "classical", "micro"):
        mat = engine.query_narrative_matrix(cat, role="writer")["sections"]
        assert mat, f"category {cat} should return non-empty sections"
        blob = json.dumps(mat, ensure_ascii=False)
        assert "reviewer_only" not in blob
        for word in WRITER_GUARD_WORDS:
            assert not re.search(re.escape(word), blob, flags=re.IGNORECASE), f"{cat} leaked {word}"

    # Verify EX-25..EX-36 are queryable and zero-leak
    exs = engine.query_prose_exemplars("", role="writer", top_k=42)
    ex_ids = {item["id"] for item in exs}
    for num in range(25, 37):
        assert f"EX-{num:02d}" in ex_ids


def test_aesthetic_register_routing_and_chronotope_spatial_blocking():
    engine = CraftEngine()
    rt_explicit = engine.infer_narrative_route(
        {
            "title": "霜降账",
            "genre_tags": ["历史"],
            "soul": {"register": "苍凉参差"},
            "route": {"format": "单本长篇", "platform": "实体出版", "delivery": "整稿"},
        }
    )
    assert rt_explicit["aesthetic_register"]["id"] == "desolate_contrast"

    rt_blitz = engine.infer_narrative_route(
        {
            "title": "极速破局",
            "genre_tags": ["都市"],
            "route": {"format": "多卷长篇", "platform": "番茄", "delivery": "连载"},
        }
    )
    assert rt_blitz["aesthetic_register"]["id"] == "crisp_momentum"

    blk = engine.build_spatial_blocking(
        ["陈掌柜", "税吏", "学徒"],
        terrain_hint="曲尺高柜台与滴水檐下门槛",
        conflict_hint="当票与三枚铜板易手",
        role="writer",
    )
    assert len(blk["elements"]) == 4
    assert blk["chronotope"]["id"] == "threshold_divider"
    assert "reviewer_only" not in blk["chronotope"]

    # Continuity brief includes anti-false-positive literary exemption guidance
    cont_lines = engine.assemble_brief_craft_lines(
        "continuity",
        {"title": "霜降账", "genre_tags": ["历史"], "route": {"delivery": "整稿", "platform": "实体出版"}},
    )
    assert any("防误杀豁免" in ln and "省笔" in ln for ln in cont_lines)


def test_chinese_prosody_analyzer_and_four_char_cliche_detector():
    literary = (
        "三年前他拍出两块大洋，连朝奉都直了腰。"
        "今年冬至落雪，他把表壳托上去，又在棉袄破絮里抠出三枚铜板，贴着柜边放平。"
        "天亮后，他把柴刀摁进冷水盆，水色透出一缕淡红，顺砖缝洇开。"
    )
    pros_good = analyze_chinese_prosody(literary)
    assert pros_good["crisp_mono_verb_count"] >= 4
    assert pros_good["plastic_idiom_count"] == 0
    assert pros_good["melodrama_overload_sentences"] == 0
    assert pros_good["verdict"] in {"金石凝练", "自然稳健"}

    _, clean_meta = deep_syntax_findings(literary)
    assert not clean_meta["plastic_idioms"]

    sludge = (
        "站在旧厂门前，他百感交集、五味杂陈，内心早已心乱如麻。"
        "这意味着他的青春彻底结束了，也就是说一切都回不去了。"
        "想到此处他悲痛欲绝、痛不欲生、肝肠寸断，真相不言而喻、毋庸置疑。"
    )
    pros_bad = analyze_chinese_prosody(sludge)
    assert pros_bad["plastic_idiom_count"] >= 6
    assert pros_bad["melodrama_overload_sentences"] >= 1
    assert pros_bad["over_explained_hits"] >= 2
    assert pros_bad["verdict"] == "需调气口"

    warns_bad, meta_bad = deep_syntax_findings(sludge)
    assert meta_bad["plastic_idioms"] and any("四字套词淤积" in w for w in warns_bad)


def test_capabilities_manifest_includes_new_literary_indexes():
    nci = CAPABILITIES["narrative_craft_index"]
    assert len(nci["aesthetic_registers"]) == 8
    assert len(nci["polyphony_frameworks"]) == 4
    assert len(nci["conjugate_topologies"]) == 4
    assert len(nci["fugal_and_frame_devices"]) == 3
    assert len(nci["chronotopes"]) == 6
    assert len(nci["character_defenses"]) == 6
    assert len(nci["constellation_roles"]) == 4
    assert len(nci["classical_knives"]) == 12
    assert len(nci["micro_laws"]) == 9


def test_n0_fixes_pov_defense_constellation_fugal_soul_brief_and_precheck_prosody():
    engine = CraftEngine()
    stats = engine.stats()
    assert stats["fugal_and_frame_devices"] == 3
    assert stats["character_defenses"] == 6
    assert stats["constellation_roles"] == 4

    # Fix 1 & 2: POV防御毛边 not truncated, constellation tension & documentary collage injected
    profiles = {
        "周账房": {
            "name": "周账房",
            "desire": "保住账册",
            "fear": "抄家连坐",
            "wound": "十年前替人顶罪",
            "defense": "体面强迫：越崩塌越一丝不苟擦拭茶杯",
            "relations": "沈管事｜暗影分身｜两人同源受创却走上反路",
            "detail": "袖口磨白",
            "voice": "账对不上我不敢签",
        },
        "沈管事": {
            "name": "沈管事",
            "desire": "保全官位",
            "fear": "旧案重查",
            "relations": "周账房｜X型共轭｜立场互换",
        },
    }
    lines = engine.assemble_writer_craft_block(
        {"title": "霜降账", "genre_tags": ["历史", "悬疑"], "era": "古代", "route": {"delivery": "整稿", "platform": "实体出版"}},
        "## 场景 1\n- 视角：周账房\n- 目标：周账房拿着公文档案和抚恤单与沈管事当面对质",
        pov_profile=profiles["周账房"],
        char_profiles=profiles,
        scene_chars=["周账房", "沈管事"],
        include_exemplar=False,
    )
    joined = "\n".join(lines)
    assert "POV防御毛边（周账房）" in joined
    assert "人物星座张力（周账房↔沈管事" in joined
    assert "异质文本冷热拼贴" in joined

    # Fix 3: soul.paradox & soul.irony_arc flow into outliner/story-editor brief
    brief_lines = engine.assemble_brief_craft_lines(
        "outliner",
        {
            "title": "霜降账",
            "genre_tags": ["历史"],
            "soul": {"paradox": "开闸保城 vs 护堤保村", "irony_arc": "越守规矩越先破规"},
            "route": {"delivery": "整稿", "platform": "实体出版"},
        },
    )
    assert any("书魂悖论与反讽锁" in ln and "开闸保城" in ln and "越守规矩越先破规" in ln for ln in brief_lines)

    # Fix 4: run_mechanical_precheck carries prosody_reference for Studio online pipeline
    pre = run_mechanical_precheck("他拍出两块大洋，又从破絮里抠出三枚铜板，搁在柜台上。")
    assert "prosody_reference" in pre
    assert pre["prosody_reference"]["crisp_mono_verb_count"] >= 3

