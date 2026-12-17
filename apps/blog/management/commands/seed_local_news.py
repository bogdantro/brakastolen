"""Publish the five news posts from the SEO plan (docs/seo-plan-brakastolen.pdf, section 5).

    python manage.py seed_local_news            # publish the posts that don't exist yet
    python manage.py seed_local_news --dry-run  # only show what would be published

Each post answers something people search for and links to the plots. The price example is worked
out from the costs in Dashboard → Feltinfo at the moment the command runs. A post whose title
already exists is skipped, so text the client has changed in the dashboard is never overwritten.
A post the client has deleted or given a new title is published again, so run the command once.

Facts checked 17.12.2026: the zoning rules for Brakastølen (2020), vestre-slidre.kommune.no,
valdres.no, gomobu.no, vestre-slidre-fjellstyre.no, vasetloypene.no and sporet.no.
"""
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.core.files import File
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.blog.models import Blog
from apps.core.richtext import sanitize_html
from apps.core.seo import BUSINESS, price_example

STATIC_IMAGES = Path(settings.BASE_DIR) / 'static' / 'images'


def cost_text():
    """The price post. Without costs in the dashboard it explains what to ask for instead."""
    example = price_example()
    if example:
        total = (
            f'<p>Tomtene på Brakastølen har pris fra {example["price"]}. Med engangsavgifter og '
            f'{example["percent"]} blir regnestykket for en tomt til den prisen slik:</p>'
            f'<ul><li>Tomt: {example["price"]}</li>'
            f'<li>Engangsavgifter: {example["fixed"]}</li>'
            f'<li>{example["percent"][0].upper()}{example["percent"][1:]}: {example["percent_amount"]}</li>'
            f'<li><strong>Til sammen: {example["total"]}</strong></li></ul>'
        )
    else:
        total = f'<p>Tomtene på Brakastølen har pris fra {BUSINESS["price_from_display"]} pluss omkostninger. Ta kontakt for en full oversikt.</p>'
    return (
        '<p>Når du sammenligner hyttetomter, er det totalprisen som teller. Prisen i annonsen er bare en del av den. '
        'Her ser du hva som kommer i tillegg når du kjøper hyttetomt på Brakastølen på Vaset.</p>'
        '<h2>Et regneeksempel</h2>' + total +
        '<h2>Hva dekker engangsavgiftene?</h2>'
        '<p>De dekker blant annet anleggsbidrag for strøm, kart og måleforretning, vei og innmelding til Vasetløypene. '
        'Hele listen finner du under tomtekartet på <a href="/tomter/#omkostninger">siden med hyttetomter</a>.</p>'
        '<p>Dokumentavgiften går til staten og regnes av tomteprisen. Jo dyrere tomt, jo høyere blir den.</p>'
        '<h2>Hva kommer når du bygger?</h2>'
        '<p>Selve hytta og grunnarbeidet kommer i tillegg. Det gjør også kommunens gebyrer for byggesak og for tilkobling '
        'til vann og avløp. Satsene endres fra år til år, så sjekk dem hos '
        '<a href="https://www.vestre-slidre.kommune.no/">Vestre Slidre kommune</a> før du setter opp budsjettet.</p>'
        '<h2>Spørsmål du bør stille</h2>'
        '<ul><li>Hva er med i prisen, og hva betaler jeg ved siden av?</li>'
        '<li>Hva er ført frem til tomten?</li>'
        '<li>Er det byggeklausul? På Brakastølen er det ikke det.</li></ul>'
    )


