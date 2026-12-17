"""Tests for the local SEO work of 17.12.2026 (docs/seo-plan-brakastolen.pdf): local words on every
page, the page «Hyttetomter i Valdres», driving times, the total price, cabins for sale, plot photos.

    python manage.py test apps.core.test_local_seo
"""
import html
import io
import json
import re
import shutil
import tempfile

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from .models import CostItem, FinnAd, Plot
from .seo import BUSINESS, faq_items, price_example

MEDIA_ROOT = tempfile.mkdtemp()

# Page -> (title, main heading) as decided in the plan, section 4 and 5
PAGES = {
    'hjemme': ('Hyttetomter på Vaset i Valdres – sol og utsikt | Brakastølen', 'Stort utvalg av hyttetomter på Vaset i Valdres.'),
    'tomter': ('Hyttetomter til salgs på Vaset i Valdres | Brakastølen', 'Hyttetomter til salgs på Vaset i Valdres'),
    'hyttetomter_valdres': ('Hyttetomter i Valdres – pris og gode råd | Brakastølen', 'Hyttetomter i Valdres'),
    'hytter': ('Nøkkelferdige hytter på Vaset i Valdres | Brakastølen', 'Nøkkelferdige hytter på Vaset i Valdres'),
    'om_vaset': ('Vaset i Valdres – hytteliv ved Panoramavegen | Brakastølen', 'Vaset i Valdres'),
    'aktiviteter': ('Alpint, langrenn og sykkel på Vaset i Valdres | Brakastølen', 'Aktiviteter på Vaset i Valdres'),
    'om_oss': ('Om oss – utbygger av hyttefeltet på Vaset | Brakastølen', 'Grunneier og utbygger på Vaset i Valdres'),
    'nyheter': ('Nyheter om hyttetomtene på Vaset i Valdres | Brakastølen', 'Nytt fra Brakastølen på Vaset'),
    'kontakt': ('Kontakt – visning av hyttetomter på Vaset | Brakastølen', 'Visning og prospekt på Brakastølen, Vaset'),
}

# Page -> texts that must be on it
LOCAL_TEXTS = {
    'hjemme': [
        'Brakastølen på Vaset · Vestre Slidre i Valdres',
        'Høyt og fritt ved Panoramavegen på Vaset',
        'Det er ca. 5 km til butikk på Vaset, og rundt en halv time å kjøre til Fagernes.',
        'til Vaset skiheiser er det ca. 7 km fra Brakastølen',
        'sykle rundt Vasetvatnet, følge Mjølkevegen',
        'Nøkkelferdige hytter på Vaset',
        'Hytteleverandører på Brakastølen',
        'Aktiviteter på Vaset hele året',
        'Spørsmål og svar om Brakastølen',
    ],
    'tomter': [
        'Brakastølen i Vestre Slidre har spektakulær utsikt i 180 grader',
        'Velg hyttetomt – bygg som du vil',
        'Slik kjøper du hyttetomt på Brakastølen',
        'Hyttefelt ved Panoramavegen i Vestre Slidre',
        'Fra Brakastølen er det ca. 5 km til Joker Vaset og ca. 7 km til Vaset skiheiser.',
        'Til Fagernes kjører du på rundt en halv time, og til Beitostølen og Hemsedal på rundt en time.',
        'Fra Oslo tar turen litt over tre timer.',
        'Hva koster det å kjøpe hyttetomt på Vaset?',
        'Spørsmål om hyttetomtene på Vaset',
        'offentlig vann og avløp',
    ],
    'hytter': [
        'Hytter skreddersydd for din familie.',
        'Bygge hytte på Vaset: nøkkelferdig eller egne tegninger',
        'Slik bygger vi hytta di på Brakastølen',
        'Tinde Hytter på Brakastølen',
        'Leve Hytter på Brakastølen',
    ],
    'om_vaset': [
        'høyt og fritt i Vestre Slidre, ved Panoramavegen mot Hemsedal, med utsyn mot Jotunheimen',
        'Veien til Vaset fra Oslo, Fagernes og Hemsedal',
        'Fra Oslo følger du E16 til Valdres og tar av mot Vaset på Panoramavegen.',
        'Butikker, servering og turmål på Vaset',
        'På Vaset finner du Joker Vaset og Intersport Vaset.',
        'Gomobu Fjellstue, Sekskanten Kro og Pub og Vasetstølen',
        'Vasetvatnet og Synet',
        'en tur på ca. 11 km',
        'Vaset kort fortalt',
        '2960 Røn',
        'Syndin',
        'Stølsvidda',
    ],
    'aktiviteter': [
        'Vinter og sommer på Vaset',
        'Alpint i Vaset skiheiser',
        'Langrenn på Vaset og ved Gomobu',
        'Synet (Syni) på 1137 moh.',
        'Sykkel på Vaset og Mjølkevegen',
        'Fotturer og fiske rundt Vaset',
        '20 vann og ti elver',
        'Skiføre og webkamera på Vaset',
        'Hyttetomt midt i fjellet på Vaset',
    ],
    'om_oss': ['Om Brakastølen og Tranberg Utvikling', 'Samarbeidspartnere på Brakastølen'],
    'kontakt': [
        'Finn frem til Brakastølen',
        'Brakastølvegen, 2960 Røn – på Vaset i Vestre Slidre.',
        'Fra Fagernes kjører du E16 og Panoramavegen, rundt en halv time.',
    ],
    'nyheter': ['Siste nytt fra Brakastølen på Vaset i Valdres – hyttegrender, tomter og fremdrift.'],
    'hyttetomter_valdres': [
        'Valdres strekker seg fra skogsåsene i sør til Jotunheimen i nord',
        'Hva bør du sjekke før du kjøper hyttetomt?',
        'Hva koster en hyttetomt i Valdres?',
        'Hyttetomter på Vaset i Vestre Slidre',
        'Ledige hyttetomter akkurat nå',
    ],
}


