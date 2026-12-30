"""全篇幅、九渠道、三入口创作路由器与首屏 300 字实验室（M1）。"""

from __future__ import annotations

import json
import re
from pathlib import Path

from ncc_shared.craft import CraftEngine

from ..foundation.core import HAN, die, han_words, load, now, parse_window, plain, save

ENTRY_MODES = ("trial", "full_draft", "serial")
FORMATS_8 = ("微型", "短篇", "商业短故事", "中篇", "单本长篇", "多卷长篇", "超长篇", "单元与系列")
PLATFORMS_9 = ("文学期刊", "实体出版", "豆瓣阅读", "知乎盐言", "起点", "晋江", "番茄", "七猫", "海外")
DELIVERY_MODES = ("试写", "整稿", "连载")

_WARMUP_PATTERNS = (
    ("醒来照镜子/日常起床预热", r"(?:睁开眼|醒来|起床|洗漱|照了照镜子|看了眼镜子|阳光透过窗帘)"),
    ("静态天气/环境起手", r"^(?:清晨|傍晚|深夜|午后|初秋|深冬|天色|雨下得|风吹过)"),
    ("世界观说明书灌水", r"(?:这是一个|在这个世界上|千年前|自古以来|大陆分为|境界分为|众所周知)"),
)
_CONFLICT_CUES = re.compile(
    r"(?:血|刀|死|欠|赔|撤|退|查|封|锁|烧|撞|摔|砸|逼|赌|签|撕|藏|逃|追|审|问|冷笑|变脸|不对|少了一|多了|断了|停了|迟了)"
)
_AGENCY_CUES = re.compile(
    r"(?:决定|转身|伸手|按下|递过|推开|拦住|反问|换了|藏进|拔出|掏出|盯住|算了算|拍在|扣住|先一步|借着)"
)


def default_route_of(book_data: dict) -> dict:
    """只读推导默认路线（不修改原 book.json）。"""
    existing = book_data.get("route")
    if isinstance(existing, dict) and existing.get("format"):
        return existing
    return {
        "entry": "serial",
        "format": "多卷长篇",
        "platform": "",
        "delivery": "连载",
        "words_band": list((book_data.get("target") or {}).get("words_per_chapter") or [3000, 5000]),
    }


def _resolve_delivery(entry: str, fmt: str, platform: str, explicit: str) -> str:
    if explicit:
        return explicit
    catalog = CraftEngine().get_route_catalog()
    if entry == "trial":
        return "试写"
    if entry == "full_draft":
        return "整稿"
    if platform and platform in catalog["platforms"]:
        return catalog["platforms"][platform]["default_delivery"]
    if fmt in catalog["formats"]:
        return catalog["formats"][fmt]["default_delivery"]
    return "连载"


def _effective_gates(delivery: str) -> tuple[list[str], list[str]]:
    if delivery == "整稿":
        return (
            ["五轮分层修订", "倒列场景删留", "视角与事实台账一致", "语域与深层去AI句法"],
            ["连载章末强钩必检", "跨章断章秒接强制提醒", "日更存稿线与连载九项硬红线"],
        )
    if delivery == "试写":
        return (
            ["一幕或 3000 字样本落地", "核心张力与人物活人感验证", "反向定位篇幅与渠道"],
            ["百万字设定冻结闸", "连载章末强钩必检", "长线追读率门禁"],
        )
    return (
        ["章末钩子必检与连续防同质", "跨章断章秒接承接", "移动端竖屏呼吸", "承诺台账与连载九项硬红线"],
        ["纸媒长段宽松容忍"],
    )


