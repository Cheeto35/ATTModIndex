"""Mod pictures: the bot downloads the picture from the submission, makes a 256x256 PNG and keeps it in images/.

Mod Manager shows PNGs only (Tk can't read JPG), and copies in this repo can't be swapped or go missing later.
Needs Pillow (installed by the submit workflow).
"""
import hashlib
import io
import os
import re

SIZE = 256
MAX_DOWNLOAD = 8 * 1024 * 1024
MAX_PIXELS = 40_000_000
FOLDER = "images"
REMOVE_WORDS = ("none", "remove", "delete", "no image", "no picture")

NO_LINK = "there's no picture or link in the Image field"
NOT_PICTURE = "the link isn't a picture (PNG, JPG, GIF or WebP)"
TOO_BIG = "the picture is bigger than 8 MB"
NO_DOWNLOAD = "the picture couldn't be downloaded"


class ImageError(Exception):
    pass


def wants_removal(text):
    return (text or "").strip().lower().strip(".!") in REMOVE_WORDS


def find_url(text):
    """The picture link in an issue field: a pasted or dragged-in image (Markdown or <img>), or a plain link."""
    text = text or ""
    for pattern in (r"!\[[^\]]*\]\((https?://[^)\s]+)", r"<img[^>]+src=[\"'](https?://[^\"']+)",
                    r"(https?://\S+)"):
        m = re.search(pattern, text, re.I)
        if m:
            return m.group(1).rstrip(")>.,")
    return None


def thumbnail(data):
    """Any picture -> a 256x256 PNG (fitted and centred on a clear background)."""
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.seek(0)
            img = img.convert("RGBA")
            img.thumbnail((SIZE, SIZE), Image.LANCZOS)
            square = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
            square.paste(img, ((SIZE - img.width) // 2, (SIZE - img.height) // 2), img)
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ImageError("the picture is too large")
    except Exception:
        raise ImageError(NOT_PICTURE)
    out = io.BytesIO()
    square.save(out, "PNG", optimize=True)
    return out.getvalue()


def file_name(mod_id, png):
    slug = re.sub(r"[^a-z0-9]+", "-", mod_id.lower()).strip("-")[:60]
    return f"{FOLDER}/{slug}-{hashlib.sha256(png).hexdigest()[:10]}.png"


def save(mod_id, data, root="."):
    """Makes the thumbnail and writes it. Returns its path in the repo, e.g. images/you-yourmod-1a2b3c4d5e.png."""
    png = thumbnail(data)
    rel = file_name(mod_id, png)
    os.makedirs(os.path.join(root, FOLDER), exist_ok=True)
    with open(os.path.join(root, rel), "wb") as f:
        f.write(png)
    return rel


def fetch(text, download):
    """Downloads the picture named in the Image field. Raises ImageError with a reason for the issue comment."""
    url = find_url(text)
    if not url:
        raise ImageError(NO_LINK)
    try:
        data = download(url, MAX_DOWNLOAD)
    except Exception:
        raise ImageError(NO_DOWNLOAD)
    if len(data) > MAX_DOWNLOAD:
        raise ImageError(TOO_BIG)
    return data


def delete(rel, root="."):
    """Removes a picture this repo no longer uses (only files inside images/)."""
    if not rel or not re.fullmatch(FOLDER + r"/[a-z0-9-]+\.png", rel):
        return
    try:
        os.remove(os.path.join(root, rel))
    except FileNotFoundError:
        pass
