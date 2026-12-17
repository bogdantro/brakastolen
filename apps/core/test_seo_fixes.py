"""Tests for the SEO fixes of 04.12.2026: llms files, structured data, news dates, share images,
redirects, titles and breadcrumbs.

    python manage.py test apps.core.test_seo_fixes
"""
import html
import importlib
import io
import json
import os
import re
import shutil
import tempfile
from datetime import datetime
from zoneinfo import ZoneInfo

from django.apps import apps as django_apps
from django.contrib.staticfiles import finders
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from apps.blog.models import Blog

from .llms import MainText
from .models import Plot
from .seo import BUSINESS, FAQ
from .sitemaps import PUBLIC_PAGES
from .templatetags.seo import plain

MEDIA_ROOT = tempfile.mkdtemp()
OSLO = ZoneInfo('Europe/Oslo')

# Every old WordPress URL and where it must land – in one hop, with or without the last slash
OLD_URLS = {
    '/oversiktskart/': '/tomter/',
    '/vare-finn-annonser/': '/tomter/',
    '/personvernerklaering/': '/personvern/',
    '/reguleringsplan-vedtatt/': '/tomter/',
    '/skogsavvirkning-pabegynt/': '/nyheter/',
    '/baerar-i-ar/': '/nyheter/',
    '/category/ukategorisert/': '/nyheter/',
    '/author/webmaster/': '/nyheter/',
    '/feed/': '/nyheter/',
    '/classic-help-center/': '/',
    '/page-404-custom/': '/',
    '/page_category/classic/': '/',
    '/portfolio/centered-gallery/': '/hytter/',
}


def png_file(name='annonse.png', size=(300, 420)):
    """A real tall, transparent PNG – like the printed ads used as news images."""
    buffer = io.BytesIO()
    Image.new('RGBA', size, (20, 60, 60, 200)).save(buffer, 'PNG')
    return SimpleUploadedFile(name, buffer.getvalue(), content_type='image/png')


def make_post(**kwargs):
    defaults = {'title': 'Nye tomter i Ulven hyttegrend', 'excerpt': 'Kort ingress.',
                'text': '<p>Tekst om tomtene på Vaset.</p>'}
    defaults.update(kwargs)
    return Blog.objects.create(**defaults)


def make_plot(number='21', **kwargs):
    defaults = {'status': 'available', 'area_m2': 1400, 'price': 950000, 'altitude': 960}
    defaults.update(kwargs)
    return Plot.objects.create(number=number, **defaults)


def json_ld_nodes(page_html):
    blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', page_html, re.S)
    return [node for block in blocks for node in json.loads(block)['@graph']]


def meta_content(page_html, attribute, name):
    match = re.search(rf'<meta {attribute}="{re.escape(name)}" content="([^"]*)"', page_html)
    return html.unescape(match.group(1)) if match else None


@override_settings(MEDIA_ROOT=MEDIA_ROOT, ZAPIER_WEBHOOK_URL='')
class SeoFixTestCase(TestCase):
    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(MEDIA_ROOT, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        cache.clear()  # llms-full.txt is cached for an hour

    def page(self, path):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, path)
        return response.content.decode()


class LlmsTests(SeoFixTestCase):
    def test_void_input_does_not_hide_the_rest_of_the_page(self):
        parser = MainText()
        parser.feed('<main><p>Før</p><input type="text"><img src="x.jpg"><br><p>Etter</p></main>')
        self.assertIn('Etter', parser.lines)

    def test_llms_full_keeps_the_text_after_the_plot_picker(self):
        make_plot()
        text = self.client.get('/llms-full.txt').content.decode()
        self.assertIn(FAQ[-1]['question'], text)  # homepage FAQ, below the picker
        self.assertIn('Slik kjøper du hyttetomt på Brakastølen', text)  # /tomter/, below the picker
        self.assertIn('Eller ta kontakt direkte', text)  # /kontakt/ contact details
        self.assertIn(BUSINESS['contact_name'], text)

    def test_llms_full_leaves_out_the_breadcrumbs(self):
        text = self.client.get('/llms-full.txt').content.decode()
        self.assertNotIn('- Hjem\n', text)

    def test_llms_txt_has_proper_page_names_and_every_available_plot(self):
        plot = make_plot('21', street='Brakastøllie')
        make_plot('22', status='sold')
        text = self.client.get('/llms.txt').content.decode()
        self.assertIn('[Om Vaset](', text)
        self.assertNotIn('Om vaset', text)
        self.assertIn('[Hyttetomt 21](', text)
        self.assertIn('1 400 m², ca. 960 moh., 950 000 kr, Brakastøllie', text)
        self.assertNotIn('[Hyttetomt 22](', text)
        self.assertIn('## Slik kjøper du tomt', text)
        self.assertIn(f'tomter/{plot.number}', text)


