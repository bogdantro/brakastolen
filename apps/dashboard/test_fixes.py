"""Tests for the dashboard fixes from the December 2026 audit: login limits, the CSV export,
file clean-up, prices, FINN links, plot validation, the activity log and GDPR clean-up.

    python manage.py test apps.dashboard.test_fixes
"""
import io
import os
import shutil
import tempfile
from datetime import timedelta

from django.contrib.auth.models import AnonymousUser, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from apps.blog.models import Blog
from apps.core.models import CostItem, FieldDocument, Inquiry, InquiryNote, Plot, PlotCategory
from apps.core.richtext import sanitize_html

from .forms import CostItemForm, NokField, PlotCategoryForm, PlotForm, validate_finn_link
from .models import ActivityLog, LoginAttempt
from .views import lockout_message, phone_for_link

MEDIA_ROOT = tempfile.mkdtemp()
PASSWORD = 'et-langt-passord-123'


def image_file(name='photo.jpg'):
    buffer = io.BytesIO()
    Image.new('RGB', (40, 30), (120, 140, 90)).save(buffer, 'JPEG')
    return SimpleUploadedFile(name, buffer.getvalue(), content_type='image/jpeg')


def pdf_file(name='plan.pdf'):
    return SimpleUploadedFile(name, b'%PDF-1.4 test', content_type='application/pdf')


def make_inquiry(**kwargs):
    defaults = {'name': 'Kari Nordmann', 'email': 'kari@example.no', 'phone': '+47 482 58 000', 'message': 'Hei'}
    defaults.update(kwargs)
    return Inquiry.objects.create(**defaults)


def plot_data(**kwargs):
    """A valid plot form post; override any field."""
    data = {'number': '7', 'street': '', 'status': 'available', 'price': '', 'area_m2': '', 'altitude': '',
            'view_direction': '', 'finn_url': '', 'note': '', 'map_x': '', 'map_y': '', 'map_rotation': '-20',
            'map_shape': ''}
    data.update(kwargs)
    return data


