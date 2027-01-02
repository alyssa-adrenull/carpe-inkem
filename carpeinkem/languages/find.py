"""Finds every sentence the site can show, to see which ones a language doesn't have yet:

    python -m carpeinkem.languages.find es
"""
from __future__ import annotations

import ast
import re
import sys
from itertools import product
from pathlib import Path

from jinja2 import Environment, nodes

from .. import templates
from . import FILES, PLACE, in_scripts, say, sentences, speaking
from .pages import CLOSE, CUT, LETTERS, NAMED, OPEN, FILLED, is_date, key_of, name_of, scan, script_key, script_texts, text_items, wordy, wordy_in_script

CODE = FILES.parent
WEB = CODE / "web"
A_SCRIPT = re.compile(r"\b(?:const|let|var|function) \w")
MOST = 400  # ways to read one stretch of a page, with every choice in it made each way
# Tags that end a sentence. A stretch of a page is what's between two of them.
EDGE = re.compile(r"</?(?:p|div|li|ul|ol|h\d|td|th|tr|table|section|main|form|label|button|option|select|summary|details|fieldset|legend|dialog|input|script|style|br|hr|img|nav|header|footer|figure|dt|dd|dl|article|aside)\b[^<>]*>")


def place(name: str) -> str:
    return f"{OPEN}{name}{NAMED}{CLOSE}"


def ways(node) -> list[str]:
    """Each thing that a filled in part can put in the page."""
    if isinstance(node, nodes.TemplateData):
        return [node.data]
    if isinstance(node, nodes.Const) and isinstance(node.value, str):
        return [node.value.replace("'", "&#39;")]
    if isinstance(node, nodes.CondExpr):
        return ways(node.expr1) + (ways(node.expr2) if node.expr2 else [""])
    if isinstance(node, nodes.Or):
        return ways(node.left) + ways(node.right)
    if isinstance(node, nodes.Concat):
        return ["".join(w) for w in product(*map(ways, node.nodes))]
    if isinstance(node, nodes.Filter) and node.name == "safe" or isinstance(node, nodes.Call) and name_of(node) == "Markup":
        return [CUT]
    return [place(name_of(node))]


class Template:
    """Every stretch of one template, each way that it can come out."""

    def __init__(self, source: str, env: Environment):
        self.stretches, self.own = set(), set()
        tree = env.parse(source)
        self.macros = {m.name for m in tree.find_all(nodes.Macro)}
        for other in tree.find_all((nodes.Import, nodes.FromImport)):
            self.macros |= {other.target} if isinstance(other, nodes.Import) else {n if isinstance(n, str) else n[1] for n in other.names}
        self.end(self.body(tree.body, {""}))
        for node in tree.find_all(nodes.For):  # words in a list that a page goes through
            for some in node.iter.find_all((nodes.List, nodes.Tuple)):
                for one in some.items:
                    self.keep(one)
        for node in tree.find_all((nodes.Call, nodes.Assign, nodes.Filter, nodes.Getitem)):
            if isinstance(node, (nodes.Assign, nodes.Getitem)):
                self.keep(node.node)
            elif isinstance(node, nodes.Call) and not is_date(node) and name_of(node) != "url_for":
                for a in [*node.args, *(k.value for k in node.kwargs)]:
                    self.keep(a)
            elif isinstance(node, nodes.Filter) and node.name == "t" and node.node is not None:
                self.keep(node.node)

    def keep(self, node) -> None:
        """Words in quotes that go to a macro or a set."""
        if isinstance(node, nodes.Const) and wordy(node.value):
            self.own.add(node.value)
        elif isinstance(node, nodes.CondExpr):
            self.keep(node.expr1), node.expr2 and self.keep(node.expr2)
        elif isinstance(node, nodes.Or):
            self.keep(node.left), self.keep(node.right)
        elif isinstance(node, (nodes.List, nodes.Tuple)):
            for one in node.items:
                self.keep(one)
        elif isinstance(node, nodes.Dict):
            for pair in node.items:
                self.keep(pair.value)

    def is_macro(self, node) -> bool:
        if not isinstance(node, nodes.Call):
            return False
        base = node.node
        while isinstance(base, nodes.Getattr):
            base = base.node
        return isinstance(base, nodes.Name) and base.name in self.macros | {"caller"}

    def end(self, so_far: set[str]) -> None:
        self.stretches |= so_far

    def add(self, so_far: set[str], more: list[str]) -> set[str]:
        out = set()
        for one in more:
            last = None
            for last in EDGE.finditer(one):
                pass
            first = EDGE.search(one)
            if first and not any(re.search(r"<[^<>]*$", s) for s in so_far):
                for s in so_far:
                    self.stretches.add(s + one[:first.end()])
                self.stretches.add(one[first.start():last.end()])
                out.add(one[last.start():] if last[0][1] != "/" else one[last.end():])
            else:
                out |= {s + one for s in so_far}
        if len(out) > MOST:
            self.end(out)
            out = {""}
        return out

    def body(self, some: list, so_far: set[str]) -> set[str]:
        for node in some:
            if isinstance(node, nodes.Output):
                for part in node.nodes:
                    so_far = self.add(so_far, [CUT] if self.is_macro(part) else ways(part))
            elif isinstance(node, nodes.If):
                after = self.body(node.body, so_far)
                for other in node.elif_:
                    after |= self.body(other.body, so_far)
                so_far = after | (self.body(node.else_, so_far) if node.else_ else so_far)
            elif isinstance(node, nodes.For):
                so_far = so_far | self.body(node.body, so_far) | (self.body(node.else_, so_far) if node.else_ else set())
            elif isinstance(node, (nodes.Macro, nodes.CallBlock, nodes.Block, nodes.FilterBlock, nodes.AssignBlock)):
                self.end(self.body(node.body, {""}))
                if isinstance(node, (nodes.CallBlock, nodes.Block)):
                    self.end(so_far)
                    so_far = {""}
            elif isinstance(node, (nodes.With, nodes.Scope)):
                so_far = self.body(node.body, so_far)
            elif isinstance(node, nodes.Include):
                self.end(so_far)
                so_far = {""}
        return so_far


