"""Find the string expressions in one source file that might be prompts (design §18.1).

Pure: `scan(path, source)` parses the bytes once with tree-sitter and returns every string
expression whose text is at least `MIN_LENGTH` characters, in source order. It never filters by
meaning (SQL, HTML, log lines are all returned) — rating them is the score's job (§18.2).

How a file is read:

1. Every literal node is found with one tree-sitter query.
2. Each literal climbs to the largest expression it is a *part* of: a `+` concatenation, an implicit
   concatenation, a join, `string.Concat`, `textwrap.dedent`, a trim. That expression is built once
   into text, non-literal parts and interpolations becoming `{expr}` placeholders.
3. The expression climbs further to find what it is bound to: a variable, field, property or
   constant (`name`), an object key or keyword argument (`keyword`) and the call it is passed to
   (`sink`). The enclosing namespaces, classes and functions give the `symbol`.
4. C# `StringBuilder.Append*` calls on one receiver in one body become one candidate.

Tree-sitter is error-tolerant: a file with syntax errors still yields what parses.
"""

import re
import textwrap
import threading
import unicodedata
from bisect import bisect_left
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import cache
from pathlib import PurePosixPath
from typing import Literal

from tree_sitter import Node, Parser, Query, QueryCursor, Tree
from tree_sitter_language_pack import get_language, get_parser

from lite_prompt.code import MIN_LENGTH, Candidate, Language

MAX_SOURCE_BYTES = 1_048_576  # larger files are skipped (generated or minified, never hand-written)

_Grammar = Literal["csharp", "python", "typescript", "tsx", "javascript"]

_EXTENSIONS: dict[str, tuple[Language, _Grammar]] = {
    ".cs": ("csharp", "csharp"),
    ".py": ("python", "python"),
    ".ts": ("typescript", "typescript"),
    ".mts": ("typescript", "typescript"),
    ".cts": ("typescript", "typescript"),
    ".tsx": ("typescript", "tsx"),
    ".js": ("javascript", "javascript"),
    ".jsx": ("javascript", "javascript"),
    ".mjs": ("javascript", "javascript"),
    ".cjs": ("javascript", "javascript"),
}


def language_of(path: str) -> Language | None:
    """The language of a file by its extension, or None when it is not scanned."""
    found = _EXTENSIONS.get(PurePosixPath(path).suffix.lower())
    return found[0] if found else None


def scan(path: str, source: bytes) -> list[Candidate]:
    """Every string expression in `source` of at least `MIN_LENGTH` characters, in source order."""
    found = _EXTENSIONS.get(PurePosixPath(path).suffix.lower())
    if found is None or len(source) > MAX_SOURCE_BYTES:
        return []
    language, grammar = found
    tree = _parser(grammar).parse(source)
    scanner: _Scanner
    if language == "csharp":
        scanner = _CSharp(path, language, source, tree)
    elif language == "python":
        scanner = _Python(path, language, source, tree)
    else:
        scanner = _Script(path, language, source, tree)
    return scanner.run(_literal_query(grammar))


# --- parsers and queries -------------------------------------------------------------------------

_LITERAL_TYPES: dict[Language, tuple[str, ...]] = {
    "csharp": (
        "string_literal",
        "verbatim_string_literal",
        "raw_string_literal",
        "interpolated_string_expression",
    ),
    "python": ("string",),
    "typescript": ("string", "template_string"),
    "javascript": ("string", "template_string"),
}

_GRAMMAR_LANGUAGE: dict[_Grammar, Language] = {
    "csharp": "csharp",
    "python": "python",
    "typescript": "typescript",
    "tsx": "typescript",
    "javascript": "javascript",
}

_local = threading.local()  # a Parser is not safe to share between threads


def _parser(grammar: _Grammar) -> Parser:
    parsers: dict[str, Parser] | None = getattr(_local, "parsers", None)
    if parsers is None:
        parsers = {}
        _local.parsers = parsers
    if grammar not in parsers:
        parsers[grammar] = get_parser(grammar)
    return parsers[grammar]


@cache
def _builder_query() -> Query:
    """C# StringBuilder use: Append* calls, and what starts a builder's new text (`Clear()`, a
    declaration or assignment of a `new` object)."""
    names = " ".join(f'"{name}"' for name in sorted(_CS_APPEND))
    created = "[(object_creation_expression) (implicit_object_creation_expression)]"
    pattern = f"""
        (invocation_expression function: (member_access_expression
            name: (identifier) @member (#any-of? @member {names}))) @call
        (invocation_expression function: (member_access_expression
            name: (identifier) @clear (#eq? @clear "Clear"))) @reset_call
        (variable_declarator name: (identifier) {created}) @reset_declarator
        (assignment_expression right: {created}) @reset_assignment
    """
    return Query(get_language("csharp"), pattern)


@cache
def _literal_query(grammar: _Grammar) -> Query:
    types = _LITERAL_TYPES[_GRAMMAR_LANGUAGE[grammar]]
    pattern = "[" + " ".join(f"({t})" for t in types) + "] @literal"
    return Query(get_language(grammar), pattern)


