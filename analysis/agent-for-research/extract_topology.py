#!/usr/bin/env python3
"""Extract the dependency and data topology of agent-for-research.

Run from the workspace root:  python3 analysis/agent-for-research/extract_topology.py
Reads legacy/agent-for-research (read-only) and writes analysis/agent-for-research/topology.json.

What it extracts, and how:
  * Python import edges with the `ast` module (module-level and function-level imports).
  * Plugin edges: the Zotero plugin has no bundler; bootstrap.js loads every file into one
    shared scope, so a file "calls" another when it uses a top-level name that file declares.
  * Browser-extension and script edges from import / require / importScripts.
  * Cross-process edges (kind "dispatch"): loopback HTTP (/v1/...), native messaging,
    MCP stdio, and the subprocess that the plugin and the external agent CLIs start.
  * Data edges: SQL statements are matched to the table they name; each table is assigned
    to a database through the module that creates it (TABLE_OWNER_DB below, checked by hand
    against the code on 2026-12-30). JSON state files are matched by file name.
  * Entry points from pyproject [project.scripts], `__main__` blocks, the plugin bootstrap,
    the extension manifest and the build scripts.

Not in the map: tests/ and the UI/browser check harness under scripts/ (they exercise the
product; they are not part of it), generated i18n tables are kept as plain leaves.
"""
import ast
import json
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path("legacy/agent-for-research")
OUT = Path("analysis/agent-for-research/topology.json")
PKG_ROOT = "backend/src"
PACKAGES = ("zotero_research", "thesis_research", "thesis_rag", "rag_chunking", "research_core")

DOMAINS = [
    ("plugin", "Zotero plugin UI"),
    ("service", "Local service and profile runtime"),
    ("catalogue", "Source catalogue and staged indexing"),
    ("parsing", "PDF parsing and chunking"),
    ("corpus", "Vector and metadata corpus"),
    ("agent", "Research agent core"),
    ("online", "Online search and browser bridge"),
    ("clients", "External agent clients"),
    ("tools", "Tool contract, MCP and CLI"),
    ("ocr", "OCR enhancement (optional)"),
    ("legacy", "Standalone legacy engine"),
    ("build", "Build and release"),
]

# zotero_research file-name prefixes/names -> domain (first match wins).
ZR_RULES = [
    ("clients", r"^(client_|codex_|agent_client|deepseek|antigravity|claude_)"),
    ("online", r"^(browser_|mac_browser_host|online_|public_browser)"),
    ("tools", r"^(tool_|mcp_|cli$|research_tools|skills?$|custom_skills)"),
    ("ocr", r"^(enhancement|mineru|ocr_|pdf_models|screenshot)"),
    ("catalogue", r"^(sources|stages|indexing|scopes|pdf_|document_processing|bibliography|channels|"
                  r"pdfium_lock|history_archive|sync|attachments?|library|citation)"),
]
TR_RULES = [
    ("online", r"^(tinyfish|online_|web_search|web_|search_provider|publisher)"),
    ("legacy", r"^(serve|ui|debug_ui|desktop_launcher|workspace|cli|config)$"),
]

# Module that creates a table -> the database file its connection opens.
TABLE_OWNER_DB = {
    "thesis_rag/metadata.py": "metadata.sqlite3",
    "thesis_research/retrieval.py": "literature_search_v2.sqlite3",
    "zotero_research/client_workspace.py": "client-sessions.sqlite3",
    "zotero_research/client_history.py": "research.sqlite3",   # uses store.connect()
    "zotero_research/sources.py": "sources.sqlite3",
    "zotero_research/stages.py": "sources.sqlite3",            # registry connection
    "zotero_research/enhancement.py": "sources.sqlite3",
    "zotero_research/bibliography.py": "sources.sqlite3",      # registry.connect()
}
PACKAGE_DEFAULT_DB = {"thesis_research": "research.sqlite3"}   # modules share ResearchStore.connect()
SKIP_TABLE_MODULES = {"zotero_research/channels.py"}             # in-memory database only

