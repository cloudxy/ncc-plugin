"""开放生态探针、全篇幅路由、制度权谋做局、深层句法感官工坊、五轮急救与作家陪练命令解析器。"""

from ...assets.coaching import cmd_coach
from ...foundation.vendor_probe import cmd_vendor
from ...narrative.autocommit import cmd_autocommit
from ...narrative.routing import DELIVERY_MODES, ENTRY_MODES, FORMATS_8, PLATFORMS_9, cmd_route
from ...narrative.schemes import cmd_scheme
from ...quality.clinic import cmd_clinic
from ...quality.prose_craft import cmd_prose


def register_vendor(sub):
    p = sub.add_parser("vendor", help="内置原生工艺库统计、可选本地增强工具探针与外部目录安全筛查")
    p.add_argument("action", choices=["status", "vet"])
    p.add_argument("path", nargs="?")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_vendor)


def register_route(sub):
    p = sub.add_parser("route", help="三入口×八篇幅×九渠道交稿门禁路由与首屏300字实验室")
    rs = p.add_subparsers(dest="action", required=True)

    r_set = rs.add_parser("set", help="设置本书创作入口、篇幅、渠道、交稿门禁与三维叙事路由")
    r_set.add_argument("book_dir")
    r_set.add_argument("--entry", choices=list(ENTRY_MODES), default="serial")
    r_set.add_argument("--format", choices=list(FORMATS_8), default="多卷长篇")
    r_set.add_argument("--platform", choices=list(PLATFORMS_9), default="")
    r_set.add_argument("--delivery", choices=list(DELIVERY_MODES), default="")
    r_set.add_argument("--words-band", default="")
    r_set.add_argument("--container", default="")
    r_set.add_argument("--grammar", default="")
    r_set.set_defaults(fn=cmd_route)

    r_show = rs.add_parser("show", help="查看当前创作路线、生效/豁免门禁与指导库匹配")
    r_show.add_argument("book_dir")
    r_show.add_argument("--json", action="store_true")
    r_show.set_defaults(fn=cmd_route)

    r_lab = rs.add_parser("lab", help="首屏黄金300字与简介承诺一致性实验室")
    r_lab.add_argument("book_dir")
    r_lab.add_argument("--file")
    r_lab.add_argument("--synopsis", default="")
    r_lab.add_argument("--json", action="store_true")
    r_lab.set_defaults(fn=cmd_route)


def register_scheme(sub):
    p = sub.add_parser("scheme", help="制度红线与64套权谋做局原型、防降智校验、IF分支推演与三线编织仪")
    ss = p.add_subparsers(dest="action", required=True)

    s_q = ss.add_parser("query", help="检索内置金手指系统、社会制度红线与八大领域权谋做局原型")
    s_q.add_argument("query_text")
    s_q.add_argument("--domain", default="all")
    s_q.add_argument("--genre", default="")
    s_q.add_argument("--top-k", type=int, default=6)
    s_q.add_argument("--json", action="store_true")
    s_q.set_defaults(fn=cmd_scheme)

    s_t = ss.add_parser("trace", help="按编号精确追溯原型（如 QM-01、QM-49、P01）")
    s_t.add_argument("entry_id")
    s_t.add_argument("--json", action="store_true")
    s_t.set_defaults(fn=cmd_scheme)

    s_c = ss.add_parser("combo", help="查询连环局组合图谱与三层局中局骨架")
    s_c.add_argument("entry_id")
    s_c.add_argument("--json", action="store_true")
    s_c.set_defaults(fn=cmd_scheme)

    s_p = ss.add_parser("plan", help="立博弈局卡并强制校验反派防降智三件套")
    s_p.add_argument("book_dir")
    s_p.add_argument("--title", required=True)
    s_p.add_argument("--archetype", required=True)
    s_p.add_argument("--nested", default="")
    s_p.add_argument("--villain", required=True)
    s_p.add_argument("--villain-chips", required=True)
    s_p.add_argument("--blind-spot", required=True)
    s_p.add_argument("--fallback", required=True)
    s_p.add_argument("--creed", default="")
    s_p.add_argument("--intel-level", type=int, default=2)
    s_p.add_argument("--ch", default="")
    s_p.set_defaults(fn=cmd_scheme)

    s_b = ss.add_parser("branch", help="落笔前 IF 三分支剧情风险推演")
    s_b.add_argument("book_dir")
    s_b.add_argument("seq", type=int)
    s_b.add_argument("--goal", required=True)
    s_b.add_argument("--option-a", default="")
    s_b.add_argument("--option-b", default="")
    s_b.add_argument("--option-c", default="")
    s_b.add_argument("--pick", default="")
    s_b.add_argument("--save", action="store_true")
    s_b.set_defaults(fn=cmd_scheme)

    s_w = ss.add_parser("weave", help="Strand Weave 三线编织节拍与双时间线信息差审计")
    s_w.add_argument("book_dir")
    s_w.add_argument("--from", dest="from_ch", type=int)
    s_w.add_argument("--to", dest="to_ch", type=int)
    s_w.add_argument("--window", default="")
    s_w.add_argument("--max-gap", type=int, default=5)
    s_w.add_argument("--json", action="store_true")
    s_w.set_defaults(fn=cmd_scheme)


