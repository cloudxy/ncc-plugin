#!/usr/bin/env python3
"""ncc_state.py / check_chapter.py 自测。运行: python3 scripts/tests/narrative/test_ncc_state.py"""
import json
import sys
import re
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

TEST_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_ROOT = TEST_ROOT.parent
REPO_ROOT = SCRIPTS_ROOT.parent
sys.path.insert(0, str(SCRIPTS_ROOT))
from cli import ncc_state as ncc  # noqa: E402
STATE = str(SCRIPTS_ROOT / "cli/ncc_state.py")
CHECK = str(SCRIPTS_ROOT / "cli/check_chapter.py")
EVAL = str(SCRIPTS_ROOT / "cli/ncc_eval.py")

SCENE_FULL = """# ch-{seq:04d} 场景卡

## 场景 1
- 视角：陆言　盲区：不知道林家已经报了警
- 目标：拿回父亲的工牌　阻碍：保安队长
- 翻转：从"求人"到"被人求"
- 两难：当众揭穿（代价：父亲丢工作）还是忍下（代价：被看轻）
- 情感：先憋后燃，留一点不安
- 画面：工牌在雨里反光
- 风险：比上一场多了警察这一方
- 默认写法：主角亮出底牌，众人震惊
- 关键节拍：揭穿的那一刻
"""
SCENE_SHORT = """## 场景 1
- 视角：陆言
- 目标：借到钱
- 翻转：从有退路到没有退路
- 两难：卖掉玉佩还是求林家
- 情感：压
"""


def run(*args, script=STATE, env=None):
    full_env = None
    if env:
        import os
        full_env = {**os.environ, **env}
    r = subprocess.run([sys.executable, script, *map(str, args)], capture_output=True, text=True, env=full_env)
    return r.returncode, r.stdout + r.stderr


class Base(unittest.TestCase):
    MODE = "混合"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.book = Path(self.tmp.name) / "测试书"
        code, out = run("init", self.book, "--title", "测试书", "--genre", "都市,诡异", "--mode", self.MODE)
        self.assertEqual(code, 0, out)

    def tearDown(self):
        self.tmp.cleanup()

    def ok(self, *args):
        code, out = run(*args)
        self.assertEqual(code, 0, out)
        return out

    def bad(self, *args, code=1):
        c, out = run(*args)
        self.assertEqual(c, code, out)
        return out

    def book_json(self):
        return json.loads((self.book / "book.json").read_text("utf-8"))

    def summary(self):
        """承诺汇总不存进 book.json（派生数据现算，七律一）。"""
        return ncc.promise_summary(self.book, self.book_json())

    def fill_review(self, rel, answer="作者已确认"):
        """复盘文件：生成区块外的「（待填）」由作者与角色写上判断。"""
        p = self.book / rel
        head, sep, tail = p.read_text("utf-8").partition(ncc.GEN_END)
        p.write_text(head + sep + tail.replace("（待填）", answer), "utf-8")

    def write(self, rel, text):
        p = self.book / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, "utf-8")
        return p

    def add(self, seq, key=False):
        f = f"04-正文/第{seq:04d}章-x.md"
        self.write(f, "正文" * 10)
        self.ok("chapter", "add", self.book, seq, "--file", f, *(["--key"] if key else []))
        return f

    def ready(self, seq):
        key = next(c for c in self.book_json()["chapters"] if c["seq"] == seq)["key"]
        self.write(f"02-大纲/场景卡/ch-{seq:04d}.md", SCENE_FULL.format(seq=seq))
        self.ok("scene", "review", self.book, seq, "--result", "pass", "--by", "author" if key else "story-editor")
        return key

    def finish(self, seq, key=False):
        self.add(seq, key)
        if self.ready(seq):
            self.ok("chapter", "pick", self.book, seq, "--version", "B")
        self.ok("complete", self.book, seq, "--words", 3000, "--hard", "pass")


class TestInitAndSoul(Base):
    def test_init_layout(self):
        d = self.book_json()
        self.assertEqual(d["schema_version"], ncc.SCHEMA)
        self.assertNotIn("promises", d)
        self.assertEqual(d["stage"], "founding")
        self.assertEqual(d["experience_level"], "新手")
        self.assertEqual(d["mode"], "混合")
        for rel in ("06-台账/承诺台账.json", "06-台账/知情台账.json", "06-台账/知识台账.json",
                    "06-台账/状态事件.json", "author-intent.md", "current-focus.md",
                    "00-策划/作者种子.md", "02-大纲/场景卡"):
            self.assertTrue((self.book / rel).exists(), rel)
        self.assertIn("书魂", (self.book / "author-intent.md").read_text("utf-8"))
        self.assertIn("最先出现的是什么画面", (self.book / "00-策划/作者种子.md").read_text("utf-8"))

    def test_soul_gate(self):
        self.assertIn("主题之问", self.bad("gate", self.book, "soul"))
        self.ok("soul", self.book, "--question", "Q", "--answer", "A", "--injustice", "I",
                "--ending", "E", "--status", "暂定")
        self.assertIn("最晚决定点", self.bad("gate", self.book, "soul"))
        self.ok("soul", self.book, "--deadline", "第一卷卷复盘")
        self.assertIn("主契约", self.bad("gate", self.book, "soul"))
        self.ok("contract", self.book, "--main", "凡人逆袭＋守护", "--poison", "主角降智,长期憋屈不反击")
        self.ok("gate", self.book, "soul")
        self.ok("gate", self.book, "soul", "--action", "pass", "--quote", "就这样")
        self.assertEqual(self.book_json()["stage"], "settings")

    def test_force_pass_needs_quote(self):
        self.bad("gate", self.book, "soul", "--action", "pass")
        self.bad("gate", self.book, "soul", "--action", "pass", "--force")
        self.ok("gate", self.book, "soul", "--action", "pass", "--force", "--quote", "先开写")
        g = self.book_json()["gates"]["soul"]
        self.assertEqual(g["status"], "passed")
        self.assertTrue(g["forced_over"])

    def test_level_mode_arc(self):
        self.ok("level", self.book, "老手")
        self.bad("level", self.book, "大神")
        self.ok("mode", self.book, "园丁")
        self.bad("mode", self.book, "随便")
        self.ok("soul", self.book, "--arc", "平弧")
        self.bad("soul", self.book, "--arc", "螺旋")
        d = self.book_json()
        self.assertEqual((d["experience_level"], d["mode"], d["soul"]["arc"]), ("老手", "园丁", "平弧"))


class TestSettingsGate(Base):
    def test_character_card_and_arc_required(self):
        self.write("01-设定/世界观圣经.md", "圣经")
        self.write("01-设定/力量体系.md", "量纲")
        rows = "\n".join(f"| 词{i} | 1 | a | b | 9 |" for i in range(30))
        self.write("01-设定/设定词典.md", "| 词条 | 首现章计划 | 读者已知 | 完整真相 | 计划揭示章 |\n|---|---|---|---|---|\n" + rows)
        out = self.bad("gate", self.book, "settings")
        self.assertIn("人物卡", out)
        self.assertIn("弧光", out)
        self.write("01-设定/人物卡/陆言.md", "欲望 需要 恐惧 伤口 声音")
        self.ok("soul", self.book, "--arc", "正向")
        self.assertIn("社会洞察", self.bad("gate", self.book, "settings"))
        self.write("01-设定/世界观圣经.md", "# 圣经\n## 社会洞察\n| 规矩 | 为什么 | 谁受益 | 谁受害 | 主角在哪 | 不公 |\n"
                   "|---|---|---|---|---|---|\n| 夜班不开灯 | 省电 | 厂方 | 工人 | 守夜 | 弱者付成本 |\n## 世界秘密\n")
        self.assertIn("类目研判", self.bad("gate", self.book, "settings"))
        self.ok("setting", "none", self.book, "--why", "都市日常，势力只有一家工厂，圣经里一段就够")
        self.ok("gate", self.book, "settings")


class TestOutlineGateByMode(unittest.TestCase):
    def gate(self, mode, files, promise):
        with tempfile.TemporaryDirectory() as t:
            book = Path(t) / "书"
            run("init", book, "--title", "书", "--mode", mode)
            for rel in files:
                p = book / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("内容", "utf-8")
            if promise:
                run("promise", "add", book, "--type", "悬念", "--content", "x", "--ch", 1)
            return run("gate", book, "outline")[0]

    def test_modes(self):
        self.assertEqual(self.gate("园丁", ["02-大纲/总纲.md"], False), 0)
        self.assertEqual(self.gate("混合", ["02-大纲/总纲.md"], True), 1)
        self.assertEqual(self.gate("混合", ["02-大纲/总纲.md", "02-大纲/卷纲/卷1.md"], True), 0)
        self.assertEqual(self.gate("建筑师", ["02-大纲/总纲.md", "02-大纲/卷纲/卷1.md"], True), 1)
        self.assertEqual(self.gate("建筑师", ["02-大纲/总纲.md", "02-大纲/卷纲/卷1.md", "02-大纲/章纲/ch-0001.md",
                                           "02-大纲/章纲/ch-0002.md", "02-大纲/章纲/ch-0003.md"], True), 0)


class TestSceneLayer(Base):
    def test_story_first_guard(self):
        self.add(5)
        self.assertIn("故事审", self.bad("chapter", "mark", self.book, 5, "drafting"))
        self.assertIn("缺场景卡", self.bad("scene", "check", self.book, 5))
        self.write("02-大纲/场景卡/ch-0005.md", "## 场景 1\n- 视角：陆言\n- 目标：x\n")
        self.assertIn("翻转", self.bad("scene", "review", self.book, 5, "--result", "pass", "--by", "story-editor"))
        self.write("02-大纲/场景卡/ch-0005.md", SCENE_SHORT)
        self.ok("scene", "check", self.book, 5)
        self.ok("scene", "review", self.book, 5, "--result", "pass", "--by", "story-editor")
        self.ok("chapter", "mark", self.book, 5, "drafting")

    def test_edit_after_review_needs_rereview(self):
        self.add(6)
        self.write("02-大纲/场景卡/ch-0006.md", SCENE_SHORT)
        self.ok("scene", "review", self.book, 6, "--result", "pass", "--by", "story-editor")
        self.write("02-大纲/场景卡/ch-0006.md", SCENE_SHORT + "\n补一句")
        self.assertIn("改动", self.bad("chapter", "mark", self.book, 6, "drafting"))

    def test_key_chapter_needs_full_card_author_and_pick(self):
        self.add(1)                                  # 第 1–3 章默认关键章
        self.write("02-大纲/场景卡/ch-0001.md", SCENE_SHORT)
        self.assertIn("盲区", self.bad("scene", "check", self.book, 1))
        self.write("02-大纲/场景卡/ch-0001.md", SCENE_FULL.format(seq=1))
        self.assertIn("作者", self.bad("scene", "review", self.book, 1, "--result", "pass", "--by", "story-editor"))
        self.ok("scene", "review", self.book, 1, "--result", "pass", "--by", "author")
        self.assertIn("选定", self.bad("complete", self.book, 1, "--words", 3000, "--hard", "pass"))
        self.ok("chapter", "pick", self.book, 1, "--version", "B", "--note", "B 的反转更意外")
        self.bad("complete", self.book, 1, "--words", 3000, "--hard", "fail")
        self.ok("complete", self.book, 1, "--words", 3000, "--hard", "pass")

    def test_pick_only_for_key(self):
        self.add(9)
        self.assertIn("不是关键章", self.bad("chapter", "pick", self.book, 9, "--version", "A"))
        self.ok("chapter", "key", self.book, 9)
        self.ok("chapter", "pick", self.book, 9, "--version", "A")