# Non-SQL stores: logical name -> (regex on source text, files that only read are detected by verbs)
FILE_STORES = {
    "endpoint.json": r"endpoint\.json",
    "pairing.json": r"pairing\.json",
    "settings.json": r"[\"']settings\.json[\"']",
    "clients.json": r"clients\.json",
    "browser-preferences.json": r"browser-preferences\.json",
    "chunk files (chunks/tables/images .jsonl)": r"(chunks|tables|images)\.jsonl",
    "langgraph.sqlite3": r"langgraph\.sqlite3|checkpoint_path",
    "chroma vector index": r"chromadb\.|PersistentClient",
    "scoped full-text indexes": r"lexical_path",
    "Zotero prefs extensions.zra.*": r"Zotero\.Prefs\.|extensions\.zra",
    "Zotero library database": r"Zotero\.(Items|Libraries|Collections|Attachments|DB)\b",
    "OS keychain": r"\bkeyring\b|secretstorage|SecItem|CredRead|security find-generic-password",
}
WRITE_HINT = re.compile(r"atomic_json|write_text|write_bytes|json\.dump\(|\.unlink\(|writeJSON|writeUTF8|"
                        r"Prefs\.set|\.add\(|\.upsert\(|\.delete\(|set_password|delete_password|\.put\(")

HARNESS = re.compile(r"(_checks?\.(c?js|py)$|_ui_checks\.js$|smoke|bench|fixture|acceptance|crash_recovery|"
                     r"regression|run_native_ui|run_js_tests|check_|/quality/)")


def tracked(*globs):
    out = subprocess.run(["git", "-C", str(ROOT), "ls-files", *globs], capture_output=True, text=True, check=True)
    return [p for p in out.stdout.splitlines() if p]


def loc(path):
    try:
        return sum(1 for line in (ROOT / path).read_text("utf-8", "replace").splitlines() if line.strip())
    except OSError:
        return 0


def domain_for(path):
    p = Path(path)
    if path.startswith("plugin/"):
        return "plugin"
    if path.startswith("browser-extension/"):
        return "online"
    if path.startswith("ui/"):
        return "legacy"
    if path.startswith("scripts/"):
        return "build"
    pkg, stem = p.parts[2], p.stem
    if pkg == "rag_chunking":
        return "parsing"
    if pkg in ("thesis_rag", "research_core"):
        return "corpus"
    rules = ZR_RULES if pkg == "zotero_research" else TR_RULES
    for dom, rx in rules:
        if re.search(rx, stem):
            return dom
    return "service" if pkg == "zotero_research" else "agent"


