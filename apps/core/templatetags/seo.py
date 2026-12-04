"""Template tags that print structured data (JSON-LD) for search engines and AI assistants."""
import html
import json
import re

from django import template
from django.urls import reverse
from django.utils.html import strip_tags
from django.utils.safestring import mark_safe

from apps.core import seo
from apps.core.richtext import sanitize_html

register = template.Library()


def render_jsonld(data):
    # '</' is escaped so text can never close the <script> tag early
    text = json.dumps(data, ensure_ascii=False, indent=None).replace('</', '<\\/')
    return mark_safe(f'<script type="application/ld+json">{text}</script>')


# Where one block of text ends and the next begins. strip_tags alone glues them together:
# '<h2>Hytteleverandører</h2><ul><li>Tinde Hytter' -> 'HytteleverandørerTinde Hytter'.
BLOCK_BOUNDARY = re.compile(r'<(?:br|/?(?:p|div|h[1-6]|ul|ol|li|blockquote|tr|td|th|dt|dd))\b[^>]*>', re.IGNORECASE)


def plain(text, limit=None):
    """'<h2>Fin</h2><p>Tomt &amp; hytte</p>' -> 'Fin Tomt & hytte', clipped at a word boundary.
    Sanitised first: strip_tags alone would keep the contents of a <script> tag."""
    text = BLOCK_BOUNDARY.sub(' ', sanitize_html(text or ''))
    text = ' '.join(html.unescape(strip_tags(text)).split())
    if limit and len(text) > limit:
        text = text[:limit - 1].rsplit(' ', 1)[0] + '…'
    return text


def webpage(page_type, path, name):
    url = seo.absolute(path)
    return {
        '@type': page_type,
        '@id': url + '#webpage',
        'url': url,
        'name': name,
        'inLanguage': 'nb-NO',
        'isPartOf': {'@id': seo.site_url() + '/#website'},
        'about': {'@id': seo.organization_id()},
    }


@register.filter
def absolute_url(url):
    """'/static/x.jpg' -> 'https://www.brakastølen.no/static/x.jpg' (always SITE_URL, never the request host)."""
    return seo.absolute(url)


@register.simple_tag
def schema_site():
    """Business, the cabin area and the website, printed on every page from base.html."""
    return render_jsonld(seo.graph(seo.business_schema(), seo.place_schema(), seo.website_schema()))


@register.simple_tag
def schema_breadcrumbs(*args):
    """{% schema_breadcrumbs "Nyheter" "/nyheter/" "Reguleringsplan vedtatt" "/nyheter/3/reguleringsplan-vedtatt/" %}"""
    items = list(zip(args[0::2], args[1::2]))
    return render_jsonld(seo.graph(seo.breadcrumb_schema(items)))


@register.simple_tag(takes_context=True)
def schema_page(context, name, title, description=''):
    """A plain page: the WebPage and its breadcrumbs. name is the breadcrumb (as shown on the page),
    title the page's own name. {% schema_page "Om Vaset" "Om Vaset i Valdres" "…" %}"""
    path = context['request'].path
    page = webpage('WebPage', path, title)
    if description:
        page['description'] = description
    page['breadcrumb'] = {'@id': seo.absolute(path) + '#breadcrumb'}
    crumbs = seo.breadcrumb_schema([(name, path)])
    crumbs['@id'] = seo.absolute(path) + '#breadcrumb'
    return render_jsonld(seo.graph(page, crumbs))


@register.simple_tag(takes_context=True)
def schema_service(context, name, description, service_type=''):
    path = context['request'].path
    page = webpage('WebPage', path, name)
    page['description'] = description
    page['mainEntity'] = {'@id': seo.absolute(path) + '#service'}
    return render_jsonld(seo.graph(
        page,
        seo.breadcrumb_schema([(name, path)]),
        seo.service_schema(name, description, path, service_type or None),
    ))


@register.simple_tag
def schema_faq(faq=None):
    """FAQPage with exactly the questions the page shows – pass the same list as faq-list.html gets."""
    return render_jsonld(seo.graph(seo.faq_schema(faq)))