class PlainTextTests(SeoFixTestCase):
    def test_blocks_get_spaces_and_entities_are_unescaped(self):
        text = plain('<h2>Hytteleverandører</h2><ul><li>Tinde Hytter</li></ul><p>Slidre Bygg &amp; Prosjektering<br>Valdres</p>')
        self.assertEqual(text, 'Hytteleverandører Tinde Hytter Slidre Bygg & Prosjektering Valdres')

    def test_article_body_has_spaces_and_no_escaped_ampersand(self):
        post = make_post(text='<h2>Hytteleverandører</h2><ul><li>Tinde Hytter</li><li>Slidre Bygg &amp; Prosjektering</li></ul>')
        nodes = json_ld_nodes(self.page(post.get_absolute_url()))
        article = next(n for n in nodes if n.get('@type') == 'BlogPosting')
        self.assertIn('Hytteleverandører Tinde Hytter', article['articleBody'])
        self.assertIn('Slidre Bygg & Prosjektering', article['articleBody'])
        self.assertNotIn('&amp;', article['articleBody'])
        self.assertEqual(article['wordCount'], 7)


class NewsDateTests(SeoFixTestCase):
    def migrate_dates(self):
        migration = importlib.import_module('apps.blog.migrations.0002_blog_published_at')
        migration.set_publishing_dates(django_apps, None)

    def test_migration_gives_old_posts_their_real_dates(self):
        ulven = make_post(pk=1, title='Ulven hyttegrend')
        partners = make_post(pk=2, title='Våre samarbeidspartnere på Brakastølen')
        campaign = make_post(pk=3, title='Kampanje: to gratis el-sykler med hyttetomta', is_published=False)
        other = make_post(pk=7, title='Noe annet')
        self.migrate_dates()
        for post, date in [(ulven, datetime(2022, 2, 1)), (partners, datetime(2023, 7, 1)), (campaign, datetime(2024, 7, 5))]:
            post.refresh_from_db()
            self.assertEqual(post.published_at.astimezone(OSLO).date(), date.date())
        other.refresh_from_db()
        self.assertEqual(other.published_at, other.created_at)
        ulven.refresh_from_db()
        self.assertTrue(110 <= len(ulven.meta_description) <= 155)

    def test_migration_leaves_a_post_alone_when_the_title_does_not_match(self):
        post = make_post(pk=1, title='En helt annen nyhet')
        self.migrate_dates()
        post.refresh_from_db()
        self.assertEqual(post.published_at, post.created_at)

    def test_post_page_and_list_show_the_published_date(self):
        post = make_post(published_at=datetime(2022, 2, 1, 12, tzinfo=OSLO))
        for path in [post.get_absolute_url(), reverse('nyheter'), '/']:
            with self.subTest(path=path):
                page_html = self.page(path)
                self.assertIn('<time datetime="2022-02-01">1. februar 2022</time>', page_html)
        article = next(n for n in json_ld_nodes(self.page(post.get_absolute_url())) if n.get('@type') == 'BlogPosting')
        self.assertTrue(article['datePublished'].startswith('2022-02-01'))

    def test_news_are_ordered_by_published_date(self):
        make_post(title='Eldre nyhet', published_at=datetime(2022, 2, 1, tzinfo=OSLO))
        make_post(title='Nyere nyhet', published_at=datetime(2023, 7, 1, tzinfo=OSLO))
        page_html = self.page(reverse('nyheter'))
        self.assertLess(page_html.index('Nyere nyhet'), page_html.index('Eldre nyhet'))

    def test_dashboard_form_takes_a_publishing_date(self):
        from apps.dashboard.forms import BlogForm
        form = BlogForm(data={'title': 'Ny nyhet', 'text': '<p>Tekst</p>', 'published_at': '2022-02-01T12:00'})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['published_at'].astimezone(OSLO).date(), datetime(2022, 2, 1).date())


