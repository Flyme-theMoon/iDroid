# SPDX-License-Identifier: GPL-3.0-or-later
"""Summarize one gpu-host log (and optional reims-vgpu rtmetrics trace).

Separates analysis into three distinct groups:
1. Pre-loss steady-state performance (counters, display, hints, aligned trace),
   reporting N/A / null whenever no valid pre-loss counter snapshot exists.
2. Full-run observable failure & device-loss summary (never discarding failures
   that only appear in post-loss counter snapshots).
3. Post-loss / recovery phase statistics when a device loss occurred.

Filters untimestamped display/hint windows by log line and aligns `rtmetrics`
to the snapshot interval when `rtcounts` wall clocks are present. Sums all
nine `rt-commit-to-scheduled-*` latency buckets, and distinguishes host-to-app
frame send interval from physical screen presentation interval.
"""

import argparse
import bisect
import json
import re
import sys
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path

LEGACY_PREFIXES = (
    "rt-import",
    "rt-copied-",
    "rt-shared-",
    "rt-shape-",
    "rt-fills-",
    "rt-downloads-",
    "rt-surface-cache-",
    "rt-idle-",
    "rt-private-",
    "rt-unsubmitted-",
    "rt-held-",
    "rt-texture-block-",
)

# Exact nine buckets from reims-vgpu-vulkan/src/rt_platform/device.rs::COMMIT_TO_SCHEDULED_CODES.
COMMIT_TO_SCHEDULED_BUCKETS = (
    "rt-commit-to-scheduled-under-33ms",
    "rt-commit-to-scheduled-33-66ms",
    "rt-commit-to-scheduled-66-131ms",
    "rt-commit-to-scheduled-131-262ms",
    "rt-commit-to-scheduled-262-524ms",
    "rt-commit-to-scheduled-524-1049ms",
    "rt-commit-to-scheduled-1049-2097ms",
    "rt-commit-to-scheduled-2097-4194ms",
    "rt-commit-to-scheduled-4194ms-up",
)

RTMETRICS_FIELDS = [
    "first_use_waits",
    "first_use_wait_nanos",
    "first_use_wait_max_nanos",
    "commit_lock_wait_nanos",
    "commit_lock_wait_max_nanos",
    "submit_infos",
    "submissions",
    "pipelines_created",
    "translations",
    "translations_loaded",
    "submissions_during_frees",
    "maker_memory_calls",
    "maker_yields",
    "finished_pipelines",
    "finished_pipeline_nanos",
    "first_use_unfinished_waits",
    "first_use_unfinished_wait_nanos",
    "first_use_unfinished_wait_max_nanos",
    "shared_flush_nanos",
    "shared_invalidate_nanos",
    "shared_flushes",
    "shared_flushed_bytes",
    "shared_invalidates",
    "shared_invalidated_bytes",
    "shared_coherence_failures",
    "shared_reach_flushed_bytes",
    "shared_retire_flushed_bytes",
    "shared_event_flushed_bytes",
    "shared_staging_flushed_bytes",
    "shared_flush_other_bytes",
    "shared_flush_copied_bytes",
    "shared_flush_heap_bytes",
    "shared_flush_surface_staging_bytes",
    "shared_flush_runtime_staging_bytes",
    "shared_flush_overlap_bytes",
    "shared_invalidate_other_bytes",
    "shared_invalidate_copied_bytes",
    "shared_invalidate_heap_bytes",
    "shared_invalidate_surface_staging_bytes",
    "shared_invalidate_runtime_staging_bytes",
    "shared_invalidate_overlap_bytes",
    "shared_pure_declared_heap_flush_delta_bytes",
    "shared_pure_declared_heap_invalidate_delta_bytes",
    "shared_breakdown_nanos",
]

TS_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z)\b")
DISPLAY_RE = re.compile(
    r"(\d+) frames to the app in ([\d.]+) s \((\d+) presents asked, "
    r"(\d+) released, (\d+) dropped, (\d+) waits"
)
HINT_RE = re.compile(
    r"took ([\d.]+) ms from swap to picture at the median \(longest ([\d.]+)"
)
TIMEOUT_RE = re.compile(r"(\d+) presents timed out waiting for the window's draw")
ZERO_FRAME_RE = re.compile(r"0 frames drawn in ([\d.]+) s")
REFRESH_RE = re.compile(r"live refresh ([.0-9]+) Hz")


def log_lines(path: Path) -> Iterator[str]:
    """Stream large captures while preserving splitlines() boundaries and line numbers."""
    with path.open(errors="replace") as source:
        for line in source:
            yield from line.splitlines()


def parse_ts(line: str) -> datetime | None:
    m = TS_RE.match(line)
    if not m:
        return None
    raw = m.group(1)
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def dt_to_unix_ns(ts: datetime | None) -> int | None:
    if ts is None:
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    # Preserve microsecond precision without float drift.
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    delta = ts - epoch
    return (delta.days * 86400 + delta.seconds) * 1_000_000_000 + delta.microseconds * 1_000


def parse_counts_line(line: str) -> dict[str, int]:
    """A damaged row must never become the endpoint of a performance interval."""
    out: dict[str, int] = {}
    for item in line.split("degradation counts:", 1)[1].split(","):
        parts = item.split()
        if len(parts) != 2 or not parts[1].isascii() or not parts[1].isdecimal():
            raise ValueError("incomplete or invalid counter")
        key, raw = parts
        if key in out or len(raw) > 20 or int(raw) >= 2**64:
            raise ValueError("duplicate or invalid counter")
        out[key] = int(raw)
    return out


def counter_rise(previous: int, current: int) -> int:
    """After a reset only the new value is observable. The interval is a lower bound."""
    return current - previous if current >= previous else current


def cumulative_snapshot(
    row: dict[str, int], previous: dict[str, int], totals: dict[str, int], warnings: list[str], line: int
) -> dict[str, int]:
    """Keep sparse counters across snapshots. Never turn a missing failure into zero."""
    reset = []
    for key, value in row.items():
        old = previous.get(key, 0)
        if "-most" in key or key.endswith("-max-ns"):
            totals[key] = max(totals.get(key, 0), value)
        else:
            if value < old:
                reset.append(key)
            totals[key] = totals.get(key, 0) + counter_rise(old, value)
        previous[key] = value
    if reset:
        warnings.append(
            f"line {line}: possible counter reset ({len(reset)} fields, e.g. {reset[0]}), "
            "summing observed increments across resets"
        )
    return totals.copy()


def delta_counts(first: dict[str, int], last: dict[str, int]) -> dict[str, int]:
    return {
        key: value if "-most" in key or key.endswith("-max-ns") else value - first.get(key, 0)
        for key, value in last.items()
    }