# --- escapes -------------------------------------------------------------------------------------

_SIMPLE_ESCAPES: dict[Language, dict[str, str]] = {
    "csharp": {
        "'": "'",
        '"': '"',
        "\\": "\\",
        "0": "\0",
        "a": "\a",
        "b": "\b",
        "e": "\x1b",
        "f": "\f",
        "n": "\n",
        "r": "\r",
        "t": "\t",
        "v": "\v",
    },
    "python": {
        "\\": "\\",
        "'": "'",
        '"': '"',
        "a": "\a",
        "b": "\b",
        "f": "\f",
        "n": "\n",
        "r": "\r",
        "t": "\t",
        "v": "\v",
        "\n": "",
        "\r\n": "",
    },
    "typescript": {
        "b": "\b",
        "f": "\f",
        "n": "\n",
        "r": "\r",
        "t": "\t",
        "v": "\v",
        "0": "\0",
        "\n": "",
        "\r\n": "",
        "\r": "",
        "\u2028": "",
        "\u2029": "",
    },
}
_SIMPLE_ESCAPES["javascript"] = _SIMPLE_ESCAPES["typescript"]


def _decode_escape(escape: str, language: Language) -> str:
    """The character an escape sequence stands for; an escape it cannot read stays as written."""
    body = escape[1:]
    simple = _SIMPLE_ESCAPES[language]
    if body in simple:
        return simple[body]
    if not body:
        return escape
    kind, digits = body[0], body[1:]
    try:
        if language == "csharp":
            if kind in "xuU":
                return chr(int(digits, 16))
            return escape
        if language == "python":
            if kind in "xuU":
                return chr(int(digits, 16))
            if kind == "N":
                return unicodedata.lookup(digits.strip("{}"))
            if kind in "01234567":
                return chr(int(body, 8))
            return escape
        # TypeScript / JavaScript
        if kind == "x" or (kind == "u" and not digits.startswith("{")):
            return chr(int(digits, 16))
        if kind == "u":
            return chr(int(digits.strip("{}"), 16))
        return body  # an unknown escape is the character itself ("\`" → "`")
    except (ValueError, KeyError, OverflowError):
        return escape


_SURROGATE = re.compile("[\ud800-\udfff]")


def _join_surrogates(text: str) -> str:
    """`\\uD83D\\uDE00` decodes to two surrogates; join them into one character (or U+FFFD)."""
    if _SURROGATE.search(text) is None:
        return text
    return text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")


def _squash(text: str) -> str:
    """An expression as one line: interpolations and placeholders never span lines."""
    return " ".join(text.split())


def _trim_raw(content: str) -> str:
    """C# 11 raw string rules: a multi-line raw literal drops its first and last line, and the
    closing line's whitespace is removed from the start of every content line."""
    if "\n" not in content:
        return content
    body = content[content.index("\n") + 1 :]
    last = body.rfind("\n")
    if last == -1:
        return ""
    indent = body[last + 1 :]
    if indent.strip():
        return body  # malformed: the closing quotes share a line with content
    lines = body[:last].split("\n")
    trimmed = [
        line[len(indent) :] if line.startswith(indent) else ("" if not line.strip() else line)
        for line in lines
    ]
    return "\n".join(trimmed)


# --- shared machinery ----------------------------------------------------------------------------


@dataclass(frozen=True)
class _Built:
    text: str
    assembled: bool


@dataclass
class _Context:
    name: str | None = None
    keyword: str | None = None
    sink: str | None = None
    named_by: int | None = None  # id of a declaration that gave the name; not an owner segment


def _last_segment(text: str) -> str:
    plain = re.sub(r"<.*>", "", text)
    tokens = re.findall(r"[A-Za-z_$#@][\w$]*", plain)
    return tokens[-1].lstrip("@#") if tokens else plain


def _field(node: Node, name: str) -> Node | None:
    return node.child_by_field_name(name)


def _position(call: Node) -> int:
    """Where a call's own arguments start: in `sb.Append(a).Append(b)` the inner call's do first."""
    return (_field(call, "arguments") or call).start_byte


