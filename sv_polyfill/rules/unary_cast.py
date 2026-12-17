"""unary-cast: a cast directly after a unary operator (`~W'(x)`, `-int'(x)`,
`!signed'(x)`) -> the cast in parentheses (`~(W'(x))`).

Quartus Standard rejects a cast as the operand of any unary operator
(error 10170, syntax error at the apostrophe); the same cast after a binary
operator, or inside parentheses, is accepted.  The cast binds tighter than
the unary operator, so the parentheses do not change the meaning.
"""

from pyslang.syntax import SyntaxKind

from ..source import walk

NAME = "unary-cast"
DESCRIPTION = "cast as the operand of a unary operator -> parenthesized cast"

UNARY = {
    SyntaxKind.UnaryPlusExpression,
    SyntaxKind.UnaryMinusExpression,
    SyntaxKind.UnaryBitwiseNotExpression,
    SyntaxKind.UnaryBitwiseAndExpression,
    SyntaxKind.UnaryBitwiseNandExpression,
    SyntaxKind.UnaryBitwiseOrExpression,
    SyntaxKind.UnaryBitwiseNorExpression,
    SyntaxKind.UnaryBitwiseXorExpression,
    SyntaxKind.UnaryBitwiseXnorExpression,
    SyntaxKind.UnaryLogicalNotExpression,
}
CASTS = {SyntaxKind.CastExpression, SyntaxKind.SignedCastExpression}


def apply(design, files):
    for f in files:
        for n in walk(f.tree.root):
            if n.kind not in UNARY or n.operand is None or n.operand.kind not in CASTS:
                continue
            op = n.operand
            f.insert(f.node_start(op), "(", NAME)
            f.insert(f.node_end(op), ")", NAME)
            f.note(NAME, f.node_start(op), f"parenthesized cast after '{n.operatorToken.rawText}'")
