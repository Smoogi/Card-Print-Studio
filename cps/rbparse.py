"""Rulebook Markdown -> block tree (headings, paragraphs, lists, tables, callouts, columns, figures, cover ...).

Plain Markdown is split into blocks here; inline formatting is left to Qt's Markdown reader at layout time.
Directives (all optional, all documented in the user guide):

    :::important Optional title {key=value flag}     callout: important | note | tip | example | warning | custom
    ...content (any Markdown, images, nested blocks)...
    :::

    ::::columns 40:60 gap=6 valign=middle            columns (2-4): one :::column per column
    :::column
    ...
    :::
    ::::

    :::figure Caption text {align=center gap=3 width=28 border shadow}    images/cards on one or more lines; ' | ' = new group, '->' = arrow
    :::cover                                                              the cover page (own background and style)
    :::keep                                                               content that stays together on one page
    :::backcover                                                          content reserved for the last (booklet back) page
    # Title {pagebreak}  /  # Title {nobreak}                             per-heading page break override
    ::page{bg=#ffeedd opacity=0.5 chrome=off}                             background/header overrides for the page where it appears
    ::separator{style=ornament}   ::spacer{h=8}   ::title Text   ::table{widths="20 40 40" head_bg=#223344}
    \\pagebreak

A closing fence closes the innermost open block, so nested boxes work with any number of colons. Malformed input never drops content:
unknown directives render their content as plain text and a warning is produced.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

BREAK_RE = re.compile(r"^[ \t]*(?:\\pagebreak|<pagebreak\s*/?>|\[pagebreak\])[ \t]*$")
OPEN_RE = re.compile(r"^(:{3,})[ \t]*([A-Za-z][\w-]*)(.*)$")
CLOSE_RE = re.compile(r"^(:{3,})[ \t]*$")
LEAF_RE = re.compile(r"^::(?!:)[ \t]*([A-Za-z][\w-]*)(.*)$")
HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.*?)[ \t]*#*[ \t]*$")
HR_RE = re.compile(r"^[ \t]{0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")
LIST_RE = re.compile(r"^([ \t]*)([-*+]|\d{1,9}[.)])[ \t]+\S")
TABLE_SEP_RE = re.compile(r"^[ \t]*\|?[ \t]*:?-{1,}:?[ \t]*(\|[ \t]*:?-{1,}:?[ \t]*)*\|?[ \t]*$")
FENCE_RE = re.compile(r"^[ \t]{0,3}(```|~~~)")
IMG_ANY = re.compile(r"!\[([^\]]*)\]\(([^)]*)\)(\{[^}]*\})?")
IMG_REF = re.compile(r"^(card|cardback|asset):(.*)$", re.S)
SEPARATORS = ("|", "->", "+", "=")
HEAD_OPT_RE = re.compile(r"[ \t]*\{[ \t]*(pagebreak|nobreak)[ \t]*\}[ \t]*$", re.I)
CALLOUTS = {"important": "important", "note": "note", "tip": "tip", "example": "example", "warning": "warning", "custom": "custom",
            "box": "custom", "callout": "custom", "info": "note", "caution": "warning"}


@dataclass
class Block:
    t: str
    text: str = ""
    level: int = 0
    title: str = ""
    opts: dict = field(default_factory=dict)
    kids: list = field(default_factory=list)       # callout / quote / cover / column children
    cols: list = field(default_factory=list)       # columns: list of Block('column')
    rows: list = field(default_factory=list)       # table rows / figure lines
    aligns: list = field(default_factory=list)
    line: int = 0


def parse_opts(s):
    """`{a=1 b="two words" flag}` or bare `a=1 flag` -> dict (values stay strings; flags are True)."""
    out = {}
    for m in re.finditer(r'([\w-]+)(?:=("[^"]*"|\'[^\']*\'|[^\s}]+))?', s or ""):
        k, v = m.group(1).lower().replace("-", "_"), m.group(2)
        out[k] = True if v is None else v.strip("\"'")
    return out


def split_header(rest):
    """Directive tail -> (free text, options dict). Options come from {...}; for `columns` bare key=value words also count."""
    opts = {}
    m = re.search(r"\{([^{}]*)\}", rest)
    if m:
        opts.update(parse_opts(m.group(1))); rest = rest[:m.start()] + rest[m.end():]
    return rest.strip(), opts


def _split_cells(line):
    s = line.strip()
    if s.startswith("|"): s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"): s = s[:-1]
    cells, cur, i = [], "", 0
    while i < len(s):
        if s[i] == "\\" and i + 1 < len(s) and s[i + 1] == "|": cur += "|"; i += 2; continue
        if s[i] == "|": cells.append(cur.strip()); cur = ""
        else: cur += s[i]
        i += 1
    cells.append(cur.strip())
    return cells


def _is_image_row(lines):
    """True when every non-blank line is only image tokens and separators (so the paragraph is a row of pictures)."""
    n = 0
    for ln in lines:
        n += len(IMG_ANY.findall(ln))
        rest = IMG_ANY.sub("", ln)
        if rest.strip() and not all(tok in SEPARATORS for tok in rest.split()): return False
    return n > 0


def parse(text, warnings=None, base_line=1):
    """Markdown text -> list[Block]. `warnings` (list) receives readable messages."""
    w = warnings if warnings is not None else []
    lines = (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return _parse_lines(lines, w, base_line)


def _find_close(lines, start, w, opener_line):
    """Index of the closing fence matching the opener at lines[start-1]; handles nesting and code fences. -1 if unclosed."""
    depth, i, fence = 1, start, None
    while i < len(lines):
        ln = lines[i]
        fm = FENCE_RE.match(ln)
        if fm:
            fence = None if fence == fm.group(1) else (fence or fm.group(1))
        elif fence is None:
            if CLOSE_RE.match(ln): depth -= 1
            elif OPEN_RE.match(ln): depth += 1
            if depth == 0: return i
        i += 1
    return -1


def _parse_lines(lines, w, base):
    out = []
    i, n = 0, len(lines)
    para = []
    pending_table = {}

    def flush():
        nonlocal para
        if not para: return
        txt = "\n".join(para)
        if _is_image_row(para): out.append(Block("images", text=txt, line=ln0[0]))
        else: out.append(Block("para", text=txt, line=ln0[0]))
        para = []
    ln0 = [base]

    while i < n:
        ln = lines[i]; lineno = base + i
        s = ln.strip()
        if not s:
            flush(); i += 1; continue
        if BREAK_RE.match(ln):
            flush(); out.append(Block("pagebreak", line=lineno)); i += 1; continue
        fm = FENCE_RE.match(ln)
        if fm:
            flush(); j = i + 1; body = []
            while j < n and not lines[j].lstrip().startswith(fm.group(1)): body.append(lines[j]); j += 1
            if j >= n: w.append(f"line {lineno}: code block is not closed")
            out.append(Block("code", text="\n".join(body), line=lineno)); i = j + 1; continue
        om = OPEN_RE.match(ln)
        if om:
            flush()
            name = om.group(2).lower(); head, opts = split_header(om.group(3))
            j = _find_close(lines, i + 1, w, lineno)
            if j < 0:
                w.append(f"line {lineno}: ':::{name}' is not closed - it runs to the end of the document"); inner = lines[i + 1:]; i = n
            else:
                inner = lines[i + 1:j]; i = j + 1
            out.append(_directive(name, head, opts, inner, w, lineno + 1, lineno))
            continue
        if CLOSE_RE.match(ln):
            flush(); w.append(f"line {lineno}: stray closing '{s}' ignored"); i += 1; continue
        lm = LEAF_RE.match(ln)
        if lm and lm.group(1).lower() in ("page", "separator", "spacer", "title", "table", "pagebreak", "cover"):
            flush(); name = lm.group(1).lower(); head, opts = split_header(lm.group(2))
            if name == "pagebreak": out.append(Block("pagebreak", line=lineno))
            elif name == "table": pending_table = opts
            else: out.append(Block(name if name != "title" else "doctitle", title=head, text=head, opts=opts, line=lineno))
            i += 1; continue
        if lm:
            flush(); w.append(f"line {lineno}: unknown directive '::{lm.group(1)}' shown as text"); para.append(ln); ln0[0] = lineno; i += 1; continue
        hm = HEADING_RE.match(ln)
        if hm:
            flush(); txt, ho = hm.group(2), {}
            om2 = HEAD_OPT_RE.search(txt)
            if om2: ho = {om2.group(1).lower(): True}; txt = txt[:om2.start()]
            out.append(Block("heading", level=len(hm.group(1)), text=txt, opts=ho, line=lineno)); i += 1; continue
        if HR_RE.match(ln) and not para:
            out.append(Block("hr", line=lineno)); i += 1; continue
        if para and re.match(r"^(=+|-+)[ \t]*$", s) and len(para) == 1 and not LIST_RE.match(para[0]):      # setext heading
            out.append(Block("heading", level=1 if s[0] == "=" else 2, text=para[0].strip(), line=ln0[0])); para = []; i += 1; continue
        if HR_RE.match(ln):
            flush(); out.append(Block("hr", line=lineno)); i += 1; continue
        if "|" in ln and i + 1 < n and TABLE_SEP_RE.match(lines[i + 1]) and "-" in lines[i + 1] and "|" in lines[i + 1] + ln:
            flush(); head = _split_cells(ln); aligns = []
            for c in _split_cells(lines[i + 1]):
                c = c.strip(); aligns.append("center" if c.startswith(":") and c.endswith(":") else "right" if c.endswith(":") else "left" if c.startswith(":") else "")
            rows = []; j = i + 2
            while j < n and lines[j].strip() and "|" in lines[j]:
                rows.append(_split_cells(lines[j])); j += 1
            nc = len(head)
            if len(aligns) != nc: w.append(f"line {lineno}: table header has {nc} columns but the separator row has {len(aligns)}")
            rows = [(r + [""] * nc)[:nc] for r in rows]
            aligns = (aligns + [""] * nc)[:nc]
            out.append(Block("table", rows=[head] + rows, aligns=aligns, opts=pending_table, line=lineno)); pending_table = {}; i = j; continue
        if s.startswith(">"):
            flush(); q = []; j = i
            while j < n and lines[j].strip().startswith(">"):
                q.append(re.sub(r"^\s*>[ ]?", "", lines[j])); j += 1
            out.append(Block("quote", kids=_parse_lines(q, w, lineno), line=lineno)); i = j; continue
        if LIST_RE.match(ln) and not para:
            j = i; items = []
            while j < n:
                l2 = lines[j]
                if not l2.strip():
                    k = j + 1
                    while k < n and not lines[k].strip(): k += 1
                    if k < n and (LIST_RE.match(lines[k]) or (lines[k][:1] in (" ", "\t") and not OPEN_RE.match(lines[k].strip()))): items.extend([""] * (k - j)); j = k; continue
                    break
                if LIST_RE.match(l2) or l2[:1] in (" ", "\t") or (items and not (HEADING_RE.match(l2) or OPEN_RE.match(l2) or CLOSE_RE.match(l2) or BREAK_RE.match(l2) or s.startswith(">") or FENCE_RE.match(l2) or LEAF_RE.match(l2))):
                    items.append(l2); j += 1; continue
                break
            out.append(Block("list", text="\n".join(items), line=lineno)); i = j; continue
        if not para: ln0[0] = lineno
        para.append(ln); i += 1
    flush()
    return out


def _directive(name, head, opts, inner, w, inner_line, line):
    if name in CALLOUTS:
        kind = CALLOUTS[name]
        if name == "callout" and opts.get("type") in CALLOUTS: kind = CALLOUTS[opts["type"]]
        return Block("callout", title=head, level=0, opts=dict(opts, kind=kind), kids=_parse_lines(inner, w, inner_line), line=line)
    if name == "columns":
        words = head.split(); ratio = None; extra = {}
        for t in words:
            if re.fullmatch(r"\d+(?:\.\d+)?(?::\d+(?:\.\d+)?)+", t): ratio = [float(x) for x in t.split(":")]
            elif "=" in t: extra.update(parse_opts(t))
            elif t: w.append(f"line {line}: unexpected '{t}' in ::::columns header ignored")
        opts = dict(extra, **opts)
        kids = _parse_lines(inner, w, inner_line)
        cols = [k for k in kids if k.t == "column"]
        stray = [k for k in kids if k.t != "column"]
        if stray:
            w.append(f"line {line}: content outside ':::column' inside columns was put in an extra column")
            cols.insert(0, Block("column", kids=stray, line=line))
        if not cols: w.append(f"line {line}: columns without ':::column' blocks"); return Block("callout", opts={"kind": "custom"}, kids=kids, line=line)
        if len(cols) > 4: w.append(f"line {line}: more than 4 columns, the rest were merged into the 4th"); cols = cols[:3] + [Block("column", kids=[k for c in cols[3:] for k in c.kids], line=line)]
        if ratio and len(ratio) != len(cols):
            w.append(f"line {line}: {len(ratio)} widths for {len(cols)} columns, using equal widths"); ratio = None
        return Block("columns", opts=opts, cols=cols, aligns=ratio or [1.0] * len(cols), line=line)
    if name == "column":
        return Block("column", opts=opts, kids=_parse_lines(inner, w, inner_line), line=line)
    if name in ("figure", "cards", "sequence"):
        return Block("figure", title=head, opts=opts, text="\n".join(inner), line=line)
    if name == "keep":
        return Block("keep", title=head, opts=opts, kids=_parse_lines(inner, w, inner_line), line=line)
    if name == "backcover":
        return Block("backcover", title=head, opts=opts, kids=_parse_lines(inner, w, inner_line), line=line)
    if name == "cover":
        return Block("cover", title=head, opts=opts, kids=_parse_lines(inner, w, inner_line), line=line)
    w.append(f"line {line}: unknown block ':::{name}' shown as plain content")
    return Block("callout", opts={"kind": "custom", "plain": True}, kids=_parse_lines(inner, w, inner_line), line=line)


def parse_image(tok_alt, ref_text, flags_text):
    """-> dict(alt, kind, ref, width, caption, flags) or None when the source is not an allowed reference."""
    m = IMG_REF.match(ref_text.strip())
    if not m: return None
    kind, ref = m.group(1), m.group(2)
    caption = ""
    cm = re.search(r'\s+"([^"]*)"\s*$', ref)
    if cm: caption = cm.group(1); ref = ref[:cm.start()]
    ref, _, rest = ref.partition("|")
    width = None
    parts = [p.strip() for p in rest.split("|")] if rest else []
    flags = parse_opts((flags_text or "").strip("{}"))
    for p in parts:
        try: width = float(p)
        except ValueError:
            if p: flags.update(parse_opts(p))
    return {"alt": tok_alt, "kind": kind, "ref": ref.strip(), "width": width, "caption": caption or (tok_alt if flags.get("caption") else ""), "flags": flags}
