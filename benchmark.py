"""Measure function-level results on tests/cases.c, optionally against Clang."""

import argparse
import re
import subprocess
from pathlib import Path

from streamcheck.frontend import Source, offset, parse
from streamcheck.solver import analyze

CASES = Path(__file__).resolve().parent / "tests" / "cases.c"


def labels(source: Source) -> dict[str, bool]:
    actual = {}
    for name in source.functions:
        label = name.removeprefix("limit_")
        if label.startswith(("bad_", "ok_")):
            actual[name] = label.startswith("bad_")
    return actual


def clang_leaks(source: Source, clang: str) -> tuple[str, set[str]]:
    # The checker moved from alpha.unix.Stream to unix.Stream in newer Clang.
    available = ""
    for option in ("-analyzer-checker-help", "-analyzer-checker-help-alpha"):
        help_text = subprocess.run([clang, "-cc1", option], capture_output=True, text=True)
        available += help_text.stdout + help_text.stderr
    match = re.search(r"^\s*((?:alpha\.)?unix\.Stream)\s", available, re.MULTILINE)
    if not match:
        raise RuntimeError("此 Clang 未提供 unix.Stream 或 alpha.unix.Stream")
    checker = match.group(1)
    command = [clang, "--analyze", "-std=c11", "-fno-color-diagnostics",
               "-Xanalyzer", f"-analyzer-checker={checker}",
               "-Xanalyzer", "-analyzer-output=text", str(source.path)]
    result = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace")
    if result.returncode:
        raise RuntimeError(result.stderr)
    warnings = set()
    for message in result.stderr.splitlines():
        line = re.search(r":(\d+):\d+: warning: (.*)", message)
        if not line or f"[{checker}]" not in message:
            continue
        if not re.search(r"never closed|resource leak|[Nn]ot closed", line[2], re.I):
            continue
        for name, fn in source.functions.items():
            first = source.point(offset(fn)).line
            last = source.point(offset(fn, end=True)).line
            if first <= int(line[1]) <= last:
                warnings.add(name)
    if not warnings:
        raise RuntimeError("未识别到 Clang 泄漏告警，请检查此版本的诊断格式")
    return checker, warnings


def measure(name: str, expected: dict[str, bool], warned: set[str]) -> None:
    positives = {fn for fn, value in expected.items() if value}
    negatives = set(expected) - positives
    tp, fp = len(positives & warned), len(negatives & warned)
    tn, fn = len(negatives - warned), len(positives - warned)
    precision = tp / (tp + fp) if tp + fp else 0
    recall = tp / (tp + fn) if tp + fn else 0
    print(f"{name:<22} {tp:>3} {fp:>3} {tn:>3} {fn:>3}  {precision:>9.1%} {recall:>8.1%}")
    for kind, errors in [("FP", negatives & warned), ("FN", positives - warned)]:
        if errors:
            print(f"  {kind}  {', '.join(sorted(errors))}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clang", default="clang")
    parser.add_argument("--compare-clang", action="store_true")
    args = parser.parse_args()
    source = parse(CASES, args.clang)
    expected = labels(source)
    print(f"{len(expected)} functions, {sum(expected.values())} with a leak")
    print("Analyzer                TP  FP  TN  FN  Precision   Recall")
    for title, enable in [("Without summaries", False), ("StreamCheck", True)]:
        results, _ = analyze(source, use_summaries=enable)
        warned = {r.graph.name for r in results if r.findings}
        measure(title, expected, warned)
    if args.compare_clang:
        checker, warned = clang_leaks(source, args.clang)
        measure(f"Clang {checker}", expected, warned)


if __name__ == "__main__":
    main()
