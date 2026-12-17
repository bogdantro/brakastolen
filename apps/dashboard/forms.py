import re
from urllib.parse import urlparse

from django import forms
from django.core.files.uploadedfile import UploadedFile
from django.utils import timezone

from apps.blog.models import Blog
from apps.core.models import CostItem, FieldDocument, FinnAd, Plot, PlotCategory
from apps.core.richtext import sanitize_html
from apps.core.text import format_number

class RichTextarea(forms.Textarea):
    """A textarea that dashboard.js upgrades to a small formatting editor."""

    def __init__(self, attrs=None):
        base = {'class': 'input', 'rows': 6, 'data-rich': 'true'}
        base.update(attrs or {})
        super().__init__(base)


def counted(max_length, rows=None):
    """A text field with a live character counter (dashboard.js), for SEO fields."""
    attrs = {'class': 'input', 'maxlength': max_length, 'data-counter': 'true'}
    if rows:
        return forms.Textarea(attrs={**attrs, 'rows': rows})
    return forms.TextInput(attrs=attrs)


# Whole kroner, with the thousands split by dots in groups of three or not at all:
# '1500000', '1.500.000'. Spaces are removed before this check.
NOK_RE = re.compile(r'\d+|\d{1,3}(?:\.\d{3})+')


class NokField(forms.IntegerField):
    """A price typed the Norwegian way: '1 500 000', '1.500.000 kr' or '1500000' -> 1500000.
    Decimals ('1500,50', '1 500.5') and minus are refused, never stripped: dropping the
    separator would save a price 100 times too high. Shown back with spaces between the thousands.
    dashboard.js (parseKroner) follows the same rules."""

    widget = forms.TextInput
    default_error_messages = {
        'invalid': 'Skriv prisen i hele kroner, f.eks. 1 250 000.',
        'negative': 'Prisen kan ikke være mindre enn 0 kr.',
    }

    def to_python(self, value):
        if not isinstance(value, str):
            return super().to_python(value)
        text = re.sub(r'(?i)kr\.?|,-', '', value)
        text = re.sub(r'\s', '', text)  # \s also covers non-breaking and thin spaces
        if not text:
            return None
        if text.startswith('-'):
            raise forms.ValidationError(self.error_messages['negative'], code='negative')
        if not NOK_RE.fullmatch(text):
            raise forms.ValidationError(self.error_messages['invalid'], code='invalid')
        return int(text.replace('.', ''))

    def prepare_value(self, value):
        if isinstance(value, int):
            return format_number(value)
        return value

    def widget_attrs(self, widget):
        # Text input, so no min/max/step from IntegerField – just a numeric keyboard on phones
        return {'inputmode': 'numeric', 'autocomplete': 'off'}


# The plot map's drawing is 720 × 1000 units (viewBox of core/plot-map-svg.html);
# map_x / map_y outside it would put the plot off the map
MAP_WIDTH = 720
MAP_HEIGHT = 1000
# Higher than any plot in Valdres will ever be – a typo like 9800 is caught
MAX_ALTITUDE = 2500


def check_map_position(value, size):
    """A map coordinate from the hidden placement fields: None, or a number within the drawing."""
    if value is not None and not 0 <= value <= size:
        raise forms.ValidationError('Utenfor kartet.')
    return value


MAX_PHOTO_MB = 15  # a phone photo is 3–12 MB and is shrunk when saved; nginx stops uploads over 20 MB

PHOTO_FORMATS = ('JPEG', 'MPO', 'PNG', 'WEBP')  # MPO is what some iPhones call a JPEG


