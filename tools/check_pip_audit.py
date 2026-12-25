"""Gate a full pip-audit report with explicit, expiring risk exceptions."""

import json
import subprocess
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import urlopen

POLICY = Path(__file__).with_name("pip_audit_exceptions.json")
LOCAL_SKIP = "Dependency not found on PyPI and could not be audited: after-certainty (0.0.0)"


def is_published(package: str, version: str) -> bool:
    """Check the official index; only a definitive 404 counts as not published."""
    url = f"https://pypi.org/pypi/{quote(package, safe='')}/{quote(version, safe='')}/json"
    try:
        with urlopen(url, timeout=15) as response:
            if response.status != 200:
                raise ValueError(f"Unexpected PyPI status {response.status}")
            return True
    except HTTPError as exc:
        if exc.code == 404:
            return False
        raise


def string_list(value):
    if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
        raise ValueError("Expected a list of non-empty strings")
    return value


def nonempty_string(value):
    if not isinstance(value, str) or not value:
        raise ValueError("Expected a non-empty string")
    return value


def findings_from(report, exit_code):
    """Fail closed if pip-audit failed or returned incomplete/invalid output."""
    if exit_code not in (0, 1) or not isinstance(report, dict):
        raise ValueError("Unexpected pip-audit status or report")
    dependencies = report["dependencies"]
    if not isinstance(dependencies, list) or not dependencies or report["fixes"] != []:
        raise ValueError("Unexpected pip-audit dependencies or fixes")
    findings = []
    audited = 0
    names = set()
    for dependency in dependencies:
        name = nonempty_string(dependency["name"])
        if name in names:
            raise ValueError(f"Duplicate dependency: {name}")
        names.add(name)
        if "skip_reason" in dependency:
            if name != "after-certainty" or dependency["skip_reason"] != LOCAL_SKIP:
                raise ValueError(f"Unexpected unaudited dependency: {name}")
            continue
        version = nonempty_string(dependency["version"])
        vulnerabilities = dependency["vulns"]
        if not isinstance(vulnerabilities, list):
            raise ValueError(f"Invalid vulnerability list for {name}")
        audited += 1
        for vuln in vulnerabilities:
            identifier = nonempty_string(vuln["id"])
            aliases = string_list(vuln["aliases"])
            fixes = string_list(vuln["fix_versions"])
            findings.append((name, version, identifier, aliases, fixes))
    if not audited or exit_code != int(bool(findings)):
        raise ValueError("Audit report does not agree with the command exit code")
    return findings


def evaluate(report, exit_code, policy, today, published=is_published):
    """Allow only an explicitly reviewed, unchanged vulnerability with no released fix."""
    if not isinstance(policy, list):
        raise ValueError("Exception policy must be a list")
    exceptions = {}
    for entry in policy:
        key = tuple(nonempty_string(entry[field]) for field in ("package", "version", "id"))
        if key in exceptions:
            raise ValueError(f"Duplicate exception: {key}")
        approved = date.fromisoformat(entry["approved_on"])
        expires = date.fromisoformat(entry["expires_on"])
        if approved > today or not 0 < (expires - approved).days <= 30:
            raise ValueError(f"Invalid exception window: {key}")
        nonempty_string(entry["reason"])
        nonempty_string(entry["advisory"])
        nonempty_string(entry["planned_fix"])
        exceptions[key] = (entry, expires)

    blocked, deferred = [], []
    for name, version, identifier, aliases, fixes in findings_from(report, exit_code):
        label = f"{name} {version}: {identifier}"
        matches = [
            exceptions[key]
            for alias in set([identifier, *aliases])
            if (key := (name, version, alias)) in exceptions
        ]
        if len(matches) != 1:
            blocked.append(f"{label}: no unique reviewed exception")
            continue
        entry, expires = matches[0]
        if today >= expires:
            blocked.append(f"{label}: exception expired {expires}")
            continue
        candidates = set([entry["planned_fix"], *fixes])
        if any(published(name, fix) for fix in sorted(candidates)):
            blocked.append(f"{label}: a fix is published; upgrade and remove exception")
            continue
        deferred.append(f"{label}: deferred until a fix ships or {expires} UTC")
    return blocked, deferred


def main():
    try:
        result = subprocess.run(
            [sys.executable, "-m", "pip_audit", "--format=json", "--aliases=on", "--desc=off"],
            check=False,
            stdout=subprocess.PIPE,
            text=True,
        )
        report = json.loads(result.stdout)
        # Never suppress the finding. JSON escaping keeps advisory strings inert in CI logs.
        print(json.dumps(report, indent=2), flush=True)
        blocked, deferred = evaluate(
            report,
            result.returncode,
            json.loads(POLICY.read_text(encoding="utf-8")),
            datetime.now(UTC).date(),
        )
    except (KeyError, TypeError, ValueError, OSError) as exc:
        print(f"Audit gate failed closed: {exc}", file=sys.stderr)
        return 1
    for finding in deferred:
        print(f"DEFERRED: {finding}")
    for finding in blocked:
        print(f"BLOCKED: {finding}", file=sys.stderr)
    return int(bool(blocked))


if __name__ == "__main__":
    raise SystemExit(main())
