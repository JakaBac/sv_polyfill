"""Target profiles: which rules a given tool needs.

A target lists the rules for the constructs that tool rejects; everything
else is passed through unchanged.
"""

TARGETS = {
    "quartus-std-25.1": {
        "description": "Intel Quartus Prime Standard 25.1 (e.g. Stratix V, Cyclone V, Arria V)",
        "rules": ["bare-generate", "inline-genvar", "loop-block-names", "elab-tasks",
                  "interface-params", "port-defaults", "unary-cast"],
    },
    "none": {
        "description": "no rewriting (copy only); useful as a baseline",
        "rules": [],
    },
}