def py_module_name(path):
    rel = Path(path).relative_to(PKG_ROOT).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def main():
    py_files = [p for p in tracked(f"{PKG_ROOT}/*.py") if Path(p).parts[2] in PACKAGES]
    js_plugin = [p for p in tracked("plugin/*.js")]
    js_ext = [p for p in tracked("browser-extension/*.js")]
    ui_files = [p for p in tracked("ui/*.js", "ui/*.py")]
    scripts = [p for p in tracked("scripts/*.py", "scripts/*.js", "scripts/*.cjs", "scripts/*.mjs",
                                  "scripts/**/*.py", "scripts/**/*.mjs") if not HARNESS.search(p)]
    scripts = sorted(set(scripts))
    harness_count = len(set(tracked("scripts/*", "scripts/**/*"))) - len(scripts)

    leaves = {}          # id -> node
    by_domain = defaultdict(list)

    def add_leaf(path, language):
        node = {"id": path, "name": Path(path).name if not path.startswith(PKG_ROOT)
                else "/".join(Path(path).parts[2:]), "kind": "module",
                "language": language, "loc": loc(path), "file": path}
        leaves[path] = node
        by_domain[domain_for(path)].append(node)

    for p in py_files:
        add_leaf(p, "python")
    for p in js_plugin + js_ext + [u for u in ui_files if u.endswith(".js")]:
        add_leaf(p, "javascript")
    for p in scripts + [u for u in ui_files if u.endswith(".py")]:
        add_leaf(p, "python" if p.endswith(".py") else "javascript")

    edges = set()
    unresolved = defaultdict(list)

    # ---- Python imports -------------------------------------------------
    mod_to_path = {py_module_name(p): p for p in py_files}
    sources = {}
    for p in py_files + [s for s in scripts if s.endswith(".py")]:
        text = (ROOT / p).read_text("utf-8", "replace")
        sources[p] = text
        try:
            tree = ast.parse(text)
        except SyntaxError:
            unresolved["python files that did not parse"].append(p)
            continue
        this_mod = py_module_name(p) if p in py_files else None
        is_pkg = p.endswith("__init__.py")
        for node in ast.walk(tree):
            targets = []
            if isinstance(node, ast.Import):
                targets = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level and this_mod:
                    parts = this_mod.split(".")
                    if not is_pkg:
                        parts = parts[:-1]
                    parts = parts[: len(parts) - (node.level - 1)]
                    base = ".".join(parts + ([node.module] if node.module else []))
                targets = [base] + [f"{base}.{a.name}" for a in node.names]
            for t in targets:
                if t.split(".")[0] not in PACKAGES:
                    continue
                hit = mod_to_path.get(t)
                if hit is None and "." in t:
                    hit = mod_to_path.get(t.rsplit(".", 1)[0])
                if hit and hit != p:
                    edges.add((p, hit, "call"))
            # dynamic import call sites
            if isinstance(node, ast.Call):
                fn = node.func
                name = getattr(fn, "attr", getattr(fn, "id", ""))
                if name in ("import_module", "__import__"):
                    arg = node.args[0] if node.args else None
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        hit = mod_to_path.get(arg.value)
                        if hit:
                            edges.add((p, hit, "dispatch"))
                    else:
                        unresolved["dynamic imports with a computed module name"].append(f"{p}:{node.lineno}")

    # ---- Plugin: shared-scope globals -----------------------------------
    js_text = {p: (ROOT / p).read_text("utf-8", "replace") for p in js_plugin + js_ext + ui_files + scripts
               if p.endswith((".js", ".cjs", ".mjs"))}
    decl = {}
    for p in js_plugin:
        names = set(re.findall(r"^(?:var|let|const|function\*?|class|async function)\s+([A-Za-z_$][\w$]*)",
                               js_text[p], re.M))
        names |= set(re.findall(r"^(?:this|globalThis)\.([A-Za-z_$][\w$]*)\s*=", js_text[p], re.M))
        decl[p] = {n for n in names if len(n) > 3}
    owner = {}
    for p, names in decl.items():
        for n in names:
            owner.setdefault(n, set()).add(p)
    for p in js_plugin:
        body = js_text[p]
        for n, owners in owner.items():
            if len(owners) != 1:
                continue
            (o,) = owners
            if o != p and re.search(r"(?<![\w$.])" + re.escape(n) + r"\b", body):
                edges.add((p, o, "call"))
    boot = "plugin/bootstrap.js"
    if boot in js_text:
        for name in re.findall(r"loadSubScript\(\s*rootURI\s*\+\s*'([^']+)'", js_text[boot]):
            if f"plugin/{name}" in leaves:
                edges.add((boot, f"plugin/{name}", "dispatch"))

    # ---- import / require / importScripts for extension, ui, scripts -----
    for p, body in js_text.items():
        if p in js_plugin:
            continue
        for spec in re.findall(r"(?:import\s[^'\"]*?from\s*|import\s*\(\s*|require\(\s*|importScripts\(\s*)['\"]([^'\"]+)['\"]", body):
            if not spec.startswith("."):
                continue
            base = (Path(p).parent / spec).as_posix()
            base = str(Path(base))
            for cand in (base, base + ".js", base + ".cjs", base + ".mjs"):
                cand = Path(cand).as_posix()
                import os
                cand = os.path.normpath(cand)
                if cand in leaves:
                    edges.add((p, cand, "call"))
                    break
        for m in re.findall(r"['\"]((?:plugin|browser-extension|backend/src)/[\w./-]+\.(?:js|py))['\"]", body):
            if m in leaves and m != p:
                edges.add((p, m, "read"))
    for p in [s for s in scripts if s.endswith(".py")]:
        for m in re.findall(r"['\"]((?:plugin|browser-extension|backend|scripts)/[\w./-]+\.(?:js|py|cjs))['\"]", sources[p]):
            if m in leaves and m != p:
                edges.add((p, m, "dispatch"))

    # ---- Cross-process dispatch -----------------------------------------
    api = f"{PKG_ROOT}/zotero_research/api.py"
    all_text = {**sources, **js_text}
    for p, body in all_text.items():
        if p == api or p not in leaves:
            continue
        if re.search(r"/v1/", body) and re.search(r"fetch\(|urlopen|httpx|requests\.|Request\(|http\.client", body):
            edges.add((p, api, "dispatch"))
    legacy_ws = f"{PKG_ROOT}/thesis_research/workspace.py"
    for p, body in js_text.items():
        if p.startswith("ui/") and "/workspace" in body and legacy_ws in leaves:
            edges.add((p, legacy_ws, "dispatch"))
    host = f"{PKG_ROOT}/zotero_research/browser_host.py"
    for p in js_ext:
        if re.search(r"connectNative|sendNativeMessage", js_text[p]) and host in leaves:
            edges.add((p, host, "dispatch"))
    launcher = f"{PKG_ROOT}/zotero_research/launcher.py"
    for p in js_plugin:
        if "Subprocess" in js_text[p] and re.search(r"launcher|runtime", js_text[p]) and launcher in leaves \
                and p.endswith(("runtime-installer.js", "controller.js")):
            edges.add((p, launcher, "dispatch"))
    mcp = f"{PKG_ROOT}/zotero_research/mcp_server.py"
    for p in py_files:
        if p != mcp and Path(p).name.startswith("client_") and re.search(r"mcp_server|\bmcp\b.*serve|\"mcp\"", sources[p]):
            edges.add((p, mcp, "dispatch"))

    # ---- Data stores -----------------------------------------------------
    stores = {}

    def ds(name):
        sid = "ds:" + name
        stores.setdefault(sid, {"id": sid, "name": name, "kind": "datastore"})
        return sid

    table_db = {}
    create_rx = re.compile(r"CREATE\s+(?:VIRTUAL\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[\"\[]?([A-Za-z_]\w*)", re.I)
    unassigned = []
    for p in py_files:
        rel = "/".join(Path(p).parts[2:])
        if rel in SKIP_TABLE_MODULES:
            continue
        tables = set(create_rx.findall(sources[p]))
        if not tables:
            continue
        db = TABLE_OWNER_DB.get(rel) or PACKAGE_DEFAULT_DB.get(Path(p).parts[2])
        if not db:
            unassigned.append(rel)
            continue
        for t in tables:
            table_db.setdefault(t.lower(), db)
    write_rx = re.compile(r"\b(?:INSERT\s+(?:OR\s+\w+\s+)?INTO|UPDATE|DELETE\s+FROM|REPLACE\s+INTO|"
                          r"CREATE\s+(?:VIRTUAL\s+)?TABLE(?:\s+IF\s+NOT\s+EXISTS)?|ALTER\s+TABLE|DROP\s+TABLE(?:\s+IF\s+EXISTS)?)"
                          r"\s+[\"\[]?([A-Za-z_]\w*)", re.I)
    read_rx = re.compile(r"\b(?:FROM|JOIN)\s+[\"\[]?([A-Za-z_]\w*)", re.I)
    table_writers = defaultdict(set)
    for p in py_files:
        rel = "/".join(Path(p).parts[2:])
        if rel in SKIP_TABLE_MODULES:
            continue
        body = sources[p]
        w = {t.lower() for t in write_rx.findall(body)} & table_db.keys()
        r = ({t.lower() for t in read_rx.findall(body)} & table_db.keys())
        for t in w:
            edges.add((p, ds(table_db[t]), "write"))
            table_writers[table_db[t]].add(p)
        for t in r:
            edges.add((p, ds(table_db[t]), "read"))
    for name, rx in FILE_STORES.items():
        crx = re.compile(rx)
        for p, body in all_text.items():
            if p not in leaves or p.startswith("scripts/"):
                continue
            hits = [m.start() for m in crx.finditer(body)]
            if not hits:
                continue
            sid = ds(name)
            wrote = any(WRITE_HINT.search(body[max(0, h - 200): h + 300]) for h in hits)
            edges.add((p, sid, "write" if wrote else "read"))

    # ---- Entry points ----------------------------------------------------
    entry = set()
    pyproject = (ROOT / "backend/pyproject.toml").read_text("utf-8")
    block = re.search(r"\[project\.scripts\](.*?)(?:\n\[|\Z)", pyproject, re.S)
    for target in re.findall(r'=\s*"([\w.]+):\w+"', block.group(1) if block else ""):
        if target in mod_to_path:
            entry.add(mod_to_path[target])
    for p in py_files:
        if re.search(r"^if __name__ == [\"']__main__[\"']", sources[p], re.M):
            entry.add(p)
    for p in (boot, "browser-extension/background.js", "browser-extension/popup.js",
              "browser-extension/adapter.js", launcher, host, mcp):
        if p in leaves:
            entry.add(p)
    entry |= {s for s in scripts}

    # ---- Dead-end candidates ---------------------------------------------
    inbound = defaultdict(int)
    for s, t, _ in edges:
        inbound[t] += 1
    dead = sorted(p for p in leaves if inbound[p] == 0 and p not in entry
                  and not p.endswith("__init__.py") and not p.startswith("scripts/"))

    # ---- Observations ----------------------------------------------------
    fan_in = sorted(((inbound[p], p) for p in leaves), reverse=True)[:5]
    out_deg = defaultdict(int)
    for s, _, _ in edges:
        out_deg[s] += 1
    fan_out = sorted(((out_deg[p], p) for p in leaves), reverse=True)[:5]
    dom_of = {n["id"]: d for d, nodes in by_domain.items() for n in nodes}
    cross = defaultdict(int)
    for s, t, k in edges:
        if s in dom_of and t in dom_of and dom_of[s] != dom_of[t]:
            cross[(dom_of[s], dom_of[t])] += 1
    back = [(a, b, n) for (a, b), n in cross.items() if (b, a) in cross and a < b]
    title = dict(DOMAINS)
    obs = [
        "Most-depended-on modules (inbound edges): " + "; ".join(f"{Path(p).name} ({n})" for n, p in fan_in) + ".",
        "Modules that reach the most others (outbound edges): " + "; ".join(f"{Path(p).name} ({n})" for n, p in fan_out) + ".",
        "Domain pairs that depend on each other in both directions: " + ("; ".join(
            f"{title[a]} <-> {title[b]} ({n} and {cross[(b, a)]} edges)" for a, b, n in sorted(back, key=lambda x: -x[2])[:6]) or "none") + ".",
        "Databases by number of writing modules: " + "; ".join(
            f"{db} ({len(ws)})" for db, ws in sorted(table_writers.items(), key=lambda x: -len(x[1]))) + ".",
        "The Zotero plugin files share one script scope (loaded by bootstrap.js), so their edges are inferred "
        "from use of each other's top-level names and may over- or under-count.",
        "Cross-process links (plugin to service over loopback HTTP, browser extension to native host, external "
        "agent CLIs back to the MCP server) are shown as dispatch edges to the receiving module, not to individual routes.",
    ]
    if unresolved:
        obs.append("Unresolved dynamic targets: " + "; ".join(
            f"{k}: {len(v)} (e.g. {', '.join(v[:3])})" for k, v in unresolved.items()) + ".")
    if unassigned:
        obs.append("Modules that create tables but could not be assigned to a database: " + ", ".join(unassigned) + ".")

    children = []
    for key, name in DOMAINS:
        nodes = sorted(by_domain.get(key, []), key=lambda n: -n["loc"])
        if nodes:
            children.append({"id": "dom:" + key, "name": name, "kind": "domain", "children": nodes})
    children.append({"id": "dom:data", "name": "Data stores", "kind": "domain",
                     "children": sorted(stores.values(), key=lambda n: n["name"])})
    # References the parsers cannot see, confirmed by reading the code on 2026-12-30:
    # screenshot.js spawns the macOS OCR helper by building its path from rootURI, and
    # build_i18n.py reads ui/runtime.js as the template for the three generated i18n.js files.
    for src, dst, kind in [("plugin/screenshot.js", "plugin/shot-ocr-macos.js", "dispatch"),
                           ("scripts/build_i18n.py", "ui/runtime.js", "read")]:
        if src in leaves and dst in leaves:
            edges.add((src, dst, kind))
            if dst in dead:
                dead.remove(dst)
    obs.append("Two Python modules have no production caller: thesis_research/explain.py "
               "(a single-shot concept explainer; old 'explain' task records are still displayed) and "
               "thesis_research/memory_processor.py (retired on purpose: a test asserts the legacy "
               "memory step must not run). They are candidates for removal, not for re-wiring.")
    valid = set(leaves) | set(stores)
    edge_list = [{"source": s, "target": t, "kind": k} for s, t, k in sorted(edges) if s in valid and t in valid]

    old = {}
    if OUT.exists():  # keep descriptions and flows added after extraction
        prev = json.loads(OUT.read_text())
        old["flows"] = prev.get("flows", [])

        def walk(n):
            if n.get("description"):
                old.setdefault("desc", {})[n["id"]] = n["description"]
            for c in n.get("children", []):
                walk(c)
        walk(prev["root"])
    for d in children:
        for n in d["children"]:
            if n["id"] in old.get("desc", {}):
                n["description"] = old["desc"][n["id"]]

    topo = {"system": "Agent for Research",
            "root": {"id": "sys", "name": "Agent for Research", "kind": "system", "children": children},
            "edges": edge_list, "entryPoints": sorted(entry & set(leaves)), "deadEnds": dead,
            "observations": obs, "flows": old.get("flows", [])}
    OUT.write_text(json.dumps(topo, indent=1, ensure_ascii=False))

    kinds = defaultdict(int)
    for e in edge_list:
        kinds[e["kind"]] += 1
    print(f"leaves: {len(leaves)} modules + {len(stores)} data stores; edges: {len(edge_list)} {dict(kinds)}")
    print(f"excluded: tests/ and {harness_count} harness files under scripts/")
    for d in children:
        print(f"  {d['name']:<40} {len(d['children']):>3} nodes  {sum(n.get('loc', 0) for n in d['children']):>6} loc")
    print("entry points:", len(topo["entryPoints"]))
    print("dead-end candidates:", len(dead), dead[:20])
    print("tables mapped:", len(table_db), "| unassigned creators:", unassigned)
    for o in obs:
        print(" -", o[:400])


if __name__ == "__main__":
    sys.exit(main())
