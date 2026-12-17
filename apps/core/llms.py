"""Builds llms.txt (a short summary) and llms-full.txt (the readable text of every public
page, as plain Markdown) for AI assistants.

Pages are rendered through their normal views, so llms-full.txt always matches what visitors see.
"""
from html.parser import HTMLParser

from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.backends.signed_cookies import SessionStore
from django.test import RequestFactory
from django.urls import resolve, reverse

from apps.blog.models import Blog

from .models import CostItem, FieldDocument, FinnAd, Plot
from .seo import BUSINESS, PARTNERS, faq_items, plot_url, site_url
from .sitemaps import PUBLIC_PAGES

# nav: the breadcrumbs inside <main> would only repeat the page title
SKIP_TAGS = {'script', 'style', 'noscript', 'svg', 'video', 'form', 'button', 'textarea', 'select', 'label', 'template', 'nav'}
# Elements that never have an end tag. Counting one into `skip` (as <input> once was) would hide
# everything after it – the whole page below the plot picker went missing that way.
VOID_TAGS = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'}
BLOCK_TAGS = {'p', 'div', 'section', 'article', 'header', 'footer', 'aside', 'blockquote', 'br', 'tr', 'dt', 'dd'}
HEADINGS = {'h1': '#', 'h2': '##', 'h3': '###', 'h4': '####'}

# (URL name, link text, short description) for the llms.txt link list
PAGE_SUMMARIES = [
    ('tomter', 'Tomter', 'Hyttetomter til salgs på Brakastølen: priser, hyttegrender, høyde over havet og tomtekart.'),
    ('hyttetomter_valdres', 'Hyttetomter i Valdres', 'Hva du bør sjekke før du kjøper hyttetomt i Valdres, hva det koster, og ledige tomter på Vaset.'),
    ('hytter', 'Hytter', 'Nøkkelferdige hytter fra Tinde Hytter, Leve Hytter og andre samarbeidspartnere.'),
    ('om_vaset', 'Om Vaset', 'Om Vaset i Vestre Slidre: veien hit, butikker og servering, natur, årstider og avstander.'),
    ('aktiviteter', 'Aktiviteter', 'Alpint, langrenn, sykkel, fotturer og fiske på Vaset, med lenker til skiføre og webkamera.'),
    ('om_oss', 'Om oss', 'Om utbygger Tranberg Utvikling AS, hvordan et kjøp foregår, og samarbeidspartnere.'),
    ('nyheter', 'Nyheter', 'Nyheter fra Brakastølen.'),
    ('kontakt', 'Kontakt', 'Be om prospekt eller avtal visning.'),
]

# How a purchase works – the same steps as «Slik kjøper du tomt» on /tomter/
BUYING_STEPS = [
    'Ta kontakt på telefon, e-post eller kontaktskjemaet – eller velg en tomt i tomtekartet.',
    'Få prospekt med pris på de ledige tomtene og de prosjekterte nøkkelferdige hyttene.',
    'Personlig visning på Brakastølen, så du ser utsikten og solforholdene selv.',
    'Oppgjøret gjøres av EIE Fjellmegleren Fagernes. Finansiering kan ordnes med SpareBank 1 Hallingdal Valdres.',
    'Ingen byggeklausul: bygg med egne tegninger, eller velg en nøkkelferdig hytte fra leverandørene.',
]