class PlotForm(forms.ModelForm):
    price = NokField(label='Pris (kr)', required=False, min_value=0)

    class Meta:
        model = Plot
        fields = ['number', 'street', 'category', 'status', 'area_m2', 'price', 'altitude', 'view_direction', 'photo', 'finn_url', 'note',
                  'map_x', 'map_y', 'map_rotation', 'map_shape']
        widgets = {
            'number': forms.TextInput(attrs={'class': 'input', 'placeholder': 'F.eks. 67'}),
            # The streets in the field are offered by a <datalist>, but anything can be typed
            'street': forms.TextInput(attrs={'class': 'input', 'placeholder': 'F.eks. Brakastøllie',
                                             'list': 'plot-streets', 'autocomplete': 'off'}),
            'category': forms.Select(attrs={'class': 'input'}),
            'status': forms.RadioSelect,
            'area_m2': forms.NumberInput(attrs={'class': 'input', 'placeholder': 'F.eks. 1400', 'min': 0}),
            'altitude': forms.NumberInput(attrs={'class': 'input', 'placeholder': 'F.eks. 980', 'min': 0, 'max': 2500}),
            # The list of directions is offered by a <datalist>, but anything can be typed
            'view_direction': forms.TextInput(attrs={'class': 'input', 'placeholder': 'F.eks. Sørvest mot Jotunheimen',
                                                     'list': 'view-directions', 'autocomplete': 'off'}),
            'finn_url': forms.URLInput(attrs={'class': 'input', 'placeholder': 'https://www.finn.no/realestate/plots/ad.html?finnkode=…'}),
            'note': forms.TextInput(attrs={'class': 'input', 'placeholder': 'F.eks. Rett ved langrennssporet'}),
            # Set by clicking on the map in the plot form (dashboard.js)
            'map_x': forms.HiddenInput,
            'map_y': forms.HiddenInput,
            'map_shape': forms.HiddenInput,
            'map_rotation': forms.NumberInput(attrs={'class': 'input', 'step': 1, 'min': -180, 'max': 180}),
        }
        labels = {'area_m2': 'Størrelse (m²)', 'finn_url': 'FINN-annonse'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['price'].widget.attrs.update({'class': 'input', 'placeholder': 'F.eks. 1 500 000'})
        self.fields['price'].help_text = 'Tomt uten pris vises som «Ta kontakt for pris».'
        self.fields['category'].empty_label = 'Uten kategori'
        self.fields['map_rotation'].required = False

    def clean_number(self):
        """'7' when there is already a «7» (or « 7 », «t3» for «T3») is refused: two plots with one
        number would mix up the map, the inquiries and the FINN links."""
        number = self.cleaned_data.get('number', '').strip()
        key = re.sub(r'\s', '', number).lower()
        others = Plot.objects.exclude(pk=self.instance.pk).values_list('number', flat=True)
        if any(re.sub(r'\s', '', other).lower() == key for other in others):
            raise forms.ValidationError(f'Det finnes allerede en tomt med nummer «{number}».')
        return number

    def clean_altitude(self):
        value = self.cleaned_data.get('altitude')
        if value is not None and not 0 <= value <= MAX_ALTITUDE:
            raise forms.ValidationError(f'Skriv høyden i meter over havet, mellom 0 og {format_number(MAX_ALTITUDE)}.')
        return value

    def clean_photo(self):
        photo = self.cleaned_data.get('photo')
        # Only a new upload is checked: the photo the plot already has may be missing on disk
        if isinstance(photo, UploadedFile):
            if photo.size > MAX_PHOTO_MB * 1024 * 1024:
                raise forms.ValidationError(f'«{photo.name}» er større enn {MAX_PHOTO_MB} MB. Velg et mindre bilde.')
            if photo.image.format not in PHOTO_FORMATS:
                raise forms.ValidationError(f'«{photo.name}» kan ikke vises i nettleseren. Last opp bildet som JPG, PNG eller WebP.')
        return photo

    def clean_map_x(self):
        return check_map_position(self.cleaned_data.get('map_x'), MAP_WIDTH)

    def clean_map_y(self):
        return check_map_position(self.cleaned_data.get('map_y'), MAP_HEIGHT)

    def clean_finn_url(self):
        return validate_finn_link(self.cleaned_data.get('finn_url', ''))

    def clean_map_rotation(self):
        """Empty -> the default angle, so a plot can always be saved without touching the map."""
        value = self.cleaned_data.get('map_rotation')
        if value is not None and not -180 <= value <= 180:
            raise forms.ValidationError('Rotasjonen må være mellom -180 og 180 grader.')
        return Plot._meta.get_field('map_rotation').default if value is None else value

    def clean(self):
        cleaned = super().clean()
        # The position is set by clicking in the map, in hidden fields: an error there would be
        # invisible, so it is shown above the form instead
        if any(name in self.errors for name in ('map_x', 'map_y', 'map_shape')):
            self.add_error(None, 'Plasseringen i kartet er ugyldig. Trykk i kartet der tomten ligger, '
                                 'eller «Fjern fra kartet», og lagre igjen.')
        elif (cleaned.get('map_x') is None) != (cleaned.get('map_y') is None):
            self.add_error(None, 'Plasseringen i kartet er bare halvveis lagret. Trykk i kartet der tomten ligger, og lagre igjen.')
        return cleaned


class PlotQuickForm(forms.ModelForm):
    """One or more of a plot's sales fields, changed straight from the plots list.
    Only the fields actually sent are validated and saved (see `for_fields`)."""

    price = NokField(label='Pris (kr)', required=False, min_value=0)

    EDITABLE = ('status', 'price', 'area_m2', 'category')

    class Meta:
        model = Plot
        fields = ['status', 'price', 'area_m2', 'category']

    @classmethod
    def for_fields(cls, names, *args, **kwargs):
        form = cls(*args, **kwargs)
        for name in list(form.fields):
            if name not in names:
                del form.fields[name]
        return form


class PlotBulkForm(forms.Form):
    """The same change for several plots at once, from the plots list."""

    ACTIONS = [
        ('status', 'Endre status'),
        ('category', 'Endre kategori'),
    ]

    plots = forms.ModelMultipleChoiceField(queryset=Plot.objects.all(), error_messages={
        'required': 'Velg minst én tomt i listen først.',
    })
    action = forms.ChoiceField(choices=ACTIONS)
    status = forms.ChoiceField(choices=Plot.STATUS_CHOICES, required=False)
    category = forms.ModelChoiceField(queryset=PlotCategory.objects.all(), required=False,
                                      empty_label='Uten kategori')


class PlotCategoryForm(forms.ModelForm):
    class Meta:
        model = PlotCategory
        fields = ['name']
        widgets = {'name': forms.TextInput(attrs={'class': 'input', 'placeholder': 'F.eks. Byggetrinn 3'})}
        error_messages = {'name': {'unique': 'Det finnes allerede en kategori med dette navnet.'}}

    def clean_name(self):
        """The database only refuses an exact copy – «byggetrinn 3» next to «Byggetrinn 3» is refused here."""
        name = self.cleaned_data.get('name', '').strip()
        if PlotCategory.objects.filter(name__iexact=name).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('Det finnes allerede en kategori med dette navnet.')
        return name


def validate_finn_link(url):
    """Only finn.no links – a typo'd or foreign link would send buyers somewhere else.
    'https://evil.example\\@finn.no/' is refused: browsers read the backslash as a slash
    and go to evil.example, while urlparse sees finn.no."""
    if not url:
        return url
    error = forms.ValidationError('Lim inn lenken til annonsen på finn.no, f.eks. https://www.finn.no/…')
    parsed = urlparse(url)
    try:
        port = parsed.port
    except ValueError:  # 'https://finn.no:abc/'
        raise error
    host = parsed.hostname or ''
    if (parsed.scheme not in ('http', 'https') or '\\' in url or '@' in parsed.netloc or port is not None
            or not (host == 'finn.no' or host.endswith('.finn.no'))):
        raise error
    return url


class CostItemForm(forms.ModelForm):
    """One line in «Omkostninger»: either an amount in kr or a percentage of the plot price."""
    amount = NokField(label='Beløp (kr)', required=False, min_value=0, error_messages={
        'invalid': 'Skriv beløpet i hele kroner, f.eks. 45 000.',
        'negative': 'Beløpet kan ikke være mindre enn 0 kr.',
    })

    class Meta:
        model = CostItem
        fields = ['label', 'amount', 'percent']
        widgets = {
            'label': forms.TextInput(attrs={'class': 'input', 'placeholder': 'F.eks. Anleggsbidrag strøm'}),
            'percent': forms.NumberInput(attrs={'class': 'input', 'placeholder': 'F.eks. 2,5', 'step': '0.1', 'min': 0, 'max': 100}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['amount'].widget.attrs.update({'class': 'input', 'placeholder': 'F.eks. 45 000'})
        # «2,5» is how the client writes it
        self.fields['percent'].localize = True
        self.fields['percent'].widget.is_localized = True
        self.fields['percent'].widget.input_type = 'text'
        self.fields['percent'].widget.attrs['inputmode'] = 'decimal'

    def clean_percent(self):
        percent = self.cleaned_data.get('percent')
        # The column holds at most 99,99 – and a cost of a whole plot price is never real
        if percent is not None and not 0 <= percent < 100:
            raise forms.ValidationError('Skriv en prosent fra 0 til 99,99, f.eks. 2,5.')
        return percent

    def clean(self):
        cleaned = super().clean()
        # A field with its own error («2,5,» or «-5») already says what is wrong
        if 'amount' in self.errors or 'percent' in self.errors:
            return cleaned
        amount, percent = cleaned.get('amount'), cleaned.get('percent')
        if amount is None and percent is None:
            raise forms.ValidationError('Fyll inn enten et beløp i kroner eller en prosent av tomteprisen.')
        if amount is not None and percent is not None:
            raise forms.ValidationError('Fyll inn bare ett av dem: et beløp i kroner, eller en prosent av tomteprisen.')
        return cleaned


class PlotFinnLinkForm(forms.ModelForm):
    """Just a plot's FINN link – edited on the FINN page next to the other ads."""

    class Meta:
        model = Plot
        fields = ['finn_url']
        labels = {'finn_url': 'FINN-annonse'}
        widgets = {
            'finn_url': forms.URLInput(attrs={'class': 'input', 'placeholder': 'https://www.finn.no/realestate/plots/ad.html?finnkode=…'}),
        }

    def clean_finn_url(self):
        return validate_finn_link(self.cleaned_data.get('finn_url', ''))


class FinnAdForm(forms.ModelForm):
    price = NokField(label='Pris (kr)', required=False, min_value=0)

    class Meta:
        model = FinnAd
        fields = ['title', 'url', 'category', 'kind', 'price', 'is_active']
        widgets = {
            'title': forms.TextInput(attrs={'class': 'input', 'placeholder': 'F.eks. Ny Leve-hytte klar for innflytting'}),
            'category': forms.Select(attrs={'class': 'input'}),
            'url': forms.URLInput(attrs={'class': 'input', 'placeholder': 'https://www.finn.no/…'}),
            'kind': forms.TextInput(attrs={'class': 'input', 'placeholder': 'F.eks. Hytte til salgs, Brakastølvegen 116'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['price'].widget.attrs.update({'class': 'input', 'placeholder': 'F.eks. 5 350 000'})

    def clean_url(self):
        return validate_finn_link(self.cleaned_data.get('url', ''))


MAX_DOCUMENT_MB = 15
DOCUMENT_TYPES = ('.pdf', '.png', '.jpg', '.jpeg', '.webp')


class FieldDocumentForm(forms.ModelForm):
    class Meta:
        model = FieldDocument
        fields = ['title', 'file', 'is_published']
        widgets = {
            'title': forms.TextInput(attrs={'class': 'input', 'placeholder': 'F.eks. Reguleringsbestemmelser for Brakastølen'}),
            'file': forms.ClearableFileInput(attrs={'accept': ','.join(DOCUMENT_TYPES)}),
        }

    def clean_file(self):
        upload = self.cleaned_data.get('file')
        if upload and hasattr(upload, 'size'):
            if not upload.name.lower().endswith(DOCUMENT_TYPES):
                raise forms.ValidationError('Last opp en PDF eller et bilde (PNG, JPG eller WebP).')
            if upload.size > MAX_DOCUMENT_MB * 1024 * 1024:
                raise forms.ValidationError(f'«{upload.name}» er større enn {MAX_DOCUMENT_MB} MB.')
            if upload.name.lower().endswith('.pdf'):
                upload.seek(0)
                if upload.read(5) != b'%PDF-':  # the browser's file type is not proof
                    raise forms.ValidationError(f'«{upload.name}» ser ikke ut som en PDF.')
                upload.seek(0)
            else:
                forms.ImageField().clean(upload)
        return upload


class BlogForm(forms.ModelForm):
    class Meta:
        model = Blog
        fields = ['title', 'author', 'excerpt', 'text', 'image', 'image_alt', 'is_published', 'published_at',
                  'meta_title', 'meta_description']
        widgets = {
            'title': forms.TextInput(attrs={'class': 'input', 'placeholder': 'F.eks. Nye tomter i Ulven hyttegrend'}),
            'author': forms.TextInput(attrs={'class': 'input', 'placeholder': 'F.eks. Haakon Edland'}),
            # The browser's own date and time picker; the format is the one <input type="datetime-local"> needs
            'published_at': forms.DateTimeInput(attrs={'class': 'input', 'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'),
            'excerpt': forms.Textarea(attrs={'class': 'input', 'rows': 2, 'maxlength': 300,
                                             'placeholder': 'Kort oppsummering som vises i listen og i Google'}),
            'text': RichTextarea(attrs={'rows': 14, 'data-headings': 'true', 'placeholder': 'Skriv nyheten her...'}),
            'image_alt': forms.TextInput(attrs={'class': 'input', 'placeholder': 'F.eks. Tomtekart over Brakastølen'}),
            'meta_title': counted(70),
            'meta_description': counted(160, rows=3),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            self.initial.setdefault('is_published', False)
        # When the form comes back with an error, the editor shows what was sent – so that must be
        # the cleaned text too, or a pasted <img onerror=…> would run in the editor
        key = self.add_prefix('text')
        if self.is_bound and key in self.data:
            self.data = self.data.copy()
            self.data[key] = sanitize_html(self.data[key])
        self.fields['text'].error_messages['required'] = 'Nyheten kan ikke være tom.'
        # Left empty: a new post gets today's date, an edited one keeps its date
        self.fields['published_at'].required = False
        self.fields['published_at'].help_text = 'Datoen som vises på nyheten. La stå tom for dagens dato.'

    def clean_published_at(self):
        return self.cleaned_data.get('published_at') or self.instance.published_at or timezone.now()

    def clean_text(self):
        text = sanitize_html(self.cleaned_data.get('text', ''))
        if not text:
            raise forms.ValidationError('Nyheten kan ikke være tom.')
        return text


class InquiryNoteForm(forms.Form):
    text = forms.CharField(
        label='Nytt notat',
        widget=forms.Textarea(attrs={'class': 'input', 'rows': 3,
                                     'placeholder': 'F.eks. Ringte tirsdag – ønsker visning av tomt 7 i juni'}),
    )


class DashboardLoginForm(forms.Form):
    username = forms.CharField(
        label='Brukernavn',
        widget=forms.TextInput(attrs={'class': 'input', 'autocomplete': 'username', 'autofocus': True}),
    )
    password = forms.CharField(
        label='Passord',
        widget=forms.PasswordInput(attrs={'class': 'input', 'autocomplete': 'current-password'}),
    )
