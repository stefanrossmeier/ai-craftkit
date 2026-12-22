"""Synthetic auditor regressions; no network, package installs or target imports."""

import base64
import csv
import hashlib
import io
import json
import tempfile
import unittest
import urllib.error
import zipfile
from pathlib import Path
from unittest.mock import patch

import audit_lock


def wheel(root, *, tamper=False, ambiguous=False):
    members = {
        "sample.py": b"safe fixture\n",
        "sample/vendor/tool-1.dist-info/RECORD": b"nested record\n",
    }
    rows = []
    for name, body in members.items():
        encoded = base64.urlsafe_b64encode(hashlib.sha256(body).digest()).rstrip(b"=")
        rows.append([name, "sha256=" + encoded.decode(), str(len(body))])
    rows.append(["sample-1.dist-info/RECORD", "", ""])
    record = io.StringIO()
    csv.writer(record).writerows(rows)
    members["sample-1.dist-info/RECORD"] = record.getvalue().encode()
    if tamper:
        members["sample.py"] = b"changed fixture\n"
    if ambiguous:
        members["other-1.dist-info/RECORD"] = b""
    path = root / "sample-1-py3-none-any.whl"
    with zipfile.ZipFile(path, "w") as archive:
        for name, body in members.items():
            archive.writestr(name, body)
    return {
        "url": "https://example.invalid/" + path.name,
        "hash": "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest(),
    }


class SecurityAuditTests(unittest.TestCase):
    def test_severity_policy_retains_lower_findings_and_blocks_uncertainty(self):
        item = {
            "known_compromised": False,
            "wheels": [],
            "osv": [{"id": "SYNTHETIC"}],
            "pypi_vulnerabilities": [],
        }
        for severity in ("LOW", "MEDIUM", "MODERATE"):
            with self.subTest(severity=severity):
                metadata = {"SYNTHETIC": {"severity": severity}}
                self.assertFalse(audit_lock.package_blocks(item, metadata, "high"))
                self.assertTrue(audit_lock.package_blocks(item, metadata, "any"))
        for severity in ("HIGH", "CRITICAL", "UNKNOWN"):
            with self.subTest(severity=severity):
                metadata = {"SYNTHETIC": {"severity": severity}}
                self.assertTrue(audit_lock.package_blocks(item, metadata, "high"))
        self.assertTrue(audit_lock.package_blocks(item, {}, "high"))
        self.assertEqual(item["osv"], [{"id": "SYNTHETIC"}])

    def test_compromise_and_unreviewed_hooks_block_without_advisories(self):
        item = {"known_compromised": True, "wheels": [], "osv": [], "pypi_vulnerabilities": []}
        self.assertTrue(audit_lock.package_blocks(item, {}, "high"))
        item["known_compromised"] = False
        item["wheels"] = [{"install_hooks": [{"reviewed_dev_only": False}]}]
        self.assertTrue(audit_lock.package_blocks(item, {}, "high"))

    def test_nested_vendor_record_does_not_hide_wheel_integrity(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.assertTrue(audit_lock.inspect_wheel(wheel(root), root)["record_verified"])

    def test_archive_hash_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            artifact = wheel(root)
            artifact["hash"] = "sha256:" + "0" * 64
            with self.assertRaisesRegex(ValueError, "wheel hash mismatch"):
                audit_lock.inspect_wheel(artifact, root)

    def test_record_tampering_fails_even_with_matching_archive_hash(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with self.assertRaisesRegex(ValueError, "RECORD mismatch"):
                audit_lock.inspect_wheel(wheel(root, tamper=True), root)

    def test_ambiguous_distribution_records_fail(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with self.assertRaisesRegex(ValueError, "RECORD missing/ambiguous"):
                audit_lock.inspect_wheel(wheel(root, ambiguous=True), root)

    def test_transient_network_failure_has_bounded_retries(self):
        errors = [urllib.error.URLError("synthetic outage") for _ in range(3)]
        with patch.object(audit_lock.urllib.request, "urlopen", side_effect=errors) as fetch:
            with patch.object(audit_lock.time, "sleep") as sleep:
                with self.assertRaises(urllib.error.URLError):
                    audit_lock.open_with_retry("https://example.invalid", timeout=1)
        self.assertEqual(fetch.call_count, 3)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [1, 2])

    def test_collection_error_is_reported_and_cannot_pass(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            lock, output = root / "uv.lock", root / "report.json"
            lock.write_text(
                '[[package]]\nname="sample"\nversion="1"\n'
                'source={registry="https://pypi.org/simple"}\n'
            )
            argv = [
                "audit_lock.py", "--lock", str(lock), "--cache", str(root / "wheels"),
                "--output", str(output), "--advisory-threshold", "high",
            ]
            with patch("sys.argv", argv), patch.dict("os.environ", {"GITHUB_STEP_SUMMARY": ""}):
                with patch.object(audit_lock, "fetch_json", return_value={"results": [{}]}):
                    with patch.object(audit_lock, "review", side_effect=ValueError("bad wheel")):
                        self.assertEqual(audit_lock.main(), 1)
            report = json.loads(output.read_text())
            self.assertEqual(report["status"], "incomplete")
            self.assertFalse(report["target_code_executed"])
            self.assertEqual(report["collection_errors"][0]["message"], "bad wheel")

    def test_incomplete_advisory_response_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            lock = root / "uv.lock"
            lock.write_text(
                '[[package]]\nname="sample"\nversion="1"\n'
                'source={registry="https://pypi.org/simple"}\n'
            )
            argv = [
                "audit_lock.py", "--lock", str(lock), "--cache", str(root / "wheels"),
                "--output", str(root / "report.json"),
            ]
            with patch("sys.argv", argv):
                with patch.object(audit_lock, "fetch_json", return_value={"results": []}):
                    with self.assertRaisesRegex(ValueError, "Incomplete OSV response"):
                        audit_lock.main()


if __name__ == "__main__":
    unittest.main()
