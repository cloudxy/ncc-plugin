"""Native self-contained writing craft and narrative substrate engine for ncc-workflow.

Reads packaged JSON resources directly via importlib.resources with zero external vault dependencies.
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Sequence
from importlib.resources import files
from typing import Any

from ncc_shared.capabilities import CAPABILITIES

from .vetting import sanitize_for_role

_SUBSTRATE: dict[str, Any] = json.loads(
    files("ncc_shared.resources").joinpath("craft_substrate.json").read_text(encoding="utf-8")
)
_EXEMPLARS_DATA: dict[str, Any] = json.loads(
    files("ncc_shared.resources").joinpath("prose_exemplars.json").read_text(encoding="utf-8")
)
SERIAL_NINE_HARD_GATES: tuple[str, ...] = tuple(_SUBSTRATE["serial_nine_hard_gates"])

_COLLISION_ARCHETYPES: tuple[tuple[str, tuple[str, ...], str], ...] = (
    ("宴席酒局", ("宴", "酒桌", "饭局", "鸿门宴", "家宴", "席间"), "变冷热基调（紧张逼宫↔家常闲谈藏刀）、变主客攻守或改由第三人借敬酒发难"),
    ("审讯盘问", ("审讯", "盘问", "对质", "提审", "逼供"), "改换问答主导权（被审者反客为主抛雷）、用静默与器物替代拍桌，或引入证词互证"),
    ("公开比斗", ("大比", "擂台", "比武", "演武", "切磋", "考核"), "改纯力量对轰为规则卡位/地形借力/未战先破心防，或切三层旁观反差缩减招式堆砌"),
    ("拍卖竞价", ("拍卖", "竞价", "举牌", "暗标"), "改抬价打脸为信息战放烟雾弹、场外截胡或让对手花高价买走烫手山芋"),
    ("追逃伏击", ("追杀", "追逃", "逃亡", "伏击", "潜行", "围堵"), "变换地形约束与负伤限制，改直线狂奔为反设绊马索、躲视线死角或声东击西"),
    ("朝堂公议", ("朝堂", "廷议", "董事会", "公堂", "宗族会", "议事"), "改当众舌战为程序合规卡死、提前策反关键沉默派，或以冷眼旁观者反衬喧哗"),
    ("诀别重逢", ("离别", "诀别", "分手", "重逢", "送行"), "禁重复直白告别，改用旧物归还/遗留、反常日常叮嘱或物候横切留白收束"),
)
_HAN_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")


def _tokens_zh(text: str) -> list[str]:
    clean = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9_-]+", " ", (text or "").lower()).strip()
    out: list[str] = []
    for seg in clean.split():
        out.append(seg)
        if not re.fullmatch(r"[a-z0-9_-]+", seg) and len(seg) > 2:
            out.extend(seg[i : i + 2] for i in range(len(seg) - 1))
    return out


class CraftEngine:
    """Self-contained native writing craft, scheme, sensory, and clinic engine."""

    def __init__(
        self,
        substrate: dict[str, Any] | None = None,
        exemplars: list[dict[str, Any]] | None = None,
    ) -> None:
        self._data: dict[str, Any] = _SUBSTRATE if substrate is None else substrate
        self._exemplars: list[dict[str, Any]] = (
            list(_EXEMPLARS_DATA.get("exemplars") or []) if exemplars is None else list(exemplars)
        )

    def stats(self) -> dict[str, int]:
        return {
            "formats": len(self._data["route_catalog"]["formats"]),
            "platforms": len(self._data["route_catalog"]["platforms"]),
            "craft_methods": len(self._data["craft_methods"]),
            "playbooks": len(self._data["playbooks"]),
            "systems_and_institutions": len(self._data["systems_and_institutions"]),
            "schemes": len(self._data["schemes"]),
            "sensory_modules": len(self._data["sensory_modules"]),
            "scene_bundles": len(self._data["scene_bundles"]),
            "cliche_blacklist": len(self._data["cliche_blacklist"]),
            "register_lexicons": len(self._data["register_lexicons"]),
            "macro_containers": len(self._data.get("macro_containers") or []),
            "genre_grammars": len(self._data.get("genre_grammars") or []),
            "platform_envelopes": len(self._data.get("platform_envelopes") or []),
            "pacing_gears": len(self._data.get("pacing_gears") or []),
            "classical_knives": len(self._data.get("classical_knives") or []),
            "micro_laws": len(self._data.get("micro_laws") or []),
            "turn_taking_tactics": len(self._data.get("turn_taking_tactics") or []),
            "transition_cuts": len(self._data.get("transition_cuts") or []),
            "aesthetic_registers": len(self._data.get("aesthetic_registers") or []),
            "polyphony_frameworks": len(self._data.get("polyphony_frameworks") or []),
            "conjugate_topologies": len(self._data.get("conjugate_topologies") or []),
            "fugal_and_frame_devices": len(self._data.get("fugal_and_frame_devices") or []),
            "chronotopes": len(self._data.get("chronotopes") or []),
            "character_defenses": len(((self._data.get("character_anthropology") or {}).get("defense_mechanisms")) or []),
            "constellation_roles": len(((self._data.get("character_anthropology") or {}).get("constellation_roles")) or []),
            "prose_exemplars": len(self._exemplars),
        }

    def get_route_catalog(self) -> dict[str, Any]:
        return copy.deepcopy(self._data["route_catalog"])

    def query_craft(
        self,
        query_text: str,
        *,
        role: str = "outliner",
        delivery: str = "",
        formats: Sequence[str] = (),
        genres: Sequence[str] = (),
        platforms: Sequence[str] = (),
        stage: str = "",
        top_k: int = 5,
    ) -> dict[str, Any]:
        """Delivery-scoped craft search with strict full-draft isolation and Iron Rule 9."""
        if (role or "").strip().lower() == "reader":
            return {"source": "ncc_native_craft", "results": []}

        q_del = (delivery or "").strip()
        q_fmt = {x.strip() for x in formats if x and x.strip()}
        q_gen = {x.strip() for x in genres if x and x.strip()}
        q_plt = {x.strip() for x in platforms if x and x.strip()}
        q_toks = set(_tokens_zh(query_text))

        scored: list[tuple[float, dict[str, Any]]] = []
        unified_methods: list[dict[str, Any]] = list(self._data["craft_methods"])
        for card in CAPABILITIES.get("commons_cards") or []:
            unified_methods.append(
                {
                    "chunk_id": f"commons-{card.get('id') or ''}",
                    "kind": "通用叙事微卡",
                    "title": card.get("title") or "",
                    "delivery": [],
                    "formats": [],
                    "platforms": [],
                    "genres": list(card.get("tags") or []),
                    "applies_when": card.get("summary") or "",
                    "avoid_when": "；".join(card.get("pitfalls") or []),
                    "text": "；".join(
                        [
                            str(card.get("summary") or ""),
                            "步骤：" + "→".join(card.get("structure") or []),
                            str(card.get("ai_prompt_hint") or ""),
                        ]
                    ),
                    "required_checks": [],
                }
            )
        for ch in unified_methods:
            ch_del = set(ch.get("delivery") or [])
            if q_del == "整稿" and ch_del and "整稿" not in ch_del:
                continue
            if q_del == "连载" and ch_del and "连载" not in ch_del:
                continue
            if q_del == "试写" and ch_del == {"连载"}:
                continue

            ch_fmt = set(ch.get("formats") or [])
            if q_fmt and ch_fmt and not (q_fmt & ch_fmt):
                continue
            ch_plt = set(ch.get("platforms") or [])
            if q_plt and ch_plt and not (q_plt & ch_plt):
                continue

            blob = " ".join(
                [
                    str(ch.get("title") or ""),
                    str(ch.get("applies_when") or ""),
                    str(ch.get("text") or ""),
                ]
            )
            if not q_toks:
                score = 1.0
            else:
                hits = sum(1 for t in _tokens_zh(blob) if t in q_toks)
                title_hits = sum(1 for t in _tokens_zh(str(ch.get("title") or "")) if t in q_toks)
                score = hits + title_hits * 3.0
                if query_text.strip() and query_text.strip() in blob:
                    score += 8.0
            if q_gen and set(ch.get("genres") or []) & q_gen:
                score += 4.0
            if q_del and q_del in ch_del:
                score += 2.0
            if score > 0:
                scored.append(
                    (
                        score,
                        {
                            "chunk_id": ch.get("chunk_id") or "",
                            "title": ch.get("title") or "",
                            "kind": ch.get("kind") or "",
                            "applies_when": ch.get("applies_when") or "",
                            "avoid_when": ch.get("avoid_when") or "",
                            "snippet": re.sub(r"\s+", " ", str(ch.get("text") or "")).strip()[:280],
                            "required_checks": list(ch.get("required_checks") or []),
                        },
                    )
                )

        scored.sort(key=lambda pair: (-pair[0], pair[1]["chunk_id"]))
        results = [item for _, item in scored[: max(1, top_k)]]
        attach_serial_gates = q_del == "连载" and (not q_fmt or "多卷长篇" in q_fmt or "超长篇" in q_fmt)
        payload: dict[str, Any] = {
            "source": "ncc_native_craft",
            "scope": {
                "delivery": q_del or "通用",
                "formats": sorted(q_fmt),
                "genres": sorted(q_gen),
                "platforms": sorted(q_plt),
                "stage": stage,
            },
            "results": results,
        }
        if attach_serial_gates:
            payload["serial_nine_hard_gates"] = list(SERIAL_NINE_HARD_GATES)
        return sanitize_for_role(payload, role)

    def query_playbooks(
        self,
        symptom: str,
        *,
        delivery: str = "",
        role: str = "story-editor",
    ) -> dict[str, Any]:
        q_del = (delivery or "").strip()
        q_toks = set(_tokens_zh(symptom))
        scored: list[tuple[float, dict[str, Any]]] = []
        for pb in self._data["playbooks"]:
            pb_del = set(pb.get("delivery") or [])
            if q_del == "整稿" and pb_del == {"连载"}:
                continue
            blob = " ".join(
                [
                    str(pb.get("playbook_id") or ""),
                    str(pb.get("title") or ""),
                    str(pb.get("summary") or ""),
                    " ".join(pb.get("trigger_symptoms") or []),
                ]
            )
            score = float(sum(1 for t in _tokens_zh(blob) if t in q_toks))
            if symptom.strip() and symptom.strip() in blob:
                score += 10.0
            if any(sym in symptom or symptom in sym for sym in (pb.get("trigger_symptoms") or []) if sym):
                score += 6.0
            if score > 0 or not q_toks:
                scored.append((score, pb))
        scored.sort(key=lambda pair: (-pair[0], str(pair[1].get("playbook_id") or "")))
        matched = [pb for _, pb in scored[:3]]
        prescriptions = self.query_craft(symptom, role=role, delivery=q_del, top_k=3).get("results", [])
        return sanitize_for_role(
            {
                "source": "ncc_native_craft",
                "symptom": symptom,
                "delivery": q_del or "通用",
                "playbooks": matched,
                "prescriptions": prescriptions,
            },
            role,
        )

    def query_lexicon(
        self,
        scene_or_emotion: str,
        *,
        platform: str = "",
        delivery: str = "",
        era: str = "",
        role: str = "writer",
    ) -> dict[str, Any]:
        if (role or "").strip().lower() == "reader":
            return {"source": "ncc_native_craft", "strong_verbs": []}
        if platform in {"番茄", "七猫"}:
            reg_key = "免费强动词白描"
        elif platform == "晋江":
            reg_key = "女频细腻张力"
        elif platform in {"文学期刊", "实体出版", "豆瓣阅读"} or delivery == "整稿":
            reg_key = "严肃克制"
        else:
            reg_key = "付费厚重"

        base = dict(self._data["register_lexicons"][reg_key])
        era_note = ""
        if era in {"古代", "架空古代"}:
            era_note = "古代语境：警惕现代职场词、西式翻译腔与脱离日常器物的抽象情绪词。"
        elif era == "近现代":
            era_note = "年代写实语境：优先使用当年真实器物、职业称谓与地方口癖，避开当代网络梗。"
        return sanitize_for_role(
            {
                "source": "ncc_native_craft",
                "scene_hint": scene_or_emotion,
                "register": base["register"],
                "strong_verbs": base["strong_verbs"],
                "craft_tip": base["craft_tip"],
                "era_note": era_note,
            },
            role,
        )

    def _archetype_pool(self, categories: Sequence[str] = ()) -> list[dict[str, Any]]:
        cats = {c.strip().lower() for c in categories if c and c.strip()}
        # 兼容旧数字域筛选与语义类别筛选
        want_sys = not cats or bool(cats & {"all", "system", "06"})
        want_inst = not cats or bool(cats & {"all", "institution", "07"})
        want_scheme = not cats or bool(cats & {"all", "scheme", "08"})
        want_sensory = bool(cats & {"sensory", "09"})

        pool: list[dict[str, Any]] = []
        for item in self._data["systems_and_institutions"]:
            cat = item.get("category")
            if (cat == "system" and want_sys) or (cat == "institution" and want_inst):
                pool.append(item)
        if want_scheme:
            pool.extend(self._data["schemes"])
        if want_sensory:
            pool.extend(self._data["sensory_modules"])
        return pool

    def query_archetypes(
        self,
        query_text: str,
        *,
        categories: Sequence[str] = (),
        genre: str = "",
        role: str = "outliner",
        top_k: int = 6,
    ) -> dict[str, Any]:
        if (role or "").strip().lower() == "reader":
            return {"source": "ncc_native_craft", "results": []}

        q_toks = set(_tokens_zh(query_text))
        g_clean = (genre or "").strip()
        scored: list[tuple[float, dict[str, Any]]] = []
        for item in self._archetype_pool(categories):
            blob = " ".join(
                str(item.get(k) or "")
                for k in (
                    "id",
                    "name",
                    "field",
                    "sub_system",
                    "leverage",
                    "steps",
                    "target_scene",
                    "sensory_anchors",
                    "summary",
                    "real_replacement",
                )
            )
            if not q_toks:
                score = 1.0
            else:
                score = float(len(q_toks & set(_tokens_zh(blob))))
                if query_text.strip() and query_text.strip() in blob:
                    score += 8.0
                if query_text.strip().upper() == str(item.get("id") or "").upper():
                    score += 20.0
            if g_clean and g_clean in (item.get("genres") or []):
                score += 3.0
            if score > 0:
                scored.append((score, item))
        scored.sort(key=lambda pair: (-pair[0], str(pair[1].get("id") or "")))
        return sanitize_for_role(
            {
                "source": "ncc_native_craft",
                "categories": list(categories) or ["system", "institution", "scheme"],
                "results": [item for _, item in scored[: max(1, top_k)]],
            },
            role,
        )

    def trace_archetype(self, entry_id: str, *, role: str = "outliner") -> dict[str, Any]:
        target = (entry_id or "").strip().upper()
        if not target or (role or "").strip().lower() == "reader":
            return {"found": False, "id": target, "entry": None}
        all_items = (
            list(self._data["systems_and_institutions"])
            + list(self._data["schemes"])
            + list(self._data["sensory_modules"])
        )
        for item in all_items:
            if str(item.get("id") or "").strip().upper() == target:
                return sanitize_for_role({"found": True, "id": target, "entry": item}, role)
        return {"found": False, "id": target, "entry": None}

    def scheme_combos(self, scheme_id: str) -> dict[str, Any]:
        sid = (scheme_id or "").strip().upper()
        traced = self.trace_archetype(sid, role="outliner")
        entry = traced.get("entry")
        if not entry:
            return {"found": False, "id": sid, "combo_refs": [], "nested_template": []}
        peers = list(entry.get("combo_refs") or [])
        peer_details = []
        for pid in peers[:6]:
            pe = self.trace_archetype(pid, role="outliner").get("entry")
            if pe:
                peer_details.append({"id": pe.get("id"), "name": pe.get("name"), "field": pe.get("field")})
        return {
            "found": True,
            "id": sid,
            "name": entry.get("name") or "",
            "field": entry.get("field") or "",
            "combo_refs": peers,
            "peers": peer_details,
            "translation_law": "换题材只换筹码形态与约束载体，保留底层博弈杠杆与信息差结构不变。",
            "nested_template": [
                "第一层·明面饵局：给对手递出符合其贪念或执念的合理甜头",
                "第二层·中层置换局：借规则或第三方势力收紧退路，让对手踏入盲区",
                "第三层·底层掀桌局：待对手押上核心筹码后亮前置证据反杀并承担新代价",
            ],
        }

    def assemble_scene_sensory(
        self,
        scene_hint: str,
        *,
        genre: str = "",
        bundle_name: str = "",
        role: str = "writer",
    ) -> dict[str, Any]:
        """Four-step scene assembly (Venue -> Character Wear -> Prop State -> Action/Atmosphere)."""
        if (role or "").strip().lower() == "reader":
            return {"source": "ncc_native_craft", "steps": {}}

        modules = self._data["sensory_modules"]
        by_id = {str(m["id"]): m for m in modules}
        selected_bundle: dict[str, Any] | None = None
        if bundle_name:
            b_clean = bundle_name.strip()
            for b in self._data["scene_bundles"]:
                if b_clean in b["name"] or b["name"] in b_clean:
                    selected_bundle = b
                    break

        q_toks = set(_tokens_zh(f"{scene_hint} {bundle_name}"))
        g_clean = (genre or "").strip()
        bundle_ids = set(selected_bundle["modules"]) if selected_bundle else set()

        def _pick_slot(prefixes: tuple[str, ...]) -> dict[str, Any] | None:
            best_score = -1.0
            best_mod: dict[str, Any] | None = None
            for m in modules:
                if m["prefix"] not in prefixes:
                    continue
                blob = " ".join(
                    str(m.get(k) or "")
                    for k in ("name", "target_scene", "sensory_anchors", "state_and_interaction", "real_replacement")
                )
                score = float(len(q_toks & set(_tokens_zh(blob))))
                if m["id"] in bundle_ids:
                    score += 12.0
                if g_clean and g_clean in (m.get("genres") or []):
                    score += 2.0
                if score > best_score:
                    best_score = score
                    best_mod = m
            if best_mod is None and bundle_ids:
                for bid in bundle_ids:
                    if bid in by_id:
                        return by_id[bid]
            return best_mod

        slots = {
            "1_场地动线与视线死角": _pick_slot(("S01", "S02", "S03", "S04")),
            "2_人物阶层磨损与微动作": _pick_slot(("C01", "C02", "C03")),
            "3_交互器物与状态变化": _pick_slot(("I01", "I02", "I03")),
            "4_动作力学与天时氛围": _pick_slot(("W01", "W02", "W03", "W04", "E01", "E02", "R01", "R02", "R03")),
        }
        formatted: dict[str, dict[str, Any]] = {}
        for slot_name, mod in slots.items():
            if not mod:
                continue
            formatted[slot_name] = {
                "id": mod["id"],
                "name": mod["name"],
                "sensory_anchors": mod["sensory_anchors"],
                "state_and_interaction": mod["state_and_interaction"],
                "real_replacement": mod["real_replacement"],
                "forbidden_cliches": list(mod.get("forbidden_cliches") or []),
            }

        return sanitize_for_role(
            {
                "source": "ncc_native_craft",
                "scene_hint": scene_hint,
                "bundle": (selected_bundle or {}).get("name") or bundle_name or "",
                "available_bundles": [b["name"] for b in self._data["scene_bundles"]],
                "assembly_tip": (selected_bundle or {}).get("assembly_tip")
                or "按「场地动线→人物旧癖磨损→器物状态流转→受力与生理反馈」四步落笔，晚进早出直切冲突。",
                "steps": formatted,
            },
            role,
        )

    def cliche_blacklist(self) -> tuple[str, ...]:
        seen: set[str] = set()
        out: list[str] = []
        for word in self._data["cliche_blacklist"]:
            w = word.strip()
            if len(w) >= 3 and w not in seen:
                seen.add(w)
                out.append(w)
        for mod in self._data["sensory_modules"]:
            for word in mod.get("forbidden_cliches") or []:
                w = word.strip()
                if len(w) >= 3 and w not in seen:
                    seen.add(w)
                    out.append(w)
        return tuple(out)

    # ---------- 叙事学与微观写作工法深度内化 API ----------

    def _resolve_register_key(self, platform: str = "", delivery: str = "") -> str:
        if platform in {"番茄", "七猫"}:
            return "免费强动词白描"
        if platform == "晋江":
            return "女频细腻张力"
        if platform in {"文学期刊", "实体出版", "豆瓣阅读"} or delivery == "整稿":
            return "严肃克制"
        return "付费厚重"

    def infer_narrative_route(self, book_data: dict[str, Any]) -> dict[str, Any]:
        """Infer or resolve 3D orthogonal narrative route: container x genre_grammars x platform_envelope."""
        route = book_data.get("route") if isinstance(book_data.get("route"), dict) else {}
        fmt = str(route.get("format") or "多卷长篇").strip()
        platform = str(route.get("platform") or "").strip()
        delivery = str(route.get("delivery") or ("整稿" if fmt in {"微型", "短篇", "中篇", "单本长篇", "商业短故事"} else "连载")).strip()
        genres = [str(g).strip() for g in (book_data.get("genre_tags") or []) if str(g).strip()]
        genre_blob = " ".join(genres + [str(book_data.get("title") or "")])

        # 1. Macro structural container
        explicit_container = str(route.get("container") or "").strip()
        containers_by_id = {c["id"]: c for c in (self._data.get("macro_containers") or [])}
        if explicit_container in containers_by_id:
            container_id = explicit_container
        elif platform == "知乎盐言" or fmt in {"商业短故事", "微型"}:
            container_id = "triple_reversal_short"
        elif delivery == "整稿" and (platform in {"文学期刊", "实体出版", "豆瓣阅读"} or any(k in genre_blob for k in ("文学", "家庭", "现实"))):
            container_id = "kishotenketsu_four_corner"
        elif any(k in genre_blob for k in ("悬疑", "推理", "刑侦", "谍战")):
            container_id = "dual_avalanche"
        elif any(k in genre_blob for k in ("民俗", "志怪", "探险", "盗墓", "诡异")):
            container_id = "road_double_helix"
        elif any(k in genre_blob for k in ("历史", "权谋", "年代", "官场")):
            container_id = "ticking_vessel" if fmt in {"单本长篇", "中篇"} else "stair_ascent"
        else:
            container_id = "stair_ascent"

        # 2. Primary + optional secondary genre propulsion grammar
        grammars = list(self._data.get("genre_grammars") or [])
        grammars_by_id = {g["id"]: g for g in grammars}
        raw_grammar = route.get("grammar") or ""
        explicit_grammars = (
            [x.strip() for x in raw_grammar.split(",") if x.strip() in grammars_by_id]
            if isinstance(raw_grammar, str)
            else [str(x).strip() for x in raw_grammar if str(x).strip() in grammars_by_id]
        )
        if explicit_grammars:
            primary_id = explicit_grammars[0]
            secondary_id = explicit_grammars[1] if len(explicit_grammars) > 1 else ""
        else:
            scored_g: list[tuple[int, str]] = []
            for g in grammars:
                hits = sum(1 for kw in (g.get("genres") or []) if kw in genre_blob)
                if hits > 0:
                    scored_g.append((hits, g["id"]))
            scored_g.sort(key=lambda pair: -pair[0])
            if scored_g:
                primary_id = scored_g[0][1]
                secondary_id = scored_g[1][1] if len(scored_g) > 1 else ""
            else:
                primary_id = "realism_era_core" if delivery == "整稿" else "progression_core"
                secondary_id = ""

        # 3. Platform tempo envelope
        envelopes = list(self._data.get("platform_envelopes") or [])
        env_obj = envelopes[0] if envelopes else {"id": "paid_deep", "name": "起点付费纵深包络"}
        if delivery == "整稿" or platform in {"知乎盐言", "豆瓣阅读", "实体出版", "文学期刊"}:
            env_obj = next((e for e in envelopes if e["id"] == "full_draft_polish"), env_obj)
        elif platform in {"番茄", "七猫", "海外"}:
            env_obj = next((e for e in envelopes if e["id"] == "free_blitz"), env_obj)
        elif platform == "晋江" or primary_id == "bond_push_pull_core":
            env_obj = next((e for e in envelopes if e["id"] == "cp_tension"), env_obj)
        else:
            env_obj = next((e for e in envelopes if e["id"] == "paid_deep"), env_obj)

        # 4. Aesthetic register (explicit soul.register override -> affinity inference by envelope & genres)
        registers = list(self._data.get("aesthetic_registers") or [])
        soul_reg = str(((book_data.get("soul") or {}) if isinstance(book_data.get("soul"), dict) else {}).get("register") or "").strip()
        reg_obj = None
        if soul_reg:
            reg_obj = next((r for r in registers if r.get("id") == soul_reg or r.get("name") == soul_reg), None)
        if reg_obj is None and registers:
            if env_obj.get("id") == "free_blitz":
                target_rid = "crisp_momentum"
            elif any(k in genre_blob for k in ("诡异", "民俗", "志怪", "克苏鲁")):
                target_rid = "eerie_yugen"
            elif any(k in genre_blob for k in ("悬疑", "刑侦", "推理", "谍战")):
                target_rid = "hardboiled_cold"
            elif any(k in genre_blob for k in ("荒诞", "讽刺", "黑色幽默")):
                target_rid = "absurd_ironic"
            elif any(k in genre_blob for k in ("科幻", "史诗", "战争", "末日")):
                target_rid = "epic_sublime"
            elif delivery == "整稿" and any(k in genre_blob for k in ("文学", "悲剧", "历史")):
                target_rid = "desolate_contrast"
            elif any(k in genre_blob for k in ("家庭", "年代", "治愈", "市井")):
                target_rid = "warm_everyday"
            elif any(k in genre_blob for k in ("现实", "底层", "社会")):
                target_rid = "deep_compassion"
            else:
                target_rid = "crisp_momentum" if env_obj.get("id") == "free_blitz" else "warm_everyday"
            reg_obj = next((r for r in registers if r.get("id") == target_rid), registers[0])

        return {
            "delivery": delivery,
            "format": fmt,
            "platform": platform,
            "register": self._resolve_register_key(platform, delivery),
            "container": copy.deepcopy(containers_by_id[container_id]),
            "primary_grammar": copy.deepcopy(grammars_by_id[primary_id]),
            "secondary_grammar": copy.deepcopy(grammars_by_id[secondary_id]) if secondary_id else None,
            "platform_envelope": copy.deepcopy(env_obj),
            "aesthetic_register": copy.deepcopy(reg_obj) if reg_obj else None,
        }

    def query_narrative_matrix(
        self,
        category: str = "all",
        query_text: str = "",
        *,
        role: str = "outliner",
    ) -> dict[str, Any]:
        """Query 3D routing, Genette time, info asymmetry, classical knives, micro laws, literary topologies & chronotopes."""
        if (role or "").strip().lower() == "reader":
            return {"source": "ncc_native_craft", "sections": {}}

        cat = (category or "all").strip().lower()
        key_map = {
            "containers": "macro_containers",
            "grammars": "genre_grammars",
            "envelopes": "platform_envelopes",
            "pacing": "pacing_gears",
            "time": "time_order_frequency",
            "asymmetry": "info_asymmetry_modes",
            "causal": "causal_operators",
            "zoom": "pov_zoom_scales",
            "classical": "classical_knives",
            "micro": "micro_laws",
            "turns": "turn_taking_tactics",
            "transitions": "transition_cuts",
            "endings": "ending_landings",
            "blocking": "spatial_blockings",
            "motifs": "motif_stage_templates",
            "registers": "aesthetic_registers",
            "polyphony": "polyphony_frameworks",
            "anthropology": "character_anthropology",
            "conjugate": "conjugate_topologies",
            "fugal": "fugal_and_frame_devices",
            "chronotopes": "chronotopes",
        }
        selected_keys = list(key_map.values()) if cat in {"all", ""} else [key_map.get(cat, cat)]
        q_toks = set(_tokens_zh(query_text))
        sections: dict[str, Any] = {}
        for k in selected_keys:
            val = self._data.get(k)
            if val is None:
                continue
            if not q_toks:
                sections[k] = copy.deepcopy(val)
                continue
            if isinstance(val, list):
                matched = []
                for item in val:
                    blob = json.dumps(item, ensure_ascii=False)
                    if query_text.strip() in blob or (q_toks & set(_tokens_zh(blob))):
                        matched.append(copy.deepcopy(item))
                if matched:
                    sections[k] = matched
            elif isinstance(val, dict):
                sub_out: dict[str, Any] = {}
                for sub_k, sub_v in val.items():
                    if isinstance(sub_v, list):
                        m_sub = [
                            copy.deepcopy(item)
                            for item in sub_v
                            if query_text.strip() in json.dumps(item, ensure_ascii=False)
                            or (q_toks & set(_tokens_zh(json.dumps(item, ensure_ascii=False))))
                        ]
                        if m_sub:
                            sub_out[sub_k] = m_sub
                    else:
                        blob = json.dumps(sub_v, ensure_ascii=False)
                        if query_text.strip() in blob or (q_toks & set(_tokens_zh(blob))):
                            sub_out[sub_k] = copy.deepcopy(sub_v)
                if sub_out:
                    sections[k] = sub_out
        return sanitize_for_role({"source": "ncc_native_craft", "category": cat, "sections": sections}, role)

    def analyze_batch_cadence(
        self,
        recent_chapters: Sequence[dict[str, Any]],
        *,
        delivery: str = "连载",
    ) -> dict[str, Any]:
        """Detect consecutive max-pressure chapters without pacing gear shift."""
        chs = list(recent_chapters)[-6:]
        high_pressure_streak = 0
        hook_types: list[str] = []
        for ch in reversed(chs):
            hk = ch.get("hook") if isinstance(ch.get("hook"), dict) else {}
            intensity = int(hk.get("intensity") or 0)
            mood = ch.get("mood")
            tension = mood.get("tension", "") if isinstance(mood, dict) else ""
            if intensity >= 4 or tension == "压":
                high_pressure_streak += 1
            else:
                break
        for ch in chs:
            hk = ch.get("hook") if isinstance(ch.get("hook"), dict) else {}
            if hk.get("type"):
                hook_types.append(str(hk["type"]))
        warnings: list[str] = []
        suggested_gear = "G1"
        if high_pressure_streak >= 3:
            suggested_gear = "G2" if delivery == "整稿" else "G3"
            warnings.append(
                f"连续 {high_pressure_streak} 章满格高压无换档，建议本批穿插 1 场 G2 闲笔蓄势（器物劳作×关系底色×未言明隐患）或 G3 物候横切浓缩防审美疲劳"
            )
        if len(hook_types) >= 3 and len(set(hook_types[-3:])) == 1 and delivery == "连载":
            warnings.append(f"近 3 章断章钩连续重复「{hook_types[-1]}」，建议切换钩型")
        return {
            "high_pressure_streak": high_pressure_streak,
            "suggested_gear": suggested_gear,
            "warnings": warnings,
        }

    def detect_scene_collision(
        self,
        recent_scene_texts: Sequence[tuple[int, str]],
        current_text: str = "",
    ) -> list[dict[str, Any]]:
        """Classical '犯中求避' collision detector over recent scenes (last ~15 chapters)."""
        buckets: dict[str, list[int]] = {}
        advice_map: dict[str, str] = {}
        for label, keywords, advice in _COLLISION_ARCHETYPES:
            advice_map[label] = advice
            hits = [seq for seq, txt in recent_scene_texts if txt and any(kw in txt for kw in keywords)]
            if hits:
                buckets[label] = sorted(set(hits))

        out: list[dict[str, Any]] = []
        if current_text.strip():
            for label, keywords, advice in _COLLISION_ARCHETYPES:
                if any(kw in current_text for kw in keywords) and buckets.get(label):
                    out.append(
                        {
                            "archetype": label,
                            "recent_chapters": buckets[label][-4:],
                            "avoidance_plan": advice,
                        }
                    )
        else:
            for label, chs in buckets.items():
                if len(chs) >= 2:
                    out.append(
                        {
                            "archetype": label,
                            "recent_chapters": chs[-4:],
                            "avoidance_plan": advice_map[label],
                        }
                    )
        return out

    def build_pov_filter(
        self,
        char_profile: dict[str, str],
        scene_hint: str = "",
        *,
        era: str = "",
        role: str = "writer",
    ) -> list[str]:
        """Transform POV character profile into concrete perception filter lines (Iron Rule 9 safe)."""
        if (role or "").strip().lower() == "reader" or not char_profile:
            return []
        name = (char_profile.get("name") or "视角人物").strip()
        desire = (char_profile.get("desire") or "").strip()
        fear = (char_profile.get("fear") or "").strip()
        wound = (char_profile.get("wound") or char_profile.get("lie") or "").strip()
        detail = (char_profile.get("detail") or "").strip()
        voice = (char_profile.get("voice") or "").strip()

        lines: list[str] = []
        focus_bits = [x for x in (desire[:32], fear[:32]) if x and not x.startswith("<")]
        if focus_bits:
            lines.append(
                f"POV第一眼利害（{name}）：进场先盯紧与「{'／'.join(focus_bits)}」直接相关的物件或退路，忽略与当下利害无关的风景。"
            )
        domain_hint = "；".join(x for x in (detail[:36], voice[:36]) if x and not x.startswith("<"))
        era_ban = "禁用现代职场与学院派抽象词" if era in {"古代", "架空古代"} else "禁用脱离角色出身的公用翻译腔"
        if domain_hint:
            lines.append(f"POV比喻词源（{name}）：取材自其习惯与旧癖（{domain_hint}），{era_ban}。")
        else:
            lines.append(f"POV比喻词源（{name}）：只从其职业经验与随身器物取材作喻，{era_ban}。")
        if wound and not wound.startswith("<"):
            lines.append(
                f"POV偏见染色（{name}）：让景物与对人判断带出其旧执念（{wound[:40]}），用自由间接语调直出，不写“他心想/他觉得”。"
            )
        defense = (char_profile.get("defense") or char_profile.get("shadow") or char_profile.get("contradiction") or "").strip()
        if defense and not defense.startswith("<"):
            lines.append(
                f"POV防御毛边（{name}）：承压临界处可借手头琐碎动作或口是心非的细节（{defense[:38]}）露出真实裂隙，不直白自剖。"
            )
        return sanitize_for_role(lines, role)

    def build_constellation_tension(
        self,
        char_profiles: dict[str, dict[str, str]],
        scene_chars: Sequence[str],
        *,
        role: str = "writer",
    ) -> list[str]:
        """Extract writer-safe mirror/conjugate constellation tension when paired characters share a scene."""
        if (role or "").strip().lower() == "reader" or not char_profiles:
            return []
        present = [str(n).strip() for n in scene_chars if str(n).strip()]
        if len(present) < 2:
            return []
        roles_data = ((self._data.get("character_anthropology") or {}).get("constellation_roles")) or []
        by_id = {str(item.get("id") or ""): item for item in roles_data if isinstance(item, dict)}
        keyword_map = (
            (("暗影分身", "暗影", "阴影分身"), "shadow_double"),
            (("X型共轭", "X型交叉", "交叉共轭", "镜像共轭", "镜像"), "x_conjugate"),
            (("妥协未来标本", "妥协标本", "未来标本"), "compromised_future"),
            (("人性锚点", "纯真锚点", "锚点"), "uncorrupted_anchor"),
        )
        out: list[str] = []
        seen_pairs: set[tuple[str, str]] = set()
        for src_name in present:
            prof = char_profiles.get(src_name) or {}
            rel_txt = str(prof.get("relations") or "")
            if not rel_txt:
                continue
            for other in present:
                if other == src_name or other not in rel_txt:
                    continue
                pair_key = tuple(sorted((src_name, other)))
                if pair_key in seen_pairs:
                    continue
                # Check lines mentioning `other` first, fallback to full relations block
                seg = " ".join(ln for ln in rel_txt.splitlines() if other in ln) or rel_txt
                matched_role = None
                for kws, rid in keyword_map:
                    if any(kw in seg for kw in kws) and rid in by_id:
                        matched_role = by_id[rid]
                        break
                if matched_role:
                    seen_pairs.add(pair_key)
                    out.append(
                        f"人物星座张力（{src_name}↔{other}·{matched_role['name']}）：{matched_role['writer_safe']}"
                    )
                    if len(out) >= 2:
                        return sanitize_for_role(out, role)
        return sanitize_for_role(out, role)

    def build_spatial_blocking(
        self,
        char_names: Sequence[str],
        *,
        terrain_hint: str = "",
        conflict_hint: str = "",
        role: str = "writer",
    ) -> dict[str, Any]:
        """Build 4-element spatial triangle blocking + Bakhtinian chronotope poetic anchor."""
        if (role or "").strip().lower() == "reader":
            return {"source": "ncc_native_craft", "elements": []}
        names = [str(n).strip() for n in char_names if str(n).strip()]
        tri = (
            f"主攻/施压：{names[0]}；承压/应对：{names[1]}；旁观/渔利：{'、'.join(names[2:])}"
            if len(names) >= 3
            else (f"双人对峙：{' vs '.join(names)}" if len(names) == 2 else "单人受压空间卡位")
        )
        terrain = terrain_hint.strip() or "先用两句钉死出口、桌案隔断或高低站位，让走位直接改写压迫感"
        conflict = conflict_hint.strip() or "核心筹码或器物在场内经哪几双手、当前落点在哪"
        elements = [
            f"地形与退路死角：{terrain}",
            f"视线三角站位：{tri}",
            f"核心器物易手轨迹：{conflict}",
            "非主讲配角切镜：每四到六轮对话必切一次旁观者的微动作与算盘，杜绝配角隐形站桩",
        ]
        chronos = list(self._data.get("chronotopes") or [])
        hint_blob = f"{terrain_hint} {conflict_hint}"
        matched_chrono = None
        for ch in chronos:
            if any(tr in hint_blob for tr in (ch.get("triggers") or [])):
                matched_chrono = ch
                break
        if matched_chrono is None and chronos:
            matched_chrono = chronos[0]
        return sanitize_for_role(
            {
                "source": "ncc_native_craft",
                "characters": names,
                "triangle": tri,
                "elements": elements,
                "chronotope": copy.deepcopy(matched_chrono) if matched_chrono else None,
            },
            role,
        )

    def query_prose_exemplars(
        self,
        scene_hint: str = "",
        *,
        register: str = "",
        era: str = "",
        genre: str = "",
        role: str = "writer",
        top_k: int = 2,
        local_exemplars: Sequence[dict[str, Any]] = (),
    ) -> list[dict[str, Any]]:
        """Two-tier exemplar matching: P1 book-local learn-diff exemplars -> P2 native zero-name exemplars."""
        clean_role = (role or "").strip().lower()
        if clean_role == "reader":
            return []

        q_toks = set(_tokens_zh(scene_hint))
        results: list[dict[str, Any]] = []

        # P1: Author's own distilled book-local exemplars take top priority
        for idx, loc in enumerate(local_exemplars):
            if not isinstance(loc, dict):
                continue
            before = str(loc.get("before") or loc.get("flat_draft") or "").strip()
            after = str(loc.get("after") or loc.get("crafted_draft") or "").strip()
            if not (before and after):
                continue
            results.append(
                {
                    "id": str(loc.get("id") or f"LOCAL-{idx + 1:02d}"),
                    "source_tier": "P1_author_local",
                    "scene_type": str(loc.get("scene_type") or "作者改稿自有高光切片"),
                    "title": str(loc.get("title") or loc.get("move") or "本书改稿优选"),
                    "register": register or "本书自有语感",
                    "writer_safe": {
                        "flat_draft": before,
                        "crafted_draft": after,
                        "three_moves": list(loc.get("moves") or [str(loc.get("move") or "贴合本书作者改稿节奏")]),
                    },
                }
            )
            if len(results) >= max(1, top_k):
                return sanitize_for_role(results, clean_role)

        # P2: Built-in 24 zero-proper-noun exemplars scored by scene + register + era + genre
        scored: list[tuple[float, dict[str, Any]]] = []
        for ex in self._exemplars:
            blob = " ".join(
                [
                    str(ex.get("scene_type") or ""),
                    str(ex.get("title") or ""),
                    " ".join(ex.get("tags") or []),
                    " ".join(ex.get("genres") or []),
                ]
            )
            score = float(len(q_toks & set(_tokens_zh(blob)))) * 2.0 if q_toks else 1.0
            if scene_hint.strip() and any(t in scene_hint for t in (ex.get("tags") or [])):
                score += 6.0
            if register and ex.get("register") == register:
                score += 5.0
            if era and era in (ex.get("eras") or []):
                score += 3.0
            if genre and genre in (ex.get("genres") or []):
                score += 4.0
            scored.append((score, ex))

        scored.sort(key=lambda pair: (-pair[0], str(pair[1].get("id") or "")))
        for _, ex in scored:
            item = copy.deepcopy(ex)
            item["source_tier"] = "P2_native_builtin"
            results.append(item)
            if len(results) >= max(1, top_k):
                break
        return sanitize_for_role(results, clean_role)

    def assemble_brief_craft_lines(
        self,
        role: str,
        book_data: dict[str, Any],
        *,
        recent_chapters: Sequence[dict[str, Any]] = (),
        recent_scenes: Sequence[tuple[int, str]] = (),
        current_scene_text: str = "",
    ) -> list[str]:
        """Assemble role-tailored native narrative craft lines for `ncc_state.py brief`."""
        clean_role = (role or "").strip().lower()
        if clean_role in {"reader", "writer"}:
            return []

        rt = self.infer_narrative_route(book_data)
        c = rt["container"]
        g1 = rt["primary_grammar"]
        g2 = rt["secondary_grammar"]
        env = rt["platform_envelope"]
        reg = rt.get("aesthetic_register")

        lines = [
            f"- 三维叙事路由：宏观容器「{c['name']}」｜主驱动核「{g1['name']}」"
            + (f"＋副核「{g2['name']}」" if g2 else "")
            + f"｜节奏包络「{env['name']}」"
            + (f"｜审美基调「{reg['name']}」" if reg else "")
            + f"（交稿：{rt['delivery']}）",
        ]
        if clean_role in {"outliner", "story-editor"}:
            lines.append(f"- 容器与驱动纪律：{c.get('reviewer_only') or c.get('writer_safe')}；{g1.get('propulsion')}")
            cadence = self.analyze_batch_cadence(recent_chapters, delivery=rt["delivery"])
            for w in cadence["warnings"]:
                lines.append(f"- 松紧配速提醒：{w}")
            collisions = self.detect_scene_collision(recent_scenes, current_scene_text)
            for col in collisions[:2]:
                chs = "、".join(f"第{n}章" for n in col["recent_chapters"])
                lines.append(f"- 犯中求避预警（{col['archetype']} 近期已现于 {chs}）：{col['avoidance_plan']}")
            lines.append("- 信息差与因果算子：明确每场属桌下炸弹(读者>角色)／同步摸黑／藏牌外描(禁深内视角瞒计划)，翻转优先落 Yes-But / No-And / Ten-Shift。")
            soul = book_data.get("soul") if isinstance(book_data.get("soul"), dict) else {}
            soul_bits = [
                f"善善悖论「{soul['paradox']}」" if soul.get("paradox") else "",
                f"命运反讽「{soul['irony_arc']}」" if soul.get("irony_arc") else "",
            ]
            soul_bits = [x for x in soul_bits if x]
            if soul_bits:
                lines.append(f"- 书魂悖论与反讽锁：{'｜'.join(soul_bits)}（本批两难与抉择优先扣紧此张力）")
            if env.get("id") != "free_blitz":
                lines.append("- 文学纵深与共轭提示：重要对手须立巴赫金思想复调反命题（善善相撞）；双线可用宏微/X型镜像/代际共轭隔空共振，并结合时空体隐喻站位。")
        elif clean_role == "worldbuilder":
            lines.append(f"- 设定落地提示：{g1.get('writer_safe')}；用「设定零说明书」原则把每条规矩折算为具体代价或饭碗账单，并标明关键空间的时空体秩序隐喻。")
        elif clean_role in {"continuity", "pulse"}:
            lines.append(f"- 赛道复核重点：{g1.get('reviewer_only') or ''}｜{env.get('reviewer_only') or ''}")
            lines.append("- 叙事硬核复核：检查藏牌局是否主角深内视角作弊、知情账 [主观偏差] 是否符合自欺逻辑、大变故前是否有将雪见霰先兆。")
            lines.append("- 高阶文学写法防误杀豁免：省笔跳斩有强事后物理余迹不判漏写；春秋冷并置与反向冷叙不判情绪不足；司马迁互见法与符合阴影防御的破戒失态瞬不误判 OOC。")
        return lines

    def assemble_writer_craft_block(
        self,
        book_data: dict[str, Any],
        card_text: str,
        *,
        pov_profile: dict[str, str] | None = None,
        char_profiles: dict[str, dict[str, str]] | None = None,
        scene_chars: Sequence[str] = (),
        motif_states: Sequence[str] = (),
        include_exemplar: bool = False,
        local_exemplars: Sequence[dict[str, Any]] = (),
        max_han: int = 650,
    ) -> list[str]:
        """Two-tier zero-style-bleed writer craft block (<=450 han regular; <=650 han key/cold-start)."""
        rt = self.infer_narrative_route(book_data)
        era = str(book_data.get("era") or "")
        genre = (book_data.get("genre_tags") or [""])[0] if isinstance(book_data.get("genre_tags"), list) else ""
        env_id = (rt.get("platform_envelope") or {}).get("id") or "paid_deep"
        reg = rt.get("aesthetic_register")

        lines: list[str] = []
        # 1. Pacing gear + info asymmetry + narrative envelope + aesthetic register
        gear_m = re.search(r"叙事档位[^\n：:]*[：:]\s*([^\n]+)", card_text)
        asym_m = re.search(r"信息差态[^\n：:]*[：:]\s*([^\n]+)", card_text)
        zoom_m = re.search(r"心理焦段[^\n：:]*[：:]\s*([^\n]+)", card_text)
        cut_m = re.search(r"转场剪辑[^\n：:]*[：:]\s*([^\n]+)", card_text)
        gear_txt = gear_m.group(1).strip() if gear_m else ("闲笔或克制节奏" if rt["delivery"] == "整稿" else "高压交锋与短句起伏")
        asym_txt = asym_m.group(1).strip() if asym_m else "同步感知，藏牌时切外部白描"
        zoom_txt = zoom_m.group(1).strip() if zoom_m else "Z3–Z4 近贴自由间接"
        reg_hint = f"｜基调[{reg['name']}]" if reg else ""
        lines.append(
            f"- 本场坐标：档位[{gear_txt}]｜信息差[{asym_txt}]｜焦段[{zoom_txt}]{reg_hint}｜{rt['primary_grammar']['writer_safe']}"
        )

        # 2. POV cognitive filter (keep defense/shadow edge intact, never truncate line 3-4)
        if pov_profile:
            for fl in self.build_pov_filter(pov_profile, card_text[:200], era=era, role="writer"):
                lines.append(f"- {fl}")

        # 2.5 Character constellation tension when paired characters share the scene
        if char_profiles and len(scene_chars) >= 2:
            for cl in self.build_constellation_tension(char_profiles, scene_chars, role="writer"):
                lines.append(f"- {cl}")

        # 3. Matched spatial blocking + chronotope / motif / conjugate / fugal-frame / 12 classical knives
        if len(scene_chars) >= 3:
            blk = self.build_spatial_blocking(scene_chars, terrain_hint=card_text[:120], role="writer")
            chrono = blk.get("chronotope") or {}
            c_tip = f"；时空体[{chrono.get('name')}]" if chrono.get("name") else ""
            lines.append(f"- 空间三角调度：{blk['triangle']}{c_tip}；隔四到六轮切一次旁观者动作防站桩。")
        for ms in list(motif_states)[:2]:
            if ms.strip():
                lines.append(f"- 母题当前物态：{ms.strip()}")

        # Match conjugate topology when triggered (affinity gated for non-blitz or explicit macro/micro cues)
        matched_conj = None
        for cj in self._data.get("conjugate_topologies") or []:
            if any(tr in card_text for tr in (cj.get("triggers") or [])):
                if env_id != "free_blitz" or cj.get("id") == "macro_micro":
                    matched_conj = cj
                    break
        if matched_conj:
            lines.append(f"- 共轭对位[{matched_conj['name']}]：{matched_conj['writer_safe']}")

        # Match fugal / heterogeneous text / mise-en-abyme device when triggered
        matched_fugal = None
        for dev in self._data.get("fugal_and_frame_devices") or []:
            if any(tr in card_text for tr in (dev.get("triggers") or [])):
                if env_id != "free_blitz" or dev.get("id") == "documentary_collage":
                    matched_fugal = dev
                    break
        if matched_fugal:
            lines.append(f"- 文本与结构装置[{matched_fugal['name']}]：{matched_fugal['writer_safe']}")

        # Match classical knife across all 12 knives (affinity-aware) or turn-taking tactic
        matched_knife = None
        for kn in self._data.get("classical_knives") or []:
            if any(tr in card_text for tr in (kn.get("triggers") or [])):
                if env_id == "free_blitz" and kn.get("id") in {"radical_ellipsis", "seasonal_evocation"}:
                    continue
                matched_knife = kn
                break
        if matched_knife:
            lines.append(f"- 场面刀法[{matched_knife['name']}]：{matched_knife['writer_safe']}")
        else:
            tactics = self._data.get("turn_taking_tactics") or []
            if tactics:
                idx = sum(ord(ch) for ch in card_text[:40]) % len(tactics)
                tac = tactics[idx]
                lines.append(f"- 话轮博弈[{tac['name']}]：{tac['writer_safe']}")

        if cut_m:
            lines.append(f"- 转场剪辑：{cut_m.group(1).strip()}（严禁用“与此同时另一边”过渡）")
        lines.append("- 微观落笔：按「外部刺激→直觉本能→动作台词」自然语序写；情绪顶点做减法（短句、精准单音节动词与具体日常动作）。")

        # 4. Tier 2 exemplar injection ONLY when requested (key/trial/cold-start/explicit)
        if include_exemplar:
            exs = self.query_prose_exemplars(
                card_text[:300],
                register=rt["register"],
                era=era,
                genre=genre,
                role="writer",
                top_k=1,
                local_exemplars=local_exemplars,
            )
            if exs:
                ex = exs[0]
                ws = ex.get("writer_safe") or {}
                tier_label = "本书作者改稿切片" if ex.get("source_tier") == "P1_author_local" else f"同语域切片·{ex.get('title')}"
                crafted = str(ws.get("crafted_draft") or "").strip().replace("\n", " ")
                moves = "；".join((ws.get("three_moves") or [])[:2])
                if crafted:
                    lines.append(f"- 语感参照（{tier_label}；只借动作密度，语调服从本书文风基准）：{crafted[:180]}")
                if moves:
                    lines.append(f"- 动刀要领：{moves[:110]}")

        sanitized: list[str] = sanitize_for_role(lines, "writer")
        # Enforce strict Han character budget
        budget = max_han if include_exemplar else min(max_han, 450)
        final_lines: list[str] = []
        used = 0
        for ln in sanitized:
            cnt = len(_HAN_CHAR_RE.findall(ln))
            if used + cnt <= budget or not final_lines:
                final_lines.append(ln)
                used += cnt
        return final_lines
