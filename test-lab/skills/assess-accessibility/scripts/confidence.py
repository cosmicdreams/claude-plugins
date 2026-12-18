"""How far to trust each root cause: high, medium or low, with a short reason.

A score starts from the source and moves one step for each other signal:

- source: an axe violation or pixel contrast 4, a browser check 3, a review proposal 2;
- reproduction (repro.py): reproduced on a fresh, settled page +1, inconclusive -1, not run 0;
- agreement (browser checks and contrast): a browser agrees when every reading of the element on
  the cause's pages failed there. Every browser that read it agrees, and at least two read it, +1;
  fewer than half agree -1 (a browser that failed it on one page and passed it on another counts
  as read, not agreeing);
- benchmark precision of the check (benchmark/precision.json): 0.95 or more with at least three
  true positives +1, below 0.8 -1; a check the benchmark does not plant gets nothing.

4 or more is high, 2 or 3 medium, 1 or less low. A cause that did not reproduce is not scored:
it is a lead.
"""
from collections import defaultdict

BASE = {"axe": 4, "contrast": 4, "browser": 3, "review": 2}
SOURCE_WORDS = {"axe": "axe violation", "contrast": "pixel contrast", "browser": "browser check", "review": "review proposal"}
RANK = {"low": 0, "medium": 1, "high": 2}


def agreement(readings):
    """{browser: [results]} -> {read, agree, mixed}: browsers with a pass or fail reading, those
    where every such reading failed, and those with both."""
    per = defaultdict(set)
    for browser, result in readings:
        if result in ("pass", "fail"):
            per[browser].add(result)
    return {"read": sorted(per), "agree": sorted(b for b, r in per.items() if r == {"fail"}),
            "mixed": sorted(b for b, r in per.items() if r == {"pass", "fail"})}


def bench_check(cause):
    return "contrast-text" if cause["source"] == "contrast" else cause.get("rule")


def score(cause, bench=None):
    """(level, reason, factors) for one cause; `cause` may carry `agreement` and `repro`."""
    source = cause["source"]
    total, words, factors = BASE.get(source, 2), [SOURCE_WORDS.get(source, source)], {"source": source}
    repro = (cause.get("repro") or {}).get("reproduced")
    if repro is True:
        total += 1
        words.append("reproduced on a fresh, settled page")
    elif repro == "inconclusive":
        total -= 1
        words.append("reproduction inconclusive")
    factors["repro"] = repro
    agree = cause.get("agreement")
    if agree and agree["read"]:
        read, ok = len(agree["read"]), len(agree["agree"])
        factors["agreement"] = agree
        if ok == read and read >= 2:
            total += 1
            words.append("failed in every browser that read it")
        elif ok * 2 < read:
            total -= 1
            words.append("failed consistently in fewer than half the browsers that read it"
                         + (" (it also passed elsewhere)" if agree["mixed"] else ""))
    check = bench_check(cause)
    measured = ((bench or {}).get("checks") or {}).get(check)
    if measured and measured.get("precision") is not None:
        factors["benchmark"] = {"check": check, **measured}
        if measured["precision"] >= 0.95 and measured.get("tp", 0) >= 3:
            total += 1
            words.append("the benchmark finds this check precise")
        elif measured["precision"] < 0.8:
            total -= 1
            words.append("the benchmark finds this check imprecise")
    level = "high" if total >= 4 else "medium" if total >= 2 else "low"
    factors["score"] = total
    return level, "; ".join(words), factors


def attach(causes, bench=None):
    for c in causes:
        c["confidence"], c["confidence_reason"], c["confidence_factors"] = score(c, bench)
    return causes
