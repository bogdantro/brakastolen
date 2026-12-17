"""SEO data shared by every page: business facts (NAP), structured data (JSON-LD), FAQ and partners.

Keep the business facts here only, so name, address and phone are identical
everywhere – search engines and AI assistants compare them across the web.
Facts come from the old website and Brønnøysundregistrene (checked 20.10.2026).
"""
from django.conf import settings
from django.templatetags.static import static
from django.urls import NoReverseMatch, reverse

from .models import CostItem, format_number_decimal
from .text import format_nok

BUSINESS = {
    # The brand visitors know; the legal company behind it is Tranberg Utvikling AS
    'name': 'Brakastølen',
    'tagline': 'Vaset i Valdres',
    'company': 'Tranberg Utvikling AS',
    'legal_name': 'TRANBERG UTVIKLING AS',
    'org_number': '925233498',
    'org_number_display': '925 233 498',
    'description': (
        'Hyttetomter på Brakastølen, Vaset i Vestre Slidre, Valdres – 900 til 1050 meter over havet, '
        'med utsikt mot Jotunheimen og sol fra morgen til kveld. Tomter fra 900 000 kr, '
        'uten byggeklausul, og nøkkelferdige hytter fra utvalgte leverandører.'
    ),
    'phone': '+4748258000',
    'phone_display': '482 58 000',
    'email': 'post@brakastolen.no',
    # Daily manager and chair of the board (brreg.no). Founder is not listed publicly.
    'manager': 'Haakon Bernhard Edland',
    'manager_title': 'Daglig leder',
    # The person buyers talk to (the client's own wording, 22.10.2026)
    'contact_name': 'Haakon B. Edland',
    'contact_title': 'Tomteselger',
    # Took many of the photos on the site – credited in the footer (client feedback 28.10.2026)
    'photographer': 'Pål Harald Uthus',
    'photographer_company': 'Uthus Photography',
    'founding_date': '2020-06-09',
    'founding_year': '2020',
    'employees': None,  # not registered in brreg.no
    # Registered business address (brreg.no) – the company has no office at Vaset
    'street': 'Tranbergvegen 31',
    'postal_code': '2819',
    'city': 'Gjøvik',
    'region': 'Innlandet',
    'country': 'NO',
    # The cabin area itself
    'place_name': 'Brakastølen, Vaset',
    'place_street': 'Brakastølvegen',
    'place_postal_code': '2960',
    'place_city': 'Røn',
    'municipality': 'Vestre Slidre',
    # The middle of the plots: geo.plan_to_latlon of the plots' average position on the site plan,
    # checked against Kartverket's addresses on Brakastøllie and Øyebakkin (27.10.2026).
    'latitude': 61.01754,
    'longitude': 8.94333,
    'maps_url': 'https://www.google.com/maps/search/?api=1&query=61.01754%2C8.94333',
    # Norgeskart (Kartverket) uses UTM zone 33 – the same point, converted with Kartverket's own service
    'norgeskart_url': 'https://norgeskart.no/#!?project=norgeskart&layers=1002&zoom=14&lat=6779884&lon=172925'
                      '&markerLat=6779884&markerLon=172925&p=searchOptionsPanel',
    'area_served': ['Vaset', 'Vestre Slidre', 'Valdres', 'Innlandet'],
    'services': [
        'Hyttetomter', 'Nøkkelferdige hytter', 'Hytteprosjekter', 'Tomteutvikling',
    ],
    'price_from': 900000,
    'price_from_display': '900 000 kr',
    'altitude': '900–1050 moh.',
    'distances': {
        'Fagernes': 'ca. 18 km',
        'Oslo': 'ca. 200 km',
    },
    # Driving distance and time from Brakastølvegen 112, fastest route (Google Maps, 17.12.2026)
    'shop_distance': 'ca. 5 km',         # Joker Vaset: 5.3 km
    'ski_centre_distance': 'ca. 7 km',   # Vaset skiheiser: 6.7 km
    'drive_times': {
        'Fagernes': 'rundt en halv time',
        'Beitostølen': 'rundt en time',
        'Hemsedal': 'rundt en time',
        'Oslo': 'litt over tre timer',
    },
    # Google has a listing, «Brakastølen hytteområde», but with a wrong phone number (17.12.2026).
    # Add its address here when the listing is corrected: until then it would tell Google that the
    # wrong number is ours too.
    'same_as': [],
}

