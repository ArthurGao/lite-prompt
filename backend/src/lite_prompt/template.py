"""What a Jinja2 template asks of its caller (design §10). Pure: no git, no I/O.

The template is parsed with a bare `Environment().parse()` and walked by our own visitor. Jinja's
`meta.find_undeclared_variables` is not used: it runs the code generator, which fails on any
filter the bare environment does not know (lite-rag's `material`, `attribute`). `parse()` does
not resolve filters, tests or globals.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from jinja2 import Environment, TemplateError, nodes

from lite_prompt.contracts import CategoryDiff, ParseError, VariableDiff, Variables

TEMPLATE_SUFFIXES = (".j2", ".jinja", ".jinja2")

_ENV = Environment()
_BUILTIN_GLOBALS = frozenset(_ENV.globals)
"""range, dict, lipsum, cycler, joiner, namespace: always there, never asked of the caller."""


def is_template(path: str, text: str) -> bool:
    """A template by extension, or any file that contains Jinja delimiters."""
    return path.lower().endswith(TEMPLATE_SUFFIXES) or "{{" in text or "{%" in text


def analyze(text: str) -> Variables:
    """Variables, attributes, references and filters of a template; a parse error instead of
    them when it does not parse."""
    try:
        tree = _ENV.parse(text)
        walker = _Walker()
        walker.statements(tree.body, _Scope(None))
    except TemplateError as error:
        message = error.message or type(error).__name__
        return _failed(ParseError(line=getattr(error, "lineno", None), message=message))
    except RecursionError:
        return _failed(ParseError(line=None, message="template is nested too deeply to analyse"))
    return Variables(
        variables=sorted(walker.variables),
        attributes=sorted(walker.attributes),
        references=sorted(walker.references),
        dynamic_references=walker.dynamic_references,
        filters=sorted(walker.filters),
        parse_error=None,
    )


_NAME = r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*"
# one grammar for placeholders in code, shared with the static score (code/score.py)
SINGLE_BRACE = re.compile(rf"(?<![{{$])\{{({_NAME}|\d+)(?:[:!,][^{{}}]*)?\}}(?!\}})")
TEMPLATE_LITERAL = re.compile(rf"\$\{{\s*({_NAME})\s*\}}")


def placeholders(text: str) -> list[str]:
    """Single-brace placeholders in a prompt found in code, in order, each once: `{x}`, `{a.b}`,
    `{0}`, `{x:N2}` / `{x!r}` (format spec dropped), and a template literal's `${x}`. `{{ x }}`
    is Jinja's and left to `analyze`; `{"key": …}` (a JSON example) is no placeholder."""
    found = sorted(
        [(m.start(), m[1]) for m in SINGLE_BRACE.finditer(text)]
        + [(m.start(), m[1]) for m in TEMPLATE_LITERAL.finditer(text)]
    )
    return list(dict.fromkeys(name for _, name in found))


def analyze_code(text: str) -> Variables | None:
    """What a prompt found in code asks of its caller (design §18.4): its placeholders, plus
    Jinja's variables when it has Jinja delimiters; None when it has neither."""
    names = placeholders(text)
    jinja = "{{" in text or "{%" in text
    if not names and not jinja:
        return None
    base = analyze(text) if jinja else _failed(None)
    if base.parse_error is not None:
        return base
    return base.model_copy(
        update={
            "variables": sorted(set(base.variables) | {n.split(".", 1)[0] for n in names}),
            "attributes": sorted(set(base.attributes) | {n for n in names if "." in n}),
        }
    )


def compare(left: Variables | None, right: Variables | None) -> VariableDiff | None:
    """Added / removed / unchanged per category; None when neither side is a template. A side
    that is not a template, or did not parse, contributes empty lists (its error is reported)."""
    if left is None and right is None:
        return None
    empty = _failed(None)
    lhs, rhs = left or empty, right or empty
    return VariableDiff(
        variables=_category(lhs.variables, rhs.variables),
        attributes=_category(lhs.attributes, rhs.attributes),
        references=_category(lhs.references, rhs.references),
        filters=_category(lhs.filters, rhs.filters),
        left_error=lhs.parse_error,
        right_error=rhs.parse_error,
    )


