"""port-defaults: input port default values (`input logic en = 1'b0`).

Quartus Standard rejects them (error 10231 "value cannot be assigned to
input").  The rule removes the default from the port declaration and, to
keep the meaning, connects the default value explicitly at every
instantiation (in the processed files) that omits the port.  Only constant
defaults without identifiers are supported, because the value is moved from
the child's scope to the parent's.  A `.port()` connection (explicitly
unconnected) does not use the default (IEEE 1800-2017 23.2.2.4) and is left
alone.
"""

from pyslang.syntax import SyntaxKind

from ..source import PolyfillError, walk, elems, tokens, flat_text

NAME = "port-defaults"
DESCRIPTION = "input port default values -> explicit connections at instantiations that omit the port"


def _defaults(md):
    """[(port name, declarator, default expr)] for ANSI ports with defaults."""
    res = []
    ports = md.header.ports
    if ports is None or ports.kind != SyntaxKind.AnsiPortList:
        return res
    for p in elems(ports.ports):
        if p.kind != SyntaxKind.ImplicitAnsiPort:
            continue
        d = p.declarator
        if d.initializer is None:
            continue
        res.append((d.name.valueText, d, d.initializer))
    return res


def apply(design, files):
    fileset = {id(f) for f in files}
    defaults = {}
    for md in design.modules.values():
        if id(md.file) not in fileset:
            continue
        ds = _defaults(md)
        if not ds:
            continue
        f = md.file
        vals = {}
        for name, decl, init in ds:
            expr = init.expr
            if any(n.kind in (SyntaxKind.IdentifierName, SyntaxKind.IdentifierSelectName, SyntaxKind.ScopedName)
                   for n in walk(expr)):
                raise PolyfillError(f"{f.path}:{f.line_of(f.node_start(init))}: default of port {name} "
                                    "references identifiers; cannot move it to the instantiation")
            vals[name] = flat_text(expr)
            # remove ` = <expr>` including the whitespace before '='
            toks = list(tokens(decl))
            eq_i = [i for i, t in enumerate(toks) if t.kind.name == "Equals"][0]
            start = f.tok_end(toks[eq_i - 1])
            f.add_edit(start, f.node_end(init), "", NAME)
            f.note(NAME, start, f"removed default '{vals[name]}' of input port {name}")
        defaults[md.name] = vals

    used = set()
    for f in files:
        for n in walk(f.tree.root):
            if n.kind != SyntaxKind.HierarchyInstantiation or n.type.valueText not in defaults:
                continue
            child = design.modules[n.type.valueText]
            vals = defaults[child.name]
            used.add(child.name)
            for inst in elems(n.instances):
                conns = elems(inst.connections)
                named = set()
                for c in conns:
                    if c.kind == SyntaxKind.NamedPortConnection:
                        named.add(c.name.valueText)
                    elif c.kind in (SyntaxKind.OrderedPortConnection, SyntaxKind.EmptyPortConnection):
                        raise PolyfillError(f"{f.path}:{f.line_of(f.node_start(inst))}: ordered port "
                                            f"connections to {child.name}, which has port defaults")
                    elif c.kind == SyntaxKind.WildcardPortConnection:
                        raise PolyfillError(f"{f.path}:{f.line_of(f.node_start(inst))}: .* connection to "
                                            f"{child.name}, which has port defaults (not supported)")
                add = [f".{p}({v})" for p, v in vals.items() if p not in named]
                if not add:
                    continue
                text = ", ".join(add)
                if conns:
                    f.insert(f.node_end(conns[-1]), ", " + text, NAME)
                else:
                    f.insert(f.tok_end(inst.openParen), text, NAME)
                f.note(NAME, f.node_start(inst), f"instance of {child.name}: connected defaults {text}")
    for name in defaults:
        if name not in used:
            md = design.modules[name]
            md.file.note(NAME, md.file.node_start(md.node),
                         f"module {name} is not instantiated in the given files; its port defaults are "
                         "dropped (top level)", level="warning")
