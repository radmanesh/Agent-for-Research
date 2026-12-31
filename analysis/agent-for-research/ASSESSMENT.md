# Assessment: agent-for-research

Date: 2026-12-30 · Source: `legacy/agent-for-research` → the repository root, branch `main` at `c8ec838` · Goal on record: **understand it first** ([INTENT.md](INTENT.md))

All findings come from static reading. Nothing in the source was changed. Paths are relative to the repository root.

## Executive Summary

Agent for Research is a Zotero add-on that answers research questions over a user's own library: a JavaScript plugin and browser extension talk to a local Python service that indexes PDFs, retrieves evidence and drives language models or external agent CLIs. It is about 110,000 lines of source (72,000 Python, 39,000 JavaScript), of which roughly a third is tests. The code is young, on current runtimes, well tested (1,870 of 1,895 Python tests and all 32 JavaScript check scripts passed in preflight) and carries no critical or high security findings; the risk is concentrated in a few very large files, ad hoc database schema handling, and an unauthenticated leftover developer UI. The headline recommendation is **Refactor in place**: no version move, rewrite or rebuild is justified.

## System Inventory

Tool used: `git ls-files` with a line and decision-keyword counter, because `scc`, `cloc` and `lizard` are not installed. Counts are non-blank, non-comment lines of tracked files, excluding `docs/licenses*`. Complexity is a count of decision keywords, so it is an estimate.

| Language | Files | Lines |
|---|---|---|
| Python | 307 | 71,564 |
| JavaScript (`.js`, `.cjs`, `.mjs`) | 84 | 38,850 |
| JSON | 19 | 13,417 |
| CSS | 3 | 3,770 |
| Markdown | 67 | 2,064 |
| C# (Windows launcher) | 2 | 69 |

| Area | Files | Lines |
|---|---|---|
| `tests/` (pytest) | 134 | 30,108 |
| `scripts/` (build, release, JS checks) | 100 | 25,026 |
| `backend/src/thesis_research` | 58 | 20,179 |
| `backend/src/zotero_research` | 59 | 14,984 |
| `plugin/` | 12 | 12,552 |
| `browser-extension/` | 4 | 4,166 |
| `backend/src/rag_chunking` | 13 | 1,795 |
| `backend/src/thesis_rag` | 7 | 1,285 |

Test code (pytest plus JavaScript check scripts) is about 37,500 lines in 166 files, roughly one line of test for every two of product code.

**Most complex files** (decision keywords, lines):

| File | Decisions | Lines |
|---|---|---|
| `plugin/controller.js` | 1,290 | 5,031 |
| `plugin/chat-view.js` | 839 | 3,159 |
| `backend/src/thesis_research/tinyfish.py` | 664 | 1,776 |
| `browser-extension/adapter.js` | 535 | 1,311 |
| `browser-extension/background.js` | 513 | 1,343 |
| `backend/src/thesis_research/agent.py` | 447 | 2,157 |
| `backend/src/thesis_research/records.py` | 423 | 1,167 |
| `backend/src/thesis_research/conversation_context.py` | 345 | 1,079 |
| `backend/src/zotero_research/settings.py` | 339 | 1,123 |

The three `i18n.js` files (about 1,400 lines each) are generated from `ui/strings.json` and are not hand-written complexity.

### Technology fingerprint

| Aspect | Evidence |
|---|---|
| Backend language | Python `>=3.12,<3.13` (`backend/pyproject.toml`) |
| Backend frameworks | FastAPI 0.162.0, uvicorn 0.54.0, LangGraph 1.2.18, LangChain 1.4.7, LlamaIndex core 0.14.25, Chroma 1.5.9, MCP SDK 2.3.0 (all exact pins) |
| Optional extras | `ocr` (Docling + RapidOCR), `debug-ui` (Gradio), `test` |
| Front end | Zotero bootstrapped add-on (`plugin/manifest.json`, `plugin/bootstrap.js`), plain JavaScript with no bundler; Manifest V3 browser extension (`browser-extension/manifest.json`) |
| Build | setuptools; per-platform lock files in `backend/`; release scripts in `scripts/`; Node 24 for development checks only (`package.json`) |
| CI | `.github/workflows/quality.yml`, `ocr-release.yml`, `browser-search.yml` |
| Data stores | SQLite (71 tables plus 6 virtual tables, created in code across 20 modules), Chroma vector store, JSON files, OS keychain for API keys |
| Integration points | Loopback HTTP with a bearer token (plugin, CLI, MCP → service); native messaging (extension → host → service); subprocess stdio (service → Codex, Claude, Antigravity, DeepSeek CLIs); HTTPS to model, embedding, rerank, TinyFish and MinerU APIs; downloads from GitHub Releases, Hugging Face and npm |
| Tests | 134 pytest files, 32 JavaScript check scripts, architecture linting (`.importlinter`, `architecture-js.json`) |
| Versions | backend 0.3.74, plugin 0.3.57, extension 0.2.11 |