@override_settings(MEDIA_ROOT=MEDIA_ROOT, ZAPIER_WEBHOOK_URL='')
class DashboardTestCase(TestCase):
    """Logged in as a staff member."""

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(MEDIA_ROOT, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        self.user = User.objects.create_user('haakon', password=PASSWORD, is_staff=True, first_name='Haakon')
        self.client.force_login(self.user)


# ------------------------------------------------------------------
# Login limits
# ------------------------------------------------------------------

class LoginLimitTests(TestCase):
    url = reverse('dashboard_login')

    def setUp(self):
        User.objects.create_user('haakon', password=PASSWORD, is_staff=True)

    def fail(self, username='haakon', ip='203.0.113.9', forwarded=None):
        return self.client.post(self.url, {'username': username, 'password': 'feil'},
                                REMOTE_ADDR=ip, HTTP_X_FORWARDED_FOR=forwarded or ip)

    def test_faked_forwarded_for_entries_do_not_dodge_the_ip_limit(self):
        # nginx appends the real address last; the bot controls everything before it
        for i in range(5):
            self.fail(username=f'gjett{i}', forwarded=f'10.0.0.{i}, 198.51.100.7')
        response = self.client.post(self.url, {'username': 'haakon', 'password': PASSWORD},
                                    HTTP_X_FORWARDED_FOR='10.9.9.9, 198.51.100.7')
        self.assertContains(response, 'For mange mislykkede forsøk')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_one_username_is_locked_after_failures_from_many_addresses(self):
        for i in range(10):
            self.fail(ip=f'198.51.100.{i + 1}')
        response = self.client.post(self.url, {'username': 'haakon', 'password': PASSWORD},
                                    HTTP_X_FORWARDED_FOR='192.0.2.50')
        self.assertContains(response, 'For mange mislykkede forsøk')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_username_limit_ignores_upper_and_lower_case(self):
        for i in range(10):
            self.fail(username='HAAKON' if i % 2 else 'haakon', ip=f'198.51.100.{i + 1}')
        response = self.client.post(self.url, {'username': 'haakon', 'password': PASSWORD},
                                    HTTP_X_FORWARDED_FOR='192.0.2.50')
        self.assertContains(response, 'For mange mislykkede forsøk')

    def test_other_users_can_still_log_in_while_one_username_is_locked(self):
        User.objects.create_user('kari', password=PASSWORD, is_staff=True)
        for i in range(10):
            self.fail(ip=f'198.51.100.{i + 1}')
        response = self.client.post(self.url, {'username': 'kari', 'password': PASSWORD},
                                    HTTP_X_FORWARDED_FOR='192.0.2.50')
        self.assertRedirects(response, reverse('dashboard_home'))

    def test_attempts_during_a_lockout_are_not_stored_and_do_not_stretch_it(self):
        for _ in range(5):
            self.fail()
        self.fail()
        self.fail()
        self.assertEqual(LoginAttempt.objects.count(), 5)

    def test_login_page_shows_flash_messages(self):
        # e.g. the stale-form message from the CSRF failure view, which redirects here
        from django.contrib import messages
        from django.contrib.messages.storage.fallback import FallbackStorage
        from django.test import RequestFactory
        from .views import dashboard_login
        request = RequestFactory().get(self.url)
        request.user = AnonymousUser()
        request.session = self.client.session
        request._messages = FallbackStorage(request)
        messages.warning(request, 'Siden var utløpt. Logg inn på nytt.')
        self.assertContains(dashboard_login(request), 'Siden var utløpt. Logg inn på nytt.')

    def test_a_successful_login_is_stored_as_one_successful_attempt(self):
        self.client.post(self.url, {'username': 'haakon', 'password': PASSWORD})
        self.assertEqual(list(LoginAttempt.objects.values_list('success', flat=True)), [True])

    def test_lockout_says_1_minutt_not_1_minutter(self):
        self.assertEqual(lockout_message(1), 'For mange mislykkede forsøk. Prøv igjen om 1 minutt.')
        self.assertEqual(lockout_message(7), 'For mange mislykkede forsøk. Prøv igjen om 7 minutter.')

    def test_lockout_almost_over_asks_for_one_minute(self):
        for _ in range(5):
            self.fail()
        LoginAttempt.objects.update(created_at=timezone.now() - timedelta(minutes=14, seconds=30))
        self.assertContains(self.fail(), 'Prøv igjen om 1 minutt.')


# ------------------------------------------------------------------
# Inquiries
# ------------------------------------------------------------------

class InquiryListTests(DashboardTestCase):
    def test_csv_cells_that_excel_would_run_as_formulas_are_made_harmless(self):
        make_inquiry(name='=HYPERLINK("http://evil.example","Klikk")', phone='+47 482 58 000',
                     message='@SUM(1+1)', email='kari@example.no')
        content = self.client.get(reverse('dashboard_inquiries') + '?export=csv').content.decode('utf-8-sig')
        self.assertIn("'=HYPERLINK", content)
        self.assertIn("'@SUM(1+1)", content)
        self.assertIn("'+47 482 58 000", content)
        self.assertIn(';kari@example.no;', content)  # ordinary text is left as it is

    def test_csv_keeps_bom_semicolons_and_norwegian_dates(self):
        make_inquiry()
        response = self.client.get(reverse('dashboard_inquiries') + '?export=csv')
        self.assertTrue(response.content.startswith('﻿'.encode('utf-8')))
        self.assertIn('Dato;Navn;E-post', response.content.decode('utf-8-sig'))
        self.assertIn(timezone.localtime().strftime('%d.%m.%Y'), response.content.decode('utf-8-sig'))

    def test_long_inbox_is_split_into_pages_that_keep_the_filters(self):
        for i in range(51):
            make_inquiry(name=f'Kunde {i}', status='contacted')
        response = self.client.get(reverse('dashboard_inquiries') + '?box=inbox&status=contacted')
        self.assertEqual(len(response.context['inquiries']), 50)
        self.assertContains(response, 'Side 1 av 2')
        self.assertContains(response, 'box=inbox&amp;status=contacted&amp;page=2')
        self.assertContains(response, 'Neste')
        page_two = self.client.get(reverse('dashboard_inquiries') + '?box=inbox&status=contacted&page=2')
        self.assertEqual(len(page_two.context['inquiries']), 1)
        self.assertContains(page_two, 'Forrige')

    def test_csv_export_still_has_every_inquiry(self):
        for i in range(51):
            make_inquiry(name=f'Kunde {i}')
        content = self.client.get(reverse('dashboard_inquiries') + '?export=csv').content.decode('utf-8-sig')
        self.assertEqual(len(content.strip().splitlines()), 52)

    def test_plot_numbers_in_the_list_cost_no_extra_queries(self):
        for i in range(5):
            make_inquiry(plot=Plot.objects.create(number=str(100 + i)))
        url = reverse('dashboard_inquiries')
        self.client.get(url)  # warm up the session and the like
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as five:
            self.client.get(url)
        for i in range(5):
            make_inquiry(plot=Plot.objects.create(number=str(200 + i)))
        with CaptureQueriesContext(connection) as ten:
            self.client.get(url)
        self.assertEqual(len(five), len(ten))

    def test_a_bad_page_number_shows_the_first_page_instead_of_an_error(self):
        make_inquiry()
        response = self.client.get(reverse('dashboard_inquiries') + '?page=abc')
        self.assertEqual(response.status_code, 200)


class InquiryDetailTests(DashboardTestCase):
    def setUp(self):
        super().setUp()
        self.inquiry = make_inquiry()
        self.url = reverse('dashboard_inquiry_detail', args=[self.inquiry.pk])

    def test_deleting_a_note_with_a_bad_id_is_no_error_and_claims_nothing(self):
        response = self.client.post(self.url, {'action': 'delete_note', 'note_id': 'abc'}, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'Notatet ble slettet.')
        self.assertContains(response, 'Fant ikke notatet.')
        self.assertFalse(ActivityLog.objects.filter(action='Slettet notat').exists())

    def test_deleting_a_note_is_logged(self):
        note = InquiryNote.objects.create(inquiry=self.inquiry, author=self.user, text='Ringte')
        response = self.client.post(self.url, {'action': 'delete_note', 'note_id': note.pk}, follow=True)
        self.assertContains(response, 'Notatet ble slettet.')
        self.assertTrue(ActivityLog.objects.filter(action='Slettet notat').exists())

    def test_an_unknown_status_gives_a_message_instead_of_nothing(self):
        response = self.client.post(self.url, {'action': 'status', 'status': 'bogus'}, follow=True)
        self.assertRedirects(response, self.url)
        self.assertContains(response, 'Velg en av statusene i listen')
        self.assertEqual(Inquiry.objects.get(pk=self.inquiry.pk).status, 'new')

    def test_an_unknown_action_redirects_with_a_message(self):
        response = self.client.post(self.url, {'action': 'bogus'})
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        self.assertContains(self.client.get(self.url), 'Det gikk ikke å utføre handlingen.')

    def test_an_empty_note_is_shown_again_with_its_error(self):
        response = self.client.post(self.url, {'action': 'add_note', 'text': ''})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(InquiryNote.objects.exists())

    def test_mailto_quotes_the_address_so_it_cannot_add_fields(self):
        Inquiry.objects.filter(pk=self.inquiry.pk).update(email='kari@example.no?bcc=evil@example.com')
        response = self.client.get(self.url)
        self.assertIn('mailto:kari@example.no%3Fbcc%3Devil@example.com', response.context['mailto_url'])
        self.assertNotContains(response, 'mailto:kari@example.no?bcc')

    def test_reply_says_hei_without_a_stray_space_when_the_name_is_blank(self):
        Inquiry.objects.filter(pk=self.inquiry.pk).update(name='   ')
        mailto = self.client.get(self.url).context['mailto_url']
        self.assertIn('body=Hei%2C%0A', mailto)

    def test_reply_greets_by_first_name(self):
        self.assertIn('body=Hei%20Kari%2C', self.client.get(self.url).context['mailto_url'])

    def test_phone_link_stops_at_an_extension(self):
        self.assertEqual(phone_for_link('+47 (482) 58-000 ext. 5'), '+4748258000')
        self.assertEqual(phone_for_link('482 58 000 x12'), '48258000')
        self.assertEqual(phone_for_link('482 58 000 / 900 00 000'), '48258000')
        self.assertEqual(phone_for_link('Tlf. +47 482 58 000'), '+4748258000')
        self.assertEqual(phone_for_link('ring meg'), '')

    def test_deleting_an_inquiry_keeps_the_name_out_of_the_log(self):
        self.client.post(self.url, {'action': 'status', 'status': 'contacted'})
        self.client.post(self.url, {'action': 'delete'})
        self.assertFalse(Inquiry.objects.filter(pk=self.inquiry.pk).exists())
        self.assertFalse(ActivityLog.objects.filter(target__contains='Kari').exists())
        self.assertFalse(ActivityLog.objects.filter(action__contains='Kari').exists())
        self.assertTrue(ActivityLog.objects.filter(action=f'Slettet henvendelse #{self.inquiry.pk}').exists())
        earlier = ActivityLog.objects.get(action__startswith='Endret status')
        self.assertEqual((earlier.target, earlier.url), (f'Henvendelse #{self.inquiry.pk}', ''))

    def test_deleting_an_inquiry_leaves_other_customers_log_lines_alone(self):
        other = make_inquiry(name='Ola Hansen')
        other_url = reverse('dashboard_inquiry_detail', args=[other.pk])
        self.client.post(other_url, {'action': 'archive'})
        self.client.post(self.url, {'action': 'delete'})
        self.assertTrue(ActivityLog.objects.filter(target='Ola Hansen', url=other_url).exists())


class SessionExpiredTests(TestCase):
    def test_background_save_after_logout_answers_json_not_the_login_page(self):
        plot = Plot.objects.create(number='7')
        response = self.client.post(reverse('dashboard_plot_quick', args=[plot.pk]), {'price': '900000'},
                                    HTTP_ACCEPT='application/json')
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()['ok'], False)

    def test_pages_still_redirect_to_login(self):
        self.assertRedirects(self.client.get(reverse('dashboard_plots')), reverse('dashboard_login'))


