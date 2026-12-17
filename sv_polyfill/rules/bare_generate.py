"""bare-generate: wrap generate if/for/case constructs that are not inside a
generate region in `generate ... endgenerate`.

Verilog-2005 made the generate region optional, but Quartus Standard still
requires it.  The keywords are inserted on the same lines as the construct's
first and last token so line numbers are preserved.  Only constructs whose
parent is a design unit body need it: nested constructs live inside a
generate block that is (after wrapping) inside a region already.
"""

from pyslang.syntax import SyntaxKind

from ..design import GENERATE_CONSTRUCTS, DESIGN_UNIT_KINDS

NAME = "bare-generate"
DESCRIPTION = "wrap module-scope generate if/for/case in generate/endgenerate"


def apply(design, files):
    for f in files:
        for unit in f.tree.root.members:
            if unit.kind not in DESIGN_UNIT_KINDS:
                continue
            for item in unit.members:
                if item.kind in GENERATE_CONSTRUCTS:
                    s, e = f.node_start(item), f.node_end(item)
                    # prio: `generate` goes before anything else inserted at s
                    f.insert(s, "generate ", NAME, prio=-10)
                    f.insert(e, " endgenerate", NAME, prio=10)
                    f.note(NAME, s, f"wrapped {item.kind.name[:-8].lower()} generate construct")
