"""Routing evaluation: the old keyword router against the hybrid (rules + retrieval), offline, no model.

    python scripts/eval_routing.py                   # held-out set, both routers, prints the table
    python scripts/eval_routing.py --set dev         # the dev set (the one the retriever is tuned on)
    python scripts/eval_routing.py --json out.json   # also write per-prompt results

What is measured, per router, over tests/data/routing_<set>.json:
  recall        share of required tools that are among the offered tools (needed = all, needed_any = at least one)
  hit rate      share of non-chat prompts where every requirement is met
  precision     offered tools that are acceptable (`relevant`, which includes the required ones) / offered tools,
                not counting jarvis_status, which is always offered
  group P/R     not reported: the tool-level numbers are what the model sees
  chat clean    share of chat prompts that were NOT forced into tools (router said "no keyword matched")
  avg offered   mean number of tools offered per prompt
"Old" = runtime.select_groups_info + runtime.pick_tools (today's flag-off path). "Hybrid" = tool_index.select.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jarvis_core import runtime, tool_index  # noqa: E402

MODE = "assistant"


def offered_old(prompt, tools):
    groups, matched = runtime.select_groups_info(prompt, MODE)
    return [t.name for t in runtime.pick_tools(tools, groups)], matched


def offered_hybrid(prompt, tools):
    sel = tool_index.select(prompt, tools, MODE, settings={})
    return [t.name for t in sel.tools], sel.matched


def score(cases, route, tools):
    rows, need_total, need_found, hits, hit_n = [], 0, 0, 0, 0
    prec_num = prec_den = 0
    chat_n = chat_clean = 0
    sizes = []
    for case in cases:
        offered, matched = route(case["prompt"], tools)
        shown = [n for n in offered if n != "jarvis_status"]
        sizes.append(len(offered))
        if case["chat"]:
            chat_n += 1
            chat_clean += (not matched)
            rows.append({"id": case["id"], "prompt": case["prompt"], "chat": True, "matched": matched, "ok": not matched})
            continue
        needed = case["needed"]
        any_ = case["needed_any"]
        got = sum(n in offered for n in needed)
        need_total += len(needed) + (1 if any_ else 0)
        any_ok = (not any_) or any(n in offered for n in any_)
        need_found += got + (1 if any_ and any_ok else 0)
        ok = got == len(needed) and any_ok
        hit_n += 1
        hits += ok
        relevant = set(case["relevant"])
        prec_num += sum(n in relevant for n in shown)
        prec_den += len(shown)
        rows.append({"id": case["id"], "lang": case["lang"], "prompt": case["prompt"], "ok": ok,
                     "missing": [n for n in needed if n not in offered] + ([] if any_ok else ["any of " + "/".join(any_)]),
                     "offered": len(offered)})
    return {"recall": need_found / need_total if need_total else 0, "hit_rate": hits / hit_n if hit_n else 0,
            "precision": prec_num / prec_den if prec_den else 0, "chat_clean": chat_clean / chat_n if chat_n else 0,
            "avg_offered": sum(sizes) / len(sizes), "prompts": len(cases), "chat": chat_n, "rows": rows}


def by_lang(cases, route, tools):
    out = {}
    for lang in sorted({c["lang"] for c in cases}):
        sub = [c for c in cases if c["lang"] == lang]
        result = score(sub, route, tools)
        out[lang] = (len(sub), result["hit_rate"] if lang != "chat" else result["chat_clean"])
    return out


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--set", choices=("heldout", "dev"), default="heldout")
    parser.add_argument("--json", default="")
    parser.add_argument("--verbose", action="store_true", help="list the prompts each router missed")
    args = parser.parse_args(argv)
    cases = json.loads((ROOT / "tests" / "data" / f"routing_{args.set}.json").read_text(encoding="utf-8"))["cases"]
    tools = runtime.all_tools(None)
    results = {name: score(cases, route, tools) for name, route in (("old", offered_old), ("hybrid", offered_hybrid))}
    print(f"routing set: {args.set}, {len(cases)} prompts ({results['old']['chat']} chat), mode {MODE}")
    print(f"{'':10}{'recall':>9}{'hit rate':>10}{'precision':>11}{'chat clean':>12}{'avg offered':>13}")
    for name, r in results.items():
        print(f"{name:10}{r['recall']:9.3f}{r['hit_rate']:10.3f}{r['precision']:11.3f}{r['chat_clean']:12.3f}{r['avg_offered']:13.1f}")
    print("\nhit rate by language (chat: share kept out of tools)")
    for name, route in (("old", offered_old), ("hybrid", offered_hybrid)):
        print(f"  {name:7}" + "  ".join(f"{lang} {rate:.2f} (n={n})" for lang, (n, rate) in by_lang(cases, route, tools).items()))
    if args.verbose:
        for name, r in results.items():
            print(f"\n{name} misses:")
            for row in r["rows"]:
                if not row["ok"]:
                    print("  ", row["id"], row["prompt"], row.get("missing", "forced into tools"))
    if args.json:
        Path(args.json).write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
