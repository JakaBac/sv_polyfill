# usage: slang_check.py <files.f> [-G PARAM=VALUE ...]
# Elaborates the file list with slang and prints error diagnostics (exit 1 on errors).
import sys
import pyslang
from pyslang import ast
L = [l.strip() for l in open(sys.argv[1]) if l.strip()]
c = ast.Compilation()
sm = None
trees = [pyslang.syntax.SyntaxTree.fromFile(p) for p in L]
for t in trees:
    c.addSyntaxTree(t)
diags = [d for d in c.getAllDiagnostics() if d.isError() and d.code != pyslang.Diags.MissingTimeScale]
for d in diags:
    print(pyslang.DiagnosticEngine.reportAll(trees[0].sourceManager, [d]).strip().splitlines()[0])
print(f"{len(diags)} error(s)")
sys.exit(1 if diags else 0)
