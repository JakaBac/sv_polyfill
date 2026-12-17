"""Cross-file index of the design: interface and module definitions.

Purely syntactic (no elaboration): it records what is needed to rewrite
references to interface parameters consistently across files.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from pyslang.syntax import SyntaxKind

from .source import SourceFile, PolyfillError, walk, elems

SCOPE_KINDS = {
    SyntaxKind.ModuleDeclaration,
    SyntaxKind.InterfaceDeclaration,
    SyntaxKind.ProgramDeclaration,
    SyntaxKind.GenerateBlock,
}
DESIGN_UNIT_KINDS = {
    SyntaxKind.ModuleDeclaration,
    SyntaxKind.InterfaceDeclaration,
    SyntaxKind.ProgramDeclaration,
}
GENERATE_CONSTRUCTS = {
    SyntaxKind.IfGenerate,
    SyntaxKind.LoopGenerate,
    SyntaxKind.CaseGenerate,
}


@dataclass
class ParamDef:
    name: str
    type_node: object          # DataType syntax (ImplicitType when untyped)
    default: object | None     # expression syntax or None
    local: bool                # localparam (not overridable)
    is_type: bool = False      # `parameter type`


@dataclass
class InterfaceDef:
    name: str
    file: SourceFile
    node: object
    params: list[ParamDef] = field(default_factory=list)

    def param(self, name):
        for p in self.params:
            if p.name == name:
                return p
        return None

    @property
    def overridable(self):
        return [p for p in self.params if not p.local]


@dataclass
class PortDef:
    name: str
    iface: str | None          # interface type name for interface ports
    modport: str | None
    node: object               # declarator


@dataclass
class ModuleDef:
    name: str
    file: SourceFile
    node: object
    ports: list[PortDef] = field(default_factory=list)
    params: list[ParamDef] = field(default_factory=list)

    @property
    def header(self):
        return self.node.header

    def param(self, name):
        for p in self.params:
            if p.name == name:
                return p
        return None

    def port(self, name):
        for p in self.ports:
            if p.name == name:
                return p
        return None


def _param_decls(decl_node, local_default):
    """Yield ParamDef for a ParameterDeclaration / TypeParameterDeclaration."""
    kw = decl_node.keyword.valueText
    local = kw == "localparam" or local_default
    if decl_node.kind == SyntaxKind.TypeParameterDeclaration:
        for d in elems(decl_node.declarators):
            yield ParamDef(d.name.valueText, None, None, local, is_type=True)
        return
    for d in elems(decl_node.declarators):
        dflt = d.initializer.expr if d.initializer is not None else None
        yield ParamDef(d.name.valueText, decl_node.type, dflt, local)


def _unit_params(node):
    """Parameters of a module/interface: the parameter port list, then the
    body's top-level parameter declarations (local when a parameter port list
    exists)."""
    res = []
    ppl = node.header.parameters
    if ppl is not None:
        for d in elems(ppl.declarations):
            if d.kind in (SyntaxKind.ParameterDeclaration, SyntaxKind.TypeParameterDeclaration):
                res.extend(_param_decls(d, False))
    for item in node.members:
        if item.kind == SyntaxKind.ParameterDeclarationStatement:
            res.extend(_param_decls(item.parameter, ppl is not None))
    return res


class Design:
    def __init__(self, files: list[SourceFile]):
        self.files = files
        self.interfaces: dict[str, InterfaceDef] = {}
        self.modules: dict[str, ModuleDef] = {}
        for f in files:
            for m in f.tree.root.members:
                if m.kind == SyntaxKind.InterfaceDeclaration:
                    self._add_interface(f, m)
                elif m.kind in (SyntaxKind.ModuleDeclaration, SyntaxKind.ProgramDeclaration):
                    self._add_module(f, m)
        # ports need the interface names, so resolve them after the first pass
        for md in self.modules.values():
            self._collect_ports(md)

    def _add_interface(self, f, node):
        name = node.header.name.valueText
        idef = InterfaceDef(name, f, node)
        idef.params = _unit_params(node)
        if name in self.interfaces:
            raise PolyfillError(f"interface {name} defined twice")
        self.interfaces[name] = idef

    def _add_module(self, f, node):
        name = node.header.name.valueText
        if name in self.modules:
            raise PolyfillError(f"module {name} defined twice")
        md = ModuleDef(name, f, node)
        md.params = _unit_params(node)
        self.modules[name] = md

    def _collect_ports(self, md):
        ports = md.header.ports
        if ports is None or ports.kind != SyntaxKind.AnsiPortList:
            return
        for p in elems(ports.ports):
            if p.kind != SyntaxKind.ImplicitAnsiPort:
                continue
            hdr = p.header
            name = p.declarator.name.valueText
            if hdr.kind == SyntaxKind.InterfacePortHeader:
                iname = hdr.nameOrKeyword.valueText
                mp = hdr.modport.member.valueText if hdr.modport is not None else None
                md.ports.append(PortDef(name, iname, mp, p.declarator))
            else:
                md.ports.append(PortDef(name, None, None, p.declarator))


def scope_of(node):
    """Nearest enclosing scope node, strictly above `node` (generate regions
    are transparent).  The body of a generate if/for/case that is not a
    begin/end block forms an implicit scope; that body node is returned."""
    prev = node
    for a in _ancestors(node):
        if a.kind in SCOPE_KINDS:
            return a
        if prev is not node and prev.kind not in SCOPE_KINDS and is_generate_body(a, prev):
            return prev
        prev = a
    return None


def is_generate_body(parent, child):
    """True if child is the (block or single item) body of generate construct
    `parent` (IfGenerate / LoopGenerate / its ElseClause / a generate case item)."""
    k = parent.kind
    if k in (SyntaxKind.IfGenerate, SyntaxKind.LoopGenerate):
        return _same(child, parent.block)
    if k == SyntaxKind.ElseClause:
        return parent.parent is not None and parent.parent.kind == SyntaxKind.IfGenerate \
            and _same(child, parent.clause)
    if k in (SyntaxKind.StandardCaseItem, SyntaxKind.DefaultCaseItem):
        return parent.parent is not None and parent.parent.kind == SyntaxKind.CaseGenerate \
            and _same(child, parent.clause)
    return False


def _same(a, b):
    return b is not None and a.kind == b.kind and a.sourceRange.start.offset == b.sourceRange.start.offset \
        and a.sourceRange.end.offset == b.sourceRange.end.offset


def _ancestors(node):
    p = node.parent
    while p is not None:
        yield p
        p = p.parent


def design_unit_of(node):
    for a in _ancestors(node):
        if a.kind in DESIGN_UNIT_KINDS:
            return a
    return None
