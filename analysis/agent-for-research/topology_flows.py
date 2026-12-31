#!/usr/bin/env python3
"""Add persona flows to topology.json and write the Mermaid exports.
Run after extract_topology.py:  python3 analysis/agent-for-research/topology_flows.py"""
import json
from collections import defaultdict
from pathlib import Path

D = Path("analysis/agent-for-research")
Z, T = "backend/src/zotero_research/", "backend/src/thesis_research/"
FLOWS = [
    {"name": "Ask a question about papers in the library", "persona": "Researcher working in Zotero",
     "description": "A researcher selects papers, asks a question in the Zotero side pane and gets an answer with citations to passages in those papers.",
     "steps": [
        {"label": "Open the chat pane and pick the papers to ask about", "nodes": ["plugin/bootstrap.js", "plugin/controller.js", "plugin/paper-picker.js", "plugin/chat-view.js"]},
        {"label": "The plugin finds the local service and sends the question", "nodes": ["plugin/controller.js", "ds:endpoint.json", "ds:pairing.json", Z + "api.py"]},
        {"label": "The service starts a research task for this Zotero profile", "nodes": [Z + "api.py", Z + "runtime.py", T + "service.py", "ds:research.sqlite3"]},
        {"label": "The agent searches the indexed papers and reranks passages", "nodes": [T + "agent.py", T + "library.py", T + "retrieval.py", T + "rerank.py", "ds:chroma vector index", "ds:metadata.sqlite3"]},
        {"label": "Evidence is recorded and the answer is written with citations", "nodes": [T + "records.py", T + "paper_evidence.py", T + "delivery.py", T + "citation_presentation.py"]},
        {"label": "The answer streams back into the chat pane", "nodes": [T + "streaming.py", Z + "api.py", "plugin/chat-view.js", "plugin/chat-presentation.js"]}]},
    {"name": "A newly added PDF becomes searchable", "persona": "Researcher adding papers to Zotero",
     "description": "A researcher adds a PDF to Zotero and, without doing anything else, can soon ask questions about its content.",
     "steps": [
        {"label": "The plugin reports the library's attachments to the service", "nodes": ["plugin/controller.js", "ds:Zotero library database", Z + "api.py"]},
        {"label": "The catalogue records the new file and queues it", "nodes": [Z + "sources.py", Z + "stages.py", "ds:sources.sqlite3"]},
        {"label": "Pages are read and, where needed, sent for OCR", "nodes": [Z + "pdf_pages.py", Z + "document_processing.py", Z + "enhancement.py", Z + "mineru.py"]},
        {"label": "Text is parsed and cut into passages", "nodes": [Z + "pdf_job.py", "backend/src/rag_chunking/pipeline.py", "backend/src/rag_chunking/docling_parser.py", "backend/src/rag_chunking/chunker.py", "ds:chunk files (chunks/tables/images .jsonl)"]},
        {"label": "Passages are embedded and stored for search", "nodes": [Z + "indexing.py", "backend/src/thesis_rag/service.py", "backend/src/thesis_rag/embedding.py", "ds:chroma vector index", "ds:metadata.sqlite3"]},
        {"label": "Progress appears in the plugin's processing view", "nodes": [Z + "api.py", "plugin/controller.js", "plugin/settings-ui.js"]}]},
    {"name": "Answer with Claude Code or another agent tool", "persona": "Researcher who prefers their own AI coding agent",
     "description": "A researcher picks Claude Code, Codex or a similar tool as the engine, and that tool answers using read-only access to the library.",
     "steps": [
        {"label": "Choose the agent tool and its permission mode in settings", "nodes": ["plugin/client-settings.js", Z + "api.py", Z + "client_settings.py", "ds:clients.json"]},
        {"label": "The service prepares a workspace and starts the tool", "nodes": [Z + "client_workspace.py", Z + "client_adapters.py", Z + "client_process.py", "ds:client-sessions.sqlite3"]},
        {"label": "The tool calls back for library searches and page reads", "nodes": [Z + "mcp_server.py", Z + "tool_client.py", Z + "api.py", Z + "research_tools.py", Z + "tool_contracts.py"]},
        {"label": "Actions the tool wants to take are approved or shown to the user", "nodes": [Z + "client_permissions.py", Z + "client_actions.py", Z + "client_interaction.py", "plugin/chat-view.js"]},
        {"label": "The tool's answer and evidence are saved and shown", "nodes": [Z + "client_results.py", Z + "client_history.py", "ds:research.sqlite3", "plugin/chat-view.js"]}]},
    {"name": "Find and read a paper that is not in the library", "persona": "Researcher looking for new literature",
     "description": "A researcher asks about work they do not have yet; the system searches online and reads publisher pages through the researcher's own browser.",
     "steps": [
        {"label": "The agent decides an online search is needed", "nodes": [T + "agent.py", Z + "online_routing.py"]},
        {"label": "A web search finds candidate papers", "nodes": [T + "tinyfish.py", T + "online_locator.py"]},
        {"label": "The request is passed to the browser extension", "nodes": [Z + "browser_bridge.py", Z + "browser_host.py", "browser-extension/background.js"]},
        {"label": "The extension opens the publisher page and extracts the text", "nodes": ["browser-extension/background.js", "browser-extension/adapter.js", Z + "browser_reader.py", Z + "browser_pdf.py"]},
        {"label": "What was read is recorded as an online source and cited", "nodes": [T + "online_history.py", "ds:research.sqlite3", T + "delivery.py"]}]},
]

