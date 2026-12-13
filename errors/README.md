# Error catalog (PLANFILE)

The reference scripts are read-only selection tools. They emit a bounded,
sanitized diagnostic to stderr and exit with status `2` when a policy, parser,
workspace or output path cannot be used safely. They do not define stable
runtime diagnostic codes, accept candidate command input or perform effects.

No runbooks are required until a stable diagnostic namespace and catalog are
adopted through `wellmanifest/logs`. Missing policy, missing canonical parser,
invalid document identity, unknown symbols, unsupported actions and symlinked
paths must fail closed rather than be silently ignored.
