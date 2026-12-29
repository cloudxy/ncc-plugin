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

from .vetting import sanitize_for_role

_SUBSTRATE: dict[str, Any] = json.loads(
    files("ncc_shared.resources").joinpath("craft_substrate.json").read_text(encoding="utf-8")
)
SERIAL_NINE_HARD_GATES: tuple[str, ...] = tuple(_SUBSTRATE["serial_nine_hard_gates"])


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

    def __init__(self, substrate: dict[str, Any] | None = None) -> None:
        self._data: dict[str, Any] = _SUBSTRATE if substrate is None else substrate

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
        for ch in self._data["craft_methods"]:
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
