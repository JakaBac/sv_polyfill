"""loop-block-names: give unnamed generate loop blocks their implicit name.

IEEE 1800 names an unnamed generate block `genblk<n>`, n being the position
of its generate construct among the generate constructs of the enclosing
scope (1-based).  Quartus Standard rejects unnamed loop blocks (error 10644
"this block requires a name"), so the rule writes that implicit name
explicitly: `for (...) begin` -> `for (...) begin : genblk2`.  The
hierarchy (and every hierarchical name) is therefore unchanged.
"""

from pyslang.syntax import SyntaxKind

from ..design import scope_of, is_generate_body, GENERATE_CONSTRUCTS
from ..source import PolyfillError, walk, tokens

NAME = "loop-block-names"
DESCRIPTION = "unnamed generate loop blocks -> explicit IEEE implicit name genblk<n>"


def _scope_members(scope):
    """Generate constructs directly in a scope, generate regions flattened."""
    out = []

    def rec(members):
        for m in members:
            if m.kind == SyntaxKind.GenerateRegion:
                rec(m.members)
            elif m.kind in GENERATE_CONSTRUCTS:
                out.append(m)
    rec(scope.members)
    return out


def _same(a, b):
    return a.kind == b.kind and a.sourceRange.start.offset == b.sourceRange.start.offset


def apply(design, files):
    for f in files:
        for n in walk(f.tree.root):
            if n.kind != SyntaxKind.LoopGenerate:
                continue
            blk = n.block
            if blk.kind == SyntaxKind.GenerateBlock and (blk.beginName is not None or blk.label is not None):
                continue
            if n.parent is not None and is_generate_body(n.parent, n):
                num = 1   # sole item of an implicit block
                scope = n
            else:
                scope = scope_of(n)
                if scope is None or not hasattr(scope, "members"):
                    raise PolyfillError(f"{f.path}:{f.line_of(f.node_start(n))}: cannot determine the scope "
                                        "of an unnamed generate loop")
                cons = _scope_members(scope)
                idx = [i for i, c in enumerate(cons) if _same(c, n)]
                if not idx:
                    raise PolyfillError(f"{f.path}:{f.line_of(f.node_start(n))}: generate loop not found in "
                                        "its scope")
                num = idx[0] + 1
            name = f"genblk{num}"
            # LRM: leading zeros are added if the name conflicts with an
            # explicit declaration; not handled, report instead
            if any(t.kind.name == "Identifier" and t.valueText == name for t in tokens(scope)):
                raise PolyfillError(f"{f.path}:{f.line_of(f.node_start(n))}: identifier {name} already used "
                                    "in scope; implicit block name would get leading zeros")
            if blk.kind == SyntaxKind.GenerateBlock:
                f.insert(f.tok_end(blk.begin), f" : {name}", NAME)
            else:
                f.insert(f.node_start(blk), f"begin : {name} ", NAME, prio=-20)
                f.insert(f.node_end(blk), " end", NAME, prio=-20)
            f.note(NAME, f.node_start(n), f"named generate loop block {name}")
