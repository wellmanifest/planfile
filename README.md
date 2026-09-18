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
