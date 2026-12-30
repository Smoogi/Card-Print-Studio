"""Print history, snapshots, selective reprinting and version comparison."""
from __future__ import annotations

import copy

from .deck import (card_fingerprint, card_total_quantity, changed_since, expand_instances, resolve_back, variants_of)
from .model import JobCard, PrintJobRecord, now_iso, to_dict


def _payload(project, deck, card, vid):
    front = {v[0]: v[1] for v in variants_of(card)}.get(vid, card.front)
    back = resolve_back(deck, card)
    return {
        "meta": {k: getattr(card, k) for k in ("name", "character", "role", "value", "effect", "flavor", "number", "group", "version")},
        "custom": copy.deepcopy(card.custom),
        "front": to_dict(project.data.designs[front]) if front in project.data.designs else None,
        "back": to_dict(project.data.designs[back]) if back in project.data.designs else back,
    }


def snapshot_job(project, deck, name, instances, sheets=0, settings=None, note="") -> PrintJobRecord:
    """Record exactly which card versions and quantities were exported."""
    counts = {}
    for i in instances:
        counts[(i.card_id, i.variant_id)] = counts.get((i.card_id, i.variant_id), 0) + 1
    rec = PrintJobRecord(name=name, deck_id=deck.id, note=note, sheets=sheets, total_cards=len(instances),
                         settings=to_dict(settings) if settings is not None else {})
    by_id = {c.id: c for c in deck.cards}
    for (cid, vid), q in counts.items():
        c = by_id[cid]
        rec.cards.append(JobCard(card_id=cid, variant_id=vid, name=c.name, quantity=q,
                                 fingerprint=card_fingerprint(project, deck, c, vid), version=c.version))
        rec.snapshot[f"{cid}:{vid}"] = _payload(project, deck, c, vid)
    project.data.print_history.append(rec)
    project.touch()
    return rec


def find_job(project, job_id):
    for j in project.data.print_history:
        if j.id == job_id:
            return j
    return None


def changed_card_ids(project, deck, job) -> set:
    """Cards modified (or new) since the given job."""
    return changed_since(project, deck, job)


def reprint_quantities(project, deck, job):
    """Quantities to reprint = only cards that changed since the job, at their current deck quantity."""
    ids = changed_card_ids(project, deck, job)
    return ids


def _diff_layer(a, b):
    out = []
    for k in ("x", "y", "w", "h", "rotation", "opacity", "visible", "flip_h", "flip_v", "name", "role"):
        if a.get(k) != b.get(k):
            out.append(f"{k}: {a.get(k)} -> {b.get(k)}")
    for k in sorted(set(a.get("props", {})) | set(b.get("props", {}))):
        if a.get("props", {}).get(k) != b.get("props", {}).get(k):
            va, vb = a["props"].get(k), b["props"].get(k)
            out.append(f"{k}: {str(va)[:40]!r} -> {str(vb)[:40]!r}")
    return out


def _flat(layers):
    for l in layers:
        yield l
        yield from _flat(l.get("children", []))


def compare_design_dicts(old: dict | None, new: dict | None):
    if old is None and new is None:
        return []
    if old is None:
        return ["design added"]
    if new is None:
        return ["design removed"]
    out = []
    for k in ("width", "height", "radius", "background"):
        if old.get(k) != new.get(k):
            out.append(f"{k}: {old.get(k)} -> {new.get(k)}")
    o = {l["id"]: l for l in _flat(old["layers"])}
    n = {l["id"]: l for l in _flat(new["layers"])}
    for lid in o.keys() - n.keys():
        out.append(f"layer removed: {o[lid].get('name')}")
    for lid in n.keys() - o.keys():
        out.append(f"layer added: {n[lid].get('name')}")
    for lid in o.keys() & n.keys():
        for d in _diff_layer(o[lid], n[lid]):
            out.append(f"layer '{n[lid].get('name')}' {d}")
    return out


def compare_card_to_job(project, deck, card, job, vid=""):
    """Human readable differences between the card now and the version printed in `job`."""
    old = job.snapshot.get(f"{card.id}:{vid}")
    if old is None:
        return ["not part of this job"]
    new = _payload(project, deck, card, vid)
    out = []
    for k in new["meta"]:
        if old["meta"].get(k) != new["meta"][k]:
            out.append(f"{k}: {old['meta'].get(k)!r} -> {new['meta'][k]!r}")
    if old.get("custom") != new.get("custom"):
        out.append("custom fields changed")
    out += ["front " + d for d in compare_design_dicts(old["front"], new["front"])]
    ob, nb = old.get("back"), new.get("back")
    if isinstance(ob, dict) or isinstance(nb, dict):
        out += ["back " + d for d in compare_design_dicts(ob if isinstance(ob, dict) else None, nb if isinstance(nb, dict) else None)]
    elif ob != nb:
        out.append(f"back: {ob!r} -> {nb!r}")
    return out
