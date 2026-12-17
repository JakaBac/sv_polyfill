"""Command line interface.

    sv-polyfill --target quartus-std-25.1 -o build/ [-f files.f] [file.sv ...]

Writes every input file to the output directory under its base name
(rewritten where needed, otherwise copied byte for byte), plus
`files.f` (absolute paths of the outputs, in input order) and
`polyfill-report.txt` (what was rewritten where).
"""

from __future__ import annotations

import argparse
import os
import sys

from . import __version__
from .design import Design
from .rules import ALL, BY_NAME
from .source import PolyfillError, parse_file
from .targets import TARGETS


def read_filelist(path):
    out = []
    base = os.path.dirname(os.path.abspath(path))
    with open(path) as f:
        for line in f:
            line = line.split("//")[0].strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("-f "):
                out.extend(read_filelist(os.path.join(base, line[3:].strip())))
                continue
            if line.startswith(("+", "-")):
                raise PolyfillError(f"{path}: unsupported option in file list: {line}")
            out.append(os.path.normpath(os.path.join(base, line)))
    return out


def select_rules(target, enable, disable):
    names = list(TARGETS[target]["rules"])
    for n in enable:
        if n not in BY_NAME:
            raise PolyfillError(f"unknown rule {n}")
        if n not in names:
            names.append(n)
    for n in disable:
        if n not in BY_NAME:
            raise PolyfillError(f"unknown rule {n}")
        if n in names:
            names.remove(n)
    return [r for r in ALL if r.NAME in names]


def polyfill(paths, rules, defines=None, include_dirs=None):
    """Parse all files, apply rules; returns the SourceFile list (edits
    recorded, outputs available via .output())."""
    files = [parse_file(p, defines, include_dirs) for p in paths]
    design = Design(files)
    for r in rules:
        r.apply(design, files)
    return files


def main(argv=None):
    ap = argparse.ArgumentParser(prog="sv-polyfill", description=__doc__.split("\n\n")[0])
    ap.add_argument("files", nargs="*", help="SystemVerilog source files")
    ap.add_argument("-f", dest="filelists", action="append", default=[], help="file list (.f)")
    ap.add_argument("-o", "--out", help="output directory")
    ap.add_argument("-t", "--target", default=None, help="target profile (see --list-targets)")
    ap.add_argument("--enable", action="append", default=[], help="additionally enable a rule")
    ap.add_argument("--disable", action="append", default=[], help="disable a rule of the target")
    ap.add_argument("-D", dest="defines", action="append", default=[], help="preprocessor define NAME[=VALUE]")
    ap.add_argument("-I", dest="incdirs", action="append", default=[], help="include directory")
    ap.add_argument("--list-targets", action="store_true")
    ap.add_argument("--list-rules", action="store_true")
    ap.add_argument("--version", action="version", version=__version__)
    args = ap.parse_args(argv)

    if args.list_targets:
        for t, d in TARGETS.items():
            print(f"{t:20s} {d['description']}\n{'':20s} rules: {', '.join(d['rules']) or '-'}")
        return 0
    if args.list_rules:
        for r in ALL:
            print(f"{r.NAME:18s} {r.DESCRIPTION}")
        return 0
    if not args.target or args.target not in TARGETS:
        ap.error("--target required, one of: " + ", ".join(TARGETS))
    if not args.out:
        ap.error("-o/--out required")

    try:
        paths = [os.path.abspath(p) for p in args.files]
        for fl in args.filelists:
            paths.extend(read_filelist(fl))
        if not paths:
            ap.error("no input files")
        seen = {}
        for p in paths:
            b = os.path.basename(p)
            if b in seen and seen[b] != p:
                raise PolyfillError(f"two inputs share the base name {b}: {seen[b]} and {p}")
            seen[b] = p
        paths = list(dict.fromkeys(paths))
        rules = select_rules(args.target, args.enable, args.disable)
        files = polyfill(paths, rules, args.defines, args.incdirs)
    except PolyfillError as e:
        print(f"sv-polyfill: error: {e}", file=sys.stderr)
        return 1

    os.makedirs(args.out, exist_ok=True)
    outs = []
    report = [f"sv-polyfill {__version__} target {args.target}; rules: {', '.join(r.NAME for r in rules) or '-'}", ""]
    nerr = 0
    for f in files:
        op = os.path.abspath(os.path.join(args.out, os.path.basename(f.path)))
        try:
            text = f.output()
        except PolyfillError as e:
            print(f"sv-polyfill: error: {e}", file=sys.stderr)
            return 1
        with open(op, "w", newline="") as fo:
            fo.write(text)
        outs.append(op)
        if f.changed or f.notes:
            report.append(f"{f.path} -> {op}")
            for n in sorted(f.notes, key=lambda n: n.line):
                report.append(f"  {n.line:5d} [{n.rule}] {n.level}: {n.message}")
                nerr += n.level == "error"
        else:
            report.append(f"{f.path} -> {op} (unchanged)")
        # the output must still parse
        try:
            parse_file(op, args.defines, args.incdirs)
        except PolyfillError as e:
            print(f"sv-polyfill: internal error, output does not parse: {e}", file=sys.stderr)
            return 2
    with open(os.path.join(args.out, "files.f"), "w") as fo:
        fo.write("\n".join(outs) + "\n")
    with open(os.path.join(args.out, "polyfill-report.txt"), "w") as fo:
        fo.write("\n".join(report) + "\n")
    nchanged = sum(1 for f in files if f.changed)
    print(f"sv-polyfill: {len(files)} file(s), {nchanged} rewritten -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
