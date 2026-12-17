"""Content the client manages in the dashboard: inquiries, the plots for sale, and the facts
about the field shown under the plot map (costs, documents, FINN ads)."""
from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone

from .geo import plan_to_latlon, sun_url
from .text import format_nok, format_number, norwegian_slugify


# ------------------------------------------------------------------
# Inquiries from the contact form
# ------------------------------------------------------------------

class Inquiry(models.Model):
    # A sale of a plot or cabin goes through these steps
    STATUS_CHOICES = [
        ('new', 'Ny'),
        ('contacted', 'Kontaktet'),
        ('viewing', 'Visning avtalt'),
        ('prospectus_sent', 'Prospekt sendt'),
        ('won', 'Solgt'),
        ('lost', 'Tapt'),
    ]
    INTEREST_CHOICES = [
        ('plot', 'Tomt'),
        ('plot_and_cabin', 'Tomt med nøkkelferdig hytte'),
        ('viewing', 'Visning'),
        ('prospectus', 'Prospekt'),
        ('other', 'Annet'),
    ]

    name = models.CharField('Navn', max_length=150)
    email = models.EmailField('E-post')
    phone = models.CharField('Telefon', max_length=30, blank=True)
    interest = models.CharField('Interessert i', max_length=20, choices=INTEREST_CHOICES, default='plot')
    message = models.TextField('Beskjed', blank=True)
    consent = models.BooleanField('Godtok personvernerklæringen', default=False)
    # Set when the inquiry was sent from a plot in the plot picker on the homepage
    plot = models.ForeignKey('Plot', verbose_name='Tomt', related_name='inquiries',
                             null=True, blank=True, on_delete=models.SET_NULL)
    status = models.CharField('Status', max_length=20, choices=STATUS_CHOICES, default='new')
    is_read = models.BooleanField('Lest', default=False)
    is_archived = models.BooleanField('Arkivert', default=False)
    is_spam = models.BooleanField('Spam', default=False)
    # Why the spam check flagged it, so a wrongly flagged customer is easy to spot
    spam_reason = models.CharField('Spam-grunn', max_length=200, blank=True)
    created_at = models.DateTimeField('Mottatt', auto_now_add=True)

    class Meta:
        verbose_name = 'Henvendelse'
        verbose_name_plural = 'Henvendelser'
        ordering = ['-created_at']

    def __str__(self):
        # Local date: an inquiry sent at 00:30 Norwegian time is stored as the day before in UTC
        return f'{self.name} ({timezone.localtime(self.created_at):%d.%m.%Y})'


class InquiryNote(models.Model):
    inquiry = models.ForeignKey(Inquiry, related_name='notes', on_delete=models.CASCADE)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    text = models.TextField('Notat')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Notat'
        verbose_name_plural = 'Notater'
        ordering = ['-created_at']

    def __str__(self):
        return f'Notat for {self.inquiry.name}'

    @property
    def author_name(self):
        """'Haakon Edland', 'haakon', or 'Ukjent' when the author's user has been deleted."""
        if self.author is None:
            return 'Ukjent'
        return self.author.get_full_name() or self.author.username


# ------------------------------------------------------------------
# Plots (tomter)
# ------------------------------------------------------------------

# The street each plot lies on, by plot number – from the client (26.10.2026).
# A new plot gets its street from here when it is saved; it can be changed in the dashboard.
PLOT_STREETS = [
    (11, 12, 'Brakastølvegen'),
    (13, 28, 'Brakastøllie'),
    (29, 37, 'Nye Øyevegen'),
    (38, 63, 'Øyebakkin'),
    (64, 66, 'Nye Øyevegen'),
]


def street_for_plot(number):
    """'21' -> 'Brakastøllie'. A number outside the list, or not a number ('T10'), -> ''."""
    if not str(number).strip().isdigit():
        return ''
    n = int(number)
    return next((street for first, last, street in PLOT_STREETS if first <= n <= last), '')


class PlotQuerySet(models.QuerySet):
    def public(self):
        """The plots visitors see – all of them, sold ones included, so the map stays complete."""
        return self.all()

    def available(self):
        return self.filter(status='available')


class PlotCategory(models.Model):
    """A grouping of plots the client chooses, e.g. «Byggetrinn 1» – shown with each plot."""
    name = models.CharField('Navn', max_length=80, unique=True)
    order = models.PositiveIntegerField('Rekkefølge', default=0)

    class Meta:
        verbose_name = 'Tomtekategori'
        verbose_name_plural = 'Tomtekategorier'
        ordering = ['order', 'name']

    def __str__(self):
        return self.name