class _Scanner:
    language: Language
    # node types a literal may sit under while still being a part of a larger string expression
    pass_types: frozenset[str] = frozenset()
    # of those, the ones that can themselves be built into text
    buildable: frozenset[str] = frozenset()
    plus_types: frozenset[str] = frozenset()

    def __init__(self, path: str, language: Language, source: bytes, tree: Tree) -> None:
        self.path = path
        self.language = language
        self.source = source
        self.tree = tree
        self.consumed: set[int] = set()
        # each enclosing expression is built once, whichever of its literals asks first (a join
        # too large to build would otherwise be retried, and its separator decoded, per literal)
        self._roots: dict[int, tuple[_Built | None, list[int]]] = {}
        self.candidates: list[tuple[int, Candidate]] = []
        self._collect: list[int] | None = None

    # text helpers

    def text(self, node: Node) -> str:
        return self.source[node.start_byte : node.end_byte].decode("utf-8", "replace")

    def gap(self, start: int, end: int) -> str:
        return self.source[start:end].decode("utf-8", "replace").replace("\r\n", "\n")

    def placeholder(self, node: Node | None) -> str:
        return "{" + (_squash(self.text(node)) if node is not None else "") + "}"

    def content(
        self,
        start: int,
        end: int,
        specials: Iterable[Node],
        interpolation: Callable[[Node], Node | None],
        transform: Callable[[str], str] = lambda s: s,
    ) -> tuple[str, int]:
        """Literal text between `start` and `end` bytes; `specials` are the escape and
        interpolation nodes inside it, in order. Returns the text and the number of placeholders.
        (The grammars emit no escape nodes in raw or verbatim literals, so every one is decoded.)"""
        out: list[str] = []
        holes = 0
        pos = start
        for node in specials:
            out.append(transform(self.gap(pos, node.start_byte)))
            kind = node.type
            if kind == "escape_sequence":
                out.append(_decode_escape(self.text(node), self.language))
            elif kind == "escape_interpolation":
                out.append(self.text(node)[0])
            else:
                out.append(self.placeholder(interpolation(node)))
                holes += 1
            pos = node.end_byte
        out.append(transform(self.gap(pos, end)))
        return "".join(out), holes

    def consume(self, node: Node) -> None:
        if self._collect is not None:
            self._collect.append(node.id)

    # building

    def literal(self, node: Node) -> _Built | None:
        raise NotImplementedError

    def build_other(self, node: Node) -> _Built | None:
        """Composite shapes particular to the language (join, Concat, dedent, trim)."""
        return None

    def build(self, node: Node) -> _Built | None:
        kind = node.type
        if kind in _LITERAL_TYPES[self.language]:
            built = self.literal(node)
            if built is not None:
                self.consume(node)
            return built
        if kind == "parenthesized_expression":
            inner = node.named_children
            return self.build(inner[0]) if len(inner) == 1 else None
        if kind in self.plus_types and self.is_plus(node):
            return self.join_parts(self.flatten_plus(node), "")
        return self.build_other(node)

    def is_plus(self, node: Node) -> bool:
        op = _field(node, "operator")
        return op is not None and op.type == "+"

    def flatten_plus(self, node: Node) -> list[Node]:
        """The operands of a `+` chain, left to right (iterative: chains can be long)."""
        out: list[Node] = []
        stack = [node]
        while stack:
            cur = stack.pop()
            if cur.type == "parenthesized_expression" and len(cur.named_children) == 1:
                inner = cur.named_children[0]
                if inner.type in self.plus_types and self.is_plus(inner):
                    cur = inner
            if cur.type in self.plus_types and self.is_plus(cur):
                left, right = _field(cur, "left"), _field(cur, "right")
                if left is None or right is None:
                    out.append(cur)
                    continue
                stack.append(right)
                stack.append(left)
            else:
                out.append(cur)
        return out

    def join_parts(self, parts: list[Node], separator: str) -> _Built | None:
        """The parts joined by `separator`; None when none is a literal, or when the result
        would pass the source size cap (a long separator between many parts would build text
        many times the file's size)."""
        texts: list[str] = []
        literal = False
        size = len(separator) * max(0, len(parts) - 1)
        if size > MAX_SOURCE_BYTES:
            return None
        for part in parts:
            built = self.build(part)
            if built is None:
                texts.append(self.placeholder(part))
            else:
                texts.append(built.text)
                literal = True
            size += len(texts[-1])
            if size > MAX_SOURCE_BYTES:
                return None
        if not literal:
            return None
        return _Built(separator.join(texts), True)

    def built_join(self, separator: Node | None, elements: list[Node]) -> _Built | None:
        """A join of `elements`; at least one of them must be a literal."""
        if separator is None:
            sep = ","
        else:
            sep_built = self.build(separator)
            sep = sep_built.text if sep_built is not None else self.placeholder(separator)
        return self.join_parts(elements, sep)

    # root and context

    def root(self, literal: Node) -> tuple[Node, _Built, list[int]] | None:
        """The largest string expression `literal` is a part of, built."""
        chain: list[Node] = []
        cur = literal
        while (parent := cur.parent) is not None and parent.type in self.pass_types:
            chain.append(parent)
            cur = parent
        for node in reversed(chain):
            if node.type not in self.buildable:
                continue
            if node.id not in self._roots:
                collected: list[int] = []
                self._roots[node.id] = (self.build_collecting(node, collected), collected)
            built, collected = self._roots[node.id]
            if built is not None and literal.id in collected:
                return node, built, collected
        collected = []
        built = self.build_collecting(literal, collected)
        return (literal, built, collected) if built is not None else None

    def build_collecting(self, node: Node, collected: list[int]) -> _Built | None:
        saved = self._collect
        self._collect = collected
        try:
            return self.build(node)
        finally:
            self._collect = saved

    def ignored(self, root: Node) -> bool:
        return False

    def key_text(self, key: Node) -> str:
        """An object / dict key as written, a quoted key without its quotes."""
        if key.type == "string":
            built = self.literal(key)
            if built is not None:
                return built.text
        return self.text(key)

    def context(self, root: Node) -> _Context:
        raise NotImplementedError

    def owner(self, node: Node, skip: int | None) -> list[str]:
        """Names of the declarations around `node`, outermost first."""
        names: list[str] = []
        cur: Node | None = node
        while cur is not None:
            if cur.id != skip:
                name = self.owner_name(cur)
                if name:
                    names.append(name)
            cur = cur.parent
        names.reverse()
        return names

    def owner_name(self, node: Node) -> str | None:
        raise NotImplementedError

    def prefix(self) -> list[str]:
        """The module (Python, TS / JS): the path without its extension, slashes as dots."""
        stem = str(PurePosixPath(self.path).with_suffix(""))
        return [stem.replace("/", ".")]

    def symbol(self, node: Node, ctx: _Context) -> str:
        leaf: list[str] = []
        if ctx.name:
            leaf.append(ctx.name)
        if ctx.keyword:
            leaf.append(ctx.keyword)
        if not leaf and ctx.sink:
            leaf.append(_last_segment(ctx.sink))
        parts = [*self.prefix(), *self.owner(node, ctx.named_by), *leaf]
        return ".".join(p for p in parts if p) or PurePosixPath(self.path).stem

    # the scan

    def add(self, node: Node, start: Node, end: Node, built: _Built, ctx: _Context) -> None:
        text = _join_surrogates(built.text)
        if len(text) < MIN_LENGTH:
            return
        candidate = Candidate(
            path=self.path,
            language=self.language,
            symbol=self.symbol(node, ctx),
            line_start=start.start_point.row + 1,
            line_end=end.end_point.row + 1,
            text=text,
            assembled=built.assembled,
            name=ctx.name,
            sink=ctx.sink,
            keyword=ctx.keyword,
        )
        self.candidates.append((start.start_byte, candidate))

    def prepare(self) -> None:
        """Language-specific candidates found before the literal pass (C# StringBuilder)."""

    def run(self, query: Query) -> list[Candidate]:
        self.prepare()
        literals = QueryCursor(query).captures(self.tree.root_node).get("literal", [])
        literals.sort(key=lambda n: n.start_byte)
        for literal in literals:
            if literal.id in self.consumed:
                continue
            found = self.root(literal)
            if found is None:
                continue
            node, built, collected = found
            self.consumed.update(collected)
            if self.ignored(node):
                continue
            self.add(node, node, node, built, self.context(node))
        self.candidates.sort(key=lambda item: item[0])
        return [candidate for _, candidate in self.candidates]


