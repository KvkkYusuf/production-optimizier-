---
name: phase-execution
description: Starts or closes a roadmap phase or task card with evidence. Use when the user asks to start, continue or finish a phase or a task ID.
---
# Phase Execution Skill

Use when starting or completing a roadmap phase.

1. Read `STATE.md`, the active card in `ROADMAP.md`, and only the files/sections that card lists.
2. Inspect git status and existing implementation; preserve uncommitted work.
3. Convert phase tasks into small vertical slices. Identify unknown factory facts; ask rather than assume.
4. For each slice: plan -> implement -> unit/integration tests -> security review -> performance check -> diff review -> docs update.
5. Do not start the next slice while a blocker affects correctness, tenant isolation, or data integrity.
6. At phase close, produce evidence table: criterion, evidence/test, status, blocker.
7. Only check a checkbox when evidence exists. Record deviations as ADRs.