# ------------------------------------------------------------------
# Prices
# ------------------------------------------------------------------

class PriceTests(DashboardTestCase):
    def clean(self, value):
        return NokField(required=False, min_value=0).clean(value)

    def test_thousands_separators_are_understood(self):
        for typed in ['1 250 000', '1.250.000', '1250000', '1 250 000 kr', '1\xa0250\xa0000,-', 'kr 1.250.000']:
            self.assertEqual(self.clean(typed), 1250000, typed)

    def test_decimals_are_refused_not_multiplied_by_100(self):
        from django import forms
        for typed in ['1500,50', '1 500.5', '1250000.00', '1500.000']:
            with self.assertRaisesMessage(forms.ValidationError, 'Skriv prisen i hele kroner'):
                self.clean(typed)

    def test_a_negative_price_is_refused_not_made_positive(self):
        from django import forms
        with self.assertRaisesMessage(forms.ValidationError, 'kan ikke være mindre enn 0 kr'):
            self.clean('-500000')

    def test_empty_means_no_price(self):
        self.assertIsNone(self.clean(''))

    def test_quick_edit_refuses_a_decimal_price(self):
        plot = Plot.objects.create(number='7', price=900000)
        response = self.client.post(reverse('dashboard_plot_quick', args=[plot.pk]), {'price': '1500,50'},
                                    HTTP_ACCEPT='application/json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('hele kroner', response.json()['error'])
        self.assertEqual(Plot.objects.get(pk=plot.pk).price, 900000)

    def test_plot_form_saves_a_price_with_dots(self):
        self.client.post(reverse('dashboard_plot_create'), plot_data(price='1.250.000'))
        self.assertEqual(Plot.objects.get(number='7').price, 1250000)


# ------------------------------------------------------------------
# FINN links
# ------------------------------------------------------------------

class FinnLinkTests(DashboardTestCase):
    def test_backslash_trick_is_refused(self):
        from django import forms
        for url in ['https://evil.example\\@finn.no/', 'https://user@finn.no/', 'https://finn.no:8080/',
                    'javascript://finn.no/%0aalert(1)', 'ftp://www.finn.no/', 'https://finn.no.evil.example/',
                    'https://notfinn.no/']:
            with self.assertRaises(forms.ValidationError, msg=url):
                validate_finn_link(url)

    def test_real_finn_links_are_accepted(self):
        for url in ['https://www.finn.no/realestate/plots/ad.html?finnkode=1', 'https://finn.no/', 'http://m.finn.no/x', '']:
            self.assertEqual(validate_finn_link(url), url)

    def test_plot_link_log_line_reads_naturally(self):
        plot = Plot.objects.create(number='7', status='available')
        self.client.post(reverse('dashboard_finn'), {'action': 'plotlink_save', 'pk': plot.pk,
                                                     f'plot-{plot.pk}-finn_url': 'https://www.finn.no/ad?finnkode=7'})
        entry = ActivityLog.objects.get(url=reverse('dashboard_plot_edit', args=[plot.pk]))
        self.assertEqual((entry.action, entry.target), ('La inn FINN-lenke', 'Tomt 7'))
        self.assertContains(self.client.get(reverse('dashboard_activity')), 'La inn FINN-lenke – ')

    def test_finn_is_spelt_the_same_everywhere_in_the_dashboard(self):
        plot = Plot.objects.create(number='7', status='available', finn_url='https://www.finn.no/ad?finnkode=7')
        for url in [reverse('dashboard_plot_edit', args=[plot.pk]), reverse('dashboard_finn'), reverse('dashboard_plots')]:
            html = self.client.get(url).content.decode()
            self.assertNotIn('Finn-', html, url)
            self.assertNotIn('på Finn<', html, url)
        self.assertContains(self.client.get(reverse('dashboard_plot_edit', args=[plot.pk])), 'Åpne annonsen på FINN')


# ------------------------------------------------------------------
# Plots and categories
# ------------------------------------------------------------------

class PlotValidationTests(DashboardTestCase):
    def test_altitude_above_2500_is_refused(self):
        form = PlotForm(plot_data(altitude='9800'))
        self.assertIn('altitude', form.errors)

    def test_map_position_outside_the_map_is_shown_above_the_form(self):
        response = self.client.post(reverse('dashboard_plot_create'), plot_data(map_x='5000', map_y='300'))
        self.assertContains(response, 'Plasseringen i kartet er ugyldig.')
        self.assertFalse(Plot.objects.exists())

    def test_half_a_map_position_is_refused(self):
        form = PlotForm(plot_data(map_x='300', map_y=''))
        self.assertIn('Plasseringen i kartet er bare halvveis lagret', str(form.non_field_errors()))

    def test_a_position_inside_the_map_is_saved(self):
        self.client.post(reverse('dashboard_plot_create'), plot_data(map_x='300.5', map_y='999'))
        self.assertEqual(Plot.objects.get().map_x, 300.5)

    def test_duplicate_plot_numbers_are_refused_ignoring_case_and_spaces(self):
        Plot.objects.create(number='T3')
        form = PlotForm(plot_data(number=' t 3 '))
        self.assertIn('Det finnes allerede en tomt med nummer', str(form.errors['number']))

    def test_a_plot_can_be_saved_with_its_own_number(self):
        plot = Plot.objects.create(number='7')
        self.assertTrue(PlotForm(plot_data(number='7'), instance=plot).is_valid())

    def test_category_names_are_unique_whatever_the_case(self):
        PlotCategory.objects.create(name='Byggetrinn 3')
        form = PlotCategoryForm({'name': 'byggetrinn 3'})
        self.assertIn('Det finnes allerede en kategori med dette navnet.', str(form.errors['name']))

    def test_a_category_can_change_the_case_of_its_own_name(self):
        category = PlotCategory.objects.create(name='byggetrinn 3')
        self.assertTrue(PlotCategoryForm({'name': 'Byggetrinn 3'}, instance=category).is_valid())


class CostItemTests(TestCase):
    def test_percent_over_100_is_refused(self):
        form = CostItemForm({'label': 'Gebyr', 'amount': '', 'percent': '150'})
        self.assertIn('percent', form.errors)

    def test_negative_percent_is_refused(self):
        form = CostItemForm({'label': 'Gebyr', 'amount': '', 'percent': '-5'})
        self.assertIn('Skriv en prosent fra 0 til 99,99', str(form.errors['percent']))

    def test_negative_amount_is_refused(self):
        form = CostItemForm({'label': 'Strøm', 'amount': '-45000', 'percent': ''})
        self.assertIn('Beløpet kan ikke være mindre enn 0 kr.', str(form.errors['amount']))

    def test_a_field_error_is_not_joined_by_the_either_or_error(self):
        form = CostItemForm({'label': 'Gebyr', 'amount': '', 'percent': 'abc'})
        self.assertIn('percent', form.errors)
        self.assertFalse(form.non_field_errors())

    def test_a_valid_percent_is_saved(self):
        self.assertTrue(CostItemForm({'label': 'Dokumentavgift', 'amount': '', 'percent': '2,5'}).is_valid())


# ------------------------------------------------------------------
# Activity log
# ------------------------------------------------------------------

class ActivityHistoryTests(DashboardTestCase):
    def test_bulk_change_shows_in_each_plots_history(self):
        plots = [Plot.objects.create(number=n) for n in ('1', '2')]
        self.client.post(reverse('dashboard_plots_bulk'), {'plots': [p.pk for p in plots], 'status': 'sold'})
        for plot in plots:
            response = self.client.get(reverse('dashboard_plot_edit', args=[plot.pk]))
            self.assertContains(response, f'Markerte tomt {plot.number} som solgt')

    def test_bulk_change_logs_nothing_for_plots_that_already_had_the_status(self):
        sold = Plot.objects.create(number='1', status='sold')
        free = Plot.objects.create(number='2')
        self.client.post(reverse('dashboard_plots_bulk'), {'plots': [sold.pk, free.pk], 'status': 'sold'})
        self.assertEqual(list(ActivityLog.objects.values_list('target', flat=True)), ['Tomt 2'])

    def test_bulk_category_move_shows_in_the_plots_history(self):
        plot = Plot.objects.create(number='5')
        category = PlotCategory.objects.create(name='Byggetrinn 2')
        self.client.post(reverse('dashboard_plots_bulk'), {'plots': [plot.pk], 'action': 'category', 'category': category.pk})
        self.assertContains(self.client.get(reverse('dashboard_plot_edit', args=[plot.pk])), 'Flyttet tomt 5 til «Byggetrinn 2»')

    def post_data(self, post, **kwargs):
        data = {'title': post.title, 'author': '', 'excerpt': '', 'text': post.text, 'image_alt': '',
                'meta_title': '', 'meta_description': ''}
        if post.is_published:
            data['is_published'] = 'on'
        if getattr(post, 'published_at', None):
            # The form also sends the date as it was shown, so an untouched date isn't a change
            shown = timezone.localtime(post.published_at).strftime('%Y-%m-%dT%H:%M')
            data['published_at'] = data['initial-published_at'] = shown
        data.update(kwargs)
        return {k: v for k, v in data.items() if v is not None}

    def test_publishing_a_news_post_is_logged_as_publishing(self):
        post = Blog.objects.create(title='Nye tomter', text='<p>Tekst</p>', is_published=False)
        self.client.post(reverse('dashboard_blog_edit', args=[post.pk]), self.post_data(post, is_published='on'))
        self.assertEqual(ActivityLog.objects.get().action, 'Publiserte nyhet')

    def test_unpublishing_a_news_post_is_logged_as_unpublishing(self):
        post = Blog.objects.create(title='Nye tomter', text='<p>Tekst</p>', is_published=True)
        self.client.post(reverse('dashboard_blog_edit', args=[post.pk]), self.post_data(post, is_published=None))
        self.assertEqual(ActivityLog.objects.get().action, 'Avpubliserte nyhet')

    def test_saving_a_news_post_without_changes_logs_nothing(self):
        post = Blog.objects.create(title='Nye tomter', text='<p>Tekst</p>', is_published=True)
        response = self.client.post(reverse('dashboard_blog_edit', args=[post.pk]), self.post_data(post), follow=True)
        self.assertContains(response, 'Ingen endringer å lagre.')
        self.assertFalse(ActivityLog.objects.exists())

    def test_news_form_with_an_error_shows_the_cleaned_text_again(self):
        post = Blog.objects.create(title='Nye tomter', text='<p>Tekst</p>')
        response = self.client.post(reverse('dashboard_blog_edit', args=[post.pk]),
                                    self.post_data(post, title='', text='<p>Hei</p><img src=x onerror=alert(1)>'))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'onerror')
        self.assertContains(response, '&lt;p&gt;Hei&lt;/p&gt;')


