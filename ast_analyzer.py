"""
ast_analyzer.py — Static Analysis Engine for Python Code

Uses Python's built-in `ast` module to parse source code and extract:
  • Syntax errors with line numbers
  • Function definitions (name, line, arguments)
  • Unused variables
  • Missing return statements in non-void functions
  • Bare except clauses
  • Mutable default arguments

Returns a structured JSON-serialisable dictionary.
Only standard-library imports (ast, json, textwrap) are used.
"""

from __future__ import annotations

import ast
import json
import textwrap
from typing import Any


# ── helpers ──────────────────────────────────────────────────────────

def _arg_names(arguments: ast.arguments) -> list[str]:
    """Return a flat list of argument names from an ast.arguments node."""
    names: list[str] = []
    for arg in arguments.posonlyargs + arguments.args + arguments.kwonlyargs:
        names.append(arg.arg)
    if arguments.vararg:
        names.append(f"*{arguments.vararg.arg}")
    if arguments.kwarg:
        names.append(f"**{arguments.kwarg.arg}")
    return names


def _is_mutable_default(node: ast.expr) -> bool:
    """Check whether *node* is a mutable literal (list, dict, set)."""
    return isinstance(node, (ast.List, ast.Dict, ast.Set))


# ── collectors ───────────────────────────────────────────────────────

class _NameCollector(ast.NodeVisitor):
    """Walk an AST subtree and collect all Name loads/stores."""

    def __init__(self) -> None:
        self.stored: dict[str, int] = {}   # name → first-store line
        self.loaded: set[str] = set()

    def visit_Name(self, node: ast.Name) -> None:  # noqa: N802
        """Record stored and loaded names."""
        if isinstance(node.ctx, ast.Store):
            if node.id not in self.stored:
                self.stored[node.id] = node.lineno
        elif isinstance(node.ctx, (ast.Load, ast.Del)):
            self.loaded.add(node.id)
        self.generic_visit(node)