class TestSlimming(Base):
    def test_scene_next_and_batch_review(self):
        out = self.ok("scene", "next", self.book)
        self.assertIn("第 1–3 章", out)
        self.ok("mode", self.book, "建筑师")
        self.assertIn("第 1–5 章", self.ok("scene", "next", self.book))
        for seq in (4, 5, 6):
            self.add(seq)
            self.write(f"02-大纲/场景卡/ch-{seq:04d}.md", SCENE_SHORT)
        self.ok("chapter", "key", self.book, 6)
        out = self.bad("scene", "review", self.book, 4, 5, 6, "--result", "pass", "--by", "story-editor")
        self.assertIn("整批未写入", out)
        self.assertEqual(self.book_json()["chapters"][0]["scenes"]["review"], "pending")
        self.ok("chapter", "key", self.book, 6, "--off")
        self.ok("scene", "review", self.book, 4, 5, 6, "--result", "pass", "--by", "story-editor")
        self.assertTrue(all(c["scenes"]["review"] == "passed" for c in self.book_json()["chapters"]))
        self.assertIn("第 7–11 章", self.ok("scene", "next", self.book))

    def test_pack_contents_and_soul_guard(self):
        self.ok("soul", self.book, "--question", "谁有资格定义一个人的价值", "--answer", "A", "--injustice", "I", "--ending", "E")
        self.write("01-设定/人物卡/陆言.md", "# 陆言\n## 欲望\n拿回工牌\n## 恐惧\n父亲丢工作\n## 声音\n\"行，我记着。\"\n")
        self.write("00-策划/作者种子.md", "| # | 问题 | 回答 |\n|---|---|---|\n| 1 | 画面 | 雨里的工牌 |\n| 2 | 在乎的问题 | 不该出现 |\n")
        self.ok("fact", "set", self.book, "陆言", "高三", "--ch", 0)
        self.write("01-设定/设定词典.md", "| 词条 | 首现章计划 | 读者已知 | 完整真相 | 计划揭示章 |\n|---|---|---|---|---|\n| 陆言 | 1 | 高三学生 | 死亡之书的宿主 | 卷二 |\n")
        self.add(4)
        self.assertIn("故事审", self.bad("pack", self.book, 4))
        self.write("02-大纲/场景卡/ch-0004.md", SCENE_SHORT)
        self.ok("scene", "review", self.book, 4, "--result", "pass", "--by", "story-editor")
        self.ok("pack", self.book, 4, "--note", "注意雨声")
        pack = (self.book / ".ncc/写手包/ch-0004.md").read_text("utf-8")
        for key in ("写作简报", "读者此刻", "人物声音", "拿回工牌", "我记着", "雨里的工牌", "陆言 = 高三", "注意雨声"):
            self.assertIn(key, pack)
        self.assertIn("读者目前知道「高三学生」", pack)
        self.assertIn("### 篇幅", pack)
        self.assertIn("本章 3000–5000 字", pack)
        self.assertIn(f"python3 {STATE} words", pack)   # 写手包里的命令指向能运行的入口
        self.assertIn("不用指尖、指节、喉结", pack)
        for banned in ("不该出现", "谁有资格定义", "硬伤", "审稿清单", "死亡之书的宿主"):
            self.assertNotIn(banned, pack)
        self.write("02-大纲/场景卡/ch-0004.md", SCENE_SHORT + "- 主题：谁有资格定义一个人的价值\n")
        self.ok("scene", "review", self.book, 4, "--result", "pass", "--by", "story-editor")
        self.assertIn("书魂原文", self.bad("pack", self.book, 4))

    def test_review_plan_and_delta(self):
        self.add(4)
        self.assertIn("不派", self.ok("review", "plan", self.book, 4))
        self.ok("promise", "add", self.book, "--type", "爽点欠账", "--content", "退婚", "--ch", 1)
        self.ok("promise", "resolve", self.book, "P-0001", "--ch", 4)
        self.assertIn("本章兑现", self.ok("review", "plan", self.book, 4))
        self.assertIn("开篇", self.plan_opening())
        self.write("04-正文/第0004章-x.md", "第一段\n\n第二段改了\n\n第三段")
        self.ok("review", "plan", self.book, 4)
        self.write("04-正文/第0004章-x.md", "第一段\n\n第二段又改了\n\n第三段")
        out = self.ok("review", "delta", self.book, 4)
        self.assertIn("第二段又改了", out)
        self.assertNotIn("第一段", out)
        self.assertIn("没有改动", self.ok("review", "delta", self.book, 4))

    def plan_opening(self):
        self.add(2)
        return self.ok("review", "plan", self.book, 2)


class TestChaptersAndPromises(Base):
    def test_hook_and_retry(self):
        self.add(4)
        self.bad("chapter", "add", self.book, 4, "--file", "x.md")
        self.ok("chapter", "hook", self.book, 4, "--type", "悬念", "--intensity", 4)
        self.bad("chapter", "hook", self.book, 4, "--type", "悬念", "--intensity", 9)
        self.bad("chapter", "mark", self.book, 4, "done")
        for _ in range(3):
            self.ok("chapter", "retry", self.book, 4)
        self.assertEqual(self.book_json()["chapters"][0]["status"], "failed")

    def test_mood_palette_and_legacy(self):
        self.add(4)
        self.ok("chapter", "mood", self.book, 4, "放", "--colors", "燃,悲")
        self.ok("chapter", "mood", self.book, 4, "释放")
        self.bad("chapter", "mood", self.book, 4, "放", "--colors", "开心")
        self.assertEqual(self.book_json()["chapters"][0]["mood"]["tension"], "放")

    def test_promise_lifecycle_and_water(self):
        self.bad("water", self.book, 2)
        out = self.ok("promise", "add", self.book, "--type", "悬念", "--content", "门后是什么",
                      "--ch", 1, "--strength", 4, "--window", "5-8")
        pid = out.split()[1]
        self.ok("water", self.book, 1)
        self.ok("promise", "touch", self.book, pid, "--ch", 2, "--note", "门缝有光")
        self.ok("water", self.book, 2)
        self.bad("water", self.book, 3)
        self.bad("promise", "drop", self.book, pid, "--ch", 3, "--compensation", " ")
        self.ok("promise", "resolve", self.book, pid, "--ch", 6)
        self.bad("promise", "touch", self.book, pid, "--ch", 7)
        self.assertEqual(self.summary()["resolved"], 1)

    def test_option_and_motif_do_not_count_against_water(self):
        self.ok("promise", "add", self.book, "--type", "期权", "--content", "老人手上的旧伤", "--ch", 3)
        self.ok("promise", "add", self.book, "--type", "母题", "--content", "雨中的工牌", "--ch", 3)
        self.bad("water", self.book, 3)
        out = self.ok("promise", "add", self.book, "--type", "名场面", "--content", "守城夜", "--ch", 3)
        self.assertTrue(out.split()[1].startswith("SC-"))
        self.ok("water", self.book, 3)

    def test_tentative_decision_needs_deadline_and_goes_overdue(self):
        self.bad("promise", "add", self.book, "--type", "暂定决策", "--content", "反派身份", "--ch", 1)
        self.ok("promise", "add", self.book, "--type", "暂定决策", "--content", "反派身份",
                "--ch", 1, "--deadline", 2)
        for seq in (4, 5, 6):
            self.finish(seq)
        self.assertEqual(self.summary()["overdue"], 1)
        self.assertIn("逾期", self.ok("status", self.book))

    def test_window_overdue(self):
        self.ok("promise", "add", self.book, "--type", "伏笔", "--content", "玉佩", "--ch", 1, "--window", "1-1")
        self.finish(4)
        self.assertEqual(self.summary()["overdue"], 1)


class TestKnowledgeFactsReaderNow(Base):
    def test_know_and_reader_now(self):
        out = self.ok("know", "add", self.book, "--fact", "主角是剑仙转世", "--ch", 1,
                      "--known-by", "读者,主角", "--unknown-to", "反派甲")
        kid = out.split()[1]
        self.ok("promise", "add", self.book, "--type", "爽点欠账", "--content", "当众打脸反派甲",
                "--ch", 1, "--strength", 5)
        now = self.ok("reader-now", self.book, 3)
        self.assertIn("反派甲 还不知道", now)
        self.assertIn("当众打脸反派甲", now)
        self.ok("know", "learn", self.book, kid, "--who", "反派甲", "--ch", 4)
        self.assertIn("无登记的信息差", self.ok("reader-now", self.book, 5))

    def test_reader_now_losses_and_colors(self):
        ev = self.book / "06-台账/状态事件.json"
        ev.write_text(json.dumps({"events": [{"entity": "陆言", "chapter": 4, "attribute": "失去",
                                              "old": "父亲的工作", "new": "无"}]}, ensure_ascii=False), "utf-8")
        for seq in (4, 5, 6):
            self.add(seq)
            self.ok("chapter", "mood", self.book, seq, "压", "--colors", "虐")
        now = self.ok("reader-now", self.book, 7)
        self.assertIn("最近失去了什么", now)
        self.assertIn("父亲的工作", now)
        self.assertIn("情绪「虐」", now)

    def test_fact_conflict(self):
        self.ok("fact", "set", self.book, "青云城到落霞镇", "三日", "--ch", 2, "--category", "距离")
        self.ok("fact", "set", self.book, "青云城到落霞镇", "三日", "--ch", 9)
        self.bad("fact", "set", self.book, "青云城到落霞镇", "一日", "--ch", 12)
        self.ok("fact", "set", self.book, "青云城到落霞镇", "一日", "--ch", 12, "--override")
        facts = json.loads((self.book / "06-台账/知识台账.json").read_text("utf-8"))["facts"]
        self.assertEqual(facts["青云城到落霞镇"]["history"][0]["value"], "三日")


class TestOpeningGate(Base):
    def test_opening_requirements(self):
        for seq in (1, 2, 3):
            self.finish(seq)
        out = self.bad("gate", self.book, "opening")
        self.assertIn("盲评", out)
        self.assertIn("签约点未落地", out)
        self.write("05-审稿/blind-ch-0001-0003.md", "盲评")
        self.assertIn("记忆测试", self.bad("gate", self.book, "opening"))
        self.write("05-审稿/blind-ch-0001-0003.md", "盲评\n## 记忆测试\n记住了工牌")
        for pt in ("主角与欲望", "世界的不公", "主角的机会", "第一次小兑现", "长线钩子"):
            self.ok("sign", self.book, pt, "--ch", 2)
        out = self.bad("gate", self.book, "opening")
        for key in ("1 个读者画像", "本书校准段", "文风指纹"):
            self.assertIn(key, out)
        self.write("05-审稿/blind-ch-0001-0003-老白.md", "盲评\n## 记忆测试\n记住了雨")
        self.ok("style", self.book, "--from-chapters", 1)
        tpl = (self.book / "03-文风/文风基准.md").read_text("utf-8")
        self.assertIn("## 本书校准段", tpl)
        self.write("03-文风/文风基准.md", tpl.replace("<从作者旧文或第 1 章定稿里摘 2–3 段", "雨" * 120 + "\n<从作者旧文或第 1 章定稿里摘 2–3 段"))
        self.ok("gate", self.book, "opening")

    def test_volume_gate_outside_review(self):
        self.assertIn("不在卷复盘阶段", self.bad("gate", self.book, "volume"))