def register_prose(sub):
    p = sub.add_parser("prose", help="四步场景感官组装、双角色对戏沙盒、遮名盲测、深层句法去AI与改稿蒸馏")
    ps = p.add_subparsers(dest="action", required=True)

    p_a = ps.add_parser("assemble", help="按场地→人物磨损→器物状态→力学四步组装场景感官与语域")
    p_a.add_argument("book_dir")
    p_a.add_argument("--seq", type=int)
    p_a.add_argument("--scene", default="")
    p_a.add_argument("--bundle", default="")
    p_a.add_argument("--genre", default="")
    p_a.add_argument("--json", action="store_true")
    p_a.set_defaults(fn=cmd_prose)

    p_d = ps.add_parser("dialogue-box", help="双角色即兴对戏沙盒与双层潜台词/话轮动力学卡")
    p_d.add_argument("book_dir")
    p_d.add_argument("--chars", required=True)
    p_d.add_argument("--conflict", default="")
    p_d.add_argument("--prop", default="")
    p_d.add_argument("--distance", default="近贴自由间接")
    p_d.add_argument("--tactic", default="")
    p_d.add_argument("--json", action="store_true")
    p_d.set_defaults(fn=cmd_prose)

    p_blk = ps.add_parser("blocking", help="三人以上群像或动作戏空间三角调度卡")
    p_blk.add_argument("book_dir")
    p_blk.add_argument("--seq", type=int)
    p_blk.add_argument("--chars", default="")
    p_blk.add_argument("--terrain", default="")
    p_blk.add_argument("--conflict", default="")
    p_blk.add_argument("--json", action="store_true")
    p_blk.set_defaults(fn=cmd_prose)

    p_b = ps.add_parser("blind-voice", help="遮名对白盲测与角色声口区分度分析")
    p_b.add_argument("target")
    p_b.add_argument("seq", nargs="?", type=int)
    p_b.add_argument("--json", action="store_true")
    p_b.set_defaults(fn=cmd_prose)

    p_c = ps.add_parser("deep-check", help="深层去 AI 句法四刀与载体排版呼吸检测")
    p_c.add_argument("target")
    p_c.add_argument("seq", nargs="?", type=int)
    p_c.add_argument("--strict", action="store_true")
    p_c.add_argument("--json", action="store_true")
    p_c.set_defaults(fn=cmd_prose)

    p_pr = ps.add_parser("prosody", help="汉语声律气口、单音节动词密度、四字套词淤积与留白分析")
    p_pr.add_argument("target")
    p_pr.add_argument("seq", nargs="?", type=int)
    p_pr.add_argument("--json", action="store_true")
    p_pr.set_defaults(fn=cmd_prose)

    p_l = ps.add_parser("learn-diff", help="比对 AI 初稿与作者改定稿，蒸馏个人文风偏好")
    p_l.add_argument("book_dir")
    p_l.add_argument("--draft", required=True)
    p_l.add_argument("--revised", required=True)
    p_l.add_argument("--apply", action="store_true")
    p_l.add_argument("--json", action="store_true")
    p_l.set_defaults(fn=cmd_prose)