t = json.loads((D / "topology.json").read_text())
dom_of, name_of, kind_of = {}, {}, {}
for d in t["root"]["children"]:
    name_of[d["id"]] = d["name"]
    for n in d["children"]:
        dom_of[n["id"]], kind_of[n["id"]] = d["id"], n["kind"]
missing = sorted({n for f in FLOWS for s in f["steps"] for n in s["nodes"] if n not in dom_of})
assert not missing, missing
t["flows"] = FLOWS
(D / "topology.json").write_text(json.dumps(t, indent=1, ensure_ascii=False))

def nid(x):
    return "".join(c if c.isalnum() else "_" for c in x)

# call-graph.mmd: domain level
agg = defaultdict(int)
for e in t["edges"]:
    a, b = dom_of[e["source"]], dom_of[e["target"]]
    if a != b and b != "dom:data" and e["kind"] in ("call", "dispatch"):
        agg[(a, b, "dispatch" if e["kind"] == "dispatch" else "call")] += 1
entry_doms = {dom_of[p] for p in t["entryPoints"]}
lines = ["graph TD"]
for d, n in name_of.items():
    if d != "dom:data":
        lines.append(f'  {nid(d)}["{n}"]' + (":::entry" if d in entry_doms else ""))
for (a, b, k), n in sorted(agg.items(), key=lambda x: -x[1])[:40]:
    lines.append(f"  {nid(a)} {'-.->' if k == 'dispatch' else '-->'}|{n}| {nid(b)}")
lines += ["  classDef entry stroke-width:3px", "  %% solid = imports, dotted = cross-process dispatch; number = module-level edges; thick border = holds an entry point"]
(D / "call-graph.mmd").write_text("\n".join(lines) + "\n")

# data-lineage.mmd: domains to stores
dl = defaultdict(set)
for e in t["edges"]:
    if dom_of[e["target"]] == "dom:data":
        dl[(dom_of[e["source"]], e["target"])].add(e["kind"])
lines = ["graph LR"]
used = sorted({s for (_, s) in dl})
for d in sorted({d for (d, _) in dl}):
    lines.append(f'  {nid(d)}["{name_of[d]}"]')
for s in used:
    lines.append(f'  {nid(s)}[("{s[3:]}")]')
pairs = sorted(dl.items(), key=lambda x: (x[0][1], x[0][0]))
for (d, s), kinds in pairs[:45]:
    lines.append(f"  {nid(d)} {'==>|write|' if 'write' in kinds else '-->|read|'} {nid(s)}")
lines.append("  %% thick arrow = at least one module in the domain writes; thin = read only")
(D / "data-lineage.mmd").write_text("\n".join(lines) + "\n")

# critical-path.mmd: primary flow
f = FLOWS[0]
lines = ["flowchart TD", f'  %% {f["name"]} ({f["persona"]}). No telemetry was available, so no timings are shown.']
for i, s in enumerate(f["steps"]):
    mods = ", ".join(Path(n).name if not n.startswith("ds:") else n[3:] for n in s["nodes"])
    lines.append(f'  S{i}["{i + 1}. {s["label"]}<br/><small>{mods}</small>"]')
    if i:
        lines.append(f"  S{i - 1} --> S{i}")
(D / "critical-path.mmd").write_text("\n".join(lines) + "\n")
print("flows:", len(FLOWS), "| call-graph edges:", min(len(agg), 40), "| lineage edges:", min(len(pairs), 45), "of", len(pairs))