def _failed(error: ParseError | None) -> Variables:
    return Variables(
        variables=[],
        attributes=[],
        references=[],
        dynamic_references=0,
        filters=[],
        parse_error=error,
    )


def _category(left: Iterable[str], right: Iterable[str]) -> CategoryDiff:
    a, b = set(left), set(right)
    return CategoryDiff(added=sorted(b - a), removed=sorted(a - b), unchanged=sorted(a & b))


@dataclass
class _Scope:
    """Names bound in one scope. A bound name maps to the attribute path of its values when it is
    a loop variable over a chain (`hit` in `for hit in hits` → `hits[]`), else to None."""

    parent: "_Scope | None"
    names: dict[str, str | None] = field(default_factory=dict)

    def lookup(self, name: str) -> tuple[bool, str | None]:
        scope: _Scope | None = self
        while scope is not None:
            if name in scope.names:
                return True, scope.names[name]
            scope = scope.parent
        return False, None

    def child(self) -> "_Scope":
        return _Scope(self)


class _Walker:
    def __init__(self) -> None:
        self.variables: set[str] = set()
        self.attributes: set[str] = set()
        self.references: set[str] = set()
        self.filters: set[str] = set()
        self.dynamic_references = 0

    # --- statements

    def statements(self, body: Iterable[nodes.Node], scope: _Scope) -> None:
        for node in body:
            self.statement(node, scope)

    def statement(self, node: nodes.Node, scope: _Scope) -> None:
        if isinstance(node, nodes.For):
            self.expr(node.iter, scope)
            inner = scope.child()
            path = self._path(node.iter, scope)
            item = None if path is None else path + "[]"
            for name in _target_names(node.target):
                inner.names[name] = item if isinstance(node.target, nodes.Name) else None
            inner.names["loop"] = None
            if node.test is not None:
                self.expr(node.test, inner)
            self.statements(node.body, inner)
            self.statements(node.else_, scope)
        elif isinstance(node, nodes.If):
            self.expr(node.test, scope)
            self.statements(node.body, scope)
            for elif_ in node.elif_:
                self.statement(elif_, scope)
            self.statements(node.else_, scope)
        elif isinstance(node, nodes.Assign):
            self.expr(node.node, scope)
            self._bind(node.target, scope)
        elif isinstance(node, nodes.AssignBlock):
            if node.filter is not None:
                self.expr(node.filter, scope)
            self.statements(node.body, scope.child())
            self._bind(node.target, scope)
        elif isinstance(node, nodes.With):
            for value in node.values:
                self.expr(value, scope)
            inner = scope.child()
            for target in node.targets:
                self._bind(target, inner)
            self.statements(node.body, inner)
        elif isinstance(node, nodes.Macro):
            scope.names[node.name] = None
            self._callable(node.args, node.defaults, node.body, scope)
        elif isinstance(node, nodes.CallBlock):
            self.expr(node.call, scope)
            self._callable(node.args, node.defaults, node.body, scope)
        elif isinstance(node, nodes.FilterBlock):
            self.expr(node.filter, scope)
            self.statements(node.body, scope.child())
        elif isinstance(node, nodes.Include | nodes.Extends):
            self._reference(node.template, scope)
        elif isinstance(node, nodes.Import):
            self._reference(node.template, scope)
            scope.names[node.target] = None
        elif isinstance(node, nodes.FromImport):
            self._reference(node.template, scope)
            for entry in node.names:
                scope.names[entry[1] if isinstance(entry, tuple) else entry] = None
        elif isinstance(node, nodes.Block | nodes.Scope | nodes.ScopedEvalContextModifier):
            self.statements(node.body, scope.child())
        elif isinstance(node, nodes.Output):
            for output in node.nodes:
                if not isinstance(output, nodes.TemplateData):
                    self.expr(output, scope)
        else:
            # Any other statement (ExprStmt, EvalContextModifier, ...): visit what it holds.
            for child in node.iter_child_nodes():
                if isinstance(child, nodes.Expr):
                    self.expr(child, scope)
                else:
                    self.statement(child, scope)

    def _callable(
        self,
        args: list[nodes.Name],
        defaults: list[nodes.Expr],
        body: list[nodes.Node],
        scope: _Scope,
    ) -> None:
        for default in defaults:
            self.expr(default, scope)
        inner = scope.child()
        for arg in args:
            inner.names[arg.name] = None
        for name in ("caller", "varargs", "kwargs"):
            inner.names[name] = None
        self.statements(body, inner)

    def _bind(self, target: nodes.Expr, scope: _Scope) -> None:
        if isinstance(target, nodes.NSRef):
            self._load(target.name, scope)
            return
        for name in _target_names(target):
            scope.names[name] = None

    def _reference(self, template: nodes.Expr, scope: _Scope) -> None:
        items = template.items if isinstance(template, nodes.List | nodes.Tuple) else [template]
        for item in items:
            if isinstance(item, nodes.Const) and isinstance(item.value, str):
                self.references.add(item.value)
            else:
                self.dynamic_references += 1
                self.expr(item, scope)

    # --- expressions

    def expr(self, node: nodes.Node, scope: _Scope) -> None:
        if isinstance(node, nodes.Name):
            self._load(node.name, scope)
        elif isinstance(node, nodes.Getattr | nodes.Getitem):
            path = self._path(node, scope)
            if path is not None and "." in path:
                self.attributes.add(path)
            self._chain_children(node, scope)
        elif isinstance(node, nodes.Filter):
            self.filters.add(node.name)
            for child in node.iter_child_nodes():
                self.expr(child, scope)
        else:
            for child in node.iter_child_nodes():
                self.expr(child, scope)

    def _load(self, name: str, scope: _Scope) -> None:
        bound, _ = scope.lookup(name)
        if not bound and name not in _BUILTIN_GLOBALS:
            self.variables.add(name)

    def _chain_children(self, node: nodes.Getattr | nodes.Getitem, scope: _Scope) -> None:
        """Visit a chain's root and its non-constant subscripts, not its inner links (so only
        the longest chain is reported as an attribute)."""
        base: nodes.Node = node
        while isinstance(base, nodes.Getattr | nodes.Getitem):
            if isinstance(base, nodes.Getitem) and not isinstance(base.arg, nodes.Const):
                self.expr(base.arg, scope)
            base = base.node
        self.expr(base, scope)

    def _path(self, node: nodes.Node, scope: _Scope) -> str | None:
        """The attribute path of a chain of names, attributes and subscripts, or None."""
        if isinstance(node, nodes.Name):
            bound, path = scope.lookup(node.name)
            if bound:
                return path
            return None if node.name in _BUILTIN_GLOBALS else node.name
        if isinstance(node, nodes.Getattr):
            base = self._path(node.node, scope)
            return None if base is None else f"{base}.{node.attr}"
        if isinstance(node, nodes.Getitem):
            base = self._path(node.node, scope)
            if base is None:
                return None
            if isinstance(node.arg, nodes.Const) and isinstance(node.arg.value, str):
                return f"{base}.{node.arg.value}"
            if isinstance(node.arg, nodes.Slice):
                return base
            return f"{base}[]"
        return None


def _target_names(target: nodes.Node) -> list[str]:
    if isinstance(target, nodes.Name):
        return [target.name]
    if isinstance(target, nodes.Tuple | nodes.List):
        return [name for item in target.items for name in _target_names(item)]
    return []
