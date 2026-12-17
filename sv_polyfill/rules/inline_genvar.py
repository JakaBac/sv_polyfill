"""inline-genvar: `for (genvar k = ...)` -> `genvar k; for (k = ...)`.

The declaration is placed on the same line, directly before the loop, in the
nearest enclosing scope that has a member list (design unit body or a
begin/end generate block).  A scope gets one declaration per genvar name even
if several sequential loops use it (Verilog-2005 allows reusing a genvar in
loops that are not nested).  A nested loop that reuses the name of an
enclosing loop's genvar is always in a deeper begin/end scope or in an
implicit block; the latter is reported as an error.
"""

from pyslang.syntax import SyntaxKind

from ..design import SCOPE_KINDS, DESIGN_UNIT_KINDS
from ..source import PolyfillError, walk

NAME = "inline-genvar"
DESCRIPTION = "move inline `genvar` declarations of generate loops in front of the loop"


def _member_container(node):
    """(container, item): nearest ancestor with a member list, and the item
    of that list that contains node."""
    item = node
    p = node.parent
    while p is not None:
        if p.kind in SCOPE_KINDS:
            return p, item
        if p.kind == SyntaxKind.GenerateRegion:
            # a generate region is not a scope; its members belong to the
            # enclosing design unit, but insert inside the region
            return p, item
        item = p
        p = p.parent
    raise PolyfillError("loop generate outside of any design unit")


def _scope_key(container):
    # generate regions are transparent for name scoping
    c = container
    while c.kind == SyntaxKind.GenerateRegion:
        c = c.parent
    return (c.sourceRange.start.offset, c.sourceRange.end.offset, str(c.kind))


def apply(design, files):
    for f in files:
        declared = {}   # scope key -> set of names already declared by us
        for n in walk(f.tree.root):
            if n.kind != SyntaxKind.LoopGenerate or not n.genvar:
                continue
            name = n.identifier.valueText
            container, item = _member_container(n)
            key = _scope_key(container)
            names = declared.setdefault(key, set())
            # remove the `genvar` keyword and the whitespace after it
            gs = f.tok_start(n.genvar)
            ie = f.tok_start(n.identifier)
            f.add_edit(gs, ie, "", NAME)
            if item is not n and _encloses_loop_with_genvar(item, n, name):
                raise PolyfillError(f"{f.path}:{f.line_of(gs)}: nested loop reuses genvar '{name}' "
                                    "in an implicit generate block; add begin/end")
            if name not in names:
                names.add(name)
                f.insert(f.node_start(item), f"genvar {name}; ", NAME, prio=-5)
                f.note(NAME, gs, f"declared genvar {name} before the loop")
            else:
                f.note(NAME, gs, f"reused genvar {name} declared for an earlier loop in this scope")


def _up_to(n, item):
    p = n.parent
    while p is not None and p is not item:
        yield p
        if p.sourceRange.start.offset == item.sourceRange.start.offset and p.kind == item.kind:
            break
        p = p.parent


def _encloses_loop_with_genvar(item, loop, name):
    """True if `item` (the container member holding `loop`) is itself, or
    contains, another loop with an inline genvar of the same name that
    encloses `loop`."""
    for a in _up_to(loop, item):
        if a.kind == SyntaxKind.LoopGenerate and a.genvar \
                and a.identifier.valueText == name:
            return True
    if item.kind == SyntaxKind.LoopGenerate and item.genvar \
            and item.identifier.valueText == name and item.sourceRange.start.offset != loop.sourceRange.start.offset:
        return True
    return False
