# usage: resolve.py <taxi repo root> <tb dir relative to src> -> prints absolute source list for the tb
import os, re, sys
root = os.path.abspath(sys.argv[1]); tb = os.path.join(root, 'src', sys.argv[2])
mk = open(os.path.join(tb, 'Makefile')).read()
dut = re.search(r'^DUT\s*=\s*(\S+)', mk, re.M).group(1)
# top: COCOTB_TOPLEVEL (test_$(DUT) for tbs with an SV wrapper, $(DUT) for the others)
m = re.search(r'^COCOTB_TOPLEVEL\s*:?=\s*(\S+)', mk, re.M)
top = (m.group(1) if m else 'test_$(DUT)').replace('$(DUT)', dut)
def fix(p, base):
    p = p.replace('$(COCOTB_TOPLEVEL)', top).replace('$(DUT)', dut)
    p = p.replace('$(RTL_DIR)', '../../rtl').replace('$(TAXI_SRC_DIR)', '../../lib/taxi/src').replace('$(LIB_DIR)', '../../lib')
    p = os.path.normpath(os.path.join(base, p))
    m = re.search(r'/lib/taxi/(.*)$', p)
    if m: p = os.path.join(root, m.group(1))
    return p
out = []
def add(p):
    if p.endswith('.f'):
        for l in open(p):
            l = l.strip()
            if l and not l.startswith('#'): add(fix(l, os.path.dirname(p)))
    elif os.path.basename(p) not in [os.path.basename(x) for x in out]:
        out.append(p)
for l in re.findall(r'^VERILOG_SOURCES \+= (\S+)', mk, re.M):
    add(fix(l, tb))
print(top)
for p in out:
    assert os.path.exists(p), p
    print(p)
