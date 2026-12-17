# sv-polyfill

Rewrite only the SystemVerilog constructs a given tool rejects, and leave
everything else byte for byte as written.

## Why a polyfill and not a down-converter

Full SystemVerilog-to-Verilog conversion (e.g. sv2v) rewrites the whole design:
structure, names, attribute placement and memory coding patterns can change,
and with them synthesis results (RAM inference, timing).  sv-polyfill works
like a JavaScript polyfill / transpiler preset instead:

* each rewrite is a separate, named **rule** for one construct;
* a **target** (tool + version) enables exactly the rules that tool needs;
* every rule is a minimal, position-based edit on the slang syntax tree of the
  original text; text outside the edits is copied unchanged;
* edits stay on the original line, so line numbers in tool messages still
  point at the right place in the source;
* the source tree is never modified; output goes to a build directory.

Parsing uses [slang](https://github.com/MikePopoloski/slang) (pyslang), a
complete IEEE 1800-2017/2023 front end.

## Install

Requires Python 3.10 or newer.

```
python3 -m venv .venv
.venv/bin/pip install git+https://github.com/JakaBac/sv_polyfill    # pulls in pyslang
```

or, for development, from a checkout:

```
git clone https://github.com/JakaBac/sv_polyfill
cd sv_polyfill
python3 -m venv .venv
.venv/bin/pip install -e '.[test]'
.venv/bin/python -m pytest tests
```

## Usage

```
sv-polyfill --target quartus-std-25.1 -o build/polyfill [-f files.f] [file.sv ...]
sv-polyfill --list-targets
sv-polyfill --list-rules
```

Options: `--enable RULE` / `--disable RULE` adjust the target's rule set,
`-D NAME[=VALUE]` and `-I DIR` are passed to the preprocessor.

Every input file is written to the output directory under its base name
(rewritten or copied unchanged; base names must be unique), together with

* `files.f` - absolute paths of the outputs, in input order;
* `polyfill-report.txt` - per file and line, which rule rewrote what.

The tool must see all files of the design at once: some rules
(`interface-params`, `port-defaults`) change a module and all of its
instantiations together.  Each output is re-parsed as a sanity check.

### In a Makefile

```make
POLYFILL := /path/to/venv/bin/sv-polyfill
build/polyfill/files.f: $(SV_SOURCES)
	$(POLYFILL) --target quartus-std-25.1 -o build/polyfill $(SV_SOURCES)
# then add the files listed in build/polyfill/files.f to the Quartus project
# (e.g. set_global_assignment -name SYSTEMVERILOG_FILE ... from a Tcl script)
```

## Targets

| target | rules |
|---|---|
| `quartus-std-25.1` | bare-generate, inline-genvar, loop-block-names, elab-tasks, interface-params, port-defaults, unary-cast |
| `none` | - (copy only) |

## Rules

| rule | rewrites | why (Quartus Std 25.1) |
|---|---|---|
| `bare-generate` | generate if/for/case at module scope -> `generate ... endgenerate` around it | 10170 syntax error without the region |
| `inline-genvar` | `for (genvar k = ...)` -> `genvar k; for (k = ...)` (one declaration per scope and name) | syntax error |
| `loop-block-names` | unnamed generate loop block -> `begin : genblk<n>`, the IEEE implicit name, so hierarchical names do not change | 10644 "this block requires a name" |
| `elab-tasks` | elaboration-time `$fatal`/`$error` -> instance of an undefined module whose name carries the message (`__polyfill_fatal__Error_Interface_DATA_W_parameter_mismatch_instance __polyfill_check_0();`); `$warning`/`$info` dropped (reported) | syntax error; the check still stops the build ("instantiates undefined entity ...") when its generate condition is true |
| `interface-params` | `s.P` / `s[i].P` (parameter read through an interface port or instance) -> `__s_P`; interface ports get hidden module parameters `__s_P` (same declared type, interface default), local interface instances get `localparam __i_P = <override or default>;`, and each instantiation passes `.__port_P(__actual_P)` | 10742 "constant expression cannot contain a hierarchical identifier" |
| `port-defaults` | `input logic x = 1'b0` -> `input logic x`, and `.x(1'b0)` added to each instantiation that omits the port; a default that uses the module's parameters is rewritten per instantiation (`input logic v[CNT] = '{CNT{1'b1}}` with `#(.CNT(N+1))` -> `.v('{(N+1){1'b1}})`; without an override the parameter's default is used) | 10231 "value cannot be assigned to input" |
| `unary-cast` | cast as the operand of a unary operator -> parenthesized (`~W'(x)` -> `~(W'(x))`, also `-int'(x)`, `!signed'(x)`, ...) | 10170 syntax error at the `'` |

Constructs that a rule cannot rewrite safely stop the tool with an error
instead of guessing (e.g. ordered parameter assignments to a module that
needs hidden parameters, a connection whose interface cannot be resolved, a
port default that uses a typed parameter or an identifier that is not a
parameter of the module).

## Verification

* `tests/` - per-rule unit tests (`python -m pytest tests`).
* `scripts/taxi_corpus.sh` - polyfills taxi testbench source sets and runs
  Quartus (Std on the polyfilled, Pro on the original).
* `scripts/mkwrap.py` - turns a port-less cocotb testbench top into a
  synthesizable wrapper with real ports (for synthesis and equivalence).
* `scripts/equiv.sh` - formal equivalence original vs polyfilled with Yosys +
  yosys-slang (`equiv_make` / `equiv_simple` / `equiv_induct`).
* `scripts/variant.sh`, `scripts/mutant.sh` - equivalence for parameter
  variants, and planted mutants that must fail.
* `scripts/slang_check.py` - elaborate a file list with slang, list errors.

The scripts expect external tools, found on `PATH` or through environment
variables: `PYTHON` (a Python with pyslang, default `python3`), `TAXI` (a
checkout of [taxi](https://github.com/fpganinja/taxi)), `OSS_CAD_SUITE`
(Yosys with the yosys-slang plugin, e.g. from
[OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite-build)),
`QUARTUS_STD` / `QUARTUS_PRO` (the `.../quartus` install directories), and
`QUARTUS_FAMILY` / `QUARTUS_DEVICE` (the device to compile for; the device
defaults to `AUTO`).  `SLANG_ARGS` passes extra options to yosys-slang's
`read_slang` in `equiv.sh` (e.g. `--unroll-limit=100000` for large designs
such as `taxi_eth_mac_25g_us`).  Results go to `work/`.

## License

[MIT](LICENSE)
