"""CLI integration tests for storytelling spine upgrade (S1–S5): story_pulse pass-through & dormant old accounts."""

from __future__ import annotations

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


class StorytellingSpineCliTests(unittest.TestCase):
    def test_story_pulse_passthrough_and_legacy_card_noop(self):
        with tempfile.TemporaryDirectory() as td:
            book = Path(td) / "novels" / "讲戏试书"
            run_cli("init", str(book), "--title", "讲戏试书", "--genre", "历史,悬疑")
            for seq in (1, 2, 3, 4):
                rel = f"04-正文/第{seq:04d}章-试章.md"
                fp = book / rel
                fp.parent.mkdir(parents=True, exist_ok=True)
                fp.write_text("雨夜油灯昏暗，他把旧印推过桌沿。\n", encoding="utf-8")
                run_cli("chapter", "add", str(book), str(seq), "--file", rel)

            # Chapter 1 (key chapter): card WITH top 讲戏脉络
            sc1 = book / "02-大纲" / "场景卡" / "ch-0001.md"
            sc1.parent.mkdir(parents=True, exist_ok=True)
            sc1.write_text(
                "# 第 1 章 场景卡\n\n"
                "> 讲戏脉络：上一场被逼退半步，今夜灵堂里借瘸腿乞丐递来的半块旧玉佩反将一军，先压后翻，刚摁住东家却惊醒后院官差。\n\n"
                "## 场景 1：灵堂反客为主\n"
                "- 视角：沈三\n"
                "- 盲区：不知道后院已经埋伏了官差\n"
                "- 目标：保住账房钥匙\n"
                "- 阻碍：东家带家丁围门搜身\n"
                "- 翻转：明退半步，掏出旧玉佩逼东家改口\n"
                "- 两难：交钥匙保命 vs 亮旧账惊动官府\n"
                "- 情感：憋火转冷冽\n"
                "- 画面：白烛溅泪，缺角玉佩在漆桌上转出半圈\n"
                "- 风险：一亮玉佩就会引来官差抄屋\n"
                "- 默认写法：不要写主角靠嘴皮子痛斥东家把人吓退\n",
                encoding="utf-8",
            )
            run_cli("scene", "review", str(book), "1", "--result", "pass", "--by", "author")
            pack1_out = run_cli("pack", str(book), "1").stdout
            pack1_rel = pack1_out.split()[2].split("（")[0]
            pack1 = (book / pack1_rel).read_text(encoding="utf-8")
            self.assertIn("本章讲戏脉络（先顺着这口气入戏，勿照表格做填空题）", pack1)
            self.assertIn("借瘸腿乞丐递来的半块旧玉佩反将一军", pack1)

            # Chapter 4 (non-key chapter): legacy card WITHOUT 讲戏脉络 -> zero extra line
            sc4 = book / "02-大纲" / "场景卡" / "ch-0004.md"
            sc4.write_text(
                "## 场景 1：码头交割\n"
                "- 视角：沈三\n"
                "- 目标：运走桐油\n"
                "- 翻转：官船提前封港\n"
                "- 两难：弃货逃命 vs 强闯水卡\n"
                "- 情感：紧绷\n",
                encoding="utf-8",
            )
            run_cli("scene", "review", str(book), "4", "--result", "pass", "--by", "story-editor")
            pack4_out = run_cli("pack", str(book), "4").stdout
            pack4_rel = pack4_out.split()[2].split("（")[0]
            pack4 = (book / pack4_rel).read_text(encoding="utf-8")
            self.assertNotIn("本章讲戏脉络", pack4)

    def test_dormant_old_accounts_wake_up_after_10_chapters_in_brief_and_sandbox(self):
        with tempfile.TemporaryDirectory() as td:
            book = Path(td) / "novels" / "翻旧账试书"
            run_cli("init", str(book), "--title", "翻旧账试书", "--genre", "历史,权谋")

            # Add character card for 老钱 (appears in ch1, silent until ch15)
            char_fp = book / "01-设定" / "人物卡" / "老钱.md"
            char_fp.parent.mkdir(parents=True, exist_ok=True)
            char_fp.write_text("# 老钱\n\n## 欲望\n讨回旧债\n", encoding="utf-8")

            # Register chapters 1..15
            for seq in range(1, 16):
                rel = f"04-正文/第{seq:04d}章-试章.md"
                fp = book / rel
                fp.parent.mkdir(parents=True, exist_ok=True)
                body = "老钱站在廊下递出半块铜牌，转头消失在雨里。\n" if seq == 1 else "风雪连天，众人各自赶路。\n"
                fp.write_text(body, encoding="utf-8")
                run_cli("chapter", "add", str(book), str(seq), "--file", rel)

            # Plant an open promise in ch1 (with --cover & --truth to ensure no truth leak)
            run_cli(
                "promise",
                "add",
                str(book),
                "--type",
                "伏笔",
                "--line",
                "暗线",
                "--content",
                "老钱留下的缺角铜牌",
                "--cover",
                "老钱随手留下的废铜牌",
                "--truth",
                "这是皇家密卫调兵令",
                "--ch",
                "1",
            )
            # Record a loss/scar event in ch2
            run_cli(
                "event",
                "add",
                str(book),
                "--entity",
                "沈三",
                "--ch",
                "2",
                "--attr",
                "亡母银锁",
                "--old",
                "贴身佩戴",
                "--new",
                "已当掉换船票",
                "--reason",
                "欠账被逼抵押损失",
            )

            # Early chapter (seq=4 <= min_gap 10): should NOT wake dormant old accounts
            out4 = run_cli("brief", str(book), "--role", "outliner", "--seq", "4").stdout
            brief4_rel = out4.split()[2].split("（")[0]
            brief4 = (book / brief4_rel).read_text(encoding="utf-8")
            self.assertNotIn("翻旧账与草蛇灰线唤醒", brief4)

            sb4 = run_cli("sandbox", str(book), "--from", "4", "--to", "6").stdout
            self.assertNotIn("翻旧账唤醒", sb4)

            # Chapter 15 (> min_gap 10): brief & sandbox MUST surface dormant old accounts without leaking true_meaning
            out15 = run_cli("brief", str(book), "--role", "outliner", "--seq", "15").stdout
            brief15_rel = out15.split()[2].split("（")[0]
            brief15 = (book / brief15_rel).read_text(encoding="utf-8")
            self.assertIn("翻旧账与草蛇灰线唤醒", brief15)
            self.assertIn("故人「老钱」", brief15)
            self.assertIn("废铜牌", brief15)
            self.assertIn("亡母银锁", brief15)
            self.assertNotIn("皇家密卫调兵令", brief15)

            sb15 = run_cli("sandbox", str(book), "--from", "15", "--to", "18").stdout
            wake_lines = [ln for ln in sb15.splitlines() if "翻旧账唤醒" in ln]
            self.assertEqual(len(wake_lines), 1)
            self.assertIn("故人「老钱」", wake_lines[0])
            self.assertIn("废铜牌", wake_lines[0])
            self.assertNotIn("皇家密卫调兵令", wake_lines[0])


if __name__ == "__main__":
    unittest.main()