@register.simple_tag
def schema_home(faq=None):
    """Homepage: the page itself, the offer catalogue and the FAQ (the same questions the page shows)."""
    page = webpage('WebPage', '/', f"{seo.BUSINESS['name']} – hyttetomter på Vaset i Valdres")
    page['description'] = seo.BUSINESS['description']
    page['mainEntity'] = {'@id': seo.organization_id()}
    catalog = {
        '@type': 'OfferCatalog',
        '@id': seo.site_url() + '/#offers',
        'name': 'Tomter og hytter på Brakastølen',
        'itemListElement': [
            {
                '@type': 'Offer',
                'itemOffered': {'@type': 'Service', 'name': name, 'url': seo.absolute(reverse(url_name))},
                'seller': {'@id': seo.organization_id()},
            }
            for name, url_name in (('Hyttetomter', 'tomter'), ('Nøkkelferdige hytter', 'hytter'))
        ],
    }
    business = {'@id': seo.organization_id(), 'hasOfferCatalog': {'@id': seo.site_url() + '/#offers'}}
    return render_jsonld(seo.graph(page, business, catalog, seo.faq_schema(faq)))


@register.simple_tag
def schema_plots(plots, faq=None):
    """Tomter page: each plot for sale as an Offer, plus breadcrumbs and the FAQ the page shows."""
    offers = [seo.plot_offer_schema(plot) for plot in plots if plot.status == 'available' and plot.price]
    page = webpage('CollectionPage', reverse('tomter'), 'Hyttetomter til salgs på Brakastølen, Vaset')
    nodes = [page, seo.breadcrumb_schema([('Tomter', reverse('tomter'))])]
    if faq:
        nodes.append(seo.faq_schema(faq))
    if offers:
        nodes.append({'@type': 'OfferCatalog', '@id': seo.absolute(reverse('tomter')) + '#ledige-tomter',
                      'name': 'Ledige hyttetomter', 'itemListElement': offers})
    return render_jsonld(seo.graph(*nodes))


@register.simple_tag
def schema_about():
    b = seo.BUSINESS
    page = webpage('AboutPage', reverse('om_oss'), f"Om {b['company']}")
    page['mainEntity'] = {'@id': seo.organization_id()}
    person = {
        '@type': 'Person',
        '@id': seo.site_url() + reverse('om_oss') + '#daglig-leder',
        'name': b['manager'],
        'jobTitle': b['manager_title'],
        'worksFor': {'@id': seo.organization_id()},
    }
    return render_jsonld(seo.graph(page, person, seo.breadcrumb_schema([('Om oss', reverse('om_oss'))])))


@register.simple_tag
def schema_contact():
    page = webpage('ContactPage', reverse('kontakt'), f"Kontakt {seo.BUSINESS['name']}")
    return render_jsonld(seo.graph(page, seo.breadcrumb_schema([('Kontakt', reverse('kontakt'))])))


def blog_posting(post, full=False):
    url = seo.absolute(post.get_absolute_url())
    data = {
        '@type': 'BlogPosting',
        '@id': url + '#article',
        'headline': post.title[:110],
        'description': post.meta_description or post.excerpt or plain(post.text, 155),
        'url': url,
        'mainEntityOfPage': url,
        'datePublished': post.published_at.isoformat(),
        # A post edited before its (back-dated) publishing date still counts as modified then
        'dateModified': max(post.updated_at, post.published_at).isoformat(),
        'inLanguage': 'nb-NO',
        'author': {'@type': 'Person', 'name': post.author} if post.author else {'@id': seo.organization_id()},
        'publisher': {'@id': seo.organization_id()},
    }
    if post.image:
        data['image'] = seo.absolute(reverse('nyhet_share_image', args=[post.pk]))
    if full:
        text = plain(post.text)
        data['articleBody'] = text
        data['wordCount'] = len(text.split())
    return data


@register.simple_tag
def schema_blog(posts):
    blog = {
        '@type': 'Blog',
        '@id': seo.site_url() + reverse('nyheter') + '#blog',
        'url': seo.absolute(reverse('nyheter')),
        'name': f"Nyheter – {seo.BUSINESS['name']}",
        'inLanguage': 'nb-NO',
        'publisher': {'@id': seo.organization_id()},
        'blogPost': [blog_posting(p) for p in posts],
    }
    return render_jsonld(seo.graph(blog, seo.breadcrumb_schema([('Nyheter', reverse('nyheter'))])))


@register.simple_tag
def schema_blog_post(post):
    crumbs = seo.breadcrumb_schema([('Nyheter', reverse('nyheter')), (post.title, post.get_absolute_url())])
    return render_jsonld(seo.graph(blog_posting(post, full=True), crumbs))


@register.simple_tag
def schema_plot(plot):
    """A plot's own page: the plot for sale (or sold) and its breadcrumbs – see seo.plot_schema."""
    return render_jsonld(seo.plot_schema(plot))
