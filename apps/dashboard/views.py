"""The client's dashboard at /dashboard/: inquiries (a small sales CRM), the plots for
sale with their sales map, the field info under the plot map (costs, documents), the FINN ads,
news posts and an activity log."""
import csv
import math
import re
from datetime import timedelta
from functools import wraps
from urllib.parse import quote

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.core.paginator import Paginator
from django.db.models import Count, Max, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.blog.models import Blog
from apps.core.ip import client_ip
from apps.core.models import PLOT_STREETS, CostItem, FieldDocument, FinnAd, Inquiry, InquiryNote, Plot, PlotCategory
from apps.core.seo import BUSINESS
from apps.core.views import wants_json

from .forms import (
    BlogForm, CostItemForm, DashboardLoginForm, FieldDocumentForm, FinnAdForm, InquiryNoteForm, PlotBulkForm,
    PlotCategoryForm, PlotFinnLinkForm, PlotForm, PlotQuickForm,
)
from .models import ActivityLog, LoginAttempt
from .templatetags.dashboard_tags import millions

# Login rate limiting: this many failed attempts from one IP address
# within the window locks that address out until the window has passed.
LOGIN_MAX_FAILURES = 5
# ... and this many for one username from any address, so a botnet with
# thousands of addresses still can't keep guessing one account's password
LOGIN_MAX_FAILURES_PER_USERNAME = 10
LOGIN_WINDOW = timedelta(minutes=15)

INQUIRIES_PER_PAGE = 50

CHART_WEEKS = 12
ACTIVITY_PAGE_SIZE = 300


def staff_required(view_func):
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated or not request.user.is_staff:
            if wants_json(request):
                # The plots list saves in the background: a redirect to the login page would
                # look like «no contact with the server» there, so say what happened instead
                return JsonResponse({'ok': False, 'error': 'Du er logget ut.'}, status=401)
            return redirect(reverse('dashboard_login'))
        return view_func(request, *args, **kwargs)
    return wrapper


def log_activity(request, action, target='', url=''):
    user = request.user if request.user.is_authenticated else None
    ActivityLog.objects.create(user=user, action=action, target=str(target)[:200], url=url)


def unlink_activity(url):
    """After something is deleted, its old log entries keep their text but stop linking to a page that is gone."""
    ActivityLog.objects.filter(url=url).update(url='')


def next_order(model):
    return (model.objects.aggregate(m=Max('order'))['m'] or 0) + 1


def delete_unused_file(model, field_name, name, storage):
    """Remove a replaced or cleared upload from media/ – unless another row still points at it
    (a duplicated item may share the file, and deleting it would break that one)."""
    if name and not model.objects.filter(**{field_name: name}).exists():
        storage.delete(name)


# ------------------------------------------------------------------
# Login
# ------------------------------------------------------------------

def login_lockout_minutes(ip, username, before_pk=None):
    """Minutes until this IP address and username may try again, or 0 when they may try now.
    With `before_pk`, only attempts made before that one count (see dashboard_login)."""
    now = timezone.now()
    failures = LoginAttempt.objects.filter(success=False, created_at__gte=now - LOGIN_WINDOW)
    if before_pk is not None:
        failures = failures.filter(pk__lt=before_pk)
    limits = [(failures.filter(ip=ip), LOGIN_MAX_FAILURES)] if ip else []
    if username:
        limits.append((failures.filter(username__iexact=username), LOGIN_MAX_FAILURES_PER_USERNAME))

    wait = timedelta(0)
    for attempts, limit in limits:
        count = attempts.count()
        if count < limit:
            continue
        # The lock lifts when enough failures have aged out of the window to get under the limit
        freeing = attempts.order_by('created_at').values_list('created_at', flat=True)[count - limit]
        wait = max(wait, freeing + LOGIN_WINDOW - now)
    if wait <= timedelta(0):
        return 0
    return max(1, math.ceil(wait.total_seconds() / 60))


def lockout_message(minutes):
    """5 -> 'For mange mislykkede forsøk. Prøv igjen om 5 minutter.' (and «1 minutt»)."""
    unit = 'minutt' if minutes == 1 else 'minutter'
    return f'For mange mislykkede forsøk. Prøv igjen om {minutes} {unit}.'


def dashboard_login(request):
    if request.user.is_authenticated and request.user.is_staff:
        return redirect(reverse('dashboard_home'))

    form = DashboardLoginForm(request.POST or None)
    error = None
    ip = client_ip(request) or None  # '' would never match itself in the database

    if request.method == 'POST':
        typed_username = request.POST.get('username', '').strip()[:150]
        wait = login_lockout_minutes(ip, typed_username)
        if wait:
            error = lockout_message(wait)
        elif form.is_valid():
            username = form.cleaned_data['username']
            # Stored as a failure before the password is checked, so guesses sent in parallel
            # all count, and only the ones that were within the limit get checked at all
            attempt = LoginAttempt.objects.create(ip=ip, username=username, success=False)
            wait = login_lockout_minutes(ip, username, before_pk=attempt.pk)
            if wait:
                attempt.delete()  # turned away without a check: must not stretch the lockout
                return render(request, 'dashboard/login.html', {'form': form, 'error': lockout_message(wait)})

            user = authenticate(request, username=username, password=form.cleaned_data['password'])
            if user is not None and user.is_staff:
                attempt.success = True
                attempt.save(update_fields=['success'])
                login(request, user)
                log_activity(request, 'Logget inn')
                return redirect(reverse('dashboard_home'))

            wait = login_lockout_minutes(ip, username)
            if wait:
                ActivityLog.objects.create(action='Innlogging sperret etter for mange forsøk', target=f'{username} ({ip})')
                error = lockout_message(wait)
            else:
                error = 'Feil brukernavn eller passord.'

    return render(request, 'dashboard/login.html', {'form': form, 'error': error})