BUILDING_TEXT = (
    '<p>Har du funnet en hyttetomt på Vaset? Da er det Vestre Slidre kommune som behandler byggesaken. '
    'Slik går veien fra tomt til ferdig søknad på Brakastølen.</p>'
    '<h2>1. Les reguleringsplanen</h2>'
    '<p>Planen bestemmer hva du kan bygge. For Brakastølen sier den blant annet dette:</p>'
    '<ul><li>Én hytte på hver tomt, og inntil to mindre bygg på opptil 40 m² hver.</li>'
    '<li>Byggene kan dekke inntil 18 % av tomten. 36 m² til parkering er med i regnestykket.</li>'
    '<li>Saltak med en vinkel på 22 til 30 grader, tekket med torv, tre eller skifer.</li>'
    '<li>Vegger i tømmer, eller med utvendig kledning i tre, i farger fra et fast fargekart.</li>'
    '<li>To parkeringsplasser på hver tomt.</li></ul>'
    '<p>Dette er et utdrag. Hele planen ligger under tomtekartet på <a href="/tomter/#reguleringsplan">siden med hyttetomter</a>.</p>'
    '<h2>2. Velg hytte</h2>'
    '<p>Det er ingen byggeklausul på tomtene. Du kan bruke egne tegninger, eller velge en '
    '<a href="/hytter/">nøkkelferdig hytte</a> fra en av leverandørene vi samarbeider med. '
    'Sjekk modellen mot reguleringsplanen før du bestemmer deg.</p>'
    '<h2>3. Plasser hytta på tomten</h2>'
    '<p>Sol, utsikt og terreng avgjør hvor hytta bør stå. Plan og Oppmåling Valdres hjelper med å planlegge dette.</p>'
    '<h2>4. Send søknaden</h2>'
    '<p>Byggesøknaden sendes digitalt til kommunen. Hytta skal kobles til offentlig '
    'vann og avløp, og det må du også søke kommunen om. Veiledningen finner du hos '
    '<a href="https://www.vestre-slidre.kommune.no/tenester/plan-bygg-og-eigedom/bygge-rive-eller-endre/">Vestre Slidre kommune</a>. '
    'Planen krever at vei, vann, avløp og strøm er på plass før du får byggetillatelse.</p>'
)

SNOW_TEXT = (
    '<p>Er det nok snø på Vaset, og er løypene kjørt? Her er stedene du kan sjekke før du setter deg i bilen.</p>'
    '<h2>Langrennsløyper</h2>'
    '<p><a href="https://vasetloypene.no/">Vasetløypene</a> preparerer skiløypene på Vaset. Det er ca. 120 km med løyper, '
    'fra lysløype i granskogen til snaufjellet innenfor Gomobu. På <a href="https://sporet.no/">Sporet</a> ser du kart og når '
    'løypene sist ble kjørt. Sjekk samme dag som du skal gå, for vind og snøfall kan endre forholdene raskt.</p>'
    '<h2>Webkamera</h2>'
    '<p>Gomobu Fjellstue har <a href="https://gomobu.no/webkamera/">webkamera</a> mot sørøst, nordøst og vest. '
    'Der ser du været og snøen på fjellet akkurat nå.</p>'
    '<h2>Alpint</h2>'
    '<p>Vaset skiheiser ligger ca. 7 km fra Brakastølen. Føret og hvilke heiser som er åpne, finner du på '
    '<a href="https://fnugg.no/vaset/">Fnugg</a>.</p>'
    '<h2>En tur å begynne med</h2>'
    '<p>Gå fra Gomobu inn på snaufjellet. Løypene går på slake vidder, og du kan gå helt opp på Synet på 1137 moh. '
    'Ta med varme klær, for det kan blåse godt på toppen.</p>'
    '<h2>Hytte nær løypene</h2>'
    '<p>Når du kjøper <a href="/tomter/">hyttetomt på Brakastølen</a>, er innmelding til Vasetløypene en av engangsavgiftene. '
    'Les også om <a href="/aktiviteter/">hva du kan gjøre på Vaset hele året</a>.</p>'
)

