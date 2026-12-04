import re
import unicodedata

from django import forms
from django.core.validators import MaxLengthValidator

from .models import Inquiry, Plot
from .spam import make_form_token, spam_reason

# Room for a long, detailed question; a wall of pasted text beyond this is almost always spam.
# The textarea has the same maxlength, so a real visitor can't type past it.
MESSAGE_MAX_LENGTH = 5000


class ForgivingPlotField(forms.ModelChoiceField):
    """A plot deleted while the visitor had the page open becomes None instead of an error.
    The plot is a hidden field, so the error would read «Noe må rettes» with nothing to fix."""

    def to_python(self, value):
        try:
            return super().to_python(value)
        except forms.ValidationError:
            return None


class InquiryForm(forms.ModelForm):
    # Honeypot: hidden from people, but bots fill in every field they find.
    # Deliberately not called "website"/"url": browser autofill fills those in for real visitors.
    hp_check = forms.CharField(required=False, widget=forms.TextInput(attrs={
        'autocomplete': 'one-time-code', 'tabindex': '-1',
    }))
    # Signed time the form was shown; checked in spam.spam_reason()
    form_ts = forms.CharField(required=False, widget=forms.HiddenInput)

    class Meta:
        model = Inquiry
        fields = ['name', 'email', 'phone', 'interest', 'message', 'consent', 'plot']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'input', 'placeholder': 'F.eks. Kari Nordmann', 'autocomplete': 'name'}),
            'email': forms.EmailInput(attrs={'class': 'input', 'placeholder': 'F.eks. kari@epost.no', 'autocomplete': 'email'}),
            'phone': forms.TextInput(attrs={
                'class': 'input', 'placeholder': 'F.eks. 482 58 000', 'autocomplete': 'tel', 'inputmode': 'tel', 'type': 'tel',
            }),
            'interest': forms.Select(attrs={'class': 'input'}),
            # Filled in by the plot picker on the homepage; empty on the normal contact page
            'plot': forms.HiddenInput,
            'message': forms.Textarea(attrs={
                'class': 'input', 'rows': 5, 'maxlength': MESSAGE_MAX_LENGTH,
                'placeholder': 'F.eks. Vi er interessert i en tomt med utsikt og vil gjerne komme på visning i juni.',
            }),
        }
        field_classes = {'plot': ForgivingPlotField}
        error_messages = {
            'name': {'required': 'Skriv inn navnet ditt.'},
            'email': {'required': 'Skriv inn e-postadressen din.', 'invalid': 'Skriv inn en gyldig e-postadresse.'},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['consent'].required = True
        # Only plots a visitor can actually see may be attached to an inquiry
        self.fields['plot'].queryset = Plot.objects.public()
        self.fields['plot'].required = False
        self.fields['consent'].error_messages['required'] = 'Du må godta personvernerklæringen for å sende skjemaet.'
        self.fields['message'].validators.append(MaxLengthValidator(
            MESSAGE_MAX_LENGTH, message='Beskjeden kan være på høyst %(limit_value)d tegn (nå er den %(show_value)d).'))
        # A bound form shown again with errors keeps the posted token. So does the form given back
        # after a CSRF failure (views.csrf_failure): a fresh token there would make a quick
        # second «Send» look «too fast», and hide a real customer as spam.
        self.initial.setdefault('form_ts', make_form_token())

    def clean_name(self):
        # Invisible format characters (zero-width space and the like) are dropped, and every run of
        # whitespace – line breaks included – becomes one space, so the name is safe in an e-mail subject
        name = ''.join(ch for ch in self.cleaned_data['name'] if unicodedata.category(ch) != 'Cf')
        name = ' '.join(name.split())
        if not any(ch.isalpha() for ch in name):
            raise forms.ValidationError('Skriv inn navnet ditt med bokstaver.')
        return name

    def clean(self):
        cleaned_data = super().clean()
        posted_plot = str(self.data.get(self.add_prefix('plot'), '')).strip() if self.is_bound else ''
        if posted_plot and cleaned_data.get('plot') is None and 'message' in cleaned_data:
            # The plot was deleted (or the id is nonsense): the inquiry is saved without it,
            # but staff can still see that the visitor asked about a specific plot
            plot_id = posted_plot[:20] if posted_plot.isdigit() else 'ukjent'
            note = f'(Sendt fra en tomt som ikke finnes lenger på nettsiden, tomt-id {plot_id}.)'
            cleaned_data['message'] = '\n\n'.join(filter(None, [cleaned_data['message'], note]))
        return cleaned_data

    def clean_phone(self):
        phone = self.cleaned_data['phone'].strip()
        if not phone:
            return ''
        digits = re.sub(r'\D', '', phone)
        if not re.fullmatch(r'[\d\s+().-]+', phone) or not 8 <= len(digits) <= 15:
            raise forms.ValidationError('Skriv inn et gyldig telefonnummer, f.eks. 482 58 000.')
        return phone

    def spam_reason(self, extra_signals=()):
        return spam_reason(self.cleaned_data, self.cleaned_data.get('form_ts'), extra_signals)
