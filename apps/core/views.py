import logging
import os
import re

from django.conf import settings
from django.contrib import messages
from django.contrib.staticfiles import finders
from django.core.cache import cache, caches
from django.http import Http404, HttpResponse, HttpResponseServerError, JsonResponse
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.templatetags.static import static
from django.urls import reverse
from django.utils.cache import add_never_cache_headers
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache

from apps.blog.models import Blog

from .forms import InquiryForm
from .images import is_variant
from .ip import client_ip
from .models import CostItem, FieldDocument, FinnAd, Inquiry, Plot
from .seo import BUSINESS, FEATURED_SUPPLIERS, PARTNERS, SUPPLIERS, faq_items, price_example, site_url
from .spam import is_signed_form_token
from .text import format_nok, norwegian_slugify
from . import zapier

log = logging.getLogger(__name__)


# ------------------------------------------------------------------
# Error pages
# ------------------------------------------------------------------

def custom_404(request, exception):
    return render(request, '404.html', status=404)


def custom_500(request):
    # The full page needs the nav, footer and context processors. If any of that is
    # what broke, fall back to a standalone page so visitors still get a phone number.
    try:
        return render(request, '500.html', status=500)
    except Exception:
        log.exception('500 page failed, showing the standalone fallback')
        return HttpResponseServerError(render_to_string('500-fallback.html', {'business': BUSINESS}))


# ------------------------------------------------------------------
# Pages
# ------------------------------------------------------------------

HERO_EXTENSIONS = ('.webp', '.jpg', '.jpeg', '.png')


def natural_key(name):
    """'hero-10.jpg' sorts after 'hero-2.jpg'."""
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r'(\d+)', name)]


def hero_images():
    """Every image in static/images/hero, in natural order (hero-2 before hero-10), so the
    client adds a hero photo by dropping a file in the folder. Gives static paths
    ('images/hero/hero-1.jpg') for {% responsive_img … version=True %}, whose ?v= part changes
    when a file is replaced, so browsers never show an old cached photo. The smaller WebP
    copies made by build_responsive_images ('hero-1-800.webp') are not slides of their own."""
    folder = finders.find('images/hero')
    if not folder:
        return []
    names = os.listdir(folder)
    files = sorted((f for f in names if f.lower().endswith(HERO_EXTENSIONS) and not is_variant(f, names)),
                   key=natural_key)
    return ['images/hero/' + name for name in files]


def finn_ads():
    """Every FINN ad to show – the client's own list plus the available plots that have a Finn link –
    as {'plot': [...], 'cabin': [...]}."""
    ads = {'plot': [], 'cabin': []}
    for ad in FinnAd.objects.filter(is_active=True):
        ads[ad.category].append({'title': ad.title, 'kind': ad.kind, 'price': ad.price_display, 'url': ad.url})
    for plot in Plot.objects.public().available().exclude(finn_url='').select_related('category'):
        ads['plot'].append({'title': f'Hyttetomt {plot.number}', 'kind': ' – '.join(filter(None, ['Tomt', plot.street])),
                            'price': plot.price_display, 'url': plot.finn_url})
    return ads


def field_info():
    """The facts under the plot map: what comes on top of the plot price, the zoning documents,
    and every FINN ad, with plots and cabins in separate lists."""
    costs = list(CostItem.objects.all())
    fixed = [c for c in costs if c.percent is None]
    ads = finn_ads()
    return {
        'fixed_costs': fixed,
        'fixed_costs_total': format_nok(sum(c.amount or 0 for c in fixed)),
        'percent_costs': [c for c in costs if c.percent is not None],
        'documents': FieldDocument.objects.filter(is_published=True),
        # (heading, ads) – only the groups that have ads
        'finn_groups': [(heading, ads[key]) for key, heading in [('plot', 'Tomter'), ('cabin', 'Hytter')] if ads[key]],
    }


def plot_picker_context():
    """What core/plot-picker.html needs. Pages that include it must be @never_cache,
    because its viewing form carries a CSRF token."""
    plots = Plot.objects.public().select_related('category')
    return {
        'picker_plots': [plot.as_picker_data() for plot in plots],
        # The list and the map are in the page itself, so they work without JavaScript and
        # search engines see every plot and its link; plot-picker.js filters and sorts them.
        # In number order (2 before 10), as the picker's default sort.
        'picker_plot_list': sorted(plots, key=lambda plot: natural_key(plot.number)),
        'picker_form': InquiryForm(initial={'interest': 'viewing'}, auto_id='picker_%s'),
        'field': field_info(),
    }