@require_POST
def dashboard_logout(request):
    logout(request)
    return redirect(reverse('dashboard_login'))


# ------------------------------------------------------------------
# Overview
# ------------------------------------------------------------------

def weekly_inquiry_chart(weeks=CHART_WEEKS):
    """Inquiries per week for the last `weeks` weeks, as bars for a plain HTML/CSS chart."""
    today = timezone.localdate()
    this_monday = today - timedelta(days=today.weekday())
    first_monday = this_monday - timedelta(weeks=weeks - 1)

    counts = [0] * weeks
    dates = Inquiry.objects.filter(is_spam=False, created_at__date__gte=first_monday).values_list('created_at', flat=True)
    for created in dates:
        index = (timezone.localtime(created).date() - first_monday).days // 7
        if 0 <= index < weeks:
            counts[index] += 1

    peak = max(counts) or 1
    bars = []
    for i, count in enumerate(counts):
        start = first_monday + timedelta(weeks=i)
        bars.append({
            'week': start.isocalendar()[1],
            'start': start,
            'end': start + timedelta(days=6),
            'count': count,
            'height': round(count / peak * 100),
            'current': i == weeks - 1,
        })
    return {'bars': bars, 'peak': max(counts), 'total': sum(counts)}


def status_breakdown():
    raw = dict(Inquiry.objects.filter(is_spam=False).values_list('status').annotate(n=Count('id')))
    peak = max(raw.values(), default=0) or 1
    return [
        {'key': key, 'label': label, 'count': raw.get(key, 0), 'width': round(raw.get(key, 0) / peak * 100)}
        for key, label in Inquiry.STATUS_CHOICES
    ]


@staff_required
def dashboard_home(request):
    inbox = Inquiry.objects.filter(is_spam=False, is_archived=False)
    hour = timezone.localtime().hour
    if 5 <= hour < 10:
        greeting = 'God morgen'
    elif 10 <= hour < 18:
        greeting = 'God dag'
    else:
        greeting = 'God kveld'  # also late at night, never "God dag" at 02:00
    return render(request, 'dashboard/home.html', {
        'greeting': greeting,
        'today': timezone.localdate(),
        'inquiry_count': inbox.count(),
        'unread_count': inbox.filter(is_read=False).count(),
        'open_count': inbox.filter(status__in=['new', 'contacted', 'viewing', 'prospectus_sent']).count(),
        'plot_summary': plot_summary(),
        'map_plots': plot_map_data(Plot.objects.select_related('category')),
        'latest_inquiries': inbox[:5],
        'weekly': weekly_inquiry_chart(),
        'statuses': status_breakdown(),
        'recent_activity': ActivityLog.objects.select_related('user')[:6],
    })


# ------------------------------------------------------------------
# Inquiries
# ------------------------------------------------------------------

INQUIRY_BOXES = {
    'inbox': ('Innboks', Q(is_spam=False, is_archived=False)),
    'archive': ('Arkiv', Q(is_spam=False, is_archived=True)),
    'spam': ('Spam', Q(is_spam=True)),
}


@staff_required
def dashboard_inquiries(request):
    box = request.GET.get('box', 'inbox')
    if box not in INQUIRY_BOXES:
        box = 'inbox'
    status = request.GET.get('status', '')
    q = request.GET.get('q', '').strip()

    inquiries = Inquiry.objects.filter(INQUIRY_BOXES[box][1])
    status_counts = dict(inquiries.values_list('status').annotate(n=Count('id')))
    if status in dict(Inquiry.STATUS_CHOICES):
        inquiries = inquiries.filter(status=status)
    else:
        status = ''
    if q:
        inquiries = inquiries.filter(
            Q(name__icontains=q) | Q(email__icontains=q) | Q(phone__icontains=q) | Q(message__icontains=q)
        )

    if request.GET.get('export') == 'csv':
        return export_inquiries_csv(inquiries)

    boxes = [
        {'key': key, 'label': label, 'count': Inquiry.objects.filter(cond).count()}
        for key, (label, cond) in INQUIRY_BOXES.items()
    ]
    pipeline = [
        {'key': key, 'label': label, 'count': status_counts.get(key, 0)}
        for key, label in Inquiry.STATUS_CHOICES
    ]
    params = request.GET.copy()
    params.pop('export', None)
    params.pop('page', None)
    # Only the page on screen is split up – the Excel download above still gets every row
    page = Paginator(inquiries.select_related('plot'), INQUIRIES_PER_PAGE).get_page(request.GET.get('page'))
    return render(request, 'dashboard/inquiries.html', {
        'inquiries': page,
        'page': page,
        'box': box,
        'boxes': boxes,
        'pipeline': pipeline,
        'status': status,
        'q': q,
        'export_query': params.urlencode(),
        'page_query': params.urlencode(),
    })


