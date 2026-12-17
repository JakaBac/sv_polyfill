"""elab-tasks: elaboration system tasks ($fatal/$error/$warning/$info in
generate scope).

$fatal / $error are replaced by an instance of a deliberately undefined
module whose name carries the message, e.g.

    $fatal(0, "Error: Interface DATA_W parameter mismatch (instance %m)");
 -> __polyfill_fatal__Error_Interface_DATA_W_parameter_mismatch_instance __polyfill_check_0();

When the guarding generate condition is false the instance is not elaborated
and nothing happens; when the check fires, the target tool stops with an
"undefined entity" error naming the message.  $warning / $info are dropped
(reported).  Edits stay on the original line.
"""

import re

from pyslang.syntax import SyntaxKind

from ..design import is_generate_body
from ..source import walk, elems, unwrap_expr

NAME = "elab-tasks"
DESCRIPTION = ("elaboration $fatal/$error -> instance of an undefined module named after the "
               "message; $warning/$info dropped")

MAX_MSG = 80


def _message(task):
    if task.arguments is None:
        return ""
    for a in elems(task.arguments.parameters):
        e = unwrap_expr(getattr(a, "expr", None))
        if e is not None and e.kind == SyntaxKind.StringLiteralExpression:
            return e.getFirstToken().valueText
    return ""


def module_name(kind, msg):
    m = re.sub(r"%[-+0 #]*\d*(\.\d+)?[a-zA-Z]", " ", msg)
    m = re.sub(r"[^A-Za-z0-9]+", "_", m).strip("_")
    m = m[:MAX_MSG].rstrip("_")
    return f"__polyfill_{kind}__{m}" if m else f"__polyfill_{kind}"


def _is_direct_generate_body(task):
    return task.parent is not None and is_generate_body(task.parent, task)


def apply(design, files):
    for f in files:
        count = 0
        for n in walk(f.tree.root):
            if n.kind != SyntaxKind.ElabSystemTask:
                continue
            task = n.name.valueText
            s, e = f.node_start(n), f.node_end(n)
            msg = _message(n)
            if task in ("$fatal", "$error"):
                kind = task[1:]
                mod = module_name(kind, msg)
                f.add_edit(s, e, f"{mod} __polyfill_check_{count}();", NAME)
                count += 1
                f.note(NAME, s, f"{task} -> undefined module {mod}")
            else:
                f.add_edit(s, e, "begin end" if _is_direct_generate_body(n) else "", NAME)
                f.note(NAME, s, f"dropped {task}(\"{msg}\")", level="warning")
