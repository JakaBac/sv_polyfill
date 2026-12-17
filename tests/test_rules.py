"""Per-rule unit tests: input text -> expected output text."""

import textwrap

import pytest

from sv_polyfill.cli import polyfill, select_rules
from sv_polyfill.rules import BY_NAME
from sv_polyfill.source import PolyfillError


def run(tmp_path, sources, rules=None, target="quartus-std-25.1"):
    """sources: {filename: text}; returns {filename: output text}."""
    paths = []
    for name, text in sources.items():
        p = tmp_path / name
        p.write_text(textwrap.dedent(text).lstrip("\n"))
        paths.append(str(p))
    rs = [BY_NAME[r] for r in rules] if rules is not None else select_rules(target, [], [])
    files = polyfill(paths, rs)
    return {f.path.split("/")[-1]: f.output() for f in files}


def dd(s):
    return textwrap.dedent(s).lstrip("\n")


IFACE = """
interface p_if #(parameter DATA_W = 8, parameter KEEP_W = (DATA_W+7)/8, parameter logic USER_EN = 1'b0) ();
    logic [DATA_W-1:0] tdata;
    modport src (output tdata);
    modport snk (input tdata);
endinterface
"""


# ---- bare-generate -------------------------------------------------------

def test_bare_generate_if_for_case(tmp_path):
    out = run(tmp_path, {"a.sv": """
        module a #(parameter N = 2) (output logic [N-1:0] y);
        if (N > 1) begin : g
            assign y = '1;
        end else begin : h
            assign y = '0;
        end
        genvar i;
        for (i = 0; i < N; i++) begin : l
        end
        case (N)
            1: begin : c1 end
            default: begin : c2 end
        endcase
        generate if (N) begin : x end endgenerate
        endmodule
        """}, ["bare-generate"])["a.sv"]
    assert out == dd("""
        module a #(parameter N = 2) (output logic [N-1:0] y);
        generate if (N > 1) begin : g
            assign y = '1;
        end else begin : h
            assign y = '0;
        end endgenerate
        genvar i;
        generate for (i = 0; i < N; i++) begin : l
        end endgenerate
        generate case (N)
            1: begin : c1 end
            default: begin : c2 end
        endcase endgenerate
        generate if (N) begin : x end endgenerate
        endmodule
        """)


# ---- inline-genvar -------------------------------------------------------

def test_inline_genvar(tmp_path):
    out = run(tmp_path, {"a.sv": """
        module a;
        for (genvar i = 0; i < 2; i++) begin : l1
            for (genvar j = 0; j < 2; j++) begin : l2 end
            for (genvar j = 0; j < 3; j++) begin : l3 end
        end
        for (genvar i = 0; i < 4; i++) begin : l4 end
        generate for (genvar k = 0; k < 2; k++) begin : l5 end endgenerate
        endmodule
        """}, ["inline-genvar"])["a.sv"]
    assert out == dd("""
        module a;
        genvar i; for (i = 0; i < 2; i++) begin : l1
            genvar j; for (j = 0; j < 2; j++) begin : l2 end
            for (j = 0; j < 3; j++) begin : l3 end
        end
        for (i = 0; i < 4; i++) begin : l4 end
        generate genvar k; for (k = 0; k < 2; k++) begin : l5 end endgenerate
        endmodule
        """)


def test_inline_genvar_with_bare_generate(tmp_path):
    out = run(tmp_path, {"a.sv": """
        module a;
        for (genvar i = 0; i < 2; i++) begin : l1 end
        endmodule
        """}, ["inline-genvar", "bare-generate"])["a.sv"]
    assert "generate genvar i; for (i = 0; i < 2; i++) begin : l1 end endgenerate" in out


# ---- loop-block-names ----------------------------------------------------

def test_loop_block_names(tmp_path):
    out = run(tmp_path, {"a.sv": """
        module a;
        if (1) begin : named end
        for (genvar i = 0; i < 2; i++) begin
            if (1) begin end
            for (genvar j = 0; j < 2; j++) begin end
        end
        for (genvar k = 0; k < 2; k++) begin : has_name end
        endmodule
        """}, ["loop-block-names"])["a.sv"]
    assert "for (genvar i = 0; i < 2; i++) begin : genblk2" in out
    assert "for (genvar j = 0; j < 2; j++) begin : genblk2 end" in out
    assert "begin : has_name end" in out


# ---- elab-tasks ----------------------------------------------------------

def test_elab_tasks(tmp_path):
    out = run(tmp_path, {"a.sv": """
        module a #(parameter W = 8) ();
        if (W < 1)
            $fatal(0, "Error: W must be >= 1 (instance %m)");
        if (W > 64) begin
            $error("too wide: %d", W);
        end
        if (W == 3) $warning("odd width");
        endmodule
        """}, ["elab-tasks"])["a.sv"]
    assert out == dd("""
        module a #(parameter W = 8) ();
        if (W < 1)
            __polyfill_fatal__Error_W_must_be_1_instance __polyfill_check_0();
        if (W > 64) begin
            __polyfill_error__too_wide __polyfill_check_1();
        end
        if (W == 3) begin end
        endmodule
        """)