# A cell starting with one of these is run as a formula when the file is opened in Excel,
# so a «name» like =HYPERLINK(...) typed into the contact form could do harm on the office PC
CSV_FORMULA_STARTS = ('=', '+', '-', '@', '\t', '\r')


def csv_safe(value):
    """'=1+1' -> "'=1+1"; 'Kari' -> 'Kari'. The apostrophe makes Excel show the text as typed."""
    value = str(value or '')
    return "'" + value if value.startswith(CSV_FORMULA_STARTS) else value


def export_inquiries_csv(inquiries):
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    filename = f'henvendelser-{timezone.localdate():%Y-%m-%d}.csv'
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    response.write('﻿')  # BOM so Excel opens æøå correctly
    writer = csv.writer(response, delimiter=';')
    writer.writerow(['Dato', 'Navn', 'E-post', 'Telefon', 'Interessert i', 'Tomt', 'Status', 'Arkivert', 'Spam', 'Beskjed'])
    for inquiry in inquiries.select_related('plot'):
        writer.writerow([
            timezone.localtime(inquiry.created_at).strftime('%d.%m.%Y %H:%M'),
            csv_safe(inquiry.name),
            csv_safe(inquiry.email),
            csv_safe(inquiry.phone),
            inquiry.get_interest_display(),
            csv_safe(inquiry.plot.number if inquiry.plot else ''),
            inquiry.get_status_display(),
            'Ja' if inquiry.is_archived else 'Nei',
            'Ja' if inquiry.is_spam else 'Nei',
            csv_safe(inquiry.message),
        ])
    return response


INQUIRY_TOGGLES = {
    'archive': ('is_archived', True, 'Arkiverte henvendelse', 'Henvendelsen ble arkivert.'),
    'unarchive': ('is_archived', False, 'Flyttet henvendelse til innboks', 'Henvendelsen ble flyttet til innboksen.'),
    'spam': ('is_spam', True, 'Merket henvendelse som spam', 'Henvendelsen ble merket som spam.'),
    'not_spam': ('is_spam', False, 'Fjernet spam-merking', 'Henvendelsen er ikke lenger merket som spam.'),
}

# Where a phone number stops and an extension or a second number starts:
# '482 58 000 ext. 5', '482 58 000 x5', '482 58 000 / 900 00 000', '482 58 000 eller 22 33 44 55'
PHONE_EXTRA_RE = re.compile(r'(?i)ext|x|#|tlf|tast|lokal|linje|eller|/|,|;')


def phone_for_link(raw):
    """'+47 (482) 58-000 ext. 5' -> '+4748258000', for tel: and sms: links.
    Only the first number counts; '' when there is no number at all."""
    first_digit = re.search(r'\d', raw or '')
    if not first_digit:
        return ''
    # Searched from the first digit, so a leading «Tlf. 482 58 000» keeps its number
    extra = PHONE_EXTRA_RE.search(raw, first_digit.start())
    number = raw[:extra.start()] if extra else raw
    digits = re.sub(r'\D', '', number)
    return ('+' if '+' in raw[:first_digit.start()] else '') + digits


def anonymise_inquiry_activity(inquiry, detail_url):
    """Take the customer's name out of the log lines about an inquiry that is being deleted.
    They keep what was done and when, now about «Henvendelse #12», and no longer link to the gone page."""
    ActivityLog.objects.filter(url=detail_url).update(target=f'Henvendelse #{inquiry.pk}', url='')


