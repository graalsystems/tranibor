# SPDX-License-Identifier: Apache-2.0
"""The tiny expression grammar of a report (ADR 0309 §2, S97-05): parsed by hand, never evaluated as code.

    expression := or
    or         := and ("or" and)*
    and        := not ("and" not)*
    not        := "not" not | comparison
    comparison := sum (("==" | "!=" | "<" | "<=" | ">" | ">=") sum | "in" "(" literal ("," literal)* ")")?
    sum        := product (("+" | "-") product)*
    product    := unary (("*" | "/") unary)*
    unary      := "-" unary | atom
    atom       := number | text | name | name "(" (expression ("," expression)*)? ")" | "(" expression ")"
    number     := digits ("." digits)?
    text       := "'" any but "'" "'" | '"' any but '"' '"'

A name is a column or a parameter; which functions a call may name depends on where the expression is (a
computed column or a measure) and is checked by `check.py`, not here. A parse error is a `ExpressionError`
whose message is a sentence. Nothing here imports, looks up an attribute or calls Python: the tree is data.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache

#: Words of the grammar, which therefore cannot name a column or a parameter.
KEYWORDS = frozenset({"and", "or", "not", "in"})
#: How deep parentheses and calls may nest: enough for any report, and far from Python's recursion limit.
MAX_DEPTH = 32

_TOKEN = re.compile(
    r"""\s*(?:
        (?P<number>\d+(?:\.\d+)?)
      | (?P<text>'[^']*'|"[^"]*")
      | (?P<name>[A-Za-z_][A-Za-z0-9_]*)
      | (?P<op>==|!=|<=|>=|[-+*/(),<>])
    )""",
    re.VERBOSE,
)


class ExpressionError(ValueError):
    """An expression that is not of the grammar; the message says where."""


@dataclass(frozen=True, slots=True)
class Number:
    value: Decimal


@dataclass(frozen=True, slots=True)
class Text:
    value: str


@dataclass(frozen=True, slots=True)
class Name:
    name: str


@dataclass(frozen=True, slots=True)
class Negate:
    operand: Node


@dataclass(frozen=True, slots=True)
class Arithmetic:
    op: str  # + - * /
    left: Node
    right: Node


@dataclass(frozen=True, slots=True)
class Compare:
    op: str  # == != < <= > >=
    left: Node
    right: Node


@dataclass(frozen=True, slots=True)
class Among:
    """`left in (literal, ...)`."""

    left: Node
    options: tuple[Number | Text, ...]


@dataclass(frozen=True, slots=True)
class Logic:
    op: str  # and, or
    left: Node
    right: Node


@dataclass(frozen=True, slots=True)
class Not:
    operand: Node


@dataclass(frozen=True, slots=True)
class Call:
    function: str
    args: tuple[Node, ...]


Node = Number | Text | Name | Negate | Arithmetic | Compare | Among | Logic | Not | Call


def _tokens(text: str) -> list[tuple[str, str, int]]:
    out: list[tuple[str, str, int]] = []
    position = 0
    while position < len(text):
        if text[position:].strip() == "":
            break
        found = _TOKEN.match(text, position)
        if found is None or found.lastgroup is None:
            start = position + len(text[position:]) - len(text[position:].lstrip())
            raise ExpressionError(f"`{text[start]}` at position {start + 1} is not part of the grammar")
        kind = found.lastgroup
        out.append((kind, found.group(kind), found.start(kind)))
        position = found.end()
    return out


class _Parser:
    def __init__(self, text: str) -> None:
        self.text = text
        self.tokens = _tokens(text)
        self.at = 0
        self.depth = 0

    def peek(self) -> tuple[str, str, int] | None:
        return self.tokens[self.at] if self.at < len(self.tokens) else None

    def is_(self, value: str) -> bool:
        token = self.peek()
        return token is not None and token[1] == value and token[0] in ("op", "name")

    def take(self, value: str) -> None:
        token = self.peek()
        if token is None or token[1] != value:
            where = f"`{token[1]}` at position {token[2] + 1}" if token else "the end"
            raise ExpressionError(f"`{value}` was expected, not {where}")
        self.at += 1

    def parse(self) -> Node:
        if not self.tokens:
            raise ExpressionError("the expression is empty")
        node = self.or_()
        token = self.peek()
        if token is not None:
            raise ExpressionError(f"`{token[1]}` at position {token[2] + 1} does not continue the expression")
        return node

    def or_(self) -> Node:
        node = self.and_()
        while self.is_("or"):
            self.at += 1
            node = Logic("or", node, self.and_())
        return node

    def and_(self) -> Node:
        node = self.not_()
        while self.is_("and"):
            self.at += 1
            node = Logic("and", node, self.not_())
        return node

    def not_(self) -> Node:
        if self.is_("not"):
            self.at += 1
            with _Deeper(self):
                return Not(self.not_())
        return self.comparison()

    def comparison(self) -> Node:
        left = self.sum_()
        token = self.peek()
        if token is not None and token[0] == "op" and token[1] in ("==", "!=", "<", "<=", ">", ">="):
            self.at += 1
            return Compare(token[1], left, self.sum_())
        if self.is_("in"):
            self.at += 1
            self.take("(")
            options = [self.literal()]
            while self.is_(","):
                self.at += 1
                options.append(self.literal())
            self.take(")")
            return Among(left, tuple(options))
        return left

    def literal(self) -> Number | Text:
        token = self.peek()
        if token is None or token[0] not in ("number", "text"):
            where = f"`{token[1]}`" if token else "the end"
            raise ExpressionError(f"`in` lists numbers or texts, not {where}")
        self.at += 1
        return Number(Decimal(token[1])) if token[0] == "number" else Text(token[1][1:-1])

    def sum_(self) -> Node:
        node = self.product()
        while self.is_("+") or self.is_("-"):
            op = self.tokens[self.at][1]
            self.at += 1
            node = Arithmetic(op, node, self.product())
        return node

    def product(self) -> Node:
        node = self.unary()
        while self.is_("*") or self.is_("/"):
            op = self.tokens[self.at][1]
            self.at += 1
            node = Arithmetic(op, node, self.unary())
        return node

    def unary(self) -> Node:
        if self.is_("-"):
            self.at += 1
            with _Deeper(self):
                return Negate(self.unary())
        return self.atom()

    def atom(self) -> Node:
        token = self.peek()
        if token is None:
            raise ExpressionError("the expression ends where a value was expected")
        kind, value, start = token
        self.at += 1
        if kind == "number":
            return Number(Decimal(value))
        if kind == "text":
            return Text(value[1:-1])
        if kind == "name":
            if value in KEYWORDS:
                raise ExpressionError(
                    f"`{value}` at position {start + 1} is a word of the grammar, not a value"
                )
            if not self.is_("("):
                return Name(value)
            self.at += 1
            with _Deeper(self):
                args: list[Node] = []
                if not self.is_(")"):
                    args.append(self.or_())
                    while self.is_(","):
                        self.at += 1
                        args.append(self.or_())
                self.take(")")
            return Call(value, tuple(args))
        if value == "(":
            with _Deeper(self):
                node = self.or_()
            self.take(")")
            return node
        raise ExpressionError(f"`{value}` at position {start + 1} is not where a value starts")


class _Deeper:
    def __init__(self, parser: _Parser) -> None:
        self.parser = parser

    def __enter__(self) -> None:
        self.parser.depth += 1
        if self.parser.depth > MAX_DEPTH:
            raise ExpressionError(f"the expression nests deeper than {MAX_DEPTH} levels")

    def __exit__(self, *_: object) -> None:
        self.parser.depth -= 1


@lru_cache(maxsize=4096)
def parse(text: str) -> Node:
    """The tree of an expression; `ExpressionError` with a sentence when it is not of the grammar. Parsed once
    per text: a tree is frozen data, and a measure is evaluated once per group of every block that shows it
    (S97-06's security review: reparsing it each time was most of a 183-second resolution)."""
    return _Parser(text).parse()