# --- C# ------------------------------------------------------------------------------------------

_CS_TYPES = frozenset(
    {
        "class_declaration",
        "struct_declaration",
        "record_declaration",
        "record_struct_declaration",
        "interface_declaration",
        "enum_declaration",
    }
)
_CS_MEMBERS = frozenset(
    {
        "method_declaration",
        "constructor_declaration",
        "destructor_declaration",
        "local_function_statement",
        "property_declaration",
        "operator_declaration",
    }
)
_CS_BODIES = _CS_MEMBERS | {"lambda_expression", "accessor_declaration", "global_statement"}
# an attribute never contains these, so the search for one ends there
_CS_STOP_ATTRIBUTE_SEARCH = frozenset({"block", "declaration_list", "compilation_unit"})
_CS_APPEND = frozenset({"Append", "AppendLine", "AppendFormat"})
_CS_TRIM = frozenset({"Trim", "TrimStart", "TrimEnd"})


class _CSharp(_Scanner):
    pass_types = frozenset(
        {
            "binary_expression",
            "parenthesized_expression",
            "argument",
            "argument_list",
            "invocation_expression",
            "member_access_expression",
            "initializer_expression",
            "array_creation_expression",
            "implicit_array_creation_expression",
            "collection_expression",
            "collection_element",
            "expression_element",
        }
    )
    buildable = frozenset(
        {"binary_expression", "parenthesized_expression", "invocation_expression"}
    )
    plus_types = frozenset({"binary_expression"})

    def __init__(self, path: str, language: Language, source: bytes, tree: Tree) -> None:
        super().__init__(path, language, source, tree)
        self._namespace: list[str] = []
        for child in tree.root_node.named_children:
            if child.type == "file_scoped_namespace_declaration":
                name = _field(child, "name")
                if name is not None:
                    self._namespace = [self.text(name)]

    def literal(self, node: Node) -> _Built | None:
        kind = node.type
        children = node.children
        if kind == "string_literal":
            start = children[0].end_byte if children else node.start_byte
            close = next((c for c in reversed(children[1:]) if c.type == '"'), None)
            end = close.start_byte if close is not None else node.end_byte
            specials = [c for c in children if c.type == "escape_sequence"]
            text, _ = self.content(start, end, specials, lambda n: None)
            return _Built(text, False)
        if kind == "verbatim_string_literal":
            raw = self.text(node)
            body = raw[2:-1] if len(raw) >= 3 and raw.endswith('"') else raw[2:]
            return _Built(body.replace("\r\n", "\n").replace('""', '"'), False)
        if kind == "raw_string_literal":
            content = [c for c in children if c.type == "raw_string_content"]
            text = "".join(self.gap(c.start_byte, c.end_byte) for c in content)
            return _Built(_trim_raw(text), False)
        return self.interpolated(node)

    def interpolated(self, node: Node) -> _Built:
        children = node.children
        quotes = [c for c in children if c.type in ('"', "interpolation_quote")]
        start_node = next((c for c in children if c.type == "interpolation_start"), None)
        prefix = self.text(start_node) if start_node is not None else "$"
        raw = any(c.type == "interpolation_quote" for c in children)
        verbatim = "@" in prefix
        start = quotes[0].end_byte if quotes else node.start_byte
        end = quotes[-1].start_byte if len(quotes) > 1 else node.end_byte
        specials = [c for c in children if c.type in ("escape_sequence", "interpolation")]

        def transform(text: str) -> str:
            if raw:
                return text
            if verbatim:
                text = text.replace('""', '"')
            return text.replace("{{", "{").replace("}}", "}")

        text, holes = self.content(start, end, specials, self._expression, transform)
        if raw:
            text = _trim_raw(text)
        return _Built(text, holes > 0)

    @staticmethod
    def _expression(node: Node) -> Node | None:
        skip = {
            "interpolation_brace",
            "interpolation_alignment_clause",
            "interpolation_format_clause",
        }
        return next((c for c in node.named_children if c.type not in skip), None)

    def arguments(self, call: Node) -> list[Node]:
        args = _field(call, "arguments")
        if args is None:
            return []
        out: list[Node] = []
        for arg in args.named_children:
            if arg.type != "argument":
                continue
            value = arg.named_children[-1] if arg.named_children else None
            if value is not None:
                out.append(value)
        return out

    def build_other(self, node: Node) -> _Built | None:
        if node.type != "invocation_expression":
            return None
        function = _field(node, "function")
        if function is None:
            return None
        name = _squash(self.text(function))
        args = self.arguments(node)
        if name in ("string.Concat", "String.Concat", "System.String.Concat"):
            return self.join_parts(args, "")
        if name in ("string.Join", "String.Join", "System.String.Join") and len(args) >= 2:
            rest = args[1:]
            if len(rest) == 1 and rest[0].type in (
                "array_creation_expression",
                "implicit_array_creation_expression",
                "collection_expression",
            ):
                rest = self.elements(rest[0])
            return self.built_join(args[0], rest)
        if function.type == "member_access_expression" and not args:
            member = _field(function, "name")
            receiver = _field(function, "expression")
            if member is not None and receiver is not None and self.text(member) in _CS_TRIM:
                built = self.build(receiver)
                if built is None:
                    return None
                strip = {"Trim": str.strip, "TrimStart": str.lstrip, "TrimEnd": str.rstrip}
                return _Built(strip[self.text(member)](built.text), built.assembled)
        return None

    @staticmethod
    def elements(node: Node) -> list[Node]:
        if node.type == "collection_expression":
            out: list[Node] = []
            for element in node.named_children:
                inner = element.named_children[0] if element.named_children else None
                if inner is not None and inner.type == "expression_element":
                    inner = inner.named_children[0] if inner.named_children else None
                if inner is not None:
                    out.append(inner)
            return out
        init = next((c for c in node.named_children if c.type == "initializer_expression"), None)
        return list(init.named_children) if init is not None else []

    def ignored(self, root: Node) -> bool:
        cur = root.parent
        while cur is not None and cur.type not in _CS_STOP_ATTRIBUTE_SEARCH:
            if cur.type in ("attribute_list", "attribute"):
                return True
            cur = cur.parent
        return False

    def context(self, root: Node) -> _Context:
        ctx = _Context()
        cur = root
        while (parent := cur.parent) is not None:
            kind = parent.type
            if kind in (
                "parenthesized_expression",
                "cast_expression",
                "conditional_expression",
                "await_expression",
                "arrow_expression_clause",
                "argument_list",
                "initializer_expression",
                "array_creation_expression",
                "implicit_array_creation_expression",
                "collection_expression",
                "collection_element",
                "expression_element",
                "equals_value_clause",
                # `Regex Email = new(@"...")`: the target-typed `new` names nothing; the field does
                "implicit_object_creation_expression",
            ):
                pass
            elif kind == "binary_expression":
                op = _field(parent, "operator")
                if op is None or op.type != "??":
                    break
            elif kind == "argument":
                name = _field(parent, "name")
                if name is not None and ctx.keyword is None:
                    ctx.keyword = self.text(name)
            elif kind == "member_access_expression":
                # "...".Trim() / $"...".ToString(): the call's result carries the text on
                call = parent.parent
                if _field(parent, "expression") != cur or call is None:
                    break
                if call.type != "invocation_expression":
                    break
                cur = call
                continue
            elif kind == "assignment_expression":
                left = _field(parent, "left")
                target = _last_segment(self.text(left)) if left is not None else None
                if parent.parent is not None and parent.parent.type == "initializer_expression":
                    if ctx.keyword is None:
                        ctx.keyword = target
                else:
                    ctx.name = target
                    break
            elif kind == "anonymous_object_creation_expression":
                key = cur.prev_named_sibling
                if key is not None and key.type == "identifier" and ctx.keyword is None:
                    ctx.keyword = self.text(key)
            elif kind == "variable_declarator":
                name = _field(parent, "name")
                ctx.name = self.text(name) if name is not None else None
                break
            elif kind == "property_declaration":
                name = _field(parent, "name")
                ctx.name = self.text(name) if name is not None else None
                ctx.named_by = parent.id
                break
            elif kind == "invocation_expression":
                function = _field(parent, "function")
                if function is not None:
                    ctx.sink = "".join(self.text(function).split())
                break
            elif kind == "object_creation_expression":
                type_ = _field(parent, "type")
                if type_ is not None:
                    ctx.sink = "".join(self.text(type_).split())
                break
            else:
                break
            cur = parent
        return ctx

    def owner_name(self, node: Node) -> str | None:
        kind = node.type
        if kind in _CS_TYPES or kind in _CS_MEMBERS or kind == "namespace_declaration":
            name = _field(node, "name")
            if name is None and kind == "operator_declaration":
                op = _field(node, "operator")
                return f"operator{self.text(op)}" if op is not None else None
            return "".join(self.text(name).split()) if name is not None else None
        if kind == "lambda_expression":
            parent = node.parent
            if parent is not None and parent.type == "variable_declarator":
                name = _field(parent, "name")
                return self.text(name) if name is not None else None
        return None

    def prefix(self) -> list[str]:
        return self._namespace

    # StringBuilder

    def prepare(self) -> None:
        captures = QueryCursor(_builder_query()).captures(self.tree.root_node)
        resets: dict[tuple[int, str], list[int]] = {}
        for node in captures.get("reset_call", []):
            function = _field(node, "function")
            receiver = self._receiver(function) if function is not None else None
            if receiver is not None:
                resets.setdefault((self._body(node).id, receiver), []).append(node.start_byte)
        for kind, field in (("reset_declarator", "name"), ("reset_assignment", "left")):
            for node in captures.get(kind, []):
                target = _field(node, field)
                if target is not None:
                    key = (self._body(node).id, _last_segment(self.text(target)))
                    resets.setdefault(key, []).append(node.start_byte)
        groups: dict[tuple[int, str], list[tuple[Node, Node | None, str]]] = {}
        for node in captures.get("call", []):
            function = _field(node, "function")
            if function is None or function.type != "member_access_expression":
                continue
            member = _field(function, "name")
            if member is None or self.text(member) not in _CS_APPEND:
                continue
            receiver = self._receiver(function)
            if receiver is None:
                continue
            args = self.arguments(node)
            suffix = "\n" if self.text(member) == "AppendLine" else ""
            key = (self._body(node).id, receiver)
            groups.setdefault(key, []).append((node, args[0] if args else None, suffix))
        for key, calls in groups.items():
            # each Clear() or `= new ...` starts a new text on the same builder
            starts = sorted(resets.get(key, []))
            lifetimes: dict[int, list[tuple[Node, Node | None, str]]] = {}
            for call in calls:
                lifetimes.setdefault(bisect_left(starts, _position(call[0])), []).append(call)
            for lifetime in lifetimes.values():
                self._builder(key[1], lifetime)

    def _receiver(self, function: Node) -> str | None:
        """The builder a chain of Append calls is made on: `sb` in `sb.Append(..).AppendLine(..)`,
        or the variable a `new StringBuilder().Append(..)` chain is assigned to."""
        cur = _field(function, "expression")
        while cur is not None and cur.type == "invocation_expression":
            inner = _field(cur, "function")
            if inner is None or inner.type != "member_access_expression":
                return None
            cur = _field(inner, "expression")
        if cur is None:
            return None
        if cur.type in ("identifier", "member_access_expression"):
            return _last_segment(self.text(cur))
        if cur.type == "object_creation_expression":
            top = function.parent
            while top is not None and top.type in (
                "invocation_expression",
                "member_access_expression",
            ):
                top = top.parent
            if top is not None and top.type == "variable_declarator":
                name = _field(top, "name")
                return self.text(name) if name is not None else None
        return None

    def _body(self, node: Node) -> Node:
        cur = node.parent
        while cur is not None:
            if cur.type in _CS_BODIES:
                return cur
            cur = cur.parent
        return self.tree.root_node

    def _builder(self, receiver: str, calls: list[tuple[Node, Node | None, str]]) -> None:
        calls.sort(key=lambda c: _position(c[0]))
        texts: list[str] = []
        literal = False
        collected: list[int] = []
        for _, arg, suffix in calls:
            if arg is None:
                texts.append(suffix)
                continue
            built = self.build_collecting(arg, collected)
            if built is None:
                texts.append(self.placeholder(arg) + suffix)
            else:
                texts.append(built.text + suffix)
                literal = True
        if not literal:
            return
        self.consumed.update(collected)
        first = min((c[0] for c in calls), key=lambda n: n.start_byte)
        last = max((c[0] for c in calls), key=lambda n: n.end_byte)
        body = self._body(first)
        ctx = _Context(name=receiver)
        self.add(body, first, last, _Built("".join(texts), True), ctx)