@staff_required
def dashboard_inquiry_detail(request, pk):
    inquiry = get_object_or_404(Inquiry, pk=pk)
    detail_url = reverse('dashboard_inquiry_detail', args=[inquiry.pk])

    if not inquiry.is_read:
        inquiry.is_read = True
        inquiry.save(update_fields=['is_read'])

    note_form = InquiryNoteForm()

    if request.method == 'POST':
        action = request.POST.get('action')

        if action == 'delete':
            # The customer asked to be forgotten (or it was junk): the log keeps that something
            # was deleted, but not their name – neither in this line nor in the older ones
            anonymise_inquiry_activity(inquiry, detail_url)
            inquiry.delete()
            log_activity(request, f'Slettet henvendelse #{pk}')
            messages.success(request, 'Henvendelsen ble slettet.')
            return redirect(reverse('dashboard_inquiries'))

        if action == 'status':
            new_status = request.POST.get('status')
            if new_status not in dict(Inquiry.STATUS_CHOICES):
                messages.error(request, 'Velg en av statusene i listen, og trykk «Lagre status» igjen.')
            elif new_status != inquiry.status:
                inquiry.status = new_status
                inquiry.save(update_fields=['status'])
                log_activity(request, f'Endret status til «{inquiry.get_status_display()}»', inquiry.name, detail_url)
                messages.success(request, f'Status endret til «{inquiry.get_status_display()}».')
            return redirect(detail_url)

        if action in INQUIRY_TOGGLES:
            field, value, log_text, message = INQUIRY_TOGGLES[action]
            setattr(inquiry, field, value)
            update = [field]
            if action == 'not_spam':
                inquiry.spam_reason = ''
                update.append('spam_reason')
            inquiry.save(update_fields=update)
            log_activity(request, log_text, inquiry.name, detail_url)
            messages.success(request, message)
            return redirect(detail_url)

        if action == 'delete_note':
            note_id = request.POST.get('note_id', '')
            # A stale or tampered form: nothing to delete, and no «deleted» message that isn't true
            deleted = 0
            if note_id.isdigit():
                deleted, _ = InquiryNote.objects.filter(inquiry=inquiry, pk=int(note_id)).delete()
            if deleted:
                log_activity(request, 'Slettet notat', inquiry.name, detail_url)
                messages.success(request, 'Notatet ble slettet.')
            else:
                messages.error(request, 'Fant ikke notatet. Kanskje det allerede er slettet?')
            return redirect(detail_url)

        if action != 'add_note':
            # An unknown button (e.g. an old copy of the page): say so instead of doing nothing quietly
            messages.error(request, 'Det gikk ikke å utføre handlingen. Last inn siden på nytt og prøv igjen.')
            return redirect(detail_url)

        note_form = InquiryNoteForm(request.POST)
        if note_form.is_valid():
            InquiryNote.objects.create(inquiry=inquiry, author=request.user, text=note_form.cleaned_data['text'])
            log_activity(request, 'La til notat', inquiry.name, detail_url)
            messages.success(request, 'Notatet ble lagret.')
            return redirect(detail_url)
        # An empty note falls through: the page is shown again with the error under the field

    first_name = inquiry.name.split()[0] if inquiry.name.strip() else ''
    signature = request.user.get_full_name() or request.user.username
    subject = f"Din henvendelse om {BUSINESS['name']}"
    greeting = f'Hei {first_name},' if first_name else 'Hei,'
    body = (
        f'{greeting}\n\nTakk for henvendelsen din.\n\n\n\n'
        f"Med vennlig hilsen\n{signature}\n{BUSINESS['company']}\nTlf. {BUSINESS['phone_display']}"
    )
    # quote() so an address like «kari@x.no?bcc=…» can't add fields to the e-mail
    email = quote(inquiry.email, safe='@')
    return render(request, 'dashboard/inquiry_detail.html', {
        'inquiry': inquiry,
        'mailto_plain': f'mailto:{email}',
        'mailto_url': f'mailto:{email}?subject={quote(subject)}&body={quote(body)}',
        'phone_clean': phone_for_link(inquiry.phone),
        'notes': inquiry.notes.select_related('author'),
        'note_form': note_form,
        'statuses': Inquiry.STATUS_CHOICES,
    })


# ------------------------------------------------------------------
# Plots
# ------------------------------------------------------------------

PLOT_SORTS = {
    'number': 'Tomtenummer',
    'price': 'Pris, lavest først',
    'price_desc': 'Pris, høyest først',
    'area_desc': 'Størst først',
    'updated': 'Sist endret',
}


PLOT_STATUS_PLURALS = {'available': 'Ledige', 'reserved': 'Reserverte', 'sold': 'Solgte'}


def plot_number_key(plot):
    """'7' < '11' < 'T3': numbers in numeric order, then the rest alphabetically."""
    digits = re.match(r'\d+', plot.number)
    return (0, int(digits.group()), plot.number) if digits else (1, 0, plot.number)


def sort_plots(plots, sort):
    plots = sorted(plots, key=plot_number_key)
    if sort == 'price':
        plots.sort(key=lambda p: (p.price is None, p.price or 0))
    elif sort == 'price_desc':
        plots.sort(key=lambda p: p.price or 0, reverse=True)
    elif sort == 'area_desc':
        plots.sort(key=lambda p: p.area_m2 or 0, reverse=True)
    elif sort == 'updated':
        plots.sort(key=lambda p: p.updated_at, reverse=True)
    return plots


def plot_summary():
    """Counts per status and what the plots still for sale are worth, for the overview and the list."""
    counts = dict(Plot.objects.values_list('status').annotate(n=Count('id')))
    prices = list(Plot.objects.filter(status='available', price__isnull=False).values_list('price', flat=True))
    total = sum(counts.values())
    return {
        'total': total,
        'statuses': [
            {'key': key, 'label': label, 'plural': PLOT_STATUS_PLURALS[key], 'count': counts.get(key, 0),
             'share': round(counts.get(key, 0) / total * 100) if total else 0}
            for key, label in Plot.STATUS_CHOICES
        ],
        'available': counts.get('available', 0),
        'sold': counts.get('sold', 0),
        'available_value': sum(prices),
        'price_from': min(prices, default=None),
        'price_to': max(prices, default=None),
    }