## Architecture at a Glance

Diagram: [ARCHITECTURE.mmd](ARCHITECTURE.mmd).

| # | Domain | Purpose | Key files | Depends on | Data it owns |
|---|---|---|---|---|---|
| D1 | Zotero plugin UI | Chat pane, settings, paper picker, screenshot OCR, runtime download and launch | `plugin/controller.js`, `chat-view.js`, `runtime-installer.js`, `settings-ui.js` | D2 over loopback HTTP; GitHub Releases | Zotero prefs `extensions.zra.*` |
| D2 | Local service and profile runtime | Single-instance FastAPI service on 127.0.0.1; authentication; one runtime per Zotero profile | `backend/src/zotero_research/launcher.py`, `api.py`, `runtime.py`, `settings.py` | D3–D8; OS keychain | `endpoint.json`, `pairing.json`, per-profile `settings.json` |
| D3 | Source catalogue and staged indexing | Reconciles Zotero attachments; resumable text, full-text and vector queues; per-task scopes | `zotero_research/sources.py`, `stages.py`, `indexing.py`, `scopes.py` | D4, D5, D6 | `sources.sqlite3`, page cache, scoped full-text indexes |
| D4 | PDF parsing and chunking | Docling/pdfium parsing, paragraph-first chunks | `backend/src/rag_chunking/*` | Docling (optional), pypdfium2, tiktoken | Chunk and table files |
| D5 | Vector and metadata corpus | Chroma plus SQLite metadata, embedding client, index recovery | `backend/src/thesis_rag/*`, `research_core/*` | D4, embedding API | `corpus/chroma/`, `corpus/metadata.sqlite3` |
| D6 | Research agent core | LangGraph agent, hybrid retrieval and rerank, evidence records, context compaction, citations | `backend/src/thesis_research/agent.py`, `service.py`, `store.py`, `records.py`, `retrieval.py` | D5, model providers; lazy imports back into D3 and D7 | `research.sqlite3`, `langgraph.sqlite3` |
| D7 | Online search and browser bridge | TinyFish search and fetch; routing through the user's own browser | `thesis_research/tinyfish.py`, `zotero_research/browser_*.py`, `browser-extension/*` | D2, D6, TinyFish, publisher sites | Browser preferences; online tables in `research.sqlite3` |
| D8 | External agent clients | Runs Codex, Claude, Antigravity and DeepSeek CLIs as subprocesses; approvals; pinned installs | `zotero_research/client_adapters.py`, `client_workspace.py`, `client_permissions.py`, `client_install.py` | D9 (clients call back over MCP), D6 | `client-sessions.sqlite3`, `client-workspaces/` |
| D9 | Tool contract, MCP and CLI | Read-only research tools shared by HTTP, MCP and CLI | `zotero_research/tool_contracts.py`, `mcp_server.py`, `cli.py` | D2 over HTTP only | None |
| D10 | OCR enhancement (optional) | Local OCR components, model snapshots, MinerU cloud pages | `zotero_research/enhancement.py`, `mineru.py`, `ocr_components.py` | D3, D4, MinerU, Hugging Face | Enhancement tables; component and model folders |
| D11 | Standalone legacy engine | Pre-plugin developer path: environment-configured CLIs and a second web app on port 7860 | `thesis_research/serve.py`, `ui.py`, `debug_ui.py`, `desktop_launcher.py` | D4, D5, D6, Gradio (optional) | A separate `debug/` data tree |
| D12 | Build, release and quality gates | Platform builds, runtime assembly, checks, tests | `scripts/*`, `tests/`, `.github/workflows/` | Everything above | Release artifacts |

