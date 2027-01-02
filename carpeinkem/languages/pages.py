"""Turns a finished page into another language.

The templates have no marks for it. When the language isn't English, Jinja puts invisible marks around everything that
a template fills in, and `translate` looks up each sentence that's left, with a place for each of those, such as
"Nothing on the shelf from {year}." So what someone typed is never mistaken for the site's words.

A template does say where it shows words that come from the code, such as a list of choices: {{ name|t }}.
"""
from __future__ import annotations

import re
from functools import cached_property, lru_cache

from flask import Flask
from jinja2 import Environment, Template, nodes
from jinja2.compiler import CodeGenerator
from jinja2.runtime import Undefined
from jinja2.visitor import NodeTransformer
from markupsafe import Markup, escape

from . import USUAL, Words, _say, current, dates, in_scripts, say, sentences

# Characters that no text has. A place is OPEN, its name, NAMED, what goes there, CLOSE. CUT is the edge of a piece made elsewhere.
OPEN, NAMED, CLOSE, CUT = "\ufdd0", "\ufdd1", "\ufdd2", "\ufdd3"
MARKS = re.compile(f"{OPEN}[^{NAMED}]*{NAMED}|[{CLOSE}{CUT}]")
SLOT = re.compile(f"{OPEN}([^{NAMED}]*){NAMED}([^{CLOSE}]*){CLOSE}")
DIRTY = re.compile(f"[{OPEN}-{CUT}]")


class Typed(Markup):
    """What someone typed, with tags around some of it, such as what a search found."""


# Marking what a template fills in


def name_of(node: nodes.Node) -> str:
    """What to call a place: the last name in {{ e.start.day }}, or the format of a date."""
    if isinstance(node, nodes.Call):
        if isinstance(node.node, nodes.Getattr) and node.node.attr == "strftime" and isinstance(node.args[0], nodes.Const):
            return re.sub(r"\s", "", node.args[0].value)
        return name_of(node.node)
    if isinstance(node, nodes.Getattr):
        return node.attr
    if isinstance(node, nodes.Name):
        return node.name
    if isinstance(node, nodes.Getitem) and isinstance(node.arg, nodes.Const) and isinstance(node.arg.value, str):
        return node.arg.value
    if isinstance(node, (nodes.Filter, nodes.Getitem)) and node.node is not None:
        return name_of(node.node)
    return "x"


def slot(value, name: str):
    if isinstance(value, Undefined):
        value = ""
    if isinstance(value, Words):
        value = say(value)
    elif hasattr(value, "__html__") and not isinstance(value, Typed):  # from a macro or made in the code, where its own words are marked already
        return Markup(f"{CUT}{value.__html__()}{CUT}")
    return Markup(f"{OPEN}{name}{NAMED}{DIRTY.sub('', str(escape(value)))}{CLOSE}")


def data_slot(value, name: str):
    """For |tojson, which a script reads. What's in it isn't the page's text."""
    return Markup(f"{OPEN}{name}{NAMED}{DIRTY.sub('', str(value))}{CLOSE}")


def is_date(node) -> bool:
    return (isinstance(node, nodes.Call) and isinstance(node.node, nodes.Getattr) and node.node.attr == "strftime"
            and len(node.args) == 1 and isinstance(node.args[0], nodes.Const) and re.search(r"%[aAbB]", node.args[0].value))


class Inside(NodeTransformer):
    """Dates, and words in quotes that go somewhere before they're shown."""

    def visit_Call(self, node):
        node = self.generic_visit(node)
        if is_date(node):
            return nodes.Filter(node.node.node, "date_words", [node.args[0]], [], None, None, lineno=node.lineno)
        if isinstance(node.node, (nodes.Name, nodes.Getattr)):
            if getattr(node.node, "name", "") == "url_for":
                return node
            node.args = [words(a) for a in node.args]
            for k in node.kwargs:
                k.value = words(k.value)
        return node

    def visit_Getitem(self, node):
        node = self.generic_visit(node)
        node.node = words(node.node)
        return node

    def visit_For(self, node):
        node = self.generic_visit(node)
        node.iter = words(node.iter)
        return node

    def visit_Assign(self, node):
        node = self.generic_visit(node)
        node.node = words(node.node)
        return node