def plot_map_data(plots):
    """The plots for the dashboard's sales map (dashboard.js), as plain JSON-friendly values."""
    return [{
        'id': plot.pk,
        'number': plot.number,
        'status': plot.status,
        'statusLabel': plot.get_status_display(),
        'price': plot.price_display,
        'area': plot.area_display,
        'category': plot.category.name if plot.category else '',
        'x': plot.map_x,
        'y': plot.map_y,
        'rotation': plot.map_rotation,
        'shape': plot.map_shape,
        'url': reverse('dashboard_plot_edit', args=[plot.pk]),
    } for plot in plots if plot.is_on_map]


def back_to_plots(request):
    """Where to return after a change from the list: the same filtered list, else the plain one."""
    target = request.POST.get('next', '')
    if target and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()},
                                                  require_https=request.is_secure()):
        return target
    return reverse('dashboard_plots')


@staff_required
def dashboard_plots(request):
    all_plots = Plot.objects.select_related('category')
    plots = all_plots
    status = request.GET.get('status', '')
    category = request.GET.get('category', '')
    q = request.GET.get('q', '').strip()
    sort = request.GET.get('sort', 'number')

    if status in dict(Plot.STATUS_CHOICES):
        plots = plots.filter(status=status)
    else:
        status = ''
    if category == 'none':
        plots = plots.filter(category__isnull=True)
    elif category.isdigit():
        plots = plots.filter(category_id=int(category))
    else:
        category = ''
    if q:
        plots = plots.filter(Q(number__icontains=q) | Q(note__icontains=q))
    if sort not in PLOT_SORTS:
        sort = 'number'

    return render(request, 'dashboard/plots.html', {
        'plots': sort_plots(plots, sort),
        'summary': plot_summary(),
        'map_plots': plot_map_data(all_plots),
        'categories': PlotCategory.objects.annotate(plot_count=Count('plots')),
        'uncategorised': all_plots.filter(category__isnull=True).count(),
        'statuses': Plot.STATUS_CHOICES,
        'sorts': PLOT_SORTS,
        'f': {'status': status, 'category': category, 'q': q, 'sort': sort},
        'filtered': any([status, category, q]),
        'this_url': request.get_full_path(),
    })


def plot_change_text(plot, name):
    """The activity log line for one changed field."""
    if name == 'status':
        return f'Markerte tomt {plot.number} som {plot.get_status_display().lower()}'
    if name == 'price':
        return f'Endret prisen på tomt {plot.number} til {plot.price_display or "ingen pris"}'
    if name == 'area_m2':
        return f'Endret størrelsen på tomt {plot.number} til {plot.area_display or "ukjent"}'
    if name == 'category':
        if plot.category:
            return f'Flyttet tomt {plot.number} til «{plot.category.name}»'
        return f'Fjernet kategorien på tomt {plot.number}'
    return f'Oppdaterte tomt {plot.number}'


def form_error_text(form):
    return ' '.join(str(error) for errors in form.errors.values() for error in errors)


@staff_required
@require_POST
def dashboard_plot_quick(request, pk):
    """Change one or more of status, price, size and category straight from the list.
    Answers with JSON for the list's autosave, or redirects back for a plain form post."""
    plot = get_object_or_404(Plot.objects.select_related('category'), pk=pk)
    names = [name for name in PlotQuickForm.EDITABLE if name in request.POST]
    as_json = wants_json(request)
    if not names:
        if as_json:
            return JsonResponse({'ok': False, 'error': 'Ingenting å lagre.'}, status=400)
        return redirect(back_to_plots(request))

    form = PlotQuickForm.for_fields(names, request.POST, instance=plot)
    if not form.is_valid():
        error = form_error_text(form)
        if as_json:
            return JsonResponse({'ok': False, 'error': error, 'fields': list(form.errors)}, status=400)
        messages.error(request, f'Tomt {plot.number} ble ikke lagret: {error}')
        return redirect(back_to_plots(request))

    changed = form.changed_data
    if changed:
        form.save()
        edit_url = reverse('dashboard_plot_edit', args=[plot.pk])
        for name in changed:
            log_activity(request, plot_change_text(plot, name), str(plot), edit_url)

    texts = [plot_change_text(plot, name) + '.' for name in changed]
    if as_json:
        summary = plot_summary()
        return JsonResponse({
            'ok': True,
            'changed': changed,
            'message': ' '.join(texts) or 'Ingen endring.',
            'plot': {
                'status': plot.status,
                'statusLabel': plot.get_status_display(),
                'price': plot.price,
                'priceDisplay': plot.price_display,
                'area': plot.area_m2,
                'category': plot.category_id,
                'categoryName': plot.category.name if plot.category else '',
            },
            # The figures above the list follow along without a reload
            'summary': {
                **{item['key']: item['count'] for item in summary['statuses']},
                'value': millions(summary['available_value']),
            },
        })
    if texts:
        messages.success(request, ' '.join(texts))
    return redirect(back_to_plots(request))