def test_procedural_fatal_untouched(tmp_path):
    src = {"a.sv": """
        module a (input logic clk);
        always_ff @(posedge clk) if (0) $fatal(1, "x");
        initial $error("y");
        endmodule
        """}
    out = run(tmp_path, src, ["elab-tasks"])["a.sv"]
    assert out == dd(src["a.sv"])


# ---- interface-params ----------------------------------------------------

def test_interface_params_chain(tmp_path):
    out = run(tmp_path, {"p_if.sv": IFACE, "a.sv": """
        module leaf (p_if.snk s, output logic [7:0] y);
        localparam W = s.DATA_W;
        if (s.USER_EN) begin : u end
        assign y = s.tdata[7:0];
        endmodule
        module mid #(parameter X = 1) (p_if.snk s, output logic [7:0] y);
        leaf u (.s(s), .y(y));
        endmodule
        module top (output logic [7:0] y);
        p_if #(.DATA_W(16)) i ();
        mid #(.X(2)) m (.s(i), .y);
        endmodule
        """}, ["interface-params"])
    assert out["p_if.sv"] == dd(IFACE)
    assert out["a.sv"] == dd("""
        module leaf #(parameter __s_DATA_W = 8, parameter logic __s_USER_EN = 1'b0) (p_if.snk s, output logic [7:0] y);
        localparam W = __s_DATA_W;
        if (__s_USER_EN) begin : u end
        assign y = s.tdata[7:0];
        endmodule
        module mid #(parameter X = 1, parameter __s_DATA_W = 8, parameter logic __s_USER_EN = 1'b0) (p_if.snk s, output logic [7:0] y);
        leaf #(.__s_DATA_W(__s_DATA_W), .__s_USER_EN(__s_USER_EN)) u (.s(s), .y(y));
        endmodule
        module top (output logic [7:0] y);
        p_if #(.DATA_W(16)) i (); localparam __i_DATA_W = 16; localparam logic __i_USER_EN = 1'b0;
        mid #(.X(2), .__s_DATA_W(__i_DATA_W), .__s_USER_EN(__i_USER_EN)) m (.s(i), .y);
        endmodule
        """)


def test_interface_params_ordered_param_assignment_rejected(tmp_path):
    # ordered parameter assignments cannot be extended with named ones
    with pytest.raises(PolyfillError):
        run(tmp_path, {"p_if.sv": IFACE, "a.sv": """
            module leaf #(parameter N = 2) (p_if.snk s[N]);
            localparam K = s[0].KEEP_W;
            endmodule
            module top;
            p_if #(.DATA_W(32)) i [2] ();
            leaf #(2) u (.s(i));
            endmodule
            """}, ["interface-params"])


def test_interface_params_default_dependency_and_array(tmp_path):
    out = run(tmp_path, {"p_if.sv": IFACE, "a.sv": """
        module leaf #(parameter N = 2) (p_if.snk s[N]);
        localparam K = s[0].KEEP_W;
        endmodule
        module top;
        p_if #(.DATA_W(32)) i [2] ();
        leaf #(.N(2)) u (.s(i));
        endmodule
        """}, ["interface-params"])["a.sv"]
    assert "module leaf #(parameter N = 2, parameter __s_DATA_W = 8, " \
        "parameter __s_KEEP_W = (__s_DATA_W+7)/8) (p_if.snk s[N]);" in out
    assert "localparam K = __s_KEEP_W;" in out
    assert "p_if #(.DATA_W(32)) i [2] (); localparam __i_DATA_W = 32; " \
        "localparam __i_KEEP_W = (__i_DATA_W+7)/8;" in out
    assert "leaf #(.N(2), .__s_DATA_W(__i_DATA_W), .__s_KEEP_W(__i_KEEP_W)) u" in out


def test_interface_params_local_instance_override_uses_port_param(tmp_path):
    out = run(tmp_path, {"p_if.sv": IFACE, "a.sv": """
        module leaf (p_if.snk s);
        localparam W = s.DATA_W;
        endmodule
        module mid (p_if.snk s);
        for (genvar k = 0; k < 2; k++) begin : g
            p_if #(.DATA_W(s.DATA_W * 2)) t ();
            leaf u (.s(t));
        end
        endmodule
        """}, ["interface-params"])["a.sv"]
    assert "p_if #(.DATA_W(__s_DATA_W * 2)) t (); localparam __t_DATA_W = __s_DATA_W * 2;" in out
    assert "leaf #(.__s_DATA_W(__t_DATA_W)) u (.s(t));" in out
    assert "module mid #(parameter __s_DATA_W = 8) (p_if.snk s);" in out


def test_interface_params_unresolvable_connection(tmp_path):
    with pytest.raises(PolyfillError):
        run(tmp_path, {"p_if.sv": IFACE, "a.sv": """
            module leaf (p_if.snk s);
            localparam W = s.DATA_W;
            endmodule
            module top;
            leaf u (.s(x.y.z));
            endmodule
            """}, ["interface-params"])


