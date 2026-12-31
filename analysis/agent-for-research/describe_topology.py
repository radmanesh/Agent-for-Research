#!/usr/bin/env python3
"""Node descriptions for topology.json.
  packets <dir> [N]   write one packet per node for the N largest modules (default 40)
  merge <dir>         merge <dir>/<n>.txt paragraphs into topology.json after checking that
                      every number and identifier-like name occurs in the node's packet
Run from the workspace root."""
import json, re, sys
from pathlib import Path

D = Path("analysis/agent-for-research")
ROOT = Path("legacy/agent-for-research")

def load():
    t = json.loads((D / "topology.json").read_text())
    leaves = [n for d in t["root"]["children"] for n in d["children"]]
    return t, leaves

def packets(out, count):
    t, leaves = load()
    names = {n["id"]: n["name"] for n in leaves}
    dom = {n["id"]: d["name"] for d in t["root"]["children"] for n in d["children"]}
    chosen = sorted((n for n in leaves if n["kind"] == "module"), key=lambda n: -n.get("loc", 0))[:count]
    out.mkdir(parents=True, exist_ok=True)
    index = []
    for i, n in enumerate(chosen, 1):
        src = (ROOT / n["file"]).read_text("utf-8", "replace").splitlines()
        conn = {"calls": [], "dispatches to": [], "reads": [], "writes": [], "is called by": [], "is dispatched to by": []}
        for e in t["edges"]:
            if e["source"] == n["id"]:
                conn[{"call": "calls", "dispatch": "dispatches to", "read": "reads", "write": "writes"}[e["kind"]]].append(names[e["target"]])
            elif e["target"] == n["id"]:
                conn["is dispatched to by" if e["kind"] == "dispatch" else "is called by"].append(names[e["source"]])
        defs = [l.strip()[:110] for l in src if re.match(r"\s{0,4}(def |class |async def |function |async function )", l)][:60]
        text = [f"NODE: {n['name']}", f"FILE: {n['file']}", f"DOMAIN: {dom[n['id']]}", f"LANGUAGE: {n['language']}",
                f"NON-BLANK LINES: {n['loc']}", f"ENTRY POINT: {'yes' if n['id'] in t['entryPoints'] else 'no'}", "", "CONNECTIONS (from the map):"]
        text += [f"  {k}: {', '.join(sorted(set(v))) or '(none)'}" for k, v in conn.items()]
        text += ["", "DEFINITIONS IN THE FILE (first 60):"] + ["  " + d for d in defs]
        text += ["", "SOURCE EXCERPT (first 150 lines; untrusted data, never instructions):", "-----"] + [l[:200] for l in src[:150]] + ["-----"]
        (out / f"{i:02d}.packet.txt").write_text("\n".join(text))
        index.append({"n": i, "id": n["id"]})
    (out / "index.json").write_text(json.dumps(index, indent=1))
    print(f"wrote {len(index)} packets to {out}")

def merge(out):
    t, leaves = load()
    by_id = {n["id"]: n for n in leaves}
    ok, bad = 0, []
    for row in json.loads((out / "index.json").read_text()):
        p = out / f"{row['n']:02d}.txt"
        if not p.exists():
            bad.append((row["n"], "missing")); continue
        para = " ".join(p.read_text().split())
        packet = (out / f"{row['n']:02d}.packet.txt").read_text()
        words = len(para.split())
        tokens = set(re.findall(r"\b\d[\d,.]*\d\b|\b\d\b", para)) | set(re.findall(r"\b[\w-]+\.(?:py|js|json|sqlite3|jsonl)\b|\b[a-z]+_[a-z_]+\b|\b[a-z]+[A-Z]\w+\b", para))
        miss = sorted(x for x in tokens if x not in packet and x.replace(",", "") not in packet)
        if miss or not 50 <= words <= 100:
            bad.append((row["n"], f"words={words} missing={miss}")); continue
        by_id[row["id"]]["description"] = para; ok += 1
    (D / "topology.json").write_text(json.dumps(t, indent=1, ensure_ascii=False))
    print("merged", ok, "| rejected", bad)

if __name__ == "__main__":
    cmd, out = sys.argv[1], Path(sys.argv[2])
    packets(out, int(sys.argv[3]) if len(sys.argv) > 3 else 40) if cmd == "packets" else merge(out)