# Partners named on the old website ("Våre samarbeidspartnere på Brakastølen"):
# (role, group name or '', [(company, website or '')]). Every company links to its own website
# (client feedback 05.11.2026).
PARTNERS = [
    ('Hytteleverandør', '', [('Tinde Hytter', 'https://www.tindehytter.no')]),
    ('Hytteleverandør', 'FAUN Gruppen', [
        ('Leve Hytter', 'https://www.levehytter.no'),
        ('Telemarkhytter', 'https://telemarkhytter.no'),
        ('Øverbygg', 'https://overbygg.no'),
        ('Nordlyshytter', 'https://nordlyshytter.no'),
        ('Familiehytta', 'https://familiehytta.no'),
    ]),
    ('Hytteleverandør', '', [('Slidre Bygg & Prosjektering', 'https://www.slidre-bygg.no')]),
    ('Byggmester', '', [('RH Kvalitetsbygg AS', 'https://www.rhkvalitetsbygg.no')]),
    ('Opparbeidelse av tomt og grunnmur', '', [('VA Entreprenør AS', 'https://va-as.no')]),
    ('Planlegging av hytte på tomt', '', [('Plan og Oppmåling Valdres AS', 'https://pov.no')]),
    ('Finansiering', '', [('SpareBank 1 Hallingdal Valdres', 'https://www.sparebank1.no/nb/hallingdal.html')]),
    ('Oppgjørsmegler', '', [('EIE Fjellmegleren Fagernes', 'https://eie.no/eiendom/kontorer/eie-fjellmegleren-fagernes')]),
    ('Byggesak', '', [('Vestre Slidre kommune', 'https://www.vestre-slidre.kommune.no')]),
]

# The cabin suppliers and builders shown as cards on the homepage («Våre hytteleverandører»).
# Texts written from each company's own website (read 22.10.2026); photos from those sites are
# in static/images/suppliers/. Tinde and Leve get a large card (FEATURED_SUPPLIERS: their section
# on the Hytter page is the next field); the rest a smaller one. The last field is the photo's alt text
# (what it shows – the suppliers' photos are from their own sites, not necessarily from Vaset).
# (name, what they are, text, link, photo[, anchor], alt)
FEATURED_SUPPLIERS = [
    ('Tinde Hytter', 'Stedet for dine beste stunder',
     'Serier av kvalitetshytter, alle med hver sine særtrekk – bygget spesielt for deg og dine.',
     'https://www.tindehytter.no', 'images/projects/tinde-vaset-3939.jpg', 'tinde',
     'Stue med store vinduer og fjellutsikt i Tinde-hytte på Vaset'),
    ('Leve Hytter', 'Tidløst design og solid håndverk',
     'Hytteserien Vy er tegnet sammen med en av Norges fremste arkitekter, i flere grunnmodeller og størrelser.',
     'https://www.levehytter.no', 'images/projects/leve-hytter-vy-overblikk.jpg', 'leve',
     'Hytte fra Leve Hytter, serien Vy, i vinterlandskap med skiløpere'),
]
SUPPLIERS = [
    ('Telemarkhytter', 'Hytteleverandør i FAUN Gruppen',
     'Nøkkelferdige hytter på ett plan, med hems eller oppstue – tilpasset dine behov, med rådgivere fra første møte.',
     'https://telemarkhytter.no', 'images/suppliers/telemarkhytter.jpg',
     'Mørk hytte med torvtak og terrasse i sommerfjellet, fra Telemarkhytter'),
    ('Øverbygg', 'Hytteleverandør i FAUN Gruppen',
     'Skreddersydde tømmerhytter i ekte norsk laft fra Snåsa – over 1400 hytter og boliger levert gjennom mer enn 35 år.',
     'https://overbygg.no', 'images/suppliers/overbygg.jpg',
     'Laftet tømmerhytte med torvtak og stor veranda i kveldssol, fra Øverbygg'),
    ('Nordlyshytter', 'Hytteleverandør i FAUN Gruppen',
     'Mye lys og luft og store vindusflater. Leveres som byggesett, elektroklare eller nøkkelferdige hytter.',
     'https://nordlyshytter.no', 'images/suppliers/nordlyshytter.jpg',
     'Hytte med torvtak og store vindusflater i solnedgang, fra Nordlyshytter'),
    ('Familiehytta', 'Hytteleverandør i FAUN Gruppen',
     'Over 5000 leverte hytter, på ett plan eller med hems – en trygg prosess fra første møte til nøkkel i døra.',
     'https://familiehytta.no', 'images/suppliers/familiehytta.jpg',
     'Mørk hytte i snødekt skog med lys i vinduene, fra Familiehytta'),
    ('Slidre Bygg & Prosjektering', 'Totalentreprenør i Vestre Slidre',
     'Lokalt forankret totalentreprenør med 18 ansatte og lang erfaring med arkitekttegnede prosjekter.',
     'https://www.slidre-bygg.no', 'images/suppliers/slidrebygg.jpg',
     'Moderne hytte med store glassflater i vinterlandskap, fra Slidre Bygg & Prosjektering'),
    ('RH Kvalitetsbygg', 'Byggmester på Lillehammer',
     'Sentralt godkjent byggmester med over 20 års erfaring – spesialister på laft og stavlaft, fra grunnarbeid til nøkkelferdig.',
     'https://www.rhkvalitetsbygg.no', 'images/suppliers/rhkvalitetsbygg.jpg',
     'Stor laftet hytte med glassfasade og torvtak på fjellet, fra RH Kvalitetsbygg'),
    # Added at the client's request (06.11.2026); text and photo from va-as.no
    ('VA Entreprenør', 'Maskinentreprenør fra Valdres',
     'Opparbeider tomt og grunnmur – totalleverandør av grunn- og gravearbeid, infrastruktur, betong og fundamentering.',
     'https://va-as.no', 'images/suppliers/va-entreprenor.jpg',
     'Gravemaskin og dumper fra VA Entreprenør i arbeid i et snødekt hyttefelt'),
]