@staff_required
@require_POST
def dashboard_plots_bulk(request):
    """Mark several plots sold (or another status), or move them to a category, in one go."""
    data = request.POST.copy()
    # «Merk som Solgt» etc. are buttons named status; «Flytt» sends action=category
    data.setdefault('action', 'status')
    form = PlotBulkForm(data)
    if not form.is_valid():
        messages.error(request, form_error_text(form))
        return redirect(back_to_plots(request))

    plots = sorted(form.cleaned_data['plots'], key=plot_number_key)
    numbers = ', '.join(p.number for p in plots)
    count = len(plots)
    noun = 'tomt' if count == 1 else 'tomter'
    selected = Plot.objects.filter(pk__in=[p.pk for p in plots])

    if form.cleaned_data['action'] == 'status':
        new_status = form.cleaned_data['status']
        if not new_status:
            messages.error(request, 'Velg hvilken status tomtene skal få.')
            return redirect(back_to_plots(request))
        field, value, changed = 'status', new_status, [p for p in plots if p.status != new_status]
        selected.update(status=new_status, updated_at=timezone.now())
        text = f'Markerte {count} {noun} som {dict(Plot.STATUS_CHOICES)[new_status].lower()}'
    else:
        category = form.cleaned_data['category']
        field, value, changed = 'category', category, [p for p in plots if p.category_id != (category.pk if category else None)]
        selected.update(category=category, updated_at=timezone.now())
        if category:
            text = f'Flyttet {count} {noun} til «{category.name}»'
        else:
            text = f'Fjernet kategorien på {count} {noun}'

    # One line per plot that really changed, linked to the plot, so it also shows in
    # that plot's «Historikk» – a single line for the whole list would never show there
    user = request.user if request.user.is_authenticated else None
    for plot in changed:
        setattr(plot, field, value)
    ActivityLog.objects.bulk_create([
        ActivityLog(user=user, action=plot_change_text(plot, field), target=str(plot),
                    url=reverse('dashboard_plot_edit', args=[plot.pk]))
        for plot in changed
    ])
    messages.success(request, f'{text} ({numbers}).')
    return redirect(back_to_plots(request))


@staff_required
@require_POST
def dashboard_plot_categories(request):
    """Add, rename or delete a plot category. Deleting keeps the plots, just without a category."""
    action = request.POST.get('action')
    target = reverse('dashboard_plots') + '#kategorier'

    if action == 'add':
        form = PlotCategoryForm(request.POST)
        if form.is_valid():
            category = form.save(commit=False)
            category.order = next_order(PlotCategory)
            category.save()
            log_activity(request, 'La til tomtekategori', category.name, target)
            messages.success(request, f'Kategorien «{category.name}» ble lagt til.')
        else:
            messages.error(request, form_error_text(form))
        return redirect(target)

    category_id = request.POST.get('category_id', '')
    # A tampered or stale form must give a 404, not a crash on a non-number
    category = get_object_or_404(PlotCategory, pk=int(category_id) if category_id.isdigit() else 0)
    if action == 'rename':
        old_name = category.name
        form = PlotCategoryForm(request.POST, instance=category)
        if form.is_valid():
            form.save()
            if category.name != old_name:
                log_activity(request, f'Endret navn på tomtekategori fra «{old_name}»', category.name, target)
                messages.success(request, f'«{old_name}» heter nå «{category.name}».')
        else:
            messages.error(request, form_error_text(form))
    elif action == 'delete':
        name = category.name
        count = category.plots.count()
        category.delete()
        log_activity(request, 'Slettet tomtekategori', name, target)
        left = f' {count} {"tomt står" if count == 1 else "tomter står"} nå uten kategori.' if count else ''
        messages.success(request, f'«{name}» ble slettet.{left}')
    return redirect(target)


def street_names():
    """The streets offered in the plot form: the field's own, plus any typed in by hand."""
    typed = Plot.objects.exclude(street='').values_list('street', flat=True)
    return sorted(set(street for _, _, street in PLOT_STREETS) | set(typed))


def other_plots_on_map(plot=None):
    """The other plots, drawn faintly in the plot form's map so a new one can be placed beside them."""
    plots = Plot.objects.filter(map_x__isnull=False, map_y__isnull=False)
    if plot is not None:
        plots = plots.exclude(pk=plot.pk)
    return [{'number': p.number, 'x': p.map_x, 'y': p.map_y, 'rotation': p.map_rotation, 'shape': p.map_shape}
            for p in plots]


@staff_required
def dashboard_plot_create(request):
    form = PlotForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        plot = form.save(commit=False)
        plot.order = next_order(Plot)
        plot.save()
        log_activity(request, 'La til tomt', str(plot), reverse('dashboard_plot_edit', args=[plot.pk]))
        messages.success(request, f'Tomt {plot.number} ble lagt til.')
        return redirect(reverse('dashboard_plots'))
    return render(request, 'dashboard/plot_form.html', {'form': form, 'plot': None, 'map_plots': other_plots_on_map(),
                                                        'plot_streets': street_names()})


