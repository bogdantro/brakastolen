"""Small fixes that tie the workstreams together: test-run safety and the no-JS plot request.

    python manage.py test apps.core.test_integration
"""
from django.conf import settings
from django.core.cache import caches
from django.urls import reverse

from .models import Inquiry
from .test_plot_pages import make_plot
from .tests import MediaTestCase, make_form_token_in_past


class TestRunSafetyTests(MediaTestCase):
    def test_tests_can_never_reach_the_live_zapier_hook(self):
        self.assertEqual(settings.ZAPIER_WEBHOOK_URL, '')

    def test_tests_count_inquiries_in_memory_not_in_shared_files(self):
        self.assertEqual(settings.CACHES['ratelimit']['BACKEND'], 'django.core.cache.backends.locmem.LocMemCache')


class ContactPagePlotTests(MediaTestCase):
    def setUp(self):
        super().setUp()
        caches['ratelimit'].clear()

    def test_plot_page_button_without_js_carries_the_plot_to_the_contact_page(self):
        make_plot(number='11')
        html = self.client.get(reverse('tomt_detail', args=['11'])).content.decode()
        self.assertIn('?interesse=viewing&amp;tomt=11', html)

    def test_contact_page_with_tomt_says_which_plot_and_fills_the_hidden_field(self):
        plot = make_plot(number='11')
        html = self.client.get(reverse('kontakt') + '?interesse=viewing&tomt=11').content.decode()
        self.assertIn('Gjelder <a href="/tomter/11/">tomt 11</a>', html)
        self.assertRegex(html, rf'name="plot" value="{plot.pk}"')

    def test_unknown_tomt_on_the_contact_page_is_ignored(self):
        response = self.client.get(reverse('kontakt') + '?tomt=nope')
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'Gjelder')

    def test_request_sent_from_the_contact_page_is_tied_to_the_plot(self):
        plot = make_plot(number='11')
        self.client.post(reverse('kontakt'), {
            'name': 'Kari Nordmann', 'email': 'kari@example.no', 'phone': '482 58 000',
            'interest': 'viewing', 'message': 'Vil se tomta.', 'consent': 'on',
            'plot': plot.pk, 'form_ts': make_form_token_in_past(), 'hp_check': '',
        })
        inquiry = Inquiry.objects.get()
        self.assertEqual(inquiry.plot, plot)
        self.assertFalse(inquiry.is_spam)


class RateLimitFolderTests(MediaTestCase):
    def test_unwritable_rate_limit_folder_still_saves_the_inquiry(self):
        # A server where RATE_LIMIT_CACHE_DIR is missing or owned by root used to give a 500,
        # so the plot picker said «Noe gikk galt» and the customer's request was lost.
        from unittest import mock
        plot = make_plot(number='52')
        with mock.patch.object(caches['ratelimit'], 'add', side_effect=PermissionError('read-only')), \
                self.assertLogs('apps.core.views', level='ERROR'):
            response = self.client.post(reverse('kontakt'), {
                'name': 'Kari Nordmann', 'email': 'kari@example.no', 'phone': '482 58 000',
                'interest': 'viewing', 'message': 'Vil se tomta.', 'consent': 'on',
                'plot': plot.pk, 'form_ts': make_form_token_in_past(), 'hp_check': '',
            }, HTTP_ACCEPT='application/json')
        self.assertEqual(response.status_code, 200)
        inquiry = Inquiry.objects.get()
        self.assertEqual(inquiry.plot, plot)
        self.assertFalse(inquiry.is_spam)