def fmt_mib(b: int | None) -> str:
    return "N/A" if b is None else f"{b / (1024 * 1024):.2f} MiB"


def fmt_ms(ns: int | None) -> str:
    return "N/A" if ns is None else f"{ns / 1e6:.2f} ms"


def pct(num: float | None, den: float | None) -> str:
    if num is None or den is None or den <= 0:
        return "N/A"
    return f"{100.0 * num / den:.2f}%"


def summarize_coherence(c: dict[str, int]) -> dict:
    total_flush = c.get("rt-shared-flushed-bytes", 0)
    total_inv = c.get("rt-shared-invalidated-bytes", 0)
    flush_ns = c.get("rt-shared-flush-ns", 0)
    inv_ns = c.get("rt-shared-invalidate-ns", 0)
    breakdown_ns = c.get("rt-shared-breakdown-ns", 0)

    stages = {
        "reach": c.get("rt-shared-reach-flushed-bytes", 0),
        "retire": c.get("rt-shared-retire-flushed-bytes", 0),
        "event": c.get("rt-shared-event-flushed-bytes", 0),
        "staging": c.get("rt-shared-staging-flushed-bytes", 0),
    }
    has_stages = any(
        k in c
        for k in (
            "rt-shared-reach-flushed-bytes",
            "rt-shared-retire-flushed-bytes",
            "rt-shared-event-flushed-bytes",
            "rt-shared-staging-flushed-bytes",
        )
    )
    stage_sum = sum(stages.values())
    stage_diff = total_flush - stage_sum

    flush_sources = {
        "copied": c.get("rt-shared-flush-copied-bytes", 0),
        "heap": c.get("rt-shared-flush-heap-bytes", 0),
        "surface_staging": c.get("rt-shared-flush-surface-staging-bytes", 0),
        "runtime_staging": c.get("rt-shared-flush-runtime-staging-bytes", 0),
        "other": c.get("rt-shared-flush-other-bytes", 0),
    }
    flush_overlap = c.get("rt-shared-flush-overlap-bytes", 0)
    has_flush_src = any(
        f"rt-shared-flush-{k.replace('_', '-')}-bytes" in c for k in flush_sources
    )
    flush_reconciled = sum(flush_sources.values()) - flush_overlap
    flush_src_diff = total_flush - flush_reconciled

    inv_sources = {
        "copied": c.get("rt-shared-invalidate-copied-bytes", 0),
        "heap": c.get("rt-shared-invalidate-heap-bytes", 0),
        "surface_staging": c.get("rt-shared-invalidate-surface-staging-bytes", 0),
        "runtime_staging": c.get("rt-shared-invalidate-runtime-staging-bytes", 0),
        "other": c.get("rt-shared-invalidate-other-bytes", 0),
    }
    inv_overlap = c.get("rt-shared-invalidate-overlap-bytes", 0)
    has_inv_src = any(
        f"rt-shared-invalidate-{k.replace('_', '-')}-bytes" in c for k in inv_sources
    )
    inv_reconciled = sum(inv_sources.values()) - inv_overlap
    inv_src_diff = total_inv - inv_reconciled

    return {
        "total_flush_bytes": total_flush,
        "total_invalidate_bytes": total_inv,
        "flushes": c.get("rt-shared-flushes", 0),
        "invalidates": c.get("rt-shared-invalidates", 0),
        "flush_ns": flush_ns,
        "invalidate_ns": inv_ns,
        "coherence_failures": c.get("rt-shared-coherence-failures", 0),
        "has_stages": has_stages,
        "stages": stages,
        "stage_sum": stage_sum,
        "stage_unclassified_bytes": stage_diff,
        "has_flush_sources": has_flush_src,
        "flush_sources": flush_sources,
        "flush_overlap_bytes": flush_overlap,
        "flush_reconciled_bytes": flush_reconciled,
        "flush_unclassified_bytes": flush_src_diff,
        "has_invalidate_sources": has_inv_src,
        "invalidate_sources": inv_sources,
        "invalidate_overlap_bytes": inv_overlap,
        "invalidate_reconciled_bytes": inv_reconciled,
        "invalidate_unclassified_bytes": inv_src_diff,
        "pure_declared_heap_flush_delta_bytes": c.get(
            "rt-shared-pure-declared-heap-flush-delta-bytes", 0
        ),
        "pure_declared_heap_invalidate_delta_bytes": c.get(
            "rt-shared-pure-declared-heap-invalidate-delta-bytes", 0
        ),
        "breakdown_ns": breakdown_ns,
    }


def extract_failure_counts(c: dict[str, int] | None) -> dict | None:
    if c is None:
        return None
    by_kind = {
        k.removeprefix("command-buffers-failed-"): v
        for k, v in sorted(c.items())
        if k.startswith("command-buffers-failed-")
    }
    return {
        "command_buffers_failed": sum(by_kind.values()),
        "command_buffers_failed_by_kind": by_kind,
        "rt_device_lost": c.get("rt-device-lost", 0),
        "rt_device_lost_in_flight": c.get("rt-device-lost-in-flight", 0),
        "surface_copy_refused": c.get("surface-copy-refused", 0),
        "shared_coherence_failures": c.get("rt-shared-coherence-failures", 0),
        "decode_refused": c.get("decode-refused", 0),
        "rt_refused_vulkan": c.get("rt-refused-vulkan", 0),
    }


def trace_window(samples: list[dict]) -> dict:
    """Report counters common to the endpoints. High-water marks span the device lifetime."""
    if not samples:
        return {"samples": 0, "duration_s": None, "delta": None, "lifetime_max": {}, "reset_fields": []}
    first, last = samples[0], samples[-1]
    maxima = {
        key: max(row[key] for row in samples if key in row)
        for key in last if key.endswith("_max_nanos")
    }
    resets = set()
    diff = None
    duration = None
    if last["ts_ns"] > first["ts_ns"]:
        duration = round((last["ts_ns"] - first["ts_ns"]) / 1e9, 3)
        diff = {k: 0 for k in RTMETRICS_FIELDS if k in first and k in last and k not in maxima}
        previous = first.copy()
        for row in samples[1:]:
            for key in diff:
                if key not in row:
                    continue
                if row[key] < previous[key]:
                    resets.add(key)
                diff[key] += counter_rise(previous[key], row[key])
                previous[key] = row[key]
    return {
        "samples": len(samples), "duration_s": duration, "delta": diff,
        "lifetime_max": maxima, "reset_fields": sorted(resets),
    }


