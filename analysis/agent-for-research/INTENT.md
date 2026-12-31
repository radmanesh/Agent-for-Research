# Intent: agent-for-research

Date: 2026-12-29

## Goal

**Understand** — map the system and list what it does. No target stack is chosen yet; the assessment recommends a pattern (uplift, transform or reimagine) if one is wanted later.

## From

- **Source:** `<repository root>` (use as `--source`; there is no `legacy/` copy).
- **Branch:** `main`, at commit `c8ec838` ("Agent for Research 0.3.74 · macOS model provider fix (#22)"), identical to `origin/main` of `ZakeryZhu/Agent-for-Research`.
- **Platform in scope:** macOS (Apple Silicon). The repository also ships Windows and Linux builds; those are background, not the focus.
- **What is there:** a Zotero plugin with a local Python backend. About 79,000 lines of Python (307 files) and 39,000 lines of JavaScript (80 files).

## To

Not chosen. Goal is "understand it first".

## What must stay true

- The old system keeps running during the move.
- Behavior must match exactly, including known quirks.
- A security review comes first.

## The person's answers, word for word

- Where is the code: "MacOS is the platform of the application, I want the loaded repo and the main branch"
- What do you want to do with it: "Understand it first"
- What must stay true: "Old system keeps running,Behavior matches exactly,Security review first"

## Notes

- The command was invoked with the name `MaocOS`. The person explained that macOS is the platform, not the system name, so the system is named `agent-for-research`.

## Target versions

None checked: no version move was requested.
