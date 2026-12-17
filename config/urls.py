from django.conf import settings
from django.contrib import admin
from django.contrib.sitemaps.views import sitemap
from django.urls import include, path, re_path
from django.views.generic import RedirectView
from django.views.static import serve

from apps.blog import views as blog_views
from apps.core import views
from apps.core.sitemaps import SITEMAPS

handler404 = 'apps.core.views.custom_404'
handler500 = 'apps.core.views.custom_500'


def moved_to(name):
    """A permanent (301) redirect to a named page, so old links keep their Google ranking."""
    return RedirectView.as_view(pattern_name=name, permanent=True, query_string=False)


def old_page(path_without_slash):
    """'oversiktskart' -> a pattern for /oversiktskart/ and /oversiktskart. Without this, the link
    without a slash took two redirects (first to add the slash, then to the new page) – one is enough."""
    return rf'^{path_without_slash}/?$'


urlpatterns = [
    # Pages
    path('', views.hjemme, name='hjemme'),
    path('tomter/', views.tomter, name='tomter'),
    path('tomter/<str:nummer>/', views.tomt_detail, name='tomt_detail'),  # one page per plot: /tomter/11/
    path('hyttetomter-valdres/', views.hyttetomter_valdres, name='hyttetomter_valdres'),
    path('hytter/', views.hytter, name='hytter'),
    path('om-vaset/', views.om_vaset, name='om_vaset'),
    path('aktiviteter/', views.aktiviteter, name='aktiviteter'),
    path('om-oss/', views.om_oss, name='om_oss'),
    path('nyheter/', blog_views.nyheter, name='nyheter'),
    path('nyheter/<int:pk>/<slug:slug>/', blog_views.nyhet_detail, name='nyhet_detail'),
    path('nyheter/<int:pk>/deling.jpg', blog_views.nyhet_share_image, name='nyhet_share_image'),
    path('kontakt/', views.kontakt, name='kontakt'),
    path('personvern/', views.personvern, name='personvern'),

    # SEO files
    path('sitemap.xml', sitemap, {'sitemaps': SITEMAPS}, name='sitemap'),
    path('robots.txt', views.robots_txt, name='robots_txt'),
    path('llms.txt', views.llms_txt, name='llms_txt'),
    path('llms-full.txt', views.llms_full_txt, name='llms_full_txt'),

    # Old URLs from the previous WordPress website – permanent redirects keep their Google ranking.
    # The full list with reasons is in CLIENT-BRIEF.md ("Page map").
    re_path(old_page('oversiktskart'), moved_to('tomter')),
    # The FINN ads (plots and cabins) are listed under the plot map now
    re_path(old_page('vare-finn-annonser'), moved_to('tomter')),
    re_path(old_page('personvernerklaering'), moved_to('personvern')),
    # The zoning plan documents are under the plot map; the old post stays a draft
    re_path(old_page('reguleringsplan-vedtatt'), moved_to('tomter')),
    re_path(old_page('skogsavvirkning-pabegynt'), moved_to('nyheter')),
    re_path(old_page('baerar-i-ar'), moved_to('nyheter')),
    re_path(old_page('category/ukategorisert'), moved_to('nyheter')),
    re_path(old_page('author/webmaster'), moved_to('nyheter')),
    re_path(old_page('feed'), moved_to('nyheter')),
    path('wp-sitemap.xml', moved_to('sitemap')),
    re_path(r'^wp-sitemap-[\w-]+\.xml$', moved_to('sitemap')),
    # Old WordPress photos and files are gone for good: 410 tells Google to drop them sooner than a 404
    re_path(r'^wp-content/', views.gone),
    # Leftover demo pages from the WordPress theme
    re_path(r'^portfolio(?:_cat)?/[\w-]+/?$', moved_to('hytter')),
    re_path(old_page('page_category/classic'), moved_to('hjemme')),
    re_path(old_page('classic-help-center'), moved_to('hjemme')),
    re_path(old_page('page-404-custom'), moved_to('hjemme')),

    # The project pages were replaced by the suppliers on the Hytter page
    path('prosjekter/', moved_to('hytter')),
    re_path(r'^prosjekter/[\w-]+/(?:deling\.jpg)?$', moved_to('hytter')),
    path('favicon.ico', views.favicon, name='favicon'),

    path('dashboard/', include('apps.dashboard.urls')),
    path('admin/', admin.site.urls),
]

if settings.DEBUG:
    # On the live server nginx serves /media/ directly
    urlpatterns += [
        re_path(r'^%s(?P<path>.*)$' % settings.MEDIA_URL.lstrip('/'), serve, {'document_root': settings.MEDIA_ROOT}),
    ]
