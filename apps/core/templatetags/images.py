"""Photos from static/images in the right size for every screen.

    {% load images %}
    {% responsive_img 'images/hero/hero-1.jpg' alt='Flyfoto over Vaset' sizes='100vw' fetchpriority='high' %}
    {% responsive_img photo alt='' sizes='(min-width: 1140px) 50vw, 100vw' class='slide' loading='lazy' data_reveal=True %}

gives a <picture> with the WebP copies that `manage.py build_responsive_images` made
('hero-1-480.webp 480w, hero-1-800.webp 800w, ...') and an <img> of the original JPEG as
the fallback, with its real width and height so the page doesn't jump while it loads.
Without copies it is just the <img>. `sizes` tells the browser how wide the photo is shown
(default: the full screen width); every other keyword becomes an attribute, with _ as -
(data_reveal=True -> data-reveal). Lazy photos also get decoding="async".

{% image_size post.image %} gives width="…" height="…" for an uploaded photo, or nothing.
"""
import logging
import os
from functools import lru_cache

from django import template
from django.conf import settings
from django.contrib.staticfiles import finders
from django.templatetags.static import static
from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe
from PIL import Image

from apps.core.images import variant_path, variant_widths

log = logging.getLogger(__name__)
register = template.Library()


@lru_cache(maxsize=512)
def photo_size(path, mtime):
    """(width, height) of a photo – read once per file version, since `mtime` changes when
    the photo is replaced."""
    with Image.open(path) as image:
        return image.size


def version_url(url, path):
    """Adds ?v=<mtime> so a replaced photo is never shown from an old cache – unless the
    storage already versioned the URL (hashed name or its own ?v=)."""
    return url if '?' in url else f'{url}?v={int(os.path.getmtime(path))}'


@register.simple_tag
def responsive_img(src, alt=None, sizes='100vw', version=False, **attrs):
    if alt is None:
        # Every photo needs a description (or alt='' when it is only decoration)
        if settings.DEBUG:
            raise template.TemplateSyntaxError(f'responsive_img {src!r} is missing alt=…')
        log.warning('responsive_img %s is missing alt text', src)
        alt = ''

    path = finders.find(src)
    width = height = None
    srcset = ''
    if path:
        try:
            width, height = photo_size(path, os.path.getmtime(path))
            # Checked on every render (a few cheap stats), so new copies show up without a restart
            widths = [w for w in variant_widths(width) if os.path.exists(variant_path(path, w))]
        except OSError:  # an unreadable photo still gets its <img>, just without the extras
            log.warning('Could not read %s', src, exc_info=True)
            widths = []
        folder = os.path.dirname(src)
        parts = []
        for w in widths:
            name = f'{folder}/{os.path.basename(variant_path(path, w))}'
            url = static(name)
            parts.append(f'{version_url(url, variant_path(path, w)) if version else url} {w}w')
        srcset = ', '.join(parts)
    else:
        log.warning('responsive_img: %s is not in static/', src)

    url = static(src)
    if version and path:
        url = version_url(url, path)
    if attrs.get('loading') == 'lazy':
        attrs.setdefault('decoding', 'async')
    extra = format_html_join('', ' {}', ((name.replace('_', '-'),) for name, value in attrs.items() if value is True))
    extra += format_html_join('', ' {}="{}"', ((name.replace('_', '-'), value) for name, value in attrs.items()
                                               if value not in (True, False, None, '')))
    size = format_html(' width="{}" height="{}"', width, height) if width else ''
    img = format_html('<img src="{}" alt="{}"{}{}>', url, alt, size, extra)
    if not srcset:
        return img
    return format_html('<picture><source type="image/webp" srcset="{}" sizes="{}">{}</picture>', srcset, sizes, img)


@register.simple_tag
def image_size(image):
    """width="1200" height="800" for an uploaded photo (ImageField), or '' when the file is
    missing or unreadable – so the page reserves the photo's space before it loads."""
    if not image:
        return ''
    try:
        return format_html('width="{}" height="{}"', image.width, image.height)
    except (OSError, ValueError):
        return mark_safe('')