class _ReturnChecker(ast.NodeVisitor):
    """Detect functions that appear non-void but lack an explicit return."""

    def __init__(self) -> None:
        self.issues: list[dict[str, Any]] = []

    # -----------------------------------------------------------------
    def _body_has_return(self, body: list[ast.stmt]) -> bool:
        """True if *body* contains at least one ``return <value>`` at any depth."""
        for node in ast.walk(ast.Module(body=body, type_ignores=[])):
            if isinstance(node, ast.Return) and node.value is not None:
                return True
        return False

    def _seems_void(self, body: list[ast.stmt]) -> bool:
        """
        Heuristic: a function is "void" when every path ends with
        ``return`` (no value), ``return None``, or simply falls off.
        We consider it *non-void* if there is at least one ``return <expr>``
        somewhere in the body.
        """
        return not self._body_has_return(body)

    def _all_paths_return(self, body: list[ast.stmt]) -> bool:
        """Check whether *all* code paths in *body* end with a return."""
        if not body:
            return False
        last = body[-1]
        if isinstance(last, ast.Return) and last.value is not None:
            return True
        if isinstance(last, ast.If):
            return (
                self._all_paths_return(last.body)
                and bool(last.orelse)
                and self._all_paths_return(last.orelse)
            )
        if isinstance(last, (ast.For, ast.While)) and last.orelse:
            return self._all_paths_return(last.orelse)
        if isinstance(last, ast.Try):
            main_returns = self._all_paths_return(last.body)
            handler_returns = all(
                self._all_paths_return(h.body) for h in last.handlers
            )
            else_returns = self._all_paths_return(last.orelse) if last.orelse else main_returns
            # FIX 1: finalbody can be None — use empty list fallback
            finally_returns = self._all_paths_return(last.finalbody or [])
            return finally_returns or (main_returns and handler_returns and else_returns)
        return False

    # -----------------------------------------------------------------
    def visit_FunctionDef(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:  # noqa: N802
        """Check a function definition for missing return statements."""
        if not self._seems_void(node.body) and not self._all_paths_return(node.body):
            self.issues.append({
                "function": node.name,
                "line": node.lineno,
                "message": (
                    f"Function '{node.name}' has at least one code path "
                    "that does not return a value."
                ),
            })
        self.generic_visit(node)

    visit_AsyncFunctionDef = visit_FunctionDef  # reuse logic


class _BareExceptCollector(ast.NodeVisitor):
    """Find bare ``except:`` clauses."""

    def __init__(self) -> None:
        self.issues: list[dict[str, Any]] = []

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:  # noqa: N802
        """Flag bare except handlers that catch everything."""
        if node.type is None:
            self.issues.append({
                "line": node.lineno,
                "message": (
                    "Bare 'except:' clause catches all exceptions including "
                    "SystemExit and KeyboardInterrupt. Use 'except Exception:' instead."
                ),
            })
        self.generic_visit(node)


class _MutableDefaultCollector(ast.NodeVisitor):
    """Detect mutable default argument values (list, dict, set literals)."""

    def __init__(self) -> None:
        self.issues: list[dict[str, Any]] = []

    def _check_defaults(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        """Inspect default argument values for mutable literals."""
        for default in node.args.defaults + node.args.kw_defaults:
            if default is not None and _is_mutable_default(default):
                self.issues.append({
                    "function": node.name,
                    "line": default.lineno,
                    "message": (
                        f"Mutable default argument in '{node.name}'. "
                        "Use None and assign inside the function body instead."
                    ),
                })

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:  # noqa: N802
        """Visit a function definition node."""
        self._check_defaults(node)
        self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:  # noqa: N802
        """Visit an async function definition node."""
        self._check_defaults(node)
        self.generic_visit(node)


# ── main analyser ────────────────────────────────────────────────────

def analyse_code(source: str) -> dict[str, Any]:
    """
    Parse *source* (a Python code string) and return a structured
    findings dictionary.

    Keys returned
    -------------
    syntax_errors : list[dict]
        Each entry has ``line``, ``offset``, and ``message``.
    functions : list[dict]
        Each entry has ``name``, ``line``, and ``arguments``.
    unused_variables : list[dict]
        Each entry has ``name`` and ``line``.
    missing_returns : list[dict]
        Each entry has ``function``, ``line``, and ``message``.
    bare_excepts : list[dict]
        Each entry has ``line`` and ``message``.
    mutable_defaults : list[dict]
        Each entry has ``function``, ``line``, and ``message``.
    summary : dict
        Counts of each finding category.
    """
    findings: dict[str, Any] = {
        "syntax_errors": [],
        "functions": [],
        "unused_variables": [],
        "missing_returns": [],
        "bare_excepts": [],
        "mutable_defaults": [],
        "summary": {},
    }

    # 1. Attempt to parse — capture syntax errors ────────────────────
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        findings["syntax_errors"].append({
            "line": exc.lineno,
            "offset": exc.offset,
            "message": str(exc.msg),
        })
        findings["summary"] = _summarise(findings)
        return findings

    # 2. Function definitions ────────────────────────────────────────
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            findings["functions"].append({
                "name": node.name,
                "line": node.lineno,
                "arguments": _arg_names(node.args),
            })

    # 3. Unused variables ────────────────────────────────────────────
    collector = _NameCollector()
    collector.visit(tree)

    # FIX 2: Collect all function argument names so they are not
    #         flagged as unused variables.
    arg_names = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            arg_names.update(a.arg for a in node.args.args)
            arg_names.update(a.arg for a in node.args.posonlyargs)
            arg_names.update(a.arg for a in node.args.kwonlyargs)
            if node.args.vararg:
                arg_names.add(node.args.vararg.arg)
            if node.args.kwarg:
                arg_names.add(node.args.kwarg.arg)

    # Exclude names starting with '_' (conventional "unused" marker)
    # and function arguments
    for name, line in collector.stored.items():
        if (name not in collector.loaded
                and not name.startswith("_")
                and name not in arg_names):
            findings["unused_variables"].append({"name": name, "line": line})

    # 4. Missing return statements ───────────────────────────────────
    rc = _ReturnChecker()
    rc.visit(tree)
    findings["missing_returns"] = rc.issues

    # 5. Bare except clauses ─────────────────────────────────────────
    be = _BareExceptCollector()
    be.visit(tree)
    findings["bare_excepts"] = be.issues

    # 6. Mutable default arguments ───────────────────────────────────
    md = _MutableDefaultCollector()
    md.visit(tree)
    findings["mutable_defaults"] = md.issues

    # 7. Summary ─────────────────────────────────────────────────────
    findings["summary"] = _summarise(findings)
    return findings


def _summarise(findings: dict[str, Any]) -> dict[str, int]:
    """Return counts for each finding category."""
    return {
        "syntax_errors": len(findings["syntax_errors"]),
        "functions_found": len(findings["functions"]),
        "unused_variables": len(findings["unused_variables"]),
        "missing_returns": len(findings["missing_returns"]),
        "bare_excepts": len(findings["bare_excepts"]),
        "mutable_defaults": len(findings["mutable_defaults"]),
        "total_issues": (
            len(findings["syntax_errors"])
            + len(findings["unused_variables"])
            + len(findings["missing_returns"])
            + len(findings["bare_excepts"])
            + len(findings["mutable_defaults"])
        ),
    }


# ── CLI test block ───────────────────────────────────────────────────

if __name__ == "__main__":
    sample_buggy_code = textwrap.dedent("""\
        import os
        import sys

        def add_numbers(a, b, result=[]):
            result.append(a + b)
            if len(result) > 5:
                return result

        def fetch_data(url):
            try:
                data = open(url).read()
            except:
                data = None
            unused_var = 42
            return data

        def greet(name):
            message = f"Hello, {name}"

        class MyClass:
            def method(self, items={}):
                for k, v in items.items():
                    print(k, v)
    """)

    results = analyse_code(sample_buggy_code)
    print(json.dumps(results, indent=2))
