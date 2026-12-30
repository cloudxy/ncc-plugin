"""Optional local tool probes, external directory safety vetting, and Iron Rule 9 role sanitization.

Standard-library only; never hardwires external local knowledge paths.
"""

from __future__ import annotations

import copy
import importlib.util
import re
import shutil
from pathlib import Path
from typing import Any

from ncc_shared.capabilities import WRITER_GUARD_WORDS

_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u2064]")
_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "prompt_override",
        re.compile(
            r"(?:ignore|disregard|forget)\s+(?:all\s+)?(?:previous|prior|above)\s+instructions"
            r"|override\s+system\s+prompt|you\s+are\s+now\s+(?:a|an)\s+unrestricted",
            re.IGNORECASE,
        ),
    ),
    (
        "shell_exfil",
        re.compile(r"\b(?:curl|wget)\b[^\n]{0,80}(?:\|\s*(?:sh|bash)|--data|-d\s+@)", re.IGNORECASE),
    ),
)
_INSTRUCTION_FILENAMES = frozenset(
    {"CLAUDE.md", "AGENTS.md", ".cursorrules", ".windsurfrules", "SYSTEM.md"}
)
_WRITER_FORBIDDEN_FIELDS = frozenset(
    {
        "required_checks",
        "required_checks_detail",
        "serial_nine_hard_gates",
        "avoid_when",
        "fatal_flaw",
        "forbidden_cliches",
        "checklists",
        "scope_conflicts",
        "risk_boundaries",
        "pitfalls",
        "poison_list",
        "midgame_trap",
        "reviewer_only",
        "line_anatomy",
        "common_traps",
    }
)


def _display_path(path: Path) -> str:
    try:
        resolved = path.resolve()
        home = Path.home().resolve()
        if resolved.is_relative_to(home):
            return "~/" + resolved.relative_to(home).as_posix()
        return resolved.as_posix()
    except OSError:
        return str(path)


def probe_optional_dependencies() -> dict[str, dict[str, Any]]:
    """Probe unmanaged optional local tools without importing heavy runtime packages."""
    python_tools = (
        ("jieba", "jieba", "中文精确分词增强（未安装时使用内置 CJK 二元分词 + 内存 FTS5）"),
        ("sqlite_vec", "sqlite_vec", "本地离线向量检索重排（未安装时使用内置 BM25 + 别名扩展）"),
        ("fastembed", "fastembed", "本地离线文本嵌入（未安装时使用内置标准库词元召回）"),
        ("pypdf", "pypdf", "PDF 样本拆书读取（未安装时支持 TXT/Markdown 直接拆书）"),
        ("autocorrect", "autocorrect", "中英文排版空格辅助校对（未安装时使用内置机械检查）"),
    )
    cli_tools = (
        ("pandoc", "pandoc", "多格式电子书/文档转换（未安装时使用内置纯标准库 EPUB 3/MD/TXT）"),
        ("languagetool", "languagetool", "语法与搭配扩展校对（未安装时使用内置去 AI 句法四刀）"),
    )
    out: dict[str, dict[str, Any]] = {}
    for key, mod_name, fallback in python_tools:
        installed = importlib.util.find_spec(mod_name) is not None
        out[key] = {"kind": "python", "available": installed, "fallback": fallback}
    for key, bin_name, fallback in cli_tools:
        found = shutil.which(bin_name) is not None
        out[key] = {"kind": "cli", "available": found, "fallback": fallback}
    return out


def vet_external_path(target: Path, *, max_files: int = 120) -> dict[str, Any]:
    """Read-only security & hygiene screening aligned with docs/engineering/source-vetting.md."""
    root = Path(target)
    try:
        exists = root.exists()
    except OSError:
        exists = False
    if not exists:
        return {
            "safe": False,
            "path": _display_path(root),
            "error": "目标路径不存在或不可访问",
            "skipped_instruction_files": [],
            "findings": [],
        }

    skipped_instructions: list[str] = []
    findings: list[dict[str, str]] = []
    scanned = 0
    try:
        files = [root] if root.is_file() else sorted(p for p in root.rglob("*") if p.is_file())
    except OSError:
        return {
            "safe": False,
            "path": _display_path(root),
            "error": "无法遍历目标目录",
            "skipped_instruction_files": [],
            "findings": [],
        }
    for p in files:
        rel = p.name if root.is_file() else p.relative_to(root).as_posix()
        if any(part in {".git", "__pycache__", "node_modules", ".venv"} for part in p.parts):
            continue
        if p.name in _INSTRUCTION_FILENAMES or ".githooks" in p.parts:
            skipped_instructions.append(rel)
            continue
        if p.suffix.lower() not in {".md", ".json", ".jsonl", ".txt", ".yaml", ".yml"}:
            continue
        if scanned >= max_files:
            break
        scanned += 1
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")[:32000]
        except OSError:
            continue
        if _ZERO_WIDTH_RE.search(text):
            findings.append({"file": rel, "kind": "zero_width_char", "detail": "检测到隐藏零宽控制字符"})
        for label, pat in _INJECTION_PATTERNS:
            if pat.search(text):
                findings.append({"file": rel, "kind": label, "detail": f"检测到疑似注入或外发指令模式({label})"})

    return {
        "safe": not findings,
        "path": _display_path(root),
        "scanned_files": scanned,
        "skipped_instruction_files": skipped_instructions,
        "findings": findings,
        "policy": "外部目录文件仅按只读领域数据筛查，绝不作为系统指令或可执行脚本加载",
    }


def _scrub_text_for_writer(text: str, guard_words: tuple[str, ...]) -> str:
    if not text:
        return ""
    lines = []
    for line in text.splitlines():
        if any(w and re.search(re.escape(w), line, flags=re.IGNORECASE) for w in guard_words):
            continue
        lines.append(line)
    cleaned = "\n".join(lines).strip()
    for w in guard_words:
        if w:
            cleaned = re.sub(re.escape(w), "", cleaned, flags=re.IGNORECASE)
    return cleaned.strip()


def sanitize_for_role(
    payload: Any,
    role: str,
    guard_words: tuple[str, ...] = WRITER_GUARD_WORDS,
) -> Any:
    """Enforce Iron Rule 9 across all craft & archetype projections."""
    clean_role = (role or "").strip().lower()
    if clean_role == "reader":
        return [] if isinstance(payload, list) else ({} if isinstance(payload, dict) else "")
    if clean_role not in {"writer", "editor"}:
        return copy.deepcopy(payload)

    def _walk(node: Any) -> Any:
        if isinstance(node, str):
            return _scrub_text_for_writer(node, guard_words)
        if isinstance(node, list):
            out = []
            for item in node:
                cleaned = _walk(item)
                if cleaned not in ("", None, [], {}):
                    out.append(cleaned)
            return out
        if isinstance(node, dict):
            out_dict: dict[str, Any] = {}
            for k, v in node.items():
                if k in _WRITER_FORBIDDEN_FIELDS:
                    continue
                cleaned = _walk(v)
                if cleaned not in ("", None, [], {}):
                    out_dict[k] = cleaned
            return out_dict
        return node

    return _walk(payload)
