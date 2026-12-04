"""Responsive photos: the WebP copies (build_responsive_images), the {% responsive_img %} tag
and CMYK uploads becoming RGB.

    python manage.py test apps.core.test_images_responsive
"""
import io
import os
import shutil
import tempfile
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.template import Context, Template, TemplateSyntaxError
from django.test import SimpleTestCase, override_settings
from PIL import Image

from .images import is_variant, shrink_upload, variant_widths
from .templatetags.images import image_size


def save_photo(path, size=(2000, 1333), mode='RGB', fmt='JPEG'):
    """A real photo file on disk, in the folders the code expects."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    Image.new(mode, size, (120, 140, 90) if mode == 'RGB' else 0).save(path, fmt)
    return path


def render(source, **context):
    return Template('{% load images %}' + source).render(Context(context))


class TempStaticMixin:
    """A throwaway project folder with static/images/, used as BASE_DIR and STATICFILES_DIRS."""

    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.base, ignore_errors=True)
        self.static = self.base / 'static'
        self.images = self.static / 'images'
        settings = override_settings(BASE_DIR=self.base, STATICFILES_DIRS=[str(self.static)],
                                     STATICFILES_FINDERS=['django.contrib.staticfiles.finders.FileSystemFinder'])
        settings.enable()
        self.addCleanup(settings.disable)


class BuildResponsiveImagesTests(TempStaticMixin, SimpleTestCase):
    def build(self, *args):
        out = io.StringIO()
        call_command('build_responsive_images', *args, stdout=out)
        return out.getvalue()

    def test_copies_are_written_at_each_width_and_never_larger_than_the_photo(self):
        save_photo(self.images / 'projects' / 'hytte.jpg', size=(1000, 500))
        self.build()
        names = sorted(os.listdir(self.images / 'projects'))
        self.assertEqual(names, ['hytte-1000.webp', 'hytte-480.webp', 'hytte-800.webp', 'hytte.jpg'])
        with Image.open(self.images / 'projects' / 'hytte-1000.webp') as image:
            self.assertEqual((image.format, image.size), ('WEBP', (1000, 500)))
        with Image.open(self.images / 'projects' / 'hytte-480.webp') as image:
            self.assertEqual(image.size, (480, 240))

    def test_a_small_photo_is_never_upscaled(self):
        self.assertEqual(variant_widths(400), [400])
        self.assertEqual(variant_widths(3000), [480, 800, 1200, 1600, 2400])

    def test_running_twice_writes_nothing_the_second_time(self):
        save_photo(self.images / 'hero' / 'hero-1.jpg', size=(900, 600))
        self.build()
        copy = self.images / 'hero' / 'hero-1-480.webp'
        mtime = os.path.getmtime(copy)
        self.assertIn('Wrote 0 WebP copies', self.build())
        self.assertEqual(os.path.getmtime(copy), mtime)

    def test_a_replaced_photo_gets_new_copies(self):
        photo = save_photo(self.images / 'hero' / 'hero-1.jpg', size=(900, 600))
        self.build()
        copy = self.images / 'hero' / 'hero-1-480.webp'
        os.utime(copy, (1, 1))  # the copy is now older than the photo
        self.assertIn('Wrote 1 WebP copies', self.build())
        self.assertGreater(os.path.getmtime(copy), os.path.getmtime(photo) - 1)

    def test_dry_run_writes_nothing(self):
        save_photo(self.images / 'hero' / 'hero-1.jpg', size=(900, 600))
        self.assertIn('Would write 3 WebP copies', self.build('--dry-run'))
        self.assertEqual(os.listdir(self.images / 'hero'), ['hero-1.jpg'])

    def test_logos_share_images_and_drawings_are_left_alone(self):
        save_photo(self.images / 'logo' / 'logo.png', size=(900, 600), fmt='PNG')
        save_photo(self.images / 'og' / 'og-default.jpg', size=(1200, 630))
        save_photo(self.images / 'misc' / 'plan.png', size=(900, 600), mode='P', fmt='PNG')
        self.assertIn('Wrote 0 WebP copies', self.build())


class ResponsiveImgTagTests(TempStaticMixin, SimpleTestCase):
    def test_photo_with_copies_gets_webp_srcset_size_and_alt(self):
        save_photo(self.images / 'hero' / 'hero-1.jpg', size=(1000, 500))
        call_command('build_responsive_images', stdout=io.StringIO())
        html = render("{% responsive_img 'images/hero/hero-1.jpg' alt='Flyfoto over Vaset' fetchpriority='high' %}")
        self.assertIn('<picture><source type="image/webp" srcset="/static/images/hero/hero-1-480.webp 480w, '
                      '/static/images/hero/hero-1-800.webp 800w, /static/images/hero/hero-1-1000.webp 1000w" '
                      'sizes="100vw">', html)
        self.assertIn('<img src="/static/images/hero/hero-1.jpg" alt="Flyfoto over Vaset" width="1000" height="500" '
                      'fetchpriority="high">', html)
        self.assertNotIn('loading=', html)  # the first photo on screen must not wait

    def test_photo_without_copies_is_a_plain_img_with_its_size(self):
        save_photo(self.images / 'misc' / 'kart.jpg', size=(640, 480))
        html = render("{% responsive_img 'images/misc/kart.jpg' alt='Kart' loading='lazy' %}")
        self.assertEqual(html, '<img src="/static/images/misc/kart.jpg" alt="Kart" width="640" height="480" '
                               'loading="lazy" decoding="async">')

    def test_attributes_pass_through_and_alt_is_escaped(self):
        save_photo(self.images / 'misc' / 'a.jpg', size=(100, 50))
        html = render("{% responsive_img 'images/misc/a.jpg' alt=text class='slide is-active' data_reveal=True %}",
                      text='"><script>')
        self.assertIn('alt="&quot;&gt;&lt;script&gt;"', html)
        self.assertIn(' data-reveal class="slide is-active"', html)

    def test_missing_file_still_gives_an_img(self):
        with self.assertLogs('apps.core.templatetags.images', 'WARNING'):
            html = render("{% responsive_img 'images/finnes-ikke.jpg' alt='x' %}")
        self.assertEqual(html, '<img src="/static/images/finnes-ikke.jpg" alt="x">')

    @override_settings(DEBUG=True)
    def test_missing_alt_fails_loudly_while_developing(self):
        with self.assertRaises(TemplateSyntaxError):
            render("{% responsive_img 'images/misc/a.jpg' %}")

    def test_missing_alt_on_the_live_site_is_logged_not_a_crash(self):
        with self.assertLogs('apps.core.templatetags.images', 'WARNING'):
            html = render("{% responsive_img 'images/misc/a.jpg' %}")
        self.assertIn('alt=""', html)

    def test_version_adds_the_file_time_for_replaceable_hero_photos(self):
        photo = save_photo(self.images / 'hero' / 'hero-1.jpg', size=(500, 300))
        html = render("{% responsive_img 'images/hero/hero-1.jpg' alt='x' version=True %}")
        self.assertIn(f'src="/static/images/hero/hero-1.jpg?v={int(os.path.getmtime(photo))}"', html)

    def test_live_site_links_the_hashed_file_names(self):
        save_photo(self.images / 'hero' / 'hero-1.jpg', size=(1000, 500))
        call_command('build_responsive_images', stdout=io.StringIO())
        static_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, static_root, ignore_errors=True)
        storages = {'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
                    'staticfiles': {'BACKEND': 'apps.core.storage.ForgivingManifestStorage'}}
        with override_settings(DEBUG=False, STATIC_ROOT=static_root, STORAGES=storages):
            call_command('collectstatic', interactive=False, verbosity=0)
            html = render("{% responsive_img 'images/hero/hero-1.jpg' alt='x' %}")
        self.assertRegex(html, r'srcset="/static/images/hero/hero-1-480\.[0-9a-f]{12}\.webp 480w')
        self.assertRegex(html, r'src="/static/images/hero/hero-1\.[0-9a-f]{12}\.jpg"')

    def test_hero_folder_does_not_turn_copies_into_slides(self):
        names = ['hero-1.jpg', 'hero-1-800.webp', 'hero-4.webp', 'hero-5-2024.webp']
        self.assertEqual([n for n in names if not is_variant(n, names)], ['hero-1.jpg', 'hero-4.webp', 'hero-5-2024.webp'])


class UploadTests(SimpleTestCase):
    def test_small_cmyk_upload_becomes_rgb(self):
        buffer = io.BytesIO()
        Image.new('CMYK', (40, 30), (0, 50, 100, 0)).save(buffer, 'JPEG')
        upload = SimpleUploadedFile('trykk.jpg', buffer.getvalue(), content_type='image/jpeg')
        smaller = shrink_upload(upload)
        self.assertIsNotNone(smaller)
        with Image.open(smaller) as image:
            self.assertEqual((image.mode, image.format), ('RGB', 'JPEG'))

    def test_small_rgb_upload_is_kept_as_is(self):
        buffer = io.BytesIO()
        # Already saved the way the upload handler would save it, so there is nothing to gain
        Image.effect_noise((40, 30), 60).convert('RGB').save(buffer, 'JPEG', quality=80, optimize=True, progressive=True)
        self.assertIsNone(shrink_upload(SimpleUploadedFile('liten.jpg', buffer.getvalue())))

    def test_image_size_is_empty_for_a_missing_file(self):
        class Missing:
            def __bool__(self):
                return True

            @property
            def width(self):
                raise FileNotFoundError

        self.assertEqual(image_size(Missing()), '')
        self.assertEqual(image_size(None), '')
