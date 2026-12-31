# Preflight: agent-for-research

Date: 2026-12-30 · **Status: complete.** All checks have run.

`legacy/agent-for-research` → `<repository root>` (a symlink to the repository root, branch `main` at `c8ec838`).

## Answers

Asked twice; these are the answers from the second round, verbatim.

### 1. Scope — Is this code the complete system, or one slice of a larger codebase?

> Complete system

### 2. Build & test locally — Can this environment restore, build, and run the tests? Roughly how long does the full CI pipeline take?

> Yes, it builds here

**Open item the human must fill in:** rough CI pipeline time was not given.

### 3. Bespoke build infrastructure — Is there organization-specific build or dependency machinery a newcomer would not guess? Where is it documented?

> I don't know, it's a fork of a repo

(In the first round the answer was "Yes", with no detail.)

### 4. Prior attempts — Has anyone tried to modernize this before? What went wrong?

> Yes

**Open item the human must fill in:** what was tried and what went wrong. (In the first round the answer was "No prior attempt".)

### 5. Off limits — Is anything in this code not allowed to change in this pass?

> Nothing is off limits

## Check 6 — Scope boundary

**Standalone repository.** The git root is the folder itself; there is no parent repository, workspace or solution file above it, no submodules, and no manifest inside it that points at source outside it. This agrees with the answer "Complete system". No outbound source dependencies and no inbound consumers were found.

Two things to know:

- **It is a fork.** `origin` is `ZakeryZhu/Agent-for-Research` (upstream); `fork` is `radmanesh/Agent-for-Research`. The local `main` matches upstream `main`. The fork's own `main` has later commits that are not in this checkout.
- **The link loops back on itself.** `legacy/agent-for-research` points at the repository root, so the "source" also contains `analysis/` and `legacy/` themselves. A tool that follows symlinks will walk in a circle, and a careless count will include the analysis output. Later commands should count tracked files (`git ls-files`) or exclude `analysis/` and `legacy/`.

## Checks