HIKING_TEXT = (
    '<p>Rundt Vaset finner du turer som passer både for små barn og spreke voksne. Her er noen å begynne med, til fots og på sykkel.</p>'
    '<h2>Synet, 1137 moh.</h2>'
    '<p>Synet er en kort topptur. Den korteste turen er ca. 1,5 km hver vei og tar rundt en halv time opp. '
    'Vil du gå lenger, kan du starte på Gomobu. Da er turen ca. 6 km, og du bør sette av en og en halv til to timer.</p>'
    '<h2>Rundt Vasetvatnet</h2>'
    '<p>Runden rundt Vasetvatnet er på ca. 11 km og er en lett sykkeltur som passer for familien.</p>'
    '<h2>Grønsennknippa, 1368 moh.</h2>'
    '<p>Dette er en lengre topptur. Det er ca. 4 km til toppen og 350 høydemeter, og turen opp tar rundt halvannen time.</p>'
    '<h2>Stølsvidda</h2>'
    '<p>Stølsviddarunden er en sykkeltur på 38 km gjennom det åpne stølslandskapet. Vil du sykle enda lenger, '
    'er Store Syndinrunden på 51 km. Mjølkevegen går også gjennom Vaset, på sin vei fra Vinstra til Gol.</p>'
    '<h2>Før du går</h2>'
    '<p>Været skifter raskt i fjellet. Ta med kart, mat og varmt tøy også om sommeren. Kart og beskrivelser av turene finner du hos '
    '<a href="https://www.valdres.no/">Valdres.no</a>. Husk å lukke grinder etter deg.</p>'
    '<h2>Tur rett fra hytta</h2>'
    '<p><a href="/tomter/">Hyttetomtene på Brakastølen</a> ligger 900–1050 moh., så du starter turen høyt. '
    'Les mer om <a href="/om-vaset/">Vaset i Valdres</a>.</p>'
)

INFRASTRUCTURE_TEXT = (
    '<p>Vei, vann, avløp og strøm er noe av det første du bør spørre om når du ser på en hyttetomt. '
    'Dette sier reguleringsplanen og prislisten for Brakastølen.</p>'
    '<h2>Vann og avløp</h2>'
    '<p>Nye hytter på Brakastølen skal kobles til offentlig vann og avløp. Det står i reguleringsplanen. '
    'Vestre Slidre kommune tar gebyr for tilkoblingen og en årlig avgift etterpå. Satsene finner du hos '
    '<a href="https://www.vestre-slidre.kommune.no/">kommunen</a>.</p>'
    '<h2>Strøm</h2>'
    '<p>Anleggsbidraget for strøm er en av engangsavgiftene du betaler når du kjøper tomten. '
    'Beløpet står i oversikten over <a href="/tomter/#omkostninger">omkostninger</a>.</p>'
    '<h2>Vei</h2>'
    '<p>Du kommer til feltet fra Panoramavegen. Vei er også med i engangsavgiftene. '
    'Planen krever to parkeringsplasser på hver tomt.</p>'
    '<h2>Må være klart før du bygger</h2>'
    '<p>Kommunen kan ikke gi byggetillatelse før vei, vann, avløp og strøm er sikret og ferdig. '
    'Derfor bør du avklare dette for akkurat den tomten du vurderer.</p>'
    '<h2>Spør oss om din tomt</h2>'
    '<ul><li>Hva er ført frem til tomten i dag?</li>'
    '<li>Hvor er tilkoblingspunktet for vann og avløp?</li>'
    '<li>Brøytes veien hele vinteren?</li>'
    '<li>Er det mulig å få fiber?</li></ul>'
    '<p>Skriv hvilken tomt det gjelder når du tar kontakt, så svarer vi for akkurat den.</p>'
)


