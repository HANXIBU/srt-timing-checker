# srt-timing-checker

A small command-line tool that checks an `.srt` subtitle file for timing problems. It is part of my video final-review workflow: before a video goes out, its subtitles get one automated pass here, and anything flagged gets a human look.

Standard library only. Python 3.9+.

## What it checks

| Check | Default | What it means |
| --- | --- | --- |
| Overlap | — | A cue starts before the previous cue ends |
| Out of order | — | A cue starts before the previous cue starts |
| Too short | < 0.5 s | A cue flashes by too fast to read |
| Too long | > 7 s | A cue sits on screen too long |
| Too fast | > 20 chars/s | Reading speed, characters (including spaces) divided by duration; Chinese counts per character |
| Small gap | < 0.04 s | Almost no break between two cues |
| Format problems | — | Unparseable timestamp, end not after start, missing or duplicate sequence number, non-sequential numbers, empty text |

Severity: overlaps, out-of-order cues, and format problems are errors; duration, speed, and gap problems are warnings. Both count toward the exit code.

The defaults are starting points, not rules. Broadcast practice often wants a gap of at least 0.08 s (two frames) rather than 0.04 s, and a minimum duration closer to 0.83 s; pass `--min-gap 0.08 --min-duration 0.83` if you need that. Every threshold is a command-line flag.

## Usage

```bash
# Human-readable report
python3 srt_timing_checker.py subtitles.srt

# Machine-readable JSON
python3 srt_timing_checker.py subtitles.srt --json

# Override thresholds
python3 srt_timing_checker.py subtitles.srt --max-cps 20 --min-duration 0.5 --max-duration 7 --min-gap 0.04
```

Exit codes: `0` = no issues found, `1` = issues found, `2` = cannot read the file or invalid arguments.

Files are read as UTF-8 first, then GBK, then Latin-1, so Chinese subtitle files saved in GBK work without converting.

## Example

`examples/sample.srt` is a small file with several problems planted in it (an overlap, a too-short cue, a too-fast cue, a too-long cue, an out-of-order cue, a tiny gap, a skipped sequence number, and an empty cue). Run it and compare with `examples/expected-output.txt`:

```bash
python3 srt_timing_checker.py examples/sample.srt
```

## Project layout

```
srt-timing-checker/
├── srt_timing_checker.py       # the checker (stdlib only)
├── examples/
│   ├── sample.srt              # example with deliberate problems
│   └── expected-output.txt     # the report that file should produce
├── tests/
│   └── test_srt_timing_checker.py
├── README.md
├── CHANGELOG.md
└── LICENSE
```

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT. See [LICENSE](LICENSE).
