---
trigger: glob
globs: "**/*.tsx, **/*.ts, **/*.css"
description: React frontend, accessibility, state handling, secure UI, and responsive design rules.
---
# Frontend Rules
- TypeScript strict mode; reusable typed components; central API client; never duplicate auth or tenant authorization logic in UI as a substitute for backend checks.
- Treat all API and imported text as untrusted; render safely; avoid dangerouslySetInnerHTML.
- Do not put secrets, access tokens, or sensitive factory data in localStorage, URLs, analytics, or console logs.
- Use accessible labels, keyboard navigation, focus states, contrast, and semantic controls.
- Desktop-first planning workspace; tablet-friendly operator views. Support loading, empty, error, permission-denied, and stale-data states.
- Large order/operation tables must paginate or virtualize. Gantt must handle large schedules without rendering every off-screen item.
- Show timestamps in site timezone and quantities with explicit units. Distinguish planned, actual, draft, approved, and active states visually.
