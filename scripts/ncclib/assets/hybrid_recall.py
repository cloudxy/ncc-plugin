"""别名感知的内存 SQLite FTS5/BM25 混合召回引擎（纯只读、零磁盘副作用，可选叠加 jieba）。"""

from __future__ import annotations

import importlib.util
import math
import re
import sqlite3
from collections import Counter
from pathlib import Path

from ..foundation.core import CATEGORY_DIR, L, bigrams

_ALIAS_LINE_RE = re.compile(
    r"^(?:[-*]\s*)?(?:\*\*)?(?:别名|外号|字号|旧称|简称|又称|代号)(?:\*\*)?[：:]\s*(.+)$",
    re.M,
)


def _split_aliases(raw: str) -> list[str]:
    cleaned = re.sub(r"[（）()【】\[\]「」\"']", " ", raw or "")
    out = []
    for part in re.split(r"[,，、;；/\s]+", cleaned):
        tok = part.strip()
        if 1 < len(tok) <= 16 and tok not in {"无", "暂无", "未知", "待定", "——", "-"}:
            out.append(tok)
    return out


def extract_alias_groups(book_dir: Path) -> dict[str, set[str]]:
    """从人物卡、设定类目卡与设定词典只读抽取实体双向别名簇。"""
    groups: list[set[str]] = []

    def _register(names: list[str]):
        clean = {n.strip() for n in names if n and len(n.strip()) >= 2}
        if len(clean) < 2:
            return
        merged = set(clean)
        kept: list[set[str]] = []
        for g in groups:
            if g & merged:
                merged |= g
            else:
                kept.append(g)
        kept.append(merged)
        groups[:] = kept

    cdir = book_dir / L("characters")
    if cdir.is_dir():
        for p in sorted(cdir.glob("*.md")):
            if p.stem.endswith("-采访"):
                continue
            text = p.read_text(encoding="utf-8", errors="ignore")
            aliases = []
            for m in _ALIAS_LINE_RE.finditer(text):
                aliases.extend(_split_aliases(m.group(1)))
            if aliases:
                _register([p.stem, *aliases])

    cat_dir = book_dir / CATEGORY_DIR
    if cat_dir.is_dir():
        for p in sorted(cat_dir.rglob("*.md")):
            text = p.read_text(encoding="utf-8", errors="ignore")
            aliases = []
            for m in _ALIAS_LINE_RE.finditer(text):
                aliases.extend(_split_aliases(m.group(1)))
            if aliases:
                _register([p.stem, *aliases])

    lex = book_dir / L("lexicon")
    if lex.is_file():
        for line in lex.read_text(encoding="utf-8", errors="ignore").splitlines():
            if not line.strip().startswith("|"):
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if not cells or cells[0] in ("条目", "词条", "名称") or set(cells[0]) <= {"-", ":"}:
                continue
            m_paren = re.match(r"^([^（(]+)[（(]([^）)]+)[）)]", cells[0])
            if m_paren:
                _register([m_paren.group(1).strip(), *_split_aliases(m_paren.group(2))])

    lookup: dict[str, set[str]] = {}
    for g in groups:
        for name in g:
            lookup[name] = set(g)
    return lookup


def expand_query_terms(words: list[str], alias_lookup: dict[str, set[str]]) -> list[str]:
    expanded: list[str] = []
    seen: set[str] = set()
    for w in words:
        w = w.strip()
        if not w:
            continue
        for cand in [w, *sorted(alias_lookup.get(w, ()))]:
            if cand not in seen:
                seen.add(cand)
                expanded.append(cand)
    return expanded


def _tokenize_for_fts(text: str) -> list[str]:
    raw = (text or "").strip()
    if not raw:
        return []
    toks: list[str] = []
    if importlib.util.find_spec("jieba") is not None:
        try:
            import jieba  # type: ignore[import-not-found]

            toks.extend(t.strip().lower() for t in jieba.cut_for_search(raw) if len(t.strip()) >= 2)
        except Exception:
            pass
    for seg in re.findall(r"[A-Za-z0-9_-]{2,}|[\u4e00-\u9fff]{2,}", raw):
        low = seg.lower()
        toks.append(low)
        if re.fullmatch(r"[\u4e00-\u9fff]+", seg) and len(seg) > 2:
            toks.extend(seg[i : i + 2] for i in range(len(seg) - 1))
    return toks


