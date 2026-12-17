"""Synthesis/equivalence wrapper for a port-less taxi testbench top.

usage: mkwrap.py <files.f> <out.sv> [-G NAME=VALUE ...]

The taxi cocotb testbench tops (test_*) have no ports: the simulator drives
their internal signals.  For synthesis and equivalence checking every signal
between the testbench and the DUT must be a real port, otherwise all logic
is pruned.  This script copies the testbench module verbatim, renames it to
syn_<tb>, gives it a port list and connects every DUT-facing signal:

  plain tb signal x (DUT input)   -> input  port p_x;    assign x = p_x;
  plain tb signal x (DUT output)  -> output port p_x;    assign p_x = x;
  interface signal i.s / i[k].s   -> port i__s / i_k__s, direction from the
                                     DUT modport

Widths come from slang's elaboration with the testbench's default
parameters (or the -G overrides, which are also written into the wrapper's
parameter defaults), so the wrapper is only valid for those.
"""

import sys

import pyslang
from pyslang import ast
from pyslang.syntax import SyntaxKind

flist, out = sys.argv[1], sys.argv[2]
overrides = {}
args = sys.argv[3:]
while args:
    assert args[0] == "-G", args
    k, v = args[1].split("=", 1)
    overrides[k] = v
    args = args[2:]
paths = [l.strip() for l in open(flist) if l.strip()]
trees = [pyslang.syntax.SyntaxTree.fromFile(p) for p in paths]
opts = ast.CompilationOptions()
opts.paramOverrides = [f"{k}={v}" for k, v in overrides.items()]
comp = ast.Compilation(pyslang.Bag([opts]))
for t in trees:
    comp.addSyntaxTree(t)
tops = comp.getRoot().topInstances
if len(tops) > 1:  # e.g. an unused helper module in the source list: take the testbench
    tops = [t for t in tops if t.name.startswith("test_")]
assert len(tops) == 1, [t.name for t in comp.getRoot().topInstances]
top = tops[0]
insts = [m for m in top.body if m.kind == ast.SymbolKind.Instance and m.isModule]
assert len(insts) == 1, [i.name for i in insts]
uut = insts[0]

ports, assigns = [], []
seen = set()


def width_decl(w):
    return f" [{w-1}:0]" if w > 1 else ""


for pc in uut.portConnections:
    p = pc.port
    if p.kind == ast.SymbolKind.InterfacePort:
        conn, modport = pc.ifaceConn
        if modport is None:
            raise SystemExit(f"interface port {p.name} without modport")
        if conn.kind == ast.SymbolKind.InstanceArray:
            # conn is the DUT's port array; its elements are the testbench's instances
            insts = list(conn.elements)
        else:
            insts = [conn]
        elems = []
        for inst in insts:
            ref = inst.hierarchicalPath.split(".", 1)[1]  # path below the testbench top
            elems.append((ref, ref.replace("[", "_").replace("]", "").replace(".", "_"), inst))
        for ref, pname, inst in elems:
            for mp in modport:
                if mp.kind != ast.SymbolKind.ModportPort:
                    continue
                if f"{pname}__{mp.name}" in seen:  # same instance on two ports (e.g. rd and wr modports)
                    continue
                seen.add(f"{pname}__{mp.name}")
                sig = inst.body.find(mp.name)
                w = sig.type.bitWidth
                if mp.direction == ast.ArgumentDirection.In:
                    ports.append(f"input  wire logic{width_decl(w)} {pname}__{mp.name}")
                    assigns.append(f"assign {ref}.{mp.name} = {pname}__{mp.name};")
                elif mp.direction == ast.ArgumentDirection.Out:
                    ports.append(f"output wire logic{width_decl(w)} {pname}__{mp.name}")
                    assigns.append(f"assign {pname}__{mp.name} = {ref}.{mp.name};")
                else:
                    raise SystemExit(f"unsupported modport direction {mp.direction} for {mp.name}")
    else:
        e = pc.expression
        if e is None:
            continue
        # output ports show up as assignment expressions (port -> lhs)
        if e.kind == ast.ExpressionKind.Assignment:
            e = e.left
        if e.kind != ast.ExpressionKind.NamedValue:
            continue
        name = e.symbol.name
        if name in seen:
            continue
        seen.add(name)
        w = e.type.bitWidth
        # unpacked array signal (e.g. logic clk[PORTS]): one packed port, assigned per element
        t = e.type.canonicalType
        if t.kind == ast.SymbolKind.FixedSizeUnpackedArrayType:
            # (possibly multi-dimensional) unpacked array: one packed port, one assign per element
            def leaves(t, sel):
                t = t.canonicalType
                if t.kind != ast.SymbolKind.FixedSizeUnpackedArrayType:
                    return [(sel, t.bitWidth)]
                return [x for i in range(t.range.lower, t.range.upper + 1) for x in leaves(t.elementType, f"{sel}[{i}]")]
            pairs, w = [], 0
            for sel, ew in leaves(t, ""):
                pairs.append((f"{name}{sel}", f"p_{name}[{w + ew - 1}:{w}]"))
                w += ew
            wd = f" [{w-1}:0]"  # explicit range even for 1 bit: the assigns select from it
        else:
            pairs = [(name, f"p_{name}")]
            wd = width_decl(w)
        if p.direction == ast.ArgumentDirection.In:
            ports.append(f"input  wire logic{wd} p_{name}")
            assigns += [f"assign {s} = {q};" for s, q in pairs]
        elif p.direction == ast.ArgumentDirection.Out:
            ports.append(f"output wire logic{wd} p_{name}")
            assigns += [f"assign {q} = {s};" for s, q in pairs]
        else:
            raise SystemExit(f"unsupported port direction for {p.name}")

# copy the testbench module text, rename it, replace its (empty) port list
tb_syntax = top.definition.syntax
tree = next(t for t in trees if any(m.kind == SyntaxKind.ModuleDeclaration and m.header.name.valueText == top.name
                                   for m in t.root.members))
text = open(paths[trees.index(tree)]).read()
hdr = tb_syntax.header
s0, s1 = tb_syntax.sourceRange.start.offset, tb_syntax.sourceRange.end.offset
n0, n1 = hdr.name.range.start.offset, hdr.name.range.end.offset
p0, p1 = hdr.ports.sourceRange.start.offset, hdr.ports.sourceRange.end.offset
e0 = tb_syntax.endmodule.range.start.offset
# apply -G overrides to the parameter defaults in the copied header
edits = []
if hdr.parameters is not None:
    for d in hdr.parameters.declarations:
        if not hasattr(d, "declarators"):
            continue
        for dc in d.declarators:
            if not hasattr(dc, "name") or dc.name.valueText not in overrides:
                continue
            ini = dc.initializer.expr
            edits.append((ini.sourceRange.start.offset, ini.sourceRange.end.offset, overrides.pop(dc.name.valueText)))
assert not overrides, f"unknown parameters: {overrides}"
htext = text[n1:p0]
for a, b, v in sorted(edits, reverse=True):
    htext = htext[:a - n1] + v + htext[b - n1:]
mod = (text[s0:n0] + "syn_" + top.name + htext + "(\n    " + ",\n    ".join(ports) + "\n)"
       + text[p1:e0] + "\n// wrapper connections\n" + "\n".join(assigns) + "\n\n" + text[e0:s1])
with open(out, "w") as f:
    f.write("// generated by sv-polyfill scripts/mkwrap.py from " + top.name + "\n`resetall\n`timescale 1ns / 1ps\n`default_nettype none\n\n" + mod + "\n\n`resetall\n")
print(f"syn_{top.name}: {len(ports)} ports")
