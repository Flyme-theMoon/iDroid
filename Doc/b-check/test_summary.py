# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline regression tests for gpu-host logs and trace windows."""

import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import summary


def metrics(second, width, value, threaded=True):
    thread = " 7" if threaded else ""
    return f"{second * 10**9}{thread} rtmetrics" + f" {value}" * width + "\n"


def snapshot(second, counters):
    return f"1970-01-01T00:00:{second:02}Z reims-vgpu: degradation counts: {counters}\n"


class SummaryTests(unittest.TestCase):
    def report(self, log="", trace=None, *, text=False):
        with TemporaryDirectory() as tmp:
            host = Path(tmp) / "host.log"
            host.write_text(log)
            args = ["summary.py", str(host)]
            if trace is not None:
                path = Path(tmp) / "trace"
                path.write_text(trace)
                args.extend(["--trace", str(path)])
            if not text:
                args.append("--json")
            out, err = io.StringIO(), io.StringIO()
            with patch.object(sys, "argv", args), redirect_stdout(out), redirect_stderr(err):
                summary.main()
            self.warnings = err.getvalue()
            return out.getvalue() if text else json.loads(out.getvalue())

    def test_log_lines_yields_before_reading_the_rest(self):
        source = io.StringIO("first\n\nsecond\u2028third\r\nlast")
        with patch.object(Path, "open", return_value=source):
            lines = summary.log_lines(Path("host.log"))
            self.assertEqual(next(lines), "first")
            self.assertEqual(source.tell(), len("first\n"))
            self.assertEqual(list(lines), ["", "second", "third", "last"])
        self.assertTrue(source.closed)

    def test_torn_records_are_skipped_in_both_reports(self):
        damaged = "".join(metrics(2, n, 99) for n in (0, 1, 24, 26, 31, 43))
        trace = metrics(1, 44, 12) + damaged + metrics(3, 46, 15) + "4 7 rtmetrics corrupt"
        result = self.report(trace=trace)["trace"]
        self.assertEqual(result["samples"], 2)
        self.assertEqual(result["invalid_metrics"], 7)
        self.assertEqual(result["delta"]["shared_breakdown_nanos"], 3)
        self.assertIn("skipped 7", self.warnings)
        self.assertIn("skipped 7", self.report(trace=trace, text=True))
        self.assertIsNone(self.report(trace=damaged)["trace"]["delta"])
        self.assertIn("0 rtmetrics", self.warnings)

    def test_only_common_counters_and_separate_maxima(self):
        for widths in [(25, 44), (44, 25), (25, 25)]:
            with self.subTest(widths=widths):
                trace = metrics(1, widths[0], 2, False) + metrics(2, widths[1], 5)
                result = self.report(trace=trace)["trace"]
                self.assertEqual(result["field_count"], 25)
                self.assertEqual(result["delta"]["shared_flushed_bytes"], 3)
                self.assertNotIn("shared_breakdown_nanos", result["delta"])
                self.assertNotIn("first_use_wait_max_nanos", result["delta"])
                self.assertEqual(result["lifetime_max"]["first_use_wait_max_nanos"], 5)
                self.assertIn("breakdown=N/A", self.report(trace=trace, text=True))

    def test_no_interval_without_distinct_timestamps(self):
        for trace in ("", metrics(1, 44, 3), metrics(1, 44, 3) * 2):
            with self.subTest(trace=trace):
                self.assertIsNone(self.report(trace=trace)["trace"]["delta"])
                self.assertTrue(self.warnings)

    def test_wall_clock_alignment_excludes_outside_samples(self):
        host = snapshot(11, "rt-presents 1") + snapshot(12, "rt-presents 3")
        trace = "".join(metrics(i, 44, i) for i in (3, 1, 2, 4))
        missing = self.report(host, trace)["trace"]
        self.assertIsNone(missing["delta"])
        self.assertEqual(missing["unaligned_full_trace"]["delta"]["submissions"], 3)
        self.assertIn("Full trace only", self.report(host, trace, text=True))
        trace += "1000000000 7 rtcounts 10000000000 0\n"
        result = self.report(host, trace)["trace"]
        self.assertEqual(result["aligned_samples"], 2)
        self.assertEqual(result["delta"]["submissions"], 1)
        self.assertEqual(result["duration_s"], 1)

    def test_display_lines_are_approximate_and_do_not_normalize_counters(self):
        frames = "3 frames to the app in 30.72 s (3 presents asked, 2 released, 0 dropped, 0 waits)\n"
        counts = "rt-unsubmitted-ns-most 10000000, rt-presents 1"
        host = snapshot(10, counts) + frames + snapshot(12, counts)
        report = self.report(host)
        display = report["display"]
        self.assertEqual(display["window_mode"], "snapshot_line_filtered")
        self.assertEqual(display["observed_duration_s"], 30.72)
        self.assertEqual(display["unsubmitted_lifetime_max_ms"], 10)
        self.assertEqual(report["snapshot_duration_s"], 2)
        self.assertIsNone(report["per_frame"])
        self.assertNotIn("avg_app_send_fps_over_snapshot_dt", display)
        self.assertIn("straddle", self.report(host, text=True))

    def test_submission_buckets_and_present_delta(self):
        start = snapshot(1, "rt-presents 7, rt-commit-to-scheduled-under-33ms 10")
        buckets = ", ".join(f"{key} 11" for key in summary.COMMIT_TO_SCHEDULED_BUCKETS)
        end = snapshot(3, f"rt-presents 67, rt-commit-to-scheduled-ns 89000000, {buckets}")
        result = self.report(start + end)
        self.assertEqual(result["display"]["commit_to_scheduled_count"], 89)
        self.assertEqual(result["display"]["commit_to_scheduled_avg_ms"], 1)
        self.assertEqual(result["display"]["avg_rt_present_rate_hz"], 30)
        self.assertEqual(result["per_frame"]["count"], 60)

    def test_torn_host_row_cannot_erase_failures_or_end_the_window(self):
        good = snapshot(1, "command-buffers-failed-internal 7, rt-presents 10")
        for damaged in ("rt-presents 11, command-buffers-failed-internal ",
                        "rt-presents 12,", "rt-presents -1", "rt-presents 4, rt-presents 5"):
            log = good + snapshot(2, damaged)
            report = self.report(log)
            self.assertEqual(report["failures"]["full_run_counters"]["command_buffers_failed"], 7)
            self.assertEqual(report["snapshot_lines"], [1, 1])
            self.assertEqual(report["invalid_snapshots"], 1)
            self.assertIn("line 2", self.warnings)
            self.assertIn("skipped damaged", self.report(log, text=True))
        self.assertIsNone(self.report(snapshot(1, "rt-presents "))["coherence"])

    def test_counter_reset_preserves_observed_rises_and_sparse_failures(self):
        log = snapshot(1, "rt-presents 10, command-buffers-failed-timeout 7")
        log += snapshot(2, "rt-presents 20, rt-unsubmitted-ns-most 8000000")
        log += snapshot(3, "rt-presents 2, rt-unsubmitted-ns-most 1000000")
        report = self.report(log)
        self.assertEqual(report["display"]["presents_delta"], 12)
        self.assertEqual(report["display"]["unsubmitted_lifetime_max_ms"], 8)
        self.assertEqual(report["failures"]["full_run_counters"]["command_buffers_failed"], 7)
        self.assertIn("counter reset", self.warnings)
        self.assertTrue(report["warnings"])
        trace = self.report(trace=metrics(1, 44, 10) + metrics(2, 44, 20) + metrics(3, 44, 2))["trace"]
        self.assertEqual(trace["delta"]["submissions"], 12)
        self.assertIn("submissions", trace["reset_fields"])
        self.assertEqual(trace["lifetime_max"]["first_use_wait_max_nanos"], 20)
        self.assertIn("counter reset", self.warnings)

    def test_scan_classification_includes_read_only_transfers(self):
        report = self.report(snapshot(1, "rt-copied-writable-compared-bytes 4096, "
                                       "rt-copied-read-only-copied-bytes 1024, "
                                       "rt-copied-scoped-scans 1, rt-copied-scoped-bytes 4096, "
                                       "rt-copied-whole-drops-scans 1, rt-copied-whole-drops-bytes 1024"))
        self.assertEqual(report["copied"]["unclassified_bytes"], 0)
        self.assertEqual(report["copied"]["classified_bytes"], 5120)

    def test_first_loss_splits_the_log_once_even_with_repeated_losses(self):
        first = "1970-01-01T00:00:02Z GPU was lost at submit"
        host = snapshot(1, "rt-presents 10") + "\n" + first + "\r\n"
        host += snapshot(3, "rt-presents 12, command-buffers-failed-internal 1")
        host += "1970-01-01T00:00:04Z GPU was lost at wait\n"
        host += snapshot(5, "rt-presents 13, command-buffers-failed-internal 3").rstrip()
        result = self.report(host)
        failures = result["failures"]
        self.assertEqual(failures["device_lost_events"], 2)
        self.assertEqual(failures["first_loss_line"], 3)
        self.assertEqual(failures["first_loss_ts"], "1970-01-01T00:00:02Z")
        self.assertEqual(failures["first_excerpt"], first)
        self.assertEqual(result["snapshot_lines"], [1, 1])
        self.assertEqual(result["post_loss"]["snapshot_lines"], [4, 6])
        self.assertEqual(failures["full_run_counters"]["command_buffers_failed"], 3)
        self.assertEqual(result["post_loss"]["failures"]["command_buffers_failed"], 2)

    def test_post_loss_failures_are_not_steady_state(self):
        host = "1970-01-01T00:00:01Z GPU was lost at submit\n"
        host += snapshot(2, "command-buffers-failed-internal 1027, command-buffers-failed-timeout 1")
        result = self.report(host)
        self.assertEqual(result["failures"]["full_run_counters"]["command_buffers_failed"], 1028)
        self.assertIsNone(result["coherence"])
        self.assertIsNone(result["per_frame"])


if __name__ == "__main__":
    unittest.main()