def wordy(text) -> bool:
    """Whether it looks like something to read, and not like a name in the code."""
    return isinstance(text, str) and bool(re.search(r"[A-Z][a-z]|[a-z]{2} [a-z]", text)) and not re.search(r"^[#./]|[{}=;]|^[A-Z][a-z]+([A-Z][a-z]+)+$", text)


def words(node):
    """Wraps words in quotes, also in a choice between two."""
    if isinstance(node, nodes.Const) and wordy(node.value):
        return nodes.Filter(node, "words", [], [], None, None, lineno=node.lineno)
    if isinstance(node, nodes.CondExpr):
        return nodes.CondExpr(node.test, words(node.expr1), node.expr2 and words(node.expr2), lineno=node.lineno)
    if isinstance(node, nodes.Or):
        return nodes.Or(words(node.left), words(node.right), lineno=node.lineno)
    if isinstance(node, (nodes.List, nodes.Tuple)):
        return type(node)([words(n) for n in node.items], *([node.ctx] if isinstance(node, nodes.Tuple) else []), lineno=node.lineno)
    if isinstance(node, nodes.Dict):
        return nodes.Dict([nodes.Pair(p.key, words(p.value)) for p in node.items], lineno=node.lineno)
    return node


def marked(node):
    """A filled in part of a template, with marks around all but the words that are in the template itself."""
    again = lambda n: marked(n)
    if isinstance(node, nodes.TemplateData) or isinstance(node, nodes.Const) and isinstance(node.value, str):
        return node
    if isinstance(node, nodes.CondExpr):
        return nodes.CondExpr(node.test, again(node.expr1), again(node.expr2) if node.expr2 else nodes.Const(""), lineno=node.lineno)
    if isinstance(node, nodes.Or):
        return nodes.CondExpr(node.left, again(node.left), again(node.right), lineno=node.lineno)
    if isinstance(node, nodes.Concat):
        return nodes.Concat([again(n) for n in node.nodes], lineno=node.lineno)
    name = name_of(node)
    if isinstance(node, nodes.Filter):
        if node.name == "tojson":
            return nodes.Filter(node, "data_slot", [nodes.Const(name)], [], None, None, lineno=node.lineno)
        if node.name == "date_words":
            name = re.sub(r"\s", "", node.args[0].value)
    return nodes.Filter(node, "slot", [nodes.Const(name)], [], None, None, lineno=node.lineno)


class Marking(CodeGenerator):
    def visit_Template(self, node, frame=None):
        Inside().visit(node)
        for output in node.find_all(nodes.Output):
            output.nodes = [marked(n) for n in output.nodes]
        super().visit_Template(node, frame)


class Page(Template):
    def render(self, *args, **kwargs):
        return translate(super().render(*args, **kwargs), current())


def environment(usual: Environment) -> Environment:
    """One like the usual, for every language but English. English pages are made the way they always were."""
    other = usual.overlay()
    other.trim_blocks, other.lstrip_blocks = usual.trim_blocks, usual.lstrip_blocks
    other.template_class, other.code_generator_class = Page, Marking
    other.filters = usual.filters | {"slot": slot, "data_slot": data_slot, "words": Words, "date_words": dates.write}
    return other


class Site(Flask):
    """Flask, with its templates in the language of the request."""

    @cached_property
    def english(self) -> Environment:
        return self.create_jinja_environment()

    @cached_property
    def others(self) -> Environment:
        return environment(self.english)

    @property
    def jinja_env(self) -> Environment:
        return self.english if current() == USUAL else self.others


# Finding the sentences in a page

BIT = re.compile(rf"""
    (?P<skip><!--.*?-->|<!doctype[^>]*>|<(?:style|svg)\b.*?</(?:style|svg)>|(?<=>)(?P<typed>[^<]*)(?=</textarea>))
  | (?P<script><script\b[^>]*>)(?P<code>.*?)</script>
  | (?P<tag></?(?P<name>[a-z][a-z0-9]*)(?:"[^"]*"|'[^']*'|[^'">])*>)
  | (?P<slot>{OPEN}[^{CLOSE}]*{CLOSE}) | (?P<cut>{CUT}) | (?P<text>[^<{OPEN}{CUT}]+|<)""", re.X | re.S | re.I)