# --- Python --------------------------------------------------------------------------------------

_PY_DEDENT = frozenset({"textwrap.dedent", "dedent"})
_PY_STRIP = {"strip": str.strip, "lstrip": str.lstrip, "rstrip": str.rstrip}


class _Python(_Scanner):
    pass_types = frozenset(
        {
            "binary_operator",
            "concatenated_string",
            "parenthesized_expression",
            "list",
            "tuple",
            "argument_list",
            "call",
            "attribute",
        }
    )
    buildable = frozenset(
        {"binary_operator", "concatenated_string", "parenthesized_expression", "call"}
    )
    plus_types = frozenset({"binary_operator"})

    def literal(self, node: Node) -> _Built | None:
        children = node.children
        start_node = children[0] if children and children[0].type == "string_start" else None
        end_node = children[-1] if children and children[-1].type == "string_end" else None
        quote = self.text(start_node) if start_node is not None else '"'
        prefix = quote.rstrip("'\"").lower()
        if "b" in prefix:
            return None  # bytes are not text
        # The grammar emits escape_sequence only outside raw strings and escape_interpolation
        # ("{{") only inside f-strings, so the prefix needs no further reading.
        specials: list[Node] = []
        for child in children:
            if child.type == "interpolation":
                specials.append(child)
            elif child.type == "string_content":
                specials.extend(
                    inner
                    for inner in child.children
                    if inner.type in ("escape_sequence", "escape_interpolation")
                )
        start = start_node.end_byte if start_node is not None else node.start_byte
        end = end_node.start_byte if end_node is not None else node.end_byte
        text, holes = self.content(start, end, specials, lambda n: _field(n, "expression"))
        return _Built(text, holes > 0)

    def build(self, node: Node) -> _Built | None:
        if node.type == "concatenated_string":
            return self.join_parts([c for c in node.named_children if c.type != "comment"], "")
        return super().build(node)

    def call_args(self, call: Node) -> list[Node] | None:
        args = _field(call, "arguments")
        if args is None or args.type != "argument_list":
            return None
        return [a for a in args.named_children if a.type != "comment"]

    def build_other(self, node: Node) -> _Built | None:
        if node.type != "call":
            return None
        function = _field(node, "function")
        args = self.call_args(node)
        if function is None or args is None:
            return None
        if function.type == "attribute":
            attr = _field(function, "attribute")
            obj = _field(function, "object")
            method = self.text(attr) if attr is not None else ""
            if obj is not None and method == "join" and len(args) == 1:
                if args[0].type in ("list", "tuple") and self.build(obj) is not None:
                    return self.built_join(obj, list(args[0].named_children))
                return None
            if obj is not None and method in _PY_STRIP and not args:
                built = self.build(obj)
                if built is not None:
                    return _Built(_PY_STRIP[method](built.text), built.assembled)
                return None
        if _squash(self.text(function)) in _PY_DEDENT and len(args) == 1:
            built = self.build(args[0])
            if built is not None:
                return _Built(textwrap.dedent(built.text), built.assembled)
        return None

    def ignored(self, root: Node) -> bool:
        parent = root.parent
        if parent is None:
            return False
        if parent.type in ("module", "block"):
            return True  # a docstring or a bare string statement
        if parent.type == "expression_statement" and parent.named_child_count == 1:
            return True
        return parent.type == "pair" and _field(parent, "key") == root

    def context(self, root: Node) -> _Context:
        ctx = _Context()
        cur = root
        while (parent := cur.parent) is not None:
            kind = parent.type
            if kind in (
                "parenthesized_expression",
                "conditional_expression",
                "await",
                "list",
                "tuple",
                "set",
                "dictionary",
                "boolean_operator",
                "argument_list",
            ):
                pass
            elif kind == "binary_operator":
                op = _field(parent, "operator")
                if op is None or op.type != "%" or _field(parent, "left") != cur:
                    break
            elif kind == "attribute":
                # "...".format(...) / "...".strip(): the call's result carries the text on
                call = parent.parent
                if _field(parent, "object") != cur or call is None or call.type != "call":
                    break
                cur = call
                continue
            elif kind == "pair":
                key = _field(parent, "key")
                if _field(parent, "value") != cur or key is None:
                    break
                if ctx.keyword is None:
                    ctx.keyword = self.key_text(key)
            elif kind == "keyword_argument":
                name = _field(parent, "name")
                if ctx.keyword is None and name is not None:
                    ctx.keyword = self.text(name)
            elif kind == "call":
                function = _field(parent, "function")
                if function is not None:
                    ctx.sink = "".join(self.text(function).split())
                break
            elif kind in ("assignment", "augmented_assignment"):
                left = _field(parent, "left")
                if _field(parent, "right") == cur and left is not None:
                    if left.type in ("identifier", "attribute"):
                        ctx.name = _last_segment(self.text(left))
                break
            elif kind in ("default_parameter", "typed_default_parameter"):
                name = _field(parent, "name")
                ctx.name = self.text(name) if name is not None else None
                break
            else:
                break
            cur = parent
        return ctx

    def owner_name(self, node: Node) -> str | None:
        if node.type in ("class_definition", "function_definition"):
            name = _field(node, "name")
            return self.text(name) if name is not None else None
        return None