class TestLoops(Base):
    def serial(self):
        d = self.book_json()
        d["stage"] = "serial"
        (self.book / "book.json").write_text(json.dumps(d, ensure_ascii=False), "utf-8")

    def test_unit_needs_review_before_close(self):
        self.ok("unit", "open", self.book, "--start", 4, "--title", "工厂夜班")
        self.bad("unit", "open", self.book, "--start", 5)
        self.finish(4)
        report = self.ok("report", self.book, "unit")
        for sec in ("暂定决策", "故事审", "下一单元", "失去", "读者数据"):
            self.assertIn(sec, report)
        self.assertIn("复盘", self.bad("unit", "close", self.book, "--end", 4))
        self.write("00-策划/复盘/单元-U1.md", report)                 # 只把底稿贴进去、没写判断：拦下
        self.assertIn("（待填）", self.bad("unit", "close", self.book, "--end", 4))
        (self.book / "00-策划/复盘/单元-U1.md").unlink()
        self.ok("report", self.book, "unit", "--write")              # 底稿进生成区块，区块外留作者写判断的小节
        text = (self.book / "00-策划/复盘/单元-U1.md").read_text("utf-8")
        self.assertEqual(text.count(ncc.GEN_BEGIN), 1)
        self.assertIn("## 下一单元\n\n（待填）", text)
        self.fill_review("00-策划/复盘/单元-U1.md")
        self.ok("report", self.book, "unit", "--write")              # 刷新数据，判断不丢
        self.assertIn("作者已确认", (self.book / "00-策划/复盘/单元-U1.md").read_text("utf-8"))
        self.ok("unit", "close", self.book, "--end", 4)

    def test_volume_cycle(self):
        self.serial()
        self.ok("promise", "add", self.book, "--type", "伏笔", "--content", "玉佩", "--ch", 1, "--window", "2-3")
        self.finish(4)
        self.ok("volume", "end", self.book, "--end", 4)
        self.assertEqual(self.book_json()["stage"], "volume")
        out = self.bad("gate", self.book, "volume")
        self.assertIn("卷1.md", out)
        self.assertIn("逾期", out)
        self.ok("report", self.book, "volume", "--write")
        self.fill_review("00-策划/复盘/卷1.md")
        self.assertIn("强化", self.bad("promise", "reschedule", self.book, "FS-0001", "--window", "8-10", "--note", " "))
        self.ok("promise", "reschedule", self.book, "FS-0001", "--window", "8-10", "--note", "第 6 章再露一角")
        self.ok("soul", self.book, "--status", "暂定", "--deadline", "第一卷卷复盘")
        self.assertIn("D7", self.bad("gate", self.book, "volume"))
        self.ok("soul", self.book, "--status", "确定")
        self.ok("gate", self.book, "volume", "--action", "pass", "--quote", "进第二卷")
        d = self.book_json()
        self.assertEqual(d["stage"], "serial")
        self.assertEqual([(v["n"], v["status"]) for v in d["volumes"]], [(1, "closed"), (2, "open")])
        self.assertEqual(d["volumes"][1]["start"], 5)

    def test_finale(self):
        self.bad("finale", "begin", self.book)
        self.serial()
        self.ok("promise", "add", self.book, "--type", "悬念", "--content", "门后", "--ch", 1)
        self.ok("finale", "begin", self.book)
        out = self.bad("gate", self.book, "finale")
        for key in ("P-0001", "书魂", "收束清单", "全书", "技艺库"):
            self.assertIn(key, out)
        self.ok("promise", "resolve", self.book, "P-0001", "--ch", 300)
        self.ok("soul", self.book, "--question", "Q", "--answer", "A", "--injustice", "I", "--ending", "E", "--status", "确定")
        self.ok("report", self.book, "finale", "--write")
        self.fill_review("00-策划/收束清单.md")
        self.write("00-策划/复盘/全书.md", "全书复盘")
        self.ok("craft", "init", self.book)
        lib = self.book.parent / "_作者" / "技艺库" / "测试书.md"
        self.assertIn("条目表是空的", self.bad("gate", self.book, "finale"))
        lib.write_text(lib.read_text("utf-8") + "| 1 | 平弧主角被亲人质疑时追读最高 | 第48–60章 | 守护型主契约 | 平弧、守护 |\n", "utf-8")
        self.ok("gate", self.book, "finale", "--action", "pass", "--quote", "完本")
        self.assertEqual(self.book_json()["stage"], "finished")

    def test_feedback_calibration_in_report(self):
        self.ok("unit", "open", self.book, "--start", 4)
        self.finish(4)
        self.bad("feedback", "add", self.book, "--ch", 4, "--source", "猜的", "--kind", "追读", "--value", 3)
        self.ok("feedback", "add", self.book, "--ch", 4, "--source", "模拟", "--kind", "追读", "--value", 4)
        self.ok("feedback", "add", self.book, "--ch", 4, "--source", "真实", "--kind", "追读", "--value", "62%")
        self.assertIn("模拟 4｜真实 62%", self.ok("report", self.book, "unit"))

    def test_publish_buffer_and_team_log(self):
        for seq in (4, 5):
            self.finish(seq)
        self.ok("chapter", "publish", self.book, "--upto", 4)
        self.assertIn("低于存稿线", self.ok("status", self.book))
        self.bad("team", "set", self.book, "校长", "老王")
        code, out = run("team", "set", self.book, "主笔", "小李", env={"NCC_ACTOR": "老王"})
        self.assertEqual(code, 0, out)
        self.assertIn("主笔: 小李", self.ok("team", "list", self.book))
        log = (self.book / ".ncc/操作日志.jsonl").read_text("utf-8").strip().splitlines()
        last = json.loads(log[-1])
        self.assertEqual((last["actor"], last["argv"][0]), ("老王", "team"))
        self.assertFalse(any(json.loads(x)["argv"][0] == "status" for x in log))


KNOW_OK = """| 知识点 | 学科 | 写成什么 | 来源 | 状态 |
|---|---|---|---|---|
| 当天月相 | 天文 | 农历初三，傍晚西天一弯月牙 | 月相与日期对照 | 已核 |
| 行军里程 | 历史 | 一日三十里 | 《左传》 | 已核 |
| 丹炉火候 | 化学 | 火色由红转白 | —— | 待核 |
"""


class TestKnowledge(Base):
    def card(self, seq, extra=""):
        self.add(seq)
        self.write(f"02-大纲/场景卡/ch-{seq:04d}.md", SCENE_SHORT + extra)
        self.ok("scene", "review", self.book, seq, "--result", "pass", "--by", "story-editor")

    def test_plan_and_check(self):
        self.card(4)
        self.card(5, "- 知识：月相；行军里程\n")
        out = self.ok("knowledge", "plan", self.book, 4, 5)
        self.assertIn("第 5 章：月相；行军里程", out)
        self.assertIn("派 scholar（一次）做第 5 章", out)
        self.assertIn("不派", self.ok("knowledge", "plan", self.book, 4))
        self.assertIn("缺知识点清单", self.bad("knowledge", "check", self.book, 5))
        self.write("02-大纲/知识点/ch-0005.md", KNOW_OK.replace("| 天文 |", "| 星象学 |").replace("| 月相与日期对照 |", "| —— |"))
        out = self.bad("knowledge", "check", self.book, 5)
        self.assertIn("不是 24 张卡之一", out)
        self.assertIn("没有来源", out)
        self.write("02-大纲/知识点/ch-0005.md", KNOW_OK.replace("火色由红转白", "炉温升到八百度"))
        self.assertIn("宁缺律", self.bad("knowledge", "check", self.book, 5))
        self.write("02-大纲/知识点/ch-0005.md", KNOW_OK)
        self.assertIn("3 条，待核 1 条", self.ok("knowledge", "check", self.book, 5))

    def test_complete_and_pack(self):
        self.card(5, "- 知识：月相\n")
        self.assertIn("知识点清单不合格", self.bad("complete", self.book, 5, "--words", 3000, "--hard", "pass"))
        self.write("02-大纲/知识点/ch-0005.md", KNOW_OK)
        self.ok("pack", self.book, 5)
        pack = (self.book / ".ncc/写手包/ch-0005.md").read_text("utf-8")
        self.assertIn("本章知识点", pack)
        self.assertIn("火色由红转白（待核：不写具体数字和术语", pack)
        self.assertNotIn("《左传》", pack)
        self.ok("complete", self.book, 5, "--words", 3000, "--hard", "pass")
        self.assertIn("待核知识点 1", self.ok("status", self.book))

    def test_era_study_and_warnings(self):
        self.bad("era", self.book, "唐朝")
        self.ok("era", self.book, "古代")
        self.bad("study", self.book, "--add", "占星")
        self.assertIn("天文、宗教神话民俗", (self.ok("study", self.book, "--add", "天文"), self.ok("study", self.book, "--add", "民俗"))[1])
        f = "04-正文/第0004章-x.md"
        self.write(f, "字" * 3200 + "他掏出手机。我令尊说了。初三夜里，一轮明月挂在天上。")
        self.ok("chapter", "add", self.book, 4, "--file", f)
        self.ok("chapter", "hook", self.book, 4, "--type", "悬念", "--intensity", 3)
        self.ok("promise", "add", self.book, "--type", "悬念", "--content", "x", "--ch", 4)
        self.ok("fact", "set", self.book, "初三", "月牙", "--ch", 1)
        code, out = run(self.book, 4, script=CHECK)
        self.assertEqual(code, 0, out)
        for key in ("时代错置词", "手机", "敬称用在自己身上", "月相与日期可能不符", "初三=月牙"):
            self.assertIn(key, out)

    def test_volume_report_knowledge(self):
        d = self.book_json()
        d["stage"] = "serial"
        (self.book / "book.json").write_text(json.dumps(d, ensure_ascii=False), "utf-8")
        self.card(4, "- 知识：月相\n")
        self.write("02-大纲/知识点/ch-0004.md", KNOW_OK)
        self.ok("feedback", "add", self.book, "--ch", 4, "--source", "真实", "--kind", "出戏", "--value", "天文", "--note", "满月日期不对")
        self.ok("volume", "end", self.book, "--end", 4)
        out = self.ok("report", self.book, "volume")
        self.assertIn("## 底蕴", out)
        self.assertIn("天文：知识点 1 条，待核 0 条；出戏 1 处", out)
        self.assertIn("化学：知识点 1 条，待核 1 条", out)


