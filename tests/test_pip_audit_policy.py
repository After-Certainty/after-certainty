import copy
import unittest
from datetime import date
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

from tools.check_pip_audit import LOCAL_SKIP, evaluate, findings_from, is_published

TODAY = date(2026, 12, 25)
POLICY = [
    {
        "package": "pillow",
        "version": "13.0.0",
        "id": "CVE-2026-137940",
        "approved_on": "2026-12-25",
        "expires_on": "2027-01-08",
        "planned_fix": "13.1.0",
        "advisory": "https://github.com/advisories/GHSA-rr9w-vmjp-9cg9",
        "reason": "Existing dependency; no published fix.",
    }
]


def report(*vulns, name="pillow", version="13.0.0"):
    return {
        "dependencies": [
            {"name": "after-certainty", "skip_reason": LOCAL_SKIP},
            {"name": name, "version": version, "vulns": list(vulns)},
        ],
        "fixes": [],
    }


def vuln(identifier="CVE-2026-137940", aliases=None, fixes=None):
    return {"id": identifier, "aliases": aliases or [], "fix_versions": fixes or []}


class AuditPolicyTests(unittest.TestCase):
    def test_clean_passes(self):
        self.assertEqual(evaluate(report(), 0, POLICY, TODAY), ([], []))

    def test_known_unfixed_exception_is_visible(self):
        published = Mock(return_value=False)
        blocked, deferred = evaluate(report(vuln()), 1, POLICY, TODAY, published)
        self.assertFalse(blocked)
        self.assertIn("CVE-2026-137940", deferred[0])
        published.assert_called_once_with("pillow", "13.1.0")

    def test_alias_matches_same_advisory(self):
        result = evaluate(
            report(vuln("GHSA-rr9w-vmjp-9cg9", ["CVE-2026-137940"])),
            1,
            POLICY,
            TODAY,
            lambda *_: False,
        )
        self.assertFalse(result[0])
        self.assertEqual(len(result[1]), 1)

    def test_unreviewed_vulnerability_blocks_even_without_fix(self):
        blocked, deferred = evaluate(
            report(vuln(), vuln("CVE-2026-99999")), 1, POLICY, TODAY, lambda *_: False
        )
        self.assertIn("CVE-2026-99999", blocked[0])
        self.assertEqual(len(deferred), 1)

    def test_version_and_package_are_exact(self):
        for candidate in (
            report(vuln(), version="12.3.0"),
            report(vuln(), name="other-package"),
        ):
            with self.subTest(candidate=candidate):
                self.assertTrue(evaluate(candidate, 1, POLICY, TODAY, lambda *_: False)[0])

    def test_expired_exception_blocks(self):
        blocked, deferred = evaluate(report(vuln()), 1, POLICY, date(2027, 1, 8), lambda *_: False)
        self.assertIn("expired", blocked[0])
        self.assertFalse(deferred)

    def test_published_planned_fix_blocks_even_if_audit_feed_lags(self):
        blocked, deferred = evaluate(
            report(vuln()), 1, POLICY, TODAY, lambda _, version: version == "13.1.0"
        )
        self.assertIn("published", blocked[0])
        self.assertFalse(deferred)

    def test_published_alternate_fix_blocks(self):
        blocked, deferred = evaluate(
            report(vuln(fixes=["13.0.1"])),
            1,
            POLICY,
            TODAY,
            lambda _, version: version == "13.0.1",
        )
        self.assertIn("published", blocked[0])
        self.assertFalse(deferred)

    def test_anticipated_but_unpublished_fix_does_not_block(self):
        blocked, deferred = evaluate(
            report(vuln(fixes=["13.1.0"])), 1, POLICY, TODAY, lambda *_: False
        )
        self.assertFalse(blocked)
        self.assertTrue(deferred)

    def test_unexpected_skip_fails_closed(self):
        bad = report()
        bad["dependencies"].append({"name": "other", "skip_reason": "timeout"})
        with self.assertRaises(ValueError):
            findings_from(bad, 0)

    def test_audit_error_or_incomplete_report_fails_closed(self):
        for candidate, code in (
            (report(), 1),
            (report(vuln()), 0),
            (report(vuln()), 2),
            ({"dependencies": [], "fixes": []}, 0),
        ):
            with self.subTest(candidate=candidate, code=code), self.assertRaises(ValueError):
                findings_from(candidate, code)

    def test_bad_policy_fails_closed(self):
        policy = copy.deepcopy(POLICY)
        policy[0]["expires_on"] = "2027-03-01"
        with self.assertRaises(ValueError):
            evaluate(report(vuln()), 1, policy, TODAY)

    @patch("tools.check_pip_audit.urlopen")
    def test_only_registry_404_counts_as_unpublished(self, opener):
        opener.side_effect = HTTPError("https://pypi.org", 404, "Not Found", {}, None)
        self.assertFalse(is_published("pillow", "13.1.0"))
        opener.side_effect = URLError("network unavailable")
        with self.assertRaises(URLError):
            is_published("pillow", "13.1.0")
        opener.side_effect = None
        opener.return_value.__enter__.return_value.status = 200
        self.assertTrue(is_published("pillow", "13.1.0"))


if __name__ == "__main__":
    unittest.main()
