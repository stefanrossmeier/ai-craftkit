import contextlib
import io
import json
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from repo_review import diagnostics as obs


class DiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_memory_limit_and_oom_counters_are_recorded(self):
        files = {
            "/proc/self/cgroup": "0::/fixture\n",
            "/proc/meminfo": "MemAvailable: 100 kB\nSwapFree: 0 kB\n",
            "/sys/fs/cgroup/fixture/memory.current": "99\n",
            "/sys/fs/cgroup/fixture/memory.max": "100\n",
            "/sys/fs/cgroup/fixture/memory.events": "oom 1\noom_kill 1\n",
        }
        with patch.object(
            obs.Path, "read_text", autospec=True, side_effect=lambda p: files[str(p)]
        ):
            snapshot = obs.resources()
        self.assertEqual(snapshot["cgroup_memory"]["memory.max"], "100")
        self.assertIn("oom_kill 1", snapshot["cgroup_memory"]["memory.events"])

    def test_command_evidence_is_correlated_private_and_not_in_json(self):
        with obs.session(self.root, "test", "logical-run") as recorder:
            obs.checkpoint("release_publish")
            with self.assertRaises(subprocess.CalledProcessError) as caught:
                obs.run(
                    [
                        sys.executable,
                        "-c",
                        'import sys; print("SECRET_STDOUT"); '
                        'sys.stderr.write("HTTP 403 SECRET_STDERR"); sys.exit(23)',
                    ],
                    capture_output=True,
                    check=True,
                )
        incident = self.root / "incidents" / caught.exception.diagnostic_id
        data = json.loads((incident / "incident.json").read_text())
        self.assertEqual(data["stage"], "release_publish")
        self.assertEqual(data["returncode"], 23)
        self.assertEqual(data["http_status"], 403)
        self.assertEqual(data["run_id"], recorder.id)
        self.assertEqual(data["correlation"], "logical-run")
        self.assertIn("SECRET_STDERR", (incident / "stderr.log").read_text())
        for path in self.root.rglob("*"):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o700 if path.is_dir() else 0o600)
            if path.suffix in (".json", ".jsonl"):
                self.assertNotIn("SECRET_", path.read_text())

    def test_timeout_and_missing_executable_preserve_original_error(self):
        with obs.session(self.root, "test"):
            with self.assertRaises(subprocess.TimeoutExpired) as caught:
                obs.run(
                    [
                        sys.executable,
                        "-c",
                        'import time; print("partial output", flush=True); time.sleep(10)',
                    ],
                    capture_output=True,
                    timeout=0.3,
                )
            first = self.root / "incidents" / caught.exception.diagnostic_id
            self.assertIn("partial output", (first / "stdout.log").read_text())
            with self.assertRaises(FileNotFoundError) as missing:
                obs.run([str(self.root / "missing-executable")], capture_output=True)
            data = json.loads(
                (
                    self.root / "incidents" / missing.exception.diagnostic_id / "incident.json"
                ).read_text()
            )
            self.assertEqual(data["errno"], 2)

    def test_subprocess_tracebacks_do_not_store_argv(self):
        with obs.session(self.root, "test"):
            with self.assertRaises(subprocess.CalledProcessError) as caught:
                obs.run(
                    [sys.executable, "-c", "raise SystemExit(19)", "SECRET_ARGV_VALUE"],
                    capture_output=True,
                    check=True,
                )
        folder = self.root / "incidents" / caught.exception.diagnostic_id
        for path in folder.iterdir():
            self.assertNotIn("SECRET_ARGV_VALUE", path.read_text())
        self.assertIn("argv omitted", (folder / "exception.log").read_text())

    def test_evidence_and_retention_are_bounded_without_deleting_unowned_data(self):
        (self.root / "incidents/unowned").mkdir(parents=True)
        with patch.object(obs, "KEEP_RUNS", 2), patch.object(obs, "KEEP_INCIDENTS", 2):
            for _ in range(5):
                with obs.session(self.root, "test"):
                    reference = obs.failure("fixture", stderr=b"x" * (obs.RAW_LIMIT + 50))
                    folder = self.root / "incidents" / reference
                    self.assertEqual((folder / "stderr.log").stat().st_size, obs.RAW_LIMIT)
                    self.assertTrue(
                        json.loads((folder / "incident.json").read_text())["evidence"]["stderr"][
                            "tail_truncated"
                        ]
                    )
                time.sleep(0.002)
        self.assertEqual(len(list((self.root / "runs").glob("test-*.jsonl"))), 2)
        self.assertEqual(
            len([p for p in (self.root / "incidents").iterdir() if obs.IDENTITY.fullmatch(p.name)]),
            2,
        )
        self.assertTrue((self.root / "incidents/unowned").exists())

    def test_unavailable_diagnostics_do_not_mask_the_real_operation(self):
        output = io.StringIO()
        with patch.object(obs, "Recorder", side_effect=OSError("SECRET_DIAGNOSTIC_ERROR")):
            with contextlib.redirect_stderr(output), obs.session(self.root, "test"):
                with self.assertRaises(subprocess.CalledProcessError) as caught:
                    obs.run([sys.executable, "-c", "raise SystemExit(17)"], check=True)
        self.assertEqual(caught.exception.returncode, 17)
        self.assertNotIn("SECRET_DIAGNOSTIC_ERROR", output.getvalue())
        self.assertIsNone(obs.CURRENT.get())

    def test_stage_marker_survives_without_finish_event(self):
        with obs.session(self.root, "test") as recorder:
            obs.checkpoint("native_archive", attempt=2)
            marker = json.loads((self.root / "active-test.json").read_text())
            self.assertEqual(marker["stage"], "native_archive")
            self.assertEqual(marker["run_id"], recorder.id)
            self.assertEqual(marker["event"], "checkpoint")


if __name__ == "__main__":
    unittest.main()