def posts():
    """Newest first, the order they get on the news page."""
    return [
        {
            'title': 'Dette koster det å kjøpe hyttetomt på Vaset',
            'excerpt': 'Tomteprisen er bare en del av regnestykket. Se hva som kommer i tillegg, med et eksempel fra Brakastølen.',
            'meta_description': 'Hva koster det å kjøpe hyttetomt på Vaset i Valdres? Se et regneeksempel med engangsavgifter og dokumentavgift, '
                                'og hva du bør spørre om.',
            'text': cost_text(),
            'image': 'hero/hero-1-tranberg-utvikling-vaset.jpg',
            'image_alt': 'Flyfoto over hyttefeltet Brakastølen på Vaset i Valdres',
        },
        {
            'title': 'Bygge hytte i Vestre Slidre: fra tomt til byggesak',
            'meta_title': 'Bygge hytte i Vestre Slidre: tomt og byggesak',
            'excerpt': 'Hva kan du bygge på Brakastølen, og hvordan går det fra kjøpt tomt til byggesøknad hos kommunen?',
            'meta_description': 'Skal du bygge hytte i Vestre Slidre? Se hva reguleringsplanen for Brakastølen på Vaset sier, '
                                'og hvordan du kommer fra tomt til byggesak.',
            'text': BUILDING_TEXT,
            'image': 'projects/tinde-hytte-04-12031241.jpg',
            'image_alt': 'Hytte med torvtak i sommerfjellet ved Vaset',
        },
        {
            'title': 'Skiføre, løyper og webkamera på Vaset',
            'excerpt': 'Her sjekker du snøen, løypene og været på Vaset før du drar.',
            'meta_description': 'Sjekk skiføret på Vaset før du drar: løypestatus på Sporet, webkamera hos Gomobu Fjellstue '
                                'og føret i Vaset skiheiser på Fnugg.',
            'text': SNOW_TEXT,
            'image': 'misc/langrenn-vaset.jpg',
            'image_alt': 'Preparerte langrennsløyper over snaufjellet ved Vaset',
        },
        {
            'title': 'Turer rundt Vaset: Synet, Vasetvatnet og Stølsvidda',
            'meta_title': 'Turer på Vaset: Synet, Vasetvatnet, Stølsvidda',
            'excerpt': 'Korte toppturer, en familievennlig sykkelrunde og lange dager på Stølsvidda.',
            'meta_description': 'Turer rundt Vaset i Valdres: gå til Synet på 1137 moh., sykle rundt Vasetvatnet '
                                'eller ta en hel dag på Stølsvidda. Med lengde og tid.',
            'text': HIKING_TEXT,
            'image': 'projects/tinde-hytte-05-12031243.jpg',
            'image_alt': 'Hytte med torvtak i det åpne fjellandskapet',
        },
        {
            # The client hasn't confirmed what is finished at each plot, so the title and text don't claim it
            'title': 'Vei, vann og strøm på Brakastølen: dette bør du vite',
            'excerpt': 'Hva reguleringsplanen krever, hva som er med i engangsavgiftene, og hva du bør spørre om.',
            'meta_description': 'Hyttetomt med vann og avløp i Valdres? Se hva som gjelder for vei, vann, avløp og strøm på Brakastølen, '
                                'og hva du bør spørre om før du kjøper.',
            'text': INFRASTRUCTURE_TEXT,
            'image': 'suppliers/va-entreprenor.jpg',
            'image_alt': 'Gravemaskin og dumper fra VA Entreprenør i arbeid i et snødekt hyttefelt',
        },
    ]


class Command(BaseCommand):
    help = 'Publish the five local news posts about plots, building, snow, hikes and infrastructure.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Only report, change nothing.')

    def handle(self, *args, dry_run=False, **options):
        created = skipped = 0
        now = timezone.now()
        for index, data in enumerate(posts()):
            if Blog.objects.filter(title=data['title']).exists():
                skipped += 1
                self.stdout.write(f'Skipped (exists): {data["title"]}')
                continue
            created += 1
            if dry_run:
                self.stdout.write(f'Would publish: {data["title"]}')
                continue
            post = Blog(
                title=data['title'],
                excerpt=data['excerpt'],
                text=sanitize_html(data['text']),
                image_alt=data['image_alt'],
                meta_title=data.get('meta_title', ''),
                meta_description=data['meta_description'],
                is_published=True,
                # A minute apart, so they stay in this order
                published_at=now - timedelta(minutes=index),
            )
            path = STATIC_IMAGES / data['image']
            with path.open('rb') as handle:
                post.image.save(path.name, File(handle), save=False)
            post.save()
            self.stdout.write(f'Published: {post.title}')

        verb = 'Would publish' if dry_run else 'Published'
        self.stdout.write(self.style.SUCCESS(f'{verb} {created} posts, skipped {skipped}.'))
