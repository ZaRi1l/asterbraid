---
name: project-intro
description: Writing a project introduction. When the user wants a project introduction or overview, manager assigns researcher, who writes a human-readable introduction based on the project map (MAP) and actual code/documents.
---

# Project introduction

## Manager
If user requests it, `sched add --id INTRO --title "Project introduction" --profile research --risk low --paths docs/asterbraid/reports/ --criteria "Introduction document"`.
If no map, use `--deps MAP` to follow MAP task. Give researcher this skill, map path and target audience (e.g. new teammate, external introduction). When finished, `done INTRO --close --notes path` and commit.

## Researcher
1. Read project map (`docs/asterbraid/research/…-MAP.md`) first, then actually open and check the listed entry points, modules and documents. Follow code if map and code differ.
2. Write `docs/asterbraid/reports/YYYY-MM-DD-HHMM-INTRO.md`. Make it understandable without reading code, starting with sections fitting on one screen:
   - One-line introduction and who uses it for what
   - Main features (what users can do)
   - Structure: large parts and their relations (one text diagram), where data is stored
   - Run and test methods (actual commands)
   - Tech stack (from actual dependency files), current state and known limitations, further reading
3. Do not invent. Mark unconfirmed items [Unconfirmed] or omit. Do not include internal secrets, credentials or personal data.
4. Report document path and summary to manager.