def make_plot(number='21', **kwargs):
    defaults = {'status': 'available', 'area_m2': 1400, 'price': 950000, 'altitude': 960, 'street': 'Brakastøllie'}
    defaults.update(kwargs)
    return Plot.objects.create(number=number, **defaults)


def make_costs():
    CostItem.objects.create(label='Anleggsbidrag strøm', amount=45000, order=1)
    CostItem.objects.create(label='Kart, vei og løyper', amount=45000, order=2)
    CostItem.objects.create(label='Dokumentavgift', percent='2.5', order=3)


def photo_file(name='utsikt.jpg', size=(2600, 1800)):
    buffer = io.BytesIO()
    Image.effect_noise(size, 60).convert('RGB').save(buffer, 'JPEG', quality=95)
    return SimpleUploadedFile(name, buffer.getvalue(), content_type='image/jpeg')


def visible_text(page_html):
    """The page's readable text on one line, without tags, scripts or double spaces."""
    body = re.sub(r'<(script|style)\b.*?</\1>', ' ', page_html, flags=re.S)
    text = html.unescape(re.sub(r'<[^>]+>', ' ', body)).replace('\xa0', ' ')
    return re.sub(r'\s+([.,:;)])', r'\1', ' '.join(text.split()))


def json_ld_nodes(page_html):
    blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', page_html, re.S)
    return [node for block in blocks for node in json.loads(block)['@graph']]


@override_settings(MEDIA_ROOT=MEDIA_ROOT, ZAPIER_WEBHOOK_URL='')
class LocalSeoTestCase(TestCase):
    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(MEDIA_ROOT, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        cache.clear()

    def page(self, path):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, path)
        return response.content.decode()


# ------------------------------------------------------------------
# Shared facts: driving times, total price, questions, the address
# ------------------------------------------------------------------

