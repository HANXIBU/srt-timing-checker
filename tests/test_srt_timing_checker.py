#!/usr/bin/env python3
"""Tests for srt_timing_checker.py. Run from the repo root:

    python3 -m unittest discover -s tests -v
"""

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import srt_timing_checker as checker

REPO_ROOT = Path(__file__).resolve().parent.parent

CLEAN_SRT = """1
00:00:01,000 --> 00:00:03,000
你好，欢迎来到这个频道。

2
00:00:04,000 --> 00:00:06,000
今天我们来聊聊怎么做视频。
"""

OVERLAP_SRT = """1
00:00:01,000 --> 00:00:03,000
第一条字幕。

2
00:00:02,500 --> 00:00:04,500
第二条开始得太早了。
"""

OUT_OF_ORDER_SRT = """1
00:00:08,000 --> 00:00:10,000
这条先播。

2
00:00:05,000 --> 00:00:07,000
这条的开始时间反而更早。
"""

FAST_SRT = """1
00:00:01,000 --> 00:00:02,000
这句话一共有三十个汉字所以语速达到了每秒三十字
"""

BAD_TIMESTAMP_SRT = """1
00:00:01,000 -> 00:00:03,000
时间戳写错了。

2
00:00:04,000 --> 00:00:06,000
这条是好的。
"""


class ParseTests(unittest.TestCase):
    def test_parse_valid_file(self):
        cues, issues = checker.parse_srt(CLEAN_SRT)
        self.assertEqual(issues, [])
        self.assertEqual(len(cues), 2)
        self.assertEqual(cues[0].index, 1)
        self.assertAlmostEqual(cues[0].start, 1.0)
        self.assertAlmostEqual(cues[0].end, 3.0)
        self.assertEqual(cues[0].text, "你好，欢迎来到这个频道。")
        self.assertEqual(cues[1].index, 2)

    def test_parse_timestamp_values(self):
        start, end = checker.parse_timestamp("01:02:03,456 --> 01:02:05,000")
        self.assertAlmostEqual(start, 3723.456)
        self.assertAlmostEqual(end, 3725.0)

    def test_format_timestamp_round_trip(self):
        self.assertEqual(checker.format_timestamp(3723.456), "01:02:03,456")
        self.assertEqual(checker.format_timestamp(0.0), "00:00:00,000")

    def test_invalid_timestamp_is_an_issue_not_a_crash(self):
        cues, issues = checker.parse_srt(BAD_TIMESTAMP_SRT)
        self.assertEqual(len(cues), 1)  # the good cue still parses
        self.assertEqual(cues[0].index, 2)
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].kind, "invalid-timestamp")
        self.assertEqual(issues[0].severity, "error")

    def test_duplicate_index(self):
        text = CLEAN_SRT.replace("\n2\n", "\n1\n", 1)
        _, issues = checker.parse_srt(text)
        kinds = [issue.kind for issue in issues]
        self.assertIn("duplicate-index", kinds)

    def test_missing_index_block_starting_with_timestamp(self):
        text = "00:00:01,000 --> 00:00:03,000\n没有序号的字幕。\n"
        cues, issues = checker.parse_srt(text)
        self.assertEqual(len(cues), 1)
        self.assertIsNone(cues[0].index)
        self.assertEqual(issues[0].kind, "missing-index")

    def test_sequence_gap(self):
        text = CLEAN_SRT.replace("\n2\n", "\n3\n", 1)
        _, issues = checker.parse_srt(text)
        self.assertEqual([issue.kind for issue in issues], ["sequence-gap"])

    def test_empty_text(self):
        text = "1\n00:00:01,000 --> 00:00:03,000\n\n"
        cues, issues = checker.parse_srt(text)
        self.assertEqual(len(cues), 1)
        self.assertEqual(issues[0].kind, "empty-text")

    def test_end_not_after_start(self):
        cues, _ = checker.parse_srt(
            "1\n00:00:03,000 --> 00:00:01,000\n结束比开始还早。\n"
        )
        issues = checker.check_cues(cues)
        self.assertEqual([issue.kind for issue in issues], ["invalid-duration"])