def register_clinic(sub):
    p = sub.add_parser("clinic", help="倒列场景删留审计、五轮非破坏改稿状态机、平庸章阻断与九大症状急救")
    cs = p.add_subparsers(dest="action", required=True)

    c_r = cs.add_parser("reverse-audit", help="从末场倒推生成场景删留审计表")
    c_r.add_argument("book_dir")
    c_r.add_argument("--from", dest="from_ch", type=int)
    c_r.add_argument("--to", dest="to_ch", type=int)
    c_r.add_argument("--write", action="store_true")
    c_r.add_argument("--json", action="store_true")
    c_r.set_defaults(fn=cmd_clinic)

    c_pi = cs.add_parser("pass-init", help="初始化五轮改稿并备份 v1-初稿原件")
    c_pi.add_argument("book_dir")
    c_pi.add_argument("--scope", default="full")
    c_pi.set_defaults(fn=cmd_clinic)

    c_pa = cs.add_parser("pass-advance", help="留档当前轮快照、记录三项修订手记并推进下一轮")
    c_pa.add_argument("book_dir")
    c_pa.add_argument("--location", required=True)
    c_pa.add_argument("--change", required=True)
    c_pa.add_argument("--cause", required=True)
    c_pa.set_defaults(fn=cmd_clinic)

    c_ps = cs.add_parser("pass-status", help="查看当前五轮改稿进度与留档版本")
    c_ps.add_argument("book_dir")
    c_ps.add_argument("--json", action="store_true")
    c_ps.set_defaults(fn=cmd_clinic)

    c_m = cs.add_parser("mediocrity-check", help="连载平庸鸡肋章阻断检测（保护安静重力场戏）")
    c_m.add_argument("book_dir")
    c_m.add_argument("seq", type=int)
    c_m.set_defaults(fn=cmd_clinic)

    c_res = cs.add_parser("rescue", help="九大症状靶向急救门诊与最小改动半径处方")
    c_res.add_argument("book_dir")
    c_res.add_argument("symptom")
    c_res.add_argument("--json", action="store_true")
    c_res.set_defaults(fn=cmd_clinic)


def register_coach(sub):
    p = sub.add_parser("coach", help="作家功力陪练：非覆盖主编逐段讲评、同题异写、15分钟微练习与成长档案")
    ks = p.add_subparsers(dest="action", required=True)

    k_c = ks.add_parser("critique", help="非覆盖式主编逐段损益批注讲评（严禁修改原稿）")
    k_c.add_argument("target")
    k_c.add_argument("seq", nargs="?", type=int)
    k_c.add_argument("--focus", default="")
    k_c.add_argument("--json", action="store_true")
    k_c.set_defaults(fn=cmd_coach)

    k_s = ks.add_parser("same-topic", help="同题六篇幅×三题材异写对照靶场")
    k_s.add_argument("--idea", required=True)
    k_s.add_argument("--genres", default="推理,诡异,家庭")
    k_s.add_argument("--json", action="store_true")
    k_s.set_defaults(fn=cmd_coach)

    k_d = ks.add_parser("drill", help="15分钟靶向微技法练习（支持挂接拆书L3零专名技法卡）")
    k_d.add_argument("path")
    k_d.add_argument("--skill", default="")
    k_d.add_argument("--from-technique", default="")
    k_d.add_argument("--json", action="store_true")
    k_d.set_defaults(fn=cmd_coach)

    k_g = ks.add_parser("growth", help="查看或记录跨章个人笔力成长档案")
    k_g.add_argument("path")
    k_g.add_argument("--record-chapter", type=int)
    k_g.add_argument("--json", action="store_true")
    k_g.set_defaults(fn=cmd_coach)


def register_autocommit(sub):
    p = sub.add_parser("autocommit", help="写后候选实体/状态/承诺自动抽取与加锁事务入账")
    ac = p.add_subparsers(dest="action", required=True)

    a_e = ac.add_parser("extract", help="从正文抽取候选台账变更清单（不修改真账）")
    a_e.add_argument("book_dir")
    a_e.add_argument("seq", type=int)
    a_e.add_argument("--json", action="store_true")
    a_e.set_defaults(fn=cmd_autocommit)

    a_a = ac.add_parser("apply", help="在排他文件锁下将确认后的候选清单事务化写入台账")
    a_a.add_argument("book_dir")
    a_a.add_argument("seq", type=int)
    a_a.add_argument("--confirm", action="store_true")
    a_a.set_defaults(fn=cmd_autocommit)


REGISTRARS = {
    "vendor": register_vendor,
    "route": register_route,
    "scheme": register_scheme,
    "prose": register_prose,
    "clinic": register_clinic,
    "coach": register_coach,
    "autocommit": register_autocommit,
}
