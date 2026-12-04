"""The plot picker's server-rendered list and map, and one page per plot (/tomter/11/).

    python manage.py test apps.core.test_plot_pages
"""
import json
import re
from pathlib import Path

from django.conf import settings
from django.template.loader import render_to_string
from django.urls import reverse

from .models import CostItem, Plot
from .tests import MediaTestCase


def make_plot(**kwargs):
    """A free plot on the map, with the facts a plot page shows."""
    data = {
        'number': '11', 'status': 'available', 'area_m2': 1012, 'price': 1500000, 'altitude': 985,
        'map_x': 51.4, 'map_y': 410.7, 'map_shape': 'M40 400 L60 400 L60 420 Z',
    }
    data.update(kwargs)
    return Plot.objects.create(**data)


def jsonld(html):
    """Every JSON-LD node on the page, flattened out of the @graphs."""
    nodes = []
    for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S):
        data = json.loads(block)
        nodes += data.get('@graph', [data])
    return nodes


# ------------------------------------------------------------------
# The picker: cards and map shapes are in the HTML from the server
# ------------------------------------------------------------------

class PickerServerHtmlTests(MediaTestCase):
    def test_cards_and_plot_links_are_in_the_html_of_the_homepage_and_tomter(self):
        make_plot()
        make_plot(number='13', status='sold', price=1600000)
        for page in ('/', reverse('tomter')):
            with self.subTest(page=page):
                html = self.client.get(page).content.decode()
                self.assertIn('<div class="lot-card status-available" id="tomt-11"', html)
                self.assertIn('<a class="lot-pick" href="/tomter/11/">', html)
                self.assertIn('<div class="lot-card status-sold" id="tomt-13"', html)
                self.assertIn('2 tomter', html)

    def test_sold_plot_card_says_solgt_not_its_old_price(self):
        make_plot(number='13', status='sold', price=1600000)
        html = self.client.get(reverse('tomter')).content.decode()
        card = re.search(r'id="tomt-13".*?</div>', html, re.S).group(0)
        self.assertIn('<span class="lot-price">Solgt</span>', card)
        self.assertNotIn('1 600 000', card)

    def test_cards_are_in_number_order_2_before_10(self):
        make_plot(number='10', order=1)
        make_plot(number='2', order=2)
        html = self.client.get(reverse('tomter')).content.decode()
        self.assertLess(html.index('id="tomt-2"'), html.index('id="tomt-10"'))

    def test_map_shapes_are_links_with_dot_decimals(self):
        """Norwegian number format would write 51,4 – an SVG reads that as two numbers."""
        make_plot()
        html = self.client.get(reverse('tomter')).content.decode()
        self.assertRegex(html, r'<a href="/tomter/11/" class="plot status-available" data-id="\d+" aria-label="Tomt 11, ledig"')
        self.assertIn('x="51.4" y="411.7"', html)

    def test_plot_without_outline_is_drawn_as_a_standard_parcel(self):
        make_plot(map_shape='', map_rotation=-20)
        html = self.client.get(reverse('tomter')).content.decode()
        self.assertRegex(html, r'transform="translate\(51\.4 410\.7\) rotate\(-20(\.0)?\)"')

    def test_map_is_a_group_screen_readers_can_enter(self):
        html = self.client.get(reverse('tomter')).content.decode()
        self.assertIn('role="group" aria-label="Kart over tomtene på Brakastølen"', html)
        self.assertNotIn('role="img" aria-label="Kart over tomtene', html)
        self.assertIn('<div class="picker-map" role="region"', html)

    def test_only_the_count_is_live_not_the_whole_list(self):
        make_plot()
        html = self.client.get(reverse('tomter')).content.decode()
        self.assertIn('<span class="count" role="status" data-count>1 tomt</span>', html)
        self.assertNotIn('data-cards aria-live', html)

    def test_dashboard_map_is_still_left_empty_for_its_script(self):
        make_plot()
        html = render_to_string('core/plot-map-svg.html', {'map_id': 'placer-map'})
        self.assertNotIn('class="plot ', html)

    def test_picker_data_has_the_slug_and_page_link(self):
        make_plot(number='T10')
        html = self.client.get('/').content.decode()
        data = json.loads(re.search(r'<script id="plot-picker-data" type="application/json">(.*?)</script>', html, re.S).group(1))
        self.assertEqual((data[0]['slug'], data[0]['url']), ('t10', '/tomter/t10/'))

    def test_picker_script_enhances_the_list_instead_of_rebuilding_it(self):
        script = (Path(settings.BASE_DIR) / 'static' / 'js' / 'plot-picker.js').read_text(encoding='utf-8')
        self.assertNotIn('cardsBox.replaceChildren', script)
        self.assertNotIn('scrollIntoView({block: \'nearest\'', script)
        self.assertIn('history.replaceState', script)

    def test_viewing_dialog_checks_the_phone_like_the_server(self):
        script = (Path(settings.BASE_DIR) / 'static' / 'js' / 'plot-inquiry.js').read_text(encoding='utf-8')
        self.assertIn('const PHONE_MIN_DIGITS = 8;', script)
        self.assertIn('const PHONE_MAX_DIGITS = 15;', script)
        from .forms import MESSAGE_MAX_LENGTH
        self.assertIn(f'const MESSAGE_MAX_LENGTH = {MESSAGE_MAX_LENGTH};', script)