class TestMaterials(Base):
    def add_material(self, *extra):
        return self.ok("material", "add", self.book, "--content", "凌晨四点换岗，接班的人先摸暖气片",
                       "--source", "作者 2019 年物流园夜班", "--use", "底层人物的疲惫", *extra)

    def test_add_list_check(self):
        out = self.add_material("--domain", "社会", "--trust", "亲历")
        self.assertIn("M-0001", out)
        self.assertTrue(list((self.book / "素材/乙-人间").glob("M-0001-*.md")))
        self.ok("material", "add", self.book, "--content", "医院走廊里有人蹲着吃泡面", "--source", "表姐讲的",
                "--use", "陪护的狼狈", "--trust", "转述", "--shared")
        self.assertTrue(list((self.book.parent / "_作者" / "素材").rglob("MS-0001-*.md")))
        self.bad("material", "add", self.book, "--content", "x", "--source", "y", "--use", "z", "--domain", "占星")
        self.bad("material", "add", self.book, "--content", "x", "--source", "y", "--use", "z", "--trust", "听说")
        out = self.ok("material", "check", self.book)
        self.assertIn("2 张", out)
        self.assertIn("至少 10 张", out)
        self.write("素材/未分/M-0002-坏卡.md", "# M-0002 坏卡\n- 来源：\n- 内容：x\n")
        out = self.bad("material", "check", self.book)
        self.assertIn("缺「来源」", out)
        self.assertIn("缺「可用处」", out)
        self.assertIn("M-0001", self.ok("material", "list", self.book, "--domain", "社会"))

    def test_scene_reference_pack_and_report(self):
        self.add_material("--trust", "亲历")
        self.ok("material", "add", self.book, "--content", "医院走廊里有人蹲着吃泡面", "--source", "表姐讲的",
                "--use", "陪护的狼狈", "--trust", "转述")
        self.add(4)
        self.write("02-大纲/场景卡/ch-0004.md", SCENE_SHORT + "- 素材：M-0009\n")
        self.assertIn("素材卡不存在", self.bad("scene", "check", self.book, 4))
        self.write("02-大纲/场景卡/ch-0004.md", SCENE_SHORT + "- 素材：M-0001、M-0002\n")
        self.ok("scene", "review", self.book, 4, "--result", "pass", "--by", "story-editor")
        self.ok("pack", self.book, 4)
        pack = (self.book / ".ncc/写手包/ch-0004.md").read_text("utf-8")
        self.assertIn("素材 M-0001：凌晨四点换岗", pack)
        self.assertIn("能认出本人的细节都要换掉", pack)
        self.assertNotIn("物流园夜班", pack)            # 来源不进写手包
        self.ok("unit", "open", self.book, "--start", 4)
        self.ok("complete", self.book, 4, "--words", 3000, "--hard", "pass")
        rep = self.ok("report", self.book, "unit")
        self.assertIn("## 素材", rep)
        self.assertIn("M-0001（第4章）", rep)
        self.assertIn("素材: 2 张", self.ok("status", self.book))


class TestLearning(Base):
    """M6：文风指纹、读者画像热力、偏好演化、技艺库回灌。"""

    def test_style_fingerprint_and_drift(self):
        old = Path(self.tmp.name) / "旧文"
        old.mkdir()
        para = "陆言把手套摘下来。他先去摸暖气片，摸完才打卡。夜班的灯只开一半。" * 6
        (old / "旧文1.md").write_text("\n".join([para] * 30), "utf-8")
        out = self.ok("style", self.book, "--sample", old)
        self.assertIn("不足 10000 字", out)
        self.assertIn("校准段候选", out)
        fp = json.loads((self.book / "03-文风/文风指纹.json").read_text("utf-8"))
        self.assertEqual((fp["source"], fp["person"], fp["enough"]), ("旧文样本", "第三人称", False))
        self.assertTrue((self.book / "03-文风/文风基准.md").exists())
        self.assertIn("文风指纹: 旧文样本", self.ok("status", self.book))
        f = "04-正文/第0004章-开端.md"
        self.write(f, "\n".join(["我说：“你别再说了，我真的全都知道，你什么都不用再讲了。”"] * 120))
        self.ok("chapter", "add", self.book, 4, "--file", f)
        code, out = run(self.book, 4, script=CHECK)
        self.assertIn("文风：对话占比", out)
        self.assertIn("人称像是第一人称", out)

    def test_personas_heat_and_calibration(self):
        for persona, follow, drop in (("目标读者", 4, "段12"), ("老白", 2, "第12段"), ("小白", 5, "段3")):
            self.ok("feedback", "add", self.book, "--ch", 2, "--source", "模拟", "--kind", "追读", "--value", follow,
                    "--persona", persona)
            self.ok("feedback", "add", self.book, "--ch", 2, "--source", "模拟", "--kind", "弃读", "--value", drop,
                    "--persona", persona)
        self.ok("feedback", "add", self.book, "--ch", 2, "--source", "模拟", "--kind", "略读", "--value", "段12", "--persona", "懂行读者")
        self.ok("feedback", "add", self.book, "--ch", 2, "--source", "模拟", "--kind", "出戏", "--value", "医学",
                "--note", "抢救流程不对", "--persona", "懂行读者")
        self.bad("feedback", "add", self.book, "--ch", 2, "--source", "模拟", "--kind", "打分", "--value", 3)
        self.add(2)
        out = self.ok("heat", self.book, "--ch", "1-3")
        self.assertIn("| 第2章 | 4 | 2 | 5 |", out)
        self.assertIn("第2章 第12段：███ 3", out)
        self.assertIn("抢救流程不对", out)
        self.assertIn("老白", self.ok("feedback", "list", self.book))

    def test_preferences_evolve(self):
        root = self.book.parent
        prefs = root / "_作者" / "偏好.json"
        self.assertEqual(json.loads(prefs.read_text("utf-8"))["creationHistory"][-1]["title"], "测试书")
        prefs.write_text(json.dumps({"favoriteGenres": [{"name": "都市诡异", "weight": 3}], "dislikes": ["圣母主角"],
                                     "preferredPerspective": "第三人称限知", "typicalChapterCount": [200, 400]},
                                    ensure_ascii=False), "utf-8")
        out = self.ok("pref", "show", root)
        self.assertIn("题材：都市诡异 3.0⭐", out)
        self.assertIn("视角：第三人称限知", out)
        self.assertIn("雷点（硬约束，不衰减）：圣母主角", out)
        self.ok("pref", "like", self.book, "--key", "主契约", "--value", "凡人逆袭")
        self.bad("pref", "reject", root, "--key", "主契约", "--value", "无敌流")
        self.ok("pref", "reject", root, "--key", "主契约", "--value", "无敌流", "--note", "不想写没有代价的赢")
        out = self.ok("pref", "show", root, "--key", "主契约")
        self.assertLess(out.index("凡人逆袭"), out.index("无敌流"))
        self.assertIn("无敌流 -2.0（作者否决过，不首推）", out)
        self.assertIn("撤销", self.ok("pref", "confirm", root, "--key", "主契约", "--value", "无敌流"))
        data = json.loads(prefs.read_text("utf-8"))
        self.assertEqual((data["version"], data["settings"]["typicalChapterCount"]), (2, [200, 400]))
        for it in data["items"]:
            if it["value"] == "都市诡异":
                it["last"] = (datetime.now() - timedelta(days=365)).isoformat(timespec="seconds")  # 一年前：按 180 天半衰期约剩四分之一
        prefs.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        self.assertRegex(self.ok("pref", "show", root, "--key", "题材"), r"都市诡异 0\.[67]")

    def test_craft_library_feeds_next_book(self):
        root = self.book.parent
        lib = root / "_作者" / "技艺库" / "上一本.md"
        lib.parent.mkdir(parents=True, exist_ok=True)
        lib.write_text("# 技艺库：上一本\n- 题材：都市、诡异\n- 主契约：凡人逆袭＋守护\n\n| # | 条目 | 证据 | 适用条件 | 标签 |\n|---|---|---|---|---|\n"
                       "| 1 | 平弧主角被亲人质疑时追读最高 | 第48–60章追读+12% | 守护型主契约 | 平弧 |\n"
                       "| 2 | 宫斗戏的称谓要先立表 | 第3章出戏 | 古代宫廷 | 宫斗 |\n", "utf-8")
        self.ok("soul", self.book, "--question", "Q", "--answer", "A", "--injustice", "I", "--ending", "E", "--status", "确定")
        self.ok("contract", self.book, "--main", "凡人逆袭＋守护", "--poison", "主角降智")
        self.assertIn("技艺库里有别的书的 2 条经验", self.bad("gate", self.book, "soul"))
        out = self.ok("craft", "read", self.book)
        self.assertIn("平弧主角被亲人质疑时追读最高", out)
        self.assertIn("《上一本》1 条", out)                    # 宫斗那条与本书无关，列在"其他"
        self.assertTrue((self.book / "00-策划/技艺库摘录.md").exists())
        self.ok("gate", self.book, "soul")


class TestEval(unittest.TestCase):
    """M7：锚定章回归评测。"""

    def test_mech_regression(self):
        code, out = run("mech", script=EVAL)
        self.assertEqual(code, 0, out)
        self.assertIn("PASS A06-干净对照", out)

    def test_prepare_and_score(self):
        with tempfile.TemporaryDirectory() as t:
            rd = Path(t) / "run1"
            code, out = run("prepare", rd, "--runs", 2, script=EVAL)
            self.assertEqual(code, 0, out)
            packets = sorted((rd / "packets").glob("*.md"))
            self.assertEqual(len(packets), 12)
            man = json.loads((rd / "manifest.json").read_text("utf-8"))
            anchors = man["anchors"]
            blind = man["blind"]
            self.assertEqual(len(blind), 12)
            for pkt in packets:
                self.assertRegex(pkt.stem, r"^M\d+$")
                txt = pkt.read_text("utf-8")
                for aid in anchors:
                    self.assertNotIn(aid, txt)
                    if "-" in aid:
                        self.assertNotIn(aid.split("-", 1)[1], txt)
            a01_code = next(c for c, v in blind.items() if v["anchor"] == "A01-古代时代错置与称谓" and v["run"] == 1)
            p = (rd / "packets" / f"{a01_code}.md").read_text("utf-8")
            self.assertIn("看了看手表", p)                 # 正文在
            self.assertIn("时代错置词", p)                 # 机械提醒在
            self.assertNotIn("古代背景出现手表（时代错置）", p)   # 答案不在
            for code_id, meta in blind.items():
                aid, k = meta["anchor"], meta["run"]
                ans = json.loads((REPO_ROOT / "eval/anchors" / aid / "answers.json").read_text("utf-8"))
                if k == 1:
                    rows = [f"| {i} | {e['category']} | {e['severity']} | 「{e['quotes'][0]}」 | {e['desc']} | 改 |"
                            for i, e in enumerate(ans["expected"], 1)] or ["| 1 | 无 | | | 无 | |"]
                    good = ("硬伤层: " + ("通过" if ans["verdict"] == "pass" else "不通过") + "\n\n"
                            "| # | 类别 | 严重度 | 正文引用 | 问题 | 推荐处置与理由 |\n|---|---|---|---|---|---|\n" + "\n".join(rows))
                    if aid.startswith("A05"):              # 引用别处、但问题里说清了没有揭穿：按关键词算检出
                        good = good.replace("「转身走了」", "「身后排队打卡的工人越来越多」").replace(ans["expected"][0]["desc"], "主角没有当众揭穿队长，翻转没发生")
                    (rd / "reports" / f"{code_id}.md").write_text(good, "utf-8")
                else:
                    bad = "硬伤层: 通过\n\n| # | 类别 | 严重度 | 正文引用 | 问题 | 推荐处置与理由 |\n|---|---|---|---|---|---|\n| 1 | 无 | | | 无 | |\n"
                    if aid.startswith("A06"):
                        bad = bad.replace("通过", "不通过", 1) + "| 2 | 底蕴 | major | 「西天挂着一弯月牙」 | 月相不对 | 改 |\n"
                    (rd / "reports" / f"{code_id}.md").write_text(bad, "utf-8")
            code, out = run("score", rd, script=EVAL)
            self.assertEqual(code, 0, out)
            self.assertIn("检出率（埋的错被指出）：8/16（50%）", out)
            self.assertIn("结论准确率（通过／不通过判对）：6/12（50%）", out)
            self.assertIn("干净章误报（critical／major）：1 条", out)
            self.assertIn("单轮基线（r1，收回 6/6 份）：检出 8/8（100%），定级 8/8（100%），结论准确 6/6（100%），干净章误报 0 条", out)
            self.assertIn("A01-古代时代错置与称谓（结论 50% 一致）（d1、d2 时有时无）", out)
            self.assertTrue((rd / "score.md").exists())


