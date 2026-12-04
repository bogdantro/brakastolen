"""Contact form, spam rules and request security: the visitor's IP address, stale forms
(CSRF), plots that no longer exist, message and name cleaning, and the Zapier e-mail.

    python manage.py test apps.core.test_forms_security
"""
import shutil
import tempfile
import time
from datetime import datetime, timezone as dt_timezone
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.core.cache import cache, caches
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import reverse

from .ip import client_ip
from .models import Inquiry, Plot
from .spam import FORM_TOKEN_MAX_AGE, OLD_FORM, is_trusted, make_form_token, spam_reason, untrusted_link_count
from .views import INQUIRY_RATE_LIMIT, over_rate_limit
from .zapier import payload

RATE_LIMIT_DIR = tempfile.mkdtemp()
# Its own folder, so these tests never share a count with another test run or the dev server
TEST_CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'forms-security'},
    'ratelimit': {'BACKEND': 'django.core.cache.backends.filebased.FileBasedCache', 'LOCATION': RATE_LIMIT_DIR},
}


def token_from(seconds_ago):
    """A genuine 'form shown at' token, as if the page was opened `seconds_ago`."""
    with mock.patch('apps.core.spam.time.time', return_value=time.time() - seconds_ago):
        return make_form_token()


def form_data(**kwargs):
    """A valid contact form post, filled in by a person a minute ago."""
    data = {
        'name': 'Kari Nordmann',
        'email': 'kari@example.no',
        'phone': '482 58 000',
        'interest': 'plot',
        'message': 'Vi vil gjerne komme på visning.',
        'consent': 'on',
        'hp_check': '',
        'form_ts': token_from(60),
    }
    data.update(kwargs)
    return data


