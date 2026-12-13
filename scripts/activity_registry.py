#!/usr/bin/env python3
"""Generate a workspace activity registry from a Policy DSL selection profile.

The registry is a deterministic snapshot of direct Git checkouts under a workspace.
It selects repositories by current work, recent user commits or any user commit,
using the canonical ``wellmanifest.policy/v1`` rules in
``profiles/workspace-activity.policy``. The output is inert data: it grants no
sync, execution, review or merge authority.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any, Iterable

SCHEMA = "wellmanifest.planfile/activity-registry/v1"
ONEDEV_SCHEMA = "onedev.pr-account-inventory/v1"
PLANFILE_SCHEMA = "wellmanifest.planfile/activity-selection/v1"
POLICY_NAME = "WORKSPACE_ACTIVITY_REGISTRY"
POLICY_VERSION = 1
TERMINAL_LEASE_PHASES = {
    "merged", "closed", "canceled", "cancelled", "released", "expired",
}
MAX_POLICY_BYTES = 1 << 20
MAX_PARSER_BYTES = 1 << 20
GIT_TIMEOUT_SECONDS = 30
GITHUB_REMOTE_RE = re.compile(
    r"github\.com[:/](?P<owner>[A-Za-z0-9_.-]+)/(?P<repository>[A-Za-z0-9_.-]+?)(?:\.git)?/?$"
)


class ActivityRegistryError(ValueError):
    """Raised when activity facts, policy or output cannot be produced safely."""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _parse_instant(value: str | None, *, now: datetime | None) -> datetime:
    if now is not None:
        return now
    if value is None:
        return _utcnow()
    text = value.strip()
    if re.fullmatch(r"[0-9]+", text):
        return datetime.fromtimestamp(int(text), timezone.utc)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00").replace("z", "+00:00"))
    except ValueError as error:
        raise ActivityRegistryError(f"invalid --now instant: {error}") from error
    if parsed.tzinfo is None:
        raise ActivityRegistryError("--now requires an explicit timezone")
    return parsed.astimezone(timezone.utc)


def _git_env() -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env["LC_ALL"] = "C"
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def _git(repo: Path, *args: str, check: bool = True) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        env=_git_env(),
        timeout=GIT_TIMEOUT_SECONDS,
    )
    if check and result.returncode != 0:
        detail = " ".join(result.stderr.split())[:300] or "git failed"
        raise ActivityRegistryError(f"{repo.name}: {detail}")
    return result.stdout


def _git_optional(repo: Path, *args: str) -> str | None:
    try:
        output = _git(repo, *args, check=False).strip()
    except (ActivityRegistryError, subprocess.SubprocessError):
        return None
    return output or None


def parse_remote(remote: str | None) -> tuple[str | None, str | None]:
    if not remote:
        return None, None
    match = GITHUB_REMOTE_RE.search(remote.strip())
    if not match:
        return None, None
    return match.group("owner"), match.group("repository")


def discover_repositories(workspace_root: Path) -> list[tuple[Path, str | None, str | None, str | None]]:
    repositories: list[tuple[Path, str | None, str | None, str | None]] = []
    for child in sorted(workspace_root.iterdir(), key=lambda item: item.name):
        if child.name.startswith(".") or child.is_symlink() or not child.is_dir():
            continue
        if not (child / ".git").exists():
            continue
        top = _git_optional(child, "rev-parse", "--show-toplevel")
        if top is None or Path(top).resolve() != child.resolve():
            continue
        remote = _git_optional(child, "remote", "get-url", "origin")
        owner, repository = parse_remote(remote)
        repositories.append((child, remote, owner, repository))
    return repositories


def identity_list(workspace_root: Path, requested: Iterable[str]) -> tuple[str, ...]:
    identities = [item.strip() for item in requested if item.strip()]
    if not identities:
        for key in ("user.email", "user.name"):
            output = subprocess.run(
                ["git", "config", "--global", "--get", key],
                capture_output=True,
                text=True,
                env=_git_env(),
                timeout=GIT_TIMEOUT_SECONDS,
            )
            if output.returncode == 0 and output.stdout.strip():
                identities.append(output.stdout.strip())
    if not identities:
        raise ActivityRegistryError("no --user identity and no global Git user is configured")
    return tuple(dict.fromkeys(identities))


def _parse_lease_time(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00").replace("z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else None


def active_lease(repo: Path, now: datetime) -> bool:
    leases = repo / ".subactor" / "leases"
    if leases.is_symlink() or not leases.is_dir():
        return False
    for path in sorted(leases.glob("*.json")):
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
            continue
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(document, dict):
            continue
        phase = str(document.get("phase") or "").strip().lower()
        expires = _parse_lease_time(document.get("expiresAt"))
        if phase and phase not in TERMINAL_LEASE_PHASES and expires is not None and expires > now:
            return True
    return False


def last_user_commit(repo: Path, identities: Iterable[str]) -> int | None:
    latest: int | None = None
    for identity in identities:
        output = _git_optional(
            repo, "log", "--all", "--max-count=1", "--format=%ct", f"--author={identity}"
        )
        if output is None:
            continue
        try:
            timestamp = int(output.splitlines()[0])
        except (ValueError, IndexError):
            continue
        if latest is None or timestamp > latest:
            latest = timestamp
    return latest


def planfile_facts(repo: Path) -> dict[str, Any]:
    config = repo / ".planfile" / "config.yaml"
    implemented = config.is_file() and not config.is_symlink()
    ci_sync = (repo / ".github" / "workflows" / "planfile-github-sync.yml").is_file()
    prefix = project = next_id = None
    if implemented:
        text = config.read_text(encoding="utf-8", errors="replace")
        prefix_match = re.search(r"^prefix:\s*(\S+)", text, re.MULTILINE)
        project_match = re.search(r"^project:\s*(\S+)", text, re.MULTILINE)
        next_match = re.search(r"^next_id:\s*(\S+)", text, re.MULTILINE)
        prefix = prefix_match.group(1) if prefix_match else None
        project = project_match.group(1) if project_match else None
        next_id = next_match.group(1) if next_match else None
    return {
        "implemented": implemented,
        "ci_sync": ci_sync,
        "prefix": prefix,
        "project": project,
        "next_id": next_id,
    }


def dirty_checkout(repo: Path) -> bool:
    output = _git_optional(repo, "status", "--porcelain", "--untracked-files=normal")
    return bool(output)


def activity_facts(
    repo: Path,
    identities: Iterable[str],
    now: datetime,
    *,
    current_hours: float,
) -> dict[str, Any]:
    commit_epoch = last_user_commit(repo, identities)
    dirty = dirty_checkout(repo)
    lease = active_lease(repo, now)
    commit_days: float | None = None
    if commit_epoch is not None:
        commit_days = max(0.0, (now.timestamp() - commit_epoch) / 86400.0)
    current = dirty or lease or (commit_days is not None and commit_days <= current_hours / 24.0)
    last_days = 0.0 if (current and (dirty or lease)) else commit_days
    return {
        "current": current,
        "dirty": dirty,
        "active_lease": lease,
        "last_activity_days": last_days,
        "last_commit_days": commit_days,
        "any_activity": current or commit_days is not None,
        "dirty_paths": None,
    }


def _load_policy_checker(path: Path) -> tuple[Any, str]:
    if path.is_symlink() or not path.is_file():
        raise ActivityRegistryError(f"Policy DSL checker is missing or symlinked: {path}")
    raw = path.read_bytes()
    if len(raw) > MAX_PARSER_BYTES:
        raise ActivityRegistryError("Policy DSL checker exceeds its bounded size")
    spec = importlib.util.spec_from_file_location("workspace_policy_dsl_check", path)
    if spec is None or spec.loader is None:
        raise ActivityRegistryError("Policy DSL checker cannot be loaded")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except Exception as error:
        raise ActivityRegistryError(f"Policy DSL checker cannot be loaded: {error}") from error
    return module, hashlib.sha256(raw).hexdigest()


def _evaluate(node: Any, context: dict[str, Any]) -> Any:
    if not isinstance(node, dict) or "node" not in node:
        raise ActivityRegistryError("policy expression is not a typed node")
    kind = node["node"]
    if kind == "literal":
        return node["value"]
    if kind == "symbol":
        name = node["name"]
        if name not in context:
            raise ActivityRegistryError(f"unresolved policy symbol: {name}")
        return context[name]
    if kind == "unary":
        value = _evaluate(node["operand"], context)
        if node["operator"] == "NOT" and isinstance(value, bool):
            return not value
        if node["operator"] == "-" and isinstance(value, (int, float)) and not isinstance(value, bool):
            return -value
        raise ActivityRegistryError(f"unsupported unary expression: {node['operator']}")
    if kind == "binary":
        operator = node["operator"]
        left = _evaluate(node["left"], context)
        if operator == "AND":
            if not isinstance(left, bool):
                raise ActivityRegistryError("AND requires boolean operands")
            return left and _evaluate(node["right"], context)
        if operator == "OR":
            if not isinstance(left, bool):
                raise ActivityRegistryError("OR requires boolean operands")
            return left or _evaluate(node["right"], context)
        right = _evaluate(node["right"], context)
        if operator in {"=", "!="}:
            if type(left) is not type(right):
                raise ActivityRegistryError(f"{operator} requires matching scalar types")
            return (left == right) if operator == "=" else (left != right)
        if operator in {"<", "<=", ">", ">="}:
            if not ((isinstance(left, (int, float)) and isinstance(right, (int, float))
                     and not isinstance(left, bool) and not isinstance(right, bool))
                    or (isinstance(left, str) and isinstance(right, str))):
                raise ActivityRegistryError(f"{operator} requires comparable operands")
            return {"<": left < right, "<=": left <= right, ">": left > right, ">=": left >= right}[operator]
        if operator == "IN":
            if not isinstance(right, list):
                raise ActivityRegistryError("IN requires a list")
            return left in right
        raise ActivityRegistryError(f"unsupported policy operator: {operator}")
    if kind == "list":
        return [_evaluate(item, context) for item in node["items"]]
    raise ActivityRegistryError(f"unsupported policy expression: {kind}")


def _policy_rules(policy_path: Path, checker: Any) -> tuple[dict[str, Any], str]:
    raw = policy_path.read_bytes()
    if len(raw) > MAX_POLICY_BYTES:
        raise ActivityRegistryError("activity policy exceeds its bounded size")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ActivityRegistryError(f"activity policy is not UTF-8: {error}") from error
    try:
        ir = checker.parse(text)
        checker.validate_ir(ir)
    except Exception as error:
        raise ActivityRegistryError(f"activity policy is invalid: {error}") from error
    document = ir["document"]
    if (document["name"], document["version"]) != (POLICY_NAME, POLICY_VERSION):
        raise ActivityRegistryError("unexpected activity policy document identity")
    if not ir["rules"]:
        raise ActivityRegistryError("activity policy has no rules")
    for rule in ir["rules"]:
        if rule["forbidden"] or rule["assertions"] or rule["next"]:
            raise ActivityRegistryError(f"rule {rule['id']} uses unsupported policy clauses")
        for action in rule["actions"]:
            if action["opcode"] != "INCLUDE_REPOSITORY" or action["payload"] is not None:
                raise ActivityRegistryError(f"rule {rule['id']} uses unsupported action")
    return ir, hashlib.sha256(raw).hexdigest()


def select_repositories(
    workspace_root: Path,
    identities: tuple[str, ...],
    *,
    mode: str,
    recent_days: float,
    current_hours: float,
    now: datetime,
    policy_ir: dict[str, Any],
) -> list[dict[str, Any]]:
    selected: list[dict[str, Any]] = []
    for path, remote, owner, repository in discover_repositories(workspace_root):
        facts = activity_facts(path, identities, now, current_hours=current_hours)
        last_days = facts["last_activity_days"]
        context = {
            "SELECTION_MODE": mode,
            "CURRENT_ACTIVITY": facts["current"],
            "LAST_ACTIVITY_DAYS": last_days if last_days is not None else 1e9,
            "ANY_ACTIVITY": facts["any_activity"],
            "RECENT_DAYS": recent_days,
            "REPO_OWNER": owner or "",
            "REPO_NAME": path.name,
        }
        matched = []
        for rule in policy_ir["rules"]:
            if _evaluate(rule["condition"], context):
                matched.append(rule["id"])
        if not matched:
            continue
        selected.append({
            "name": path.name,
            "remote": remote,
            "owner": owner,
            "repository": f"{owner}/{repository}" if owner and repository else None,
            "planfile": planfile_facts(path),
            "activity": facts,
            "included_by": matched,
        })
    return selected


def render_activity(
    workspace_root: Path,
    identities: tuple[str, ...],
    selected: list[dict[str, Any]],
    *,
    mode: str,
    recent_days: float,
    policy_path: Path,
    policy_sha256: str,
    checker_path: Path,
    checker_sha256: str,
    now: datetime,
) -> dict[str, Any]:
    return {
        "schema": SCHEMA,
        "generated_at": now.isoformat(),
        "workspace_root": str(workspace_root),
        "user": {"identities": list(identities)},
        "selection": {
            "mode": mode,
            "recent_days": recent_days,
            "policy": str(policy_path),
            "policy_sha256": policy_sha256,
            "policy_dsl_check": str(checker_path),
            "policy_dsl_check_sha256": checker_sha256,
        },
        "counts": {"repositories": len(selected)},
        "repos": selected,
    }


def render_onedev(selected: list[dict[str, Any]]) -> dict[str, Any]:
    accounts: dict[str, list[str]] = {}
    for row in selected:
        owner, repository = row.get("owner"), row.get("repository")
        if not owner or not repository:
            continue
        accounts.setdefault(owner, []).append(repository)
    return {
        "schema": ONEDEV_SCHEMA,
        "accounts": {owner: sorted(names) for owner, names in sorted(accounts.items())},
    }


def render_planfile(selected: list[dict[str, Any]], *, mode: str, now: datetime) -> dict[str, Any]:
    return {
        "schema": PLANFILE_SCHEMA,
        "generated_at": now.isoformat(),
        "mode": mode,
        "repositories": [
            {"name": row["name"], "repository": row["repository"], "included_by": row["included_by"]}
            for row in selected
        ],
    }


def _write_output(path: Path, payload: str) -> None:
    if path.is_symlink() or any(parent.is_symlink() for parent in path.parents):
        raise ActivityRegistryError(f"output path is symlinked: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(payload + ("\n" if not payload.endswith("\n") else ""), encoding="utf-8")
    os.chmod(path, 0o644)


def default_policy_checker(root: Path) -> Path:
    configured = os.environ.get("WELLMANIFEST_POLICY_DSL_CHECK")
    if configured:
        return Path(configured)
    candidates = [root / "policy-dsl" / "tests" / "policy_dsl_check.py"]
    current = root
    for _ in range(3):
        current = current.parent
        candidates.append(current / "policy-dsl" / "tests" / "policy_dsl_check.py")
    for candidate in dict.fromkeys(candidates):
        if candidate.is_file() and not candidate.is_symlink():
            return candidate
    return candidates[0]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    root = Path(__file__).resolve().parents[1]
    default_policy = root / "profiles" / "workspace-activity.policy"
    default_checker = default_policy_checker(root)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace_root", nargs="?", default=".", help="Workspace containing direct Git checkouts")
    parser.add_argument("--user", action="append", default=[], help="Git author identity (repeatable)")
    parser.add_argument("--mode", choices=("current", "recent", "all"), default="current")
    parser.add_argument("--recent-days", type=float, default=7.0)
    parser.add_argument("--current-hours", type=float, default=1.0)
    parser.add_argument("--policy", type=Path, default=default_policy)
    parser.add_argument("--policy-dsl-check", type=Path, default=default_checker)
    parser.add_argument("--format", choices=("activity", "onedev", "planfile"), default="activity")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--now")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.recent_days <= 0 or args.current_hours < 0:
            raise ActivityRegistryError("activity windows must be positive")
        now = _parse_instant(args.now, now=None)
        workspace = Path(args.workspace_root).expanduser().resolve()
        if not workspace.is_dir() or workspace.is_symlink():
            raise ActivityRegistryError("workspace root must be an existing non-symlinked directory")
        identities = identity_list(workspace, args.user)
        checker, checker_sha = _load_policy_checker(args.policy_dsl_check)
        policy_ir, policy_sha = _policy_rules(args.policy, checker)
        selected = select_repositories(
            workspace,
            identities,
            mode=args.mode,
            recent_days=args.recent_days,
            current_hours=args.current_hours,
            now=now,
            policy_ir=policy_ir,
        )
        if args.format == "activity":
            payload: dict[str, Any] = render_activity(
                workspace, identities, selected,
                mode=args.mode, recent_days=args.recent_days,
                policy_path=args.policy, policy_sha256=policy_sha,
                checker_path=args.policy_dsl_check, checker_sha256=checker_sha,
                now=now,
            )
        elif args.format == "onedev":
            payload = render_onedev(selected)
        else:
            payload = render_planfile(selected, mode=args.mode, now=now)
        text = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False)
        if args.output:
            _write_output(args.output, text)
        else:
            print(text)
        return 0
    except (ActivityRegistryError, OSError, subprocess.SubprocessError) as error:
        print(f"activity-registry: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
