"""Work out the visitor's IP address, for rate limits and the login log.

Behind nginx (BEHIND_PROXY=True, the default) the address comes from the
X-Forwarded-For header. nginx is set up with
`proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for`, which *appends*
the real address to whatever the visitor sent. So only the last entry can be
trusted: a bot can put anything it likes in front of it to dodge rate limits.
"""
import ipaddress

from django.conf import settings


def valid_ip(value):
    """' 10.0.0.1 ' -> '10.0.0.1'; 'junk' -> ''."""
    value = (value or '').strip()
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return ''


def client_ip(request):
    """The visitor's IP address, or '' if none is known.

    Never returns junk: LoginAttempt.ip is a GenericIPAddressField, and an
    invalid value would crash the login page on PostgreSQL.
    """
    remote_addr = valid_ip(request.META.get('REMOTE_ADDR'))
    if not getattr(settings, 'BEHIND_PROXY', True):
        return remote_addr
    forwarded = request.META.get('HTTP_X_FORWARDED_FOR', '')
    # The rightmost entry is the one nginx added; everything before it is typed by the visitor
    last_entry = forwarded.split(',')[-1] if forwarded else ''
    return valid_ip(last_entry) or remote_addr