# What a one-off total looks like for the cheapest plot. The costs come from Dashboard → Feltinfo;
# the plot price is BUSINESS['price_from'], which must be raised here when the cheapest plot is sold.
def price_example():
    """{'price': '900 000 kr', 'fixed': '90 000 kr', 'percent': '2,5 % dokumentavgift',
    'percent_amount': '22 500 kr', 'total': '1 012 500 kr'}, or None when the cost table is empty."""
    costs = list(CostItem.objects.all())
    fixed = sum(c.amount or 0 for c in costs if c.percent is None)
    shares = [c for c in costs if c.percent]  # a cost of 0 % would give a line without an amount
    if not fixed or not shares:
        return None
    price = BUSINESS['price_from']
    total = price + fixed + sum(price * c.percent / 100 for c in shares)

    def nok(amount):
        # Spaces that never break, so a sentence can't end a line on «1» and go on with «012 500 kr»
        return format_nok(amount).replace(' ', '\xa0')

    return {
        'price': nok(price),
        'fixed': nok(fixed),
        'percent': ' og '.join(f'{format_number_decimal(c.percent)}\xa0% {c.label.lower()}' for c in shares),
        'percent_amount': nok(total - price - fixed),
        'total': nok(total),
    }


# 'about_plots' marks the questions /tomter/ shows as well. Use faq_items(), not this list, on a
# page: it adds the total price.
FAQ = [
    {
        'about_plots': True,
        'question': 'Hva koster en hyttetomt på Brakastølen?',
        'answer': f"Tomtene har pris fra {BUSINESS['price_from_display']} pluss omkostninger. Ta kontakt for prospekt med pris på de ledige tomtene.",
    },
    {
        'about_plots': True,
        'question': 'Er det byggeklausul på tomtene?',
        'answer': 'Nei, det er ingen byggeklausul på tomtene. Vi bistår likevel gjerne med et nøkkelferdig hytteprosjekt hvis du ønsker det.',
    },
    {
        # Only what the zoning rules say (§ 0 A, 2020). What is finished at each plot is not
        # confirmed by the client yet.
        'about_plots': True,
        'question': 'Er det vann og avløp på tomtene?',
        'answer': (
            'Reguleringsplanen sier at nye hytter skal kobles til offentlig vann og avløp, og at strøm, vei, vann og '
            'avløp må være på plass før kommunen gir byggetillatelse. Spør oss om hva som er klart på tomten du ser på.'
        ),
    },
    {
        'about_plots': True,
        'question': 'Hvor høyt ligger tomtene, og hvordan er solforholdene?',
        'answer': 'Alle tomtene ligger 900–1050 meter over havet, med utsikt i 180 grader mot Jotunheimen og sol fra morgen til kveld.',
    },
    {
        'question': 'Kan dere levere en nøkkelferdig hytte?',
        'answer': (
            'Ja. Sammen med utvalgte samarbeidspartnere som Tinde Hytter og Leve Hytter leverer vi nøkkelferdige '
            'hytteprosjekter. Har du egne tegninger, bruker vi et lokalt byggmesterfirma. Du velger tomt og hyttemodell, '
            'så tar vi oss av hele byggeprosessen til hytta står ferdig.'
        ),
    },
    {
        'question': 'Hvor ligger Brakastølen?',
        'answer': (
            f"Brakastølen ligger på Vaset i {BUSINESS['municipality']} kommune, ved Panoramavegen mellom Valdres og Hemsedal – "
            f"{BUSINESS['distances']['Fagernes']} nordvest for Fagernes og {BUSINESS['distances']['Oslo']} fra Oslo."
        ),
    },
    {
        'about_plots': True,
        'question': 'Hvor lang tid tar det å kjøre til Brakastølen?',
        'answer': (
            f"Fra Oslo tar det {BUSINESS['drive_times']['Oslo']}. Fra Fagernes tar det {BUSINESS['drive_times']['Fagernes']}, "
            f"og fra Beitostølen og Hemsedal {BUSINESS['drive_times']['Hemsedal']}. Det er {BUSINESS['shop_distance']} til "
            f"butikk på Vaset og {BUSINESS['ski_centre_distance']} til Vaset skiheiser."
        ),
    },
    {
        'question': 'Hva kan man gjøre på Vaset?',
        'answer': (
            'Vaset skiheiser har 9 nedfarter, og løypenettet for langrenn er på ca. 120 km. '
            'Om sommeren kan du sykle rundt Vasetvatnet, følge Mjølkevegen eller gå til toppen av Synet på 1137 moh.'
        ),
    },
    {
        'question': 'Hvordan avtaler jeg visning?',
        'answer': (
            f"Ring grunneier og utbygger på {BUSINESS['phone_display']}, send e-post til {BUSINESS['email']} "
            'eller fyll ut kontaktskjemaet, så avtaler vi en personlig visning.'
        ),
    },
]


