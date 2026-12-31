# Modernization analysis

Working notes from a read-only review of this repository, made on 2026-12-29 and 2026-12-30 with the code-modernization plugin for Claude Code. Nothing here is loaded by the plugin, the backend or the browser extension.

| File | What it is |
|---|---|
| `agent-for-research/INTENT.md` | The goal of the review: understand the system first |
| `agent-for-research/PREFLIGHT.md` | Whether this machine can build and test the code, and what was missing |
| `agent-for-research/ASSESSMENT.md` | Size, structure, technical debt, documentation gaps and a recommended direction |
| `agent-for-research/ARCHITECTURE.mmd` | The twelve functional domains and how they depend on each other |
| `agent-for-research/TOPOLOGY.html` | Interactive map of 174 modules and 17 data stores; open it in a browser |
| `agent-for-research/call-graph.mmd`, `data-lineage.mmd`, `critical-path.mmd` | Small diagrams exported from the map |
| `agent-for-research/extract_topology.py`, `topology_flows.py`, `describe_topology.py` | Scripts that rebuild the map from the source |
| `agent-for-research/verify/` | Two scripts that start the backend and the legacy developer UI on loopback and check the pairing proof and the UI sign-in gate |

The security review and its patch are not published here; its fixes were merged in pull request 6.

Before building a source package with `scripts/package_macos_source.py` from a checkout that contains this folder, move the folder out: that script packs every file it finds.