class TestBenchDashboardExport(Base):
    """M7：模型横评、多书仪表盘、导出。"""

    def test_bench(self):
        self.add(4)
        self.write("02-大纲/场景卡/ch-0004.md", SCENE_SHORT)
        self.ok("scene", "review", self.book, 4, "--result", "pass", "--by", "story-editor")
        code, out = run("bench", "init", self.book, 4, script=EVAL)
        self.assertEqual(code, 1, out)                    # 还没有写手包
        self.ok("pack", self.book, 4)
        code, out = run("bench", "init", self.book, 4, script=EVAL)
        self.assertEqual(code, 0, out)
        for model, text in (("模型甲", "雨下了一夜。" * 400), ("模型乙", "仿佛一丝一抹些许。" * 300)):
            f = self.write(f"草稿-{model}.md", text)
            code, out = run("bench", "add", self.book, 4, "--model", model, "--file", f, script=EVAL)
            self.assertEqual(code, 0, out)
        code, out = run("bench", "blind", self.book, 4, script=EVAL)
        self.assertIn("A vs B", out)
        m = json.loads((self.book / ".ncc/横评/ch-0004/manifest.json").read_text("utf-8"))
        jia = next(k for k, v in m["blind"].items() if v == "模型甲")
        yi = next(k for k, v in m["blind"].items() if v == "模型乙")
        run("bench", "vote", self.book, 4, "--winner", jia, "--loser", yi, script=EVAL)
        run("bench", "vote", self.book, 4, "--winner", yi, "--loser", jia, "--tie", script=EVAL)
        code, out = run("bench", "score", self.book, 4, script=EVAL)
        self.assertIn("| 模型甲 | " + jia + " | 75%（1.5/2）", out)
        self.ok("pack", self.book, 4, "--note", "换了提醒")      # 写手包变了
        f = self.write("草稿-丙.md", "风停了。" * 500)
        code, out = run("bench", "add", self.book, 4, "--model", "模型丙", "--file", f, script=EVAL)
        self.assertEqual(code, 1, out)
        self.assertIn("写手包在横评开始后变了", out)

    def test_dashboard(self):
        self.finish(4)
        self.ok("promise", "add", self.book, "--type", "悬念", "--content", "门后", "--ch", 4, "--window", "1-3")
        self.ok("promise", "touch", self.book, "P-0001", "--ch", 15)
        out = self.ok("dashboard", self.book.parent, "--html", self.book.parent / "dash.html")
        self.assertIn("书库仪表盘（1 本）", out)
        self.assertIn("| 测试书 |", out)
        self.assertIn("悬念", out)
        self.assertIn("逾期：P-0001", out)
        self.assertIn("<table", (self.book.parent / "dash.html").read_text("utf-8"))

    def test_export(self):
        import zipfile
        from xml.dom import minidom
        for seq, title in ((1, "雨夜"), (2, "当铺")):
            f = f"04-正文/第{seq:04d}章-{title}.md"
            self.ok("chapter", "add", self.book, seq, "--file", f)
            self.write(f, f"# 第{seq}章 {title}\n\n陆言把手套摘下来。\n\n“又停暖了？”老周问。<b>\n\n---\nrev 1: 依据 ch-000{seq}-review 修改 措辞\n")
            self.ready(seq)
            self.ok("chapter", "pick", self.book, seq, "--version", "A")
            self.ok("complete", self.book, seq, "--words", 3000, "--hard", "pass")
        self.add(3)
        out = self.ok("export", self.book, "--format", "txt")
        self.assertIn("未定稿未导出：第 3 章", out)
        txt = (self.book / "07-导出/测试书-第1-2章.txt").read_text("utf-8")
        self.assertIn("第2章 当铺", txt)
        self.assertIn("\u3000\u3000陆言把手套摘下来。", txt)
        self.assertNotIn("rev 1", txt)
        self.ok("export", self.book, "--format", "md", "--to", 1)
        self.assertIn("## 第1章 雨夜", (self.book / "07-导出/测试书-第1-1章.md").read_text("utf-8"))
        self.ok("export", self.book, "--format", "epub", "--author", "作者")
        with zipfile.ZipFile(self.book / "07-导出/测试书-第1-2章.epub") as z:
            first = z.infolist()[0]
            self.assertEqual((first.filename, first.compress_type), ("mimetype", zipfile.ZIP_STORED))
            self.assertEqual(z.read("mimetype"), b"application/epub+zip")
            for name in ("META-INF/container.xml", "OEBPS/content.opf", "OEBPS/nav.xhtml", "OEBPS/toc.ncx", "OEBPS/ch0001.xhtml"):
                minidom.parseString(z.read(name))      # 都是合法 XML
            ch = z.read("OEBPS/ch0002.xhtml").decode("utf-8")
            self.assertIn("&lt;b&gt;", ch)              # 正文里的尖括号被转义
            self.assertNotIn("rev 1", ch)
            self.assertIn("<dc:creator>作者</dc:creator>", z.read("OEBPS/content.opf").decode("utf-8"))


class TestMigrate(unittest.TestCase):
    def test_v01_book(self):
        with tempfile.TemporaryDirectory() as t:
            book = Path(t) / "旧书"
            (book / "06-台账").mkdir(parents=True)
            (book / "book.json").write_text(json.dumps({
                "schema_version": 1, "title": "旧书", "stage": "golden",
                "gates": {"settings_frozen": {"status": "passed"}, "outline_frozen": {"status": "passed"},
                          "golden_accepted": {"status": "waiting"}},
                "chapters": [], "foreshadows": {"total": 1}}, ensure_ascii=False), "utf-8")
            (book / "06-台账/伏笔台账.json").write_text(json.dumps([
                {"id": "FS-0001", "content": "青铜门", "预计埋设章": 1, "预计回收窗口": "20-30", "status": "planned"}],
                ensure_ascii=False), "utf-8")
            self.assertEqual(run("status", book)[0], 1)
            code, out = run("migrate", book)
            self.assertEqual(code, 0, out)
            d = json.loads((book / "book.json").read_text("utf-8"))
            self.assertEqual((d["stage"], d["mode"]), ("opening", "建筑师"))
            self.assertIn("opening_accepted", d["gates"])
            self.assertIn("soul", d["gates"])
            items = json.loads((book / "06-台账/承诺台账.json").read_text("utf-8"))["items"]
            self.assertEqual((items[0]["id"], items[0]["window"]), ("FS-0001", [20, 30]))


class TestCheckChapter(Base):
    def test_water_in_check_chapter(self):
        f = "04-正文/第0004章-开端.md"
        self.write(f, "字" * 3200 + "。")
        self.ok("chapter", "add", self.book, 4, "--file", f)
        self.ok("chapter", "hook", self.book, 4, "--type", "悬念", "--intensity", 4)
        code, out = run(self.book, 4, script=CHECK)
        self.assertEqual(code, 1, out)
        self.assertIn("水章", out)
        self.ok("promise", "add", self.book, "--type", "悬念", "--content", "门后", "--ch", 4)
        code, out = run(self.book, 4, script=CHECK)
        self.assertEqual(code, 0, out)

    def test_ai_grading_and_waiver(self):
        f = "04-正文/第0004章-开端.md"
        self.write(f, "字" * 3200 + "他不是冷漠，而是绝望。")
        self.ok("chapter", "add", self.book, 4, "--file", f)
        self.ok("chapter", "hook", self.book, 4, "--type", "悬念", "--intensity", 4)
        self.ok("promise", "add", self.book, "--type", "悬念", "--content", "门后", "--ch", 4)
        code, out = run(self.book, 4, script=CHECK)
        self.assertEqual(code, 1, out)
        self.assertIn("五星句式", out)
        self.write("03-文风/放行清单.md", "- 「他不是冷漠，而是绝望」：第4章，主角自辩，有意为之\n")
        code, out = run(self.book, 4, script=CHECK)
        self.assertEqual(code, 0, out)
        self.assertIn("rhythm_reference", out)
        self.write(f, "字" * 3200 + "他知道。仿佛一丝一抹些许。")
        code, out = run(self.book, 4, script=CHECK)
        self.assertEqual(code, 1, out)
        self.assertIn("合计 5 处", out)

    def test_avoidance_warnings(self):
        f = "04-正文/第0004章-开端.md"
        talk = "\n".join(f"“第{i}句话说完了。”" for i in range(12))
        long_sentence = "，".join(["他走"] * 12) + "。"
        self.write(f, "字" * 3200 + "\n" + talk + "\n" + long_sentence + "\n")
        self.ok("chapter", "add", self.book, 4, "--file", f)
        self.ok("chapter", "hook", self.book, 4, "--type", "悬念", "--intensity", 4)
        self.ok("promise", "add", self.book, "--type", "悬念", "--content", "门后", "--ch", 4)
        code, out = run(self.book, 4, script=CHECK)
        self.assertEqual(code, 0, out)                   # 规避点只告警
        self.assertIn("规避点：长段", out)
        self.assertIn("规避点：长句", out)
        self.assertIn("对白流", out)
        self.assertIn("dialogue_share", out)