class Plot(models.Model):
    STATUS_CHOICES = [
        ('available', 'Ledig'),
        ('reserved', 'Reservert'),
        ('sold', 'Solgt'),
    ]

    category = models.ForeignKey(
        PlotCategory, related_name='plots', on_delete=models.SET_NULL, null=True, blank=True,
        verbose_name='Kategori',
    )
    number = models.CharField('Tomtenummer', max_length=20)
    street = models.CharField('Gateadresse', max_length=80, blank=True,
                              help_text='Fylles ut av seg selv ut fra tomtenummeret hvis feltet står tomt.')
    status = models.CharField('Status', max_length=20, choices=STATUS_CHOICES, default='available')
    area_m2 = models.PositiveIntegerField('Tomteareal (m²)', null=True, blank=True)
    price = models.PositiveIntegerField('Pris (kr)', null=True, blank=True)
    altitude = models.PositiveSmallIntegerField('Høyde over havet (moh.)', null=True, blank=True)
    view_direction = models.CharField('Utsikt', max_length=80, blank=True,
                                      help_text='Hvilken vei tomten har utsikt, f.eks. «Sørvest mot Jotunheimen».')
    photo = models.ImageField('Bilde tatt fra tomten', upload_to='tomter/', blank=True,
                              help_text='Vis utsikten fra tomten. Bildet vises på tomtens egen side.')
    finn_url = models.URLField('Finn-annonse', blank=True, help_text='Lenke til annonsen for tomten på finn.no.')
    note = models.CharField('Merknad', max_length=200, blank=True)
    # Where the plot sits in the plot picker's map (units of its 720 × 1000 drawing).
    # Set by clicking on the map in the dashboard; plots without a position are only listed.
    map_x = models.FloatField('Plassering i kartet (x)', null=True, blank=True)
    map_y = models.FloatField('Plassering i kartet (y)', null=True, blank=True)
    map_rotation = models.FloatField('Rotasjon i kartet (grader)', default=-20)
    # The plot's real outline from the site plan, as SVG path data in the same units.
    # Plots without one are drawn as a standard parcel at map_x / map_y.
    map_shape = models.TextField('Omriss i kartet', blank=True)
    order = models.PositiveIntegerField('Rekkefølge', default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = PlotQuerySet.as_manager()

    class Meta:
        verbose_name = 'Tomt'
        verbose_name_plural = 'Tomter'
        ordering = ['order', 'number']

    def __str__(self):
        return f'Tomt {self.number}'

    def save(self, *args, **kwargs):
        if not self.street:
            self.street = street_for_plot(self.number)
        super().save(*args, **kwargs)

    @property
    def group_name(self):
        """'Byggetrinn 1', or '' for a plot without a category."""
        return self.category.name if self.category else ''

    @property
    def price_display(self):
        """900000 -> '900 000 kr'."""
        return format_nok(self.price)

    @property
    def area_display(self):
        """1400 -> '1 400 m²'."""
        return f'{format_number(self.area_m2)} m²' if self.area_m2 else ''

    @property
    def is_on_map(self):
        return self.map_x is not None and self.map_y is not None

    @property
    def latlon(self):
        """Where the plot lies (from its place on the plan): (61.02056, 8.94288), or None."""
        return plan_to_latlon(self.map_x, self.map_y) if self.is_on_map else None

    @property
    def sun_url(self):
        """suncalc.org at the plot, or '' for a plot not on the map."""
        return sun_url(*self.latlon) if self.is_on_map else ''

    # ------------------------------------------------------------
    # The plot's own page (/tomter/11/) and its card in the plot picker
    # ------------------------------------------------------------
    @property
    def slug(self):
        """'11' -> '11', 'T10' -> 't10' – the plot's part of its page address. A number with
        nothing usable in it falls back to the database id, so every plot still gets a page."""
        return norwegian_slugify(self.number) or str(self.pk)

    def get_absolute_url(self):
        return reverse('tomt_detail', args=[self.slug])

    @property
    def anchor(self):
        """'tomt-11' – the plot's card in the plot picker, so /tomter/#tomt-11 opens it."""
        return f'tomt-{self.slug}'

    @property
    def price_text(self):
        """'1 500 000 kr', 'Solgt', or 'Ta kontakt for pris' – a sold plot's old price is never shown."""
        if self.status == 'sold':
            return 'Solgt'
        return self.price_display or 'Ta kontakt for pris'

    @property
    def card_meta(self):
        """'1 600 m² · Brakastølvegen' – the line under the plot's name in the picker's list."""
        return ' · '.join(filter(None, [self.area_display, self.street or 'Brakastølen']))

    @property
    def altitude_display(self):
        """985 -> 'ca. 985 moh.' – «ca.» because heights are read off the terrain model at the plot's middle."""
        return f'ca. {format_number(self.altitude)} moh.' if self.altitude else ''

    @property
    def map_label_y(self):
        """The number sits a hair below the plot's point, so it looks centred in the outline."""
        return self.map_y + 1 if self.map_y is not None else None

    @property
    def map_parcel_path(self):
        """A standard parcel for a plot without its real outline, drawn around (0, 0) – the map
        moves and turns it into place. Sizes vary a little, so the plots don't look stamped out."""
        width = 52 + (self.pk or 0) % 3 * 2
        height = 38 + (self.pk or 0) % 2 * 2
        return (f'M{-width / 2:g} {-height / 2:g} L{width / 2 - 7:g} {-height / 2:g} '
                f'L{width / 2:g} {height / 2 - 5:g} L{-width / 2 + 5:g} {height / 2:g} Z')

    def as_picker_data(self):
        """What the plot picker on the homepage needs, as plain JSON-friendly values."""
        return {
            'id': self.pk,
            'number': self.number,
            # For deep links (/tomter/#tomt-11) and the link to the plot's own page
            'slug': self.slug,
            'url': self.get_absolute_url(),
            'group': self.group_name,
            'street': self.street,
            'status': self.status,
            'statusLabel': self.get_status_display(),
            'area': self.area_m2,
            'price': self.price,
            'altitude': self.altitude,
            'view': self.view_direction,
            # A sold plot's ad is gone or misleading – only plots still for sale link to FINN
            'finnUrl': self.finn_url if self.status != 'sold' else '',
            'sunUrl': self.sun_url,
            # For the sun panel (static/js/sun.js), which works the sun's path out in the browser
            'lat': self.latlon[0] if self.is_on_map else None,
            'lon': self.latlon[1] if self.is_on_map else None,
            'note': self.note,
            'x': self.map_x,
            'y': self.map_y,
            'rotation': self.map_rotation,
            'shape': self.map_shape,
        }


# ------------------------------------------------------------------
# The field: costs on top of the plot price, documents, FINN ads
# ------------------------------------------------------------------

class CostItem(models.Model):
    """One line in «Omkostninger»: a fixed amount (summed as the one-off connection charge),
    or a percentage of the plot price (e.g. the 2.5 % document fee)."""
    label = models.CharField('Hva', max_length=120)
    amount = models.PositiveIntegerField('Beløp (kr)', null=True, blank=True)
    percent = models.DecimalField('Prosent av tomteprisen', max_digits=4, decimal_places=2, null=True, blank=True)
    order = models.PositiveIntegerField('Rekkefølge', default=0)

    class Meta:
        verbose_name = 'Omkostning'
        verbose_name_plural = 'Omkostninger'
        ordering = ['order', 'pk']

    def __str__(self):
        return f'{self.label} ({self.amount_display})'

    @property
    def amount_display(self):
        """6000 -> '6 000 kr'; 2.50 % -> '2,5 % av tomteprisen'."""
        if self.percent is not None:
            return f"{format_number_decimal(self.percent)} % av tomteprisen"
        return format_nok(self.amount) or '0 kr'


def format_number_decimal(value):
    """Decimal('2.50') -> '2,5'; Decimal('3.00') -> '3'."""
    return f'{value:f}'.rstrip('0').rstrip('.').replace('.', ',')


class FinnAd(models.Model):
    """An ad on finn.no for something at Brakastølen (a cabin, a plot, the field) – listed under
    the plot map. Plots with their own Finn link are listed there automatically as well."""
    # Plot ads and cabin ads are listed under separate headings (client feedback 28.10.2026)
    CATEGORY_CHOICES = [('plot', 'Tomt'), ('cabin', 'Hytte')]

    title = models.CharField('Tittel', max_length=160)
    url = models.URLField('Lenke til annonsen')
    category = models.CharField('Tomt eller hytte', max_length=10, choices=CATEGORY_CHOICES, default='plot')
    kind = models.CharField('Hva annonsen gjelder', max_length=60, blank=True)
    price = models.PositiveIntegerField('Pris (kr)', null=True, blank=True)
    is_active = models.BooleanField('Aktiv – vises på nettsiden', default=True)
    order = models.PositiveIntegerField('Rekkefølge', default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Finn-annonse'
        verbose_name_plural = 'Finn-annonser'
        ordering = ['order', '-created_at']

    def __str__(self):
        return self.title

    @property
    def price_display(self):
        return format_nok(self.price)


class FieldDocument(models.Model):
    """A document about the field for buyers – the zoning plan, the zoning map, a prospectus."""
    title = models.CharField('Tittel', max_length=160)
    file = models.FileField('Fil (PDF eller bilde)', upload_to='dokumenter/')
    is_published = models.BooleanField('Vises på nettsiden', default=True)
    order = models.PositiveIntegerField('Rekkefølge', default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Dokument'
        verbose_name_plural = 'Dokumenter'
        ordering = ['order', 'title']

    def __str__(self):
        return self.title

    @property
    def kind_display(self):
        """'reguleringsplan.pdf' -> 'PDF', 'kart.png' -> 'Bilde'."""
        return 'PDF' if self.file.name.lower().endswith('.pdf') else 'Bilde'

    @property
    def size_display(self):
        """7578931 bytes -> '7,6 MB', 765802 -> '748 kB' – so a phone user knows before opening."""
        try:
            size = self.file.size
        except (OSError, ValueError):  # the file is missing on this server
            return ''
        if size >= 1024 * 1024:
            return f'{size / (1024 * 1024):.1f} MB'.replace('.', ',')
        return f'{max(1, round(size / 1024))} kB'
