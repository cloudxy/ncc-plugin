"""CLI integration tests for narrative mastery: 3D routing, brief/pack two-tier craft, learn-diff P1 reflux, blocking, sag radar, and drills."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
NCC = ROOT / "scripts" / "cli" / "ncc_state.py"


def run_cli(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        [sys.executable, str(NCC), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if check and proc.returncode != 0:
        raise AssertionError(f"CLI failed ({proc.returncode}): {args}\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
    return proc


class NarrativeMasteryCliTests(unittest.TestCase):
    def _init_book(self, tmp: Path) -> Path:
        book = tmp / "novels" / "盐铁暗账"
        run_cli("init", str(book), "--title", "盐铁暗账", "--genre", "历史,悬疑")
        run_cli("era", str(book), "古代")
        run_cli(
            "route",
            "set",
            str(book),
            "--entry",
            "serial",
            "--format",
            "多卷长篇",
            "--platform",
            "起点",
            "--container",
            "ticking_vessel",
            "--grammar",
            "mystery_clue_core,realism_era_core",
        )
        # Create 3 character cards for POV filter & >=3 spatial triangle blocking
        cdir = book / "01-设定" / "人物卡"
        cdir.mkdir(parents=True, exist_ok=True)
        (cdir / "周账房.md").write_text(
            "# 周账房\n## 欲望\n查清三十两盐税亏空保住全家性命\n## 恐惧\n被牵连抄家\n## 伤口\n十年前替人背黑锅丢了前程\n"
            "## 声音\n账目对不上，我不敢签字。\n## 标志细节\n袖口磨白、随身带一枚缺口算盘珠\n## 关系\n受制于沈管事\n## 弧光\n正向\n",
            encoding="utf-8",
        )
        (cdir / "沈管事.md").write_text(
            "# 沈管事\n## 欲望\n把亏空推给下属\n## 恐惧\n被巡盐御史查到私账\n## 声音\n周先生，这笔账你得认。\n## 标志细节\n爱拿铜镇纸压茶盖\n## 关系\n压迫周账房\n",
            encoding="utf-8",
        )
        (cdir / "陈把头.md").write_text(
            "# 陈把头\n## 欲望\n趁乱升迁水师仓官\n## 恐惧\n白条曝光\n## 声音\n堤坝缺口急，先挪后补。\n## 标志细节\n靴底常沾江泥\n## 关系\n与沈管事暗中勾连\n",
            encoding="utf-8",
        )
        # Add motif promise + subjective knowledge item
        run_cli("promise", "add", str(book), "--type", "母题", "--content", "缺口铜算盘", "--ch", "1")
        run_cli(
            "promise",
            "touch",
            str(book),
            "MT-0001",
            "--ch",
            "2",
            "--stage",
            "2",
            "--motif-state",
            "算盘框沾了朱砂印泥且裂开一道缝",
            "--note",
            "账房冲突裂变",
        )
        run_cli(
            "know",
            "add",
            str(book),
            "--fact",
            "周账房坚信十年前是陈把头救了自己",
            "--ch",
            "1",
            "--known-by",
            "周账房",
            "--subjective",
        )
        return book

    def test_route_3d_brief_collision_and_pack_two_tier_with_p1_reflux(self):
        with tempfile.TemporaryDirectory() as td:
            book = self._init_book(Path(td))
            # Check route show JSON carries 3D narrative route
            show_out = json.loads(run_cli("route", "show", str(book), "--json").stdout)
            self.assertEqual(show_out["narrative_route"]["container"]["id"], "ticking_vessel")
            self.assertEqual(show_out["narrative_route"]["primary_grammar"]["id"], "mystery_clue_core")
            self.assertEqual(show_out["narrative_route"]["secondary_grammar"]["id"], "realism_era_core")

            # Check subjective knowledge list tag
            klist = run_cli("know", "list", str(book)).stdout
            self.assertIn("[主观偏差]", klist)

            # Register chapters 1..4 (ch4 is regular, ch3 is key)
            for seq in (1, 2, 3, 4):
                rel_file = f"04-正文/第{seq:04d}章-第{seq}章.md"
                body = book / rel_file
                body.parent.mkdir(parents=True, exist_ok=True)
                body.write_text("门槛比昨日潮，周账房把账册推过去半寸，没抬头。", encoding="utf-8")
                run_cli("chapter", "add", str(book), str(seq), "--file", rel_file)
                if seq == 3:
                    run_cli("chapter", "key", str(book), "3")
                card_p = book / "02-大纲" / "场景卡" / f"ch-{seq:04d}.md"
                card_p.parent.mkdir(parents=True, exist_ok=True)
                extra_key = (
                    "- 盲区：不知道陈把头昨夜升官\n- 阻碍：沈管事扣住白条\n- 画面：镇纸压碎茶沫\n"
                    "- 风险：再退一步全家入狱\n- 默认写法：周账房当场拍桌怒骂\n- 关键节拍：对质翻盘\n- 本场必须发生：白条对质\n"
                    if seq <= 3
                    else ""
                )
                card_p.write_text(
                    f"## 场景 1\n- 视角：周账房\n- 叙事档位：{'闲笔蓄势' if seq == 4 else '高压交锋'}\n"
                    f"- 信息差态：桌下炸弹\n- 心理焦段：Z4贴骨自由间接\n- 转场剪辑：物件叠化\n"
                    f"- 目标：周账房在鸿门宴上保住缺口铜算盘与账册，压住沈管事和陈把头\n"
                    f"- 翻转：从被动受审到反抛白条\n- 两难：交账死，不交账全家险\n- 情感：压抑反杀\n{extra_key}",
                    encoding="utf-8",
                )
                run_cli("scene", "review", str(book), str(seq), "--result", "pass", "--by", "author" if seq <= 3 else "story-editor")

            # Brief for outliner should contain 3D narrative route + 犯中求避 collision warning
            run_cli("brief", str(book), "--role", "outliner", "--seq", "4")
            brief_txt = (book / ".ncc" / "派单" / "outliner-ch-0004.md").read_text(encoding="utf-8")
            self.assertIn("三维叙事路由", brief_txt)
            self.assertIn("犯中求避预警", brief_txt)

            # Establish style anchor so ch4 is clearly a regular chapter (Tier 1: no external exemplar bleed)
            anchor = book / "03-文风" / "文风基准.md"
            anchor.parent.mkdir(parents=True, exist_ok=True)
            anchor.write_text("# 文风基准\n克制冷峻，动词精确。\n", encoding="utf-8")

            run_cli("pack", str(book), "4")
            pack4 = (book / ".ncc" / "写手包" / "ch-0004.md").read_text(encoding="utf-8")
            self.assertIn("## 本场叙事与落笔工法", pack4)
            self.assertIn("POV第一眼利害（周账房）", pack4)
            self.assertIn("空间三角调度", pack4)
            self.assertIn("算盘框沾了朱砂印泥", pack4)
            self.assertNotIn("语感参照", pack4)

            # Run learn-diff --apply to distill P1 book-local exemplar
            draft_f = Path(td) / "draft.md"
            rev_f = Path(td) / "rev.md"
            draft_f.write_text(
                "周账房缓缓走进屋子，心里非常紧张，微微抬头看着管事，轻轻放下账本说自己没有贪污。\n",
                encoding="utf-8",
            )
            rev_f.write_text(
                "门槛比昨日潮，周账房抬脚进门，袖里算盘珠硌着腕骨，只把蓝布流水账往前推了半寸。\n",
                encoding="utf-8",
            )
            ld_res = json.loads(
                run_cli("prose", "learn-diff", str(book), "--draft", str(draft_f), "--revised", str(rev_f), "--apply", "--json").stdout
            )
            self.assertGreaterEqual(ld_res["local_exemplars_saved"], 1)

            # Key chapter 3 pack must load P1 author-local exemplar first!
            run_cli("pack", str(book), "3")
            pack3 = (book / ".ncc" / "写手包" / "ch-0003.md").read_text(encoding="utf-8")
            self.assertIn("本书作者改稿切片", pack3)
            self.assertIn("蓝布流水账", pack3)

            # --no-craft disables the block cleanly
            run_cli("pack", str(book), "4", "--no-craft")
            pack4_off = (book / ".ncc" / "写手包" / "ch-0004.md").read_text(encoding="utf-8")
            self.assertNotIn("## 本场叙事与落笔工法", pack4_off)

    def test_prose_blocking_clinic_quiet_gear_coach_drills_and_sag_radar(self):
        with tempfile.TemporaryDirectory() as td:
            book = self._init_book(Path(td))
            # prose blocking
            blk = json.loads(run_cli("prose", "blocking", str(book), "--chars", "周账房,沈管事,陈把头", "--json").stdout)
            self.assertEqual(len(blk["elements"]), 4)
            self.assertIn("主攻/施压", blk["triangle"])

            # clinic mediocrity-check respects explicit G2 闲笔蓄势 gravity protection
            b4_rel = "04-正文/第0004章-补蓑.md"
            b4 = book / b4_rel
            b4.parent.mkdir(parents=True, exist_ok=True)
            b4.write_text("老汉把油布蓑衣摊在炕席上，一针一线缝补领口。院外铜锣响了两声。", encoding="utf-8")
            run_cli("chapter", "add", str(book), "4", "--file", b4_rel)
            sc4 = book / "02-大纲" / "场景卡" / "ch-0004.md"
            sc4.parent.mkdir(parents=True, exist_ok=True)
            sc4.write_text("## 场景 1\n- 视角：周账房\n- 叙事档位：G2 闲笔蓄势\n- 目标：修补旧算盘与关系对话\n- 翻转：冷暖暗涌\n- 两难：说还是不说\n- 情感：静\n", encoding="utf-8")
            mc = json.loads(run_cli("clinic", "mediocrity-check", str(book), "4").stdout)
            self.assertTrue(mc["explicit_quiet_gear"])
            self.assertTrue(mc["quiet_gravity_protected"])
            self.assertFalse(mc["mediocre"])

            # coach drill includes new master drills (11 total)
            drills = json.loads(run_cli("coach", "drill", str(book), "--skill", "希区柯克桌下炸弹", "--json").stdout)
            self.assertEqual(drills["skill"], "希区柯克桌下炸弹")
            self.assertGreaterEqual(len(drills["available_skills"]), 11)

            # Mid-Book Sag Radar triggers on vanished core character + single-color mood in sandbox
            for seq in range(1, 13):
                if seq != 4:
                    rel_f = f"04-正文/第{seq:04d}章-第{seq}章.md"
                    bf = book / rel_f
                    bf.parent.mkdir(parents=True, exist_ok=True)
                    bf.write_text("正文测试。", encoding="utf-8")
                    run_cli("chapter", "add", str(book), str(seq), "--file", rel_f)
                run_cli("chapter", "mood", str(book), str(seq), "压", "--colors", "燃")
                scp = book / "02-大纲" / "场景卡" / f"ch-{seq:04d}.md"
                scp.parent.mkdir(parents=True, exist_ok=True)
                if seq == 1:
                    scp.write_text("## 场景 1\n- 视角：周账房\n- 目标：陈把头初现鸿门宴\n- 翻转：A到B\n- 两难：选\n- 情感：燃\n", encoding="utf-8")
                else:
                    scp.write_text("## 场景 1\n- 视角：周账房\n- 目标：独自查账鸿门宴\n- 翻转：A到B\n- 两难：选\n- 情感：燃\n", encoding="utf-8")
            sb = run_cli("sandbox", str(book), "--from", "5", "--to", "12").stdout
            self.assertIn("中盘防塌腰雷达", sb)
            self.assertIn("陈把头", sb)
            self.assertIn("情绪调色板单一预警", sb)


if __name__ == "__main__":
    unittest.main()