class SharedFactsTests(LocalSeoTestCase):
    def test_price_example_is_worked_out_from_the_costs_in_the_dashboard(self):
        make_costs()
        example = {key: value.replace('\xa0', ' ') for key, value in price_example().items()}
        self.assertEqual((example['price'], example['fixed'], example['total']), ('900 000 kr', '90 000 kr', '1 012 500 kr'))
        self.assertEqual(example['percent'], '2,5 % dokumentavgift')
        CostItem.objects.filter(amount=45000).first().delete()
        self.assertEqual(price_example()['total'], '967\xa0500\xa0kr')  # never broken over two lines

    def test_a_zero_percent_cost_is_left_out_of_the_example(self):
        make_costs()
        CostItem.objects.create(label='Megler', percent='0', order=4)
        self.assertNotIn('megler', price_example()['percent'])
        CostItem.objects.filter(percent__gt=0).delete()
        self.assertIsNone(price_example())

    def test_no_costs_gives_no_price_example_and_no_question_about_it(self):
        self.assertIsNone(price_example())
        self.assertNotIn('til sammen', ' '.join(item['answer'] for item in faq_items()))
        self.assertNotIn('Hva koster det å kjøpe hyttetomt på Vaset?', self.page(reverse('hytter')))

    def test_questions_cover_total_price_water_and_driving_time(self):
        make_costs()
        answers = ' '.join(item['answer'] for item in faq_items()).replace('\xa0', ' ')
        self.assertIn('1 012 500 kr', answers)
        self.assertIn('offentlig vann og avløp', answers)
        self.assertIn('rundt en halv time', answers)
        self.assertIn('litt over tre timer', answers)

    def test_plots_page_shows_only_the_questions_about_plots(self):
        make_costs()
        text = visible_text(self.page(reverse('tomter')))
        self.assertIn('Er det vann og avløp på tomtene?', text)
        self.assertNotIn('Hva kan man gjøre på Vaset?', text)

    def test_the_default_address_is_the_one_google_should_see(self):
        source = (settings.BASE_DIR / 'config' / 'settings.py').read_text(encoding='utf-8')
        example = (settings.BASE_DIR / '.env.example').read_text(encoding='utf-8')
        self.assertIn("env('SITE_URL', 'https://www.brakastolen.no')", source)
        self.assertIn('\nSITE_URL=https://www.brakastolen.no\n', example)

    def test_llms_txt_has_the_driving_times_and_the_cabin_areas_address(self):
        text = self.client.get('/llms.txt').content.decode()
        self.assertIn('Brakastølvegen, 2960 Røn', text)
        self.assertIn('Beitostølen rundt en time', text)
        self.assertIn(reverse('hyttetomter_valdres'), text)


# ------------------------------------------------------------------
# The words on each page
# ------------------------------------------------------------------

class PageWordsTests(LocalSeoTestCase):
    def setUp(self):
        super().setUp()
        make_costs()
        make_plot()

    def test_titles_and_main_headings(self):
        for name, (title, heading) in PAGES.items():
            with self.subTest(page=name):
                page_html = self.page(reverse(name))
                self.assertEqual(html.unescape(re.search(r'<title>(.*?)</title>', page_html).group(1)), title)
                headings = re.findall(r'<h1[^>]*>(.*?)</h1>', page_html, re.S)
                self.assertEqual([visible_text(h) for h in headings], [heading])

    def test_titles_and_descriptions_have_the_right_length_and_are_unique(self):
        seen = set()
        for name in PAGES:
            with self.subTest(page=name):
                page_html = self.page(reverse(name))
                title = html.unescape(re.search(r'<title>(.*?)</title>', page_html).group(1))
                description = html.unescape(re.search(r'<meta name="description" content="([^"]*)"', page_html).group(1))
                self.assertTrue(50 <= len(title) <= 60, f'{len(title)}: {title}')
                self.assertTrue(120 <= len(description) <= 155, f'{len(description)}: {description}')
                self.assertNotIn(title, seen)
                self.assertNotIn(description, seen)
                seen |= {title, description}

    def test_local_words_are_in_the_text(self):
        for name, texts in LOCAL_TEXTS.items():
            text = visible_text(self.page(reverse(name)))
            for expected in texts:
                with self.subTest(page=name, text=expected):
                    self.assertIn(expected, text)

    def test_price_example_is_on_the_plots_page(self):
        text = visible_text(self.page(reverse('tomter')))
        self.assertIn('For en tomt til 900 000 kr blir det 1 012 500 kr til sammen', text)

    def test_menu_and_footer_on_every_page(self):
        for name in PAGES:
            with self.subTest(page=name):
                page_html = self.page(reverse(name))
                nav = re.search(r'<nav class="nav".*?</nav>', page_html, re.S).group(0)
                footer = visible_text(re.search(r'<footer.*?</footer>', page_html, re.S).group(0))
                self.assertIn('>Hyttetomter</a>', nav)
                self.assertIn('Tranbergvegen 31', footer)
                self.assertIn('Brakastølvegen, 2960 Røn', footer)
                self.assertIn('Vaset i Vestre Slidre, Valdres', footer)
                self.assertIn('Hyttetomter i Valdres', footer)

    def test_snow_and_webcam_links(self):
        page_html = self.page(reverse('aktiviteter'))
        for url in ['https://vasetloypene.no/', 'https://sporet.no/', 'https://gomobu.no/webkamera/']:
            self.assertIn(f'href="{url}"', page_html)


# ------------------------------------------------------------------
# Hyttetomter i Valdres
# ------------------------------------------------------------------