# --- TypeScript / JavaScript ---------------------------------------------------------------------

_TS_TRIM = {"trim": str.strip, "trimStart": str.lstrip, "trimEnd": str.rstrip}
_TS_FUNCTIONS = frozenset({"arrow_function", "function_expression", "function"})


class _Script(_Scanner):
    pass_types = frozenset(
        {
            "binary_expression",
            "parenthesized_expression",
            "array",
            "arguments",
            "call_expression",
            "member_expression",
        }
    )
    buildable = frozenset({"binary_expression", "parenthesized_expression", "call_expression"})
    plus_types = frozenset({"binary_expression"})

    def literal(self, node: Node) -> _Built | None:
        children = node.children
        if len(children) < 2:
            return _Built("", False)
        start = children[0].end_byte
        close = children[-1]
        end = close.start_byte if close.type in ('"', "'", "`") else node.end_byte
        specials = [c for c in children if c.type in ("escape_sequence", "template_substitution")]
        text, holes = self.content(
            start,
            end,
            specials,
            lambda n: n.named_children[0] if n.named_children else None,
        )
        return _Built(text, holes > 0)

    def build_other(self, node: Node) -> _Built | None:
        if node.type != "call_expression":
            return None
        function = _field(node, "function")
        args_node = _field(node, "arguments")
        if function is None or function.type != "member_expression" or args_node is None:
            return None
        if args_node.type != "arguments":
            return None  # a tagged template
        prop = _field(function, "property")
        obj = _field(function, "object")
        method = self.text(prop) if prop is not None else ""
        args = [a for a in args_node.named_children if a.type != "comment"]
        if obj is None:
            return None
        if method == "join" and obj.type == "array" and len(args) <= 1:
            return self.built_join(args[0] if args else None, list(obj.named_children))
        if method in _TS_TRIM and not args:
            built = self.build(obj)
            if built is not None:
                return _Built(_TS_TRIM[method](built.text), built.assembled)
        return None

    def ignored(self, root: Node) -> bool:
        parent = root.parent
        if parent is None:
            return False
        if parent.type in (
            "import_statement",
            "export_statement",
            "jsx_attribute",
            "literal_type",
            "expression_statement",
            "import_require_clause",
            "module",
            "internal_module",
            "ambient_declaration",
        ):
            return True
        return parent.type == "pair" and _field(parent, "key") == root

    def context(self, root: Node) -> _Context:
        ctx = _Context()
        cur = root
        while (parent := cur.parent) is not None:
            kind = parent.type
            if kind in (
                "parenthesized_expression",
                "ternary_expression",
                "await_expression",
                "as_expression",
                "satisfies_expression",
                "non_null_expression",
                "array",
                "object",
                "arguments",
            ):
                pass
            elif kind == "binary_expression":
                op = _field(parent, "operator")
                if op is None or op.type not in ("??", "||"):
                    break
            elif kind == "member_expression":
                call = parent.parent
                if _field(parent, "object") != cur or call is None:
                    break
                if call.type != "call_expression":
                    break
                cur = call
                continue
            elif kind == "pair":
                key = _field(parent, "key")
                if _field(parent, "value") != cur or key is None:
                    break
                if ctx.keyword is None:
                    ctx.keyword = self.key_text(key)
            elif kind in ("call_expression", "new_expression"):
                callee = _field(parent, "function") or _field(parent, "constructor")
                if callee is not None:
                    ctx.sink = "".join(self.text(callee).split())
                break
            elif kind == "variable_declarator":
                name = _field(parent, "name")
                if name is not None and name.type == "identifier":
                    ctx.name = self.text(name)
                break
            elif kind == "public_field_definition":
                name = _field(parent, "name")
                ctx.name = self.text(name).lstrip("#") if name is not None else None
                break
            elif kind in ("assignment_expression", "augmented_assignment_expression"):
                left = _field(parent, "left")
                if _field(parent, "right") == cur and left is not None:
                    ctx.name = _last_segment(self.text(left))
                break
            else:
                break
            cur = parent
        return ctx

    def owner_name(self, node: Node) -> str | None:
        kind = node.type
        if kind in (
            "class_declaration",
            "abstract_class_declaration",
            "class",
            "function_declaration",
            "generator_function_declaration",
            "method_definition",
        ):
            name = _field(node, "name")
            if name is not None:
                return self.text(name).lstrip("#")
        if kind in _TS_FUNCTIONS or kind == "class":
            parent = node.parent
            if parent is None:
                return None
            if parent.type in ("variable_declarator", "public_field_definition"):
                name = _field(parent, "name")
                return self.text(name).lstrip("#") if name is not None else None
            if parent.type == "pair":
                key = _field(parent, "key")
                return self.key_text(key) if key is not None else None
            if parent.type == "assignment_expression":
                left = _field(parent, "left")
                return _last_segment(self.text(left)) if left is not None else None
        return None