class TestLengthAndDegeneration(Base):
    """v1.1（借鉴 oh-story）：字数不够不补写、交作者定；退化与元信息检查；身体小动作提醒。"""

    def chapter(self, body, seq=4):
        f = f"04-正文/第{seq:04d}章-x.md"
        self.write(f, body)
        if not any(c["seq"] == seq for c in self.book_json()["chapters"]):
            self.ok("chapter", "add", self.book, seq, "--file", f)
            self.ok("chapter", "hook", self.book, seq, "--type", "悬念", "--intensity", 3)
            self.ok("promise", "add", self.book, "--type", "悬念", "--content", "门后", "--ch", seq)
        code, out = run(self.book, seq, script=CHECK)
        return code, json.loads(out)

    def test_under_length_goes_to_author(self):
        code, r = self.chapter("门开了。" * 600)                    # 1800 字
        self.assertEqual((code, r["status"], r["length"]["status"]), (3, "needs_decision", "under"))
        self.assertIn("（推荐）", r["length"]["actions"][0])
        out = self.ok("words", self.book, 4)
        self.assertIn("现在 1800 字", out)
        self.assertIn("后半段大约还要 1200–3200 字", out)
        self.ok("chapter", "length", self.book, 4, "--accept", "--note", "就这样")
        code, r = self.chapter("门开了。" * 600)
        self.assertEqual((code, r["length"]["status"]), (0, "accepted"))
        code, r = self.chapter("门开了。" * 601)                    # 正文改了，收下作废
        self.assertEqual(code, 3)
        self.chapter("门开了。" * 500)                              # 1500：正好一半，写章循环里可以按推荐先收
        self.ok("chapter", "length", self.book, 4, "--accept", "--tentative")
        self.ready(4)
        self.ok("unit", "open", self.book, "--start", 4)
        self.ok("complete", self.book, 4, "--words", 1500, "--hard", "pass")
        self.assertIn("第4章 1500 字（区间 3000–5000），按推荐先收，待你确认", self.ok("report", self.book, "unit"))
        code, r = self.chapter("门开了。" * 400)                    # 1200：不到下限一半
        self.assertIn("当场问作者", self.bad("chapter", "length", self.book, 4, "--accept", "--tentative"))
        self.assertTrue(r["length"]["below_half"])
        self.assertIn("一半", self.bad("chapter", "length", self.book, 4, "--accept"))
        self.ok("chapter", "length", self.book, 4, "--accept", "--force", "--note", "作者：短章收下")

    def test_over_length_compress_once_and_card_range(self):
        self.write("02-大纲/场景卡/ch-0004.md", SCENE_SHORT + "- 字数范围：1000-1500\n")
        code, r = self.chapter("门开了。" * 450)                    # 1350，在场景卡区间内
        self.assertEqual((code, r["band"]), (0, [1000, 1500]))
        code, r = self.chapter("门开了。" * 600)                    # 1800，超出
        self.assertEqual((code, r["length"]["status"]), (3, "over"))
        self.assertIn("只删不加", r["length"]["actions"][0])
        self.assertIn("压缩", self.bad("chapter", "length", self.book, 4, "--accept"))
        self.ok("chapter", "length", self.book, 4, "--compressed")
        self.ok("chapter", "length", self.book, 4, "--accept")

    def test_degeneration_blocks(self):
        good = "门开了。" * 1000
        for body, key in ((good + "他走进雨里，没有", "截断"),
                          (good + "他把灯关了又打开再关上一次。" * 3, "复读"),
                          (good + "（此处省略三百字）。", "括号省略"),
                          (good + "作为AI，我无法继续写下去。", "AI 自指"),
                          (good + "按细纲，他该回头了。", "工程词漏进叙述")):
            code, r = self.chapter(body)
            self.assertEqual(code, 1, key)
            self.assertTrue(any(key in p for p in r["problems"]), (key, r["problems"]))
        code, r = self.chapter(good + "“这一章写完了吗？”他问。读者都在等。\n“那个情节点再改改。”")
        self.assertEqual(code, 0, r["problems"])                     # 台词里的工程词与叙述里的"读者"只告警
        self.assertTrue(any("元信息" in w for w in r["warnings"]))
        code, r = self.chapter(good + "“对不起，我无法继续写下去了。”她说。")
        self.assertEqual(code, 0, r["problems"])                     # 台词里的"我无法继续写"是人物说的话
        for title in ("# 第4章 门\n", "第4章 门\n"):                  # 标题行可以写第X章；"前文明"不是"前文"
            code, r = self.chapter(title + good + "那是前文明留下的门。")
            self.assertEqual(code, 0, r["problems"])
            self.assertFalse(any("元信息" in w for w in r["warnings"]), r["warnings"])

    def test_scene_copy_and_stock_reactions(self):
        self.write("02-大纲/场景卡/ch-0004.md", SCENE_FULL.format(seq=4))
        code, r = self.chapter("门开了。" * 1000 + "主角亮出底牌，众人震惊。他指节泛白，喉结滚动，呼吸一滞，指尖微微发颤。")
        warns = "".join(r["warnings"])
        self.assertIn("场景卡照搬", warns)
        self.assertIn("默认写法", warns)
        self.assertIn("身体小动作标注情绪 4 处", warns)
        self.assertEqual(code, 0, r["problems"])                     # 照搬与身体小动作都只告警



class TestSevenLaws(Base):
    """七律落地：视图只生成、历史只追加、布局归位、前情取自源头。"""

    def test_views_are_generated_and_checked(self):
        for rel in ("author-intent.md", "current-focus.md", "06-台账/承诺台账.md", "06-台账/知情台账.md", "06-台账/知识台账.md"):
            self.assertTrue((self.book / rel).exists(), rel)
        self.ok("soul", self.book, "--question", "人能不能只为自己活", "--status", "暂定", "--deadline", "第一卷卷复盘")
        self.ok("contract", self.book, "--main", "凡人逆袭＋守护", "--poison", "主角降智", "--audience", "通勤刷都市文的上班族")
        self.ok("pref", "dislike", self.book.parent, "--value", "圣母主角")
        self.ok("promise", "add", self.book, "--type", "名场面", "--content", "雨夜摊牌", "--ch", 1)
        intent = (self.book / "author-intent.md").read_text("utf-8")
        for key in ("人能不能只为自己活", "暂定，最晚 第一卷卷复盘 定下", "通勤刷都市文的上班族", "圣母主角", "勿手改"):
            self.assertIn(key, intent)
        self.assertIn("## 名场面清单", (self.book / "06-台账/承诺台账.md").read_text("utf-8"))
        self.assertIn("雨夜摊牌", (self.book / "06-台账/承诺台账.md").read_text("utf-8"))
        self.assertIn("CHECK OK", self.ok("check", self.book))
        (self.book / "author-intent.md").write_text(intent + "\n我手改了一句\n", "utf-8")
        self.assertIn("视图与源头不一致：author-intent.md", self.bad("check", self.book))
        self.ok("render", self.book)
        self.ok("check", self.book)
        self.write("01-设定/世界观圣经.md", "# 圣经\n## 地理\n青云城到落霞镇三日路程，约 120 里。\n")
        self.assertIn("数据只放知识台账", self.ok("check", self.book))

    def test_events_append_only(self):
        self.ok("event", "add", self.book, "--entity", "陆言", "--ch", 3, "--attr", "失去", "--old", "父亲的工作", "--new", "无", "--reason", "被辞退")
        self.ok("event", "add", self.book, "--entity", "陆言", "--ch", 4, "--attr", "境界", "--old", "凡武三重", "--new", "凡武四重")
        self.assertIn("父亲的工作", self.ok("event", "list", self.book, "--entity", "陆言"))
        p = self.book / "06-台账/状态事件.json"
        data = json.loads(p.read_text("utf-8"))
        data["events"][0]["new"] = "又有了工作"                       # 改写历史
        p.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        self.assertIn("历史只允许追加", self.bad("check", self.book))
        self.assertIn("历史只允许追加", self.bad("event", "add", self.book, "--entity", "陆言", "--ch", 5, "--attr", "x"))

    def test_chapter_end_feeds_focus_and_pack(self):
        self.finish(4)
        self.ok("chapter", "end", self.book, 4, "--time", "腊月初三夜里", "--place", "保安亭", "--next", "去三号库看个究竟")
        focus = (self.book / "current-focus.md").read_text("utf-8")
        for key in ("写第 5 章前", "腊月初三夜里", "在保安亭", "去三号库看个究竟", "从\"求人\"到\"被人求\""):
            self.assertIn(key, focus)
        self.add(5)
        self.write("02-大纲/场景卡/ch-0005.md", SCENE_SHORT)
        self.ok("scene", "review", self.book, 5, "--result", "pass", "--by", "story-editor")
        (self.book / "current-focus.md").write_text("手写的前情不该进写手包", "utf-8")
        self.ok("pack", self.book, 5)
        pack = (self.book / ".ncc/写手包/ch-0005.md").read_text("utf-8")
        self.assertIn("去三号库看个究竟", pack)
        self.assertNotIn("手写的前情", pack)                          # 写手包从源头算，不读视图
        self.assertEqual(self.book_json()["chapters"][-1]["pack"], ".ncc/写手包/ch-0005.md")

    def test_migrate_schema2_layout(self):
        d = self.book_json()
        d["schema_version"], d["promises"] = 2, {"open": 9}
        (self.book / "book.json").write_text(json.dumps(d, ensure_ascii=False), "utf-8")
        self.write("04-正文/_packs/ch-0001.md", "旧写手包")
        self.write("06-台账/读者数据.json", '{"items": []}')
        (self.book / "05-审稿/读者数据.json").unlink()
        self.write("author-intent.md", "# 我手写的创作意图")
        root = self.book.parent
        (root / "_作者" / "偏好.json").rename(root / "_preferences.json")
        (root / "_作者").rmdir()
        self.assertIn("migrate", self.bad("status", self.book))
        out = self.ok("migrate", self.book)
        self.assertIn("按七律归位", out)
        self.assertTrue((self.book / ".ncc/写手包/ch-0001.md").exists())
        self.assertTrue((self.book / "05-审稿/读者数据.json").exists())
        self.assertIn("我手写的创作意图", (self.book / ".ncc/迁移备份/author-intent.旧.md").read_text("utf-8"))
        self.assertTrue((root / "_作者" / "偏好.json").exists())
        d = self.book_json()
        self.assertEqual(d["schema_version"], ncc.SCHEMA)
        self.assertNotIn("promises", d)
        self.ok("render", self.book)
        self.assertIn("CHECK OK", self.ok("check", self.book))