class PruneLogsTests(TestCase):
    def run_command(self, *args):
        out = io.StringIO()
        call_command('prune_logs', *args, stdout=out)
        return out.getvalue()

    def setUp(self):
        old_attempt = LoginAttempt.objects.create(ip='203.0.113.9', username='haakon')
        LoginAttempt.objects.filter(pk=old_attempt.pk).update(created_at=timezone.now() - timedelta(days=91))
        LoginAttempt.objects.create(ip='203.0.113.9', username='haakon')
        old_entry = ActivityLog.objects.create(action='Endret status', target='Kari Nordmann')
        ActivityLog.objects.filter(pk=old_entry.pk).update(created_at=timezone.now() - timedelta(days=30 * 24 + 1))
        ActivityLog.objects.create(action='Logget inn')

    def test_old_rows_are_deleted_and_recent_ones_kept(self):
        output = self.run_command()
        self.assertEqual((LoginAttempt.objects.count(), ActivityLog.objects.count()), (1, 1))
        self.assertIn('Deleted 2 rows in total.', output)

    def test_dry_run_deletes_nothing(self):
        output = self.run_command('--dry-run')
        self.assertEqual((LoginAttempt.objects.count(), ActivityLog.objects.count()), (2, 2))
        self.assertIn('Would delete 1 login attempts.', output)

    def test_running_twice_does_no_harm(self):
        self.run_command()
        self.assertIn('Deleted 0 rows in total.', self.run_command())


