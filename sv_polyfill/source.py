"""Source files, syntax-tree helpers and position-based text edits.

Every rewrite is expressed as an Edit on the original text of one file:
replace the half-open byte range [start, end) with `text` (start == end is an
insertion).  Text outside all edits is copied unchanged.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

import pyslang
from pyslang.syntax import SyntaxKind, SyntaxNode, SyntaxTree


class PolyfillError(Exception):
    """A construct a rule must rewrite but cannot handle safely."""


@dataclass
class Edit:
    start: int
    end: int
    text: str
    rule: str
    prio: int = 0          # order of insertions at the same offset (low first)
    seq: int = 0           # creation order, final tie breaker


@dataclass
class Note:
    rule: str
    line: int
    message: str
    level: str = "info"    # info | warning | error


class SourceFile:
    def __init__(self, path: str, tree: SyntaxTree, text: str):
        self.path = path
        self.tree = tree
        self.text = text
        self.edits: list[Edit] = []
        self.notes: list[Note] = []
        self._seq = 0
        self._line_starts = [0]
        for i, ch in enumerate(text):
            if ch == "\n":
                self._line_starts.append(i + 1)
        first = tree.root.getFirstToken()
        self.buffer_id = first.location.buffer.id if first is not None else None

    # ---- positions -----------------------------------------------------
    def line_of(self, offset: int) -> int:
        lo, hi = 0, len(self._line_starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self._line_starts[mid] <= offset:
                lo = mid
            else:
                hi = mid - 1
        return lo + 1

    def _check_loc(self, loc) -> int:
        if loc.buffer.id != self.buffer_id:
            raise PolyfillError(
                f"{self.path}: construct comes from a macro expansion or include; "
                "position-based rewriting is not possible here")
        return loc.offset

    def tok_start(self, tok) -> int:
        return self._check_loc(tok.range.start)

    def tok_end(self, tok) -> int:
        return self._check_loc(tok.range.end)

    def node_start(self, node) -> int:
        return self._check_loc(node.sourceRange.start)

    def node_end(self, node) -> int:
        return self._check_loc(node.sourceRange.end)

    def node_text(self, node) -> str:
        return self.text[self.node_start(node):self.node_end(node)]

    # ---- edits ---------------------------------------------------------
    def add_edit(self, start: int, end: int, text: str, rule: str, prio: int = 0):
        self._seq += 1
        self.edits.append(Edit(start, end, text, rule, prio, self._seq))

    def insert(self, offset: int, text: str, rule: str, prio: int = 0):
        self.add_edit(offset, offset, text, rule, prio)

    def note(self, rule: str, offset: int, message: str, level: str = "info"):
        self.notes.append(Note(rule, self.line_of(offset), message, level))

    def _resolved_edits(self) -> list[Edit]:
        """Sort edits; drop edits nested inside a replacement (the outer
        replacement discards that text anyway); reject partial overlaps."""
        eds = sorted(self.edits, key=lambda e: (e.start, e.end != e.start, e.prio, e.seq))
        repl = [e for e in eds if e.end > e.start]

        def inside(e, r):  # e strictly nested in replacement r
            if e.start == e.end:
                return r.start < e.start < r.end
            return r.start <= e.start and e.end <= r.end and (r.start, r.end) != (e.start, e.end)

        out = []
        for e in eds:
            if any(r is not e and inside(e, r) for r in repl):
                continue
            if e.end > e.start:
                for r in repl:
                    if r is e or inside(e, r) or inside(r, e):
                        continue
                    if r.start < e.end and e.start < r.end:
                        raise PolyfillError(
                            f"{self.path}:{self.line_of(e.start)}: overlapping edits from rules "
                            f"{e.rule} and {r.rule}")
            out.append(e)
        return out

    def render(self, start: int = 0, end: int | None = None) -> str:
        """Text of [start, end) with the edits inside it applied.  Insertions
        exactly on the boundaries are excluded unless the whole file is
        rendered."""
        whole = end is None or (start == 0 and end == len(self.text))
        if end is None:
            end = len(self.text)
        res = []
        pos = start
        for e in self._resolved_edits():
            if e.start < start or e.end > end:
                continue
            if not whole and e.start == e.end and e.start in (start, end):
                continue
            res.append(self.text[pos:e.start])
            res.append(e.text)
            pos = e.end
        res.append(self.text[pos:end])
        return "".join(res)

    def output(self) -> str:
        return self.render()

    @property
    def changed(self) -> bool:
        return bool(self.edits)


# ---- tree helpers --------------------------------------------------------

def children(node):
    if isinstance(node, SyntaxNode):
        for c in node:
            yield c


def walk(node):
    """Pre-order walk over syntax nodes (tokens excluded)."""
    stack = [node]
    while stack:
        n = stack.pop()
        if isinstance(n, SyntaxNode):
            yield n
            kids = [c for c in n if isinstance(c, SyntaxNode)]
            stack.extend(reversed(kids))


def tokens(node):
    """All non-missing tokens under node, in source order."""
    if not isinstance(node, SyntaxNode):
        if node and not node.isMissing:
            yield node
        return
    for c in node:
        yield from tokens(c)


def ancestors(node):
    p = node.parent
    while p is not None:
        yield p
        p = p.parent


def flat_text(node, replace=None) -> str:
    """Single-line rendering of node from its tokens: comments dropped, any
    whitespace collapsed to one space.  `replace` maps the id() of a syntax
    node (or token start offset) to replacement text."""
    out = []
    first = True

    def emit(text, trivia):
        nonlocal first
        if not first and trivia:
            out.append(" ")
        out.append(text)
        first = False

    def rec(n):
        if isinstance(n, SyntaxNode):
            if replace is not None:
                key = node_key(n)
                if key in replace:
                    ft = n.getFirstToken()
                    emit(replace[key], bool(ft.trivia) if ft is not None else False)
                    return
            for c in n:
                rec(c)
        elif n and not n.isMissing:
            emit(n.rawText, bool(n.trivia))

    rec(node)
    return "".join(out)


def node_key(n):
    return (n.sourceRange.start.offset, n.sourceRange.end.offset, str(n.kind))


def parse_file(path: str, defines=None, include_dirs=None) -> SourceFile:
    with open(path, "r", newline="") as f:
        text = f.read()
    sm = pyslang.SourceManager()
    po = pyslang.parsing.PreprocessorOptions()
    if defines:
        po.predefines = list(defines)
    if include_dirs:
        po.additionalIncludePaths = list(include_dirs)
    tree = SyntaxTree.fromFile(os.path.abspath(path), sm, pyslang.Bag([po]))
    errs = [d for d in tree.diagnostics if d.isError()]
    if errs:
        msg = pyslang.DiagnosticEngine.reportAll(sm, tree.diagnostics)
        raise PolyfillError(f"{path}: parse errors\n{msg}")
    return SourceFile(path, tree, text)


def elems(seplist):
    """Elements of a separated list (drops the separator tokens)."""
    if seplist is None:
        return []
    return [x for x in seplist if isinstance(x, SyntaxNode)]


def unwrap_expr(e):
    """Strip the property/sequence wrappers slang puts around port connection
    and system task argument expressions."""
    while e is not None and e.kind in (SyntaxKind.SimplePropertyExpr, SyntaxKind.SimpleSequenceExpr):
        e = e.expr
    return e