INLINE = {"a", "b", "strong", "em", "i", "code", "kbd", "span", "small", "time"}
READ_OUT = re.compile(r"""(?<=[\s"'])(aria-label|title|data-title|data-name|placeholder|alt|aria-description|data-say|data-words|content|label)=("[^"]*"|'[^']*')""")
LETTERS = re.compile(r"[^\W\d_]")


def key_of(items: list) -> tuple[str, dict]:
    """A sentence the way it's looked up, and what goes in its places. `items` are (kind, text, name)."""
    key, filled, count, open_tags = [], {}, {}, []

    def numbered(name):
        count[name] = count.get(name, 0) + 1
        return name if count[name] == 1 else f"{name}{'_' if name[-1].isdigit() else ''}{count[name]}"

    for kind, text, name in items:
        if kind == "text":
            key.append(text)
        elif kind == "slot":
            _, name, value = SLOT.fullmatch(text).group(0, 1, 2)
            name = numbered(name)
            filled[f"{{{name}}}"] = (name, value)
            if "%" in name and not re.fullmatch(r"%\w\d*", name):  # each part of a date has a place too, since its order can change
                parts, values = re.findall(r"%\w", name), re.split(r"[\s,:]+", value.strip(" ,"))
                if len(parts) == len(values):
                    for part, one in zip(parts, values):
                        filled.setdefault(f"{{{part}}}", (part, one))
            key.append(f"{{{name}}}")
        else:
            closing = text.startswith("</")
            if closing:
                at = next((i for i in range(len(open_tags) - 1, -1, -1) if open_tags[i][0] == name), None)
                label = f"</{open_tags.pop(at)[1]}>" if at is not None else text
            else:
                label = numbered(name)
                open_tags.append((name, label))
                label = f"<{label}>"
            filled[label] = (None, text)
            key.append(label)
    return " ".join("".join(key).replace("&#39;", "'").replace("&#34;", '"').split()), filled


FILLED = re.compile(r"\{[^{}\s]+?\}|</?[a-z]+[0-9_]*>")


def put(text: str, filled: dict, language: str) -> str:
    def one(m):
        whole = m[0]
        again = whole.endswith("!}")
        name, value = filled[whole.replace("!}", "}")]
        return _say(value, language) if again else value
    return FILLED.sub(one, text)


SENTENCE_END = re.compile(r"[.!?][\"')]?\s+|\s+·\s+")


def sentences_in(items: list) -> list[list]:
    """Splits a paragraph after each sentence, so one that's only there sometimes doesn't change the others."""
    out, now, deep, ended = [], [], 0, False
    for kind, text, name in items:
        if kind == "tag":
            deep += -1 if text.startswith("</") else 1
            now.append((kind, text, name))
            continue
        if kind == "slot":
            now.append((kind, text, name))
            ended = False
            continue
        at = 0
        if deep <= 0:
            if ended and text[:1].isspace():  # the sentence was all in a link, and that's closed now
                space = len(text) - len(text.lstrip())
                now.append((kind, text[:space], name))
                out.append(now)
                now, at = [], space
            for m in SENTENCE_END.finditer(text, at):
                dot = "·" in m[0]  # which is in neither
                now.append((kind, text[at:m.start() if dot else m.end()], name))
                out += [now, [(kind, m[0], name)]] if dot else [now]
                now, at = [], m.end()
        if text[at:]:
            now.append((kind, text[at:], name))
            ended = bool(re.search(r"[.!?][\"')]?$", text))
    return out + [now] if now else out


def pieces(items: list) -> list[list]:
    """The sentences in what's between two blocks. Links in a row are one each."""
    out = []
    for row in in_a_row(items):
        before, middle, after = trim(row)
        out += [before, *sentences_in(middle), after]
    return [piece for piece in out if piece]


def in_a_row(items: list) -> list[list]:
    out, now = [], []
    for i, item in enumerate(items):
        now.append(item)
        # Two things next to each other with nothing but space between them.
        if item[0] == "text" and not item[1].strip() and len(now) > 1 and now[-2][1].startswith("</") and i + 1 < len(items) and items[i + 1][0] == "tag" and not items[i + 1][1].startswith("</"):
            out.append(now)
            now = []
        elif item[0] == "tag" and item[1].startswith("</") and i + 1 < len(items) and items[i + 1][0] == "tag" and not items[i + 1][1].startswith("</"):
            out.append(now)
            now = []
    return out + [now]


