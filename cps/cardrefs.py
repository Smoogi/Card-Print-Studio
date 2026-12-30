"""Rulebooks point at cards by name or number: ![alt](card:Name|35). Keep those references right when cards are renamed.

A reference resolves the same way the rulebook does it: case-insensitive, first card whose name or number matches.
"""
from __future__ import annotations

import re

REF_RE = re.compile(r"!\[([^\]]*)\]\((card|cardback):([^)|]*)(\|[^)]*)?\)")


def _cards(project):
    return [c for d in project.data.decks for c in d.cards]


def names_by_id(project) -> dict:
    return {c.id: c.name for c in _cards(project)}


def _key(text): return (text or "").strip().lower()


def _known(project) -> set:
    return {_key(x) for c in _cards(project) for x in (c.name, c.number) if x}


def _writable(name): return bool(name.strip()) and not any(ch in name for ch in ")|\n")


def replace_refs(markdown: str, mapping: dict) -> tuple[str, int]:
    """mapping: {old reference (lower case): new reference}. All replaced in one pass, so two cards may swap names."""
    count = 0

    def sub(m):
        nonlocal count
        alt, kind, ref, rest = m.groups()
        new = mapping.get(_key(ref))
        if new is None or new == ref: return m.group(0)
        count += 1
        if _key(alt) == _key(ref): alt = new
        return f"![{alt}]({kind}:{new}{rest or ''})"
    return REF_RE.sub(sub, markdown or ""), count


def sync_renames(project, before: dict) -> int:
    """Rewrite rulebook references for every card whose name differs from `before` ({card id: name}). Returns references changed."""
    cards = _cards(project)
    renamed = {c.id: (before[c.id], c) for c in cards if c.id in before and before[c.id] != c.name}
    if not renamed: return 0
    still_used = {_key(x) for c in cards if c.id not in renamed for x in (c.name, c.number) if x}
    mapping = {}
    for old, c in renamed.values():                     # in deck order: the first card with a name is the one a reference meant
        k = _key(old)
        if not k or k in mapping or k in still_used: continue      # another card still answers to it: the reference stays valid
        if _writable(c.name): mapping[k] = c.name.strip()
        elif _writable(c.number or ""): mapping[k] = c.number.strip()
    total = 0
    for rb in project.data.rulebooks:
        text, n = replace_refs(rb.markdown, mapping)
        if n: rb.markdown = text; total += n
    if total: project.touch()
    return total


def broken_refs(project, markdown: str) -> list:
    """Reference texts in `markdown` that match no card, each once, in order of appearance."""
    known = _known(project); out = []
    for m in REF_RE.finditer(markdown or ""):
        ref = m.group(3).strip()
        if _key(ref) not in known and ref not in out: out.append(ref)
    return out
