# Workspace activity registry — v0.1.0

Defines a deterministic, generated view of which checked-out repositories a user is
active in. It complements [PLANFILE-INDEX](PLANFILE-INDEX.md): that index answers
"which repos have a planfile implementation?", while this registry answers "which
repos is the user currently working in, recently working in, or has ever touched?".

The registry is a projection. It does not replace `repos.manifest`, the per-repo
planfile store, the Validator direct-PR registry, or the OneDev profile catalogue.
It grants no execution, sync, review or merge authority.

## Selection policy

Selections are declared in `profiles/workspace-activity.policy` using
[`wellmanifest/policy/v1`](https://github.com/wellmanifest/policy-dsl). The
reference generator parses and validates the policy with the canonical
`wellmanifest/policy-dsl` checker; if that checker is unavailable, it fails
closed instead of interpreting the policy with local syntax.

The reference policy exposes three rules:

| Rule | Mode | Predicate |
| --- | --- | --- |
| `INCLUDE_CURRENT` | `current` | dirty checkout, active lease, or a user commit inside the current window |
| `INCLUDE_RECENT` | `recent` | last user activity within `RECENT_DAYS` (default 7) |
| `INCLUDE_ALL` | `all` | any user commit, or current activity |

Only repositories selected by an evaluated rule appear in the generated registry.
Unknown rules, unsupported actions, unresolved symbols, malformed policy files and
non-matching document identities fail closed.

## Activity facts

The generator is read-only and uses local evidence only:

- **current:** `git status --porcelain` is non-empty, a `.subactor/leases/*.json`
  lease is in a non-terminal phase and not expired, or the latest user commit is
  within `--current-hours` (default 1).
- **recent / all:** latest commit authored by one of the configured user identities,
  searched across all refs with `git log --author`.
- **last activity:** a dirty checkout or live lease counts as `0` days; otherwise
  the latest user commit age is used.
- **identity:** repeatable `--user` values, or the global Git `user.email` and
  `user.name` when omitted.

Only direct child directories with a real Git checkout are scanned. Symlinks,
nested checkouts and non-repositories are skipped. The scanner sets no network
credentials and executes no repository content.

## Output

The default output is `wellmanifest.planfile/activity-registry/v1`:

```json
{
  "schema": "wellmanifest.planfile/activity-registry/v1",
  "generated_at": "2026-12-13T12:00:00+00:00",
  "workspace_root": "/workspace",
  "user": {"identities": ["..."]},
  "selection": {
    "mode": "recent",
    "recent_days": 7.0,
    "policy": "profiles/workspace-activity.policy",
    "policy_sha256": "...",
    "policy_dsl_check": "...",
    "policy_dsl_check_sha256": "..."
  },
  "counts": {"repositories": 3},
  "repos": [
    {
      "name": "example",
      "remote": "git@github.com:owner/example.git",
      "owner": "owner",
      "repository": "owner/example",
      "planfile": {"implemented": true, "ci_sync": true, "prefix": "EX", "project": "example", "next_id": "4"},
      "activity": {
        "current": true,
        "dirty": true,
        "active_lease": false,
        "last_activity_days": 0.0,
        "last_commit_days": 2.1,
        "any_activity": true,
        "dirty_paths": null
      },
      "included_by": ["INCLUDE_RECENT"]
    }
  ]
}
```

Projections are generated from the same selection:

- `--format onedev` → `onedev.pr-account-inventory/v1`, grouped by GitHub owner;
  a consumer may use it as an owner-default inventory, but deploying it to a
  protected OneDev configuration remains a separate admitted change.
- `--format planfile` → `wellmanifest.planfile/activity-selection/v1`, a compact
  repository list for a workspace sync or agent dispatch.

## Usage

```bash
python3 scripts/activity_registry.py ~/github/wellmanifest \
  --user tom-sapletta-com --user tom@sapletta.com \
  --mode recent --recent-days 7 \
  --format activity --output .planfile/activity.json

python3 scripts/activity_registry.py ~/github/wellmanifest \
  --mode current --format onedev --output /tmp/onedev-activity.json
```

The default policy is `profiles/workspace-activity.policy`. The canonical parser
is discovered in a sibling `policy-dsl` checkout or supplied explicitly:

```bash
--policy-dsl-check ../policy-dsl/tests/policy_dsl_check.py
```

## Non-goals

- Not a protected registry or an authority token.
- Not a replacement for Git history, lease evidence, or a caller's own authorization.
- No GitHub API calls; repos not checked out locally are not discovered.
- No automatic sync or OneDev/Validator policy mutation.
