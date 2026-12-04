import math

from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.html import strip_tags
from django.views.decorators.cache import never_cache

from apps.core.seo import BUSINESS, site_url
from apps.core.share import share_image_response
from apps.core.templatetags.seo import plain
from apps.core.views import plot_picker_context

from .models import Blog

WORDS_PER_MINUTE = 200
# Google rewrites descriptions much shorter than this, and cuts them after about 155 characters
DESCRIPTION_MIN = 110
DESCRIPTION_MAX = 155


def reading_minutes(text):
    """A 450-word post -> 3."""
    words = len(strip_tags(text or '').split())
    return max(1, math.ceil(words / WORDS_PER_MINUTE))


def post_title(post):
    """'Ulven hyttegrend' -> 'Ulven hyttegrend | Brakastølen', but a title that already names
    Brakastølen ('Våre samarbeidspartnere på Brakastølen') doesn't get the brand twice."""
    title = post.meta_title or post.title
    if BUSINESS['name'].lower() in title.lower():
        return title
    return f"{title} | {BUSINESS['name']}"


def post_description(post):
    """The SEO description, else the excerpt if it is long enough, else the excerpt followed by the
    start of the text – cut at a word, at most 155 characters."""
    if post.meta_description:
        return post.meta_description
    excerpt = ' '.join(post.excerpt.split())
    if len(excerpt) >= DESCRIPTION_MIN:
        return plain(excerpt, DESCRIPTION_MAX)
    text = plain(post.text)
    if excerpt and not text.startswith(excerpt[:40]):
        text = f'{excerpt} {text}'
    return plain(text, DESCRIPTION_MAX)


def nyheter(request):
    posts = Blog.objects.public()
    return render(request, 'blog/nyheter.html', {'posts': posts})


def image_is_portrait(image):
    """Tall images (e.g. printed ads) are shown whole beside the text instead of cropped wide."""
    if not image:
        return False
    try:
        return image.height > image.width
    except (OSError, ValueError):  # missing or unreadable file: treat as a normal photo
        return False


@never_cache  # the plot picker's viewing form carries a CSRF token, which must never be stale
def nyhet_detail(request, pk, slug):
    is_staff = request.user.is_authenticated and request.user.is_staff
    # Staff can preview drafts; visitors only ever see published posts.
    posts = Blog.objects.all() if is_staff else Blog.objects.public()
    post = get_object_or_404(posts, pk=pk)
    if post.slug != slug:
        return redirect(post.get_absolute_url(), permanent=True)
    return render(request, 'blog/nyhet-detail.html', {
        'post': post,
        'page_title': post_title(post),
        'page_description': post_description(post),
        # The 1200×630 JPEG made from the post's image (nyhet_share_image), for sharing previews
        'share_image': reverse('nyhet_share_image', args=[post.pk]) if post.image else '',
        'is_draft': not post.is_published,
        'more_posts': Blog.objects.public().exclude(pk=post.pk)[:3],
        'minutes': reading_minutes(post.text),
        'image_portrait': image_is_portrait(post.image),
        # From SITE_URL, never the request host, so a shared link always points at the real domain
        'share_url': site_url() + post.get_absolute_url(),
        **plot_picker_context(),
    })


def nyhet_share_image(request, pk):
    """The post's image as a 1200×630 JPEG for Facebook, LinkedIn and Messenger previews."""
    post = get_object_or_404(Blog.objects.public(), pk=pk)
    if not post.image:
        raise Http404('Nyheten har ikke noe bilde.')
    return share_image_response(post.image.path)