| # | Check | Status | Found | Fix |
|---|---|---|---|---|
| 1 | Stack | ✅ | Python backend (`backend/pyproject.toml`, setuptools, `requires-python >=3.12,<3.13`, pinned dependencies, per-platform lock files). JavaScript Zotero plugin (`plugin/`) and browser extension (`browser-extension/`), no bundler. Root `package.json` holds development checks only. Two C# sources in `scripts/` for the Windows launcher and browser host. Tracked files: 307 `.py`, 47 `.js`, 33 `.cjs`; about 79,000 lines of Python and 39,000 of JavaScript. | — |
| 2 | Analysis tooling | ⚠️ | `python3` 3.13.9 present. `scc`, `cloc` and `lizard` missing: line counts and complexity fall back to `find` + `wc` and keyword counts. | `brew install scc` · `pip install lizard` |
| 3a | Build definition | ✅ | `.github/workflows/quality.yml`: Python 3.12, Node 24, CPU `torch==2.14.1` from the PyTorch index, then `pip install -e './backend[test,ocr,debug-ui]' -r requirements-quality.txt`, `npm ci --ignore-scripts`, `python scripts/check_quality.py`. Dependencies come from PyPI, the PyTorch CPU index and npm; no private feed seen. Bespoke: `scripts/check_quality.py` wraps all checks; release builds use `scripts/prepare_release.py`, `rebuild_release_runtime.py`, `assemble_release.py`, `build_macos.py`; `scripts/build_i18n.py` generates the i18n files. Documented in `docs/DEVELOPMENT.md` and `docs/MACOS.md`. Note: CI pins `torch==2.14.1`, the macOS lock file pins `torch==2.15.0`. | — |
| 3b | Smoke test | ⚠️ | **Level 1 (syntax):** all 307 Python files parse under Python 3.12.13; the JavaScript files pass `node --check`. **JavaScript tests:** `node scripts/run_js_tests.cjs`, 32 scripts, 0 failed. **Level 2 (install and test, in a scratch copy with Python 3.12):** `uv pip install "./backend[test]"` succeeded (487 MB environment) and `import zotero_research` works. The `[test]` extra alone is not enough to collect the tests: they also import `torch` and `grimp`, which CI installs separately (`torch`, `requirements-quality.txt`). With those added, `pytest tests` ran the way `scripts/check_quality.py` runs it: **1870 passed, 16 failed, 9 errors, 2 skipped in 3 min 32 s.** None of the 25 is shown to be a code defect: 16 raise `PermissionError: Operation not permitted` (they open local sockets or start a subprocess, which the sandbox this check ran in blocks: `test_cancel_transport`, `test_mcp_cli`), 8 need `docling` (the `ocr` extra, deliberately not installed here: `test_gpu_parser`, `test_pdf_model_outage`, `test_pdf_pause`, `test_pdf_worker_reuse`), and 1 (`test_launcher_upgrade`) could not start its isolated runtime, most likely the same sandbox limit. Not verified: a run outside the sandbox with the `ocr` extra. Also not run: the static half of `check_quality.py` (pyright, eslint, knip, architecture checks). | For a full green run, use Python 3.12 (the default `python3` here is 3.13, outside the pin), install `./backend[test,ocr,debug-ui]` plus `requirements-quality.txt` and `torch`, and run outside the sandbox. |
| 4 | Source completeness | ✅ | **Imports:** every first-party Python import resolves. The only unresolved names are optional or platform-specific: `docling`, `docling_core` (the `ocr` extra), `gradio` (the `debug-ui` extra), `secretstorage` (Linux only). All relative JavaScript imports resolve. **Descriptors present:** `plugin/manifest.json`, `plugin/bootstrap.js`, `browser-extension/manifest.json`, three GitHub workflows, `backend/pyproject.toml`. **Data definitions present:** 76 SQLite `CREATE TABLE` statements across 19 backend modules, defined in code (no separate schema files or migrations folder). **Binaries:** none tracked. The Windows launcher is built from `scripts/Launcher.cs` and `scripts/BrowserHost.cs`, which are in the tree. | — |
| 5 | Optional context | ⚠️ | **Version control:** real git history, not shallow, but short: 75 commits from 2026-11-30 to 2026-12-29, 2 authors. Change-frequency ranking will be weak. **Telemetry:** no production monitoring is connected for this system. Local runtime logs exist at `~/Library/Application Support/ZoteroResearchAgent/logs/` (`backend.log`, `runtime-start.log`, 132 KB); they cover this one Mac only. | None needed for `assess`. |
| 6 | Scope boundary | ✅ | Standalone repository; see above. Mind the self-referencing link. | Count tracked files only. |
| 7 | Edit protection | ⚠️ | No `Edit` deny rule covers `legacy/` or the link's real target. The project has no `.claude/settings.json` or `.claude/settings.local.json`; the user settings hold no deny rules. Managed (organization) settings are not read here. | See below. |

The target argument was "understand it first", which is a goal and not a stack, so no target toolchain was proved.

### Check 7 — what would protect the source

Nothing was changed. To add protection, put this in the project's `.claude/settings.json`:

```json
{ "permissions": { "deny": ["Edit(/legacy/**)", "Edit(//<absolute path of the repository>/**)"] } }
```

**Caution for this setup:** because the link's target is the repository root, the second rule blocks edits to the whole repository, including `analysis/`, where these commands write. It is only usable if the code is moved or copied so that `legacy/agent-for-research` is no longer the repository itself.

A permission rule covers Claude's file tools and the shell commands it recognizes (`sed`, `tee`, `> file`), not a script that opens the files itself. The hard guarantee is the operating system: a read-only mount, or a sandbox that blocks shell writes.

## Verdict

| Command | Verdict | Why |
|---|---|---|
| `assess` | Ready-with-gaps | Stack and source are complete. Gap: no `scc`/`cloc`/`lizard`, so size and complexity are estimates. |
| `map` | Ready | `python3` present; imports resolve; descriptors and data definitions are in the tree. |
| `extract-rules` | Ready | Same as `map`. |
| `harden` | Ready-with-gaps | `ruff` is available; no dedicated security scanner (such as `bandit` or `pip-audit`) was found. |
| `brief` | Ready once the discovery artifacts exist | Needs no tooling. |
| `transform`, `reimagine`, `uplift` | Not applicable | The goal is "understand it first" and no target was named. |

**Most important fix:** install `scc` (`brew install scc`) before `assess`, so the size and complexity figures are measured, not estimated.

**Next step:** `/code-modernization:modernize-assess agent-for-research`
