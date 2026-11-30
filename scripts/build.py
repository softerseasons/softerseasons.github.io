#!/usr/bin/env python3
"""Build the flower booth site into _site/.

Reads photos and videos from photos/, works out name, price, note and stock
from each file name ("Garden roses - $12 - few left.jpg"), resizes photos
(converting iPhone .heic to .jpg) and writes _site/index.html.
"""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PHOTOS = ROOT / "photos"
OUT = ROOT / "_site"
MEDIA = OUT / "media"

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".heic", ".heif"}
VIDEO_EXT = {".mp4", ".m4v", ".mov", ".webm"}
SOLD = re.compile(r"^(sold|sold ?out|out)$", re.I)
LOW = re.compile(r"^(few|few left|low|limited|last ones?)$", re.I)
CAMERA_NAME = re.compile(r"^(img|dsc|dscn|pxl|vid|mvimg|image|photo|video)[ _-]?\d", re.I)


def tool(*names):
    for n in names:
        p = shutil.which(n)
        if p:
            return p
    return None


MAGICK = tool("magick", "convert")
HEIF = tool("heif-convert", "heif-dec")


def git_time(path):
    try:
        out = subprocess.run(
            ["git", "log", "-1", "--format=%ct", "--", str(path)],
            cwd=ROOT, capture_output=True, text=True, check=True,
        ).stdout.strip()
        if out:
            return int(out)
    except Exception:
        pass
    return int(path.stat().st_mtime)


def parse(stem):
    stem = stem.replace("_", " ").strip()
    parts = [p.strip() for p in re.split(r"\s+-\s+", stem) if p.strip()]
    name = parts[0] if parts else ""
    if CAMERA_NAME.match(name):
        name = ""
    price, notes, status = "", [], "available"
    for p in parts[1:]:
        if SOLD.match(p):
            status = "sold"
        elif LOW.match(p):
            status = "low"
        elif not price and re.search(r"\d", p) and len(p) <= 24:
            price = p
        else:
            notes.append(p)
    return {"name": name, "price": price, "note": " · ".join(notes), "status": status}


def slug(text, used):
    base = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "flower"
    s, i = base, 2
    while s in used:
        s, i = f"{base}-{i}", i + 1
    used.add(s)
    return s


def make_image(src, dest_stem):
    """Write a web-sized JPEG (or copy the original if no tools). Returns file name or None."""
    ext = src.suffix.lower()
    work = src
    tmp = None
    if ext in {".heic", ".heif"}:
        if HEIF:
            tmp = MEDIA / (dest_stem + ".tmp.jpg")
            r = subprocess.run([HEIF, str(src), str(tmp)], capture_output=True)
            if r.returncode == 0 and tmp.exists():
                work = tmp
        if work is src and not MAGICK:
            print(f"  ! cannot convert {src.name}: no HEIC tools", file=sys.stderr)
            return None
    out_name = dest_stem + (".gif" if ext == ".gif" else ".jpg")
    out = MEDIA / out_name
    ok = False
    if MAGICK and ext != ".gif":
        r = subprocess.run(
            [MAGICK, str(work) + "[0]", "-auto-orient", "-resize", "1600x1600>",
             "-strip", "-quality", "82", str(out)],
            capture_output=True,
        )
        ok = r.returncode == 0 and out.exists()
        if not ok:
            print(f"  ! resize failed for {src.name}: {r.stderr.decode()[:200]}", file=sys.stderr)
    if not ok:
        if ext in {".heic", ".heif"} and work is src:
            return None
        out_name = dest_stem + (ext if work is src else ".jpg")
        shutil.copyfile(work, MEDIA / out_name)
    if tmp and tmp.exists():
        tmp.unlink()
    return out_name


def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    MEDIA.mkdir(parents=True)

    lines = [l.strip() for l in (ROOT / "booth.txt").read_text(encoding="utf-8").splitlines() if l.strip()] \
        if (ROOT / "booth.txt").exists() else []
    booth = {"name": lines[0] if lines else "Fresh flowers", "line": " ".join(lines[1:])}

    # data/flowers.json is written by the upload page (admin.html). Photos it
    # lists use its name/price/stock; any other photo falls back to its file name.
    listed = {}
    data_file = ROOT / "data" / "flowers.json"
    if data_file.exists():
        try:
            saved = json.loads(data_file.read_text(encoding="utf-8"))
            b = saved.get("booth") or {}
            if b.get("name"):
                booth["name"] = str(b["name"])
            if "line" in b:
                booth["line"] = str(b.get("line") or "")
            for it in saved.get("items") or []:
                if isinstance(it, dict) and it.get("file"):
                    listed[str(it["file"])] = it
        except Exception as e:
            print(f"  ! could not read data/flowers.json: {e}", file=sys.stderr)

    items, used = [], set()
    files = sorted(p for p in PHOTOS.iterdir() if p.is_file()) if PHOTOS.exists() else []
    for f in files:
        ext = f.suffix.lower()
        if ext not in IMAGE_EXT | VIDEO_EXT:
            continue
        it = listed.get(f.name)
        if it:
            st = it.get("status") if it.get("status") in ("available", "low", "sold") else "available"
            info = {"name": str(it.get("name") or ""), "price": str(it.get("price") or ""),
                    "note": str(it.get("note") or ""), "status": st}
        else:
            info = parse(f.stem)
        stem = slug(info["name"] or f.stem, used)
        if ext in VIDEO_EXT:
            out_name = stem + ext
            shutil.copyfile(f, MEDIA / out_name)
            kind = "video"
        else:
            out_name = make_image(f, stem)
            kind = "image"
        if not out_name:
            continue
        t = int(it["added"]) // 1000 if it and isinstance(it.get("added"), (int, float)) else git_time(f)
        items.append({**info, "src": "media/" + out_name, "kind": kind, "t": t})
        print(f"  + {f.name} -> {out_name} {info}")

    rank = {"available": 0, "low": 1, "sold": 2}
    items.sort(key=lambda x: (rank[x["status"]], -x["t"]))
    for x in items:
        del x["t"]

    data = json.dumps({"booth": booth, "items": items}, ensure_ascii=False).replace("<", "\\u003c")
    template = (ROOT / "site" / "template.html").read_text(encoding="utf-8")
    html = template.replace("/*DATA*/null", data).replace("{{TITLE}}", escape(booth["name"]))
    (OUT / "index.html").write_text(html, encoding="utf-8")
    (OUT / ".nojekyll").write_text("")
    if (ROOT / "site" / "admin.html").exists():
        shutil.copyfile(ROOT / "site" / "admin.html", OUT / "admin.html")
    print(f"Built {len(items)} item(s) into {OUT}")


def escape(s):
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;").replace("'", "&#39;"))


if __name__ == "__main__":
    main()
