## Agent skills

### Issue tracker

Issues live as GitHub issues, worked via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Default five: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `CONTEXT.md` + `docs/adr/` at the repo root. See `docs/agents/domain.md`.

### Working in this repo

Before adding an endpoint, a screen action or a test, or pushing a branch, read `docs/agents/working-in-this-repo.md`: the per-tier shape of a change, the test traps (shared test database, mocked api barrel, remembered Recurring side), and what a push starts (CI, deploy, or nothing).
