"""Span-aware KiCad s-expression helpers: parse to nested lists AND remember byte spans so edits
can be made textually (everything not touched stays byte-identical -> minimal git diffs)."""
import re

TOK = re.compile(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+')


def parse(text):
    """-> nested lists (strings unquoted). Same output as kparse.parse_sexpr."""
    stack = [[]]
    for m in TOK.finditer(text):
        t = m.group(0)
        if t == '(':
            stack.append([])
        elif t == ')':
            node = stack.pop()
            stack[-1].append(node)
        else:
            if t[0] == '"':
                t = t[1:-1].replace('\\"', '"')
            stack[-1].append(t)
    return stack[0][0]


def spans(text, depth=1, start=0, end=None):
    """Yield (head, s, e) for every list node at `depth` below the node opened at text[start]
    (depth=1 = direct children). s..e covers '(' .. ')' inclusive (e exclusive)."""
    end = len(text) if end is None else end
    d = 0
    open_at = None
    head = None
    for m in TOK.finditer(text, start, end):
        t = m.group(0)
        if t == '(':
            d += 1
            if d == depth + 1:
                open_at = m.start(); head = None
        elif t == ')':
            if d == depth + 1 and open_at is not None:
                yield head, open_at, m.end()
                open_at = None
            d -= 1
            if d == 0:
                return
        elif d == depth + 1 and head is None and open_at is not None:
            head = t


def child_uuid(text, s, e):
    """uuid (or tstamp) that is a DIRECT child of the node text[s:e]."""
    for h, cs, ce in spans(text, 1, s, e):
        if h in ('uuid', 'tstamp'):
            m = re.search(r'"([^"]+)"|\s([0-9a-fA-F-]{8,})', text[cs:ce])
            return (m.group(1) or m.group(2)) if m else None
    return None


def q(s):
    return '"' + str(s).replace('\\', '\\\\').replace('"', '\\"') + '"'


def num(v):
    """KiCad-style number: up to 6 decimals, no trailing zeros."""
    s = ('%.6f' % float(v)).rstrip('0').rstrip('.')
    return '0' if s in ('-0', '') else s