def trim(items: list) -> tuple[list, list, list]:
    """The sentence in the middle, without the tags and spaces around it."""
    a, b = 0, len(items)
    empty = lambda it: it[0] == "text" and not it[1].strip()
    while a < b:
        first, last = items[a], items[b - 1]
        if empty(first):
            a += 1
        elif empty(last):
            b -= 1
        elif match(items, a, b) == a + 1:  # nothing in it
            a += 2
        elif first[0] == "tag" and (first[1].startswith("</") or match(items, a, b) in (None, b - 1)):
            b -= match(items, a, b) == b - 1
            a += 1
        elif last[0] == "tag" and not last[1].startswith("</"):
            b -= 1
        elif last[0] == "tag" and not any(match(items, i, b) == b - 1 for i in range(a, b)):
            b -= 1
        else:
            break
    return items[:a], items[a:b], items[b:]


def match(items: list, at: int, end: int) -> int | None:
    """Where the tag at `at` closes."""
    if items[at][0] != "tag" or items[at][1].startswith("</"):
        return None
    deep, name = 0, items[at][2]
    for i in range(at, end):
        if items[i][0] == "tag" and items[i][2] == name:
            deep += -1 if items[i][1].startswith("</") else 1
            if not deep:
                return i
    return None


def scan(html: str, sentence, attribute, script):
    """Goes through a page. Each of the three gets what it found, and returns what to put there."""
    out, run = [], []

    def flush():
        for piece in pieces(run) if run else ():
            before, middle, after = trim(piece)
            out.extend(t for _, t, _ in before)
            if middle:
                # The space at the edges stays as it was.
                head, tail = middle[0], middle[-1]
                if head[0] == "text":
                    out.append(head[1][:len(head[1]) - len(head[1].lstrip())])
                out.append(sentence(middle))
                if tail[0] == "text":
                    out.append(tail[1][len(tail[1].rstrip()):])
            out.extend(t for _, t, _ in after)
        run.clear()

    at = 0
    for m in BIT.finditer(html):
        if m.start() != at:
            raise ValueError("lost the place")
        at = m.end()
        if m["text"] is not None:
            run.append(("text", m["text"], ""))
        elif m["slot"] is not None:
            run.append(("slot", m["slot"], ""))
        elif m["tag"] is not None:
            tag, name = m["tag"], m["name"].lower()
            if "=" in tag and (name != "meta" or "description" in tag):
                tag = READ_OUT.sub(lambda a: f'{a[1]}={a[2][0]}{attribute(a[2][1:-1])}{a[2][0]}', tag)
            if name in INLINE and "button" not in tag:
                run.append(("tag", tag, name))
            else:
                flush()
                out.append(tag)
        else:
            flush()
            if m["script"] is not None:
                code = m["code"] if "json" in m["script"] else script(m["code"])
                out.append(f"{m['script']}{code}</script>")
            elif m["cut"] is None:
                out.append(m[0])
    flush()
    return "".join(out)


def text_items(text: str) -> list:
    return [("slot" if t.startswith(OPEN) else "text", t, "") for t in re.split(f"({OPEN}[^{CLOSE}]*{CLOSE})", text.replace(CUT, "")) if t]


@lru_cache(maxsize=None)
def names_at_start(language: str) -> re.Pattern:
    names = sorted({n for some in dates.NAMES[language].values() for n in some}, key=len, reverse=True)
    return re.compile(rf"^(?:{OPEN}%[^{NAMED}]*{NAMED})?(?=(?:{'|'.join(names)})\b)\w")


