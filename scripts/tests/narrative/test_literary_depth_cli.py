"""CLI integration tests for literary depth upgrade: soul register/paradox, conjugate sandbox, prose prosody, clinic exemption, and 18 drills."""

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


class LiteraryDepthCliTests(unittest.TestCase):
    def test_soul_literary_fields_conjugate_sandbox_prosody_clinic_and_18_drills(self):
        with tempfile.TemporaryDirectory() as td:
            book = Path(td) / "novels" / "霜降暗账"
            run_cli("init", str(book), "--title", "霜降暗账", "--genre", "历史,文学")
            run_cli(
                "soul",
                str(book),
                "--question",
                "秩序与仁义不可兼得时，人能保住哪一半？",
                "--answer",
                "宁以身抵责，不欺暗室。",
                "--injustice",
                "层层火耗把顶层轻笔变成底层死局。",
                "--ending",
                "闸开城保，印落人亡。",
                "--register",
                "苍凉参差",
                "--paradox",
                "开闸保下游十二万府城民 vs 护堤保上游三千围垦户",
                "--irony-arc",
                "为守契约亲手铸成毁约死局",
                "--status",
                "确定",
            )
            run_cli("render", str(book))
            intent = (book / "author-intent.md").read_text(encoding="utf-8")
            self.assertIn("审美基调：苍凉参差", intent)
            self.assertIn("伦理悖论（善善相撞）：开闸保下游十二万府城民", intent)
            self.assertIn("命运反讽方向：为守契约亲手铸成毁约死局", intent)

            # Register chapter 1 & 2, bind two conjugate promises (macro <-> micro)
            for seq in (1, 2):
                rel = f"04-正文/第{seq:04d}章-试章.md"
                fp = book / rel
                fp.parent.mkdir(parents=True, exist_ok=True)
                fp.write_text(
                    "十月廿三，霜降。\n前院寿席报官燕三十六两；后巷善堂记路毙脚夫领草席八百四十文。\n"
                    "天亮后他在井台把柴刀摁进木盆，水色透出一缕淡红，顺砖缝洇开。\n",
                    encoding="utf-8",
                )
                run_cli("chapter", "add", str(book), str(seq), "--file", rel)

            pid_a = run_cli(
                "promise", "add", str(book), "--type", "悬念", "--line", "明线", "--content", "户部加征二厘折耗朱批", "--ch", "1"
            ).stdout.split()[1]
            pid_b = run_cli(
                "promise",
                "add",
                str(book),
                "--type",
                "伏笔",
                "--line",
                "暗线",
                "--content",
                "运河船户雪夜按手印卖船",
                "--ch",
                "1",
                "--conjugate-with",
                pid_a,
            ).stdout.split()[1]
            plist = run_cli("promise", "list", str(book)).stdout
            self.assertIn(f"共轭:{pid_a}", plist)
            self.assertIn(f"共轭:{pid_b}", plist)

            # Touch only pid_a in ch2 while partner stays silent -> sandbox triggers conjugate decoupling reminder
            run_cli("promise", "touch", str(book), pid_a, "--ch", "2", "--note", "朱批下达省府")
            sb1 = run_cli("sandbox", str(book), "--from", "2", "--to", "5").stdout
            self.assertIn("共轭叙事对位提醒", sb1)

            # Touch conjugate partner pid_b in ch2 -> reminder clears
            run_cli("promise", "touch", str(book), pid_b, "--ch", "2", "--note", "码头税卡按三道火耗加码")
            sb2 = run_cli("sandbox", str(book), "--from", "2", "--to", "5").stdout
            self.assertNotIn("共轭叙事对位提醒", sb2)

            # prose prosody CLI works on book + seq
            pros = json.loads(run_cli("prose", "prosody", str(book), "1", "--json").stdout)
            self.assertEqual(pros["plastic_idiom_count"], 0)
            self.assertGreaterEqual(pros["crisp_mono_verb_count"], 2)

            # prose blocking CLI outputs chronotope
            blk_md = run_cli("prose", "blocking", str(book), "--chars", "周掌柜,税吏,学徒", "--terrain", "曲尺高柜台与门槛").stdout
            self.assertIn("时空体诗学隐喻", blk_md)

            # clinic mediocrity-check grants literary exemption for 省笔/春秋笔法 scene card
            ch4_rel = "04-正文/第0004章-省笔.md"
            (book / ch4_rel).write_text("风灯熄了。次日井台木盆倒出一缕淡红水迹。", encoding="utf-8")
            run_cli("chapter", "add", str(book), "4", "--file", ch4_rel)
            sc4 = book / "02-大纲" / "场景卡" / "ch-0004.md"
            sc4.parent.mkdir(parents=True, exist_ok=True)
            sc4.write_text(
                "## 场景 1\n- 视角：周掌柜\n- 叙事档位：省笔计白当黑\n- 目标：留白余迹\n- 翻转：隐忍到决绝\n- 两难：走或留\n- 情感：冷\n",
                encoding="utf-8",
            )
            mc = json.loads(run_cli("clinic", "mediocrity-check", str(book), "4").stdout)
            self.assertTrue(mc["quiet_gravity_protected"])
            self.assertFalse(mc["mediocre"])

            # coach drill now has 18 skills & coach critique flags plastic idioms
            drill = json.loads(run_cli("coach", "drill", str(book), "--skill", "骨相白描与动词差", "--json").stdout)
            self.assertEqual(drill["skill"], "骨相白描与动词差")
            self.assertEqual(len(drill["available_skills"]), 18)

            sludge_f = Path(td) / "sludge.md"
            sludge_f.write_text(
                "他百感交集、五味杂陈，内心早已心乱如麻。这意味着一切都结束了，他悲痛欲绝、痛不欲生。\n",
                encoding="utf-8",
            )
            crit = json.loads(run_cli("coach", "critique", str(sludge_f), "--json").stdout)
            tags = {it["tag"] for ann in crit["paragraph_annotations"] for it in ann["items"]}
            self.assertIn("四字套词淤积", tags)
            self.assertIn("惨事配惨词煽情过载", tags)
            self.assertIn("喂饭式满溢解释", tags)

            # N0 Fix 3: scheme plan --creed + brief soul paradox/irony_arc
            run_cli(
                "scheme",
                "plan",
                str(book),
                "--title",
                "泄洪封闸局",
                "--archetype",
                "QM-01",
                "--villain",
                "守闸官",
                "--villain-chips",
                "手握抚台泄洪红印令与下游粮仓兵权",
                "--blind-spot",
                "误以为西圩老弱已在三更前撤出山口",
                "--fallback",
                "开闸后主动交印赴衙以身抵责",
                "--creed",
                "牺牲三千户保十二万府城民命与官道粮仓，是我唯一守得住的大义",
            )
            scheme_files = list((book / "02-大纲" / "博弈局").glob("SC-*.md"))
            self.assertTrue(scheme_files)
            self.assertIn("思想复调反命题", scheme_files[0].read_text(encoding="utf-8"))
            self.assertIn("牺牲三千户保十二万府城民命", scheme_files[0].read_text(encoding="utf-8"))

            run_cli("brief", str(book), "--role", "outliner", "--seq", "1")
            out_brief = (book / ".ncc" / "派单" / "outliner-ch-0001.md").read_text(encoding="utf-8")
            self.assertIn("书魂悖论与反讽锁", out_brief)
            self.assertIn("开闸保下游十二万府城民", out_brief)

            # N0 Fix 1/2: dialogue-box constellation tensions
            cdir = book / "01-设定" / "人物卡"
            cdir.mkdir(parents=True, exist_ok=True)
            (cdir / "陈木匠.md").write_text(
                "# 陈木匠\n## 欲望\n护住幼子\n## 恐惧\n灭门惨祸\n## 声音\n切厚些。\n## 标志细节\n卷刃柴刀\n## 关系\n守闸官｜暗影分身｜同源守诺却走上反路\n",
                encoding="utf-8",
            )
            (cdir / "守闸官.md").write_text(
                "# 守闸官\n## 欲望\n保住十二万府城民\n## 恐惧\n南坝溃决\n## 声音\n这绞盘得转。\n## 标志细节\n湿透的官印\n## 关系\n陈木匠｜X型共轭｜立场互换\n",
                encoding="utf-8",
            )
            dbox = json.loads(run_cli("prose", "dialogue-box", str(book), "--chars", "陈木匠,守闸官", "--json").stdout)
            self.assertTrue(dbox["constellation_tensions"])

            # N0 Fix 6: eval/literary_anchors mech + prepare smoke test
            eval_cli = ROOT / "scripts" / "cli" / "ncc_eval.py"
            lit_dir = ROOT / "eval" / "literary_anchors"
            mech_p = subprocess.run(
                [sys.executable, str(eval_cli), "mech", "--anchors-dir", str(lit_dir)],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )
            self.assertEqual(mech_p.returncode, 0, mech_p.stdout + mech_p.stderr)
            self.assertIn("PASS L01-省笔跳斩与春秋冷叙对照", mech_p.stdout)
            prep_dir = Path(td) / "lit_eval_run"
            prep_p = subprocess.run(
                [sys.executable, str(eval_cli), "prepare", str(prep_dir), "--runs", "1", "--anchors-dir", str(lit_dir)],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )
            self.assertEqual(prep_p.returncode, 0, prep_p.stdout + prep_p.stderr)
            self.assertTrue((prep_dir / "packets" / "M01.md").is_file())


if __name__ == "__main__":
    unittest.main()