# ------------------------------------------------------------------
# Files: replaced uploads don't linger, shared ones are kept
# ------------------------------------------------------------------

class FileCleanupTests(DashboardTestCase):
    url = reverse('dashboard_field')

    def doc_post(self, doc, upload):
        return self.client.post(self.url, {
            'action': 'doc_save', 'pk': doc.pk, f'doc-{doc.pk}-title': doc.title,
            f'doc-{doc.pk}-file': upload, f'doc-{doc.pk}-is_published': 'on',
        })

    def test_replacing_a_document_removes_the_old_file(self):
        doc = FieldDocument.objects.create(title='Plan', file=pdf_file('gammel.pdf'))
        old_path = doc.file.path
        self.doc_post(doc, pdf_file('ny.pdf'))
        doc.refresh_from_db()
        self.assertFalse(os.path.exists(old_path))
        self.assertTrue(os.path.exists(doc.file.path))

    def test_a_file_another_document_still_uses_is_kept(self):
        doc = FieldDocument.objects.create(title='Plan', file=pdf_file('delt.pdf'))
        FieldDocument.objects.create(title='Kopi', file=doc.file.name)
        old_path = doc.file.path
        self.doc_post(doc, pdf_file('ny.pdf'))
        self.assertTrue(os.path.exists(old_path))

    def test_deleting_a_document_keeps_a_file_another_one_uses(self):
        doc = FieldDocument.objects.create(title='Plan', file=pdf_file('delt2.pdf'))
        FieldDocument.objects.create(title='Kopi', file=doc.file.name)
        self.client.post(self.url, {'action': 'doc_delete', 'pk': doc.pk})
        self.assertTrue(os.path.exists(doc.file.path))

    def blog_post(self, post, **kwargs):
        data = {'title': post.title, 'author': '', 'excerpt': '', 'text': '<p>Tekst</p>', 'image_alt': '',
                'meta_title': '', 'meta_description': ''}
        if getattr(post, 'published_at', None):
            data['published_at'] = timezone.localtime(post.published_at).strftime('%Y-%m-%dT%H:%M')
        data.update(kwargs)
        return self.client.post(reverse('dashboard_blog_edit', args=[post.pk]), data)

    def test_replacing_a_news_photo_removes_the_old_file(self):
        post = Blog.objects.create(title='Nyhet', text='<p>Tekst</p>', image=image_file('gammel.jpg'))
        old_path = post.image.path
        self.blog_post(post, image=image_file('ny.jpg'))
        self.assertFalse(os.path.exists(old_path))

    def test_removing_a_news_photo_removes_the_file(self):
        post = Blog.objects.create(title='Nyhet', text='<p>Tekst</p>', image=image_file('fjernes.jpg'))
        old_path = post.image.path
        self.blog_post(post, **{'image-clear': 'on'})
        post.refresh_from_db()
        self.assertFalse(post.image)
        self.assertFalse(os.path.exists(old_path))


