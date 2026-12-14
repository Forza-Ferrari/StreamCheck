"""Build a statement CFG backwards from each statement's normal continuation."""

from dataclasses import dataclass, field

from .frontend import AST, AnalysisError, Source, children, offset, walk


@dataclass(frozen=True)
class Edge:
    target: int
    label: str = ""


@dataclass
class Node:
    kind: str
    ast: AST
    edges: list[Edge] = field(default_factory=list)

    @property
    def pos(self) -> int:
        return offset(self.ast, end=self.kind == "end")

    def label(self, source: Source) -> str:
        if self.kind == "end":
            return "函数末尾"
        if self.kind == "pass":
            return "循环入口"
        return source.snippet(self.ast)


class Graph:
    def __init__(self, source: Source, function: AST):
        self.source = source
        self.name = function["name"]
        self.params = [n for n in children(function) if n["kind"] == "ParmVarDecl"]
        body = next(n for n in children(function) if n["kind"] == "CompoundStmt")
        self.locals = {v["id"] for v in [*self.params, *walk(body)]
                       if v.get("kind") in {"VarDecl", "ParmVarDecl"}
                       and v.get("storageClass") not in {"static", "extern"}}
        self.nodes: list[Node] = []
        self.labels: dict[str, int] = {}
        self.gotos: list[Node] = []
        self.scopes: list[tuple[int, int, set[str]]] = []
        exit_id = self.add("end", body)
        self.entry = self.build(body, exit_id)
        for jump in self.gotos:
            jump.edges.append(Edge(self.labels[jump.ast["targetLabelDeclId"]]))
        self.expiring = self.scope_exits()

    def scope_exits(self) -> dict[tuple[int, int], set[str]]:
        """A jump (including continue) can skip the lexical end of a block."""
        result = {}
        for idx, node in enumerate(self.nodes):
            for edge in node.edges:
                dest = self.nodes[edge.target].pos
                for begin, end, keys in self.scopes:
                    if begin <= node.pos <= end and not begin <= dest <= end:
                        result.setdefault((idx, edge.target), set()).update(keys)
        return result

    def add(self, kind: str, ast: AST, *edges: Edge) -> int:
        self.nodes.append(Node(kind, ast, list(edges)))
        return len(self.nodes) - 1

    def build(self, ast: AST, after: int, stop: int | None = None,
              repeat: int | None = None) -> int:
        """Return the entry of ast. stop/repeat are the nearest break/continue targets."""
        kind = ast.get("kind")
        parts = children(ast)
        if kind in {None, "NullStmt"}:
            return after
        if kind in {"CompoundStmt", "ForStmt"}:
            statements = parts if kind == "CompoundStmt" else parts[:1]
            keys = {v["id"] for s in statements if s.get("kind") == "DeclStmt"
                    for v in children(s) if v.get("id") in self.locals}
            if keys:
                self.scopes.append((offset(ast), offset(ast, end=True), keys))
        if kind in {"CompoundStmt", "DeclStmt"}:
            for part in reversed(parts):
                after = self.build(part, after, stop, repeat)
            return after
        if kind == "ReturnStmt":
            return self.add("return", ast)
        if kind == "IfStmt":
            test, yes, *other = parts
            t = self.build(yes, after, stop, repeat)
            f = self.build(other[0], after, stop, repeat) if other else after
            return self.add("test", test, Edge(t, "真"), Edge(f, "假"))
        if kind in {"WhileStmt", "ForStmt", "DoStmt"}:
            init, step = {}, {}
            if kind == "ForStmt":
                init, _, test, step, body = parts
            elif kind == "WhileStmt":
                test, body = parts
            else:
                body, test = parts
            head = self.add("test", test) if test else self.add("pass", ast)
            update = self.build(step, head)
            start = self.build(body, update, after, update)
            self.nodes[head].edges = [Edge(start, "真"), Edge(after, "假")] if test else [Edge(start)]
            return start if kind == "DoStmt" else self.build(init, head)
        if kind in {"BreakStmt", "ContinueStmt"}:
            target = stop if kind == "BreakStmt" else repeat
            if target is None:
                raise AnalysisError(f"{self.name} 中的 {kind} 没有跳转目标")
            return self.add("jump", ast, Edge(target))
        if kind == "GotoStmt":
            idx = self.add("jump", ast)
            self.gotos.append(self.nodes[idx])
            return idx
        if kind == "LabelStmt":
            target = self.build(parts[-1], after, stop, repeat)
            self.labels[ast["declId"]] = target
            return target
        if kind == "AttributedStmt":
            return self.build(parts[-1], after, stop, repeat)
        if kind == "SwitchStmt":
            return self.switch(parts[0], parts[1], after, repeat)
        if kind.endswith("Stmt") and kind not in {"GCCAsmStmt", "MSAsmStmt"}:
            raise AnalysisError(f"{self.name} 中暂不支持 {kind}")
        return self.add("eval", ast, Edge(after))

    def switch(self, test: AST, body: AST, after: int, repeat: int | None) -> int:
        # Traverse in reverse so unbroken cases naturally fall through.
        statements = children(body) if body["kind"] == "CompoundStmt" else [body]
        next_id = after
        cases = []
        default = after
        for statement in reversed(statements):
            labels = []
            while statement["kind"] in {"CaseStmt", "DefaultStmt"}:
                labels.append(statement)
                statement = children(statement)[-1]
            next_id = self.build(statement, next_id, after, repeat)
            for label in labels:
                if label["kind"] == "DefaultStmt":
                    default = next_id
                else:
                    cases.append(Edge(next_id, "case " + self.source.snippet(children(label)[0])))
        return self.add("switch", test, *reversed(cases), Edge(default, "default"))