def in_template(path: Path, env: Environment) -> tuple[set[str], set[str]]:
    """The sentences in a page, and the ones in its scripts."""
    source = path.read_text("utf-8")
    page, scripts = set(), set()
    # Scripts are found whole. Their text rarely has a choice in it that the page makes.
    made = [m[1] for m in re.finditer(r"{% macro .*?%}(.*?){% endmacro %}", source, re.S) if A_SCRIPT.search(m[1]) and "<script" not in m[1]]
    for code in re.findall(r"<script\b(?![^>]*json)[^>]*>(.*?)</script>", source, re.S) + made:
        code = re.sub(r"{#.*?#}", "", code, flags=re.S)
        for one in script_ways(code, env):
            for *_, text in script_texts(one):
                if wordy_in_script(text):
                    scripts.add(script_key(text)[0])

    def sentence(items):
        key, _ = key_of(items)
        if '="' in key:  # half a tag, when there are too many ways to read what's in it. Opening the page in a test finds its words.
            return ""
        rest = FILLED.sub("", key)
        if (LETTERS.search(rest) or re.search(r"\{%\w*[aAbB].*\{", key) and not rest.strip(" ,")) and not re.search(r"[{};]|^//|\dpx", rest.replace("&#10;", " ")):  # or it's a style
            page.add(key)
        return ""

    def attribute(text):
        if LETTERS.search(re.sub(f"{OPEN}[^{CLOSE}]*{CLOSE}", "", text)):
            sentence(text_items(text))
        return ""

    for code in made:
        source = source.replace(code, "")
    source = re.sub(r"(<script\b[^>]*>).*?(</script>)|(<style>).*?(</style>)|({% block style %}).*?({% endblock %})", lambda m: "".join(filter(None, m.groups())), source, flags=re.S)
    found = Template(source, env)
    for stretch in found.stretches:
        try:
            scan(stretch, sentence, attribute, lambda code: "")
        except ValueError:
            pass  # half a tag, which is in a longer stretch too
    return page | found.own, scripts


def script_ways(code: str, env: Environment) -> set[str]:
    """A script with its choices made one way and the other."""
    tree = env.parse(code)

    def read(some, turn) -> str:
        text = ""
        for node in some:
            if isinstance(node, nodes.Output):
                for part in node.nodes:
                    each = ways(part)
                    text += each[turn % len(each)]
            elif isinstance(node, nodes.If):
                text += read([node.body, *(x.body for x in node.elif_), node.else_][turn % (2 + len(node.elif_))], turn)
            elif hasattr(node, "body"):
                text += read(node.body, turn)
        return text

    return {read(tree.body, turn) for turn in range(4)}


# Sentences in the code


def name_in(node) -> str:
    if isinstance(node, ast.Call):
        return name_in(node.func)
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
        return node.slice.value
    if isinstance(node, ast.Subscript):
        return name_in(node.value)
    return "x"


def readings(node) -> list[str]:
    """A string in the code, each way that it can come out, with a place for what's filled in."""
    if isinstance(node, ast.Constant):
        return [str(node.value)] if isinstance(node.value, str) else []
    if isinstance(node, ast.JoinedStr):
        parts = []
        for v in node.values:
            if isinstance(v, ast.Constant):
                parts.append([v.value])
                continue
            spec = "".join(x.value for x in v.format_spec.values if isinstance(x, ast.Constant)) if v.format_spec else ""
            if "%" in spec:
                parts.append(["".join(f"{{{b}}}" if b.startswith("%") else b for b in re.split(r"(%\w)", spec) if b)])
            elif isinstance(v.value, (ast.IfExp, ast.JoinedStr)) and (inner := readings(v.value)):
                parts.append(inner)
            else:
                name = name_in(v.value)
                parts.append([f"{{{'n' if name == 'len' or spec == ',' else name}}}"])
        out = []
        for one in product(*parts):
            seen = {}

            def numbered(m):
                seen[m[1]] = seen.get(m[1], 0) + 1
                return m[0] if seen[m[1]] == 1 else f"{{{m[1]}{'_' if m[1][-1].isdigit() else ''}{seen[m[1]]}}}"
            out.append(re.sub(r"\{([^{}]+)\}", numbered, "".join(one)))
        return out
    if isinstance(node, ast.IfExp):
        return readings(node.body) + readings(node.orelse)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        a, b = readings(node.left), readings(node.right)
        return [x + y for x in a for y in b] if a and b else a or b
    if isinstance(node, ast.BoolOp):
        return [x for v in node.values for x in readings(v)]
    return []