def faq_items(about_plots=False):
    """The questions to show, with the total price worked out from the cost table. about_plots=True
    gives only those about buying a plot, for /tomter/."""
    items = [item for item in FAQ if item.get('about_plots') or not about_plots]
    example = price_example()
    if example:
        items.insert(1, {
            'question': 'Hva blir totalprisen når jeg kjøper tomt?',
            'answer': (
                f"I tillegg til tomteprisen kommer {example['fixed']} i engangsavgifter og {example['percent']}. "
                f"En tomt til {example['price']} koster altså {example['total']} til sammen. "
                'Kommunens gebyrer når du bygger, kommer utenom.'
            ),
        })
    return items


def site_url():
    return settings.SITE_URL.rstrip('/')


def absolute(url):
    """Turn '/static/x.jpg' or '/media/x.jpg' into a full https URL."""
    if not url:
        return ''
    if url.startswith('http'):
        return url
    return site_url() + url


def organization_id():
    return site_url() + '/#organization'


def place_id():
    return site_url() + '/#place'


def business_schema():
    """The company. An Organization, not a LocalBusiness: its address is the office in Gjøvik,
    while the coordinates and map belong to the cabin area – that is the #place node."""
    b = BUSINESS
    data = {
        '@type': 'Organization',
        '@id': organization_id(),
        'name': b['name'],
        'alternateName': b['company'],
        'legalName': b['legal_name'],
        'description': b['description'],
        'url': site_url() + '/',
        # Dark logo on a solid background: the white logo was invisible where Google shows it
        'logo': {
            '@type': 'ImageObject',
            'url': absolute(static('images/logo/logo-schema.png')),
            'width': 512,
            'height': 512,
        },
        'image': absolute(static('images/hero/hero-1-tranberg-utvikling-vaset.jpg')),
        'telephone': b['phone'],
        'email': b['email'],
        'identifier': {
            '@type': 'PropertyValue',
            'propertyID': 'Organisasjonsnummer',
            'value': b['org_number'],
        },
        'address': {
            '@type': 'PostalAddress',
            'streetAddress': b['street'],
            'postalCode': b['postal_code'],
            'addressLocality': b['city'],
            'addressRegion': b['region'],
            'addressCountry': b['country'],
        },
        'areaServed': [{'@type': 'Place', 'name': place} for place in b['area_served']],
        'knowsAbout': b['services'] + ['Hytte på Vaset', 'Hyttefelt i Valdres'],
        'foundingDate': b['founding_date'],
        'employee': {'@type': 'Person', 'name': b['manager'], 'jobTitle': b['manager_title']},
        'contactPoint': {
            '@type': 'ContactPoint',
            'name': f"{b['contact_name']}, {b['contact_title'].lower()}",
            'telephone': b['phone'],
            'email': b['email'],
            'contactType': 'sales',
            'areaServed': 'NO',
            'availableLanguage': ['Norwegian'],
        },
        'location': {'@id': place_id()},
    }
    if b['same_as']:
        data['sameAs'] = b['same_as']
    return data


