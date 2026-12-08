---
applyTo: "workbench/frontend/**"
---

# Workbench frontend instructions

- **Strict CSP (`style-src 'self'`):** Never add inline `style=` attributes in JSX or HTML, and never introduce `unsafe-inline` styles or scripts. Put all styling in CSS files and toggle classes instead.
- **Desktop-only UI:** The Lab is a desktop web app. Do not add phone or narrow-viewport layouts, mobile CSS breakpoints, or mobile Playwright tests.
- **Catalog fixture sync:** Keep `workbench/frontend/tests/agent-templates.fixture.json` in sync with `workbench/agent_templates/` whenever template catalog outputs change.
- **Validation commands** (run from `workbench/frontend/`):
  - `npm run lint`
  - `npm run format:check`
  - `npm run build`
  - `npm run test:unit`