def cmd_route(a):
    book_dir = Path(a.book_dir)
    d = load(book_dir)
    act = a.action
    engine = CraftEngine()
    catalog = engine.get_route_catalog()

    if act == "set":
        entry = a.entry or "serial"
        fmt = a.format or "多卷长篇"
        platform = a.platform or ""
        if entry not in ENTRY_MODES:
            die(f"--entry 只能是 {'/'.join(ENTRY_MODES)}")
        if fmt not in FORMATS_8:
            die(f"--format 只能是 {'/'.join(FORMATS_8)}")
        if platform and platform not in PLATFORMS_9:
            die(f"--platform 只能是 {'/'.join(PLATFORMS_9)}")
        if a.delivery and a.delivery not in DELIVERY_MODES:
            die(f"--delivery 只能是 {'/'.join(DELIVERY_MODES)}")

        delivery = _resolve_delivery(entry, fmt, platform, a.delivery or "")
        band = parse_window(a.words_band) if a.words_band else list(catalog["formats"][fmt]["words_band"])
        provisional = {
            **d,
            "route": {
                "entry": entry,
                "format": fmt,
                "platform": platform,
                "delivery": delivery,
                "words_band": band,
                "container": (getattr(a, "container", "") or "").strip(),
                "grammar": (getattr(a, "grammar", "") or "").strip(),
            },
        }
        inferred = engine.infer_narrative_route(provisional)
        grammar_ids = [inferred["primary_grammar"]["id"]]
        if inferred.get("secondary_grammar"):
            grammar_ids.append(inferred["secondary_grammar"]["id"])
        d["route"] = {
            "entry": entry,
            "format": fmt,
            "platform": platform,
            "delivery": delivery,
            "words_band": band,
            "container": inferred["container"]["id"],
            "grammar": ",".join(grammar_ids),
            "platform_envelope": inferred["platform_envelope"]["id"],
            "updated_at": now(),
        }
        save(book_dir, d)
        active, suppressed = _effective_gates(delivery)
        print(
            f"OK route set: entry={entry} format={fmt} platform={platform or '未限定'} "
            f"delivery={delivery} words_band={band[0]}-{band[1]} "
            f"container={inferred['container']['id']} grammar={','.join(grammar_ids)}"
        )
        print("  三维叙事路由：" + f"{inferred['container']['name']} × {inferred['primary_grammar']['name']}"
              + (f"＋{inferred['secondary_grammar']['name']}" if inferred.get("secondary_grammar") else "")
              + f" × {inferred['platform_envelope']['name']}")
        print("  启用门禁：" + "、".join(active))
        print("  隔离豁免：" + "、".join(suppressed))
        return

    route = default_route_of(d)
    if act == "show":
        active, suppressed = _effective_gates(route["delivery"])
        inferred = engine.infer_narrative_route(d)
        craft = engine.query_craft(
            f"{route['format']} {route.get('platform') or ''} 创作路径 节奏",
            role="outliner",
            delivery=route["delivery"],
            formats=[route["format"]],
            platforms=[route["platform"]] if route.get("platform") else (),
            genres=d.get("genre_tags") or (),
            top_k=3,
        )
        if getattr(a, "json", False):
            print(
                json.dumps(
                    {
                        "route": route,
                        "narrative_route": inferred,
                        "active_gates": active,
                        "suppressed_gates": suppressed,
                        "craft_source": craft.get("source"),
                        "craft_hints": craft.get("results", []),
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return
        print(
            f"# 创作路线：{d.get('title')}（入口 {route['entry']}｜篇幅 {route['format']}｜"
            f"渠道 {route.get('platform') or '未限定'}｜交稿 {route['delivery']}｜"
            f"单章区间 {route['words_band'][0]}–{route['words_band'][1]} 字）"
        )
        print("- 启用门禁：" + "、".join(active))
        print("- 隔离豁免：" + "、".join(suppressed))
        if craft.get("results"):
            print("- 匹配内置写作工艺：")
            for item in craft["results"]:
                print(f"  - {item['title']}：{item['snippet'][:90]}")
        return

    if act == "lab":
        # 包装与首屏黄金 300 字实验室
        sample_text = ""
        if getattr(a, "file", None):
            p = Path(a.file)
            if not p.is_absolute():
                p = book_dir / p
            if not p.is_file():
                die(f"找不到待检首屏文件：{p}")
            sample_text = p.read_text(encoding="utf-8")
        else:
            chs = sorted(d.get("chapters") or [], key=lambda c: c.get("seq", 0))
            if chs and (book_dir / chs[0].get("file", "")).is_file():
                sample_text = (book_dir / chs[0]["file"]).read_text(encoding="utf-8")
            else:
                die("route lab 需要 --file <首屏或第一章草稿>，或先登记并写入第 1 章正文")

        body = plain(sample_text).strip()
        body = re.sub(r"\A第[一二三四五六七八九十百千零〇0-9]+章[^\n]*\n", "", body).strip()
        # 截取前约 350 汉字对应原文窗口
        first_screen = ""
        count = 0
        for ch in body:
            first_screen += ch
            if HAN.match(ch):
                count += 1
            if count >= 350:
                break
        first_line = next((ln.strip() for ln in first_screen.splitlines() if ln.strip()), "")
        delivery = route["delivery"]
        findings: list[str] = []
        strengths: list[str] = []

        for label, pat in _WARMUP_PATTERNS:
            if re.search(pat, first_screen[:180]):
                findings.append(f"首屏预热拖沓：{label}")

        has_conflict = bool(_CONFLICT_CUES.search(first_screen))
        has_agency = bool(_AGENCY_CUES.search(first_screen))
        has_hook = bool(re.search(r"[？?！!]|难道|竟然|却见|下一秒|门外|突然|不对", first_screen[-140:]))

        if delivery == "连载":
            if has_conflict:
                strengths.append("首屏 350 字内已出现即时危机或利益摩擦信号")
            else:
                findings.append("首屏缺少正在发生的即时冲突或异常现场（建议删去寒暄直切危机秒）")
            if has_agency:
                strengths.append("主角已表现出主动动作或即时反制意愿")
            else:
                findings.append("首屏未见主角主动动作或抉择（防被动工具人开局）")
            if has_hook:
                strengths.append("首屏末尾已带悬念或情绪拉扯钩")
            else:
                findings.append("首屏末尾偏平，建议在 250–350 字落点补一处悬念或反转钩")
            synopsis = (getattr(a, "synopsis", None) or "").strip()
            if synopsis:
                syn_tokens = [t for t in re.findall(r"[\u4e00-\u9fff]{2,4}", synopsis) if t not in {"这个", "一个", "没有", "自己"}]
                hit_syn = [t for t in dict.fromkeys(syn_tokens) if t in body[:1200]]
                if hit_syn:
                    strengths.append(f"简介核心卖点词已在开篇兑现：{'、'.join(hit_syn[:5])}")
                else:
                    findings.append("简介与开篇前 1200 字关键词脱节，排查是否货不对板")
        else:
            if len(HAN.findall(first_line)) <= 45 and first_line:
                strengths.append("开篇第一句凝练定调，无冗长设定说明书压屏")
            else:
                findings.append("开篇第一句过长，建议收紧语调定音并锚定具体器物或感官")
            if re.search(r"[桌碗门窗手耳鞋纸雨风铁木灯油茶血墨]", first_screen):
                strengths.append("首屏已锚定具体器物或身体感官，具备克制写实入口")
            else:
                findings.append("首屏偏抽象概叙，建议补入一件具体器物或环境感官细节")

        report = {
            "delivery": delivery,
            "format": route["format"],
            "platform": route.get("platform") or "",
            "total_han": han_words(sample_text),
            "first_screen_han": len(HAN.findall(first_screen)),
            "first_line": first_line[:60],
            "strengths": strengths,
            "findings": findings,
            "pass": not findings,
        }
        if getattr(a, "json", False):
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return
        print(f"# 首屏 300 字实验室（交稿={delivery}｜篇幅={route['format']}｜总字数={report['total_han']}）")
        print(f"- 首句：「{report['first_line']}」")
        for s in strengths:
            print(f"- [优势] {s}")
        for f in findings:
            print(f"- [待修] {f}")
        if not findings:
            print("- 结论：首屏入口扎实，无明显慢热预热病灶。")
        return
    die(f"未知 route 动作：{act}")