**Structural oddities**

- No dangling internal imports.
- `backend/src/thesis_research/desktop_launcher.py:60` hardcodes another machine's path (`D:\RAGDev\docling-py312`); no script, entry point or test references the module.
- Five packages are imported directly but not declared in `pyproject.toml`: `filelock`, `requests`, `huggingface_hub`, `torch`, `onnxruntime`. They arrive only through other packages' dependencies.
- `backend/requirements.txt` has drifted from `pyproject.toml` (it lacks `pypdfium2`, `langchain-core` and `openai`).
- The upstream owner is hardcoded for updates and downloads (`plugin/manifest.json` `update_url`, `plugin/runtime-installer.js:163`, `zotero_research/ocr_components.py:108` all point at `github.com/ZakeryZhu/Agent-for-Research`). A fork keeps receiving upstream's releases.

## Production Runtime Profile

No telemetry available. No monitoring is connected, and the only runtime data is one Mac's local log (`backend.log`, 857 lines, warnings only, no request timings and no error lines). No per-domain latency or variance can be stated.

## Technical Debt

| # | Item | Evidence | Why it matters | Remedy |
|---|---|---|---|---|
| 1 | One 1,369-line method at the heart of the agent | `backend/src/thesis_research/agent.py:901` (`ResearchAgent.run`, to line 2269); `_tools` at `:160` is about 537 lines of nested closures | The core loop cannot be tested in pieces; closures share mutable state | Move tool definitions to a registry; split `run` into phases over an explicit state object |
| 2 | Two giant plugin files | `plugin/controller.js:10` is one object literal (about 5,000 lines, ~160 methods); `plugin/chat-view.js:11` is one function (about 3,200 lines) | No modules or bundler, so every change touches shared state | Split by concern along the load graph already declared in `architecture-js.json` |
| 3 | Database schema managed ad hoc | 71 `CREATE TABLE` plus 6 virtual tables across 20 modules; 10 inline `ALTER TABLE … ADD COLUMN` (`thesis_research/store.py:151-184`, `zotero_research/stages.py:61,86`, `thesis_rag/metadata.py:126`); no schema version anywhere | Upgrades depend on probing columns at start-up; they cannot be audited or rolled back | One migration runner keyed on `PRAGMA user_version` |
| 4 | Dependency pins disagree | CI installs `torch==2.14.1` (`.github/workflows/quality.yml:36,68`); the macOS lock has `torch==2.15.0`, `openai==3.59.0`, `pypdfium2==5.15.2` against `pyproject.toml`'s `openai==3.46.0`, `pypdfium2==5.14.0`; the Windows lock lists two torch versions (`requirements-windows-lock.txt:189-190`) | The macOS release ships versions that CI never tested and that differ from the ones declared as validated | Generate all locks from one source; add a CI check that locks and pins agree |
| 5 | Broad exception handling | 64 of 290 Python handlers catch `Exception` or `BaseException`; three silent `except Exception: pass` in `zotero_research/browser_host.py:125,154,160`; linting selects only `E9`, `F` (`ruff.toml:6`) | Browser-bridge failures vanish without trace | Log in those three; enable ruff's `BLE` and `S110` rules |
| 6 | JavaScript errors discarded | 120 `catch` sites; 13 drop the error, e.g. `plugin/controller.js:125,1817,2463,2662`, `browser-extension/background.js:77,713,930` | Field failures leave nothing to diagnose | One shared debug-log helper |
| 7 | Four generations of names | Distribution `zotero-research-agent`; commands `agent-for-research`, `phd-rag`, `phd-research`, `rag-chunk` (`backend/pyproject.toml:45-49`); packages `thesis_*`; environment prefixes `RESEARCH_*`, `CONTEXT_*`, `PHD_*` | Raises onboarding and support cost | Publish an alias map; rename behind shims |
| 8 | Layering inverted between packages | `zotero_research` imports `thesis_*` 44 times and `thesis_*` imports back 6 times through function-local imports (`thesis_research/citation_context.py:91,231`, `service.py:356,375`, `workspace.py:493,532`); private `_` names cross packages | A hidden cycle; private helpers have become an API | Move shared primitives to `research_core` with public names |
| 9 | Hardcoded configuration | Port 7860 (`thesis_research/serve.py:14-15`); provider URLs (`thesis_research/config.py:53,64,105,117,170`, `tinyfish.py:20-21`); model defaults (`zotero_research/settings.py:29-33,257`) | Not configurable; repeated in two modules | One defaults module; read the port from a setting |
| 10 | Legacy standalone UI still shipped and tested | `thesis_research/serve.py`, `ui.py`, `debug_ui.py:30`, `desktop_launcher.py`, Gradio code at `workspace.py:1099-1231`; CI installs the `debug-ui` extra | Dead weight, and the source of security finding 1 | Confirm use, then move to an optional package or remove |