# ------------------------------------------------------------------
# One page per plot
# ------------------------------------------------------------------

class PlotPageTests(MediaTestCase):
    def test_plot_page_has_title_h1_price_status_and_facts(self):
        plot = make_plot(street='Brakastølvegen')
        response = self.client.get('/tomter/11/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '<title>Tomt 11 på Vaset – 1 012 m² hyttetomt | Brakastølen</title>')
        self.assertContains(response, '<h1>Tomt 11 – hyttetomt på Brakastølen, Vaset</h1>')
        self.assertContains(response, '1 500 000 kr')
        self.assertContains(response, '<span class="dot" aria-hidden="true"></span>Ledig</p>')
        self.assertContains(response, 'ca. 985 moh.')
        self.assertContains(response, 'Brakastølvegen, 2960 Røn')
        self.assertEqual(plot.get_absolute_url(), '/tomter/11/')

    def test_title_and_description_have_search_friendly_lengths(self):
        make_plot(street='Brakastølvegen')
        make_plot(number='13', status='sold', street='Brakastøllie', area_m2=1900)
        make_plot(number='T10', status='reserved', street='', area_m2=None, altitude=None)
        for number in ('11', '13', 't10'):
            with self.subTest(number=number):
                html = self.client.get(f'/tomter/{number}/').content.decode()
                title = re.search(r'<title>(.*?)</title>', html).group(1)
                description = re.search(r'<meta name="description" content="(.*?)">', html).group(1)
                self.assertLessEqual(len(title), 60, title)
                self.assertGreaterEqual(len(title), 45, title)
                self.assertLessEqual(len(description), 155, description)
                self.assertGreaterEqual(len(description), 100, description)

    def test_sold_plot_says_solgt_and_has_no_viewing_button(self):
        make_plot(number='13', status='sold', price=1600000)
        response = self.client.get('/tomter/13/')
        self.assertRegex(response.content.decode(), r'<p class="plot-price">\s*Solgt\s*</p>')
        self.assertNotContains(response, '1 600 000')
        self.assertNotContains(response, 'data-plot-inquiry')
        self.assertContains(response, 'Tomten er solgt.')

    def test_available_plot_opens_the_viewing_dialog_with_the_plot_attached(self):
        plot = make_plot()
        response = self.client.get('/tomter/11/')
        self.assertContains(response, 'data-plot-inquiry')
        self.assertContains(response, 'data-picker-dialog')
        self.assertContains(response, f'<input type="hidden" name="plot" value="{plot.pk}" id="picker_plot">')
        self.assertIn('no-cache', response['Cache-Control'])

    def test_plot_page_has_offer_and_breadcrumb_structured_data(self):
        make_plot()
        nodes = jsonld(self.client.get('/tomter/11/').content.decode())
        offer = next(node for node in nodes if node.get('@type') == 'Offer')
        self.assertEqual((offer['price'], offer['priceCurrency']), (1500000, 'NOK'))
        self.assertEqual(offer['availability'], 'https://schema.org/InStock')
        self.assertTrue(offer['url'].endswith('/tomter/11/'))
        item = offer['itemOffered']
        self.assertEqual((item['@type'], item['category']), (['Product', 'Place'], 'Hyttetomt'))
        self.assertIn({'@type': 'PropertyValue', 'name': 'Tomteareal', 'value': 1012, 'unitCode': 'MTK', 'unitText': 'm²'},
                      item['additionalProperty'])
        self.assertEqual((item['geo']['latitude'], item['geo']['longitude']), (61.02056, 8.94288))
        crumbs = next(node for node in nodes if node.get('@type') == 'BreadcrumbList')
        self.assertEqual([c['name'] for c in crumbs['itemListElement']], ['Hjem', 'Tomter', 'Tomt 11'])

    def test_sold_plot_structured_data_is_sold_out_without_the_old_price(self):
        make_plot(number='13', status='sold', price=1600000)
        offer = next(n for n in jsonld(self.client.get('/tomter/13/').content.decode()) if n.get('@type') == 'Offer')
        self.assertEqual(offer['availability'], 'https://schema.org/SoldOut')
        self.assertNotIn('price', offer)

    def test_plot_page_has_a_visible_breadcrumb_and_canonical(self):
        make_plot()
        html = self.client.get('/tomter/11/').content.decode()
        self.assertIn('<nav class="breadcrumbs" aria-label="Brødsmulesti">', html)
        self.assertIn('<a href="/tomter/">Tomter</a>', html)
        self.assertIn('<span aria-current="page">Tomt 11</span>', html)
        self.assertRegex(html, r'<link rel="canonical" href="[^"]+/tomter/11/">')

    def test_map_marks_the_plot_and_links_back_to_it_among_all_plots(self):
        make_plot()
        make_plot(number='12', map_x=80, map_y=420)
        html = self.client.get('/tomter/11/').content.decode()
        self.assertRegex(html, r'class="plot status-available is-selected" data-id="\d+" aria-label="Tomt 11, ledig" aria-current="page"')
        self.assertIn('<a href="/tomter/12/" class="plot status-available"', html)
        self.assertIn('href="/tomter/#tomt-11"', html)
        self.assertIn('viewBox="0 160.7 360 500"', html)

    def test_previous_and_next_plot_in_number_order(self):
        make_plot(number='9')
        make_plot(number='10')
        make_plot(number='11')
        html = self.client.get('/tomter/10/').content.decode()
        self.assertIn('<a class="pager-prev" href="/tomter/9/" rel="prev">', html)
        self.assertIn('<a class="pager-next" href="/tomter/11/" rel="next">', html)

    def test_costs_and_zoning_documents_are_on_the_plot_page(self):
        make_plot()
        CostItem.objects.create(label='Vann og avløp', amount=150000)
        html = self.client.get('/tomter/11/').content.decode()
        self.assertIn('id="omkostninger"', html)
        self.assertIn('Vann og avløp', html)
        self.assertIn('id="reguleringsplan"', html)

    def test_finn_link_only_while_the_plot_is_for_sale(self):
        finn = 'https://www.finn.no/realestate/plots/ad.html?finnkode=1'
        make_plot(finn_url=finn)
        make_plot(number='13', status='sold', finn_url=finn)
        self.assertContains(self.client.get('/tomter/11/'), finn)
        self.assertNotContains(self.client.get('/tomter/13/'), finn)

    def test_unknown_plot_is_404(self):
        make_plot()
        self.assertEqual(self.client.get('/tomter/999/').status_code, 404)

    def test_letters_in_the_number_and_other_spellings_redirect_to_one_address(self):
        make_plot(number='T10')
        self.assertEqual(self.client.get('/tomter/t10/').status_code, 200)
        response = self.client.get('/tomter/T10/')
        self.assertEqual((response.status_code, response['Location']), (301, '/tomter/t10/'))

    def test_plot_number_cannot_break_out_of_the_page(self):
        make_plot(number='<b>7</b>')
        response = self.client.get('/tomter/b7b/')
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, '<b>7</b>')

    def test_plot_pages_are_in_the_sitemap(self):
        make_plot()
        make_plot(number='13', status='sold')
        xml = self.client.get('/sitemap.xml').content.decode()
        self.assertRegex(xml, r'<loc>[^<]+/tomter/11/</loc>\s*<lastmod>')
        self.assertIn('/tomter/13/</loc>', xml)