class TimingTests(unittest.TestCase):
    def _check(self, text, **kwargs):
        cues, parse_issues = checker.parse_srt(text)
        return parse_issues + checker.check_cues(cues, **kwargs)

    def test_clean_file_has_no_issues(self):
        self.assertEqual(self._check(CLEAN_SRT), [])

    def test_overlap_detected(self):
        issues = self._check(OVERLAP_SRT)
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].kind, "overlap")
        self.assertEqual(issues[0].severity, "error")
        self.assertEqual(issues[0].cue, 2)

    def test_out_of_order_detected_without_double_overlap(self):
        issues = self._check(OUT_OF_ORDER_SRT)
        kinds = [issue.kind for issue in issues]
        self.assertIn("out-of-order", kinds)
        self.assertNotIn("overlap", kinds)  # one problem, one report

    def test_too_fast_reading_speed(self):
        issues = self._check(FAST_SRT)
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].kind, "too-fast")
        self.assertIn("23.0 chars/s", issues[0].message)

    def test_too_short_and_too_long(self):
        short, _ = checker.parse_srt("1\n00:00:01,000 --> 00:00:01,300\n太短了。\n")
        self.assertEqual(
            [i.kind for i in checker.check_cues(short)], ["too-short"])
        long_cue, _ = checker.parse_srt(
            "1\n00:00:01,000 --> 00:00:09,500\n这条停留了八秒半。\n")
        self.assertEqual(
            [i.kind for i in checker.check_cues(long_cue)], ["too-long"])

    def test_small_gap(self):
        text = """1
00:00:01,000 --> 00:00:03,000
第一条。

2
00:00:03,020 --> 00:00:05,000
只隔了 0.02 秒。
"""
        issues = self._check(text)
        self.assertEqual([issue.kind for issue in issues], ["small-gap"])
        ok_gap = text.replace("00:00:03,020", "00:00:03,200")
        self.assertEqual(self._check(ok_gap), [])

    def test_thresholds_can_be_overridden(self):
        issues = self._check(FAST_SRT, max_cps=40.0)
        self.assertEqual(issues, [])


class CliTests(unittest.TestCase):
    def _write_temp_srt(self, content):
        tmp = tempfile.NamedTemporaryFile(
            "w", suffix=".srt", delete=False, encoding="utf-8")
        tmp.write(content)
        tmp.close()
        return Path(tmp.name)

    def _run_main(self, args):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = checker.main(args)
        return code, stdout.getvalue()

    def test_clean_file_exits_zero(self):
        path = self._write_temp_srt(CLEAN_SRT)
        code, output = self._run_main([str(path)])
        self.assertEqual(code, 0)
        self.assertIn("Result: PASS", output)

    def test_problem_file_exits_one(self):
        path = self._write_temp_srt(OVERLAP_SRT)
        code, output = self._run_main([str(path)])
        self.assertEqual(code, 1)
        self.assertIn("Result: FAIL", output)
        self.assertIn("[ERROR] Cue 2", output)

    def test_missing_file_exits_two(self):
        code, _ = self._run_main(["/definitely/not/here.srt"])
        self.assertEqual(code, 2)

    def test_json_output_is_valid_json(self):
        path = self._write_temp_srt(OVERLAP_SRT)
        code, output = self._run_main([str(path), "--json"])
        self.assertEqual(code, 1)
        payload = json.loads(output)
        self.assertEqual(payload["cues"], 2)
        self.assertFalse(payload["passed"])
        self.assertEqual(payload["issues"][0]["type"], "overlap")
        self.assertEqual(payload["issues"][0]["cue"], 2)

    def test_sample_file_matches_expected_output(self):
        expected = (REPO_ROOT / "examples" / "expected-output.txt").read_text(encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, "srt_timing_checker.py", "examples/sample.srt"],
            cwd=REPO_ROOT, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout, expected)


if __name__ == "__main__":
    unittest.main()