def summarize_trace(
    trace_path: Path,
    window_start_ns: int | None = None,
    window_end_ns: int | None = None,
    window_label: str = "full_trace",
) -> dict:
    """Parse a reims-vgpu trace (`<ns> <thread> <kind> <vals...>`) or legacy synthetic
    trace (`<ns> <kind> <vals...>`) and align `rtmetrics` to the host log window when
    `rtcounts` wall-clock timestamps are present.
    """
    samples: list[dict] = []
    wall_by_mono: dict[int, int] = {}
    wall_pairs: list[tuple[int, int]] = []
    formats_seen: set[str] = set()
    invalid_metrics = 0

    for line in log_lines(trace_path):
        if "rtmetrics" not in line and "rtcounts" not in line:
            continue
        parts = line.split()

        kind = None
        ts_ns = None
        val_tokens = None
        fmt = None

        # Real reims-vgpu trace format (trace.rs:195): `<ns> <thread> <kind> <values...>`
        if len(parts) >= 3 and parts[2] in ("rtmetrics", "rtcounts"):
            try:
                ts_ns = int(parts[0])
                int(parts[1])  # thread id
                kind = parts[2]
                val_tokens = parts[3:]
                fmt = "reims_vgpu_threaded"
            except ValueError:
                kind = None
        # Legacy synthetic format: `<ns> <kind> <values...>`
        if kind is None and len(parts) >= 2 and parts[1] in ("rtmetrics", "rtcounts"):
            try:
                ts_ns = int(parts[0])
                kind = parts[1]
                val_tokens = parts[2:]
                fmt = "synthetic_no_thread"
            except ValueError:
                kind = None

        if kind is None or ts_ns is None or val_tokens is None:
            if "rtmetrics" in parts[1:3]:
                invalid_metrics += 1
            continue

        try:
            vals = [int(x) for x in val_tokens]
        except ValueError:
            invalid_metrics += int(kind == "rtmetrics")
            continue
        if kind == "rtcounts":
            if not vals or vals[0] <= 0:
                continue
            wall_by_mono[ts_ns] = vals[0]
            wall_pairs.append((ts_ns, vals[0]))
        else:
            # The legacy schema ends at coherence_failures. Newer versions append
            # whole groups after the 44 known fields. Never pad a torn row with zeros.
            if (len(vals) != 25 and len(vals) < len(RTMETRICS_FIELDS)) or any(v < 0 for v in vals):
                invalid_metrics += 1
                continue
            samples.append({"ts_ns": ts_ns, **dict(zip(RTMETRICS_FIELDS, vals))})
        if fmt:
            formats_seen.add(fmt)

    # Attach wall-clock timestamps from paired `rtcounts` (exact mono match or nearest offset).
    wall_pairs.sort()
    has_wall = bool(wall_pairs)
    if has_wall:
        mono_keys = [p[0] for p in wall_pairs]

        for row in samples:
            t = row["ts_ns"]
            if t in wall_by_mono:
                row["_wall_ns"] = wall_by_mono[t]
            else:
                idx = bisect.bisect_left(mono_keys, t)
                if idx == 0:
                    m0, w0 = wall_pairs[0]
                elif idx >= len(wall_pairs):
                    m0, w0 = wall_pairs[-1]
                else:
                    before = wall_pairs[idx - 1]
                    after = wall_pairs[idx]
                    m0, w0 = before if (t - before[0]) <= (after[0] - t) else after
                row["_wall_ns"] = w0 + (t - m0)

    samples.sort(key=lambda row: row["ts_ns"])
    warnings = []
    if invalid_metrics:
        warnings.append(f"skipped {invalid_metrics} incomplete or invalid rtmetrics records")
    wants_align = window_start_ns is not None or window_end_ns is not None
    aligned = []
    if not samples:
        alignment = "empty"
        warnings.append("0 rtmetrics records were parsed")
    elif not wants_align:
        alignment = "full_trace"
        aligned = samples
    elif not has_wall:
        alignment = "unaligned_no_rtcounts"
        warnings.append(f"no rtcounts wall clocks for host {window_label}")
    else:
        aligned = [
            row for row in samples
            if (window_start_ns is None or row["_wall_ns"] >= window_start_ns)
            and (window_end_ns is None or row["_wall_ns"] <= window_end_ns)
        ]
        alignment = f"wall_clock_{window_label}" if aligned else f"no_overlap_with_{window_label}"

    window = trace_window(aligned)
    if window["reset_fields"]:
        warnings.append("possible rtmetrics counter reset, summing observed increments across resets")
    if samples and window["delta"] is None and (not wants_align or has_wall):
        warnings.append(f"need two distinct timestamps for {window_label} delta ({len(aligned)} samples)")
    if aligned:
        # Count the schema shared by the two endpoints, excluding timestamps.
        common = set(RTMETRICS_FIELDS).intersection(aligned[0], aligned[-1])
    else:
        common = set()
    warning = ". ".join(warnings) or None
    if warning:
        print(f"WARNING: --trace {trace_path}: {warning}", file=sys.stderr)
    return {
        **window,
        "path": str(trace_path),
        "format": (next(iter(formats_seen)) if len(formats_seen) == 1 else "mixed") if samples else None,
        "samples": len(samples),
        "invalid_metrics": invalid_metrics,
        "aligned_samples": len(aligned),
        "rtcounts_wall_samples": len(wall_pairs),
        "alignment": alignment,
        "field_count": len(common),
        "warning": warning,
        "unaligned_full_trace": trace_window(samples) if wants_align and samples else None,
    }


