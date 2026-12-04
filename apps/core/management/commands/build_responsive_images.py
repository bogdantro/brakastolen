"""Make smaller WebP copies of the photos in static/images, so a phone downloads a
photo sized for a phone instead of the full 2000-pixel JPEG.

    python manage.py build_responsive_images            # write missing/outdated copies
    python manage.py build_responsive_images --dry-run  # only show what would be written

Each photo gets copies at fixed widths next to it ('hero-1.jpg' -> 'hero-1-480.webp',
'hero-1-800.webp', ...), never larger than the photo itself. The {% responsive_img %} tag
(apps/core/templatetags/images.py) offers the browser the copies that exist and keeps the
JPEG as the fallback, so a photo without copies still shows. Run it again whenever a photo
is added or replaced in static/images (also on the server, before collectstatic): copies
that are newer than their photo are skipped, so running it twice does no harm.
Logos, icons, share images (og/) and the plot map are left alone.
"""
import os

from django.conf import settings
from django.core.management.base import BaseCommand

from apps.core.images import build_variants, wants_variants


class Command(BaseCommand):
    help = 'Write WebP copies at several widths of every photo in static/images.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Only report, change nothing.')

    def handle(self, *args, dry_run=False, **options):
        folder = settings.BASE_DIR / 'static' / 'images'
        photos = written = total_bytes = 0
        for root, _, files in os.walk(folder):
            for name in sorted(files):
                path = os.path.join(root, name)
                rel = os.path.relpath(path, folder)
                if not wants_variants(rel):
                    continue
                try:
                    paths = build_variants(path, dry_run=dry_run)
                except Exception as error:  # a broken file must not stop the rest
                    self.stderr.write(f'Skipped {rel}: {error}')
                    continue
                if not paths:
                    continue
                photos += 1
                written += len(paths)
                for variant in paths:
                    size = 0 if dry_run else os.path.getsize(variant)
                    total_bytes += size
                    size_text = '' if dry_run else f'{size // 1024:>5} KB  '
                    self.stdout.write(f'{size_text}{os.path.relpath(variant, folder)}')
        verb = 'Would write' if dry_run else 'Wrote'
        self.stdout.write(self.style.SUCCESS(
            f'{verb} {written} WebP copies of {photos} photos ({total_bytes / 1e6:.1f} MB). '
            'The rest were already up to date.'
        ))
