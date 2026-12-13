# Planfile workspace standards

This repository owns the workspace-level Planfile discovery and activity registry
contracts. The documents are proposed as standards; a generation script or a
consumer still needs its own admission and authority.

- [PLANFILE-INDEX](standard/PLANFILE-INDEX.md) — which checked-out repos have a
  `<repo>/.planfile/` implementation and CI sync.
- [ACTIVITY-REGISTRY](standard/ACTIVITY-REGISTRY.md) — which repos a user is
  currently, recently or historically active in, selected by a Policy DSL profile.
- [Reference scanner](../scripts/scan.sh) and [activity generator](../scripts/activity_registry.py).

The root [README](../README.md) points back here.