@staff_required
def dashboard_plot_edit(request, pk):
    plot = get_object_or_404(Plot, pk=pk)
    edit_url = reverse('dashboard_plot_edit', args=[plot.pk])
    # Read before the form is checked: validating changes the plot in memory already
    old_photo = plot.photo.name
    form = PlotForm(request.POST or None, request.FILES or None, instance=plot)
    if request.method == 'POST' and form.is_valid():
        form.save()
        if old_photo != plot.photo.name:
            # A replaced or removed photo doesn't linger in media/
            delete_unused_file(Plot, 'photo', old_photo, plot.photo.storage)
        log_activity(request, 'Oppdaterte tomt', str(plot), edit_url)
        messages.success(request, f'Tomt {plot.number} ble oppdatert.')
        return redirect(reverse('dashboard_plots'))
    return render(request, 'dashboard/plot_form.html', {
        'form': form,
        'plot': plot,
        # The saved photo, not the one in a form that was just refused
        'current_photo': plot.photo.storage.url(old_photo) if old_photo else '',
        'map_plots': other_plots_on_map(plot),
        'plot_streets': street_names(),
        'inquiries': Inquiry.objects.filter(plot=plot, is_spam=False)[:10],
        'history': ActivityLog.objects.select_related('user').filter(url=edit_url)[:8],
    })


@staff_required
@require_POST
def dashboard_plot_delete(request, pk):
    plot = get_object_or_404(Plot, pk=pk)
    name, photo = str(plot), plot.photo
    unlink_activity(reverse('dashboard_plot_edit', args=[plot.pk]))
    plot.delete()
    delete_unused_file(Plot, 'photo', photo.name, photo.storage)
    log_activity(request, 'Slettet tomt', name)
    messages.success(request, f'«{name}» ble slettet.')
    return redirect(reverse('dashboard_plots'))


# ------------------------------------------------------------------
# The field: costs and documents (Feltinfo) and the FINN ads (own page), shown under the plot map
# ------------------------------------------------------------------

def field_page(request, cost_forms=None, doc_forms=None, new_cost=None, new_doc=None):
    """The Feltinfo page, with any form that just failed shown again with its errors."""
    cost_forms = cost_forms or {}
    doc_forms = doc_forms or {}
    costs = list(CostItem.objects.all())
    documents = list(FieldDocument.objects.all())
    fixed_total = sum(c.amount or 0 for c in costs if c.percent is None)
    return render(request, 'dashboard/field.html', {
        'costs': [(c, cost_forms.get(c.pk) or CostItemForm(instance=c, prefix=f'cost-{c.pk}')) for c in costs],
        'fixed_total': fixed_total,
        'new_cost': new_cost or CostItemForm(prefix='cost-new'),
        'documents': [(d, doc_forms.get(d.pk) or FieldDocumentForm(instance=d, prefix=f'doc-{d.pk}')) for d in documents],
        'new_doc': new_doc or FieldDocumentForm(prefix='doc-new', initial={'is_published': True}),
    })


def finn_page(request, ad_forms=None, new_ad=None, plot_forms=None):
    """Every FINN link on the homepage: the client's own ads, and the links on the plots for sale."""
    ad_forms = ad_forms or {}
    plot_forms = plot_forms or {}
    ads = list(FinnAd.objects.order_by('-category', 'order', '-created_at'))  # plots first, as on the website
    plots = list(Plot.objects.available())
    return render(request, 'dashboard/finn.html', {
        'ads': [(a, ad_forms.get(a.pk) or FinnAdForm(instance=a, prefix=f'ad-{a.pk}')) for a in ads],
        'new_ad': new_ad or FinnAdForm(prefix='ad-new', initial={'is_active': True}),
        'plots': [(p, plot_forms.get(p.pk) or PlotFinnLinkForm(instance=p, prefix=f'plot-{p.pk}')) for p in plots],
    })


# «cost_add», «ad_save», «doc_delete» … -> (model, form, form prefix, noun for the log, page, section on the page)
FIELD_ITEMS = {
    'cost': (CostItem, CostItemForm, 'cost', 'omkostning', 'dashboard_field', 'omkostninger'),
    'ad': (FinnAd, FinnAdForm, 'ad', 'FINN-annonse', 'dashboard_finn', 'annonser'),
    'doc': (FieldDocument, FieldDocumentForm, 'doc', 'dokument', 'dashboard_field', 'dokumenter'),
}


@staff_required
def dashboard_field(request):
    if request.method != 'POST':
        return field_page(request)
    return save_field_item(request, ('cost', 'doc'), field_page)


@staff_required
def dashboard_finn(request):
    if request.method != 'POST':
        return finn_page(request)
    if request.POST.get('action') == 'plotlink_save':
        return save_plot_finn_link(request)
    return save_field_item(request, ('ad',), finn_page)


def save_plot_finn_link(request):
    pk = request.POST.get('pk', '')
    plot = get_object_or_404(Plot, pk=int(pk) if pk.isdigit() else 0)
    form = PlotFinnLinkForm(request.POST, instance=plot, prefix=f'plot-{plot.pk}')
    if not form.is_valid():
        messages.error(request, 'Noe må rettes – se feltet som er merket.')
        return finn_page(request, plot_forms={plot.pk: form})
    if form.has_changed():
        form.save()
        # The activity page shows «action – target»: «La inn FINN-lenke – Tomt 7»
        action = 'La inn FINN-lenke' if plot.finn_url else 'Fjernet FINN-lenken'
        log_activity(request, action, str(plot), reverse('dashboard_plot_edit', args=[plot.pk]))
        messages.success(request, f'FINN-lenken for tomt {plot.number} ble lagret.')
    return redirect(reverse('dashboard_finn') + '#tomtelenker')