Checked and clean: no deprecated Python APIs found, no TODO/FIXME markers, the three `i18n.js` copies are generated and checked by `scripts/check_quality.py`. Dead-code tools exist (`vulture`, `knip`) but were not run.

## Security Findings

No Critical or High findings, and no credentials were found in tracked files. The assessment-stage table and the later, verified security review are kept out of this published copy because they list weaknesses that are not all fixed; the four Medium findings that had a fix were fixed in pull request 6 of this fork. The detail is in the maintainer's local files `ASSESSMENT.security.local.md` and `SECURITY_FINDINGS.md`.

## Documentation Gaps

1. **A second retrieval channel.** The plugin runs Zotero's own full-text search and sends up to 150 matches with each task; the backend folds them into scope and ranking (`plugin/controller.js:2094,2257-2290`, `zotero_research/scopes.py:555-567`). No document mentions it.
2. **The standalone engine.** Its environment variables (`PHD_RAG_*`, `RESEARCH_*`, `ZRA_DEBUG_*`), separate data tree and second web app on port 7860 are undocumented; `docs/MCP_AND_CLI.md` only names the commands.
3. **Prompt caching and token counting.** `thesis_research/cache_policy.py:42-128`, `input_tokens.py` and `token_calibration.py` implement cache retention and calibrated token counts; the docs cover only capacity defaults.
4. **What is on disk.** `client-sessions.sqlite3`, `scoped-fts/`, `history-archives/`, `langgraph.sqlite3` and others are not described beyond "back up the directory" (`docs/BACKUP.md`).
5. **A dormant memory subsystem.** Tables and modules exist (`thesis_research/store.py:91-135`, `memory_processor.py`, `memory_retrieval.py`); `docs/PRIVACY.md:40` says only that it is "disabled", not how. Linux data paths and keychain handling are also missing from the privacy and backup documents.

## Relative Scale

| Measure | Value |
|---|---|
| Source size | 110.5 KSLOC (Python, JavaScript, C#) |
| Scale index (`2.94 × KSLOC^1.10`) | 520 |
| Decision keywords per KSLOC | 202 |

The index is a relative size measure for ranking this system against others. It is not a timeline or a cost. About a third of the counted lines are tests, so the product code alone would index lower.

## Recommended Modernization Pattern

**Refactor.** The system is already on current technology: Python 3.12, recent exact-pinned frameworks, a Manifest V3 extension, and a test suite that mostly passes. Nothing here calls for a version move, a rewrite in another technology or a rebuild, so none of the three build commands (`uplift`, `transform`, `reimagine`) applies. The value is in targeted in-place work, in this order: close security findings 1 and 2 (remove or protect the legacy UI; scope the pairing token), reconcile the dependency pins and add hashes, introduce versioned schema migrations, then break up `agent.py` and `controller.js` behind the existing tests. This also fits the constraints on record: the old system keeps running, behavior stays the same, and security comes first.

Because the constraint "security review first" is on record, `/code-modernization:modernize-harden agent-for-research` is the natural step before any change. For the stated goal of understanding the system, the remaining analysis is still what is needed: `map` for the dependency and data picture, `extract-rules` for what the system does, and `brief` to turn it into a plan.

## Open questions for someone who knows the system

- Is the standalone engine (Gradio UI, `desktop_launcher.py`) still shipped in release runtimes, or is it development residue?
- Is the dual torch pin in the Windows lock intentional?
- Is the back-dependency from `thesis_research` into `zotero_research` meant to stay?
- For this fork: should updates and downloads keep pointing at the upstream repository?
