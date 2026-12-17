from urllib.parse import urlparse

from django.conf import settings
from django.contrib.sitemaps import Sitemap
from django.db.models import Max
from django.urls import reverse

from apps.blog.models import Blog

from .models import Plot

# Every public page with a fixed URL. llms.py uses the same list.
PUBLIC_PAGES = [
    'hjemme', 'tomter', 'hyttetomter_valdres', 'hytter', 'om_vaset', 'aktiviteter',
    'om_oss', 'nyheter', 'kontakt', 'personvern',
]


class SiteSitemap(Sitemap):
    """Always use the public domain, whatever the Site table or request host says."""
    protocol = urlparse(settings.SITE_URL).scheme or 'https'

    def get_domain(self, site=None):
        return urlparse(settings.SITE_URL).netloc


class PageSitemap(SiteSitemap):
    changefreq = 'monthly'

    def items(self):
        return PUBLIC_PAGES

    def location(self, item):
        return reverse(item)

    def lastmod(self, item):
        """Only for pages whose content comes from the database: the plot lists change with the plots,
        the news list with the posts, the homepage with both. The other pages are plain templates;
        a file date there would only say when the site was last deployed, so they get none."""
        plots_changed = Plot.objects.aggregate(last=Max('updated_at'))['last']
        news_changed = Blog.objects.public().aggregate(last=Max('updated_at'))['last']
        dates = {
            'tomter': [plots_changed],
            'hyttetomter_valdres': [plots_changed],
            'nyheter': [news_changed],
            'hjemme': [plots_changed, news_changed],
        }.get(item, [])
        dates = [d for d in dates if d]
        return max(dates) if dates else None


class BlogSitemap(SiteSitemap):
    changefreq = 'monthly'

    def items(self):
        return Blog.objects.public()

    def lastmod(self, post):
        # A back-dated post edited before its publishing date: never older than the date it shows
        return max(post.updated_at, post.published_at)


class PlotSitemap(SiteSitemap):
    """One page per plot (/tomter/11/) – sold ones too, so the page someone shared still works."""
    changefreq = 'weekly'

    def items(self):
        return Plot.objects.public()

    def lastmod(self, plot):
        return plot.updated_at


SITEMAPS = {
    'pages': PageSitemap,
    'blog': BlogSitemap,
    'tomter': PlotSitemap,
}
