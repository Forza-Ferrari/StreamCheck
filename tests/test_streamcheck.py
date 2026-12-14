"""Regression tests for the graph, fixed point, diagnostics, and command line."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from benchmark import CASES, labels
from streamcheck.domain import State
from streamcheck.frontend import AnalysisError, parse
from streamcheck.solver import analyze

ROOT = CASES.parents[1]


def cli(*args):
    return subprocess.run([sys.executable, "-B", "-m", "streamcheck", *args],
                          cwd=ROOT, capture_output=True, encoding="utf-8")


class AnalysisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = parse(CASES)
        results, cls.summaries = analyze(cls.source)
        cls.results = {r.graph.name: r for r in results}

    def test_supported_cases(self):
        for name, expected in labels(self.source).items():
            if name.startswith("limit_"):
                continue
            with self.subTest(name=name):
                self.assertEqual(len(self.results[name].findings), int(expected))

    def test_documented_limits(self):
        # Retain the two known errors in the benchmark, including the skipped factory caller.
        warnings = {name for name, r in self.results.items() if r.findings}
        errors = {fn for fn, leak in labels(self.source).items() if (fn in warnings) != leak}
        self.assertEqual(errors, {"limit_ok_complement", "limit_bad_factory"})

    def test_closing_summaries(self):
        self.assertEqual(self.summaries, {"close_chain": {0}, "forward_close": {0},
                                          "close_second": {1}})
        plain, _ = analyze(self.source, use_summaries=False)
        added = {r.graph.name for r in plain if r.findings and not self.results[r.graph.name].findings}
        self.assertEqual(added, {"ok_wrapper", "ok_forward_wrapper", "ok_second_argument"})

    def test_early_return_witness(self):
        report = self.results["bad_early"]
        finding, = report.findings
        self.assertEqual(finding.code, "FL001")
        self.assertTrue(self.source.raw[finding.pos:].startswith(b"return -2"))
        events = [event.message for event in finding.trace]
        self.assertIn("条件 !f 为假", events)
        self.assertIn("条件 error 为真", events)
        self.assertEqual(events[-1], "return -2")

    def test_continue_drops_only_local_reference(self):
        finding, = self.results["bad_loop_continue"].findings
        self.assertEqual(finding.code, "FL002")
        self.assertEqual(finding.trace[-2].message, "continue")
        self.assertLess(sum(self.results["bad_loop_continue"].counts), 100)

    def test_second_failure_leaks_first_stream(self):
        finding, = self.results["bad_second_open"].findings
        self.assertEqual([e.message for e in finding.trace if "打开" in e.message],
                         ["fopen 打开成功", "fopen 打开失败"])
        self.assertEqual(finding.site, finding.trace[0].pos)

    def test_overwrite_only_on_last_alias(self):
        finding, = self.results["bad_alias_overwrite"].findings
        self.assertEqual(finding.code, "FL002")
        self.assertTrue(self.source.raw[finding.pos:].startswith(b"q = NULL"))

    def test_distinct_instances_at_one_site(self):
        state, first = State().acquire(5)
        state, second = state.bind("p", first).acquire(5)
        self.assertNotEqual(first, second)
        state = state.bind("q", second).release(first)
        self.assertEqual(state.lookup("q"), second)
        self.assertIsNone(state.lookup("p"))
        self.assertEqual(state.acquire(5)[1], first)

    def test_limited_analysis_is_explicit_failure(self):
        with self.assertRaisesRegex(AnalysisError, "max-states"):
            analyze(self.source, limit=1)

    def test_loop_carries_an_alias_across_iterations(self):
        code = """
        #include <stdio.h>
        void rotate(int n) {
            FILE *last = NULL;
            while (n-- > 0) {
                FILE *next = tmpfile();
                if (!next) break;
                if (last) fclose(last);
                last = next;
            }
            if (last) fclose(last);
        }
        """
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "rotate.c"
            path.write_text(code, encoding="utf-8")
            results, _ = analyze(parse(path), limit=100)
            self.assertEqual(results[0].findings, [])

    def test_assignment_through_output_argument(self):
        code = """
        #include <stdio.h>
        void inspect(FILE *in) {
            FILE *out = tmpfile();
            if (!out) return;
            int n = 0;
            fscanf(in, "%d", &n);
            if (n) return;
            fclose(out);
        }
        """
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "inspect.c"
            path.write_text(code, encoding="utf-8")
            results, _ = analyze(parse(path))
            finding, = results[0].findings
            self.assertEqual(finding.trace[-2].message, "条件 n 为真")


class CommandLineTests(unittest.TestCase):
    def test_examples_and_json(self):
        proc = cli("--json", "examples/records.c", "examples/records_fixed.c")
        self.assertEqual(proc.returncode, 1, proc.stderr)
        original, fixed = json.loads(proc.stdout)
        item, = original["diagnostics"]
        self.assertEqual((item["opened"]["line"], item["location"]["line"]), (5, 12))
        self.assertEqual(fixed["diagnostics"], [])

    def test_dot_and_clean_exit(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "graph.dot"
            proc = cli("examples/records_fixed.c", "--function", "count_records", "--dot", target)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            graph = target.read_text(encoding="utf-8")
            self.assertIn("goto cleanup", graph)
            self.assertIn("shape=diamond", graph)

    def test_syntax_failure_does_not_hide_other_reports(self):
        with tempfile.TemporaryDirectory() as folder:
            broken = Path(folder) / "broken.c"
            broken.write_text("void bad( {", encoding="utf-8")
            proc = cli("--json", broken, "examples/records.c")
            self.assertEqual(proc.returncode, 2)
            error, other = json.loads(proc.stdout)
            self.assertIn("error", error)
            self.assertTrue(other["diagnostics"])

    def test_macro_and_header(self):
        with tempfile.TemporaryDirectory() as folder:
            header = Path(folder) / "helpers.h"
            header.write_text("#include <stdio.h>\nstatic void h(void) { tmpfile(); }\n",
                              encoding="utf-8")
            code = Path(folder) / "sample.c"
            code.write_text('#include "helpers.h"\n#ifdef ENABLE\n'
                            'void test(void) { /* 中文 */ tmpfile(); }\n#endif\n', encoding="utf-8")
            proc = cli("--json", code, "--", "-DENABLE")
            self.assertEqual(proc.returncode, 1, proc.stderr)
            item, = json.loads(proc.stdout)[0]["diagnostics"]
            self.assertEqual(item["function"], "test")
            self.assertEqual(item["opened"]["line"], 3)

    def test_missing_function(self):
        proc = cli("--function", "unknown", "examples/records.c")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("unknown", proc.stderr)


if __name__ == "__main__":
    unittest.main()
