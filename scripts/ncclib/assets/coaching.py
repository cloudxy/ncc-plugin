"""作家功力陪练系统：非覆盖式主编逐段损益讲评、同题异写、15 分钟靶向微练习与个人笔力成长档案（M7）。"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from ncc_shared.craft import CraftEngine
from ncc_shared.quality.mechanical import (
    HAN_RE,
    QUOTED,
    STOCK_REACTION,
    analyze_chinese_prosody,
    burstiness,
    deep_syntax_findings,
    dialogue_share,
    han_count,
    strip_md,
)

from ..deconstruction.techniques import technique_cards
from ..foundation.core import (
    AUTHOR_DIR,
    L,
    book_root,
    chapter_file,
    die,
    find_ch,
    load,
    now,
    read_json,
    split_names,
    write_json,
)

_EMOTION_LABELS = re.compile(
    r"(?:愤怒地|悲伤地|痛苦地|焦虑地|绝望地|开心极了|非常生气|毛骨悚然|十分诡异|极度恐惧|心如刀割|怒不可遏)"
)
_SUMMARY_OPENING = re.compile(r"(?:这三天|一连几天|接连几天|很快过去了|转眼间|就这样过了|每天都在)")

_SIX_FORMATS = (
    ("微型（800–3000字）", "单场切片 + 单次认知翻转", "只留 1 个器物与 1 句收尾留白，砍掉所有前史"),
    ("短篇（0.5–3万字）", "单一核心困境 + 3–5 场推进", "用倒列场景删留表保住余震，结尾不点破主题"),
    ("中篇（2–10万字）", "同盟建立→裂痕暴露→关系重组", "给配角独立算盘与时间跨度，补足失血台阶"),
    ("单本长篇（10–50万字）", "完整起承转合 + 五轮修订整稿", "多线互咬并在终局一次合拢，按整稿门禁收束"),
    ("多卷长篇（30–100万字）", "黄金三章 + 单元循环 + 卷间换图不断根", "每章落钩错峰、承诺台账闭环与 3·10·30 节拍"),
    ("单元与系列 / 微短剧IP", "独立案件/事件单元 + 暗线主轴串联", "前 300 字强视觉钩子，每单元清零小账并留主线悬念"),
)

_GENRE_CONTRACTS = {
    "推理": ("公平线索前置", "所有破案关键异常必须先堂堂正正写进现场细节，再在解谜时逻辑闭环；不可拿诡异留白糊弄逻辑"),
    "诡异": ("日常失真与克制留白", "删去“毛骨悚然/十分诡异”，只写违背常识却无人点破的精确异常，留出不可完全解释的余寒"),
    "家庭": ("现实账本与亲情缺口", "不喊大道理，借钥匙、排班表、医药费或分房名额等具体日常物件逼出最克制的亲情代价"),
    "权谋": ("筹码置换与阳谋死局", "双方都按真实利益与信息盲区算账，胜负落在规则与不可兼得的公开承诺上"),
    "悬疑": ("双时间线信息差控制", "严格区分作者真相、读者已知与视角人物已知，用物证错位制造紧迫倒计时"),
}

_DRILL_SPECS = {
    "潜台词器物绑定": {
        "goal": "不出现任何情绪形容词，只通过一件日常器物的传递、按住或状态变化写出两人翻脸",
        "limit": "400–600 字，限时 15 分钟",
        "forbid": "愤怒、委屈、怨恨、冷笑、眼中闪过、心里想",
        "check": "1) 器物场前场后是否留下物理变化；2) 捂住名字能否分清谁在施压、谁在回避",
    },
    "晚进早出压缩": {
        "goal": "把一段包含赶路、敲门、寒暄的 600 字流水账压成不超过 45 字的带季节触感跳切，直接切入冲突露齿那一秒",
        "limit": "压缩段 <= 45 字 + 切入交锋 350 字，限时 15 分钟",
        "forbid": "吃了吗、天气不错、一路走来、坐下来喝杯茶",
        "check": "1) 首句是否自带体感温度与时间线索；2) 第二句是否已亮出筹码或麻烦",
    },
    "自由间接引语": {
        "goal": "通篇不写“他心想/他觉得/他意识到”，让窗外景物、他人脸庞与叙述语气直接染上视角人物当下的偏见与隐瞒",
        "limit": "450–700 字，限时 15 分钟",
        "forbid": "心想、觉得、意识到、内心、暗自思忖",
        "check": "1) 叙述语调是否贴合视角人物职业与执念；2) 最痛的一句话是否咽了回去（内心沉默）",
    },
    "强动词去套话": {
        "goal": "写一场 500 字近身争执或追逐，禁用所有“微微/轻轻/缓缓/淡淡/仿佛/一丝”与身体小动作套话，只用具体强动词与真实生理受限",
        "limit": "450–600 字，限时 15 分钟",
        "forbid": "微微、轻轻、缓缓、淡淡、仿佛、一丝、指节泛白、瞳孔微缩",
        "check": "1) 是否出现至少 6 个精确强动词；2) 受阻或受伤是否影响下一拍动作",
    },
    "破平衡对偶": {
        "goal": "重写一段 400 字人物交锋，打破 10–22 字均质匀速节拍，删光“既…又…/平静而疏离”与段尾升华，以 2–6 字短句落钉收尾",
        "limit": "350–500 字，限时 15 分钟",
        "forbid": "既带着、又流露出、不仅是、更是、平静而疏离、原来这就是",
        "check": "1) 句长变异系数 CV >= 0.40；2) 末句是否停在具体动作或半截未尽台词上",
    },
    "希区柯克桌下炸弹": {
        "goal": "首句让读者知道屋里藏着致命危机（毒茶/暗桩/倒计时），随后写两人在不知情状态下聊家常并一步步靠近危险物",
        "limit": "450–650 字，限时 15 分钟",
        "forbid": "殊不知、他不知道的是、危机四伏、气氛紧张",
        "check": "1) 读者是否领先角色知情；2) 家常话越温暖是否越让人手心冒汗",
    },
    "背面敷粉写强敌": {
        "goal": "写一位绝顶强者或极度危险人物入场，全程不直接描写他的容貌、气势或功力形容词，只写行家停手、路人误判与桌面器物余震",
        "limit": "400–600 字，限时 15 分钟",
        "forbid": "恐怖如斯、威压、气息强大、深不可测、倒吸一口凉气",
        "check": "1) 是否形成前中后三层侧面反响；2) 删光正面赞美后气场是否反而更强",
    },
    "MRU刺激反应语序": {
        "goal": "写一场 500 字突发遇袭或意外变故，每拍严格按「外部刺激→生理本能→动作台词」语序落笔，彻底消灭因果倒装",
        "limit": "450–600 字，限时 15 分钟",
        "forbid": "电光火石、千钧一发、愤怒地因为、决定反击因为",
        "check": "1) 是否外部声光痛感永远先于人物反应；2) 负伤或阻滞是否影响下一拍行动",
    },
    "反常合道冰山诀别": {
        "goal": "写两人永久诀别或重大失去，全程禁写哭泣与悲伤形容词，只借一件琐碎日常劳作或反常叮嘱撑起全部失落重量",
        "limit": "400–600 字，限时 15 分钟",
        "forbid": "分手、难过、流泪、眼眶红、心如刀割、不舍、悲伤",
        "check": "1) 情感顶点是否做到短句做减法；2) 是否有具体反常合道的日常细节",
    },
    "急脉缓受一秒慢镜": {
        "goal": "把一次不超过 3 秒的生死抉择或真相揭晓瞬间拉长到 450 字以上，靠微物声响、旧伤阻滞与停顿拉满压迫",
        "limit": "450–650 字，限时 15 分钟",
        "forbid": "瞬间、眨眼间、电光火石、时间仿佛静止",
        "check": "1) 时间放慢是否靠感官微距而非比喻堆砌；2) 慢镜结束是否一刀干脆落锤",
    },
    "犯中求避同宴异写": {
        "goal": "围绕同一场“鸿门宴”，用与常见剑拔弩张截然相反的“温情家常笑里藏刀”基调重写，并让第三位旁观者左右局势",
        "limit": "500–700 字，限时 15 分钟",
        "forbid": "剑拔弩张、各怀鬼胎、暗流涌动、皮笑肉不笑",
        "check": "1) 冷热基调是否与套路相反；2) 第三人是否在 4–6 轮内有关键动作切镜",
    },
    "骨相白描与动词差": {
        "goal": "写同一人物风光时与落魄后两次走进同一家铺子的对比切片，全程不用形容词评判命运，仅借两次同一动作的一字动词差（如拍→抠）与衣着器物磨损写穿落差",
        "limit": "400–600 字，限时 15 分钟",
        "forbid": "落魄、卑微、可怜、昔日风光、物是人非、沧桑",
        "check": "1) 是否有精准的前后一字动词差；2) 动作是否带出人物阶层骨相而非干瘪流水账",
    },
    "宏微共轭双线并剪": {
        "goal": "上半段写高层暖阁里轻描淡写改定一个条款或数字，下半段紧接写这项变动经层层传导落到底层小人物身上变成的具体柴米死局，并以同一视觉物件叠化收尾",
        "limit": "500–700 字，限时 15 分钟",
        "forbid": "官僚主义、压榨百姓、底层疾苦、黑暗腐败",
        "check": "1) 顶层轻决策与底层死账是否具备真实可算账的传导链；2) 全篇是否零直接道德控诉",
    },
    "春秋笔法冷并置": {
        "goal": "同日并排写出两份悬殊的账单、公文或记录（如前院寿宴账与后巷领尸条），通篇不写一个贬义词或抒情句，仅靠事实与数字碰撞制造寒意",
        "limit": "350–550 字，限时 15 分钟",
        "forbid": "奢靡、可恨、凄惨、愤慨、朱门酒肉臭、讽刺",
        "check": "1) 全段是否零道德形容词与议论句；2) 两组冰冷事实是否自带强烈对比刺痛感",
    },
    "省笔跳斩高潮": {
        "goal": "写一场极惨烈或极决绝的复仇/厮杀，但完全跳过正面打斗现场，只写行动前掩实门闩与次日清晨洗刀水迹、尚温酒盏和旁人发现的余迹",
        "limit": "400–600 字，限时 15 分钟",
        "forbid": "血战、刀光剑影、激战正酣、杀气腾腾、苦战",
        "check": "1) 是否坚决略去正面血腥交锋；2) 事后物理余迹是否足够冷冽让读者自行脑补全过程",
    },
    "陌生化初见视角": {
        "goal": "借孩童、外行或异乡人的眼睛描写一件成年人熟视无睹的残酷仪式或现代职场流程，彻底剥除概念名称，只还原为原始物理动作与感官触感",
        "limit": "450–650 字，限时 15 分钟",
        "forbid": "行刑、裁员、审讯、残酷、制度、权力",
        "check": "1) 是否全篇剥离熟词概念标签；2) 比喻是否全部取自该外行/孩童自身的日常经验",
    },
    "反向冷叙悲喜交集": {
        "goal": "写一场抄家、破产或亲人离别前的剧变，但故意用极平静甚至一本正经计较半坛咸菜/两毛钱小账的荒诞冷幽默落笔，写出绝境里含泪带笑的穿透力",
        "limit": "450–650 字，限时 15 分钟",
        "forbid": "悲痛欲绝、痛不欲生、哭天抢地、心如刀割、凄惨",
        "check": "1) 是否戒断“惨事配惨词”同步腔；2) 笑意背后是否反而把真实的痛感推得更深",
    },
    "思想复调无稻草人对话": {
        "goal": "写主角与核心对手在重大伦理抉择（如开闸保城 vs 守堤保村）前的正面交锋，双方均无私心贪欲，各自持有一套自洽且愿以命抵责的大义逻辑",
        "limit": "500–750 字，限时 15 分钟",
        "forbid": "草菅人命、虚伪、卑鄙、邪恶、反派冷笑",
        "check": "1) 对手的立场是否站得住脚甚至令读者动摇；2) 是否避免用巧合或廉价说教化解两难",
    },
}


def _resolve_manuscript(target: Path, seq: int | None):
    if target.is_file():
        return target, None, {}, target.read_text(encoding="utf-8")
    if (target / "book.json").is_file():
        d = load(target)
        if seq is None:
            die("传入书目录时需要提供章号 seq")
        c = find_ch(d, seq)
        p = chapter_file(target, c)
        return p, target, d, p.read_text(encoding="utf-8")
    die(f"找不到正文或书目录：{target}")


def _cmd_critique(a):
    """非覆盖式主编逐段损益批注讲评（严禁修改原稿一字一字节）。"""
    path, book_dir, d, raw = _resolve_manuscript(Path(a.target), a.seq)
    orig_sha = hashlib.sha256(path.read_bytes()).hexdigest()
    rt = (d.get("route") or {}) if d else {}
    delivery = rt.get("delivery") or "连载"
    paras = [p.strip() for p in strip_md(raw).splitlines() if p.strip()]

    annotations: list[dict] = []
    for idx, p in enumerate(paras, 1):
        issues = []
        if _SUMMARY_OPENING.search(p) and len(HAN_RE.findall(p)) >= 45:
            issues.append(
                {
                    "tag": "概述流水账压缩",
                    "diagnosis": "以泛泛时间跨度概述多日事件，稀释了当下现场张力",
                    "move": "把重复过程压成一句带时间触感的过渡，直切最具代表性的一场正面交锋",
                    "gain": "大幅拉高场景密度与当下临场感，减少读者略读",
                    "tradeoff": "牺牲铺陈漫长时间感的舒缓节奏；若系严肃长篇蓄势可保留半句",
                    "guide_ref": "概述压缩与潜台词提纯 · 晚进早出切场",
                }
            )
        em_hits = _EMOTION_LABELS.findall(p)
        if em_hits:
            issues.append(
                {
                    "tag": "直白情绪标签",
                    "diagnosis": f"直接替读者宣判情绪（命中：{'、'.join(dict.fromkeys(em_hits))}）",
                    "move": "删掉抽象情绪词，改写角色手上的器物动作、声音停顿或违背常理的小选择",
                    "gain": "让读者自己感到压迫或心酸，消除“廉价解说感”",
                    "tradeoff": "写法更克制，需要前后文给足利害前提才能让读者读懂潜台词",
                    "guide_ref": "去套话白描 · 自由间接引语与内心沉默",
                }
            )
        quotes = QUOTED.findall(p)
        outside_han = len(HAN_RE.findall(QUOTED.sub("", p)))
        if quotes and outside_han <= 4 and len(HAN_RE.findall(p)) >= 20:
            issues.append(
                {
                    "tag": "真空对白缺道具支点",
                    "diagnosis": "纯台词往复，缺少动作穿插、视线落点与器物交互",
                    "move": "在台词停顿处插入一件交互器物或职业习惯动作，让动作与台词形成反差",
                    "gain": "立体化人物站位与潜台词张力，避免“广播剧对话流”",
                    "tradeoff": "会放慢纯口舌交锋的语速；短促快节奏吵架中可只隔两三句插一次动作",
                    "guide_ref": "谈判交锋动作穿插 · 四步场景感官组装",
                }
            )
        if STOCK_REACTION.search(p):
            issues.append(
                {
                    "tag": "身体套话替代选择",
                    "diagnosis": "用指尖/喉结/呼吸微动标情绪，缺乏可见后果",
                    "move": "改成有物理后果的动作（打翻杯子、攥皱单据）或直接落到角色下一步选择",
                    "gain": "清除 AI 惯用身体微动作套路，增强人物主体性",
                    "tradeoff": "需多思考一拍当下场景可交互物件",
                    "guide_ref": "深层句法去 AI 四刀 · 情绪落回选择与后果",
                }
            )
        p_pros = analyze_chinese_prosody(p)
        if p_pros["plastic_idiom_count"] >= 2:
            top_id = "、".join(list(p_pros["plastic_idioms"].keys())[:4])
            issues.append(
                {
                    "tag": "四字套词淤积",
                    "diagnosis": f"单段堆砌现成塑料四字成语（{top_id}），削弱骨相质感",
                    "move": "删去现成四字成语，换为精准单音节动词（如楔/扣/搁/抠）与具象器物细节",
                    "gain": "显著提升汉语金石质感与独创白描神采",
                    "tradeoff": "需要更精准地观察人物动作与器物状态，不可顺手套词",
                    "guide_ref": "鲁迅式骨相白描 · 汉语声律气口",
                }
            )
        if p_pros["melodrama_overload_sentences"] >= 1:
            issues.append(
                {
                    "tag": "惨事配惨词煽情过载",
                    "diagnosis": "单句扎堆高烈度哭喊悲痛词，同步煽情反而稀释痛感",
                    "move": "改用语调—事件反向冷叙，或落回琐碎具体的反常日常动作做减法",
                    "gain": "用克制与反差逼出更深沉持久的读者余震",
                    "tradeoff": "要求前文把利害与人物感情铺足，克制才能起效",
                    "guide_ref": "语调—事件反向冷叙 · 情感顶点做减法",
                }
            )
        if p_pros["over_explained_hits"] >= 1:
            issues.append(
                {
                    "tag": "喂饭式满溢解释",
                    "diagnosis": "使用“这意味着/也就是说”替读者嚼碎结论，破坏召唤留白",
                    "move": "砍掉解释句，保留具体动作、数字或未尽台词让读者自行接通潜台词",
                    "gain": "激活伊瑟尔召唤结构空白，增强余味与截图传播力",
                    "tradeoff": "需确认前文线索已清晰可见，避免留白过度变成晦涩",
                    "guide_ref": "黑洞式沉默语法 · 春秋笔法冷并置",
                }
            )
        if issues:
            annotations.append({"paragraph": idx, "quote": p[:80], "items": issues})

    prosody_summary = analyze_chinese_prosody(raw)

    deep_warns, deep_meta = deep_syntax_findings(
        raw,
        delivery=delivery,
        platform=rt.get("platform") or "",
        era=d.get("era") or "",
    )
    focus = (a.focus or "潜台词 概述压缩 去AI").strip()
    craft_hits = CraftEngine().query_craft(focus, role="story-editor", delivery=delivery, top_k=2).get("results", [])

    payload = {
        "file": str(path),
        "original_sha256": orig_sha,
        "non_destructive": True,
        "delivery": delivery,
        "han_words": han_count(raw),
        "paragraph_annotations": annotations[:12],
        "prosody": prosody_summary,
        "deep_syntax_warnings": deep_warns,
        "deep_syntax_issues": deep_meta["total_issues"],
        "craft_references": [{"title": g["title"], "snippet": g["snippet"][:120]} for g in craft_hits],
    }
    if getattr(a, "json", False):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    print(f"# 主编逐段损益讲评（非覆盖只读｜原稿 SHA={orig_sha[:12]}｜{payload['han_words']} 字）")
    print("> 纪律：本模式绝不修改原稿文件；每处批注同时标明「改善了什么」与「牺牲/限制了什么」，由作者自主取舍。")
    if annotations:
        for ann in annotations[:10]:
            print(f"\n## 第 {ann['paragraph']} 段：「{ann['quote']}……」")
            for it in ann["items"]:
                print(f"- **病灶 [{it['tag']}]**：{it['diagnosis']}")
                print(f"  - 示范改法方向：{it['move']}")
                print(f"  - 改善了什么：{it['gain']}")
                print(f"  - 牺牲/限制了什么：{it['tradeoff']}")
                print(f"  - 对应指南：{it['guide_ref']}")
    else:
        print("\n- 段落级扫描未见明显流水账、直白情绪标签或身体套话，可进入朗读气口精修。")
    if deep_warns:
        print("\n## 全篇深层句法提醒")
        for w in deep_warns:
            print(f"- {w}")


def _cmd_same_topic(a):
    idea = (a.idea or "").strip()
    if not idea:
        die("coach same-topic 需要 --idea <一句话起始情境>")
    genres = split_names(a.genres) if a.genres else ["推理", "诡异", "家庭"]
    payload = {
        "idea": idea,
        "six_formats": [
            {"format": fmt, "structure": st, "delivery_move": mv} for fmt, st, mv in _SIX_FORMATS
        ],
        "genre_contrasts": [
            {
                "genre": g,
                "contract": _GENRE_CONTRACTS.get(g, ("类型主承诺", "按该题材核心读者期待设计冲突与兑现"))[0],
                "how_to_turn": _GENRE_CONTRACTS.get(g, ("类型主承诺", "围绕起始情境放大核心利益冲突与不可逆选择"))[1],
            }
            for g in genres
        ],
    }
    if getattr(a, "json", False):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    print(f"# 同题异写演练靶场：{idea}")
    print("## 一、六种篇幅容量展开对照（NG-EXM-01）")
    for row in payload["six_formats"]:
        print(f"- **{row['format']}**：骨架={row['structure']}｜落笔取舍={row['delivery_move']}")
    print("## 二、跨题材读者契约改写对照")
    for row in payload["genre_contrasts"]:
        print(f"- **[{row['genre']}] {row['contract']}**：{row['how_to_turn']}")


def _cmd_drill(a):
    where = Path(a.path)
    is_book = (where / "book.json").is_file()
    d = load(where) if is_book else {}
    root = book_root(where) if is_book else where

    chars: list[str] = []
    if is_book:
        cdir = where / L("characters")
        if cdir.is_dir():
            chars = [p.stem for p in sorted(cdir.glob("*.md")) if not p.stem.endswith("-采访")][:3]

    tech_card = None
    if getattr(a, "from_technique", None):
        cards = technique_cards(root)
        tid = a.from_technique.strip()
        if tid not in cards:
            die(f"找不到拆书技法卡：{tid}（先用 technique list 查看）")
        tech_card = cards[tid]

    # 结合成长档案自动推荐最弱项
    growth = read_json(root / AUTHOR_DIR / "成长档案.json", {"records": []})
    skill = (a.skill or "").strip()
    if not skill:
        recs = growth.get("records") or []
        if recs and (recs[-1].get("cv") or recs[-1].get("cv_after") or 0.4) < 0.32:
            skill = "破平衡对偶"
        elif recs and (recs[-1].get("stock_reactions") or 0) >= 3:
            skill = "强动词去套话"
        else:
            skill = "潜台词器物绑定"
    spec = _DRILL_SPECS.get(skill, _DRILL_SPECS["潜台词器物绑定"])

    payload = {
        "skill": skill,
        "available_skills": list(_DRILL_SPECS.keys()),
        "book": d.get("title") if is_book else "",
        "cast": chars or ["主角（自定）", "有利益冲突的对手（自定）"],
        "drill": spec,
        "source_boundary": "craft_close_reading（仅迁移抽象手法与失败边界，严禁夹带对标原著专名与私设）",
        "from_technique": (
            {
                "id": a.from_technique,
                "kind": tech_card.get("类"),
                "method": tech_card.get("手法"),
                "how": tech_card.get("怎么做"),
                "cost": tech_card.get("代价与失效"),
            }
            if tech_card
            else None
        ),
    }
    if getattr(a, "json", False):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    print(f"# 15 分钟微技法刻意练习：{skill}")
    print(f"- **出场人物**：{'、'.join(payload['cast'])}")
    print(f"- **练习目标**：{spec['goal']}")
    print(f"- **篇幅与限时**：{spec['limit']}")
    print(f"- **本轮禁用词红线**：{spec['forbid']}")
    print(f"- **自检验收点**：{spec['check']}")
    if payload["from_technique"]:
        tf = payload["from_technique"]
        print("## 拆书 L3 技法迁移（零原著专名边界）")
        print(f"- 迁移卡 {tf['id']} [{tf['kind']}]：{tf['method']}")
        print(f"- 操作骨架：{tf['how']}")
        print(f"- 代价与失效边界：{tf['cost']}")


def _render_growth_md(growth: dict) -> str:
    recs = growth.get("records") or []
    lines = ["# 个人笔力成长档案", "", "> 由 ncc_state.py coach growth / prose learn-diff 自动维护。", ""]
    if not recs:
        lines.append("（尚未记录章节或改稿蒸馏数据）")
        return "\n".join(lines) + "\n"
    lines += ["| 时间 | 书名 | 类型 / 章节 | 句长起伏 CV | 身体套话 | 深层句法问题 | 备注 |", "|---|---|---|---|---|---|---|"]
    for r in recs[-30:]:
        cv = r.get("cv") if r.get("cv") is not None else r.get("cv_after", "—")
        tag = f"第{r['seq']}章" if r.get("seq") is not None else r.get("kind", "记录")
        note = (
            f"压缩比 {r['compression_ratio'] * 100:+.1f}%"
            if r.get("compression_ratio") is not None
            else f"对白占比 {r.get('dialogue_share', '—')}"
        )
        lines.append(
            f"| {str(r.get('at', ''))[:10]} | {r.get('book', '—')} | {tag} | {cv} | "
            f"{r.get('stock_reactions', '—')} | {r.get('deep_syntax_issues', '—')} | {note} |"
        )
    return "\n".join(lines) + "\n"


def _cmd_growth(a):
    where = Path(a.path)
    is_book = (where / "book.json").is_file()
    root = book_root(where) if is_book else where
    g_json = root / AUTHOR_DIR / "成长档案.json"
    growth = read_json(g_json, {"records": []})

    if getattr(a, "record_chapter", None) is not None:
        if not is_book:
            die("--record-chapter 需要传入具体书目录")
        d = load(where)
        seq = int(a.record_chapter)
        c = find_ch(d, seq)
        p = chapter_file(where, c)
        raw = p.read_text(encoding="utf-8")
        rt = d.get("route") or {}
        rhythm = burstiness(raw) or {"cv": 0.0, "mean_len": 0.0}
        _, dm = deep_syntax_findings(
            raw,
            delivery=rt.get("delivery") or "连载",
            platform=rt.get("platform") or "",
            era=d.get("era") or "",
        )
        rec = {
            "at": now(),
            "kind": "chapter",
            "book": d.get("title") or where.name,
            "seq": seq,
            "han_words": han_count(raw),
            "cv": rhythm.get("cv", 0.0),
            "mean_len": rhythm.get("mean_len", 0.0),
            "dialogue_share": dialogue_share(raw),
            "stock_reactions": len(STOCK_REACTION.findall(raw)),
            "deep_syntax_issues": dm["total_issues"],
        }
        growth.setdefault("records", []).append(rec)
        write_json(g_json, growth)
        g_md = root / AUTHOR_DIR / "成长档案.md"
        g_md.write_text(_render_growth_md(growth), encoding="utf-8")
        print(
            f"OK 已记录第 {seq} 章笔力快照（CV={rec['cv']}｜身体套话 {rec['stock_reactions']}｜"
            f"深层句法问题 {rec['deep_syntax_issues']}）→ {g_json.relative_to(root)}"
        )
        return

    recs = growth.get("records") or []
    if getattr(a, "json", False):
        print(json.dumps(growth, ensure_ascii=False, indent=2))
        return
    print(_render_growth_md(growth).rstrip())
    if len(recs) >= 2:
        first_cv = recs[0].get("cv") or recs[0].get("cv_after") or 0
        last_cv = recs[-1].get("cv") or recs[-1].get("cv_after") or 0
        print(f"\n趋势摘要：累计记录 {len(recs)} 次，句长起伏 CV {first_cv} → {last_cv}。")


def cmd_coach(a):
    act = a.action
    if act == "critique":
        _cmd_critique(a)
    elif act == "same-topic":
        _cmd_same_topic(a)
    elif act == "drill":
        _cmd_drill(a)
    elif act == "growth":
        _cmd_growth(a)
    else:
        die(f"未知 coach 动作：{act}")
