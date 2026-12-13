#!/usr/bin/env bash
# Deterministic Cursor identity-inspection contract for PADE v0.4.3.
# Checks source only. Does not mint credentials or contact the broker.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

failures=0

fail() {
  echo "FAIL: $*" >&2
  failures=$((failures + 1))
}

pass() {
  echo "PASS: $*"
}

require_cursor_identity() {
  local rel="$1"
  if [[ ! -f "$rel" ]]; then
    fail "missing $rel"
    return
  fi
  if grep -Eq 'pade identity --audience' "$rel"; then
    fail "$rel still inspects identity without --provider cursor"
    return
  fi
  if grep -Eq 'pade identity --provider cursor --audience' "$rel"; then
    pass "$rel pins Cursor identity inspection"
  else
    fail "$rel is missing pade identity --provider cursor --audience"
  fi
}

require_cursor_identity "scripts/pade-smoke.sh"
require_cursor_identity "docs/pade-cloud-agent.md"
require_cursor_identity "apps/site/.cursor/skills/ga-trends/SKILL.md"
require_cursor_identity "apps/site/.cursor/skills/vercel-diagnostics/SKILL.md"
require_cursor_identity "apps/site/.cursor/skills/reader-analytics/SKILL.md"

if grep -Eq '^[[:space:]]*identity:' .pade/agent-bindings.yaml; then
  fail "Cursor Cloud bindings must continue to omit broker.identity"
else
  pass "Cursor Cloud bindings omit broker.identity"
fi

if ((failures > 0)); then
  echo "pade-identity-contract: FAILED (${failures})" >&2
  exit 1
fi

echo "pade-identity-contract: OK"
