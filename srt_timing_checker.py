#!/usr/bin/env python3
"""srt-timing-checker: check an .srt subtitle file for timing problems.

Checks: overlapping cues, out-of-order cues, cues that are too short or
too long, reading speed (characters per second) that is too fast, gaps
between cues that are too small, and format problems (bad timestamps,
missing or duplicate sequence numbers, empty text).

Usage:
    python3 srt_timing_checker.py subtitles.srt
    python3 srt_timing_checker.py subtitles.srt --json
    python3 srt_timing_checker.py subtitles.srt --max-cps 20 --min-duration 0.5 --max-duration 7 --min-gap 0.04

Exit codes: 0 = no issues found, 1 = issues found, 2 = cannot read the
file or invalid arguments.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

VERSION = "1.0.0"

TIMESTAMP_RE = re.compile(
    r"(\d+):(\d{2}):(\d{2}),(\d{3})\s*-->\s*(\d+):(\d{2}):(\d{2}),(\d{3})"
)

DEFAULT_MAX_CPS = 20.0
DEFAULT_MIN_DURATION = 0.5
DEFAULT_MAX_DURATION = 7.0
DEFAULT_MIN_GAP = 0.04

# Try these encodings in order; Latin-1 always succeeds, so a file is
# only unreadable if it cannot be opened at all.
READ_ENCODINGS = ("utf-8-sig", "gbk", "latin-1")


@dataclass
class Issue:
    """One problem found in the file."""

    cue: int | None          # subtitle sequence number, if known
    start: float | None      # cue start in seconds, if known
    end: float | None        # cue end in seconds, if known
    severity: str            # "error" or "warning"
    kind: str                # machine-readable type, e.g. "overlap"
    message: str
    line_no: int             # line where the cue (or bad block) starts

    def to_dict(self) -> dict:
        return {
            "cue": self.cue,
            "start": format_timestamp(self.start) if self.start is not None else None,
            "end": format_timestamp(self.end) if self.end is not None else None,
            "severity": self.severity,
            "type": self.kind,
            "message": self.message,
            "line": self.line_no,
        }


@dataclass
class Cue:
    index: int | None        # sequence number; None when the block has none
    start: float             # start time in seconds
    end: float               # end time in seconds
    text: str                # subtitle text, lines joined with "\n"
    line_no: int             # line where this cue's block starts


def parse_timestamp(value: str) -> tuple[float, float]:
    """Parse "HH:MM:SS,mmm --> HH:MM:SS,mmm" into (start, end) seconds."""
    match = TIMESTAMP_RE.fullmatch(value.strip())
    if not match:
        raise ValueError(f"invalid timestamp: {value!r}")
    h1, m1, s1, ms1, h2, m2, s2, ms2 = (int(g) for g in match.groups())
    for label, minutes, seconds, millis in (
        ("start", m1, s1, ms1),
        ("end", m2, s2, ms2),
    ):
        if minutes >= 60 or seconds >= 60 or millis >= 1000:
            raise ValueError(f"invalid {label} timestamp: {value!r}")
    start = h1 * 3600 + m1 * 60 + s1 + ms1 / 1000
    end = h2 * 3600 + m2 * 60 + s2 + ms2 / 1000
    return start, end


def format_timestamp(seconds: float) -> str:
    """Format seconds as "HH:MM:SS,mmm"."""
    total_ms = int(round(seconds * 1000))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def parse_srt(text: str) -> tuple[list[Cue], list[Issue]]:
    """Parse SRT text into cues plus a list of format issues.

    Malformed blocks are reported as issues and skipped instead of
    aborting the whole file, so one bad cue does not hide the rest.
    """
    cues: list[Cue] = []
    issues: list[Issue] = []
    seen_indices: dict[int, int] = {}  # index -> first line number
    prev_index: int | None = None

    blocks = re.split(r"\n\s*\n", text.strip())
    line_no = 1
    for block in blocks:
        block_start = line_no
        lines = [line.rstrip() for line in block.splitlines()]
        line_no += len(lines) + 1  # +1 for the blank separator line
        if not lines:
            continue

        # A block may start directly with the timestamp (index missing).
        if "-->" in lines[0]:
            index = None
            issues.append(Issue(
                cue=None, start=None, end=None, severity="error",
                kind="missing-index",
                message="missing sequence number (block starts with timestamp)",
                line_no=block_start,
            ))
            timestamp_line = lines[0]
            text_lines = lines[1:]
        else:
            try:
                index = int(lines[0].strip())
            except ValueError:
                issues.append(Issue(
                    cue=None, start=None, end=None, severity="error",
                    kind="missing-index",
                    message=f"first line is not a sequence number: {lines[0]!r}",
                    line_no=block_start,
                ))
                continue
            if len(lines) < 2:
                issues.append(Issue(
                    cue=index, start=None, end=None, severity="error",
                    kind="invalid-timestamp",
                    message="block has a sequence number but no timestamp line",
                    line_no=block_start,
                ))
                continue
            timestamp_line = lines[1]
            text_lines = lines[2:]

        if index is not None:
            if index in seen_indices:
                issues.append(Issue(
                    cue=index, start=None, end=None, severity="error",
                    kind="duplicate-index",
                    message=(
                        f"duplicate sequence number {index} "
                        f"(first seen at line {seen_indices[index]})"
                    ),
                    line_no=block_start,
                ))
            else:
                seen_indices[index] = block_start
                if prev_index is not None and index != prev_index + 1:
                    issues.append(Issue(
                        cue=index, start=None, end=None, severity="warning",
                        kind="sequence-gap",
                        message=(
                            f"sequence number {index} follows cue {prev_index} "
                            f"(expected {prev_index + 1})"
                        ),
                        line_no=block_start,
                    ))
                prev_index = index

        try:
            start, end = parse_timestamp(timestamp_line)
        except ValueError:
            issues.append(Issue(
                cue=index, start=None, end=None, severity="error",
                kind="invalid-timestamp",
                message=f"cannot parse timestamp line: {timestamp_line!r}",
                line_no=block_start,
            ))
            continue

        text = "\n".join(text_lines).strip()
        if not text:
            issues.append(Issue(
                cue=index, start=start, end=end, severity="error",
                kind="empty-text",
                message="subtitle text is empty",
                line_no=block_start,
            ))
        cues.append(Cue(index=index, start=start, end=end, text=text, line_no=block_start))

    return cues, issues


def check_cues(
    cues: list[Cue],
    *,
    max_cps: float = DEFAULT_MAX_CPS,
    min_duration: float = DEFAULT_MIN_DURATION,
    max_duration: float = DEFAULT_MAX_DURATION,
    min_gap: float = DEFAULT_MIN_GAP,
) -> list[Issue]:
    """Run the timing checks over parsed cues."""
    issues: list[Issue] = []
    for i, cue in enumerate(cues):
        duration = cue.end - cue.start
        if duration <= 0:
            issues.append(Issue(
                cue=cue.index, start=cue.start, end=cue.end, severity="error",
                kind="invalid-duration",
                message=(
                    "end time is not after start time "
                    f"({format_timestamp(cue.start)} --> {format_timestamp(cue.end)})"
                ),
                line_no=cue.line_no,
            ))
            continue
        if duration < min_duration:
            issues.append(Issue(
                cue=cue.index, start=cue.start, end=cue.end, severity="warning",
                kind="too-short",
                message=(
                    f"duration {duration:.3f}s is shorter than "
                    f"minimum {min_duration:.3f}s"
                ),
                line_no=cue.line_no,
            ))
        if duration > max_duration:
            issues.append(Issue(
                cue=cue.index, start=cue.start, end=cue.end, severity="warning",
                kind="too-long",
                message=(
                    f"duration {duration:.3f}s is longer than "
                    f"maximum {max_duration:.3f}s"
                ),
                line_no=cue.line_no,
            ))
        if cue.text:
            chars = len(cue.text.replace("\n", " "))
            cps = chars / duration
            if cps > max_cps:
                issues.append(Issue(
                    cue=cue.index, start=cue.start, end=cue.end, severity="warning",
                    kind="too-fast",
                    message=(
                        f"reading speed {cps:.1f} chars/s exceeds maximum "
                        f"{max_cps:.1f} chars/s ({chars} chars in {duration:.3f}s)"
                    ),
                    line_no=cue.line_no,
                ))
        if i > 0:
            prev = cues[i - 1]
            if cue.start < prev.start:
                issues.append(Issue(
                    cue=cue.index, start=cue.start, end=cue.end, severity="error",
                    kind="out-of-order",
                    message=(
                        "starts before previous cue "
                        f"(cue {prev.index} starts at {format_timestamp(prev.start)})"
                    ),
                    line_no=cue.line_no,
                ))
            elif cue.start < prev.end:
                issues.append(Issue(
                    cue=cue.index, start=cue.start, end=cue.end, severity="error",
                    kind="overlap",
                    message=(
                        "overlaps previous cue "
                        f"(starts {prev.end - cue.start:.3f}s before "
                        f"cue {prev.index} ends)"
                    ),
                    line_no=cue.line_no,
                ))
            else:
                gap = cue.start - prev.end
                if gap < min_gap:
                    issues.append(Issue(
                        cue=cue.index, start=cue.start, end=cue.end, severity="warning",
                        kind="small-gap",
                        message=(
                            f"gap to previous cue is only {gap:.3f}s "
                            f"(minimum {min_gap:.3f}s)"
                        ),
                        line_no=cue.line_no,
                    ))
    return issues


def read_srt_file(path: Path) -> str:
    """Read an .srt file, trying UTF-8, then GBK, then Latin-1."""
    last_error: UnicodeDecodeError | None = None
    for encoding in READ_ENCODINGS:
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError as exc:
            last_error = exc
    raise last_error  # pragma: no cover - Latin-1 never fails


def report_text(filename: str, cues: list[Cue], issues: list[Issue]) -> str:
    """Human-readable report."""
    errors = sum(1 for issue in issues if issue.severity == "error")
    warnings = len(issues) - errors
    lines = [
        f"srt-timing-checker {VERSION}",
        f"File: {filename}",
        f"Cues checked: {len(cues)}",
        f"Issues: {len(issues)} ({errors} errors, {warnings} warnings)",
        "",
    ]
    for issue in sorted(issues, key=lambda item: item.line_no):
        if issue.cue is not None:
            label = f"Cue {issue.cue}"
        else:
            label = f"Line {issue.line_no}"
        span = ""
        if issue.start is not None and issue.end is not None:
            span = f" ({format_timestamp(issue.start)} --> {format_timestamp(issue.end)})"
        lines.append(f"[{issue.severity.upper()}] {label}{span}: {issue.message}")
    lines.append("")
    if issues:
        lines.append(
            f"Result: FAIL — {len(issues)} issues found "
            f"({errors} errors, {warnings} warnings)"
        )
    else:
        lines.append("Result: PASS — no issues found")
    return "\n".join(lines)


def report_json(filename: str, cues: list[Cue], issues: list[Issue]) -> str:
    """Machine-readable report."""
    errors = sum(1 for issue in issues if issue.severity == "error")
    warnings = len(issues) - errors
    payload = {
        "tool": "srt-timing-checker",
        "version": VERSION,
        "file": filename,
        "cues": len(cues),
        "issues": [issue.to_dict() for issue in sorted(issues, key=lambda item: item.line_no)],
        "errors": errors,
        "warnings": warnings,
        "passed": not issues,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="srt-timing-checker",
        description="Check an .srt subtitle file for timing problems.",
    )
    parser.add_argument("file", help="path to the .srt file to check")
    parser.add_argument("--json", action="store_true",
                        help="print machine-readable JSON instead of a text report")
    parser.add_argument("--max-cps", type=float, default=DEFAULT_MAX_CPS,
                        help=f"maximum reading speed in chars/second (default {DEFAULT_MAX_CPS})")
    parser.add_argument("--min-duration", type=float, default=DEFAULT_MIN_DURATION,
                        help=f"minimum cue duration in seconds (default {DEFAULT_MIN_DURATION})")
    parser.add_argument("--max-duration", type=float, default=DEFAULT_MAX_DURATION,
                        help=f"maximum cue duration in seconds (default {DEFAULT_MAX_DURATION})")
    parser.add_argument("--min-gap", type=float, default=DEFAULT_MIN_GAP,
                        help=f"minimum gap between cues in seconds (default {DEFAULT_MIN_GAP})")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.max_cps <= 0:
        print("error: --max-cps must be greater than 0", file=sys.stderr)
        return 2
    if args.min_duration < 0 or args.max_duration <= args.min_duration:
        print("error: require 0 <= --min-duration < --max-duration", file=sys.stderr)
        return 2
    if args.min_gap < 0:
        print("error: --min-gap must not be negative", file=sys.stderr)
        return 2

    path = Path(args.file)
    try:
        text = read_srt_file(path)
    except OSError as exc:
        print(f"error: cannot read {args.file}: {exc}", file=sys.stderr)
        return 2
    except UnicodeDecodeError as exc:
        print(f"error: cannot decode {args.file}: {exc}", file=sys.stderr)
        return 2

    cues, issues = parse_srt(text)
    if not cues and not issues:
        issues.append(Issue(
            cue=None, start=None, end=None, severity="error",
            kind="empty-file",
            message="file contains no subtitle cues",
            line_no=1,
        ))
    issues.extend(check_cues(
        cues,
        max_cps=args.max_cps,
        min_duration=args.min_duration,
        max_duration=args.max_duration,
        min_gap=args.min_gap,
    ))

    if args.json:
        print(report_json(args.file, cues, issues))
    else:
        print(report_text(args.file, cues, issues))
    return 1 if issues else 0


if __name__ == "__main__":
    raise SystemExit(main())
