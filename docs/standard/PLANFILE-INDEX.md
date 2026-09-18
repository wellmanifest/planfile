# PLANFILE-INDEX standard — v0.1.0

Defines the workspace-level `.planfile/` discovery index: a small set of files that let an
agent answer "which repos in this org already have a working
[planfile](https://github.com/semcod/planfile) ticket implementation?" without walking every
checkout on disk. This is distinct from a single repo's own `<repo>/.planfile/` ticket store
(config, sprints, events) — that belongs to planfile itself and is untouched by this standard.

## Location

The index lives at `<workspace_root>/.planfile/`, where `workspace_root` is the directory
that directly contains the org's repo checkouts (e.g. `~/github/wellmanifest/`). It is a
sibling of the repo directories, never nested inside one of them, so it is never picked up by
a repo's own `planfile-github-sync` workflow (which only watches `.planfile/**` *inside* its
own repo root).

## Files

### `llm.txt`

Follows the [llms.txt](https://llmstxt.org) convention: H1 title, blockquote summary, then
markdown sections. Required sections, in order:

1. `## Repos with an active planfile implementation` — one bullet per repo:
   `- [name](https://github.com/<org>/<name>): prefix <PREFIX>, next_id <N>, CI sync
   wired|no CI sync workflow found`
2. `## Repos checked out locally with no planfile implementation` — plain list, not links,
   to keep the file short; full URL pattern given once.
3. `## Not checked out locally / unverifiable from this workspace` — repos known to exist in
   the org but absent from the local workspace; status must be reported as unknown, never as
   "no implementation".
4. `## Standard` — a pointer back to this document.

### `index.yaml`

Structured counterpart for tooling. Top-level keys:

- `generated_at` (ISO date), `org`, `workspace_root`, `scanned_from`
- `standard`: `{spec_repo, spec_repo_exists, note}`
- `detection`: the two rules below, restated as strings
- `known_gaps`: freeform notes about known inaccuracies in adjacent inventories (e.g. a stale
  hand-maintained `repos.manifest`) — do not silently trust another inventory file without
  cross-checking it against the actual checkouts
- `repos[]`: `{name, remote, planfile: {implemented, ci_sync, prefix, project, next_id},
  note?}`
- `not_checked_out[]`: `{name, visibility, note}`

### `README.md`

Explains, in the workspace itself, that this `.planfile/` is an index and not a ticket store,
and gives the regeneration command.

## Detection rule

- **implemented**: `<repo>/.planfile/config.yaml` exists at the repo root.
- **ci_sync**: `<repo>/.github/workflows/planfile-github-sync.yml` exists at the repo root.

`prefix`, `project`, `next_id` are read verbatim from `<repo>/.planfile/config.yaml`.

## Regeneration

The index is a point-in-time snapshot, not a live query — `generated_at` records when it was
last produced. Regenerate by walking local checkouts with [scripts/scan.sh](../../scripts/scan.sh)
and rewriting `llm.txt` / `index.yaml` from its output. There is no CI automation for this in
v0.1.0; it is run by an agent or maintainer on demand.

## Non-goals

- Not a replacement for a hand-maintained org repo inventory (e.g. `repos.manifest`) — it
  only adds planfile-adoption status on top of whatever repos are actually checked out
  locally.
- Not authoritative for repos that aren't checked out locally; those must be listed under
  "not checked out" rather than assumed absent.
- Does not query the GitHub API; it only reflects the local workspace at scan time.