class ValdresPageTests(LocalSeoTestCase):
    url = '/hyttetomter-valdres/'

    def test_lists_the_available_plots_only_with_links(self):
        make_plot('21')
        make_plot('22', status='sold')
        make_plot('23', status='reserved')
        page_html = self.page(self.url)
        self.assertIn('href="/tomter/21/"', page_html)
        self.assertNotIn('href="/tomter/22/"', page_html)
        self.assertNotIn('href="/tomter/23/"', page_html)
        self.assertIn('href="/tomter/#tomtevelger"', page_html)

    def test_works_without_any_plots_or_costs(self):
        text = visible_text(self.page(self.url))
        self.assertIn('Ta kontakt', text)
        self.assertNotIn('None', text)

    def test_is_in_the_sitemap_and_the_ai_files_and_linked_from_other_pages(self):
        make_plot()
        self.assertIn(f'{self.url}</loc><lastmod>', self.client.get('/sitemap.xml').content.decode())
        self.assertIn(self.url, self.client.get('/llms-full.txt').content.decode())
        for name in ['hjemme', 'tomter', 'om_vaset']:
            main = re.search(r'<main.*?</main>', self.page(reverse(name)), re.S).group(0)
            self.assertIn(f'href="{self.url}"', main, name)


# ------------------------------------------------------------------
# Hytter: cabins for sale
# ------------------------------------------------------------------

class CabinsForSaleTests(LocalSeoTestCase):
    def test_active_cabin_ads_are_shown_and_plot_ads_are_not(self):
        FinnAd.objects.all().delete()
        FinnAd.objects.create(title='Hytte «Nordlys»', url='https://www.finn.no/1', category='cabin', price=4223000)
        FinnAd.objects.create(title='Solgt hytte', url='https://www.finn.no/2', category='cabin', is_active=False)
        FinnAd.objects.create(title='Bare en tomt', url='https://www.finn.no/3', category='plot')
        text = visible_text(self.page(reverse('hytter')))
        self.assertIn('Hytter til salgs på Vaset', text)
        self.assertIn('Her er hyttene som ligger ute for salg med tomt på Brakastølen akkurat nå.', text)
        self.assertIn('Hytte «Nordlys»', text)
        self.assertIn('4 223 000 kr', text)
        self.assertNotIn('Solgt hytte', text)
        self.assertNotIn('Bare en tomt', text)

    def test_section_is_hidden_when_no_cabin_is_for_sale(self):
        FinnAd.objects.all().delete()
        self.assertNotIn('Hytter til salgs på Vaset', self.page(reverse('hytter')))


# ------------------------------------------------------------------
# Each plot: heading, its own text and photo
# ------------------------------------------------------------------

