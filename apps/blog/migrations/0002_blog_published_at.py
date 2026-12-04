"""Give every news post a publishing date of its own.

The posts were all created on 20.10.2026 when the new site was set up, so both published news
showed that date. They get the dates they had on the old website (the dates in their image file
names), and a meta description long enough for Google. Every other post keeps created_at.
"""
from datetime import datetime
from zoneinfo import ZoneInfo

import django.utils.timezone
from django.db import migrations, models

OSLO = ZoneInfo('Europe/Oslo')

# pk -> (title starts with, publishing date, meta description). Matched on both, so a database
# where the posts got other ids is left alone instead of getting the wrong dates.
OLD_SITE_POSTS = {
    1: ('Ulven hyttegrend', datetime(2022, 2, 1, 12, 0, tzinfo=OSLO),
        'Ulven hyttegrend ligger på oversiden av Brakastølen på Vaset: kun 10 tomter i enden av vegen, '
        'og langrennssporet går rett forbi feltet.'),
    2: ('Våre samarbeidspartnere på Brakastølen', datetime(2023, 7, 1, 12, 0, tzinfo=OSLO),
        'Hytteleverandører, tomt og grunnmur, planlegging, finansiering og oppgjør – '
        'samarbeidspartnerne som bygger hytter på Brakastølen, Vaset i Valdres.'),
    3: ('Kampanje: to gratis el-sykler', datetime(2024, 7, 5, 12, 0, tzinfo=OSLO), ''),
}


def set_publishing_dates(apps, schema_editor):
    Blog = apps.get_model('blog', 'Blog')
    for post in Blog.objects.all():
        fields = {'published_at': post.created_at}
        known = OLD_SITE_POSTS.get(post.pk)
        if known and post.title.startswith(known[0]):
            fields['published_at'] = known[1]
            if known[2] and not post.meta_description:
                fields['meta_description'] = known[2]
        # update() leaves updated_at alone: nothing the client wrote has changed
        Blog.objects.filter(pk=post.pk).update(**fields)


class Migration(migrations.Migration):

    dependencies = [
        ('blog', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='blog',
            name='published_at',
            field=models.DateTimeField(default=django.utils.timezone.now, help_text='Datoen som vises på nyheten. Nyhetene sorteres etter denne datoen.', verbose_name='Publiseringsdato'),
        ),
        migrations.AlterModelOptions(
            name='blog',
            options={'ordering': ['-published_at', '-created_at'], 'verbose_name': 'Nyhet', 'verbose_name_plural': 'Nyheter'},
        ),
        migrations.RunPython(set_publishing_dates, migrations.RunPython.noop),
    ]
