# wellmanifest/planfile

Canonical standard for the workspace-level `.planfile/` discovery index used across
`wellmanifest` checkouts, so an agent can learn which repos already have a
[planfile](https://github.com/semcod/planfile) ticket implementation without scanning every
project on disk.

This repo defines the **index** format only:

- it does not implement the `planfile` ticket tool itself (see semcod/planfile for that)
- it does not define a single repo's own `<repo>/.planfile/` ticket store (also owned by
  planfile)
- it defines `.planfile/llm.txt` and `.planfile/index.yaml` at the root of a *workspace*
  (e.g. `~/github/wellmanifest/.planfile/`), one level above every individual repo checkout

See [docs/standard/PLANFILE-INDEX.md](docs/standard/PLANFILE-INDEX.md) for the spec and
[scripts/scan.sh](scripts/scan.sh) for the reference detection/regeneration script.

A reference instance of this index lives at `~/github/wellmanifest/.planfile/` in this
organization's workspace.

## Activity registry

The workspace can also generate a selection registry from local user activity instead
of maintaining a separate hand-written repository list. The selection is governed by
the canonical Policy DSL profile in
[`profiles/workspace-activity.policy`](profiles/workspace-activity.policy); the
reference generator scans Git checkouts, leases and dirty state and emits
`wellmanifest.planfile/activity-registry/v1`, an OneDev account-inventory projection,
or a compact Planfile selection list.

```bash
python3 scripts/activity_registry.py ~/github/wellmanifest \
  --user tom-sapletta-com \
  --mode recent --recent-days 7 --format activity
```

See [docs/standard/ACTIVITY-REGISTRY.md](docs/standard/ACTIVITY-REGISTRY.md) for the
policy, facts, projections and authority boundary. The generator is read-only and
does not replace protected registries or authorize synchronization.

