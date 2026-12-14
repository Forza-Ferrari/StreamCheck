"""Read the main translation unit and map Clang byte offsets to source locations."""

import json
import subprocess
from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path

AST = dict


class AnalysisError(Exception):
    """A failure to produce a complete analysis for the requested input."""


def children(ast: AST) -> list[AST]:
    return ast.get("inner", [])


def walk(ast: AST):
    yield ast
    for child in children(ast):
        yield from walk(child)


def unwrap(ast: AST) -> AST:
    while ast.get("kind") in {"ImplicitCastExpr", "CStyleCastExpr", "ParenExpr",
                              "ConstantExpr", "ExprWithCleanups"}:
        ast = children(ast)[0]
    return ast


def reference(ast: AST) -> AST:
    return unwrap(ast).get("referencedDecl", {})


def callee(call: AST) -> str:
    decl = reference(children(call)[0])
    return decl.get("name", "") if decl.get("kind") == "FunctionDecl" else ""


def location(point: dict) -> dict:
    return point.get("expansionLoc", point)


def offset(ast: AST, end: bool = False) -> int:
    key = "end" if end else "begin"
    return location(ast["range"][key])["offset"]


@dataclass(frozen=True, order=True)
class Point:
    line: int
    column: int


class Source:
    def __init__(self, path: Path, raw: bytes, tree: AST):
        self.path = path
        self.raw = raw
        self.starts = [0] + [i + 1 for i, b in enumerate(raw) if b == 10]
        self.functions = {}
        for node in children(tree):
            if node["kind"] != "FunctionDecl" or "includedFrom" in location(node["loc"]):
                continue
            if any(c.get("kind") == "CompoundStmt" for c in children(node)):
                self.functions[node["name"]] = node

    def point(self, pos: int) -> Point:
        line = bisect_right(self.starts, pos)
        return Point(line, pos - self.starts[line - 1] + 1)

    def snippet(self, ast: AST) -> str:
        last = location(ast["range"]["end"])
        stop = last["offset"] + last.get("tokLen", 1)
        text = self.raw[offset(ast):stop].decode("utf-8", errors="replace")
        return " ".join(text.split())


def parse(path: Path, clang: str = "clang", flags: tuple[str, ...] = ()) -> Source:
    raw = path.read_bytes()
    command = [clang, "-x", "c", "-std=c11", *flags, "-fsyntax-only",
               "-fno-color-diagnostics", "-Xclang", "-ast-dump=json", "--", str(path)]
    result = subprocess.run(command, capture_output=True, check=False)
    if result.returncode:
        raise AnalysisError(result.stderr.decode("utf-8", errors="replace").strip()
                            or f"Clang 退出码 {result.returncode}")
    try:
        tree = json.loads(result.stdout)
    except (ValueError, UnicodeError) as error:
        raise AnalysisError(f"无法解析 Clang AST JSON，{error}") from error
    return Source(path, raw, tree)
