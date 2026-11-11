"""Compare predictions against gold, field by field."""
import json
import re
import sys
from difflib import SequenceMatcher
from collections import defaultdict
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from engine.schema import Notification  # noqa: E402

ROOT = Path(__file__).resolve().parent
TOP_FIELDS = ["title", "advt_no", "apply_start", "apply_end", "total_vacancies", "fee_by_category"]
POST_FIELDS = ["vacancies", "pay_level", "min_qualification", "required_streams", "gender_restriction", "states"]
AGE_FIELDS = ["min_age", "max_age", "as_on", "relaxation_years"]


def norm(v):
    if isinstance(v, list):
        return sorted(str(x).lower() for x in v)
    if isinstance(v, dict):
        return {str(k).upper(): v[k] for k in v}
    if isinstance(v, str):
        return " ".join(v.lower().split())
    return v


def same(field, g, p) -> bool:
    """Exact match after normalising, except where wording legitimately varies:
    titles match on word overlap, advertisement numbers ignore spacing/punctuation."""
    if field == "title" and g and p:
        gw, pw = set(re.findall(r"\w+", g.lower())), set(re.findall(r"\w+", p.lower()))
        return len(gw & pw) / max(1, min(len(gw), len(pw))) >= 0.8
    if field == "advt_no" and g and p:
        return re.sub(r"[^a-z0-9]", "", g.lower()) == re.sub(r"[^a-z0-9]", "", p.lower())
    return norm(g) == norm(p)


def name_key(s: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", s.lower()))


def match_posts(gold, pred):
    """Pair each gold post with the most similar unused predicted post (ratio >= 0.6)."""
    left = {i: name_key(p.post_name) for i, p in enumerate(pred)}
    pairs = {}
    for gp in gold:
        gk = name_key(gp.post_name)
        best, score = None, 0.0
        for i, pk in left.items():
            r = 1.0 if (gk in pk or pk in gk) and min(len(gk), len(pk)) > 3 else SequenceMatcher(None, gk, pk).ratio()
            if r > score:
                best, score = i, r
        if best is not None and score >= 0.6:
            pairs[gp.post_name] = pred[best]
            left.pop(best)
        else:
            pairs[gp.post_name] = None
    return pairs


def main() -> int:
    gold_files = sorted((ROOT / "gold").glob("*.json"))
    if not gold_files:
        print("no gold files")
        return 1
    hits = defaultdict(int)
    totals = defaultdict(int)
    misses = []
    missing_predictions = 0
    by_source = defaultdict(lambda: [0, 0])
    for gf in gold_files:
        pf = ROOT / "predictions" / gf.name
        if not pf.exists():
            missing_predictions += 1
            continue
        g = Notification(**json.loads(gf.read_text()))
        p = Notification(**json.loads(pf.read_text()))
        source = "groq" if any("fallback" in r for r in p.review_reasons) else "gemini"
        before = (sum(hits.values()), sum(totals.values()))
        for f in TOP_FIELDS:
            totals[f] += 1
            if same(f, getattr(g, f), getattr(p, f)):
                hits[f] += 1
            else:
                misses.append((g.slug, f, getattr(g, f), getattr(p, f)))
        pairs = match_posts(g.posts, p.posts)
        for name, pp in pairs.items():
            totals["post_found"] += 1
            if pp is not None:
                hits["post_found"] += 1
            else:
                misses.append((g.slug, "post_found", name, None))
        for gp in g.posts:
            name, pp = gp.post_name, pairs[gp.post_name]
            for f in POST_FIELDS:
                totals[f"post.{f}"] += 1
                if pp is not None and norm(getattr(gp, f)) == norm(getattr(pp, f)):
                    hits[f"post.{f}"] += 1
                else:
                    misses.append((g.slug, f"{name}.{f}", getattr(gp, f), getattr(pp, f) if pp else None))
            for f in AGE_FIELDS:
                totals[f"post.age.{f}"] += 1
                if pp is not None and norm(getattr(gp.age, f)) == norm(getattr(pp.age, f)):
                    hits[f"post.age.{f}"] += 1
                else:
                    misses.append((g.slug, f"{name}.age.{f}", getattr(gp.age, f), getattr(pp.age, f) if pp else None))
        by_source[source][0] += sum(hits.values()) - before[0]
        by_source[source][1] += sum(totals.values()) - before[1]

    report = {k: round(hits[k] / totals[k], 3) for k in totals}
    overall = round(sum(hits.values()) / max(1, sum(totals.values())), 3)
    print(f"{'field':28} {'acc':>6}  {'n':>4}")
    for k in sorted(report, key=report.get):
        print(f"{k:28} {report[k]:6.1%}  {totals[k]:4}")
    print(f"\noverall field accuracy: {overall:.1%} over {len(gold_files) - missing_predictions} notifications")
    for src, (h, t) in sorted(by_source.items()):
        print(f"  {src:7} {h / max(1, t):.1%}  ({t} fields)")
    if missing_predictions:
        print(f"({missing_predictions} gold files have no prediction yet)")
    if misses:
        print("\nmisses:")
        for slug, f, gv, pv in misses[:40]:
            print(f"  {slug} {f}: gold={gv!r} pred={pv!r}")
    out = ROOT / "results" / f"extraction-{date.today().isoformat()}.json"
    out.write_text(json.dumps({"date": date.today().isoformat(), "notifications": len(gold_files) - missing_predictions,
                               "overall": overall, "per_field": report,
                               "by_source": {k: round(h / max(1, t), 3) for k, (h, t) in by_source.items()}, "misses": len(misses)}, indent=2))
    print(f"\nwrote {out.relative_to(ROOT.parent)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