# The activity carousel on the homepage, in order. Each slide links to its part of /aktiviteter/.
HOME_ACTIVITIES = [
    {'anchor': 'alpint', 'season': 'Vinter', 'title': 'Alpint', 'fact': '9', 'fact_label': 'nedfarter',
     'text': 'Vaset skiheiser har nedfarter i ulike vanskelighetsgrader – et flott alternativ for barnefamilier '
             'og de som vil øve på rails eller hopp.',
     'photo': 'images/misc/kiting-pa-vaset.jpg', 'alt': 'Snøkiting på fjellet ved Vaset'},
    {'anchor': 'langrenn', 'season': 'Vinter', 'title': 'Langrenn', 'fact': '120', 'fact_label': 'km løyper',
     'text': 'Preparerte løyper med to klassiske spor og skøytetrasé – fra lysløype i granskog til snaufjellet innenfor Gomobu.',
     'photo': 'images/misc/langrenn-vaset.jpg', 'alt': 'Preparerte langrennsløyper over snaufjellet ved Vaset'},
    {'anchor': 'langrenn', 'season': 'Vinter', 'title': 'Skitur til Synet', 'fact': '1137', 'fact_label': 'moh.',
     'text': 'Gå skiturer på slake vidder – og helt opp på toppen av Synet (Syni).',
     'photo': 'images/misc/vaset-vinter-svarthvit.jpg', 'alt': 'Vinterfjellet ved Vaset med preparerte skiløyper'},
    {'anchor': 'sykkel', 'season': 'Sommer', 'title': 'Sykkel', 'fact': 'Mjølkevegen', 'fact_label': 'nasjonal sykkelrute',
     'fact_is_word': True,
     'text': 'Flere titalls merkede sykkelløyper fra Gomobu for hele familien, og den nasjonale sykkelruta «Mjølkevegen».',
     'photo': 'images/projects/tinde-hytte-04-12031241.jpg', 'alt': 'Hytte med torvtak i sommerfjellet ved Vaset'},
]


@never_cache  # the plot picker's viewing form carries a CSRF token, which must never be stale
def hjemme(request):
    return render(request, 'core/index.html', {
        'hero_images': hero_images(),
        'latest_posts': Blog.objects.public()[:3],
        'featured_suppliers': FEATURED_SUPPLIERS,
        'suppliers': SUPPLIERS,
        'activities': HOME_ACTIVITIES,
        'faq': faq_items(),
        **plot_picker_context(),
    })


@never_cache  # the plot picker's viewing form carries a CSRF token, which must never be stale
def tomter(request):
    plots = Plot.objects.public().select_related('category')
    return render(request, 'core/tomter.html', {
        'plots': plots,
        'available_plots': plots.filter(status='available').count(),
        'faq': faq_items(about_plots=True),
        'price_example': price_example(),
        **plot_picker_context(),
    })


def hytter(request):
    return render(request, 'core/hytter.html', {'partners': PARTNERS, 'cabins_for_sale': finn_ads()['cabin']})


def hyttetomter_valdres(request):
    plots = Plot.objects.public().available().select_related('category')
    return render(request, 'core/hyttetomter-valdres.html', {
        'available_plots': sorted(plots, key=lambda plot: natural_key(plot.number)),
        'price_example': price_example(),
    })


def om_vaset(request):
    return render(request, 'core/om-vaset.html')


def aktiviteter(request):
    return render(request, 'core/aktiviteter.html')


def om_oss(request):
    return render(request, 'core/om-oss.html', {'partners': PARTNERS})


def personvern(request):
    return render(request, 'core/personvern.html')


# ------------------------------------------------------------------
# Plots: one page per plot (/tomter/11/)
# ------------------------------------------------------------------

# How much of the site plan the plot page's map shows around the plot (units of the 720 × 1000
# drawing). Same shape as the whole plan, so the map box keeps its size from plot to plot.
PLOT_MAP_VIEW = (360, 500)
PLAN_SIZE = (720, 1000)


def plot_map_view_box(plot):
    """'0 160 360 500' – the part of the plan around the plot, kept inside the drawing."""
    if not plot.is_on_map:
        return ''
    width, height = PLOT_MAP_VIEW
    left = min(max(plot.map_x - width / 2, 0), PLAN_SIZE[0] - width)
    top = min(max(plot.map_y - height / 2, 0), PLAN_SIZE[1] - height)
    return f'{left:g} {top:g} {width} {height}'


