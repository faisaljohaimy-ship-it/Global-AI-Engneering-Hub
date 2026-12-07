"""Collect context references from a restricted Jinja2 syntax tree."""

from importlib.metadata import version
import json
import sys

# Load the literal string codecs before installing the audit guard.
import encodings.unicode_escape
import unicodedata


WHEELS = (
    "/packages/jinja2-3.1.6-py3-none-any.whl",
    "/packages/markupsafe-3.0.4-cp313-cp313-manylinux2014_x86_64.manylinux_2_17_x86_64.manylinux_2_28_x86_64.whl",
)
sys.path[:0] = WHEELS

from jinja2 import Environment, TemplateSyntaxError, nodes
from jinja2.lexer import TOKEN_FLOAT
from jinja2.parser import Parser
from markupsafe import _escape_inner


class Refused(ValueError):
    def __init__(self, message, line=None):
        super().__init__(message)
        self.line = line


def distinct_keys(pairs):
    result = dict(pairs)
    if len(pairs) != len(result):
        raise Refused("duplicate fixture key")
    return result


def identifier(value):
    return isinstance(value, str) and 1 <= len(value) <= 64 and value.isidentifier()


def fixture():
    try:
        values = json.load(sys.stdin, object_pairs_hook=distinct_keys)
    except (json.JSONDecodeError, UnicodeError, RecursionError) as error:
        raise Refused("fixture must be a UTF-8 JSON object") from error
    if not isinstance(values, dict) or set(values) != {"template", "expected_variables"}:
        raise Refused("fixture must contain template and expected_variables")
    text, expected = values["template"], values["expected_variables"]
    if not isinstance(text, str) or not 1 <= len(text.encode("utf-8")) <= 4096 or "\0" in text:
        raise Refused("template must contain 1 to 4096 UTF-8 bytes without NUL")
    if not isinstance(expected, list) or len(expected) > 64 or not all(identifier(name) for name in expected):
        raise Refused("expected_variables must contain at most 64 template identifiers")
    if len(expected) != len(set(expected)):
        raise Refused("expected_variables contains a duplicate identifier")
    return text, set(expected)


def audit_template_stage(event, _args):
    if event in {"compile", "exec", "open", "os.system", "os.exec", "subprocess.Popen"} or event.startswith("socket."):
        raise RuntimeError("forbidden operation in the template parser stage")


def collect(node, local, names):
    match node:
        case nodes.Name(name=name, ctx="load") if identifier(name):
            if name not in local:
                names.add(name)
        case nodes.Const() | nodes.TemplateData():
            pass
        case nodes.Template(body=body) | nodes.Output(nodes=body):
            collect_all(body, local, names)
        case nodes.Getattr(node=value, ctx="load") | nodes.Not(node=value):
            collect(value, local, names)
        case (nodes.Getitem(node=left, arg=right, ctx="load")
              | nodes.And(left=left, right=right) | nodes.Or(left=left, right=right)):
            collect_all((left, right), local, names)
        case nodes.Compare(expr=expression, ops=operands):
            collect(expression, local, names)
            collect_all((operand.expr for operand in operands), local, names)
        case nodes.If(test=test, body=body, elif_=branches, else_=otherwise):
            collect(test, local, names)
            for block in (body, branches, otherwise):
                collect_all(block, local, names)
        case nodes.For(target=nodes.Name(name=target, ctx="store"), iter=iterable,
                       body=body, else_=otherwise, test=None, recursive=False) if identifier(target) and target != "loop":
            collect(iterable, local, names)
            collect_all(body, local | {target, "loop"}, names)
            collect_all(otherwise, local, names)
        case _:
            raise Refused(f"unsupported Jinja2 syntax ({type(node).__name__})", node.lineno)


def collect_all(items, local, names):
    for node in items:
        collect(node, local, names)


def main():
    try:
        text, expected = fixture()
        if (version("Jinja2"), version("MarkupSafe"), _escape_inner.__module__) != (
            "3.1.6", "3.0.4", "markupsafe._native",
        ):
            raise RuntimeError("unexpected Jinja2 or MarkupSafe runtime")
        environment = Environment(loader=None, extensions=())
        environment.globals.clear()
        sys.addaudithook(audit_template_stage)
        # Upstream decodes float tokens with ast.literal_eval. Refuse them before
        # the wrapped Jinja lexer reaches that path.
        for line, token, _value in environment.lexer.tokeniter(text, None, None):
            if token == TOKEN_FLOAT:
                raise Refused("floating-point literals are outside the AST-only profile", line)
        # Environment.parse rewrites syntax tracebacks through code generation. The
        # pinned Parser surfaces the original diagnostic without that path.
        tree = Parser(environment, text).parse()
        actual = set()
        collect(tree, frozenset(), actual)
    except TemplateSyntaxError as error:
        report = {"status": "refused", "reason": "invalid Jinja2 syntax", "line": error.lineno}
    except Refused as error:
        report = {"status": "refused", "reason": str(error)}
        if error.line is not None:
            report["line"] = error.line
    except UnicodeError:
        report = {"status": "refused", "reason": "template must be valid UTF-8"}
    except RecursionError:
        report = {"status": "refused", "reason": "template nesting exceeded the parsing bound"}
    else:
        matched = expected == actual
        print(json.dumps({
            "status": "matched" if matched else "mismatch", "analysis": "jinja2-ast-only", "version": "3.1.6",
            "undeclared": sorted(actual), "missing": sorted(expected - actual), "unexpected": sorted(actual - expected),
        }, ensure_ascii=False, sort_keys=True))
        return 0 if matched else 1
    print(json.dumps(report, sort_keys=True))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
