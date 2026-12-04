"""Share images (og:image): a 1200×630 JPEG cut from any photo, made once and kept on disk.

Facebook, LinkedIn and Messenger show a wide 1.91:1 preview. A tall printed ad or a 1.2 MB PNG
is either cropped at random by them or skipped, so each page gets its own small JPEG instead
(JPEG, not WebP: LinkedIn and some apps don't show WebP previews).

    share_image_response(post.image.path)   # in a view: the cached JPEG, made on first request

The file name comes from the source file and its modification time, so a replaced photo gets
a new share image by itself and an unchanged one is never made twice.
"""
import hashlib
import os

from django.conf import settings
from django.http import FileResponse, Http404

from .text import norwegian_slugify

SHARE_WIDTH = 1200
SHARE_HEIGHT = 630
SHARE_QUALITY = 82
SHARE_CACHE_SECONDS = 60 * 60 * 24
SHARE_FOLDER = 'deling'  # under MEDIA_ROOT, served like other uploads
# Crop a little above the middle: skies, headlines and roofs are usually in the upper part
SHARE_CENTERING = (0.5, 0.4)
# Transparent PNGs are laid on the site's page background instead of black
SHARE_BACKGROUND = (0xF3, 0xF6, 0xF7)


def share_image_path(source_path):
    """'/…/media/blog/annonse.png' (changed at 1730000000) -> '/…/media/deling/annonse-1730000000-3f2a9c1b.jpg'."""
    stem = norwegian_slugify(os.path.splitext(os.path.basename(source_path))[0])[:60] or 'bilde'
    mtime = int(os.path.getmtime(source_path))
    # Two folders can hold a file with the same name; the path hash keeps their share images apart
    path_hash = hashlib.md5(str(source_path).encode('utf-8')).hexdigest()[:8]
    return os.path.join(settings.MEDIA_ROOT, SHARE_FOLDER, f'{stem}-{mtime}-{path_hash}.jpg')


def make_share_image(source_path):
    """Write the 1200×630 JPEG for source_path if it isn't there yet, and return its path."""
    from PIL import Image, ImageOps  # only needed the first time a page is shared

    target = share_image_path(source_path)
    if os.path.exists(target):
        return target
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with Image.open(source_path) as image:
        image = ImageOps.exif_transpose(image)
        if image.mode in ('RGBA', 'LA', 'P'):
            image = image.convert('RGBA')
            background = Image.new('RGB', image.size, SHARE_BACKGROUND)
            background.paste(image, mask=image.getchannel('A'))
            image = background
        image = ImageOps.fit(image.convert('RGB'), (SHARE_WIDTH, SHARE_HEIGHT), Image.LANCZOS,
                             centering=SHARE_CENTERING)
        # Written next to the target and moved into place, so a visitor never gets half a file
        tmp = target + '.tmp'
        image.save(tmp, 'JPEG', quality=SHARE_QUALITY, optimize=True, progressive=True)
    os.replace(tmp, target)
    return target


def share_image_response(source_path):
    """The share image as an HTTP response, cached by browsers and apps for a day."""
    if not source_path or not os.path.exists(source_path):
        raise Http404('Bildet finnes ikke.')
    response = FileResponse(open(make_share_image(source_path), 'rb'), content_type='image/jpeg')
    response['Cache-Control'] = f'public, max-age={SHARE_CACHE_SECONDS}'
    return response