def _fts5_rank(units: list[tuple[str, int | None, str]], terms: list[str]) -> dict[int, float]:
    """使用纯内存 SQLite FTS5 BM25 评分（零磁盘文件）；不可用时返回空 dict 交纯 Python BM25 接管。"""
    q_toks = list(dict.fromkeys(t for term in terms for t in _tokenize_for_fts(term)))
    if not q_toks:
        return {}
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute("CREATE VIRTUAL TABLE docs USING fts5(body, tokenize='unicode61')")
        conn.executemany(
            "INSERT INTO docs(rowid, body) VALUES (?, ?)",
            [(idx, " ".join(_tokenize_for_fts(text))) for idx, (_, _, text) in enumerate(units)],
        )
        fts_query = " OR ".join(f'"{t.replace(chr(34), "")}"' for t in q_toks[:24] if t)
        if not fts_query:
            return {}
        rows = conn.execute(
            "SELECT rowid, bm25(docs) FROM docs WHERE docs MATCH ?",
            (fts_query,),
        ).fetchall()
        # sqlite bm25 越小越相关（通常为负值），转为正分
        return {int(rid): max(0.1, -float(score) + 1.0) for rid, score in rows}
    except sqlite3.OperationalError:
        return {}
    finally:
        conn.close()


def _python_bm25_rank(units: list[tuple[str, int | None, str]], terms: list[str]) -> dict[int, float]:
    q_toks = set(t for term in terms for t in _tokenize_for_fts(term))
    if not q_toks or not units:
        return {}
    doc_toks = [_tokenize_for_fts(text) for _, _, text in units]
    avgdl = sum(len(d) for d in doc_toks) / max(len(doc_toks), 1)
    df = Counter()
    for d in doc_toks:
        for t in set(d):
            df[t] += 1
    n_docs = len(doc_toks)
    scores: dict[int, float] = {}
    for idx, d in enumerate(doc_toks):
        tf = Counter(d)
        dl = len(d) or 1
        s = 0.0
        for qt in q_toks:
            f = tf.get(qt, 0)
            if not f:
                continue
            idf = math.log(1.0 + (n_docs - df[qt] + 0.5) / (df[qt] + 0.5))
            s += idf * (f * 2.5) / (f + 1.5 * (0.25 + 0.75 * dl / max(avgdl, 1.0)))
        if s > 0:
            scores[idx] = s
    return scores


def rank_recall_hits(
    units: list[tuple[str, int | None, str]],
    words: list[str],
    expanded_terms: list[str],
    *,
    top: int = 10,
) -> list[tuple[float, str, int | None, str]]:
    """结合别名扩展、精确命中、二元重叠与内存 FTS5/BM25 输出排序结果。"""
    if not units or not expanded_terms:
        return []
    fts_scores = _fts5_rank(units, expanded_terms)
    if not fts_scores:
        fts_scores = _python_bm25_rank(units, expanded_terms)
    qb = bigrams("".join(expanded_terms))
    hits: list[tuple[float, str, int | None, str]] = []
    for idx, (src, ch, text) in enumerate(units):
        exact_direct = sum(text.count(w) for w in words)
        exact_alias = sum(text.count(t) for t in expanded_terms if t not in words)
        overlap = len(qb & bigrams(text))
        bm25 = fts_scores.get(idx, 0.0)
        if not exact_direct and not exact_alias and overlap < 2 and bm25 <= 0.0:
            continue
        score = exact_direct * 6.0 + exact_alias * 4.5 + bm25 * 2.0 + overlap
        hits.append((score, src, ch, text))
    hits.sort(key=lambda x: -x[0])
    return hits[:top]
