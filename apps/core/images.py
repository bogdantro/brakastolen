"""Shrinking of oversized photos – used by `manage.py optimize_images` and on every upload."""
import os
import shutil

from PIL import Image, ImageOps

EXTENSIONS = ('.jpg', '.jpeg', '.png', '.webp')
MAX_EDGE = 2000
# Full-screen hero backgrounds get a little more room on large screens
MAX_EDGE_HERO = 2400
# Smaller files are left alone unless they are too big in pixels
MIN_BYTES = 400 * 1024
QUALITY = 80
# WebP effort 0–6: 2 is almost as small as 6 but about 6x faster, which matters
# when a whole gallery is uploaded in one request
WEBP_METHOD = 2


def optimize_image(path, max_edge=MAX_EDGE, backup=None, dry_run=False):
    """Resize and recompress the image at `path` in place, keeping its name and format.
    Returns the new file size (unchanged size = nothing was done).
    With `backup`, the original is copied there before it is replaced."""
    size = os.path.getsize(path)
    with Image.open(path) as image:
        image.load()
        fmt = image.format
        too_large = max(image.size) > max_edge
        # Some browsers show CMYK JPEGs (straight from print software) with wrong colours
        cmyk = image.mode == 'CMYK'
        if size < MIN_BYTES and not too_large and not cmyk:
            return size
        # Bake the camera rotation into the pixels, since the metadata is dropped
        image = ImageOps.exif_transpose(image)
        if too_large:
            image.thumbnail((max_edge, max_edge), Image.LANCZOS)

        tmp = path + '.tmp'
        # iPhones save JPEGs as MPO (a JPEG with an extra embedded image)
        if fmt in ('JPEG', 'MPO'):
            image.convert('RGB').save(tmp, 'JPEG', quality=QUALITY, optimize=True, progressive=True)
        elif fmt == 'WEBP':
            image.save(tmp, 'WEBP', quality=QUALITY, method=6)
        elif fmt == 'PNG':
            image.save(tmp, 'PNG', optimize=True)
        else:
            return size

    new_size = os.path.getsize(tmp)
    # Only keep the result if it is clearly smaller (or had to become RGB)
    keep = new_size < size * 0.9 or cmyk
    if not keep or dry_run:
        os.remove(tmp)
        return new_size if keep else size
    if backup is not None and not os.path.exists(backup):
        os.makedirs(os.path.dirname(backup), exist_ok=True)
        shutil.copy2(path, backup)
    os.replace(tmp, path)
    return new_size


def shrink_upload(upload, max_edge=MAX_EDGE, to_webp=False):
    """Return a smaller copy of a freshly uploaded photo as a ContentFile, or None to keep it.
    With to_webp, every photo becomes WebP (transparency kept). Otherwise photos saved
    as PNG without transparency become JPEG, which is many times smaller."""
    import io
    from django.core.files.base import ContentFile

    upload.seek(0)
    with Image.open(upload) as image:
        image.load()
        fmt = image.format
        transparent = image.mode in ('RGBA', 'LA', 'PA') and image.getchannel('A').getextrema()[0] < 255
        if image.mode == 'P' and 'transparency' in image.info:
            transparent = True
        # A CMYK photo (exported from print software) must become RGB even when it is small,
        # or some browsers show it with wrong colours
        cmyk = image.mode == 'CMYK'
        image = ImageOps.exif_transpose(image)
        if max(image.size) > max_edge:
            image.thumbnail((max_edge, max_edge), Image.LANCZOS)

        out = io.BytesIO()
        stem = os.path.splitext(os.path.basename(upload.name))[0]
        if to_webp:
            if image.mode not in ('RGB', 'RGBA'):
                image = image.convert('RGBA' if transparent else 'RGB')
            image.save(out, 'WEBP', quality=QUALITY, method=WEBP_METHOD)
            name = stem + '.webp'
            upload.seek(0)
            # Always keep the WebP, unless the upload already was a smaller WebP
            if fmt == 'WEBP' and out.tell() >= upload.size:
                return None
            return ContentFile(out.getvalue(), name=name)
        if fmt in ('JPEG', 'MPO') or (fmt in ('PNG', 'WEBP') and not transparent):
            image.convert('RGB').save(out, 'JPEG', quality=QUALITY, optimize=True, progressive=True)
            name = stem + '.jpg'
        elif fmt == 'WEBP':
            image.save(out, 'WEBP', quality=QUALITY, method=WEBP_METHOD)
            name = stem + '.webp'
        elif fmt == 'PNG':
            image.save(out, 'PNG', optimize=True)
            name = stem + '.png'
        else:
            return None
    upload.seek(0)
    if out.tell() >= upload.size * 0.9 and not cmyk:
        return None
    return ContentFile(out.getvalue(), name=name)