class TestPluginArchitecture(unittest.TestCase):
    """插件本身守七律：词表与布局只在注册表、文档由注册表生成、按名称引用、读取量有上限。"""

    def run_script(self, *args):
        r = subprocess.run([sys.executable, *map(str, args)], capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr

    def test_generated_docs_match_registry(self):
        code, out = self.run_script(SCRIPTS_ROOT / "dev/builders/build_docs.py", "--check")
        self.assertEqual(code, 0, out)

    def test_plugin_self_check(self):
        code, out = self.run_script(SCRIPTS_ROOT / "dev/checkers/check_plugin.py")
        self.assertEqual(code, 0, out)

    def test_code_reads_vocab_and_layout_from_registry(self):
        reg = json.loads((REPO_ROOT / "workflow" / "registry.json").read_text("utf-8"))
        v = {k: x["values"] for k, x in reg["vocab"].items()}
        self.assertEqual(ncc.PROMISE_TYPES, tuple(v["promise_types"]))
        self.assertEqual(ncc.SCENE_BATCH, v["scene_batch"])
        self.assertEqual(ncc.MODES, tuple(reg["writing_modes"]))
        self.assertEqual(ncc.PROMISES, reg["layout"]["promises"]["path"])
        self.assertEqual(ncc.L("chapters"), "04-正文")
        self.assertIn("04-正文", ncc.DIRS)
        self.assertNotIn(".ncc/快照", ncc.DIRS)          # 按需建的目录不在 init 时建

    def test_help_lists_vocab(self):
        code, out = self.run_script(STATE, "--help")
        self.assertEqual(code, 0, out)
        self.assertIn("|".join(ncc.ERAS), out)
        self.assertNotRegex(out, r"\{[a-z_]+\}")


class TestMemoryAndHandoff(Base):
    """M8：角色记忆（门槛、可见范围、整理、晋升）、会话交接卡按角色切片、派单头、全文检索。"""

    def unit(self, start, end):
        self.ok("unit", "open", self.book, "--start", start)
        self.ok("report", self.book, "unit", "--write")
        rel = f"00-策划/复盘/单元-U{len(self.book_json()['units'])}.md"
        self.fill_review(rel)
        return self.ok("unit", "close", self.book, "--end", end)

    def test_threshold_guard_and_pack(self):
        self.ok("soul", self.book, "--question", "谁有资格定义一个人的价值", "--answer", "A", "--injustice", "I", "--ending", "E")
        out = self.ok("memory", "add", self.book, "--role", "writer", "--kind", "教训",
                      "--text", "打斗场面每场只留一个转折动作，其余用结果带过", "--evidence", "第12章退回")
        self.assertIn("候选", out)
        self.add(4)
        self.write("02-大纲/场景卡/ch-0004.md", SCENE_SHORT)
        self.ok("scene", "review", self.book, 4, "--result", "pass", "--by", "story-editor")
        self.ok("pack", self.book, 4)
        self.assertNotIn("转折动作", (self.book / ".ncc/写手包/ch-0004.md").read_text("utf-8"))   # 一次侥幸不成经验
        out = self.ok("memory", "add", self.book, "--role", "writer", "--kind", "教训",
                      "--text", "打斗场面每场只留一个转折动作，其余的用结果带过", "--evidence", "第19章退回")
        self.assertIn("MEM-0002", out)                                                        # 相近的先独立保存，由经理确认同义
        self.ok("memory", "merge", self.book, "--role", "writer", "--into", "MEM-0001", "MEM-0002")
        self.ok("pack", self.book, 4)
        pack = (self.book / ".ncc/写手包/ch-0004.md").read_text("utf-8")
        self.assertIn("## 本书经验（写成什么）", pack)
        self.assertIn("转折动作", pack)
        self.assertNotIn("MEM-0001", pack)                                                    # 写手只拿"写成什么"
        self.assertIn("判据", self.bad("memory", "add", self.book, "--role", "writer", "--kind", "教训", "--text", "注意硬伤层的时间线"))
        self.assertIn("书魂", self.bad("memory", "add", self.book, "--role", "editor", "--kind", "约定", "--text", "谁有资格定义一个人的价值"))
        self.assertIn("pref", self.bad("memory", "add", self.book, "--role", "outliner", "--kind", "手感", "--text", "作者喜欢先抑后扬"))
        self.assertIn("校准", self.bad("memory", "add", self.book, "--role", "reader", "--kind", "教训", "--text", "x"))
        self.ok("memory", "add", self.book, "--role", "reader", "--kind", "校准", "--text", "老白画像在日常章低估追读",
                "--evidence", "第3章；第8章")
        self.assertIn("老白画像", (self.book / "memory/reader.md").read_text("utf-8"))
        self.assertIn("CHECK OK", self.ok("check", self.book))
        (self.book / "memory/reader.md").write_text("手改", "utf-8")
        self.assertIn("memory/reader.md", self.bad("check", self.book))                    # 记忆的 .md 也是视图

    def test_handoff_slices_and_brief(self):
        self.ok("soul", self.book, "--question", "谁有资格定义一个人的价值", "--answer", "A", "--injustice", "I", "--ending", "E")
        self.ok("handoff", "add", self.book, "--kind", "决定", "--layer", "L3", "--ch", "4-6", "--text", "这几章陆言不再求人，开口就是条件")
        self.ok("handoff", "add", self.book, "--kind", "原话", "--layer", "L1", "--text", "金手指改成只能看见别人的欠条")
        self.ok("handoff", "add", self.book, "--kind", "情绪", "--text", "今天状态不好，少问我")
        self.assertIn("书魂", self.bad("handoff", "add", self.book, "--kind", "决定", "--layer", "L3", "--text", "谁有资格定义一个人的价值"))
        self.bad("handoff", "add", self.book, "--kind", "决定", "--text", "没写作用层")
        self.add(4)
        self.write("02-大纲/场景卡/ch-0004.md", SCENE_SHORT)
        self.ok("scene", "review", self.book, 4, "--result", "pass", "--by", "story-editor")
        self.ok("pack", self.book, 4)
        pack = (self.book / ".ncc/写手包/ch-0004.md").read_text("utf-8")
        self.assertIn("## 作者刚说的", pack)
        self.assertIn("开口就是条件", pack)
        for banned in ("欠条", "少问我", "H-000"):
            self.assertNotIn(banned, pack)
        self.ok("brief", self.book, "--role", "outliner", "--seq", 4, 5, 6)
        b = (self.book / ".ncc/派单/outliner-ch-0004.md").read_text("utf-8")
        self.assertIn("欠条", b)
        self.assertIn("开口就是条件", b)
        self.assertNotIn("少问我", b)
        self.ok("brief", self.book, "--role", "continuity", "--seq", 4)
        b = (self.book / ".ncc/派单/continuity-ch-0004.md").read_text("utf-8")
        self.assertNotIn("开口就是条件", b)
        self.assertIn("审稿看源头", b)
        self.ok("memory", "add", self.book, "--role", "reader", "--kind", "校准", "--text", "老白画像在日常章低估追读", "--evidence", "a；b")
        self.ok("brief", self.book, "--role", "reader", "--persona", "老白")
        b = (self.book / ".ncc/派单/reader-老白.md").read_text("utf-8")
        self.assertIn("日常章低估追读", b)
        for banned in ("欠条", "开口就是条件", "作者刚说的", "技法"):
            self.assertNotIn(banned, b)
        self.assertIn("pack", self.bad("brief", self.book, "--role", "writer"))
        self.ok("handoff", "close", self.book, "H-0001", "--to", "场景卡")
        self.ok("pack", self.book, 4)
        self.assertNotIn("开口就是条件", (self.book / ".ncc/写手包/ch-0004.md").read_text("utf-8"))
        self.assertIn("已落到「场景卡」", self.ok("handoff", "list", self.book))

    def test_consolidate_promote_and_recall(self):
        self.ok("memory", "add", self.book, "--role", "writer", "--kind", "教训", "--text", "雨夜戏别写成天气预报",
                "--evidence", "第1章；第2章", "--ch", 1)
        self.ok("memory", "add", self.book, "--role", "writer", "--kind", "手感", "--text", "吵架戏让人物先做事再说话",
                "--evidence", "第1章；第2章；第3章", "--ch", 1)
        self.ok("memory", "reinforce", self.book, "--role", "writer", "MEM-0002", "--evidence", "第25章", "--ch", 25)
        self.unit(1, 10)
        self.unit(11, 20)
        out = self.unit(21, 30)
        self.assertIn("已自动归档", out)                                            # 连续两个单元没再出现
        items = {i["id"]: i for i in json.loads((self.book / "memory/writer.json").read_text("utf-8"))["items"]}
        self.assertEqual(items["MEM-0001"]["status"], "archived")
        self.assertEqual(items["MEM-0002"]["status"], "active")
        self.ok("memory", "restore", self.book, "--role", "writer", "MEM-0001")
        self.ok("memory", "promote", self.book, "--role", "writer")                   # 晋升够格的（命中 ≥3）
        shared = json.loads((self.book.parent / "_作者/记忆/writer.json").read_text("utf-8"))["items"]
        self.assertEqual([x["text"] for x in shared], ["吵架戏让人物先做事再说话"])
        self.assertIn("约定", self.bad("memory", "add", self.book, "--role", "continuity", "--kind", "手感", "--text", "x"))
        self.write("05-审稿/ch-0001-review.md", "| 1 | 连贯 | major | 「雨夜」 | 雨夜戏写成天气预报 | 改 |\n")
        self.assertIn("审稿·ch-0001-review", self.ok("recall", self.book, "雨夜"))
        self.assertNotIn("审稿·", self.ok("recall", self.book, "雨夜", "--role", "writer"))
        self.assertIn("记忆·writer", self.ok("recall", self.book, "雨夜", "--role", "writer"))

    def test_migrate_v3_memory(self):
        d = self.book_json()
        d["schema_version"] = 3
        d.pop("setting_categories")
        (self.book / "book.json").write_text(json.dumps(d, ensure_ascii=False), "utf-8")
        self.write("memory/reader.md", "# reader 校准\n- 老白画像在日常章低估追读\n- 懂行读者对医疗细节过敏\n")
        self.assertIn("migrate", self.bad("status", self.book))
        self.assertIn("2 条", self.ok("migrate", self.book))
        items = json.loads((self.book / "memory/reader.json").read_text("utf-8"))["items"]
        self.assertEqual({i["kind"] for i in items}, {"校准"})
        self.assertTrue((self.book / ".ncc/迁移备份/memory-reader.旧.md").exists())
        self.assertIn("setting_categories", self.book_json())
        self.assertIn("CHECK OK", self.ok("check", self.book))


class TestSettingCategories(Base):
    """M10：类目表、按题材研判、本书新类目、类目卡与检查、进 G1。"""

    def test_catalog_use_new_add_check(self):
        out = self.ok("setting", "catalog", self.book)
        self.assertRegex(out, r"企业（[^）]*）★ 题材相关")
        self.assertIn("setting new", self.bad("setting", "use", self.book, "灵契", "--why", "x"))
        self.ok("setting", "use", self.book, "企业", "宗门", "--why", "工厂背后的集团和守夜人的门派是两股压力")
        self.assertIn("门派", self.book_json()["setting_categories"]["used"])          # 别名认得
        self.bad("setting", "new", self.book, "夜契", "--required", "代价", "--why", "w", "--gap", "g")
        self.ok("setting", "new", self.book, "夜契", "--required", "立契条件,代价,解约方式", "--why", "守夜人靠夜契借力",
                "--gap", "不是功法也不是法宝，是人和夜之间的契约")
        self.assertIn("和主角的关系", self.book_json()["setting_categories"]["used"]["夜契"]["required"])
        out = self.bad("setting", "check", self.book)
        self.assertIn("还没有卡", out)
        self.ok("setting", "add", self.book, "企业", "星河集团")
        card = self.book / "01-设定/类目/企业/星河集团.md"
        self.assertIn("- 钱从哪来：", card.read_text("utf-8"))
        self.assertIn("星河集团 缺", self.bad("setting", "check", self.book))
        fields = ["主营", "实际控制人", "钱从哪来", "灰色地带", "和权力的关系", "内部派系", "和主角的关系", "秘密"]
        card.write_text("# 企业：星河集团\n" + "\n".join(f"- {f}：待定" for f in fields) + "\n- 规模：员工 3000 人\n", "utf-8")
        self.ok("setting", "add", self.book, "门派", "守夜门")
        self.ok("setting", "add", self.book, "夜契", "初契")
        for rel, req in (("门派/守夜门", self.book_json()), ("夜契/初契", None)):
            p = self.book / f"01-设定/类目/{rel}.md"
            p.write_text(re.sub(r"：\n", "：待定\n", p.read_text("utf-8")), "utf-8")
        out = self.ok("setting", "check", self.book)
        self.assertIn("数字放知识台账", out)
        self.assertIn("企业 1 张", self.ok("status", self.book))
        self.assertIn("有卡", self.bad("setting", "drop", self.book, "企业"))


class TestDeconAndTechniques(Base):
    """M9：拆书索引、覆盖率、对标基线；技法卡（版权、状态、匹配、按角色可见）、使用结果自动结算。"""

    CN = "一二三四五六"

    def library(self, chapters="一二三四五六", name="样书"):
        lib = self.book.parent / "_拆书库" / name
        body = "\n".join(f"第{c}章 雨夜{i}\n" + f"少年在第{i}个雨夜里走过长街，灯一盏一盏灭下去，他数着脚步回家。" * 6
                         for i, c in enumerate(chapters, 1))
        (lib / "原文").mkdir(parents=True, exist_ok=True)
        (lib / "原文" / "样书.txt").write_text(body, "utf-8")
        return lib

    def jsonl(self, path, rows):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")

    def test_index_coverage_stats_link(self):
        lib = self.library("一三四", "跳号样书")
        self.assertIn("跳号", self.ok("decon", "index", lib))
        lib = self.library()
        self.assertIn("6 章", self.ok("decon", "index", lib))
        self.assertIn("还差 6 章", self.bad("decon", "coverage", lib))
        self.assertIn("覆盖率", self.bad("decon", "stats", lib))
        self.ok("decon", "mark", lib, "--done", "1-5")
        self.ok("decon", "mark", lib, "--skip", 6, "--why", "番外")
        self.ok("decon", "coverage", lib)
        self.jsonl(lib / "台账/伏笔.jsonl", [{"id": "F1", "op": "埋", "chapter": 1}, {"id": "F1", "op": "强化", "chapter": 3},
                                             {"id": "F1", "op": "回收", "chapter": 5}, {"id": "F2", "op": "埋", "chapter": 2}])
        self.jsonl(lib / "台账/爽点.jsonl", [{"chapter": 3, "setup": 1, "parts": ["欠账", "兑现", "超额", "见证"]}, {"chapter": 6}])
        self.jsonl(lib / "台账/情绪点.jsonl", [{"chapter": i, "tension": t} for i, t in enumerate("压压压放压放", 1)])
        self.jsonl(lib / "实体/实体.jsonl", [{"name": "长街会", "category": "组织", "first_ch": 1}, {"name": "雨契", "category": "", "first_ch": 2}])
        self.ok("decon", "stats", lib, "--write")
        b = json.loads((lib / "报告/基线.json").read_text("utf-8"))
        self.assertEqual((b["伏笔"]["平均等待章数"], b["伏笔"]["未回收"], b["爽点"]["每10章"], b["情绪"]["最长连续压抑"]), (4, 1, 3.3, 3))
        self.assertEqual(b["实体"].get("未归类"), 1)
        self.assertIn("勿手改", (lib / "报告/基线.md").read_text("utf-8"))
        self.ok("decon", "link", self.book, "样书")
        self.ok("unit", "open", self.book, "--start", 1)
        self.assertIn("《样书》第1–6章", self.ok("report", self.book, "unit"))

    def card(self, root, kind, method, ev, extra=()):
        return run("technique", "add", root, "--kind", kind, "--method", method, "--how", "先压三章，再一次放出来",
                   "--evidence", ev, "--applies", "题材=都市,诡异；阶段=开篇", "--cost", "压太久读者会走",
                   "--confidence", "强推断", "--source", "样书", *extra)

    def test_cards_match_visibility_and_settle(self):
        self.library()
        root = self.book.parent
        code, out = self.card(root, "爽点规划", "少年在第1个雨夜里走过长街，灯一盏一盏灭下去", "拆:样书 第1章「灯一盏一盏灭」")
        self.assertEqual(code, 1, out)
        self.assertIn("重合", out)                                                        # 只用自己的话
        code, out = self.card(root, "爽点规划", "憋屈要攒够再一次兑现", "拆:样书 第1章「灯一盏」")
        self.assertEqual(code, 1, out)
        self.assertIn("应在 5–15 字", out)
        code, out = self.card(root, "爽点规划", "憋屈要攒够再一次兑现", "拆:样书 第1章「灯一盏一盏灭下去」；拆:样书 第3章「他数着脚步回家」")
        self.assertEqual(code, 0, out)
        code, out = self.card(root, "文笔参考", "环境描写跟着人物的脚步走", "拆:样书 第2章「灯一盏一盏灭下去」")
        self.assertEqual(code, 0, out)
        out = self.ok("technique", "list", root)
        self.assertIn("T-0001 [爽点规划·手法]", out)
        self.assertIn("T-0002 [文笔参考·样本]", out)
        self.assertIn("T-0001", self.ok("technique", "match", self.book, "--role", "outliner"))
        self.assertNotIn("T-0002", self.ok("technique", "match", self.book, "--role", "outliner"))
        self.assertIn("不拿技法卡", self.ok("technique", "match", self.book, "--role", "continuity"))
        self.add(4)
        self.write("02-大纲/场景卡/ch-0004.md", SCENE_SHORT + "- 技法：T-0002、T-0009\n")
        self.assertIn("技法卡不存在", self.bad("scene", "check", self.book, 4))
        self.write("02-大纲/场景卡/ch-0004.md", SCENE_SHORT + "- 技法：T-0002、T-0001\n")
        self.ok("scene", "review", self.book, 4, "--result", "pass", "--by", "story-editor")
        self.ok("pack", self.book, 4)
        pack = (self.book / ".ncc/写手包/ch-0004.md").read_text("utf-8")
        self.assertIn("文笔参考：环境描写跟着人物的脚步走", pack)
        for banned in ("拆:", "憋屈要攒够", "压太久"):
            self.assertNotIn(banned, pack)                                               # 写手只拿引用的文笔参考
        self.ok("brief", self.book, "--role", "outliner", "--seq", 4)
        self.assertIn("T-0001", (self.book / ".ncc/派单/outliner-ch-0004.md").read_text("utf-8"))
        self.ok("unit", "open", self.book, "--start", 4)
        self.ok("complete", self.book, 4, "--words", 3000, "--hard", "pass")
        self.ok("report", self.book, "unit", "--write")
        self.fill_review("00-策划/复盘/单元-U1.md")
        self.assertIn("技法结算：T-0002 第4章：好", self.ok("unit", "close", self.book, "--end", 4))
        self.assertIn("T-0002 [文笔参考·已验证]", self.ok("technique", "list", root))
        self.ok("technique", "retire", root, "T-0001", "--note", "用腻了")
        self.assertNotIn("T-0001", self.ok("technique", "match", self.book, "--role", "outliner"))
        self.ok("technique", "restore", root, "T-0001")
        self.assertIn("T-0001", self.ok("technique", "match", self.book, "--role", "outliner"))


class TestEvolution(Base):
    """M11：提议、四档、锚定章回归当闸门、作者覆盖层生效与撤回、证据扫描。"""

    def test_gate_apply_revert(self):
        root = self.book.parent
        self.assertIn("永不自动", self.bad("evolve", "propose", root, "--key", "iron_rules", "--value", "x", "--why", "w", "--evidence", "e"))
        a01 = (ncc.PLUGIN_ROOT / "eval/anchors/A01-古代时代错置与称谓/正文.md").read_text("utf-8")
        used = [w for w in ncc.REGISTRY["check_words"]["anachronism"] if w in a01]
        self.assertTrue(used)
        self.ok("evolve", "propose", root, "--key", "check.anachronism_words", "--value=" + ",".join("-" + w for w in used),
                "--why", "作者觉得这些词古代也说得通", "--evidence", "测试")
        self.assertIn("锚定章回归", self.bad("evolve", "apply", root, "EP-0001", "--quote", "改吧"))
        out = self.bad("evolve", "eval", root, "EP-0001")
        self.assertIn("新漏报", out)                                                       # 删词让锚定章漏报：拦下
        self.assertIn("不能生效", self.bad("evolve", "apply", root, "EP-0001", "--quote", "改吧"))
        self.ok("evolve", "propose", root, "--key", "check.para_max", "--value", "300", "--why", "作者的段落本来就长",
                "--evidence", "第1–20章长段告警全被作者放行")
        self.ok("evolve", "eval", root, "EP-0002")
        self.assertIn("--quote", self.bad("evolve", "apply", root, "EP-0002"))
        self.ok("evolve", "apply", root, "EP-0002", "--quote", "段落长是我的习惯")
        self.assertIn("300  ← 作者覆盖", self.ok("evolve", "rules", root))
        sys.path.insert(0, str(SCRIPTS_ROOT))
        from ncclib.quality import chapter_check as cc
        self.assertEqual(cc.load_config(self.book)["para_max"], 300)
        self.ok("evolve", "revert", root, "EP-0002")
        self.assertEqual(cc.load_config(self.book)["para_max"], 200)
        self.assertIn("已撤回", self.ok("evolve", "list", root))

    def test_scan_custom_category_across_books(self):
        root = self.book.parent
        other = root / "第二本"
        self.ok("init", other, "--title", "第二本")
        for b in (self.book, other):
            self.ok("setting", "new", b, "夜契", "--required", "立契条件,代价,解约方式", "--why", "w", "--gap", "g")
        out = self.ok("evolve", "scan", root, "--propose")
        self.assertIn("夜契", out)
        self.assertIn("EP-0001", out)
        self.assertIn("作者确认", self.ok("evolve", "list", root))
        self.ok("evolve", "apply", root, "EP-0001", "--quote", "收进类目表")
        third = root / "第三本"
        self.ok("init", third, "--title", "第三本")
        self.ok("setting", "use", third, "夜契", "--why", "也要用")                       # 覆盖层里的类目，新书能直接选
        self.ok("technique", "list", root)

    def test_anchor_new(self):
        import shutil
        d = ncc.PLUGIN_ROOT / "eval/anchors/A99-测试骨架"
        try:
            self.assertIn("A99-测试骨架", run("anchor", "new", "A99-测试骨架", "--suite", "连贯", "--era", "现代", script=EVAL)[1])
            self.assertEqual(json.loads((d / "answers.json").read_text("utf-8"))["verdict"], "fail")
            self.assertEqual(run("anchor", "new", "A99-测试骨架", "--suite", "连贯", "--era", "现代", script=EVAL)[0], 1)
        finally:
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=1)
