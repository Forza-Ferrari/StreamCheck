"""Edge-sensitive transfer functions for C expressions with file-stream effects."""

from collections.abc import Iterator

from .cfg import Graph
from .domain import Handle, Sign, Step, Value, truth
from .frontend import AST, AnalysisError, callee, children, offset, reference, unwrap

OPENERS = {"fopen", "tmpfile"}
Summaries = dict[str, set[int]]


def compare(op: str, left: Value, right: Value) -> Value:
    if left is None or right is None:
        return None
    if op in ("==", "!="):
        if left == Sign.NONZERO or right == Sign.NONZERO:
            if left != 0 and right != 0:
                return None
        if isinstance(left, Handle) and isinstance(right, int) and right != 0:
            return None
        if isinstance(right, Handle) and isinstance(left, int) and left != 0:
            return None
        return int((left == right) == (op == "=="))
    if isinstance(left, int) and isinstance(right, int):
        return {"<": int(left < right), ">": int(left > right),
                "<=": int(left <= right), ">=": int(left >= right)}.get(op)
    return None


class Transfer:
    def __init__(self, graph: Graph, summaries: Summaries):
        self.graph = graph
        self.summaries = summaries

    def assign(self, decl: AST, step: Step, pos: int) -> Step:
        key = decl.get("id")
        value = step.value
        if key in self.graph.locals:
            state = step.state.bind(key, value)
            changed = Step(state, value, step.events)
            if isinstance(value, Handle):
                return changed.note(pos, f"{decl['name']} 指向该文件流")
            return changed
        if isinstance(value, Handle):
            return Step(step.state.escape(value), value, step.events).note(pos, "文件流存入非局部位置")
        return step

    def condition(self, expr: AST, start: Step) -> Iterator[Step]:
        """Yield concrete truth alternatives, respecting C short-circuiting."""
        expr = unwrap(expr)
        op = expr.get("opcode")
        parts = children(expr)
        if op == "!":
            for outcome in self.condition(parts[0], start):
                yield outcome.result(int(not outcome.value))
            return
        if op in {"&&", "||"}:
            for left in self.condition(parts[0], start):
                if bool(left.value) == (op == "||"):
                    yield left
                else:
                    yield from self.condition(parts[1], left)
            return
        for outcome in self.eval(expr, start):
            known = truth(outcome.value)
            if known is not None:
                yield outcome.result(int(known))
                continue
            for decision in (1, 0):
                state = outcome.state
                key = reference(expr).get("id")
                if key in self.graph.locals:
                    state = state.bind(key, Sign.NONZERO if decision else 0)
                yield Step(state, decision, outcome.events)

    def eval(self, expr: AST, start: Step) -> Iterator[Step]:
        expr = unwrap(expr)
        kind = expr["kind"]
        parts = children(expr)
        op = expr.get("opcode")
        pos = offset(expr)
        if kind in {"IntegerLiteral", "CharacterLiteral"}:
            yield start.result(int(expr["value"]))
        elif kind == "DeclRefExpr":
            yield start.result(start.state.lookup(reference(expr)["id"]))
        elif kind == "VarDecl":
            if "init" in expr:
                init = next(c for c in parts if not c["kind"].endswith("Attr"))
                for step in self.eval(init, start):
                    yield self.assign(expr, step, pos)
            else:
                yield self.assign(expr, start.result(None), pos)
        elif kind == "CallExpr":
            yield from self.call(expr, start)
        elif kind == "ConditionalOperator":
            for test in self.condition(parts[0], start):
                yield from self.eval(parts[1 if test.value else 2], test)
        elif op in {"!", "&&", "||"}:
            yield from self.condition(expr, start)
        elif op == "=" or kind == "CompoundAssignOperator":
            for right in self.eval(parts[1], start):
                value = right if op == "=" else right.result(None)
                yield self.assign(reference(parts[0]), value, pos)
        elif kind == "BinaryOperator":
            for left in self.eval(parts[0], start):
                for right in self.eval(parts[1], left):
                    if op == ",":
                        yield right
                    else:
                        yield right.result(compare(op, left.value, right.value))
        elif kind == "UnaryOperator":
            for step in self.eval(parts[0], start):
                if op in {"++", "--"}:
                    yield self.assign(reference(parts[0]), step.result(None), pos)
                elif op in {"+", "-"} and isinstance(step.value, int):
                    yield step.result(-step.value if op == "-" else step.value)
                else:
                    yield step.result(None)
        elif kind in {"UnaryExprOrTypeTraitExpr", "OffsetOfExpr", "StringLiteral",
                      "FloatingLiteral", "PredefinedExpr", "EnumConstantDecl", "TypedefDecl",
                      "RecordDecl", "EnumDecl"}:
            yield start.result(None)
        elif kind in {"StmtExpr", "GenericSelectionExpr", "BinaryConditionalOperator",
                      "GCCAsmStmt", "MSAsmStmt", "ChooseExpr"}:
            raise AnalysisError(f"{self.graph.name} 中暂不支持 {kind}")
        else:
            # Preserve nested calls in subscripts and aggregate initializers.
            for step, _ in self.arguments(parts, start):
                yield step.result(None)

    def arguments(self, args: list[AST], start: Step):
        alternatives = [(start, ())]
        for arg in args:
            alternatives = [(out, values + (out.value,))
                            for step, values in alternatives for out in self.eval(arg, step)]
        yield from alternatives

    def call(self, expr: AST, start: Step) -> Iterator[Step]:
        name = callee(expr)
        pos = offset(expr)
        for step, values in self.arguments(children(expr)[1:], start):
            # An output argument such as scanf("%d", &n) invalidates facts about n.
            # Indirect updates of FILE ** are outside the local alias model.
            for argument in children(expr)[1:]:
                arg = unwrap(argument)
                if arg["kind"] == "UnaryOperator" and arg.get("opcode") == "&":
                    key = reference(children(arg)[0]).get("id")
                    if key in self.graph.locals and not isinstance(step.state.lookup(key), Handle):
                        step = Step(step.state.bind(key, None), step.value, step.events)
            if name in OPENERS:
                opened, handle = step.state.acquire(pos)
                yield Step(opened, handle, step.events).note(pos, f"{name} 打开成功")
                yield step.result(0).note(pos, f"{name} 打开失败")
                continue
            if name in {"exit", "_Exit", "abort", "quick_exit"}:
                continue
            targets = {0} if name == "fclose" else self.summaries.get(name, set())
            for index in sorted(targets):
                if index < len(values) and isinstance(values[index], Handle):
                    handle = values[index]
                    if handle in step.state.live:
                        state = step.state.release(handle)
                        step = Step(state, None, step.events).note(pos, f"{name} 关闭文件流")
            yield step.result(None)