def plot_page_title(plot):
    """'Tomt 11 på Vaset – 1 600 m² hyttetomt | Brakastølen' (50–60 characters)."""
    size = f'{plot.area_display} hyttetomt' if plot.area_m2 else 'hyttetomt i Valdres'
    sold = ' (solgt)' if plot.status == 'sold' else ''
    return f"Tomt {plot.number} på Vaset – {size}{sold} | {BUSINESS['name']}"


def plot_page_description(plot):
    """120–155 characters from the plot's own facts, e.g. 'Tomt 11 på Brakastølen, Vaset: 1 600 m²
    hyttetomt, ca. 985 moh. ved Brakastølvegen. Pris 1 500 000 kr + omk. Avtal visning.'"""
    facts = ', '.join(filter(None, [
        f'{plot.area_display} hyttetomt' if plot.area_m2 else 'hyttetomt',
        f'{plot.altitude_display} ved {plot.street}' if plot.altitude and plot.street else plot.altitude_display or plot.street,
    ]))
    if plot.status == 'sold':
        text = f'Tomt {plot.number} på Brakastølen, Vaset er solgt ({facts}). Se de ledige hyttetomtene i kartet – med sol fra morgen til kveld.'
    elif plot.status == 'reserved':
        text = f'Tomt {plot.number} på Brakastølen, Vaset: {facts}. Tomten er reservert – se de ledige hyttetomtene, eller ta kontakt.'
    else:
        price = f'Pris {plot.price_display} + omk.' if plot.price else 'Ta kontakt for pris.'
        text = f'Tomt {plot.number} på Brakastølen, Vaset: {facts}. {price} Sol fra morgen til kveld – avtal visning.'
    if len(text) > 155:
        text = text[:154].rsplit(' ', 1)[0] + '…'
    return text


# A view that reads on after «Tomten har utsikt …»: a whole direction word, alone or with «mot …».
# «Sørlig utsikt» and «Nordfjellet» are not.
COMPASS_VIEW = re.compile(r'(utsikt\s+mot\s|((nord|sør)(øst|vest)?|øst|vest)($|\s+mot\s))', re.IGNORECASE)


def plot_page_intro(plot):
    """The plot in its own words, so the 54 pages are not copies of each other: 'Tomt 11 er en hyttetomt
    på 1 600 m² ved Brakastølvegen på Brakastølen, ca. 985 moh. Feltet ligger på Vaset …'"""
    size = f' på {plot.area_display}' if plot.area_m2 else ''
    street = f' ved {plot.street}' if plot.street else ''
    # altitude_display ends in «moh.», so that sentence needs no full stop of its own
    height = f', {plot.altitude_display}' if plot.altitude else '.'
    sentences = [f'Tomt {plot.number} er en hyttetomt{size}{street} på Brakastølen{height}']
    view = plot.view_direction.strip().rstrip('.')
    if COMPASS_VIEW.match(view):  # «Sørvest mot Jotunheimen», «Utsikt mot sør»
        direction = re.sub(r'^utsikt\s+', '', view, flags=re.IGNORECASE)
        sentences.append(f'Tomten har utsikt {direction[0].lower()}{direction[1:]}.')
    elif view:  # anything else the client typed, e.g. «180 grader utsikt»
        sentences.append(f'Utsikt: {view}.')
    sentences.append(f"Feltet ligger på Vaset i {BUSINESS['municipality']}, {BUSINESS['shop_distance']} fra butikk og "
                     'rundt en halv times kjøring fra Fagernes.')
    return ' '.join(sentences)


def find_plot(nummer):
    """The plot whose address part is nummer ('11', 't10', 'T10 ' all find plot T10), or None."""
    wanted = norwegian_slugify(nummer.strip())
    plots = sorted(Plot.objects.public().select_related('category'), key=lambda plot: natural_key(plot.number))
    for index, plot in enumerate(plots):
        if plot.slug == wanted:
            return plot, plots[index - 1] if index else None, plots[index + 1] if index + 1 < len(plots) else None
    return None, None, None


