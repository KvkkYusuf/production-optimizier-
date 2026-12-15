# Antigravity IDE — Operating Guide

## Rule layout
- `AGENTS.md`: short, always-on project contract.
- `.agents/rules/*.md`: focused rules with YAML trigger frontmatter.
- `.agents/skills/*/SKILL.md`: repeatable multi-step procedures loaded when needed.
- `docs/` and `phases/`: detailed project specifications; do not inline the whole project into every prompt.

Use `.agents/` (plural) for new workspaces. Keep rule files focused and below the documented 24 KB per-file limit. Rules are cumulative; avoid duplicating long content across always-on files.

## Recommended operating sequence
1. Open the repository root as Antigravity workspace so `AGENTS.md` and `.agents/` are discovered.
2. Ask the agent to inspect rules and docs, then report the current phase and blockers. Do not ask it to implement the whole project at once.
3. Start Phase 1 discovery; use synthetic data until real factory data is approved and anonymized.
4. For each task, ask for plan first, then approve implementation; require tests and diff review.
5. Before phase completion, explicitly mention `@.agents/rules/10-release-checklist.md` and request evidence for each item.

## Prompt template — start a phase
"Read AGENTS.md, docs/00_PROJECT_CONTROL.md, the relevant specifications, and the selected phase file. Inspect the repository without changing files. Report current implementation state, gaps, assumptions, risks, exact next vertical slice, files likely affected, and test plan. Do not implement yet."

## Prompt template — implement one task
"Implement only [task ID] from [phase file]. Follow applicable .agents rules. First state a concise plan and acceptance criteria. Preserve existing user changes. Do not invent factory parameters. Add tests for success, validation failure, and authorization boundaries. Run checks and report exact results. Update the phase checklist only for verified work."

## Prompt template — review
"Review the current diff for correctness, tenant isolation, security, data integrity, performance, test coverage, and architecture drift. Do not modify code yet. Rank findings by severity and cite file/line. Check whether any acceptance criterion is unsupported by evidence."

## Prompt template — close a phase
"Evaluate the phase acceptance gate using actual test output and implementation evidence. List passed, failed, blocked, and unverified criteria. Do not mark unchecked items complete. Identify the smallest remediation plan."

## Important
Antigravity can generate incorrect code. Treat generated changes as untrusted until reviewed, tested, and measured. Never grant production credentials or OT network access to an agent workspace.
