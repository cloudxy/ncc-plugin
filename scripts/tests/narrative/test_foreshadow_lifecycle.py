"""Slice 1a CLI tests: planned/unknown/resolve_unverified/missing-anchor promise gates, reader-now, pack, and sandbox."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STATE = ROOT / "scripts" / "cli" / "ncc_state.py"

CARD_TMPL = """# ch-{seq:04d} 场景卡

## 场景 1
- 视角：林渊
- 目标：查明边城暗记来源
- 两难：掀桌暴露底牌或隐忍丢掉人证
- 情感：压抑警觉
- 盲区：不知道暗记背后另有买家
- 阻碍：客栈老板遮掩旧账
- 翻转：逼出半枚焦痕铜片
- 画面：冷灶铁灰味与残火微光
- 风险：引来城卫封锁客栈
- 默认写法：直接质问掌柜拿到答案
- 变化：锁定旧库房方位
- 必保：{must}
"""


def run_cli(*args):
    proc = subprocess.run(
        [sys.executable, str(STATE), *map(str, args)],
        capture_output=True,
        text=True,
    )
    return proc.returncode, proc.stdout + proc.stderr


class ForeshadowLifecycleCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ncc-1a-cli-"))
        self.book = self.tmp / "测试书"
        code, out = run_cli("init", self.book, "--title", "伏笔生命周期测试", "--genre", "仙侠", "--mode", "混合")
        self.assertEqual(code, 0, out)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def ok(self, *args):
        code, out = run_cli(*args)
        self.assertEqual(code, 0, out)
        return out

    def bad(self, *args):
        code, out = run_cli(*args)
        self.assertNotEqual(code, 0, out)
        return out

    def write(self, rel: str, text: str):
        p = self.book / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, "utf-8")

    def _promises_path(self) -> Path:
        return self.book / "06-台账/承诺台账.json"

    def _setup_ch(self, seq: int, must: str = "推进明线", done: bool = False):
        self.ok("chapter", "add", self.book, seq, "--file", f"04-正文/第{seq:04d}章.md")
        self.write(f"04-正文/第{seq:04d}章.md", "夜雨落满石阶，铁炉余烬未冷。" * 210)
        self.write(f"02-大纲/场景卡/ch-{seq:04d}.md", CARD_TMPL.format(seq=seq, must=must))
        self.ok("scene", "review", self.book, seq, "--result", "pass", "--by", "author")
        if done:
            if seq <= 3:
                self.ok("chapter", "pick", self.book, seq, "--version", "A")
            self.ok("complete", self.book, seq, "--words", 3000, "--hard", "pass")

    def test_planned_promise_isolation_and_explicit_plant_ch_gate(self):
        self._setup_ch(1, done=True)
        self._setup_ch(2, must="暗线计划不该漏入写手包 FS-0001")

        # Add a planned dark line (unplanted, window 1-2 would be overdue if treated as planted)
        out = self.ok(
            "promise", "add", self.book,
            "--type", "伏笔", "--line", "暗线", "--strength", "5",
            "--content", "尚未埋下的黑玉符", "--ch", "0", "--planned", "--window", "1-2",
            "--cover", "焦黑玉扣明面", "--truth", "魔尊封印核心真相",
        )
        self.assertIn("FS-0001", out)

        # Author list shows [待埋] and does NOT flag as planted 逾期
        lst = self.ok("promise", "list", self.book)
        self.assertIn("[待埋]", lst)
        self.assertNotIn(" 逾期", lst)

        # reader-now hides planned promise
        rn2 = self.ok("reader-now", self.book, 2)
        self.assertNotIn("FS-0001", rn2)

        # pack hides planned surface_cover AND blocks truth leak
        self.ok("pack", self.book, 2)
        pack2 = (self.book / ".ncc/写手包/ch-0002.md").read_text("utf-8")
        self.assertNotIn("焦黑玉扣明面", pack2)
        self.assertNotIn("魔尊封印核心真相", pack2)

        # Scene card leaking planned truth is blocked by pack AND error message does NOT echo plaintext truth!
        self.write("02-大纲/场景卡/ch-0002.md", CARD_TMPL.format(seq=2, must="提及魔尊封印核心真相"))
        self.ok("scene", "review", self.book, 2, "--result", "pass", "--by", "author")
        err_leak = self.bad("pack", self.book, 2)
        self.assertIn("未核实或未埋设伏笔真相", err_leak)
        self.assertIn("FS-0001", err_leak)
        self.assertNotIn("魔尊封印核心真相", err_leak)

        # Planned allows reschedule and drop, but blocks touch/resolve without --plant-ch
        self.ok("promise", "reschedule", self.book, "FS-0001", "--window", "4-8", "--note", "顺延至第4章埋设")
        err_touch = self.bad("promise", "touch", self.book, "FS-0001", "--ch", "2", "--note", "推进")
        self.assertIn("--plant-ch", err_touch)
        err_res = self.bad("promise", "resolve", self.book, "FS-0001", "--ch", "2", "--note", "回收")
        self.assertIn("--plant-ch", err_res)

        # With explicit --plant-ch 1, touch promotes to planted and allows normal progression
        self.ok("promise", "touch", self.book, "FS-0001", "--ch", "2", "--plant-ch", "1", "--note", "确认第1章已埋并第2章擦碰")
        doc = json.loads(self._promises_path().read_text("utf-8"))
        self.assertEqual(doc["items"][0]["plan_state"], "planted")
        self.assertEqual(doc["items"][0]["created_ch"], 1)
        self.assertEqual(doc["items"][0]["status"], "推进中")

        # Now ch 2 pack injects surface cover while still isolating truth
        self.write("02-大纲/场景卡/ch-0002.md", CARD_TMPL.format(seq=2, must="擦碰 FS-0001"))
        self.ok("scene", "review", self.book, 2, "--result", "pass", "--by", "author")
        self.ok("pack", self.book, 2)
        pack2_after = (self.book / ".ncc/写手包/ch-0002.md").read_text("utf-8")
        self.assertIn("焦黑玉扣明面", pack2_after)
        self.assertNotIn("魔尊封印核心真相", pack2_after)

        # Sandbox does NOT count planned dark lines toward the 5 active dark line cap
        for i in range(6):
            self.ok(
                "promise", "add", self.book,
                "--type", "伏笔", "--line", "暗线",
                "--content", f"计划暗线{i}", "--ch", "0", "--planned", "--window", "5-9",
            )
        sb = self.ok("sandbox", self.book, "--from", "1", "--to", "6")
        self.assertNotIn("暗线池超载预警", sb)
        self.assertIn("待埋设窗口临近", sb)

    def test_unknown_missing_anchor_and_unverified_resolve_fail_closed_until_verify(self):
        self._setup_ch(1, done=True)
        self._setup_ch(2, must="普通推进 FS-0001 FS-0002")
        self._setup_ch(10, must="第10章核查")

        # Seed legacy synthesized created_ch=1/悬置 + unverified resolved_ch=10 + missing anchor
        self._promises_path().write_text(
            json.dumps(
                {
                    "items": [
                        {
                            "id": "FS-0001",
                            "type": "伏笔",
                            "line": "暗线",
                            "content": "旧合成1章悬置",
                            "surface_cover": "旧铜环明面",
                            "true_meaning": "旧铜环核心秘辛",
                            "strength": 5,
                            "created_ch": 1,
                            "status": "悬置",
                            "plan_state": "unknown",
                            "progress": [],
                            "resolved_ch": None,
                        },
                        {
                            "id": "FS-0002",
                            "type": "伏笔",
                            "line": "暗线",
                            "content": "旧合成回收10章",
                            "surface_cover": "冰裂玉佩明面",
                            "true_meaning": "冰裂玉佩绝密真义",
                            "strength": 5,
                            "created_ch": 1,
                            "window": [1, 10],
                            "status": "已兑现",
                            "plan_state": "unknown",
                            "resolve_unverified": True,
                            "raw_resolved_ch": 10,
                            "progress": [],
                            "resolved_ch": None,
                        },
                    ]
                },
                ensure_ascii=False,
                indent=2,
            ),
            "utf-8",
        )

        # CLI mutations blocked on unknown
        for bad_cmd in (
            ("promise", "touch", self.book, "FS-0001", "--ch", "2"),
            ("promise", "resolve", self.book, "FS-0001", "--ch", "2"),
            ("promise", "reschedule", self.book, "FS-0001", "--window", "5-9", "--note", "顺延"),
            ("promise", "drop", self.book, "FS-0001", "--ch", "2", "--compensation", "交代"),
        ):
            err = self.bad(*bad_cmd)
            self.assertIn("promise verify", err)

        # Pack at ch 2 hides unknown surface_cover and does NOT leak truth
        self.ok("pack", self.book, 2)
        pack2 = (self.book / ".ncc/写手包/ch-0002.md").read_text("utf-8")
        self.assertNotIn("旧铜环明面", pack2)
        self.assertNotIn("旧铜环核心秘辛", pack2)
        self.assertNotIn("冰裂玉佩绝密真义", pack2)

        # Pack at ch 10 MUST NOT reveal FS-0002 truth while resolve_unverified=True, and error omits plaintext truth
        self.write("02-大纲/场景卡/ch-0010.md", CARD_TMPL.format(seq=10, must="涉及冰裂玉佩绝密真义"))
        self.ok("scene", "review", self.book, 10, "--result", "pass", "--by", "author")
        err10 = self.bad("pack", self.book, 10)
        self.assertIn("未核实或未埋设伏笔真相", err10)
        self.assertIn("FS-0002", err10)
        self.assertNotIn("冰裂玉佩绝密真义", err10)

        # reader-now unverified warning returns ONLY safe locator (no raw content/truth)
        rn2_author = self.ok("reader-now", self.book, 2)
        self.assertIn("FS-0001", rn2_author)
        self.assertNotIn("旧铜环核心秘辛", rn2_author)
        self.assertNotIn("旧合成1章悬置", rn2_author)

        # Author explicitly verifies FS-0001 as planted at ch 1 and FS-0002 as resolved at ch 10
        self.ok("promise", "verify", self.book, "FS-0001", "--state", "planted", "--plant-ch", "1", "--note", "作者核定")
        self.ok("promise", "verify", self.book, "FS-0002", "--resolved-ch", "10", "--plant-ch", "1", "--note", "作者核定回收")

        # Now FS-0001 can be touched and appears in ch 2 pack surface_cover (truth still isolated)
        self.ok("promise", "touch", self.book, "FS-0001", "--ch", "2", "--note", "核定后正常推进")
        self.ok("pack", self.book, 2)
        pack2_ok = (self.book / ".ncc/写手包/ch-0002.md").read_text("utf-8")
        self.assertIn("旧铜环明面", pack2_ok)
        self.assertNotIn("旧铜环核心秘辛", pack2_ok)

        # Now FS-0002 truth is allowed at ch 10 (verified resolved_ch=10), still blocked at ch 2!
        self.ok("pack", self.book, 10)
        pack10_ok = (self.book / ".ncc/写手包/ch-0010.md").read_text("utf-8")
        self.assertIn("冰裂玉佩绝密真义", pack10_ok)
        self.write("02-大纲/场景卡/ch-0002.md", CARD_TMPL.format(seq=2, must="提前泄露冰裂玉佩绝密真义"))
        self.ok("scene", "review", self.book, 2, "--result", "pass", "--by", "author")
        err2_hist = self.bad("pack", self.book, 2)
        self.assertIn("未揭晓伏笔真相", err2_hist)

    def test_everyday_planning_vs_postwrite_and_tentative_decision_ch0_compat(self):
        # 1. Founding tentative decision with --ch 0 remains compatible across status, list, and reader-now alerts
        td_out = self.ok(
            "promise", "add", self.book,
            "--type", "暂定决策", "--content", "书魂定稿", "--ch", "0", "--deadline", "2",
        )
        self.assertIn("TD-0001", td_out)
        self._setup_ch(1, done=True)
        self._setup_ch(2, done=True)
        self._setup_ch(3, done=True)
        rn4 = self.ok("reader-now", self.book, 4)
        self.assertIn("TD-0001", rn4)
        self.assertIn("书魂定稿", rn4)

        # 2. Normal `promise add` WITHOUT `--planned` for future unwritten chapter 5 auto-records plan_state="planned"
        self.ok(
            "promise", "add", self.book,
            "--type", "伏笔", "--line", "暗线", "--content", "第五章才埋的暗箭",
            "--ch", "5", "--window", "8-12", "--cover", "生锈箭簇", "--truth", "CNRY_FUTURE_AUTO_PLANNED",
        )
        # 3. Post-write `promise add` WITHOUT `--planned` for already-written chapter 1 auto-records plan_state="planted"
        self.ok(
            "promise", "add", self.book,
            "--type", "伏笔", "--line", "暗线", "--content", "第一章正文已写伏笔",
            "--ch", "1", "--window", "4-8", "--cover", "焦痕铁扣", "--truth", "CNRY_WRITTEN_AUTO_PLANTED",
        )
        items = {it["id"]: it for it in json.loads(self._promises_path().read_text("utf-8"))["items"]}
        self.assertEqual(items["FS-0001"]["plan_state"], "planned")
        self.assertEqual(items["FS-0002"]["plan_state"], "planted")
        self.assertIn("chapter_written", items["FS-0002"].get("plant_evidence", []))

        # Read-only reader-now at ch 4 sees FS-0002 (planted), hides FS-0001 (planned)
        rn4_after = self.ok("reader-now", self.book, 4)
        waiting = rn4_after.split("**在等什么")[1].split("**情绪在哪")[0]
        self.assertIn("FS-0002", waiting)
        self.assertNotIn("FS-0001", waiting)

        # After ch 5 is written, confirming FS-0001 via `promise verify --state planted --plant-ch 5` transitions it cleanly
        self._setup_ch(5, done=True)
        self.ok("promise", "verify", self.book, "FS-0001", "--state", "planted", "--plant-ch", "5")
        rn6 = self.ok("reader-now", self.book, 6)
        self.assertIn("FS-0001", rn6)

        # Negative counterexample: registering a promise on an unwritten planned chapter 6 BEFORE prose exists
        # records plan_state="planned" and does NOT satisfy water-chapter check for ch 6
        self.ok("chapter", "add", self.book, 6, "--file", "04-正文/第0006章.md")
        self.ok("promise", "add", self.book, "--type", "伏笔", "--line", "暗线", "--content", "未写第6章规划暗线", "--ch", "6")
        items2 = {it["id"]: it for it in json.loads(self._promises_path().read_text("utf-8"))["items"]}
        self.assertEqual(items2["FS-0003"]["plan_state"], "planned")
        self.bad("water", self.book, 6)

    def test_r2_1a_02_promise_verify_resolved_ch_clears_stale_planted_and_expected_anchors(self):
        self._promises_path().write_text(
            json.dumps(
                {
                    "items": [
                        {
                            "id": "FS-0001",
                            "type": "伏笔",
                            "line": "暗线",
                            "content": "遗失埋设与期望锚点",
                            "surface_cover": "断碑明面",
                            "true_meaning": "断碑绝密真义",
                            "created_ch": None,
                            "raw_created_ch": 3,
                            "planted_chapter_id": "retired-planted-id",
                            "expected_chapter_id": "retired-expected-id",
                            "resolved_chapter_id": "retired-resolved-id",
                            "chapter_anchor_missing": True,
                            "resolve_unverified": True,
                            "window": [3, 10],
                            "status": "待核",
                            "plan_state": "unknown",
                            "progress": [],
                            "resolved_ch": None,
                        },
                        {
                            "id": "FS-0002",
                            "type": "伏笔",
                            "line": "暗线",
                            "content": "需改写原埋设章锚点",
                            "surface_cover": "旧铁盒明面",
                            "true_meaning": "旧铁盒绝密真义",
                            "created_ch": 4,
                            "planted_chapter_id": "ch4-old-anchor",
                            "expected_chapter_id": "ch10-healthy-anchor",
                            "resolve_unverified": True,
                            "window": [4, 10],
                            "status": "已兑现",
                            "plan_state": "unknown",
                            "progress": [],
                            "resolved_ch": None,
                        },
                    ]
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        self.ok("promise", "verify", self.book, "FS-0001", "--resolved-ch", "10", "--plant-ch", "1")
        self.ok("promise", "verify", self.book, "FS-0002", "--resolved-ch", "10", "--plant-ch", "2")
        items = {it["id"]: it for it in json.loads(self._promises_path().read_text("utf-8"))["items"]}

        fs1 = items["FS-0001"]
        self.assertEqual(fs1["created_ch"], 1)
        self.assertEqual(fs1["resolved_ch"], 10)
        self.assertEqual(fs1["status"], "已兑现")
        self.assertEqual(fs1["plan_state"], "planted")
        self.assertNotIn("planted_chapter_id", fs1)
        self.assertNotIn("expected_chapter_id", fs1)
        self.assertNotIn("resolved_chapter_id", fs1)
        self.assertNotIn("chapter_anchor_missing", fs1)
        self.assertNotIn("resolve_unverified", fs1)

        fs2 = items["FS-0002"]
        self.assertEqual(fs2["created_ch"], 2)
        self.assertEqual(fs2["resolved_ch"], 10)
        self.assertNotIn("planted_chapter_id", fs2)
        self.assertNotIn("resolved_chapter_id", fs2)
        self.assertNotIn("resolve_unverified", fs2)

    def test_r3_1a_01_promise_verify_planted_and_planned_clear_unverified_resolve_and_allow_touch(self):
        self._setup_ch(1, done=True)
        self._setup_ch(2, done=True)
        self._promises_path().write_text(
            json.dumps(
                {
                    "items": [
                        {
                            "id": "FS-0001",
                            "type": "伏笔",
                            "line": "暗线",
                            "content": "未核实回收核定回已埋设",
                            "surface_cover": "古铜铃明面",
                            "true_meaning": "古铜铃绝密真义",
                            "created_ch": 1,
                            "resolved_ch": None,
                            "raw_resolved_ch": 3,
                            "resolved_chapter_id": "ch3-retired",
                            "resolve_unverified": True,
                            "resolve_evidence": ["legacy_unverified"],
                            "chapter_anchor_missing": True,
                            "window": [1, 8],
                            "status": "已兑现",
                            "plan_state": "unknown",
                            "progress": [],
                        },
                        {
                            "id": "FS-0002",
                            "type": "伏笔",
                            "line": "暗线",
                            "content": "未核实回收核定回待埋设",
                            "surface_cover": "残缺玉笏明面",
                            "true_meaning": "残缺玉笏绝密真义",
                            "created_ch": 1,
                            "resolved_ch": None,
                            "raw_resolved_ch": 3,
                            "resolved_chapter_id": "ch3-retired",
                            "resolve_unverified": True,
                            "resolve_evidence": ["legacy_unverified"],
                            "chapter_anchor_missing": True,
                            "window": [2, 10],
                            "status": "已兑现",
                            "plan_state": "unknown",
                            "progress": [],
                        },
                    ]
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        # Verify back to planted -> clears all resolution/unverified fields and immediately unblocks touch & reader-now
        self.ok("promise", "verify", self.book, "FS-0001", "--state", "planted", "--plant-ch", "1")
        self.ok("promise", "touch", self.book, "FS-0001", "--ch", "2", "--note", "核定回已埋设后正常推进")
        rn3 = self.ok("reader-now", self.book, 3)
        self.assertIn("FS-0001", rn3)

        # Verify back to planned -> clears all resolution/unverified fields and allows subsequent touch --plant-ch
        self.ok("promise", "verify", self.book, "FS-0002", "--state", "planned")
        items_mid = {it["id"]: it for it in json.loads(self._promises_path().read_text("utf-8"))["items"]}
        for pid in ("FS-0001", "FS-0002"):
            self.assertIsNone(items_mid[pid]["resolved_ch"])
            for stale_key in ("resolve_unverified", "resolved_chapter_id", "raw_resolved_ch", "resolve_evidence", "chapter_anchor_missing", "dropped_ch"):
                self.assertNotIn(stale_key, items_mid[pid])
        self.assertEqual(items_mid["FS-0002"]["plan_state"], "planned")
        self.assertEqual(items_mid["FS-0002"]["status"], "开放")
        self.ok("promise", "touch", self.book, "FS-0002", "--ch", "2", "--plant-ch", "2", "--note", "从待埋设正式埋设")


if __name__ == "__main__":
    unittest.main()
