#!/usr/bin/env python3
"""Tests for qa_markdown.py (escaping, <details> balance, slots), qa_secrets.py and the comment splitter."""

from __future__ import annotations

import unittest

import qa_fixtures  # noqa: F401  (puts scripts/ on sys.path)
from qa_markdown import (  # noqa: E402
    cell,
    code,
    details,
    details_balance_problems,
    details_depths,
    read_slots,
    slot,
    text,
)
from qa_publish_rules import balance_problems, secret_problems, split_comment_text  # noqa: E402
from qa_secrets import REDACTED, find_secrets, redact  # noqa: E402


class EscapeTests(unittest.TestCase):
    def test_text_and_cell(self):
        self.assertEqual(text("a <b>\n & c"), "a &lt;b&gt; &amp; c")
        self.assertEqual(cell("x | y"), "x \\| y")
        self.assertEqual(cell("   "), "—")

    def test_code_survives_backticks_and_pipes(self):
        self.assertEqual(code("a`b"), "``a`b``")
        self.assertEqual(code("`x`"), "`` `x` ``")
        self.assertEqual(code("a|b"), "`a\\|b`")


class DetailsTests(unittest.TestCase):
    def test_details_shape_for_gitlab(self):
        self.assertEqual(details("S", ["body"], is_open=True),
                         ["<details open>", "<summary>S</summary>", "", "body", "", "</details>"])

    def test_balance(self):
        good = "\n".join(details("a", details("b", ["x"])))
        self.assertEqual(details_balance_problems(good, "r"), [])
        self.assertEqual(details_balance_problems("<details>\nx", "r"), ["r: 1 <details> left open"])
        self.assertEqual(details_balance_problems("</details>", "r"), ["r line 1: </details> without an open <details>"])
        self.assertEqual(details_balance_problems("```\n<details>\n```", "r"), [])

    def test_depths_track_summary(self):
        stacks = details_depths(["<details>", "<summary>A</summary>", "x", "</details>"])
        self.assertEqual([len(stack) for stack in stacks], [1, 1, 1, 0])
        self.assertEqual(stacks[2][0].summary, "A")


class SlotTests(unittest.TestCase):
    def test_round_trip_and_duplicates(self):
        report = "\n".join([*slot("conclusion", "text"), *slot("card-note:S-2"), *slot("conclusion", "again")])
        found, duplicates = read_slots(report)
        self.assertEqual(found["card-note:S-2"], "")
        self.assertEqual(duplicates, ["conclusion"])


class SecretTests(unittest.TestCase):
    def test_patterns_report_kind_and_line_never_value(self):
        body = ("ok line\nAuthorization: Bearer abcdefgh12345678\ntoken = glpat-abcdefghijklmnop1234\n"
                "eyJhbGciOi.eyJzdWIiOi.c2lnbmF0dXJl\npassword=hunter22\n-----BEGIN RSA PRIVATE KEY-----")
        kinds = [(hit.kind, hit.line) for hit in find_secrets(body)]
        for expected in (("bearer token", 2), ("GitLab token", 3), ("credential assignment", 3), ("JWT", 4),
                         ("credential assignment", 5), ("private key", 6)):
            self.assertIn(expected, kinds)
        self.assertNotIn(1, [line for _kind, line in kinds])

    def test_credential_values(self):
        self.assertEqual([hit.kind for hit in find_secrets("user s3cretPass1 logged", ("s3cretPass1",))],
                         ["credential value"])
        self.assertEqual(find_secrets("short abc", ("abc",)), [])  # below MIN_VALUE_CHARS: ordinary words
        self.assertEqual(find_secrets("xs3cretPass1x", ("s3cretPass1",)), [])

    def test_redact(self):
        self.assertEqual(redact("mail qa@example.com with password=hunter22"),
                         f"mail {REDACTED} with {REDACTED}")

    def test_secret_problems_name_part_and_line(self):
        problems = secret_problems(["fine", "a\npassword=hunter22"], ())
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0].startswith("comment 2 line 2: credential assignment found"))
        self.assertNotIn("hunter22", problems[0])


class SplitBalanceTests(unittest.TestCase):
    """A cut inside open <details> closes them at the chunk end and reopens them in the next chunk."""

    def _nested(self) -> str:
        rows = [f"| row {index} | {'z' * 70} |" for index in range(120)]
        inner = details("Inner", rows)
        return "\n".join(["## 2. Failures", "", *details("Outer", ["intro", "", *inner], is_open=True), "",
                          "## 3. Next", "tail"]) + "\n"

    def test_every_chunk_balanced_and_reopened(self):
        source = self._nested()
        chunks = split_comment_text(source, 3000, continued="(continuação)")
        self.assertGreater(len(chunks), 2)
        self.assertTrue(all(len(chunk) <= 3000 for chunk in chunks))
        self.assertEqual(balance_problems(chunks), [])
        self.assertTrue(chunks[1].startswith("<details open>\n<summary>Outer (continuação)</summary>\n\n"
                                             "<details>\n<summary>Inner (continuação)</summary>\n\n"))
        joined = "".join(chunks)
        for line in source.splitlines():
            self.assertIn(line, joined)

    def test_never_cut_between_details_and_summary(self):
        source = "\n".join(["x" * 50] * 3 + ["<details>", "<summary>S</summary>", "", "body", "", "</details>"])
        for limit in range(60, len(source)):
            for chunk in split_comment_text(source, limit):
                self.assertFalse(chunk.rstrip("\n").endswith("<details>"), (limit, chunk))


if __name__ == "__main__":
    unittest.main()
