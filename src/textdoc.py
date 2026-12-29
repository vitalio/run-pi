"""A small text document: plain lines for pipes, a margined layout for popups.

A document is a list of (kind, line, key) blocks. `line` is the exact plain
text of the block; for a row it starts with optional spaces, then `key`.
"""
import re
import textwrap
import unicodedata

DOC_HEADING = "heading"
DOC_TEXT = "text"
DOC_ROW = "row"
DOC_MARGIN_X = 2
DOC_MARGIN_Y = 1
DOC_ROW_GAP = 2
DOC_MIN_WIDTH = 20
DOC_TAB_WIDTH = 4
_MD_HEADING_RE = re.compile(r"^#{1,6}\s+(.*?)(?:\s+#+)?\s*$")


def doc_heading(line):
    """A heading block."""
    return (DOC_HEADING, line, "")


def doc_text(line=""):
    """A paragraph block (empty for a blank line)."""
    return (DOC_TEXT, line, "")


def doc_row(line, key):
    """A key/description block; `line` must start with spaces, then `key`."""
    if not key or not line.lstrip(" ").startswith(key):
        raise ValueError("row %r does not start with key %r" % (line, key))
    return (DOC_ROW, line, key)


def markdown_doc(text):
    """Plain text or Markdown as a document: `#` headings, every other line a paragraph.

    Tabs expand to DOC_TAB_WIDTH columns and other control characters become
    U+FFFD, so the file cannot send terminal escapes into the viewer.
    """
    doc = []
    for line in text.splitlines():
        line = "".join(c if c == "\t" or unicodedata.category(c) != "Cc" else "\ufffd"
                       for c in line).expandtabs(DOC_TAB_WIDTH).rstrip()
        match = _MD_HEADING_RE.match(line)
        doc.append(doc_heading(match.group(1)) if match and match.group(1) else doc_text(line))
    return doc


def plain_text(doc):
    """The exact plain text of `doc`, one line per block."""
    return "".join(line + "\n" for _, line, _ in doc)


def _wrap(line, width):
    """Wrap at spaces only, so `auto-focus` or `--popup` never split."""
    return textwrap.wrap(line, width, break_on_hyphens=False)


def _key_columns(doc, limit):
    """Key column width per block: widest key of its run of rows plus the gap."""
    cols, start = [0] * len(doc), 0
    for i in range(len(doc) + 1):
        if i < len(doc) and doc[i][0] == DOC_ROW:
            continue
        run = range(start, i)
        width = max((len(doc[j][2]) for j in run), default=0) + DOC_ROW_GAP
        for j in run:
            cols[j] = min(width, limit)
        start = i + 1
    return cols


def _row_lines(line, key, col, inner, key_style, reset):
    indent = line[:len(line) - len(line.lstrip(" "))]
    descr = line[len(indent) + len(key):].strip()
    body = _wrap(descr, max(DOC_MIN_WIDTH // 2, inner - len(indent) - col))
    head = indent + key_style + key + reset
    if len(key) + DOC_ROW_GAP > col or not body:
        lines = [head]
    else:
        lines = [head + " " * (col - len(key)) + body.pop(0)]
    return lines + [indent + " " * col + part for part in body]


def styled_text(doc, width, heading_style="", key_style="", reset=""):
    """`doc` laid out for a `width`-column screen with margins on every side.

    Headings and keys get the given SGR styles (empty strings for none);
    paragraphs and descriptions wrap inside the margins, rows align their
    descriptions in one column per run of rows.
    """
    inner = max(DOC_MIN_WIDTH, width - 2 * DOC_MARGIN_X)
    cols = _key_columns(doc, inner // 2)
    out = [""] * DOC_MARGIN_Y
    for (kind, line, key), col in zip(doc, cols):
        if kind == DOC_ROW:
            lines = _row_lines(line, key, col, inner, key_style, reset)
        elif kind == DOC_HEADING:
            lines = [heading_style + part + reset for part in _wrap(line, inner)]
        else:
            lines = _wrap(line, inner) or [""]
        out += [(" " * DOC_MARGIN_X + part) if part else "" for part in lines]
    out += [""] * DOC_MARGIN_Y
    return "\n".join(out) + "\n"
