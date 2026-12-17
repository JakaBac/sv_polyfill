"""Rule registry.  Each rule module provides NAME, DESCRIPTION and
apply(design, files), which adds edits/notes to the SourceFile objects."""

from . import bare_generate, inline_genvar, elab_tasks, interface_params, loop_block_names, port_defaults, unary_cast

# Application order.  Rules only add position-based edits to the original
# text, so the order matters only for insertions at the same offset (each
# rule sets explicit priorities for that).
ALL = [interface_params, port_defaults, elab_tasks, inline_genvar, loop_block_names, bare_generate, unary_cast]
BY_NAME = {r.NAME: r for r in ALL}
