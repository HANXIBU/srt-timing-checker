# Changelog

## 1.0.0 — 2026-12-06

- Initial public release.
- `srt_timing_checker.py`: stdlib-only CLI that checks an `.srt` file for overlaps, out-of-order cues, too-short / too-long cues, reading speed over the limit, gaps that are too small, and format problems (bad timestamps, missing or duplicate sequence numbers, empty text).
- Human-readable report plus `--json` output; exit code 0 = pass, 1 = issues found, 2 = cannot read the file.
- Thresholds adjustable on the command line (`--max-cps`, `--min-duration`, `--max-duration`, `--min-gap`).
- Tests in `tests/`, worked example in `examples/`.