def save_field_item(request, kinds, show_page):
    """Add, save or delete one cost, FINN ad or document – the «action» says which, e.g. «ad_save»."""
    action = request.POST.get('action', '')
    kind, _, verb = action.partition('_')
    if kind not in kinds or verb not in ('add', 'save', 'delete'):
        return redirect(reverse(FIELD_ITEMS[kinds[0]][4]))
    model, form_class, prefix, noun, page, section = FIELD_ITEMS[kind]
    target = reverse(page) + f'#{section}'

    if verb == 'add':
        form = form_class(request.POST, request.FILES, prefix=f'{prefix}-new')
        if not form.is_valid():
            messages.error(request, 'Noe må rettes – se feltet som er merket.')
            return show_page(request, **{f'new_{kind}': form})
        item = form.save(commit=False)
        item.order = next_order(model)
        item.save()
        log_activity(request, f'La til {noun}', str(item), target)
        messages.success(request, f'«{item}» ble lagt til.')
        return redirect(target)

    pk = request.POST.get('pk', '')
    item = get_object_or_404(model, pk=int(pk) if pk.isdigit() else 0)
    if verb == 'delete':
        name = str(item)
        item.delete()
        if kind == 'doc':
            delete_unused_file(FieldDocument, 'file', item.file.name, item.file.storage)
        log_activity(request, f'Slettet {noun}', name, target)
        messages.success(request, f'«{name}» ble slettet.')
        return redirect(target)

    # Read before the form is checked: validating puts the new upload on the item already
    old_file = item.file.name if kind == 'doc' else None
    form = form_class(request.POST, request.FILES, instance=item, prefix=f'{prefix}-{item.pk}')
    if not form.is_valid():
        messages.error(request, 'Noe må rettes – se feltet som er merket.')
        return show_page(request, **{f'{kind}_forms': {item.pk: form}})
    if form.has_changed():
        form.save()
        if kind == 'doc' and old_file != item.file.name:
            # A replaced document doesn't linger in media/
            delete_unused_file(FieldDocument, 'file', old_file, item.file.storage)
        log_activity(request, f'Oppdaterte {noun}', str(item), target)
        messages.success(request, f'«{item}» ble lagret.')
    return redirect(target)


# ------------------------------------------------------------------
# News (blog)
# ------------------------------------------------------------------

@staff_required
def dashboard_blog(request):
    return render(request, 'dashboard/blog.html', {'posts': Blog.objects.all()})


@staff_required
def dashboard_blog_create(request):
    form = BlogForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        post = form.save()
        state = 'publisert' if post.is_published else 'lagret som utkast'
        log_activity(request, f'Opprettet nyhet ({state})', post.title, reverse('dashboard_blog_edit', args=[post.pk]))
        messages.success(request, f'Nyheten ble {state}.')
        return redirect(reverse('dashboard_blog_edit', args=[post.pk]))
    return render(request, 'dashboard/blog_form.html', {'form': form, 'post': None})


@staff_required
def dashboard_blog_edit(request, pk):
    post = get_object_or_404(Blog, pk=pk)
    edit_url = reverse('dashboard_blog_edit', args=[post.pk])
    # Read before the form is checked: validating changes the post in memory already
    was_published, old_image = post.is_published, post.image.name
    form = BlogForm(request.POST or None, request.FILES or None, instance=post)
    if request.method == 'POST' and form.is_valid():
        if not form.has_changed():
            messages.info(request, 'Ingen endringer å lagre.')
            return redirect(edit_url)
        form.save()
        if old_image != post.image.name:
            # A replaced or removed photo doesn't linger in media/
            delete_unused_file(Blog, 'image', old_image, post.image.storage)
        if post.is_published != was_published:
            action = 'Publiserte nyhet' if post.is_published else 'Avpubliserte nyhet'
            message = 'Nyheten er publisert.' if post.is_published else 'Nyheten er tatt av nettsiden og ligger som utkast.'
        else:
            action, message = 'Oppdaterte nyhet', 'Nyheten ble oppdatert.'
        log_activity(request, action, post.title, edit_url)
        messages.success(request, message)
        return redirect(edit_url)
    return render(request, 'dashboard/blog_form.html', {'form': form, 'post': post})


@staff_required
@require_POST
def dashboard_blog_delete(request, pk):
    post = get_object_or_404(Blog, pk=pk)
    title, image = post.title, post.image
    unlink_activity(reverse('dashboard_blog_edit', args=[post.pk]))
    post.delete()
    delete_unused_file(Blog, 'image', image.name, image.storage)
    log_activity(request, 'Slettet nyhet', title)
    messages.success(request, f'«{title}» ble slettet.')
    return redirect(reverse('dashboard_blog'))


# ------------------------------------------------------------------
# Activity log
# ------------------------------------------------------------------

@staff_required
def dashboard_activity(request):
    since = timezone.now() - timedelta(days=7)
    return render(request, 'dashboard/activity.html', {
        'entries': ActivityLog.objects.select_related('user')[:ACTIVITY_PAGE_SIZE],
        'failed_logins': LoginAttempt.objects.filter(success=False, created_at__gte=since).count(),
    })
