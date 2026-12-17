"""FINN ads, 18.12.2026: two prices on the website were older than the ads on FINN, and FINN is
always the right price (client's rule). A price the client has already changed in the dashboard
is left alone: only the old value is replaced."""
from django.db import migrations

# finnkode -> (old price on the website, asking price on FINN 18.12.2026)
PRICES = {
    '471023190': (1850000, 1650000),  # Tomt, Brakastølvegen 110
    '284633576': (5440000, 5816000),  # Utsiktshytte på solrik tomt ca. 1000 moh.
}


def update_prices(apps, schema_editor):
    FinnAd = apps.get_model('core', 'FinnAd')
    for code, (old_price, new_price) in PRICES.items():
        FinnAd.objects.filter(url__endswith=f'finnkode={code}', price=old_price).update(price=new_price)


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0013_plot_photo'),
    ]

    operations = [
        migrations.RunPython(update_prices, migrations.RunPython.noop),
    ]