class StructuredDataTests(SeoFixTestCase):
    def test_faq_schema_matches_the_visible_questions(self):
        for path in ['/', reverse('tomter')]:
            with self.subTest(path=path):
                page_html = self.page(path)
                faq_nodes = [n for n in json_ld_nodes(page_html) if n.get('@type') == 'FAQPage']
                self.assertEqual(len(faq_nodes), 1)
                self.assertEqual(len(faq_nodes[0]['mainEntity']), page_html.count('<details'))

    def test_faq_answers_read_phone_and_email_from_business(self):
        answers = ' '.join(item['answer'] for item in FAQ)
        self.assertIn(BUSINESS['phone_display'], answers)
        self.assertIn(BUSINESS['email'], answers)

    def test_company_has_no_coordinates_and_the_place_has(self):
        nodes = json_ld_nodes(self.page('/'))
        company = next(n for n in nodes if n.get('@type') == 'Organization')
        place = next(n for n in nodes if n.get('@type') == 'Place')
        self.assertNotIn('geo', company)
        self.assertNotIn('hasMap', company)
        self.assertEqual(company['address']['addressLocality'], BUSINESS['city'])
        self.assertEqual(company['location'], {'@id': place['@id']})
        self.assertIn('geo', place)
        self.assertTrue(place['@id'].endswith('/#place'))

    def test_logo_is_a_dark_square_image_google_can_show(self):
        company = next(n for n in json_ld_nodes(self.page('/')) if n.get('@type') == 'Organization')
        self.assertIn('logo-schema.png', company['logo']['url'])
        with Image.open(finders.find('images/logo/logo-schema.png')) as logo:
            self.assertEqual(logo.size[0], logo.size[1])
            self.assertGreaterEqual(logo.size[0], 112)
            self.assertEqual(logo.mode, 'RGB')  # a solid background, not see-through

    def test_plots_for_sale_are_products_and_places_not_accommodation(self):
        make_plot('21')
        page_html = self.page(reverse('tomter'))
        self.assertNotIn('Accommodation', page_html)
        catalog = next(n for n in json_ld_nodes(page_html) if n.get('@type') == 'OfferCatalog')
        offer = catalog['itemListElement'][0]
        self.assertEqual(offer['itemOffered']['@type'], ['Product', 'Place'])
        self.assertEqual(offer['itemOffered']['name'], 'Hyttetomt 21')
        self.assertEqual(offer['itemOffered']['category'], 'Hyttetomt')
        area = offer['itemOffered']['additionalProperty'][0]
        self.assertEqual((area['name'], area['value'], area['unitCode']), ('Tomteareal', 1400, 'MTK'))
        self.assertEqual((offer['price'], offer['priceCurrency']), (950000, 'NOK'))
        self.assertEqual(offer['availability'], 'https://schema.org/InStock')

    def test_sold_plot_offer_is_sold_out(self):
        from .seo import plot_offer_schema
        offer = plot_offer_schema(make_plot('30', status='sold'))
        self.assertEqual(offer['availability'], 'https://schema.org/SoldOut')
        self.assertNotIn('price', offer)

    def test_plain_pages_have_a_web_page_node(self):
        for name in ['hytter', 'om_vaset', 'aktiviteter', 'personvern']:
            with self.subTest(page=name):
                types = [n.get('@type') for n in json_ld_nodes(self.page(reverse(name)))]
                self.assertIn('WebPage', types)