class MainText(HTMLParser):
    """Collect the text inside <main> as Markdown-ish lines."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_main = False
        self.skip = 0
        self.lines = []
        self.current = ''
        self.prefix = ''

    def flush(self):
        # Soft hyphens only help line-breaking in the browser; remove them from the text
        text = ' '.join(self.current.replace('­', '').split())
        # Skip lines that are only numbering, like "01"
        if text.isdigit():
            text = ''
        if text:
            self.lines.append(self.prefix + text)
        self.current = ''
        self.prefix = ''

    def handle_starttag(self, tag, attrs):
        if tag == 'main':
            self.in_main = True
            return
        if not self.in_main:
            return
        if tag in VOID_TAGS:
            if tag == 'br':
                self.current += ' '
            return
        if tag in SKIP_TAGS:
            self.skip += 1
            return
        if tag in HEADINGS:
            self.flush()
            self.lines.append('')
            self.prefix = HEADINGS[tag] + ' '
        elif tag == 'li':
            self.flush()
            self.prefix = '- '
        elif tag in BLOCK_TAGS:
            self.flush()

    def handle_endtag(self, tag):
        if tag == 'main':
            self.flush()
            self.in_main = False
            return
        if not self.in_main:
            return
        if tag in VOID_TAGS:
            return
        if tag in SKIP_TAGS:
            self.skip = max(0, self.skip - 1)
            return
        if tag in HEADINGS or tag == 'li' or tag in BLOCK_TAGS:
            self.flush()

    def handle_data(self, data):
        if self.in_main and not self.skip:
            self.current += ' ' + data


def page_text(path):
    request = RequestFactory().get(path)
    request.user = AnonymousUser()
    request.session = SessionStore()
    match = resolve(path)
    response = match.func(request, *match.args, **match.kwargs)
    if hasattr(response, 'render'):
        response.render()
    if response.status_code != 200:
        return ''
    parser = MainText()
    parser.feed(response.content.decode('utf-8'))
    parser.flush()

    # Drop repeated lines (buttons and labels that appear twice) and extra blank lines
    lines, seen = [], set()
    for line in parser.lines:
        if line and not line.startswith('#'):
            if line in seen:
                continue
            seen.add(line)
        if line == '' and (not lines or lines[-1] == ''):
            continue
        lines.append(line)
    return '\n'.join(lines).strip()


def fact_lines():
    b = BUSINESS
    return [
        f"- Utbygger og grunneier: {b['company']} (org.nr. {b['org_number_display']})",
        f"- {b['manager_title']}: {b['manager']}",
        f"- {b['contact_title']}: {b['contact_name']}, telefon {b['phone_display']}",
        f"- Telefon: {b['phone_display']}",
        f"- E-post: {b['email']}",
        f"- Beliggenhet: {b['place_name']}, {b['municipality']} kommune, {b['region']}",
        f"- Adresse til hyttefeltet: {b['place_street']}, {b['place_postal_code']} {b['place_city']}",
        f"- Forretningsadresse: {b['street']}, {b['postal_code']} {b['city']}",
        f"- Tomter fra: {b['price_from_display']} + omkostninger",
        f"- Høyde: {b['altitude']}",
        f"- Avstand: Fagernes {b['distances']['Fagernes']}, Oslo {b['distances']['Oslo']}",
        f"- Kjøretid: {', '.join(f'{place} {time}' for place, time in b['drive_times'].items())}",
        f"- Butikk (Joker Vaset) {b['shop_distance']} unna, Vaset skiheiser {b['ski_centre_distance']} unna",
    ]


def plot_line(plot):
    """'- [Hyttetomt 21](…/tomter/21/): 1 400 m², ca. 960 moh., 950 000 kr, Brakastøllie'."""
    facts = [
        plot.area_display,
        f'ca. {plot.altitude} moh.' if plot.altitude else '',
        plot.price_display or 'pris på forespørsel',
        plot.street,
    ]
    return f"- [Hyttetomt {plot.number}]({site_url()}{plot_url(plot)}): {', '.join(f for f in facts if f)}"


def build_llms_summary():
    url = site_url()
    b = BUSINESS
    lines = [
        f"# {b['name']} – {b['tagline']}",
        '',
        f"> {b['description']}",
        '',
        'Brakastølen ligger høyt og flott ved Panoramavegen mellom Valdres og Hemsedal, med åpent fjellandskap '
        'og utsikt mot Jotunheimen. Tomtene fordeler seg på mindre hyttegrender, og det er ingen byggeklausul. '
        f"Utbygger er {b['company']}, som også leverer nøkkelferdige hytter sammen med faste samarbeidspartnere.",
        '',
        '## Kontakt',
        *fact_lines(),
        f"- Kontaktskjema og visning: {url}{reverse('kontakt')}",
        f"- Fullstendig tekstinnhold for AI: {url}/llms-full.txt",
        '',
        '## Sider',
    ]
    lines += [f'- [{label}]({url}{reverse(name)}): {text}' for name, label, text in PAGE_SUMMARIES]
    lines.append('')

    available = list(Plot.objects.public().available())
    if available:
        lines += ['## Ledige tomter', f'{len(available)} ledige tomter akkurat nå. Tomtekart: {url}{reverse("tomter")}', '']
        lines += [plot_line(plot) for plot in available]
        lines.append('')

    lines.append('## Slik kjøper du tomt')
    lines += [f'{i}. {step}' for i, step in enumerate(BUYING_STEPS, start=1)]
    lines.append('')

    costs = list(CostItem.objects.all())
    if costs:
        lines.append('## Omkostninger i tillegg til tomteprisen')
        lines += [f'- {c.label}: {c.amount_display}' for c in costs]
        lines.append('')

    documents = FieldDocument.objects.filter(is_published=True)
    if documents:
        lines.append('## Reguleringsplan')
        lines += [f'- [{doc.title}]({url}{doc.file.url})' for doc in documents]
        lines.append('')

    ads = FinnAd.objects.filter(is_active=True)
    plot_ads = [f'- [{ad.title}]({ad.url})' for ad in ads if ad.category == 'plot']
    plot_ads += [f'- [Hyttetomt {plot.number}]({plot.finn_url})'
                 for plot in Plot.objects.public().available().exclude(finn_url='')]
    cabin_ads = [f'- [{ad.title}]({ad.url})' for ad in ads if ad.category == 'cabin']
    for heading, items in [('## Tomter på FINN', plot_ads), ('## Hytter på FINN', cabin_ads)]:
        if items:
            lines += [heading, *items, '']

    lines.append('## Samarbeidspartnere')
    for role, group, companies in PARTNERS:
        names = ', '.join(f'[{name}]({url})' if url else name for name, url in companies)
        lines.append(f'- {role}: {group}: {names}' if group else f'- {role}: {names}')
    lines.append('')

    lines.append('## Ofte stilte spørsmål')
    for item in faq_items():
        lines += [f"### {item['question']}", item['answer'], '']
    return '\n'.join(lines)


def build_llms_full():
    url = site_url()
    b = BUSINESS
    parts = [
        f"# {b['name']} – fullstendig innhold",
        '',
        f"> {b['description']}",
        '',
        f'Dette er hele tekstinnholdet på nettsiden, samlet for AI-assistenter. Kortversjon: {url}/llms.txt',
        '',
        '## Fakta',
        *fact_lines(),
        '',
    ]

    pages = [reverse(name) for name in PUBLIC_PAGES]
    pages += [post.get_absolute_url() for post in Blog.objects.public()]

    for path in pages:
        text = page_text(path)
        if not text:
            continue
        parts += ['---', '', f'Kilde: {url}{path}', '', text, '']
    return '\n'.join(parts)