@never_cache  # the viewing request dialog carries a CSRF token, which must never be stale
def tomt_detail(request, nummer):
    plot, previous_plot, next_plot = find_plot(nummer)
    if plot is None:
        raise Http404('Ukjent tomt')
    # /tomter/T10/ and /tomter/t10 /: one address per plot, so Google never sees two copies
    if nummer != plot.slug:
        return redirect(plot.get_absolute_url(), permanent=True)
    return render(request, 'core/tomt.html', {
        'plot': plot,
        'previous_plot': previous_plot,
        'next_plot': next_plot,
        'map_plots': Plot.objects.public(),
        'map_view_box': plot_map_view_box(plot),
        'page_title': plot_page_title(plot),
        'page_description': plot_page_description(plot),
        'plot_intro': plot_page_intro(plot),
        'plot_data': plot.as_picker_data(),
        'picker_form': InquiryForm(initial={'interest': 'viewing', 'plot': plot.pk}, auto_id='picker_%s'),
        'field': field_info(),
    })


# ------------------------------------------------------------------
# Contact form
# ------------------------------------------------------------------

INQUIRY_RATE_LIMIT = 10       # inquiries per IP ...
INQUIRY_RATE_WINDOW = 60 * 60  # ... per hour; more than that counts as one spam signal


def over_rate_limit(request):
    # The 'ratelimit' cache is files on disk, shared by every gunicorn worker. In the default
    # in-memory cache each worker would count on its own, so a bot got three times the limit.
    counter = caches['ratelimit']
    key = f'inquiry-rate:{client_ip(request)}'
    try:
        counter.add(key, 0, INQUIRY_RATE_WINDOW)
        count = counter.incr(key)
    except ValueError:  # the key expired between add() and incr()
        count = 1
    except OSError:
        # The folder isn't writable (wrong owner, RATE_LIMIT_CACHE_DIR missing). The limit is
        # only one soft spam signal – never let it crash the request and lose a real customer.
        log.exception('Inquiry rate limit could not be counted – check RATE_LIMIT_CACHE_DIR')
        return False
    return count > INQUIRY_RATE_LIMIT


def wants_json(request):
    """The plot picker sends the viewing form in the background and asks for JSON."""
    return 'application/json' in request.headers.get('Accept', '')


@never_cache  # an old cached copy would carry a stale CSRF token and fail on submit
def kontakt(request):
    if request.method == 'POST':
        form = InquiryForm(request.POST)
        if not form.is_valid() and wants_json(request):
            errors = {name: [str(e) for e in errs] for name, errs in form.errors.items()}
            return JsonResponse({'error': 'Noe må rettes før forespørselen kan sendes.', 'fields': errors}, status=400)
        if form.is_valid():
            inquiry = form.save(commit=False)
            # Spam is kept out of the inbox, but the bot still sees the normal thank-you.
            # It lands in the dashboard's Spam folder, so a wrongly flagged customer is never lost.
            extra = ['many inquiries from same address'] if over_rate_limit(request) else []
            reason = form.spam_reason(extra)
            inquiry.is_spam = bool(reason)
            inquiry.spam_reason = reason[:200]
            inquiry.save()
            if reason:
                log.warning('Inquiry %s marked as spam: %s', inquiry.pk, reason)
            zapier.send_inquiry(inquiry)  # e-mail notice via Zapier – not for spam, never blocks the visitor
            thanks = 'Takk for henvendelsen! Vi tar kontakt med deg så snart som mulig.'
            if wants_json(request):
                return JsonResponse({'ok': True, 'message': thanks})
            # Shown as the thank-you popup (core/thanks-dialog.html), headed «Takk, Kari!»
            first_name = inquiry.name.split()[0] if inquiry.name.split() else ''
            messages.success(request, f'Takk, {first_name}!' if first_name else 'Takk!', extra_tags='inquiry-sent')
            return redirect(reverse('kontakt'))
    else:
        # "Avtal visning" links to /kontakt/?interesse=viewing so the right choice is ready.
        # A plot page without JavaScript adds &tomt=11, so the request still says which plot.
        interest = request.GET.get('interesse', '')
        initial = {'interest': interest} if interest in dict(Inquiry.INTEREST_CHOICES) else {}
        plot = find_plot(request.GET.get('tomt', ''))[0] if request.GET.get('tomt') else None
        if plot:
            initial['plot'] = plot.pk
        form = InquiryForm(initial=initial)
        return render_kontakt(request, form, plot=plot)
    return render_kontakt(request, form)


def render_kontakt(request, form, status=200, csrf_expired=False, plot=None):
    response = render(request, 'core/kontakt.html', {
        'form': form,
        'csrf_expired': csrf_expired,
        'chosen_plot': plot,
        **plot_picker_context(),
    }, status=status)
    add_never_cache_headers(response)
    return response