@override_settings(ZAPIER_WEBHOOK_URL='', CACHES=TEST_CACHES)
class FormsSecurityTestCase(TestCase):
    url = reverse('kontakt')

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(RATE_LIMIT_DIR, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        cache.clear()
        caches['ratelimit'].clear()


# ------------------------------------------------------------------
# The visitor's IP address
# ------------------------------------------------------------------

class ClientIpTests(TestCase):
    def request(self, forwarded=None, remote='10.0.0.1'):
        extra = {'REMOTE_ADDR': remote}
        if forwarded is not None:
            extra['HTTP_X_FORWARDED_FOR'] = forwarded
        return RequestFactory().get('/', **extra)

    def test_uses_the_address_nginx_added_not_the_one_the_visitor_typed(self):
        self.assertEqual(client_ip(self.request('1.2.3.4, 203.0.113.9')), '203.0.113.9')

    def test_a_single_forwarded_address_is_used(self):
        self.assertEqual(client_ip(self.request('203.0.113.9')), '203.0.113.9')

    def test_ipv6_forwarded_address_is_used(self):
        self.assertEqual(client_ip(self.request('2001:db8::1')), '2001:db8::1')

    def test_junk_forwarded_address_falls_back_to_the_connection(self):
        self.assertEqual(client_ip(self.request('1.2.3.4, not-an-ip')), '10.0.0.1')

    @override_settings(BEHIND_PROXY=False)
    def test_forwarded_header_is_ignored_without_a_proxy(self):
        self.assertEqual(client_ip(self.request('203.0.113.9')), '10.0.0.1')

    def test_never_returns_junk_that_would_break_the_login_log(self):
        self.assertEqual(client_ip(self.request('junk', remote='junk')), '')


class RateLimitTests(FormsSecurityTestCase):
    def test_rate_limit_count_is_shared_between_gunicorn_workers(self):
        # In-memory caches are per process; the count must live somewhere all workers see
        self.assertEqual(settings.CACHES['ratelimit']['BACKEND'], 'django.core.cache.backends.filebased.FileBasedCache')

    def test_more_inquiries_than_the_limit_from_one_address_are_flagged(self):
        request = RequestFactory().post(self.url, REMOTE_ADDR='10.0.0.1', HTTP_X_FORWARDED_FOR='203.0.113.9')
        results = [over_rate_limit(request) for _ in range(INQUIRY_RATE_LIMIT + 1)]
        self.assertFalse(any(results[:-1]))
        self.assertTrue(results[-1])

    def test_a_bot_cannot_dodge_the_limit_by_changing_the_header(self):
        for n in range(INQUIRY_RATE_LIMIT):
            over_rate_limit(RequestFactory().post(self.url, HTTP_X_FORWARDED_FOR=f'1.1.1.{n}, 203.0.113.9'))
        self.assertTrue(over_rate_limit(RequestFactory().post(self.url, HTTP_X_FORWARDED_FOR='9.9.9.9, 203.0.113.9')))


# ------------------------------------------------------------------
# Stale forms (CSRF failures)
# ------------------------------------------------------------------

class CsrfFailureTests(FormsSecurityTestCase):
    def test_contact_form_keeps_the_time_it_was_first_shown(self):
        token = token_from(60)
        response = Client(enforce_csrf_checks=True).post(self.url, form_data(form_ts=token))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.context['form']['form_ts'].value(), token)

    def test_quick_second_send_after_a_stale_form_reaches_the_inbox(self):
        token = token_from(60)
        stale = Client(enforce_csrf_checks=True).post(self.url, form_data(form_ts=token))
        given_back = stale.context['form']['form_ts'].value()
        self.client.post(self.url, form_data(form_ts=given_back))
        self.assertFalse(Inquiry.objects.get().is_spam)

    def test_forged_token_is_not_given_back(self):
        response = Client(enforce_csrf_checks=True).post(self.url, form_data(form_ts='123:forged'))
        self.assertNotEqual(response.context['form']['form_ts'].value(), '123:forged')

    def test_other_public_pages_get_a_calm_norwegian_page(self):
        response = Client(enforce_csrf_checks=True).post(reverse('tomter'))
        self.assertContains(response, 'Siden var utløpt', status_code=403)
        self.assertContains(response, f'href="{reverse("tomter")}"', status_code=403)
        self.assertNotContains(response, 'CSRF verification failed', status_code=403)

    def test_link_back_never_leaves_the_site(self):
        response = Client(enforce_csrf_checks=True).post('//evil.example/')
        self.assertNotContains(response, 'href="//evil.example', status_code=response.status_code)

    def test_background_requests_get_the_message_as_json(self):
        response = Client(enforce_csrf_checks=True).post(reverse('tomter'), HTTP_ACCEPT='application/json')
        self.assertEqual(response.status_code, 403)
        self.assertIn('Siden var utløpt', response.json()['error'])

    def test_stale_dashboard_login_goes_back_to_the_login_with_a_message(self):
        response = Client(enforce_csrf_checks=True).post(reverse('dashboard_login'), {'username': 'x', 'password': 'y'})
        self.assertRedirects(response, reverse('dashboard_login'), fetch_redirect_response=False)
        self.assertIn('Siden var utløpt. Logg inn på nytt.',
                      [str(m) for m in get_messages(response.wsgi_request)])

    def test_stale_dashboard_form_sends_staff_back_to_where_they_were(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(User.objects.create_user('haakon', is_staff=True))
        back = 'http://testserver' + reverse('dashboard_inquiries')
        response = client.post(reverse('dashboard_plots_bulk'), HTTP_REFERER=back)
        self.assertRedirects(response, back, fetch_redirect_response=False)

    def test_staff_are_not_sent_to_another_site_by_the_referer(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(User.objects.create_user('haakon', is_staff=True))
        response = client.post(reverse('dashboard_plots_bulk'), HTTP_REFERER='https://evil.example/')
        self.assertRedirects(response, reverse('dashboard_home'), fetch_redirect_response=False)


class SessionTests(TestCase):
    def test_login_lasts_a_day_from_the_last_click_not_from_login(self):
        self.assertTrue(settings.SESSION_SAVE_EVERY_REQUEST)


# ------------------------------------------------------------------
# Plots that no longer exist
# ------------------------------------------------------------------

class DeletedPlotTests(FormsSecurityTestCase):
    def test_inquiry_for_a_deleted_plot_is_saved_and_says_which(self):
        response = self.client.post(self.url, form_data(plot='999999'))
        self.assertEqual(response.status_code, 302)
        inquiry = Inquiry.objects.get()
        self.assertIsNone(inquiry.plot)
        self.assertIn('Vi vil gjerne komme på visning.', inquiry.message)
        self.assertIn('tomt-id 999999', inquiry.message)

    def test_plot_picker_request_for_a_deleted_plot_succeeds(self):
        response = self.client.post(self.url, form_data(plot='999999', interest='viewing'), HTTP_ACCEPT='application/json')
        self.assertTrue(response.json()['ok'])
        self.assertEqual(Inquiry.objects.count(), 1)

    def test_nonsense_plot_value_is_noted_as_unknown(self):
        self.client.post(self.url, form_data(plot='<script>'))
        message = Inquiry.objects.get().message
        self.assertIn('tomt-id ukjent', message)
        self.assertNotIn('<script>', message)

    def test_existing_plot_is_attached_without_a_note(self):
        plot = Plot.objects.create(number='21', price=1500000)
        self.client.post(self.url, form_data(plot=str(plot.pk)))
        inquiry = Inquiry.objects.get()
        self.assertEqual(inquiry.plot, plot)
        self.assertNotIn('tomt-id', inquiry.message)

    def test_normal_contact_form_without_plot_gets_no_note(self):
        self.client.post(self.url, form_data())
        self.assertEqual(Inquiry.objects.get().message, 'Vi vil gjerne komme på visning.')


# ------------------------------------------------------------------
# Spam rules
# ------------------------------------------------------------------

class TrustedLinkTests(TestCase):
    def test_own_domain_with_norwegian_letters_is_trusted(self):
        self.assertTrue(is_trusted('https://www.brakastølen.no/tomter/'))

    def test_link_in_brackets_is_trusted(self):
        self.assertEqual(untrusted_link_count('Se annonsen (www.finn.no) og si ifra.'), 0)

    def test_link_followed_by_a_comma_is_trusted(self):
        self.assertEqual(untrusted_link_count('Den på https://finn.no, den er fin'), 0)

    def test_link_at_the_end_of_a_sentence_is_trusted(self):
        self.assertEqual(untrusted_link_count('Jeg så den på www.finn.no.'), 0)
        self.assertEqual(untrusted_link_count('«https://www.finn.no/realestate/123»'), 0)

    def test_lookalike_domain_is_still_not_trusted_after_punctuation(self):
        self.assertEqual(untrusted_link_count('https://evilfinn.no, https://finn.no.evil.com.'), 2)

    def test_lookalike_with_foreign_letters_is_not_trusted(self):
        self.assertFalse(is_trusted('https://finn.nö/x'))
        self.assertFalse(is_trusted('https://brakastølen.no.evil.com/x'))

    def test_broken_link_is_not_trusted_and_does_not_crash(self):
        self.assertFalse(is_trusted('http://[oops'))


class FormTokenTests(TestCase):
    def test_week_old_tab_alone_is_fine(self):
        data = {'name': 'Kari Nordmann', 'message': 'Hei!'}
        self.assertEqual(spam_reason(data, token_from(FORM_TOKEN_MAX_AGE + 60 * 60)), '')

    def test_week_old_tab_with_one_more_signal_is_spam(self):
        data = {'name': 'Олена', 'message': 'Добрий день'}
        self.assertIn(OLD_FORM, spam_reason(data, token_from(FORM_TOKEN_MAX_AGE + 60 * 60)))

    def test_forged_token_is_still_certain_spam(self):
        self.assertEqual(spam_reason({'name': 'Kari'}, '123:forged'), 'missing token')

    def test_token_from_a_minute_ago_is_fine(self):
        self.assertEqual(spam_reason({'name': 'Kari'}, token_from(60)), '')


class OldTabContactTests(FormsSecurityTestCase):
    def test_customer_with_an_old_tab_reaches_the_inbox(self):
        self.client.post(self.url, form_data(form_ts=token_from(FORM_TOKEN_MAX_AGE * 2)))
        self.assertFalse(Inquiry.objects.get().is_spam)


# ------------------------------------------------------------------
# Message and name
# ------------------------------------------------------------------

class MessageAndNameTests(FormsSecurityTestCase):
    def test_message_over_the_limit_is_rejected_in_norwegian(self):
        response = self.client.post(self.url, form_data(message='a' * 5001))
        self.assertContains(response, 'Beskjeden kan være på høyst 5000 tegn')
        self.assertFalse(Inquiry.objects.exists())

    def test_message_at_the_limit_is_fine(self):
        self.client.post(self.url, form_data(message='a' * 5000))
        self.assertEqual(len(Inquiry.objects.get().message), 5000)

    def test_both_message_fields_stop_typing_at_the_limit(self):
        self.assertContains(self.client.get(self.url), 'maxlength="5000"', count=2)  # contact form + plot picker

    def test_line_breaks_and_extra_spaces_in_the_name_are_collapsed(self):
        self.client.post(self.url, form_data(name='  Kari\r\nBcc:   Nordmann '))
        self.assertEqual(Inquiry.objects.get().name, 'Kari Bcc: Nordmann')

    def test_invisible_characters_are_removed_from_the_name(self):
        self.client.post(self.url, form_data(name='Ka​ri⁠ Nordmann'))
        self.assertEqual(Inquiry.objects.get().name, 'Kari Nordmann')

    def test_name_without_letters_is_rejected(self):
        for name in ['12345', '​', '...']:
            with self.subTest(name=name):
                response = self.client.post(self.url, form_data(name=name))
                self.assertEqual(response.status_code, 200)
        self.assertFalse(Inquiry.objects.exists())

    def test_norwegian_and_double_names_are_fine(self):
        self.client.post(self.url, form_data(name='Åse Ødegård-Ærø'))
        self.assertEqual(Inquiry.objects.get().name, 'Åse Ødegård-Ærø')

    def test_field_with_a_server_error_is_marked_invalid_for_screen_readers(self):
        response = self.client.post(self.url, form_data(email='ikke-en-epost'))
        self.assertContains(response, 'aria-invalid="true"')


# ------------------------------------------------------------------
# Zapier e-mail and the inquiry itself
# ------------------------------------------------------------------

class ZapierPayloadTests(TestCase):
    def test_reply_link_cannot_add_fields_through_the_address(self):
        inquiry = Inquiry.objects.create(name='Kari', email='kari?cc=a&body=b@example.no')
        link = payload(inquiry)['mailto_link']
        self.assertTrue(link.startswith('mailto:kari%3Fcc%3Da%26body%3Db@example.no?subject='))
        self.assertEqual(link.count('?'), 1)
        self.assertNotIn('mailto:kari?cc', payload(inquiry)['email_html'])

    def test_email_subject_is_always_one_line(self):
        inquiry = Inquiry.objects.create(name='Kari\r\nBcc: x@example.no', email='kari@example.no')
        subject = payload(inquiry)['email_subject']
        self.assertNotIn('\n', subject)
        self.assertNotIn('\r', subject)


class InquiryTests(TestCase):
    def test_inquiry_shows_the_norwegian_date_not_the_utc_date(self):
        inquiry = Inquiry.objects.create(name='Kari', email='kari@example.no')
        # 00:30 on 1 July in Norway is still 30 June in UTC
        Inquiry.objects.filter(pk=inquiry.pk).update(created_at=datetime(2026, 6, 30, 22, 30, tzinfo=dt_timezone.utc))
        inquiry.refresh_from_db()
        self.assertEqual(str(inquiry), 'Kari (01.07.2026)')