def place_schema():
    """The cabin area itself, so map and AI searches for 'Brakastølen' find the right spot."""
    b = BUSINESS
    return {
        '@type': 'Place',
        '@id': place_id(),
        'name': b['place_name'],
        'description': 'Hyttefelt på Vaset i Vestre Slidre, Valdres, 900–1050 moh., ved Panoramavegen mellom Valdres og Hemsedal.',
        'address': {
            '@type': 'PostalAddress',
            'streetAddress': b['place_street'],
            'postalCode': b['place_postal_code'],
            'addressLocality': b['place_city'],
            'addressRegion': b['region'],
            'addressCountry': b['country'],
        },
        'geo': {'@type': 'GeoCoordinates', 'latitude': b['latitude'], 'longitude': b['longitude']},
        'hasMap': b['maps_url'],
        'containedInPlace': {'@type': 'AdministrativeArea', 'name': f"{b['municipality']} kommune"},
    }


def website_schema():
    return {
        '@type': 'WebSite',
        '@id': site_url() + '/#website',
        'url': site_url() + '/',
        'name': f"{BUSINESS['name']} – {BUSINESS['tagline']}",
        'inLanguage': 'nb-NO',
        'publisher': {'@id': organization_id()},
    }


def breadcrumb_schema(items):
    """items: list of (name, path) after the home page, e.g. [('Tomter', '/tomter/')]."""
    crumbs = [('Hjem', '/')] + list(items)
    return {
        '@type': 'BreadcrumbList',
        'itemListElement': [
            {'@type': 'ListItem', 'position': i, 'name': name, 'item': absolute(path)}
            for i, (name, path) in enumerate(crumbs, start=1)
        ],
    }


def service_schema(name, description, path, service_type=None):
    return {
        '@type': 'Service',
        '@id': absolute(path) + '#service',
        'name': name,
        'serviceType': service_type or name,
        'description': description,
        'url': absolute(path),
        'provider': {'@id': organization_id()},
        'areaServed': {'@id': place_id()},
    }


def faq_schema(faq=None):
    return {
        '@type': 'FAQPage',
        'mainEntity': [
            {
                '@type': 'Question',
                'name': item['question'],
                'acceptedAnswer': {'@type': 'Answer', 'text': item['answer']},
            }
            for item in (faq or faq_items())
        ],
    }


# Plot status -> schema.org availability
PLOT_AVAILABILITY = {
    'available': 'https://schema.org/InStock',
    'reserved': 'https://schema.org/Reserved',
    'sold': 'https://schema.org/SoldOut',
}