CSRF_EXPIRED_MESSAGE = 'Siden var utløpt. Last inn siden på nytt og prøv igjen.'


def csrf_failure(request, reason=''):
    """A form's token no longer matches the cookie – usually an old tab, the back button, or a
    dashboard login in another tab. Never a bare English 403:
    - the contact form comes back with what they typed and a fresh token, so one more click sends it;
    - the dashboard sends staff back to where they were (or to the login page) with a message;
    - anything else gets a calm Norwegian page with a link back."""
    if request.method == 'POST' and request.path == reverse('kontakt'):
        fields = InquiryForm._meta.fields
        initial = {name: request.POST.get(name, '') for name in fields}
        # Keep the time the form was first shown: a fresh one would make the quick second
        # «Send» this page asks for look «too fast», and put a real customer in the spam folder
        posted_token = request.POST.get('form_ts', '')
        if is_signed_form_token(posted_token):
            initial['form_ts'] = posted_token
        return render_kontakt(request, InquiryForm(initial=initial), status=403, csrf_expired=True)
    if wants_json(request):
        return JsonResponse({'error': CSRF_EXPIRED_MESSAGE}, status=403)
    if request.path.startswith('/dashboard/'):
        if not (request.user.is_authenticated and request.user.is_staff):
            messages.info(request, 'Siden var utløpt. Logg inn på nytt.')
            return redirect(reverse('dashboard_login'))
        messages.error(request, 'Siden var utløpt, så endringen ble ikke lagret. Prøv igjen.')
        back = request.headers.get('Referer', '')
        if url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
            return redirect(back)
        return redirect(reverse('dashboard_home'))
    # A path like "//evil.example" would make the link leave the site
    same_site = url_has_allowed_host_and_scheme(request.path, allowed_hosts={request.get_host()})
    response = render(request, 'core/csrf-failure.html', {'back_url': request.path if same_site else '/'}, status=403)
    add_never_cache_headers(response)
    return response


# ------------------------------------------------------------------
# SEO files: robots.txt and llms.txt
# ------------------------------------------------------------------

AI_CRAWLERS = [
    'GPTBot', 'OAI-SearchBot', 'ChatGPT-User', 'ClaudeBot', 'Claude-User', 'Claude-SearchBot',
    'PerplexityBot', 'Perplexity-User', 'Google-Extended', 'Applebot-Extended', 'CCBot', 'Bingbot',
]

LLMS_FULL_CACHE_SECONDS = 60 * 60


def favicon(request):
    """Browsers ask for /favicon.ico by themselves (e.g. on the sitemap), whatever the page links to.
    static() gives the live file name, with its content hash. Not permanent: browsers keep a 301
    forever, and the hashed name changes whenever the icon does."""
    return redirect(static('images/favicon/favicon.ico'))


def gone(request):
    """Old WordPress files (/wp-content/uploads/…) that no longer exist: 410 Gone, so Google drops
    them faster than after a 404. Visitors still get the helpful not-found page."""
    return render(request, '404.html', status=410)


def robots_txt(request):
    if not settings.ALLOW_INDEXING:
        # Test/staging domain: keep every search engine and AI crawler out
        return HttpResponse('User-agent: *\nDisallow: /\n', content_type='text/plain; charset=utf-8')
    lines = [
        'User-agent: *',
        'Allow: /',
        'Disallow: /dashboard/',
        'Disallow: /admin/',
        '',
        '# AI assistants and AI search are welcome to read and cite the site',
    ]
    for bot in AI_CRAWLERS:
        lines += [f'User-agent: {bot}', 'Allow: /', 'Disallow: /dashboard/', 'Disallow: /admin/', '']
    lines += [f'Sitemap: {site_url()}/sitemap.xml', '']
    return HttpResponse('\n'.join(lines), content_type='text/plain; charset=utf-8')


def llms_txt(request):
    """A plain-text summary for AI assistants (https://llmstxt.org)."""
    from .llms import build_llms_summary
    return HttpResponse(build_llms_summary(), content_type='text/plain; charset=utf-8')


def llms_full_txt(request):
    """Full text of every public page for AI assistants. Cached for an hour."""
    from .llms import build_llms_full
    text = cache.get('llms_full_txt')
    if text is None:
        text = build_llms_full()
        cache.set('llms_full_txt', text, LLMS_FULL_CACHE_SECONDS)
    return HttpResponse(text, content_type='text/plain; charset=utf-8')