class ShareImageTests(SeoFixTestCase):
    def test_share_image_is_a_cached_1200x630_jpeg(self):
        post = make_post(image=png_file())
        url = reverse('nyhet_share_image', args=[post.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'image/jpeg')
        self.assertEqual(response['Cache-Control'], 'public, max-age=86400')
        with Image.open(io.BytesIO(b''.join(response.streaming_content))) as image:
            self.assertEqual((image.format, image.size), ('JPEG', (1200, 630)))
        folder = os.path.join(MEDIA_ROOT, 'deling')
        made = os.listdir(folder)
        self.client.get(url)
        self.assertEqual(os.listdir(folder), made)  # made once, then served from disk

    def test_post_page_shares_the_share_image_with_its_size(self):
        post = make_post(image=png_file())
        page_html = self.page(post.get_absolute_url())
        image = meta_content(page_html, 'property', 'og:image')
        self.assertTrue(image.endswith(reverse('nyhet_share_image', args=[post.pk])))
        self.assertEqual(meta_content(page_html, 'property', 'og:image:width'), '1200')
        self.assertEqual(meta_content(page_html, 'property', 'og:image:height'), '630')
        self.assertEqual(meta_content(page_html, 'name', 'twitter:image'), image)
        self.assertIsNotNone(meta_content(page_html, 'property', 'article:published_time'))

    def test_draft_and_post_without_image_have_no_share_image(self):
        draft = make_post(image=png_file(), is_published=False)
        bare = make_post()
        self.assertEqual(self.client.get(reverse('nyhet_share_image', args=[draft.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('nyhet_share_image', args=[bare.pk])).status_code, 404)

    def test_every_page_has_a_twitter_image(self):
        for name in PUBLIC_PAGES:
            with self.subTest(page=name):
                self.assertTrue(meta_content(self.page(reverse(name)), 'name', 'twitter:image'))


class RedirectFixTests(SeoFixTestCase):
    def test_old_urls_land_on_the_right_page_in_one_permanent_redirect(self):
        for old, new in OLD_URLS.items():
            for url in {old, old.rstrip('/')}:
                with self.subTest(url=url):
                    response = self.client.get(url)
                    self.assertEqual(response.status_code, 301)
                    self.assertEqual(response['Location'], new)
                    self.assertEqual(self.client.get(new).status_code, 200)

    def test_old_wordpress_files_are_gone(self):
        response = self.client.get('/wp-content/uploads/2024/07/Brakastolen-annonse.png')
        self.assertEqual(response.status_code, 410)


class TitleAndBreadcrumbTests(SeoFixTestCase):
    def test_every_page_has_a_title_and_description_of_the_right_length(self):
        post = make_post(title='Våre samarbeidspartnere på Brakastølen', excerpt='Kort.',
                         text='<p>' + 'Hytteleverandører og samarbeidspartnere på Vaset. ' * 6 + '</p>')
        for path in [reverse(name) for name in PUBLIC_PAGES] + [post.get_absolute_url()]:
            with self.subTest(path=path):
                page_html = self.page(path)
                title = html.unescape(re.search(r'<title>(.*?)</title>', page_html, re.S).group(1))
                description = meta_content(page_html, 'name', 'description')
                self.assertTrue(30 <= len(title) <= 60, f'{len(title)}: {title}')
                self.assertTrue(110 <= len(description) <= 160, f'{len(description)}: {description}')

    def test_news_title_names_the_brand_only_once(self):
        post = make_post(title='Våre samarbeidspartnere på Brakastølen')
        title = html.unescape(re.search(r'<title>(.*?)</title>', self.page(post.get_absolute_url())).group(1))
        self.assertEqual(title, 'Våre samarbeidspartnere på Brakastølen')

    def test_subpages_show_breadcrumbs_matching_the_structured_data(self):
        for name in PUBLIC_PAGES:
            if name == 'hjemme':
                continue
            with self.subTest(page=name):
                page_html = self.page(reverse(name))
                crumbs = re.search(r'<nav class="breadcrumbs".*?</nav>', page_html, re.S)
                self.assertIsNotNone(crumbs)
                current = html.unescape(re.search(r'aria-current="page">(.*?)<', crumbs.group(0)).group(1))
                trail = next(n for n in json_ld_nodes(page_html) if n.get('@type') == 'BreadcrumbList')
                self.assertEqual(trail['itemListElement'][-1]['name'], current)
        self.assertNotIn('class="breadcrumbs"', self.page('/'))

    def test_news_post_breadcrumbs_go_through_the_news_list(self):
        post = make_post()
        crumbs = re.search(r'<nav class="breadcrumbs".*?</nav>', self.page(post.get_absolute_url()), re.S).group(0)
        self.assertIn(f'href="{reverse("nyheter")}"', crumbs)
        self.assertIn(post.title, crumbs)

    def test_sitemap_dates_only_the_pages_built_from_the_database(self):
        make_plot()
        xml = self.client.get('/sitemap.xml').content.decode()
        tomter = re.search(r'<url><loc>[^<]*/tomter/</loc>(.*?)</url>', xml, re.S).group(1)
        om_vaset = re.search(r'<url><loc>[^<]*/om-vaset/</loc>(.*?)</url>', xml, re.S).group(1)
        self.assertIn('<lastmod>', tomter)
        self.assertNotIn('<lastmod>', om_vaset)

    def test_home_heading_names_hyttetomter_and_the_place(self):
        page_html = self.page('/')
        h1 = re.search(r'<h1>(.*?)</h1>', page_html, re.S).group(1)
        self.assertEqual(' '.join(re.sub(r'<[^>]+>', '', h1).split()), 'Stort utvalg av hyttetomter på Vaset i Valdres.')
        self.assertIn('til salgs', page_html)
