"""内置写作工艺统计、非受管可选工具探针与外部目录安全筛查（vendor status / vendor vet）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from ncc_shared.craft import CraftEngine, probe_optional_dependencies, vet_external_path

from .core import die


def cmd_vendor(a):
    act = a.action
    if act == "status":
        engine = CraftEngine()
        deps = probe_optional_dependencies()
        payload = {
            "native_craft_engine": {
                "self_contained": True,
                "stats": engine.stats(),
            },
            "optional_dependencies": deps,
        }
        if getattr(a, "json", False):
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return
        st = payload["native_craft_engine"]["stats"]
        print("# NCC 原生写作工艺引擎与可选增强工具状态（零受管第三方依赖）")
        print(
            f"- 内置原生工艺库：开箱自包含｜篇幅 {st['formats']} 类｜渠道 {st['platforms']} 类｜"
            f"写作方法 {st['craft_methods']} 张｜急救剧本 {st['playbooks']} 套｜"
            f"系统与制度原型 {st['systems_and_institutions']} 条｜做局原型 {st['schemes']} 套｜"
            f"感官模块 {st['sensory_modules']} 个｜名场面组合包 {st['scene_bundles']} 套"
        )
        print("## 可选本地增强工具（按需自装，缺失时保持标准库完整运行）")
        for name, info in deps.items():
            mark = "已安装" if info["available"] else "未安装"
            print(f"- {name} [{info['kind']}]：{mark} — {info['fallback']}")
        return

    if act == "vet":
        if not getattr(a, "path", None):
            die("vendor vet 需要指定待筛查的外部路径")
        report = vet_external_path(Path(a.path))
        if getattr(a, "json", False):
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            status = "PASS" if report["safe"] else "FAIL"
            print(f"VENDOR VET {status}：{report['path']}（已扫描 {report.get('scanned_files', 0)} 个数据文件）")
            if report.get("skipped_instruction_files"):
                print(
                    "  已隔离外部指令文件（绝不执行）："
                    + "、".join(report["skipped_instruction_files"][:8])
                )
            for item in report.get("findings") or []:
                print(f"  - [{item['kind']}] {item['file']}：{item['detail']}")
            if report.get("error"):
                print(f"  - 错误：{report['error']}")
        if not report["safe"]:
            sys.exit(1)
        return
    die(f"未知 vendor 动作：{act}")