# ------------------------------------------------------------------
# Responsive WebP copies of the photos in static/images
# ------------------------------------------------------------------

# Widths of the WebP copies the browser picks from (srcset): a phone takes the 480 or 800 one,
# a laptop the 1200 or 1600 one, only a large sharp screen the 2400 one. A photo is never
# enlarged: it gets the widths below its own, plus one at its own width.
RESPONSIVE_WIDTHS = (480, 800, 1200, 1600, 2400)

# Folders whose pictures are not photos: logos and icons are small already, and share
# images must stay JPEG (LinkedIn and some apps don't show WebP)
RESPONSIVE_SKIP_FOLDERS = ('favicon/', 'logo/', 'og/', 'map/')


def variant_path(path, width):
    """'static/images/hero/hero-1.jpg', 800 -> 'static/images/hero/hero-1-800.webp'."""
    return f'{os.path.splitext(path)[0]}-{width}.webp'


def variant_widths(source_width):
    """2000 -> [480, 800, 1200, 1600, 2000]; 400 -> [400]; 3000 -> [480, ..., 2400]."""
    widths = [w for w in RESPONSIVE_WIDTHS if w < source_width]
    largest = min(source_width, RESPONSIVE_WIDTHS[-1])
    if largest not in widths:
        widths.append(largest)
    return widths


def wants_variants(rel):
    """Whether a file in static/images gets WebP copies. 'hero/hero-1.jpg' -> True,
    'logo/logo.png' -> False, 'hero/hero-1-800.webp' -> False (a copy itself)."""
    rel = rel.replace('\\', '/')
    if not rel.lower().endswith(('.jpg', '.jpeg', '.png')):
        return False
    # The plot map is read by zooming in on the full-size PNG
    return not rel.startswith(RESPONSIVE_SKIP_FOLDERS) and 'tomtekart' not in rel


def is_photo(image):
    """Palette and transparent images are drawings and icons, which WebP photos would blur."""
    return image.mode in ('RGB', 'L', 'CMYK')


def build_variants(path, dry_run=False):
    """Write the missing or outdated WebP copies of the photo at `path`.
    Returns the paths written (or that would be written); [] when all are up to date."""
    source_mtime = os.path.getmtime(path)
    with Image.open(path) as image:
        if not is_photo(image):
            return []
        widths = variant_widths(image.width)
        todo = [w for w in widths
                if not os.path.exists(variant_path(path, w)) or os.path.getmtime(variant_path(path, w)) < source_mtime]
        if not todo or dry_run:
            return [variant_path(path, w) for w in todo]
        image.load()
        image = ImageOps.exif_transpose(image).convert('RGB')
        written = []
        for width in todo:
            target = variant_path(path, width)
            height = round(image.height * width / image.width)
            copy = image if width == image.width else image.resize((width, height), Image.LANCZOS)
            tmp = target + '.tmp'
            # Built once, not during an upload, so the slowest and smallest setting is fine
            copy.save(tmp, 'WEBP', quality=QUALITY, method=6)
            os.replace(tmp, target)
            written.append(target)
    return written


def is_variant(name, names):
    """Whether `name` is one of the WebP copies of another file in the same folder.
    'hero-1-800.webp' with 'hero-1.jpg' beside it -> True; 'hero-4.webp' -> False."""
    stem, ext = os.path.splitext(name)
    base, _, width = stem.rpartition('-')
    if ext.lower() != '.webp' or not width.isdigit():
        return False
    return any(base + source_ext in names for source_ext in ('.jpg', '.jpeg', '.png', '.JPG', '.JPEG', '.PNG'))
