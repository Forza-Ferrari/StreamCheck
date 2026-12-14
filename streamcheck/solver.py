"""Forward worklist solver, witness reconstruction, and local function summaries."""

from collections import deque
from dataclasses import dataclass

from .cfg import Graph, Node
from .domain import PROBE, Event, Handle, State, Step
from .frontend import AnalysisError, Source, callee, children, walk
from .transfer import OPENERS, Summaries, Transfer

Key = tuple[int, State]


@dataclass(frozen=True)
class Finding:
    code: str
    site: int
    pos: int
    trace: tuple[Event, ...]

    @property
    def reason(self) -> str:
        return "函数退出时文件流可能未关闭" if self.code == "FL001" else "可能丢失文件流的最后一个局部引用"


@dataclass
class Result:
    graph: Graph
    findings: list[Finding]
    counts: list[int]
    must_close: bool = False


def successors(node: Node, state: State, transfer: Transfer):
    start = Step(state)
    if node.kind == "test":
        for test in transfer.condition(node.ast, start):
            edge = node.edges[0 if test.value else 1]
            label = node.label(transfer.graph.source)
            yield edge, test.note(node.pos, f"条件 {label} 为{edge.label}")
    elif node.kind == "switch":
        for step in transfer.eval(node.ast, start):
            for edge in node.edges:
                yield edge, step.note(node.pos, f"进入 {edge.label} 分支")
    elif node.kind == "jump":
        yield node.edges[0], start.note(node.pos, node.label(transfer.graph.source))
    elif node.kind == "pass":
        yield node.edges[0], start
    elif node.kind == "eval":
        for step in transfer.eval(node.ast, start):
            yield node.edges[0], step
    elif node.kind == "return" and children(node.ast):
        for step in transfer.eval(children(node.ast)[0], start):
            if isinstance(step.value, Handle):
                step = Step(step.state.escape(step.value), None, step.events)
            yield None, step
    else:
        yield None, start


def witness(parents: dict[Key, tuple[Key, tuple[Event, ...]]], key: Key,
            current: tuple[Event, ...]) -> tuple[Event, ...]:
    chunks = [current]
    while key in parents:
        key, events = parents[key]
        chunks.append(events)
    return tuple(event for chunk in reversed(chunks) for event in chunk)


def solve(graph: Graph, summaries: Summaries, limit: int, probe: str | None = None) -> Result:
    """Each (node, state) pair is scheduled once. Join is set union, not fieldwise union."""
    transfer = Transfer(graph, summaries)
    initial = State()
    if probe is not None:
        initial = State(live=frozenset({PROBE})).bind(probe, PROBE)
    first = (graph.entry, initial)
    work = deque([first])
    seen = {first}
    parents = {}
    counts = [0] * len(graph.nodes)
    findings: dict[tuple[str, int, int], Finding] = {}
    exit_seen = False
    closed_on_all_exits = True

    while work:
        key = work.popleft()
        idx, state = key
        counts[idx] += 1
        node = graph.nodes[idx]
        for edge, step in successors(node, state, transfer):
            after = step.state
            if edge is None:
                exit_seen = True
                if PROBE in after.live:
                    closed_on_all_exits = False
                lost = after.live - {PROBE}
                code = "FL001"
                message = "到达函数末尾" if node.kind == "end" else node.label(graph.source)
            else:
                expiring = graph.expiring.get((idx, edge.target))
                if expiring:
                    after = after.forget(expiring)
                lost = after.orphans()
                code = "FL002"
                message = "离开作用域后已无局部引用" if expiring else "语句结束后已无局部引用"

            for handle in lost:
                ident = (code, handle.site, node.pos)
                if probe is None and ident not in findings:
                    trace = witness(parents, key, step.events + (Event(node.pos, message),))
                    findings[ident] = Finding(code, handle.site, node.pos, trace)
                after = after.release(handle)

            if edge is None:
                continue
            dest = (edge.target, after)
            if dest in seen:
                continue
            if len(seen) >= limit:
                raise AnalysisError(f"{graph.name} 超过 {limit} 个程序点与状态组合，请调整 --max-states")
            seen.add(dest)
            if probe is None:
                parents[dest] = (key, step.events)
            work.append(dest)

    ordered = sorted(findings.values(), key=lambda f: (f.pos, f.site, f.code))
    return Result(graph, ordered, counts, exit_seen and closed_on_all_exits)


def infer(graphs: dict[str, Graph], calls: dict[str, set[str]], limit: int) -> Summaries:
    """Propagate proven closing effects from fclose through direct local calls."""
    summaries: Summaries = {}
    changed = True
    while changed:
        changed = False
        for name, graph in graphs.items():
            if calls[name].isdisjoint({"fclose", *summaries}):
                continue
            for i, param in enumerate(graph.params):
                type_info = param["type"]
                spelling = type_info.get("desugaredQualType", type_info["qualType"])
                if "*" not in spelling or i in summaries.get(name, set()):
                    continue
                if solve(graph, summaries, limit, param["id"]).must_close:
                    summaries.setdefault(name, set()).add(i)
                    changed = True
    return summaries


def analyze(source: Source, use_summaries: bool = True, limit: int = 50000,
            function: str | None = None) -> tuple[list[Result], Summaries]:
    if function is not None and function not in source.functions:
        raise AnalysisError(f"主文件中未找到函数定义 {function}")
    calls = {name: {callee(c) for c in walk(fn) if c.get("kind") == "CallExpr"}
             for name, fn in source.functions.items()}
    # Only functions that open streams or transitively call fclose need a CFG.
    relevant = {name for name, targets in calls.items() if targets & OPENERS}
    if use_summaries:
        closing = {"fclose"}
        while True:
            added = {name for name, targets in calls.items() if targets & closing} - closing
            if not added:
                break
            closing.update(added)
        relevant.update(closing)
    if function:
        relevant.add(function)
    graphs = {name: Graph(source, fn) for name, fn in source.functions.items() if name in relevant}
    summaries = infer(graphs, calls, limit) if use_summaries else {}
    results = [solve(graph, summaries, limit) for name, graph in graphs.items()
               if name == function or (function is None and calls[name] & OPENERS)]
    return results, summaries