def aggregate_display(
    frame_rows: list[tuple[int, float, float, float, float, float, float]],
    hint_rows: list[tuple[int, float, float]],
) -> dict:
    frame_sums = (
        [round(sum(col), 3) for col in zip(*(r[1:] for r in frame_rows))]
        if frame_rows
        else []
    )
    frames_sent = int(frame_sums[0]) if frame_sums else 0
    frames_sec = frame_sums[1] if frame_sums else 0.0
    frames_asked = int(frame_sums[2]) if frame_sums else 0
    frames_dropped = int(frame_sums[4]) if frame_sums else 0
    return {
        "windows": len(frame_rows),
        "sums": frame_sums,
        "frames_sent": frames_sent,
        "frames_sec": frames_sec,
        "avg_app_send_fps": round(frames_sent / frames_sec, 2) if frames_sec > 0 else None,
        "avg_app_send_interval_ms": (
            round(1000.0 * frames_sec / frames_sent, 2) if frames_sent > 0 else None
        ),
        "drop_rate": frames_dropped / frames_asked if frames_asked > 0 else None,
        "hint_windows": len(hint_rows),
        "hint_min_median_ms": min((x[1] for x in hint_rows), default=None),
        "hint_max_median_ms": max((x[1] for x in hint_rows), default=None),
        "hint_max_longest_ms": max((x[2] for x in hint_rows), default=None),
        "hint_windows_ge_15ms": sum(x[2] >= 15 for x in hint_rows),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("log", type=Path, help="Path to gpu-host log file")
    ap.add_argument(
        "--trace",
        type=Path,
        default=None,
        help="Optional reims-vgpu trace file containing rtmetrics (and rtcounts) lines",
    )
    ap.add_argument("--json", action="store_true", help="Print JSON summary")
    args = ap.parse_args()

    loss_count = 0
    first_loss_line = None
    first_loss_ts = None
    first_loss_excerpt = None

    pre_snapshots: list[tuple[int, datetime | None, dict[str, int]]] = []
    post_snapshots: list[tuple[int, datetime | None, dict[str, int]]] = []
    pre_frames: list[tuple[int, float, float, float, float, float, float]] = []
    post_frames: list[tuple[int, float, float, float, float, float, float]] = []
    pre_hints: list[tuple[int, float, float]] = []
    post_hints: list[tuple[int, float, float]] = []
    pre_hz: list[tuple[int, float]] = []
    post_hz: list[tuple[int, float]] = []
    pre_timeout_windows = 0
    pre_timeouts_total = 0
    post_timeout_windows = 0
    post_timeouts_total = 0
    post_zero_frame_windows = 0
    surface_copy_not_written = 0
    warnings: list[str] = []
    invalid_snapshots = 0
    previous: dict[str, int] = {}
    totals: dict[str, int] = {}

    for n, line in enumerate(log_lines(args.log), 1):
        if "was lost at" in line:
            loss_count += 1
            if first_loss_line is None:
                first_loss_line = n
                first_loss_ts = parse_ts(line)
                first_loss_excerpt = line[:180]
        in_pre = first_loss_line is None
        if "degradation counts:" in line:
            try:
                counts = parse_counts_line(line)
            except ValueError as err:
                invalid_snapshots += 1
                warnings.append(f"line {n}: skipped damaged degradation counts ({err})")
            else:
                counters = cumulative_snapshot(counts, previous, totals, warnings, n)
                snap = (n, parse_ts(line), counters)
                (pre_snapshots if in_pre else post_snapshots).append(snap)
        if "the device's copy was not written to its pages" in line:
            surface_copy_not_written += 1
        if m := REFRESH_RE.search(line):
            (pre_hz if in_pre else post_hz).append((n, float(m[1])))
        if m := DISPLAY_RE.search(line):
            row = (n, *map(float, m.groups()))
            (pre_frames if in_pre else post_frames).append(row)
        if m := HINT_RE.search(line):
            row_h = (n, float(m[1]), float(m[2]))
            (pre_hints if in_pre else post_hints).append(row_h)
        if m := TIMEOUT_RE.search(line):
            cnt = int(m[1])
            if in_pre:
                pre_timeout_windows += 1
                pre_timeouts_total += cnt
            else:
                post_timeout_windows += 1
                post_timeouts_total += cnt
        if not in_pre and ZERO_FRAME_RE.search(line):
            post_zero_frame_windows += 1

    # --- Group 1: Pre-loss performance statistics ---
    if len(pre_snapshots) >= 2:
        snap_mode = "in-run pre-loss delta"
        first_n, first_ts, first_c = pre_snapshots[0]
        last_n, last_ts, last_c = pre_snapshots[-1]
        active_c: dict[str, int] | None = delta_counts(first_c, last_c)
        dt_s = (
            (last_ts - first_ts).total_seconds()
            if (first_ts and last_ts and last_ts >= first_ts)
            else None
        )
    elif len(pre_snapshots) == 1:
        snap_mode = "single pre-loss cumulative snapshot"
        first_n, first_ts, first_c = pre_snapshots[0]
        last_n, last_ts, last_c = pre_snapshots[0]
        active_c = dict(last_c)
        dt_s = None
    else:
        snap_mode = "no pre-loss snapshot"
        first_n = last_n = None
        first_ts = last_ts = None
        last_c = None
        active_c = None
        dt_s = None

    # These lines have no time stamps. Their measurement windows can straddle either boundary.
    if len(pre_snapshots) >= 2 and first_n is not None and last_n is not None:
        filtered_frames = [r for r in pre_frames if first_n < r[0] <= last_n]
        filtered_hints = [r for r in pre_hints if first_n < r[0] <= last_n]
        display_window_mode = "snapshot_line_filtered"
    else:
        filtered_frames = list(pre_frames)
        filtered_hints = list(pre_hints)
        display_window_mode = "pre_loss_all"

    disp_filtered = aggregate_display(filtered_frames, filtered_hints)
    disp_pre_all = aggregate_display(pre_frames, pre_hints)

    if active_c is not None:
        coh: dict | None = summarize_coherence(active_c)
        # Only writable pages are compared. Read-only copies and restored bytes are transfers.
        compared = active_c.get("rt-copied-writable-compared-bytes", 0)
        copied_in = active_c.get("rt-copied-in-bytes", 0)
        copied_back = active_c.get("rt-copied-back-bytes", 0)
        whole_causes = {
            name: {
                "scans": active_c.get(f"rt-copied-whole-{name}-scans", 0),
                "bytes": active_c.get(f"rt-copied-whole-{name}-bytes", 0),
            }
            for name in ("escaped", "heap", "texture-no-span", "range-overflow", "drops", "other")
        }
        scoped_scans = active_c.get("rt-copied-scoped-scans", 0)
        scoped_bytes = active_c.get("rt-copied-scoped-bytes", 0)
        read_only = active_c.get("rt-copied-read-only-copied-bytes", 0)
        classified = scoped_bytes + sum(cause["bytes"] for cause in whole_causes.values())
        has_scans = scoped_scans or any(cause["scans"] for cause in whole_causes.values())
        copied_stats: dict | None = {
            "read_only_copied_bytes": read_only,
            "classified_bytes": classified if has_scans else None,
            "unclassified_bytes": compared + read_only - classified if has_scans else None,
            "compared_bytes": compared,
            "in_bytes": copied_in,
            "back_bytes": copied_back,
            "modified_ratio": (copied_in + copied_back) / compared if compared else None,
            "scoped_scans": scoped_scans,
            "scoped_bytes": scoped_bytes,
            "heap_narrowed_commits": active_c.get("rt-copied-heap-narrowed-commits", 0),
            "whole_causes": whole_causes,
        }

        has_sc_hit = "rt-surface-cache-uses" in active_c or "rt-surface-cache-hits" in active_c
        sc_uses: int | None = active_c.get("rt-surface-cache-uses", 0) if has_sc_hit else None
        sc_hits: int | None = active_c.get("rt-surface-cache-hits", 0) if has_sc_hit else None
        fill_count = active_c.get("rt-fills-cache-view", 0)
        fill_kib = active_c.get("rt-fills-cache-view-kib", 0)
        has_fill_reuse = any(
            k in active_c
            for k in (
                "rt-fills-cache-view-reused",
                "rt-fills-cache-view-partial",
                "rt-fills-cache-view-skipped-kib",
                "rt-fills-cache-view-reuse-scan-ns",
            )
        )
        fill_reused: int | None = (
            active_c.get("rt-fills-cache-view-reused", 0) if has_fill_reuse else None
        )
        fill_partial: int | None = (
            active_c.get("rt-fills-cache-view-partial", 0) if has_fill_reuse else None
        )
        fill_skipped_kib: int | None = (
            active_c.get("rt-fills-cache-view-skipped-kib", 0) if has_fill_reuse else None
        )
        fill_scan_ns: int | None = (
            active_c.get("rt-fills-cache-view-reuse-scan-ns", 0) if has_fill_reuse else None
        )
        dl_count = active_c.get("rt-downloads-cache-view", 0)
        dl_kib = active_c.get("rt-downloads-cache-view-kib", 0)
        dl_unwritten_kib = active_c.get("rt-downloads-cache-view-unwritten-kib", 0)
        surface_cache_stats: dict | None = {
            "has_hit_counters": has_sc_hit,
            "uses": sc_uses,
            "hits": sc_hits,
            "hit_rate": (sc_hits / sc_uses) if (sc_uses and sc_hits is not None) else None,
            "fills": fill_count,
            "fills_kib": fill_kib,
            "has_reuse_counters": has_fill_reuse,
            "fills_reused": fill_reused,
            "fills_partial": fill_partial,
            "fills_skipped_kib": fill_skipped_kib,
            "fills_reuse_scan_ns": fill_scan_ns,
            "downloads": dl_count,
            "downloads_kib": dl_kib,
            "downloads_unwritten_kib": dl_unwritten_kib,
        }

        presents_delta: int | None = active_c.get("rt-presents", 0)
        sched_ns: int | None = active_c.get("rt-commit-to-scheduled-ns", 0)
        sched_buckets = {k: active_c.get(k, 0) for k in COMMIT_TO_SCHEDULED_BUCKETS}
        sched_cnt: int | None = sum(sched_buckets.values())
        sched_over_33ms: int | None = sum(
            sched_buckets[k] for k in COMMIT_TO_SCHEDULED_BUCKETS[1:]
        )
        unsubmitted_max_ns: int | None = last_c.get("rt-unsubmitted-ns-most")

        # A line-filtered display count cannot normalize a timestamped counter delta.
        norm_frames = presents_delta
        per_frame: dict | None = (
            {
                "basis": "rt-presents",
                "count": norm_frames,
                "flush_mib": round(coh["total_flush_bytes"] / norm_frames / (1024 * 1024), 4),
                "invalidate_mib": round(
                    coh["total_invalidate_bytes"] / norm_frames / (1024 * 1024), 4
                ),
                "compared_mib": round(compared / norm_frames / (1024 * 1024), 4),
                "fills_mib": round(fill_kib / norm_frames / 1024, 4),
                "downloads_mib": round(dl_kib / norm_frames / 1024, 4),
            }
            if norm_frames > 0
            else None
        )
    else:
        coh = None
        copied_stats = None
        surface_cache_stats = None
        presents_delta = None
        sched_ns = None
        sched_buckets = None
        sched_cnt = None
        sched_over_33ms = None
        unsubmitted_max_ns = None
        per_frame = None

    # --- Group 2: Full-run observable failure statistics ---
    all_snapshots = pre_snapshots + post_snapshots
    latest_snap = all_snapshots[-1] if all_snapshots else None
    latest_snap_phase = (
        ("pre_loss" if (first_loss_line is None or latest_snap[0] < first_loss_line) else "post_loss")
        if latest_snap is not None
        else None
    )
    full_run_fail_counters = extract_failure_counts(latest_snap[2] if latest_snap else None)
    pre_loss_fail_counters = extract_failure_counts(active_c)

    failures_summary = {
        "device_lost_events": loss_count,
        "first_loss_line": first_loss_line,
        "first_loss_ts": first_loss_ts.isoformat().replace("+00:00", "Z") if first_loss_ts else None,
        "first_excerpt": first_loss_excerpt,
        "latest_snapshot_line": latest_snap[0] if latest_snap else None,
        "latest_snapshot_phase": latest_snap_phase,
        "full_run_counters": full_run_fail_counters,
        "pre_loss_counters": pre_loss_fail_counters,
        "present_timeout_windows_total": pre_timeout_windows + post_timeout_windows,
        "presents_timed_out_total": pre_timeouts_total + post_timeouts_total,
        "surface_copy_not_written_lines": surface_copy_not_written,
    }

    # --- Group 3: Post-loss / recovery phase statistics ---
    if first_loss_line is not None:
        post_disp = aggregate_display(post_frames, post_hints)
        if len(post_snapshots) >= 2:
            post_c_mode = "post_loss_delta"
            post_c = delta_counts(post_snapshots[0][2], post_snapshots[-1][2])
        elif len(post_snapshots) == 1 and len(pre_snapshots) >= 1:
            post_c_mode = "last_pre_to_last_post_delta"
            post_c = delta_counts(pre_snapshots[-1][2], post_snapshots[0][2])
        elif len(post_snapshots) == 1:
            post_c_mode = "cumulative_including_pre_loss"
            post_c = dict(post_snapshots[0][2])
        else:
            post_c_mode = "no_post_loss_snapshot"
            post_c = None
        post_loss_summary: dict | None = {
            "snapshots": len(post_snapshots),
            "snapshot_lines": (
                [post_snapshots[0][0], post_snapshots[-1][0]] if post_snapshots else None
            ),
            "counter_mode": post_c_mode,
            "failures": extract_failure_counts(post_c),
            "display": post_disp,
            "refresh": post_hz,
            "zero_frame_windows": post_zero_frame_windows,
            "present_timeout_windows": post_timeout_windows,
            "presents_timed_out_total": post_timeouts_total,
        }
    else:
        post_loss_summary = None

    # --- Optional trace alignment ---
    if len(pre_snapshots) >= 2 and first_ts is not None and last_ts is not None:
        win_start_ns = dt_to_unix_ns(first_ts)
        win_end_ns = dt_to_unix_ns(last_ts)
        win_label = "snapshot_window"
    elif first_loss_ts is not None:
        win_start_ns = None
        win_end_ns = dt_to_unix_ns(first_loss_ts)
        win_label = "pre_loss"
    else:
        win_start_ns = None
        win_end_ns = None
        win_label = "full_trace"

    trace_summary = (
        summarize_trace(args.trace, win_start_ns, win_end_ns, win_label)
        if args.trace is not None
        else None
    )

    rt_present_rate_hz = (
        round(presents_delta / dt_s, 2)
        if (presents_delta is not None and presents_delta > 0 and dt_s is not None and dt_s > 0)
        else None
    )
    rt_present_interval_ms = (
        round(1000.0 * dt_s / presents_delta, 2)
        if (presents_delta is not None and presents_delta > 0 and dt_s is not None and dt_s > 0)
        else None
    )

    window_note = (
        "Display and hint windows are filtered by log line only. They can straddle either "
        "snapshot boundary. Use rt-presents for the snapshot rate."
        if display_window_mode == "snapshot_line_filtered" else None
    )

    display_result = {
        "window_mode": display_window_mode,
        "window_lines": [first_n, last_n] if display_window_mode == "snapshot_line_filtered" else None,
        "refresh": pre_hz,
        "windows": disp_filtered["windows"],
        "sums": disp_filtered["sums"],
        "avg_app_send_fps": disp_filtered["avg_app_send_fps"],
        "frames_sent": disp_filtered["frames_sent"],
        "observed_duration_s": disp_filtered["frames_sec"] if filtered_frames else None,
        "avg_app_send_interval_ms": disp_filtered["avg_app_send_interval_ms"],
        "window_note": window_note,
        "avg_rt_present_rate_hz": rt_present_rate_hz,
        "avg_rt_present_interval_ms": rt_present_interval_ms,
        "actual_present_interval_ms": None,
        "drop_rate": disp_filtered["drop_rate"],
        "presents_delta": presents_delta,
        "commit_to_scheduled_count": sched_cnt,
        "commit_to_scheduled_over_33ms": sched_over_33ms,
        "commit_to_scheduled_buckets": sched_buckets,
        "commit_to_scheduled_avg_ms": (
            round((sched_ns / sched_cnt) / 1e6, 3)
            if (sched_ns is not None and sched_cnt is not None and sched_cnt > 0)
            else None
        ),
        "unsubmitted_lifetime_max_ms": (
            round(unsubmitted_max_ns / 1e6, 3) if unsubmitted_max_ns is not None else None
        ),
        "hint_windows": disp_filtered["hint_windows"],
        "hint_min_median_ms": disp_filtered["hint_min_median_ms"],
        "hint_max_median_ms": disp_filtered["hint_max_median_ms"],
        "hint_max_longest_ms": disp_filtered["hint_max_longest_ms"],
        "hint_windows_ge_15ms": disp_filtered["hint_windows_ge_15ms"],
        "pre_loss_all_windows": disp_pre_all["windows"],
        "pre_loss_all_sums": disp_pre_all["sums"],
    }

    for warning in warnings:
        print(f"WARNING: {args.log}: {warning}", file=sys.stderr)
    result = {
        "warnings": warnings,
        "invalid_snapshots": invalid_snapshots,
        "snapshot_mode": snap_mode,
        "pre_loss_snapshots": len(pre_snapshots),
        "post_loss_snapshots": len(post_snapshots),
        "snapshot_lines": [first_n, last_n],
        "snapshot_duration_s": round(dt_s, 3) if dt_s is not None else None,
        "failures": failures_summary,
        "post_loss": post_loss_summary,
        "coherence": coh,
        "copied": copied_stats,
        "surface_cache": surface_cache_stats,
        "per_frame": per_frame,
        "display": display_result,
        "trace": trace_summary,
    }

    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
        return

    # --- Text report ---
    for warning in warnings:
        print(f"WARNING: {warning}")
    print("=== Full-Run Observable Failures & Device Loss ===")
    if first_loss_line is not None:
        print(f"First loss (line {first_loss_line}): {first_loss_excerpt}")
    if full_run_fail_counters is not None:
        kinds_str = ", ".join(
            f"{k}={v}" for k, v in full_run_fail_counters["command_buffers_failed_by_kind"].items()
        )
        cb_detail = f" ({kinds_str})" if kinds_str else ""
        print(
            f"Full-run failure summary (latest snapshot line {latest_snap[0]}, {latest_snap_phase}): "
            f"device_lost_events={loss_count}, "
            f"cb_failed={full_run_fail_counters['command_buffers_failed']}{cb_detail}, "
            f"rt_device_lost={full_run_fail_counters['rt_device_lost']} "
            f"(in_flight={full_run_fail_counters['rt_device_lost_in_flight']}), "
            f"copy_refused={full_run_fail_counters['surface_copy_refused']}, "
            f"coherence_failures={full_run_fail_counters['shared_coherence_failures']}, "
            f"decode_refused={full_run_fail_counters['decode_refused']}, "
            f"rt_refused_vulkan={full_run_fail_counters['rt_refused_vulkan']}"
        )
    else:
        print(
            f"Full-run failure summary: device_lost_events={loss_count}, "
            f"counter_snapshots=0 (counter-based failure totals: N/A)"
        )
    if failures_summary["presents_timed_out_total"] or surface_copy_not_written:
        print(
            f"  Log observables: present_timeouts={failures_summary['presents_timed_out_total']} "
            f"across {failures_summary['present_timeout_windows_total']} windows, "
            f"surface_copy_not_written={surface_copy_not_written}"
        )

    if post_loss_summary is not None:
        print("\n=== Post-Loss / Recovery Phase ===")
        pd = post_loss_summary["display"]
        print(
            f"Post-loss snapshots: {post_loss_summary['snapshots']} "
            f"(lines={post_loss_summary['snapshot_lines']}, mode={post_loss_summary['counter_mode']})"
        )
        print(
            f"Post-loss display: windows={pd['windows']}, frames_sent={pd['frames_sent']}, "
            f"zero_frame_windows={post_loss_summary['zero_frame_windows']}, "
            f"present_timeouts={post_loss_summary['presents_timed_out_total']} "
            f"({post_loss_summary['present_timeout_windows']} windows), "
            f"hint_windows={pd['hint_windows']}"
        )

    print("\n=== Pre-Loss Steady-State Performance ===")
    if active_c is not None and coh is not None and copied_stats is not None and surface_cache_stats is not None:
        print(
            f"Pre-loss counters ({snap_mode}, snapshots={len(pre_snapshots)}, "
            f"lines={first_n}..{last_n}"
            + (f", dt={dt_s:.3f}s" if dt_s is not None else "")
            + ")"
        )
        for k in sorted(active_c):
            if k.startswith(LEGACY_PREFIXES):
                suffix = " (lifetime max)" if "-most" in k or k.endswith("-max-ns") else ""
                print(f"  {k} {active_c[k]}{suffix}")

        print("\n--- Shared Coherence Reconciliation (Pre-Loss) ---")
        print(
            f"Flush total: {fmt_mib(coh['total_flush_bytes'])} ({coh['flushes']} calls, {fmt_ms(coh['flush_ns'])})"
        )
        if coh["has_stages"]:
            st = coh["stages"]
            print(
                f"  Stages: reach={fmt_mib(st['reach'])}, retire={fmt_mib(st['retire'])}, "
                f"event={fmt_mib(st['event'])}, staging={fmt_mib(st['staging'])} | "
                f"sum={fmt_mib(coh['stage_sum'])}, diff={coh['stage_unclassified_bytes']} B"
            )
        else:
            print("  Stages: (not present in this log)")
        if coh["has_flush_sources"]:
            fs = coh["flush_sources"]
            print(
                f"  Flush sources: copied={fmt_mib(fs['copied'])}, heap={fmt_mib(fs['heap'])}, "
                f"surface_staging={fmt_mib(fs['surface_staging'])}, "
                f"runtime_staging={fmt_mib(fs['runtime_staging'])}, other={fmt_mib(fs['other'])}, "
                f"overlap={fmt_mib(coh['flush_overlap_bytes'])} | "
                f"reconciled={fmt_mib(coh['flush_reconciled_bytes'])}, diff={coh['flush_unclassified_bytes']} B"
            )
        else:
            print("  Flush sources: (not present / breakdown disabled)")
        print(
            f"Invalidate total: {fmt_mib(coh['total_invalidate_bytes'])} "
            f"({coh['invalidates']} calls, {fmt_ms(coh['invalidate_ns'])})"
        )
        if coh["has_invalidate_sources"]:
            ivs = coh["invalidate_sources"]
            print(
                f"  Invalidate sources: copied={fmt_mib(ivs['copied'])}, heap={fmt_mib(ivs['heap'])}, "
                f"surface_staging={fmt_mib(ivs['surface_staging'])}, "
                f"runtime_staging={fmt_mib(ivs['runtime_staging'])}, other={fmt_mib(ivs['other'])}, "
                f"overlap={fmt_mib(coh['invalidate_overlap_bytes'])} | "
                f"reconciled={fmt_mib(coh['invalidate_reconciled_bytes'])}, diff={coh['invalidate_unclassified_bytes']} B"
            )
        if coh["has_flush_sources"] or coh["has_invalidate_sources"]:
            print(
                f"  Pure-declared Heap counterfactual delta: "
                f"flush={fmt_mib(coh['pure_declared_heap_flush_delta_bytes'])} "
                f"({pct(coh['pure_declared_heap_flush_delta_bytes'], coh['total_flush_bytes'])}), "
                f"invalidate={fmt_mib(coh['pure_declared_heap_invalidate_delta_bytes'])} "
                f"({pct(coh['pure_declared_heap_invalidate_delta_bytes'], coh['total_invalidate_bytes'])})"
            )
            print(
                f"  Diagnostic breakdown overhead: {fmt_ms(coh['breakdown_ns'])} "
                f"({pct(coh['breakdown_ns'], coh['flush_ns'] + coh['invalidate_ns'])} of coherence wall time)"
            )

        print("\n--- Copied Scans & Surface Cache (Pre-Loss) ---")
        print(
            f"Copied: compared={fmt_mib(copied_stats['compared_bytes'])}, "
            f"in={fmt_mib(copied_stats['in_bytes'])}, back={fmt_mib(copied_stats['back_bytes'])}, "
            f"modified_ratio={pct(copied_stats['in_bytes'] + copied_stats['back_bytes'], copied_stats['compared_bytes'])}"
        )
        whole_causes = copied_stats["whole_causes"]
        if copied_stats["scoped_scans"] or any(v["scans"] for v in whole_causes.values()):
            cause_parts = [
                f"{k}={v['scans']} ({fmt_mib(v['bytes'])})"
                for k, v in whole_causes.items()
                if v["scans"] or v["bytes"]
            ]
            print(
                f"  Scoped scans: {copied_stats['scoped_scans']} ({fmt_mib(copied_stats['scoped_bytes'])}), "
                f"heap-narrowed commits: {copied_stats['heap_narrowed_commits']}"
            )
            print("  Whole-scan causes: " + (", ".join(cause_parts) if cause_parts else "none"))
            print(
                f"  Read-only copied={fmt_mib(copied_stats['read_only_copied_bytes'])}, "
                f"classified={fmt_mib(copied_stats['classified_bytes'])}, "
                f"unclassified={copied_stats['unclassified_bytes']} B"
            )
        if surface_cache_stats["has_hit_counters"]:
            print(
                f"Surface cache: uses={surface_cache_stats['uses']}, hits={surface_cache_stats['hits']}, "
                f"hit_rate={pct(surface_cache_stats['hits'], surface_cache_stats['uses'])}"
            )
        else:
            print("Surface cache: (use/hit counters not present in this log)")
        if surface_cache_stats["has_reuse_counters"]:
            print(
                f"Staged fills: count={surface_cache_stats['fills']}, "
                f"uploaded={surface_cache_stats['fills_kib'] / 1024:.2f} MiB, "
                f"reused={surface_cache_stats['fills_reused']}, partial={surface_cache_stats['fills_partial']}, "
                f"skipped={surface_cache_stats['fills_skipped_kib'] / 1024:.2f} MiB, "
                f"reuse_scan={fmt_ms(surface_cache_stats['fills_reuse_scan_ns'])}"
            )
        else:
            print(
                f"Staged fills: count={surface_cache_stats['fills']}, "
                f"uploaded={surface_cache_stats['fills_kib'] / 1024:.2f} MiB "
                f"(reuse/partial counters not present in this log)"
            )
        print(
            f"Staged downloads: count={surface_cache_stats['downloads']}, "
            f"downloaded={surface_cache_stats['downloads_kib'] / 1024:.2f} MiB, "
            f"unwritten_skipped={surface_cache_stats['downloads_unwritten_kib'] / 1024:.2f} MiB"
        )
    else:
        print(
            f"Pre-loss counters: N/A ({snap_mode}; post-loss snapshots={len(post_snapshots)} "
            f"excluded from steady-state memory/bandwidth metrics)"
        )

    print(f"\n--- Display, Submit Wait & Per-Frame Normalization ({display_window_mode}) ---")
    print("Refresh (log line, Hz)", pre_hz)
    print(
        f"Display windows ({display_window_mode}): {disp_filtered['windows']} windows, "
        f"sent/sec/asked/released/dropped/waits (sums) = {disp_filtered['sums']}"
    )
    if display_window_mode == "snapshot_line_filtered" and disp_pre_all["windows"] != disp_filtered["windows"]:
        print(
            f"  (All pre-loss display windows: {disp_pre_all['windows']} windows, sums={disp_pre_all['sums']})"
        )
    if disp_filtered["avg_app_send_fps"] is not None:
        interval = disp_filtered["avg_app_send_interval_ms"]
        interval_text = f"{interval:.2f} ms" if interval is not None else "N/A"
        print(
            f"  Host->App send rate: avg_app_send_fps={disp_filtered['avg_app_send_fps']:.2f}"
            f", avg_app_send_interval={interval_text} "
            f"(not physical screen present interval), "
            f"drop_rate={pct(disp_filtered['sums'][4], disp_filtered['sums'][2])}"
        )
    if window_note:
        print(f"  Note: {window_note}")
    if rt_present_rate_hz is not None and rt_present_interval_ms is not None:
        print(
            f"  rt-presents over snapshot dt ({dt_s:.3f} s): "
            f"n={presents_delta}, rate={rt_present_rate_hz:.2f} Hz, "
            f"avg_rt_present_interval={rt_present_interval_ms:.2f} ms"
        )
    print("  Actual physical screen present interval: N/A (requires SurfaceFlinger timestamps)")
    if per_frame is not None:
        print(
            f"  Per-frame (n={per_frame['count']} {per_frame['basis']}): "
            f"flush={per_frame['flush_mib']:.2f} MiB, "
            f"invalidate={per_frame['invalidate_mib']:.2f} MiB, "
            f"compared={per_frame['compared_mib']:.2f} MiB, "
            f"fills={per_frame['fills_mib']:.2f} MiB, "
            f"downloads={per_frame['downloads_mib']:.2f} MiB"
        )
    else:
        print("  Per-frame memory metrics: N/A (no pre-loss counter snapshot or no rt-presents)")
    if sched_cnt is not None and sched_ns is not None:
        avg_sched = f"{(sched_ns / sched_cnt) / 1e6:.3f} ms (n={sched_cnt}, over_33ms={sched_over_33ms})" if sched_cnt > 0 else "N/A (n=0)"
        print(
            f"Submit wait: commit_to_scheduled_avg={avg_sched}, "
            f"unsubmitted_lifetime_max={fmt_ms(unsubmitted_max_ns)}"
        )
    else:
        print("Submit wait: N/A (no pre-loss counter snapshot)")
    if filtered_hints:
        print(
            f"Hint windows ({display_window_mode}), min/max median, max longest, windows >=15 ms:",
            len(filtered_hints),
            min(x[1] for x in filtered_hints),
            max(x[1] for x in filtered_hints),
            max(x[2] for x in filtered_hints),
            sum(x[2] >= 15 for x in filtered_hints),
        )
        print(
            "Longest windows (line, median, longest)",
            sorted(filtered_hints, key=lambda x: -x[2])[:6],
        )

    if trace_summary is not None:
        print(
            f"\n=== rtmetrics Trace ({trace_summary['samples']} total samples, "
            f"{trace_summary['aligned_samples']} aligned, alignment={trace_summary['alignment']}, "
            f"format={trace_summary['format']}, {trace_summary['field_count']} fields) ==="
        )
        if trace_summary["warning"]:
            print(f"  WARNING: {trace_summary['warning']}")
        d = trace_summary["delta"]
        if d is None:
            print("  Aligned trace delta: N/A")
            full = trace_summary["unaligned_full_trace"]
            if full and full["delta"] is not None:
                print(
                    f"  Full trace only ({full['duration_s']} s, outside-window data may be included): "
                    f"flush={fmt_mib(full['delta']['shared_flushed_bytes'])}, "
                    f"invalidate={fmt_mib(full['delta']['shared_invalidated_bytes'])}"
                )
        else:
            print(f"  Window duration: {trace_summary['duration_s']} s")
            maxima = trace_summary["lifetime_max"]
            print(
                f"  commit_lock_wait={fmt_ms(d.get('commit_lock_wait_nanos', 0))} "
                f"(lifetime max {fmt_ms(maxima.get('commit_lock_wait_max_nanos'))}), "
                f"first_use_wait={fmt_ms(d.get('first_use_wait_nanos', 0))} "
                f"(lifetime max {fmt_ms(maxima.get('first_use_wait_max_nanos'))})"
            )
            tf = d.get("shared_flushed_bytes", 0)
            ti = d.get("shared_invalidated_bytes", 0)
            print(
                f"  flush={fmt_mib(tf)}, invalidate={fmt_mib(ti)}, "
                f"breakdown={fmt_ms(d.get('shared_breakdown_nanos'))}"
            )
            if "shared_reach_flushed_bytes" in d:
                ssum = (
                    d["shared_reach_flushed_bytes"]
                    + d["shared_retire_flushed_bytes"]
                    + d["shared_event_flushed_bytes"]
                    + d["shared_staging_flushed_bytes"]
                )
                print(
                    f"  stages: reach={fmt_mib(d['shared_reach_flushed_bytes'])}, "
                    f"retire={fmt_mib(d['shared_retire_flushed_bytes'])}, "
                    f"event={fmt_mib(d['shared_event_flushed_bytes'])}, "
                    f"staging={fmt_mib(d['shared_staging_flushed_bytes'])} | diff={tf - ssum} B"
                )
            if "shared_flush_copied_bytes" in d:
                frec = (
                    d["shared_flush_other_bytes"]
                    + d["shared_flush_copied_bytes"]
                    + d["shared_flush_heap_bytes"]
                    + d["shared_flush_surface_staging_bytes"]
                    + d["shared_flush_runtime_staging_bytes"]
                    - d["shared_flush_overlap_bytes"]
                )
                irec = (
                    d["shared_invalidate_other_bytes"]
                    + d["shared_invalidate_copied_bytes"]
                    + d["shared_invalidate_heap_bytes"]
                    + d["shared_invalidate_surface_staging_bytes"]
                    + d["shared_invalidate_runtime_staging_bytes"]
                    - d["shared_invalidate_overlap_bytes"]
                )
                print(
                    f"  sources reconciled: flush_diff={tf - frec} B, invalidate_diff={ti - irec} B, "
                    f"pure_declared_heap_delta=(flush {fmt_mib(d['shared_pure_declared_heap_flush_delta_bytes'])}, "
                    f"inv {fmt_mib(d['shared_pure_declared_heap_invalidate_delta_bytes'])})"
                )


if __name__ == "__main__":
    main()