class ViewingRequestLengthTests(MediaTestCase):
    def post(self, message):
        from .tests import form_data
        plot = make_plot()
        return self.client.post(reverse('kontakt'), form_data(plot=plot.pk, interest='viewing', message=message),
                                HTTP_ACCEPT='application/json')

    def test_message_at_the_limit_with_the_time_line_is_accepted(self):
        from .forms import MESSAGE_MAX_LENGTH
        suffix = '\n\nPasser best: Når som helst'
        self.assertEqual(self.post('a' * (MESSAGE_MAX_LENGTH - len(suffix)) + suffix).json()['ok'], True)

    def test_message_over_the_limit_comes_back_as_a_field_error(self):
        from .forms import MESSAGE_MAX_LENGTH
        response = self.post('a' * (MESSAGE_MAX_LENGTH + 1))
        self.assertEqual(response.status_code, 400)
        self.assertIn('message', response.json()['fields'])

    def test_dialog_leaves_room_for_the_time_line(self):
        script = (Path(settings.BASE_DIR) / 'static' / 'js' / 'plot-inquiry.js').read_text(encoding='utf-8')
        self.assertIn('form.elements.message.maxLength = MESSAGE_MAX_LENGTH - WHEN_ROOM;', script)

    def test_pages_with_the_dialog_load_its_script(self):
        make_plot(number='12')
        for page in ('/', reverse('tomter'), '/tomter/12/'):
            with self.subTest(page=page):
                self.assertContains(self.client.get(page), 'js/plot-inquiry.js')
