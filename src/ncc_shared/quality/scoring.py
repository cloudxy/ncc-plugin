"""Shared standard-library scoring kernel for the file CLI and optional web service."""

from decimal import Decimal, InvalidOperation


def evaluate_report(policy, policy_hash, scheme, content, raw, sources=()):
    def incomplete(reason):
        return {"score": None, "verdict": "incomplete", "errors": [reason], "policy_hash": policy_hash}

    if scheme not in policy["profiles"] or not isinstance(raw, dict):
        return incomplete("未知评分方案或报告格式")
    expected = {x["key"] for x in policy["profiles"][scheme]}
    if set(raw) - {"dimensions", "hard", "coverage", "observations", "summary", "suggestions"}:
        return incomplete("报告含未注册字段")
    if not isinstance(raw.get("dimensions"), dict) or set(raw["dimensions"]) != expected:
        return incomplete("适用维度缺失或含未知项")
    if raw.get("hard") not in {"pass", "fail", "unknown"} or raw.get("coverage") != "complete":
        return incomplete("检查结论无效或覆盖不足")
    if not isinstance(raw.get("summary"), str) or not 0 < len(raw["summary"]) <= 4000:
        return incomplete("缺少有效总结")
    if not isinstance(raw.get("observations", []), list) or len(raw.get("observations", [])) > 100:
        return incomplete("问题清单无效")
    if not isinstance(raw.get("suggestions", []), list) or len(raw.get("suggestions", [])) > 10:
        return incomplete("修改建议无效")
    normalized, score, floor = {}, Decimal(0), False
    for rule in policy["profiles"][scheme]:
        key = rule["key"]
        dim = raw["dimensions"][key]
        if not isinstance(dim, dict) or set(dim) != {"score", "evidence", "reason"}:
            return incomplete(key + "分项字段无效")
        try:
            value = Decimal(str(dim["score"]))
        except (InvalidOperation, ValueError):
            return incomplete(key + "分数无效")
        if not value.is_finite() or not 0 <= value <= 5 or value * 2 != int(value * 2):
            return incomplete(key + "须为0至5的半分步长")
        evidence = dim["evidence"]
        if (
            not isinstance(evidence, list)
            or not 1 <= len(evidence) <= 8
            or not all(
                isinstance(quote, str) and quote and any(quote in text for text in (content, *sources))
                for quote in evidence
            )
        ):
            return incomplete(key + "证据不可定位")
        if not isinstance(dim["reason"], str) or not 0 < len(dim["reason"]) <= 2000:
            return incomplete(key + "缺少具体依据")
        normalized[key] = {**dim, "score": str(value)}
        score += Decimal(rule["weight"]) * value / 5
        floor |= value < policy["dimension_floor"]
    observations = raw.get("observations", [])
    if not all(
        isinstance(x, dict) and x.get("severity") in {"critical", "major", "minor"} for x in observations
    ):
        return incomplete("问题严重度无效")
    if not all(
        isinstance(x.get("quote"), str)
        and x["quote"]
        and any(x["quote"] in text for text in (content, *sources))
        and isinstance(x.get("reason"), str)
        and x["reason"].strip()
        for x in observations
    ):
        return incomplete("问题缺少可定位原文或具体理由")
    hard = raw["hard"] != "pass" or any(x["severity"] in {"critical", "major"} for x in observations)
    verdict = (
        "blocked"
        if hard
        else "restructure"
        if score < policy["restructure_threshold"]
        else "revise"
        if floor or score < policy["quality_threshold"]
        else "qualified"
    )
    return {
        "score": str(score.quantize(Decimal("0.1"))),
        "verdict": verdict,
        "policy_hash": policy_hash,
        "report": {**raw, "dimensions": normalized},
        "dimension_floor_failed": floor,
    }


def evaluate_continuity_report(policy_hash, content, raw, sources=(), *, min_decidable=0.8):
    """Deterministic validator for independent continuity hard-defect audit reports."""
    def incomplete(reason):
        return {
            "score": None,
            "verdict": "incomplete",
            "hard": "unknown",
            "decidable": 0.0,
            "errors": [reason],
            "policy_hash": policy_hash,
            "report": raw if isinstance(raw, dict) else {},
        }

    if not isinstance(raw, dict):
        return incomplete("硬伤审计报告不是JSON对象")
    allowed_keys = {"hard", "coverage", "decidable", "observations", "summary", "suggestions"}
    if set(raw) - allowed_keys:
        return incomplete("硬伤审计报告含未注册字段")
    hard_val = raw.get("hard")
    if hard_val not in {"pass", "fail", "unknown"}:
        return incomplete("硬伤结论无效")
    coverage = raw.get("coverage")
    if coverage not in {"complete", "incomplete"}:
        return incomplete("硬伤覆盖状态无效")
    summary = raw.get("summary")
    if not isinstance(summary, str) or not 0 < len(summary.strip()) <= 4000:
        return incomplete("硬伤审计缺少有效总结")
    observations = raw.get("observations", [])
    if not isinstance(observations, list) or len(observations) > 100:
        return incomplete("硬伤问题清单无效")
    suggestions = raw.get("suggestions", [])
    if not isinstance(suggestions, list) or len(suggestions) > 20 or not all(isinstance(s, str) for s in suggestions):
        return incomplete("硬伤修改建议无效")

    raw_decidable = raw.get("decidable")
    if raw_decidable is None:
        decidable = 1.0 if coverage == "complete" else 0.0
    else:
        try:
            dec_val = Decimal(str(raw_decidable))
        except (InvalidOperation, ValueError):
            return incomplete("可判定率不是合法数值")
        if not dec_val.is_finite() or dec_val < 0 or dec_val > 1:
            return incomplete("可判定率超出 0 至 1 范围")
        decidable = float(dec_val)

    for obs in observations:
        if not isinstance(obs, dict) or obs.get("severity") not in {"critical", "major", "minor"}:
            return incomplete("硬伤问题严重度无效")
        quote = obs.get("quote")
        reason = obs.get("reason")
        if (
            not isinstance(quote, str)
            or not quote
            or not any(quote in text for text in (content, *sources))
            or not isinstance(reason, str)
            or not reason.strip()
        ):
            return incomplete("硬伤问题缺少可定位原文或具体理由")

    has_blocking_obs = any(x["severity"] in {"critical", "major"} for x in observations)
    if hard_val == "fail" or has_blocking_obs:
        verdict = "blocked"
    elif hard_val == "unknown" or coverage != "complete" or decidable < min_decidable:
        verdict = "incomplete"
    else:
        verdict = "pass"

    normalized_report = {
        "hard": hard_val,
        "coverage": coverage,
        "decidable": round(decidable, 4),
        "observations": observations,
        "summary": summary.strip(),
        "suggestions": suggestions,
    }
    return {
        "score": None,
        "verdict": verdict,
        "hard": hard_val,
        "decidable": round(decidable, 4),
        "policy_hash": policy_hash,
        "report": normalized_report,
    }
