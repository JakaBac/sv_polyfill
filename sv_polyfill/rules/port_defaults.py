"""port-defaults: input port default values (`input logic en = 1'b0`).

Quartus Standard rejects them (error 10231 "value cannot be assigned to
input").  The rule removes the default from the port declaration and, to
keep the meaning, connects the default value explicitly at every
instantiation (in the processed files) that omits the port.  A `.port()`
connection (explicitly unconnected) does not use the default (IEEE
1800-2017 23.2.2.4) and is left alone.

The value moves from the child's scope to the parent's, so a default that
references the child's parameters (`input logic v[CNT] = '{CNT{1'b1}}`) is
rewritten per instantiation: each parameter becomes that instantiation's
override expression or, without an override, the parameter's own default
(itself rewritten the same way).  Only untyped parameters can be replaced
like that (a typed parameter converts its value to its type); a reference
to a typed or type parameter, or to any other identifier, stops the tool.
Package-qualified names (`pkg::X`) are kept as written.
"""

from pyslang.syntax import SyntaxKind

from ..source import PolyfillError, walk, elems, tokens, flat_text, node_key

NAME = "port-defaults"
DESCRIPTION = "input port default values -> explicit connections at instantiations that omit the port"


def _overrides(stmt, child, where):
    """{param name: expression node} for a module instantiation."""
    res = {}
    if stmt.parameters is None:
        return res
    ordered = [p for p in child.params if not p.local]
    idx = 0
    for a in elems(stmt.parameters.parameters):
        if a.kind == SyntaxKind.NamedParamAssignment:
            if a.expr is not None:
                res[a.name.valueText] = a.expr
        elif a.kind == SyntaxKind.OrderedParamAssignment:
            if idx >= len(ordered):
                raise PolyfillError(f"{where}: too many ordered parameter assignments for {child.name}")
            res[ordered[idx].name] = a.expr
            idx += 1
    return res


def _simple(text):
    """True if text needs no parentheses where an operand is expected."""
    return text.replace("_", "").replace("'", "").isalnum()


def _untyped(pdef):
    t = pdef.type_node
    if t is None:
        return True
    return t.kind == SyntaxKind.ImplicitType and not (t.signing and t.signing.rawText) and not elems(t.dimensions)


def _rewrite(child, expr, ov, where, stack=()):
    """expr (in child's scope) as text valid in the instantiating scope."""
    repl = {}
    skip = set()
    for n in walk(expr):
        if n.kind == SyntaxKind.ScopedName and n.separator.rawText == "::":
            # pkg::X: resolves the same everywhere; keep it, skip its parts
            skip.update(node_key(m) for m in walk(n) if m is not n)
            continue
        if node_key(n) in skip:
            continue
        if n.kind in (SyntaxKind.IdentifierSelectName, SyntaxKind.MemberAccessExpression, SyntaxKind.ScopedName):
            raise PolyfillError(f"{where}: {flat_text(n)} in a port default of {child.name} is not supported")
        if n.kind != SyntaxKind.IdentifierName:
            continue
        name = n.identifier.valueText
        p = child.param(name)
        if p is None:
            raise PolyfillError(f"{where}: port default of {child.name} references {name}, "
                                "which is not a parameter of the module")
        if p.is_type or not _untyped(p):
            raise PolyfillError(f"{where}: port default of {child.name} references the typed parameter "
                                f"{name}; its value cannot be moved to the instantiation")
        if name in stack:
            raise PolyfillError(f"{where}: circular parameter defaults in {child.name} ({name})")
        if not p.local and name in ov:
            val = flat_text(ov[name])
        elif p.default is not None:
            val = _rewrite(child, p.default, ov, where, stack + (name,))
        else:
            raise PolyfillError(f"{where}: parameter {name} of {child.name} has no value")
        repl[node_key(n)] = val if _simple(val) else f"({val})"
    return flat_text(expr, repl)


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
            vals[name] = init.expr
            # remove ` = <expr>` including the whitespace before '='
            toks = list(tokens(decl))
            eq_i = [i for i, t in enumerate(toks) if t.kind.name == "Equals"][0]
            start = f.tok_end(toks[eq_i - 1])
            f.add_edit(start, f.node_end(init), "", NAME)
            f.note(NAME, start, f"removed default '{flat_text(vals[name])}' of input port {name}")
        defaults[md.name] = vals

    used = set()
    for f in files:
        for n in walk(f.tree.root):
            if n.kind != SyntaxKind.HierarchyInstantiation or n.type.valueText not in defaults:
                continue
            child = design.modules[n.type.valueText]
            vals = defaults[child.name]
            used.add(child.name)
            where = f"{f.path}:{f.line_of(f.node_start(n))}"
            ov = _overrides(n, child, where)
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
                add = [f".{p}({_rewrite(child, v, ov, where)})" for p, v in vals.items() if p not in named]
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