class PlotPageTests(LocalSeoTestCase):
    def test_heading_and_own_paragraph(self):
        plot = make_plot(view_direction='Sørvest mot Jotunheimen')
        page_html = self.page(plot.get_absolute_url())
        self.assertIn('<h1>Tomt 21 – hyttetomt på Vaset i Valdres</h1>', page_html)
        text = visible_text(page_html)
        self.assertIn('Tomt 21 er en hyttetomt på 1 400 m² ved Brakastøllie på Brakastølen, ca. 960 moh. '
                      'Tomten har utsikt sørvest mot Jotunheimen. Feltet ligger på Vaset i Vestre Slidre, ca. 5 km fra butikk og '
                      'rundt en halv times kjøring fra Fagernes.', text)

    def test_paragraph_reads_well_without_size_street_and_height(self):
        plot = make_plot('T10', area_m2=None, altitude=None, street='')
        text = visible_text(self.page(plot.get_absolute_url()))
        self.assertIn('Tomt T10 er en hyttetomt på Brakastølen. Feltet ligger', text)

    def test_any_way_of_typing_the_view_gives_a_proper_sentence(self):
        from .views import plot_page_intro
        for typed, sentence in [
            ('Sørvest mot Jotunheimen', 'Tomten har utsikt sørvest mot Jotunheimen.'),
            ('Nord', 'Tomten har utsikt nord.'),
            ('Utsikt mot sør', 'Tomten har utsikt mot sør.'),
            ('Sørlig utsikt', 'Utsikt: Sørlig utsikt.'),
            ('Nordfjellet og Syndin', 'Utsikt: Nordfjellet og Syndin.'),
            ('180 grader utsikt', 'Utsikt: 180 grader utsikt.'),
        ]:
            with self.subTest(view=typed):
                self.assertIn(sentence, plot_page_intro(Plot(number='21', view_direction=typed)))

    def test_photo_is_shown_only_when_there_is_one(self):
        plot = make_plot()
        self.assertNotIn('class="plot-photo"', self.page(plot.get_absolute_url()))
        plot.photo = photo_file()
        plot.save()
        page_html = self.page(plot.get_absolute_url())
        self.assertIn('class="plot-photo"', page_html)
        self.assertIn('alt="Utsikt fra tomt 21 på Brakastølen, Vaset"', page_html)
        with Image.open(plot.photo.path) as photo:
            self.assertLessEqual(max(photo.size), 2000)  # shrunk on upload

    def test_photo_can_be_added_replaced_and_removed_in_the_dashboard(self):
        user = get_user_model().objects.create_user('haakon', password='et-langt-passord-1', is_staff=True)
        self.client.force_login(user)
        plot = make_plot()
        url = reverse('dashboard_plot_edit', args=[plot.pk])
        data = {'number': '21', 'street': 'Brakastøllie', 'status': 'available', 'map_rotation': '-20'}
        self.assertIn('enctype="multipart/form-data"', self.page(url))
        self.assertEqual(self.client.post(url, {**data, 'photo': photo_file('en.jpg')}).status_code, 302)
        plot.refresh_from_db()
        first = plot.photo.name
        storage = plot.photo.storage
        self.assertTrue(storage.exists(first))
        self.client.post(url, {**data, 'photo': photo_file('to.jpg')})
        plot.refresh_from_db()
        self.assertNotEqual(plot.photo.name, first)
        self.assertFalse(storage.exists(first))
        second = plot.photo.name
        self.client.post(url, {**data, 'photo-clear': 'on'})
        plot.refresh_from_db()
        self.assertFalse(plot.photo)
        self.assertFalse(storage.exists(second))

    def test_a_file_that_is_not_a_photo_is_refused(self):
        from apps.dashboard.forms import PlotForm
        bad = SimpleUploadedFile('utsikt.jpg', b'not a photo', content_type='image/jpeg')
        form = PlotForm({'number': '21', 'status': 'available'}, {'photo': bad})
        self.assertIn('photo', form.errors)

    def test_a_photo_browsers_cannot_show_is_refused(self):
        from apps.dashboard.forms import PlotForm
        buffer = io.BytesIO()
        Image.new('RGB', (40, 30)).save(buffer, 'TIFF')
        form = PlotForm({'number': '21', 'status': 'available'}, {'photo': SimpleUploadedFile('utsikt.tif', buffer.getvalue())})
        self.assertEqual(form.errors['photo'], ['«utsikt.tif» kan ikke vises i nettleseren. Last opp bildet som JPG, PNG eller WebP.'])


# ------------------------------------------------------------------
# The five news posts
# ------------------------------------------------------------------

class LocalNewsTests(LocalSeoTestCase):
    def seed(self, **options):
        call_command('seed_local_news', stdout=io.StringIO(), **options)

    def test_five_published_posts_each_linking_to_the_plots(self):
        from apps.blog.models import Blog
        make_costs()
        self.seed()
        posts = Blog.objects.public()
        self.assertEqual(posts.count(), 5)
        for post in posts:
            with self.subTest(post=post.title):
                page_html = self.page(post.get_absolute_url())
                title = html.unescape(re.search(r'<title>(.*?)</title>', page_html).group(1))
                self.assertLessEqual(len(title), 60, title)
                self.assertTrue(120 <= len(post.meta_description) <= 155, len(post.meta_description))
                self.assertIn('href="/tomter/', post.text)
                self.assertGreater(len(visible_text(post.text).split()), 150)
                self.assertNotIn('None', post.text)

    def test_running_twice_or_dry_changes_nothing(self):
        from apps.blog.models import Blog
        self.seed(dry_run=True)
        self.assertEqual(Blog.objects.count(), 0)
        self.seed()
        Blog.objects.filter(title__startswith='Dette koster').update(text='<p>Endret av Haakon</p>')
        self.seed()
        self.assertEqual(Blog.objects.count(), 5)
        self.assertTrue(Blog.objects.filter(text='<p>Endret av Haakon</p>').exists())


class StructuredDataTests(LocalSeoTestCase):
    def test_valdres_page_has_a_web_page_and_breadcrumbs(self):
        nodes = json_ld_nodes(self.page('/hyttetomter-valdres/'))
        self.assertIn('WebPage', [n.get('@type') for n in nodes])
        crumbs = next(n for n in nodes if n.get('@type') == 'BreadcrumbList')
        self.assertEqual(crumbs['itemListElement'][-1]['name'], 'Hyttetomter i Valdres')

    def test_the_phone_number_is_the_right_one_everywhere(self):
        self.assertEqual(BUSINESS['phone'], '+4748258000')
        for name in PAGES:
            self.assertNotIn('48 02 50 00', self.page(reverse(name)))