TELL = {"ValueError", "flash", "Unclear", "say", "t_"}  # what's called with words for someone to read


def told(path: Path) -> set[str]:
    """What a file tells people: its errors, and everything it calls `say` with."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text("utf-8"))):
        if isinstance(node, ast.Call) and name_in(node.func) in TELL and node.args:
            found |= {r for r in readings(node.args[0]) if LETTERS.search(re.sub(r"\{[^{}]*\}", "", r))}
    return found


# Parts of the code that only whoever runs the server sees.
SERVER_ONLY = {"backup.py", "vault.py", "cli.py", "__main__.py", "canvas.py", "palettes.py", "build.py", "sources.py", "feed.py", "__init__.py"}


def everything() -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """By file: the sentences on pages and in messages, and the ones in scripts."""
    env = Environment(trim_blocks=True, lstrip_blocks=True, autoescape=True)
    env.filters |= {"t": str}
    pages, scripts = {}, {}
    for path in sorted(WEB.glob("*.html")):
        pages[path.name], scripts[path.name] = in_template(path, env)
    for path in sorted(WEB.glob("*.js")):
        if path.name != "sw.js":  # it has its own
            texts = [text for *_, text in script_texts(path.read_text("utf-8"))]
            scripts[path.name] = {script_key(t)[0] for t in texts if wordy_in_script(t)}
    for path in sorted(CODE.rglob("*.py")):
        if path.name not in SERVER_ONLY and path.parent != FILES:
            pages[str(path.relative_to(CODE))] = told(path)
    for name, path in templates.available().items():  # what each is for, on the Screen page
        pages[f"templates/{path.name}"] |= {name, ast.get_docstring(ast.parse(path.read_text("utf-8"))).split("\n")[0]}
    return pages, scripts


# What looks like words but isn't, or is the same in every language.
NOT_WORDS = {"Arrow", "Content-Type", "Enter", "Escape", "If-None-Match", "Netflix", "Notification", "PushManager", "Sam", "Shift", "Tab", ", Inter, system-ui, sans-serif",
             "{numeric}, {split}{location}",
             # Never come out this way.
             "Removing it also removes nothing else, since it's empty on it, for everyone.", "Removing it also removes nothing else, since it's empty on it.",
             "It goes on the calendar calendar, and with your reminders.", "Week of : {x}", "{%A}, , done",
             # Put together in the code in ways that only their parts have words for.
             "{kind} calendars", "{n} {what}s", "{n} {lower}s", "{n} {one}s", "{count} today", "{count} today, at {begins}", "{count} today, the first at {begins}", "{PARTS} done!",
             "{planned} instead of {old}", "About {written} a {each} gets you there by {long_day}.", "Color {x}",
             "{total}%"}
A_SELECTOR = re.compile(r"[\w\])]\[[\w-]|^[a-z]+\.\w+,|^input, |^summary |:not\(|^section ")


def made_up(key: str, filled: str) -> str:
    """A sentence from the code with something in its places."""
    return PLACE.sub(lambda m: {"%A": "Monday", "%a": "Mon", "%B": "June", "%b": "Jun", "year": "2027"}.get(m[1], filled), key)


def lacks(language: str) -> dict[str, list[str]]:
    """By file: what has no translation. Names of places in the code only matter to whoever writes them, so those sentences are tried."""
    lacking, (pages, scripts), known = {}, everything(), sentences(language)
    with speaking(language):
        for name, some in pages.items():
            lacking[name] = sorted(k for k in some - known.keys() if not (name.endswith(".py") and any(
                say(made_up(k, filled)) != made_up(k, filled) for filled in ("3", "Xyz"))))
    for name, some in scripts.items():
        lacking[name] = lacking.get(name, []) + sorted(some - in_scripts(language).keys())
    found = {name: [k for k in some if k not in NOT_WORDS and not A_SELECTOR.search(k)] for name, some in lacking.items()}
    return {name: some for name, some in found.items() if some}


def main() -> int:
    language = sys.argv[1]
    found = lacks(language)
    for name, some in found.items():
        print(f"\n# {name}", *some, sep="\n")
    return bool(found)


if __name__ == "__main__":
    raise SystemExit(main())
