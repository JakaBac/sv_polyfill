"""interface-params: parameters read through an interface handle
(`s_axis.DATA_W`, `s_axis[0].DATA_W`) -> plain parameters.

Quartus Standard rejects interface parameter references in constant
expressions (error 10742, "hierarchical identifier").  The rule gives every
interface handle h whose parameter P is needed a plain parameter `__h_P`:

* interface port h of a module: a hidden module parameter
  `parameter <type> __h_P = <interface default, with sibling params renamed>`
  appended to the module's parameter port list;
* local interface instance h: a `localparam <type> __h_P = <override or
  default>;` right after the instantiation statement (same line);
* every instantiation of a module with hidden parameters passes them:
  `.__port_P(__h_P)` where h is the handle connected to the port.  This
  propagates: if h is itself a port of the parent, the parent gets hidden
  parameters too.

References `h.P` / `h[i].P` are replaced by `__h_P`.  Interface arrays share
one set of parameters (all elements of an instance array have the same
parameters), so an index is dropped.  The parameter's declared type is
copied, so typed (`parameter logic EN`) and untyped parameters keep their
semantics.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from pyslang.syntax import SyntaxKind

from ..design import scope_of, is_generate_body, DESIGN_UNIT_KINDS
from ..source import PolyfillError, walk, elems, unwrap_expr, flat_text, node_key

NAME = "interface-params"
DESCRIPTION = "parameters read through interface ports/instances -> hidden module parameters / localparams"


def hidden(handle, param):
    return f"__{handle}_{param}"


@dataclass(eq=False)
class Handle:
    name: str
    iface: object              # InterfaceDef
    kind: str                  # 'port' | 'local'
    module: object             # ModuleDef the handle lives in
    file: object
    scope: tuple               # node_key of declaring scope
    inst_stmt: object = None   # HierarchyInstantiation for local handles
    need: set = field(default_factory=set)


@dataclass
class Conn:
    file: object
    stmt: object               # HierarchyInstantiation (child module)
    inst: object               # HierarchicalInstance
    child: object              # ModuleDef
    port: str
    handle: Handle | None
    actual_text: str


def _scope_chain(node):
    chain = []
    s = node if is_generate_body(node.parent, node) else scope_of(node)
    while s is not None:
        chain.append(node_key(s))
        if s.kind in DESIGN_UNIT_KINDS:
            break
        s = scope_of(s)
    return chain


def _overrides(stmt, iface):
    """{param name: expression node} for an interface instantiation."""
    res = {}
    if stmt.parameters is None:
        return res
    ordered = [p for p in iface.params if not p.local]
    idx = 0
    for a in elems(stmt.parameters.parameters):
        if a.kind == SyntaxKind.NamedParamAssignment:
            if a.expr is not None:
                res[a.name.valueText] = a.expr
        elif a.kind == SyntaxKind.OrderedParamAssignment:
            if idx >= len(ordered):
                raise PolyfillError("too many ordered parameter assignments for interface " + iface.name)
            res[ordered[idx].name] = a.expr
            idx += 1
    return res


def _default_deps(iface, pdef):
    """Names of the interface's parameters referenced by pdef's default."""
    if pdef.default is None:
        return set()
    names = {p.name for p in iface.params}
    return {n.identifier.valueText for n in walk(pdef.default)
            if n.kind == SyntaxKind.IdentifierName and n.identifier.valueText in names}


def _subst_default(iface, pdef, hname):
    names = {p.name for p in iface.params}
    repl = {}
    for n in walk(pdef.default):
        if n.kind == SyntaxKind.IdentifierName and n.identifier.valueText in names:
            repl[node_key(n)] = hidden(hname, n.identifier.valueText)
    return flat_text(pdef.default, repl)


def _type_text(pdef):
    t = flat_text(pdef.type_node) if pdef.type_node is not None else ""
    return (t + " ") if t else ""


class _Analysis:
    def __init__(self, design, files):
        self.design = design
        self.files = files
        self.handles: dict[tuple, Handle] = {}   # (scope key, name) -> Handle
        self.port_handles: dict[tuple, Handle] = {}  # (module, port) -> Handle
        self.refs = []    # (file, scopedname node, Handle, param)
        self.conns: list[Conn] = []

    def lookup(self, node, name):
        for sk in _scope_chain(node):
            h = self.handles.get((sk, name))
            if h is not None:
                return h
        return None

    def run(self):
        d = self.design
        unit_files = {id(f) for f in self.files}
        for md in d.modules.values():
            if id(md.file) not in unit_files:
                continue
            mk = node_key(md.node)
            for p in md.ports:
                if p.iface is None:
                    continue
                idef = d.interfaces.get(p.iface)
                if idef is None:
                    continue
                h = Handle(p.name, idef, "port", md, md.file, mk)
                self.handles[(mk, p.name)] = h
                self.port_handles[(md.name, p.name)] = h
            # local interface instances
            for n in walk(md.node):
                if n.kind == SyntaxKind.HierarchyInstantiation and n.type.valueText in d.interfaces:
                    idef = d.interfaces[n.type.valueText]
                    # an instantiation that is itself the body of a generate
                    # construct (no begin/end) is its own implicit scope
                    sk = node_key(n) if is_generate_body(n.parent, n) else node_key(scope_of(n))
                    for inst in elems(n.instances):
                        nm = inst.decl.name.valueText
                        self.handles[(sk, nm)] = Handle(nm, idef, "local", md, md.file, sk, inst_stmt=n)
        for md in d.modules.values():
            if id(md.file) not in unit_files:
                continue
            for n in walk(md.node):
                if n.kind == SyntaxKind.ScopedName:
                    self._ref(md, n)
                elif n.kind == SyntaxKind.HierarchyInstantiation and n.type.valueText in d.modules:
                    self._inst(md, n)

    def _ref(self, md, n):
        if n.separator.valueText != ".":
            return
        left, right = n.left, n.right
        if right.kind != SyntaxKind.IdentifierName:
            return
        if left.kind == SyntaxKind.IdentifierName:
            name = left.identifier.valueText
        elif left.kind == SyntaxKind.IdentifierSelectName:
            name = left.identifier.valueText
        else:
            return
        h = self.lookup(n, name)
        if h is None:
            return
        pname = right.identifier.valueText
        if h.iface.param(pname) is None:
            return
        if h.iface.param(pname).is_type:
            raise PolyfillError(f"{md.file.path}:{md.file.line_of(md.file.node_start(n))}: "
                                f"type parameter {name}.{pname} is not supported")
        self.refs.append((md.file, n, h, pname))
        h.need.add(pname)

    def _inst(self, md, stmt):
        child = self.design.modules[stmt.type.valueText]
        f = md.file
        for inst in elems(stmt.instances):
            if inst.decl is None:
                continue
            conns = {}
            wildcard = False
            pos = 0
            for c in elems(inst.connections):
                if c.kind == SyntaxKind.NamedPortConnection:
                    pn = c.name.valueText
                    if not c.openParen:
                        conns[pn] = ("name", pn)          # .port shorthand
                    else:
                        conns[pn] = ("expr", unwrap_expr(c.expr))
                elif c.kind == SyntaxKind.OrderedPortConnection:
                    if pos < len(child.ports):
                        conns[child.ports[pos].name] = ("expr", unwrap_expr(c.expr))
                    pos += 1
                elif c.kind == SyntaxKind.WildcardPortConnection:
                    wildcard = True
                elif c.kind == SyntaxKind.EmptyPortConnection:
                    pos += 1
            for p in child.ports:
                if p.iface is None or p.iface not in self.design.interfaces:
                    continue
                if p.name in conns:
                    how, val = conns[p.name]
                elif wildcard:
                    how, val = ("name", p.name)
                else:
                    how, val = (None, None)
                hname, text = None, ""
                if how == "name":
                    hname, text = val, val
                elif how == "expr" and val is not None:
                    text = f.node_text(val)
                    e = val
                    if e.kind == SyntaxKind.ScopedName and e.separator.valueText == "." \
                            and e.right.kind == SyntaxKind.IdentifierName:
                        e = e.left        # h.modport
                    if e.kind in (SyntaxKind.IdentifierName, SyntaxKind.IdentifierSelectName):
                        hname = e.identifier.valueText
                h = self.lookup(stmt, hname) if hname else None
                self.conns.append(Conn(f, stmt, inst, child, p.name, h, text))

    def propagate(self):
        changed = True
        while changed:
            changed = False
            for h in list(self.handles.values()):
                ov = _overrides(h.inst_stmt, h.iface) if h.kind == "local" else {}
                todo = list(h.need)
                while todo:
                    pn = todo.pop()
                    if pn in ov:
                        continue
                    for dep in _default_deps(h.iface, h.iface.param(pn)):
                        if dep not in h.need:
                            h.need.add(dep)
                            todo.append(dep)
                            changed = True
            for c in self.conns:
                ch = self.port_handles.get((c.child.name, c.port))
                if ch is None or not ch.need:
                    continue
                if c.handle is None:
                    raise PolyfillError(
                        f"{c.file.path}:{c.file.line_of(c.file.node_start(c.inst))}: cannot resolve the "
                        f"interface connected to port {c.port} of {c.child.name} ('{c.actual_text}'), "
                        f"needed for parameter(s) {', '.join(sorted(ch.need))}")
                if c.handle.iface is not ch.iface:
                    raise PolyfillError(f"{c.file.path}: interface type mismatch on port {c.port}")
                new = ch.need - c.handle.need
                if new:
                    c.handle.need |= new
                    changed = True


def apply(design, files):
    a = _Analysis(design, files)
    a.run()
    a.propagate()

    # 1. references
    ref_repl = {}   # file id -> {node_key: text}
    for f, n, h, pn in a.refs:
        txt = hidden(h.name, pn)
        f.add_edit(f.node_start(n), f.node_end(n), txt, NAME)
        ref_repl.setdefault(id(f), {})[node_key(n)] = txt
    nref = {}
    for f, n, h, pn in a.refs:
        nref[id(f)] = nref.get(id(f), 0) + 1

    # 2. hidden module parameters for interface ports
    for md in design.modules.values():
        hs = [a.port_handles[(md.name, p.name)] for p in md.ports
              if (md.name, p.name) in a.port_handles and a.port_handles[(md.name, p.name)].need]
        if not hs:
            continue
        f = md.file
        decls = []
        for h in hs:
            for p in h.iface.params:
                if p.name in h.need:
                    if p.default is not None:
                        decls.append(f"parameter {_type_text(p)}{hidden(h.name, p.name)} = "
                                     f"{_subst_default(h.iface, p, h.name)}")
                    else:
                        decls.append(f"parameter {_type_text(p)}{hidden(h.name, p.name)}")
        text = ", ".join(decls)
        ppl = md.header.parameters
        if ppl is not None:
            ex = elems(ppl.declarations)
            if ex:
                f.insert(f.node_end(ex[-1]), ", " + text, NAME)
            else:
                f.insert(f.tok_end(ppl.openParen), text, NAME)
        else:
            f.insert(f.tok_end(md.header.name), " #(" + text + ")", NAME)
        f.note(NAME, f.node_start(md.header),
               f"module {md.name}: {len(decls)} hidden parameter(s) for interface port(s) "
               + ", ".join(h.name for h in hs))

    # 3. localparams for local interface instances
    done_stmts = set()
    for h in a.handles.values():
        if h.kind != "local" or not h.need:
            continue
        stmt, f = h.inst_stmt, h.file
        sc = stmt.parent
        if sc is not None and sc.kind not in (SyntaxKind.ModuleDeclaration, SyntaxKind.GenerateBlock,
                                              SyntaxKind.GenerateRegion, SyntaxKind.ProgramDeclaration):
            raise PolyfillError(f"{f.path}:{f.line_of(f.node_start(stmt))}: interface instance {h.name} is the "
                                "body of a generate construct without begin/end; add begin/end")
        ov = _overrides(stmt, h.iface)
        parts = []
        for p in h.iface.params:
            if p.name not in h.need:
                continue
            if p.name in ov:
                val = flat_text(ov[p.name], ref_repl.get(id(f), {}))
            elif p.default is not None:
                val = _subst_default(h.iface, p, h.name)
            else:
                raise PolyfillError(f"{f.path}: parameter {p.name} of interface instance {h.name} has no value")
            parts.append(f" localparam {_type_text(p)}{hidden(h.name, p.name)} = {val};")
        f.insert(f.node_end(stmt), "".join(parts), NAME, prio=5)
        f.note(NAME, f.node_start(stmt), f"interface instance {h.name}: {len(parts)} localparam(s)")

    # 4. pass hidden parameters at instantiations
    by_stmt = {}
    for c in a.conns:
        by_stmt.setdefault(id(c.stmt), []).append(c)
    for cs in by_stmt.values():
        stmt, f = cs[0].stmt, cs[0].file
        per_inst = {}
        for c in cs:
            ch = a.port_handles.get((c.child.name, c.port))
            if ch is None or not ch.need:
                continue
            lst = per_inst.setdefault(id(c.inst), [])
            for p in ch.iface.params:
                if p.name in ch.need:
                    lst.append(f".{hidden(c.port, p.name)}({hidden(c.handle.name, p.name)})")
        if not per_inst:
            continue
        variants = {tuple(v) for v in per_inst.values()}
        if len(variants) != 1 or len(per_inst) != len(elems(stmt.instances)):
            raise PolyfillError(f"{f.path}:{f.line_of(f.node_start(stmt))}: instances in one statement "
                                "connect interfaces with different parameters; split the statement")
        text = ", ".join(variants.pop())
        pva = stmt.parameters
        if pva is not None:
            ex = elems(pva.parameters)
            if any(x.kind == SyntaxKind.OrderedParamAssignment for x in ex):
                raise PolyfillError(f"{f.path}:{f.line_of(f.node_start(stmt))}: ordered parameter "
                                    "assignments cannot be combined with hidden parameters")
            if ex:
                f.insert(f.node_end(ex[-1]), ", " + text, NAME)
            else:
                f.insert(f.tok_end(pva.openParen), text, NAME)
        else:
            f.insert(f.tok_end(stmt.type), " #(" + text + ")", NAME)
        f.note(NAME, f.node_start(stmt), f"instance of {cs[0].child.name}: passed {text.count('.__')} "
               "hidden parameter(s)")

    for f in files:
        if nref.get(id(f)):
            f.note(NAME, 0, f"replaced {nref[id(f)]} interface parameter reference(s)")

    # modules with hidden parameters that are never instantiated in the file set
    instantiated = {c.child.name for c in a.conns}
    for (mname, pname), h in a.port_handles.items():
        if h.need and mname not in instantiated:
            h.file.note(NAME, h.file.node_start(h.module.node),
                        f"module {mname} is not instantiated in the given files; hidden parameters for "
                        f"port {pname} keep the interface defaults", level="warning")