# ------------------------------------------------------------------
# Rich text
# ------------------------------------------------------------------

class RichTextTests(TestCase):
    def test_protocol_relative_and_backslash_links_are_not_internal(self):
        for href in ['//evil.example/p', '/\\evil.example', '/\t/evil.example']:
            self.assertNotIn('href', sanitize_html(f'<a href="{href}">x</a>'), href)

    def test_internal_links_still_work(self):
        self.assertIn('href="/kontakt/"', sanitize_html('<a href="/kontakt/">Kontakt</a>'))

    def test_other_headings_become_allowed_headings_instead_of_running_together(self):
        self.assertEqual(sanitize_html('<h1>H1</h1><h4>h4</h4>'), '<h2>H1</h2><h3>h4</h3>')

    def test_pasted_blocks_become_paragraphs(self):
        self.assertEqual(sanitize_html('<div>Første</div><div>Andre</div>'), '<p>Første</p><p>Andre</p>')
        self.assertEqual(sanitize_html('<div><div>a</div><div>b</div></div>'), '<p>a</p><p>b</p>')

    def test_a_heading_ends_an_open_paragraph(self):
        self.assertEqual(sanitize_html('<div><h2>T</h2></div>'), '<h2>T</h2>')
        self.assertEqual(sanitize_html('<p>x<ul><li>a</li></ul></p>'), '<p>x</p><ul><li>a</li></ul>')

    def test_cleaning_twice_changes_nothing(self):
        once = sanitize_html('<div>a<b>b</b></div><h5>c</h5><a href="https://finn.no">d</a>')
        self.assertEqual(sanitize_html(once), once)