def translate(html: str, language: str) -> str:
    known = sentences(language)
    at_start = names_at_start(language)

    def look_up(items):
        key, filled = key_of(items)
        found = known.get(key)
        if found is None:
            if missing is not None and LETTERS.search(FILLED.sub("", key)):
                missing.add(key)
            return start("".join(t for _, t, _ in items).strip())
        return start(put(found, filled, language))

    def start(text):
        """Days and months are in small letters in some languages, but not at the start."""
        return at_start.sub(lambda m: m[0][:-1] + m[0][-1].upper(), text, count=1)

    def attribute(text):
        if not LETTERS.search(MARKS.sub("", text)):
            return text
        return look_up(text_items(text)).replace('"', "&#34;")

    html = scan(html, look_up, attribute, lambda code: script_words(code, language))
    return MARKS.sub("", html.replace('<html lang="en">', f'<html lang="{language}">', 1))


missing: set | None = None  # tests put a set here, to see what isn't translated

# The words in scripts

TEMPLATE_END = re.compile(r"\\.|`|\$\{", re.S)
JS = re.compile(rf"""(?P<comment>//[^\n]*|/\*.*?\*/)|(?P<text>'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*")|(?P<tick>`)|(?P<slot>{OPEN}[^{CLOSE}]*{CLOSE})
  |(?P<regex>(?<=[=(,:!&|?;\[])\s*/(?![/*])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n])+/[a-z]*)|(?P<brace>[{{}}])""", re.X | re.S)


def script_texts(code: str) -> list[tuple[int, int, str]]:
    """Everything in quotes in a script: where it is and what it says. Text in backticks is given whole, and what's inside its ${{}} too."""
    found, at, deep = [], 0, []  # `deep` has how many braces are open inside each ${ of the text in backticks around it

    def in_ticks(start: int) -> int:
        """Reads on in backticks, from just inside them or after a }. Returns where that stops."""
        pos = start
        while m := TEMPLATE_END.search(code, pos):
            if m[0] == "`":
                begin = begins.pop()
                found.append((begin, m.start(), code[begin:m.start()]))
                deep and deep.pop() if len(deep) > len(begins) else None
                return m.end()
            if m[0] == "${":
                deep.append(0)
                return m.end()
            pos = m.end()
        return len(code)

    begins = []
    while m := JS.search(code, at):
        at = m.end()
        if m["text"]:
            found.append((m.start() + 1, m.end() - 1, m["text"][1:-1]))
        elif m["tick"]:
            begins.append(m.end())
            at = in_ticks(m.end())
        elif m["brace"] and deep:
            if m["brace"] == "{":
                deep[-1] += 1
            elif deep[-1]:
                deep[-1] -= 1
            else:
                deep.pop()
                at = in_ticks(m.end())
    return sorted(found)


SCRIPT_PLACE = re.compile(rf"{OPEN}([^{NAMED}]*){NAMED}[^{CLOSE}]*{CLOSE}|\$\{{((?:[^{{}}]|\{{[^{{}}]*\}})*)\}}")


def script_key(text: str) -> tuple[str, dict]:
    """Like key_of, for text in a script, where ${...} is a place too. It's called by the last name in it."""
    filled, count = {}, {}

    def place(m):
        name = m[1] or (re.findall(r"[A-Za-z_]\w*", MARKS.sub("", m[2])) or ["x"])[-1]
        count[name] = count.get(name, 0) + 1
        name = f"{{{name}{count[name] if count[name] > 1 else ''}}}"
        filled[name] = (name, m[0])
        return name

    return SCRIPT_PLACE.sub(place, text).replace("\\'", "'").replace('\\"', '"'), filled


@lru_cache(maxsize=500)
def script_words(code: str, language: str) -> str:
    """A script with its words looked up in scripts.txt."""
    known, out, at = in_scripts(language), [], 0
    for start, end, text in script_texts(code):
        if start < at or not wordy_in_script(text):
            continue
        key, filled = script_key(text)
        if key not in known:
            if missing is not None:
                missing.add("script: " + key)
            continue
        quote = code[start - 1]
        found = known[key].replace("\\", "\\\\").replace(quote, "\\" + quote)
        out += [code[at:start], re.sub(r"\{[^{}\s]+\}", lambda m: script_words(filled[m[0]][1], language), found)]
        at = end
    return "".join(out) + code[at:]


def wordy_in_script(text: str) -> bool:
    return bool(re.search(r"^[A-Z][a-z]|[a-z,] [a-zA-Z]", text)) and not re.search(r"^[#.\[(]|:checked|^[a-z]+ [.#>\[]|^\w+/\w+", text)