def plot_url(plot):
    """The plot's own page ('/tomter/21/'), or its spot on /tomter/ if plots have no page of their own."""
    if hasattr(plot, 'get_absolute_url'):
        try:
            return plot.get_absolute_url()
        except NoReverseMatch:
            pass
    return f"{reverse('tomter')}#tomt-{plot.number}"


def plot_id(plot):
    """Stable @id for a plot, the same on /tomter/ and on the plot's own page."""
    url = absolute(plot_url(plot))
    return url if '#' in url else url + '#tomt'


def plot_facts(plot):
    """Area, height and view as schema.org PropertyValues, for the plots that have them."""
    facts = []
    if plot.area_m2:
        facts.append({'@type': 'PropertyValue', 'name': 'Tomteareal', 'value': plot.area_m2,
                      'unitCode': 'MTK', 'unitText': 'm²'})
    if plot.altitude:
        facts.append({'@type': 'PropertyValue', 'name': 'Høyde over havet', 'value': plot.altitude, 'unitText': 'moh.'})
    if plot.view_direction:
        facts.append({'@type': 'PropertyValue', 'name': 'Utsikt', 'value': plot.view_direction})
    return facts


def plot_offer_schema(plot):
    """One plot for sale: an Offer of a Product that is also a Place (a plot is land, not a
    building, so not Accommodation). Used on /tomter/ and on each plot's own page."""
    url = absolute(plot_url(plot))
    item = {
        '@type': ['Product', 'Place'],
        '@id': plot_id(plot),
        'name': f'Hyttetomt {plot.number}',
        'category': 'Hyttetomt',
        'url': url,
        'containedInPlace': {'@id': place_id()},
    }
    if plot.street:
        item['address'] = {
            '@type': 'PostalAddress',
            'streetAddress': plot.street,
            'postalCode': BUSINESS['place_postal_code'],
            'addressLocality': BUSINESS['place_city'],
            'addressCountry': BUSINESS['country'],
        }
    if plot.latlon:
        item['geo'] = {'@type': 'GeoCoordinates', 'latitude': round(plot.latlon[0], 5), 'longitude': round(plot.latlon[1], 5)}
    if facts := plot_facts(plot):
        item['additionalProperty'] = facts
    offer = {
        '@type': 'Offer',
        'name': f'Hyttetomt {plot.number}',
        'url': url,
        'availability': PLOT_AVAILABILITY.get(plot.status, PLOT_AVAILABILITY['available']),
        'seller': {'@id': organization_id()},
        'itemOffered': item,
    }
    # A sold plot's old price is no longer an offer anyone can take
    if plot.price and plot.status != 'sold':
        offer['price'] = plot.price
        offer['priceCurrency'] = 'NOK'
    return offer


def graph(*nodes):
    return {'@context': 'https://schema.org', '@graph': [n for n in nodes if n]}


def plot_schema(plot):
    """A plot's own page (/tomter/11/): the page, the plot as an Offer (plot_offer_schema, shared
    with /tomter/) and the breadcrumbs Hjem › Tomter › Tomt 11 – as one @graph."""
    path = plot.get_absolute_url()
    url = absolute(path)
    offer = plot_offer_schema(plot)
    offer['@id'] = url + '#offer'
    # The page shows «Solgt», not a sold plot's old price – the structured data must say the same
    if plot.status == 'sold':
        offer.pop('price', None)
        offer.pop('priceCurrency', None)
    crumbs = breadcrumb_schema([('Tomter', reverse('tomter')), (f'Tomt {plot.number}', path)])
    crumbs['@id'] = url + '#breadcrumb'
    page = {
        '@type': 'ItemPage',
        '@id': url + '#webpage',
        'url': url,
        'name': f"Tomt {plot.number} – hyttetomt på Vaset i Valdres",
        'inLanguage': 'nb-NO',
        'isPartOf': {'@id': site_url() + '/#website'},
        'mainEntity': {'@id': offer['@id']},
        'breadcrumb': {'@id': crumbs['@id']},
    }
    return graph(page, offer, crumbs)
