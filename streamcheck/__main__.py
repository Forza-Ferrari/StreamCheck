"""Command line entry point. The analyzer never executes the input program."""

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from .frontend import AnalysisError, parse
from .solver import Result, analyze


def diagnostics(result: Result) -> list[dict]:
    source = result.graph.source
    items = []
    for finding in result.findings:
        trace = [{**asdict(source.point(event.pos)), "message": event.message}
                 for event in finding.trace]
        items.append({"function": result.graph.name, "code": finding.code,
                      "message": finding.reason, "opened": asdict(source.point(finding.site)),
                      "location": asdict(source.point(finding.pos)), "trace": trace})
    return items


def dot(result: Result) -> str:
    graph = result.graph
    lines = ["digraph CFG {", '  node [shape=box, fontname="sans-serif"];',
             "  entry [shape=oval];", f"  entry -> n{graph.entry};"]
    problems = {finding.pos for finding in result.findings}
    for idx, node in enumerate(graph.nodes):
        line = graph.source.point(node.pos).line
        label = f"L{line}  {node.label(graph.source)}\nIN: {result.counts[idx]} state(s)"
        attrs = [f"label={json.dumps(label, ensure_ascii=False)}"]
        if node.kind in {"test", "switch"}:
            attrs.append("shape=diamond")
        if node.pos in problems:
            attrs.extend(['color="#b43822"', "penwidth=2"])
        elif not result.counts[idx]:
            attrs.append('color="#b5bfca"')
        lines.append(f"  n{idx} [{', '.join(attrs)}];")
        for edge in node.edges:
            label = json.dumps(edge.label, ensure_ascii=False)
            lines.append(f"  n{idx} -> n{edge.target} [label={label}];")
    return "\n".join(lines + ["}", ""])


def print_text(report: dict) -> None:
    path = report["file"]
    if "error" in report:
        print(f"{path}: 分析失败\n{report['error']}", file=sys.stderr)
        return
    for item in report["diagnostics"]:
        loc, opened = item["location"], item["opened"]
        print(f"{path}:{loc['line']}:{loc['column']}: {item['code']} "
              f"{item['function']}  {item['message']}（打开点 {opened['line']}:{opened['column']}）")
        for event in item["trace"]:
            print(f"    {event['line']:>4}:{event['column']:<3}  {event['message']}")
    print(f"{path}  求解 {len(report['states'])} 个函数，"
          f"{sum(report['states'].values())} 个程序点与状态组合，"
          f"{len(report['diagnostics'])} 条告警")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="streamcheck", description="静态检测 C 程序中的文件流关闭遗漏")
    parser.add_argument("files", nargs="+", type=Path, help="一个或多个 C 源文件")
    parser.add_argument("--clang", default="clang", help="Clang 可执行文件")
    parser.add_argument("--json", action="store_true", help="输出 JSON 数组")
    parser.add_argument("--no-summaries", action="store_true", help="关闭过程间摘要")
    parser.add_argument("--function", help="只检查指定函数")
    parser.add_argument("--dot", type=Path, help="导出指定函数的 CFG，须与 --function 同用")
    parser.add_argument("--max-states", type=int, default=50000, help="每次求解允许的状态数")
    cut = argv.index("--") if "--" in argv else len(argv)
    args = parser.parse_args(argv[:cut])
    flags = tuple(argv[cut + 1:])
    if args.max_states < 1:
        parser.error("--max-states 必须为正数")
    if args.dot and (len(args.files) != 1 or not args.function or args.dot.suffix.lower() != ".dot"):
        parser.error("--dot 需要一个输入文件、--function 和 .dot 输出路径")
    if args.dot and args.dot.resolve() == args.files[0].resolve():
        parser.error("输入文件和输出文件不能相同")
    reports = []
    status = 0
    for path in args.files:
        report = {"file": str(path)}
        try:
            source = parse(path, args.clang, flags)
            results, summaries = analyze(source, not args.no_summaries, args.max_states, args.function)
            if args.dot:
                args.dot.write_text(dot(results[0]), encoding="utf-8")
            report["summaries"] = {name: sorted(v) for name, v in summaries.items()}
            report["states"] = {r.graph.name: sum(r.counts) for r in results}
            report["diagnostics"] = [d for result in results for d in diagnostics(result)]
            if report["diagnostics"]:
                status = max(status, 1)
        except (AnalysisError, OSError, RecursionError) as error:
            report["error"] = str(error)
            status = 2
        reports.append(report)
        if not args.json:
            print_text(report)
    if args.json:
        print(json.dumps(reports, ensure_ascii=False, indent=2))
    return status


if __name__ == "__main__":
    for output in (sys.stdout, sys.stderr):
        if not output.isatty():
            output.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