# ---- port-defaults -------------------------------------------------------

def test_port_defaults(tmp_path):
    out = run(tmp_path, {"a.sv": """
        module c (input logic a = 1'b1, input logic [7:0] b = 8'd60-1, output logic y);
        assign y = a;
        endmodule
        module t (output logic y1, output logic y2, output logic y3);
        c u1 (.y(y1));
        c u2 (.a(), .y(y2));
        c u3 (.a(1'b0), .b(8'd1), .y(y3));
        endmodule
        """}, ["port-defaults"])["a.sv"]
    assert out == dd("""
        module c (input logic a, input logic [7:0] b, output logic y);
        assign y = a;
        endmodule
        module t (output logic y1, output logic y2, output logic y3);
        c u1 (.y(y1), .a(1'b1), .b(8'd60-1));
        c u2 (.a(), .y(y2), .b(8'd60-1));
        c u3 (.a(1'b0), .b(8'd1), .y(y3));
        endmodule
        """)


def test_port_defaults_parameter_references(tmp_path):
    out = run(tmp_path, {"a.sv": """
        package pk; localparam X = 5; endpackage
        module c #(parameter CNT = 2, parameter M = CNT*2) (
            input logic v[CNT] = '{CNT{1'b1}},
            input logic [7:0] x = M + L + pk::X,
            output logic y);
        localparam L = M + 1;
        assign y = v[0];
        endmodule
        module t #(parameter N = 3) (output logic y1, y2, y3, y4);
        c #(.CNT(N+1)) u1 (.y(y1));
        c u2 (.y(y2), .x(8'd0));
        c #(4, 7) u3 (.y(y3));
        c #(.M(N)) u4 (.y(y4));
        endmodule
        """}, ["port-defaults"])["a.sv"]
    assert out == dd("""
        package pk; localparam X = 5; endpackage
        module c #(parameter CNT = 2, parameter M = CNT*2) (
            input logic v[CNT],
            input logic [7:0] x,
            output logic y);
        localparam L = M + 1;
        assign y = v[0];
        endmodule
        module t #(parameter N = 3) (output logic y1, y2, y3, y4);
        c #(.CNT(N+1)) u1 (.y(y1), .v('{(N+1){1'b1}}), .x(((N+1)*2) + (((N+1)*2) + 1) + pk::X));
        c u2 (.y(y2), .x(8'd0), .v('{2{1'b1}}));
        c #(4, 7) u3 (.y(y3), .v('{4{1'b1}}), .x(7 + (7 + 1) + pk::X));
        c #(.M(N)) u4 (.y(y4), .v('{2{1'b1}}), .x(N + (N + 1) + pk::X));
        endmodule
        """)


@pytest.mark.parametrize("decl, msg", [
    ("parameter logic [3:0] W = 4) (input logic [7:0] x = W", "typed parameter W"),
    ("parameter W = 4) (input logic [7:0] x = Z", "references Z"),
    ("parameter W = 4) (input logic [7:0] x = W + q.r", "not supported"),
])
def test_port_defaults_unmovable_rejected(tmp_path, decl, msg):
    with pytest.raises(PolyfillError, match=msg):
        run(tmp_path, {"a.sv": f"""
            module c #({decl}, output logic y);
            endmodule
            module t (output logic y);
            c u (.y(y));
            endmodule
            """}, ["port-defaults"])


# ---- unary-cast ----------------------------------------------------------

def test_unary_cast(tmp_path):
    out = run(tmp_path, {"a.sv": """
        module a #(parameter W = 4) (input logic [7:0] a, output logic [31:0] z);
        assign z = ~W'(a) + -(signed'(a)) + !int'(a) + 3'(a) + ~(W'(a)) + &(W+1)'(a) + -unsigned'(a);
        endmodule
        """}, ["unary-cast"])["a.sv"]
    assert out == dd("""
        module a #(parameter W = 4) (input logic [7:0] a, output logic [31:0] z);
        assign z = ~(W'(a)) + -(signed'(a)) + !(int'(a)) + 3'(a) + ~(W'(a)) + &((W+1)'(a)) + -(unsigned'(a));
        endmodule
        """)


# ---- line numbers are preserved by every rule ---------------------------

def test_line_count_preserved(tmp_path):
    src = {"p_if.sv": IFACE, "a.sv": """
        module leaf (p_if.snk s, input logic e = 1'b0);
        localparam W = s.DATA_W;
        for (genvar i = 0; i < 2; i++) begin
            if (W != 8) $fatal(0, "bad");
        if (W > ~4'(i)) begin : q end
        end
        endmodule
        module top;
        p_if #(.DATA_W(8)) i ();
        leaf u (.s(i));
        endmodule
        """}
    out = run(tmp_path, src)
    assert out["a.sv"].count("\n") == dd(src["a.sv"]).count("\n")
