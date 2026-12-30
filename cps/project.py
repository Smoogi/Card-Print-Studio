"""Portable project container (.cpsproj = zip with project.json + content-addressed assets).

* Assets are de-duplicated by SHA-256.
* Original imported files are copied in; nothing depends on external paths afterwards.
* Saves are atomic (temp file + replace) with a rolling .bak so an interrupted save cannot corrupt data.
* Older format versions are migrated in memory and never overwrite the original on disk
  (a backup copy named *.v<N>.bak is made before the first save over a migrated file).
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

from . import FORMAT_VERSION, __version__
from .model import (AssetInfo, Card, Deck, Design, Layer, ProjectData, from_dict, to_dict, now_iso, new_id, clone)
from . import profiles

PROJECT_JSON = "project.json"
MIGRATIONS = {}   # {from_version: fn(dict)->dict}; fn upgrades by one version


class ProjectError(Exception):
    pass


def app_data_dir() -> Path:
    base = os.environ.get("CPS_DATA_DIR") or os.path.join(os.environ.get("LOCALAPPDATA", str(Path.home())), "CardPrintStudio")
    p = Path(base); p.mkdir(parents=True, exist_ok=True)
    return p


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class Project:
    def __init__(self, data: ProjectData | None = None, path: str | None = None):
        self.data = data or ProjectData(app_version=__version__, format_version=FORMAT_VERSION)
        self.path = path
        self.dirty = False
        self.migrated_from = None
        self.workdir = Path(tempfile.mkdtemp(prefix="cps_", dir=app_data_dir()))
        (self.workdir / "assets").mkdir(exist_ok=True)
        self._image_cache = None
        self.design_rev = {}      # design id -> revision counter (UI thumbnail cache invalidation)
        if data is None:
            self.data.materials = profiles.starter_materials()
            self.data.printers = profiles.starter_printers()
            self.data.plotters = profiles.starter_plotters()
            self.data.print_settings.plotter_id = "t_cameo5alpha"
            self.data.print_settings.printer_id = "p_epson_l6270"
            self.data.print_settings.material_id = "m_plain"
            self.data.decks.append(Deck(name="Main deck"))

    # ------------------------------------------------------------------ convenience
    @property
    def decks(self): return self.data.decks
    @property
    def designs(self): return self.data.designs
    @property
    def settings(self): return self.data.print_settings

    def bump(self, design_id):
        self.design_rev[design_id] = self.design_rev.get(design_id, 0) + 1

    def thumb_key(self, card, design_id=None):
        did = design_id or card.front
        return (did, self.design_rev.get(did, 0), card.name, card.character, card.role, card.value, card.effect, card.flavor, card.number,
                card.group, tuple(sorted(card.custom.items())))

    def touch(self):
        self.dirty = True
        self.data.modified = now_iso()

    def deck(self, deck_id=None) -> Deck:
        if deck_id:
            for d in self.data.decks:
                if d.id == deck_id:
                    return d
        return self.data.decks[0]

    def design(self, did) -> Design | None:
        return self.data.designs.get(did)

    def card(self, card_id):
        for d in self.data.decks:
            for c in d.cards:
                if c.id == card_id:
                    return c, d
        return None, None

    # ------------------------------------------------------------------ assets
    def asset_path(self, h: str) -> Path | None:
        info = self.data.assets.get(h)
        if not info:
            return None
        p = self.workdir / "assets" / f"{h}.{info.ext}"
        return p if p.exists() else None

    def add_asset_bytes(self, data: bytes, name: str, kind: str = "image") -> str:
        h = sha256_bytes(data)
        if h in self.data.assets:
            return h
        ext = (os.path.splitext(name)[1].lstrip(".").lower() or "bin")
        (self.workdir / "assets" / f"{h}.{ext}").write_bytes(data)
        w = hh = 0
        if kind == "image":
            from PIL import Image
            try:
                with Image.open(self.workdir / "assets" / f"{h}.{ext}") as im:
                    w, hh = im.size
            except Exception as e:  # unreadable image
                (self.workdir / "assets" / f"{h}.{ext}").unlink(missing_ok=True)
                raise ProjectError(f"Cannot read image '{name}': {e}")
        self.data.assets[h] = AssetInfo(name=os.path.basename(name), ext=ext, width=w, height=hh, size=len(data), kind=kind)
        self.touch()
        return h

    def add_asset_file(self, path, kind=None) -> str:
        path = str(path)
        ext = os.path.splitext(path)[1].lower()
        if kind is None:
            kind = "svg" if ext == ".svg" else "font" if ext in (".ttf", ".otf") else "image"
        h = sha256_file(path)
        if h in self.data.assets:
            return h
        with open(path, "rb") as f:
            return self.add_asset_bytes(f.read(), os.path.basename(path), kind)

    def unused_assets(self):
        used = set()
        def scan(layers):
            for l in layers:
                a = l.props.get("asset")
                if a: used.add(a)
                scan(l.children)
        for d in self.data.designs.values(): scan(d.layers)
        for t in self.data.templates.values():
            scan(t.layers)
            if t.design: scan(t.design.layers)
        import re as _re
        for rb in self.data.rulebooks:
            used.update(_re.findall(r"asset:([0-9a-fA-F]{8,64})", rb.markdown or ""))
            from .rbtheme import collect_assets
            used |= collect_assets(rb.theme_overrides or {})
        for t in (self.data.themes or {}).values():
            from .rbtheme import collect_assets
            used |= collect_assets(t)
        used.add((self.data.grid_box or {}).get("image", ""))                  # the picture on a box lid
        return [h for h in self.data.assets if h not in used and self.data.assets[h].kind != "font"]

    # ------------------------------------------------------------------ save / load
    def save(self, path: str | None = None):
        path = str(path or self.path or "")
        if not path:
            raise ProjectError("No path given")
        write_project_zip(self, path, make_backup=True, migrated_from=self.migrated_from)
        self.path = path
        self.dirty = False
        self.migrated_from = None

    def write_copy(self, path):
        write_project_zip(self, str(path), make_backup=False)

    @staticmethod
    def open(path: str) -> "Project":
        path = str(path)
        try:
            zf = zipfile.ZipFile(path)
        except zipfile.BadZipFile as e:
            raise ProjectError(f"Not a valid project file: {e}")
        with zf:
            try:
                raw = json.loads(zf.read(PROJECT_JSON).decode("utf-8"))
            except KeyError:
                raise ProjectError("project.json missing")
            ver = int(raw.get("format_version", 1))
            if ver > FORMAT_VERSION:
                raise ProjectError(f"Project was created by a newer version (format {ver}); this build reads up to {FORMAT_VERSION}.")
            migrated = ver if ver < FORMAT_VERSION else None
            while ver < FORMAT_VERSION:
                fn = MIGRATIONS.get(ver)
                if fn is None:
                    raise ProjectError(f"No migration from format {ver}")
                raw = fn(raw); ver += 1; raw["format_version"] = ver
            data = from_dict(ProjectData, raw)
            proj = Project(data=data, path=path)
            proj.migrated_from = migrated
            for name in zf.namelist():
                if name.startswith("assets/") and not name.endswith("/"):
                    target = proj.workdir / name
                    with zf.open(name) as src, open(target, "wb") as dst:
                        shutil.copyfileobj(src, dst)
        for dct, starter in ((proj.data.materials, profiles.starter_materials), (proj.data.printers, profiles.starter_printers),
                             (proj.data.plotters, profiles.starter_plotters)):
            if not dct:
                dct.update(starter())
        if not proj.data.decks:
            proj.data.decks.append(Deck(name="Main deck"))
        return proj

    def close(self):
        shutil.rmtree(self.workdir, ignore_errors=True)

    def duplicate(self, new_name=None) -> "Project":
        """Independent copy (new project id, copied assets)."""
        d = from_dict(ProjectData, json.loads(json.dumps(to_dict(self.data))))
        d.id = new_id("p_"); d.name = new_name or (self.data.name + " copy")
        p = Project(data=d)
        for f in (self.workdir / "assets").glob("*"):
            shutil.copy2(f, p.workdir / "assets" / f.name)
        p.dirty = True
        return p


def write_project_zip(proj: Project, path: str, make_backup=True, migrated_from=None):
    path = os.path.abspath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    proj.data.app_version = __version__
    proj.data.format_version = FORMAT_VERSION
    if migrated_from is not None and os.path.exists(path):
        bak = f"{path}.v{migrated_from}.bak"
        if not os.path.exists(bak):
            shutil.copy2(path, bak)
    fd, tmp = tempfile.mkstemp(suffix=".tmp", dir=os.path.dirname(path))
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp, "w") as zf:
            zf.writestr(PROJECT_JSON, json.dumps(to_dict(proj.data), indent=1, ensure_ascii=False), compress_type=zipfile.ZIP_DEFLATED)
            for h, info in proj.data.assets.items():
                p = proj.workdir / "assets" / f"{h}.{info.ext}"
                if p.exists():
                    zf.write(p, f"assets/{h}.{info.ext}", compress_type=zipfile.ZIP_STORED)
        # verify before replacing the old file
        with zipfile.ZipFile(tmp) as zf:
            if zf.testzip() is not None:
                raise ProjectError("Verification of the written project failed")
            json.loads(zf.read(PROJECT_JSON).decode("utf-8"))
        if make_backup and os.path.exists(path):
            shutil.copy2(path, path + ".bak")
        os.replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


# ---------------------------------------------------------------------- recents & autosave

def _recent_file(): return app_data_dir() / "recent.json"


def recent_projects(limit=10):
    try:
        items = json.loads(_recent_file().read_text("utf-8"))
    except Exception:
        return []
    return [p for p in items if os.path.exists(p)][:limit]


def add_recent(path):
    path = os.path.abspath(path)
    items = [p for p in recent_projects(30) if os.path.abspath(p) != path]
    _recent_file().write_text(json.dumps([path] + items[:19]), "utf-8")


def autosave_path(proj: Project) -> Path:
    d = app_data_dir() / "autosave"; d.mkdir(exist_ok=True)
    return d / f"{proj.data.id}.cpsproj"


def autosave(proj: Project):
    write_project_zip(proj, str(autosave_path(proj)), make_backup=False)
    (autosave_path(proj).with_suffix(".json")).write_text(json.dumps({"path": proj.path or "", "name": proj.data.name, "time": now_iso()}), "utf-8")


def clear_autosave(proj: Project):
    for ext in (".cpsproj", ".json"):
        autosave_path(proj).with_suffix(ext).unlink(missing_ok=True)


def pending_recoveries():
    """Autosaves left behind by a crash (a clean exit removes them)."""
    d = app_data_dir() / "autosave"
    out = []
    if d.exists():
        for j in d.glob("*.json"):
            try:
                meta = json.loads(j.read_text("utf-8"))
                z = j.with_suffix(".cpsproj")
                if z.exists():
                    meta["file"] = str(z); out.append(meta)
            except Exception:
                pass
    return out
