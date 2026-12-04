"""Delete old login attempts and activity log lines, so personal data (IP addresses,
usernames, customer names in the log) isn't kept for longer than it is useful.

    python manage.py prune_logs            # delete what is too old
    python manage.py prune_logs --dry-run  # only show how much would be deleted

Run it once a month from cron (see README, «Cleaning old logs»). Running it twice
does no harm: the second run finds nothing left to delete.
"""
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.dashboard.models import ActivityLog, LoginAttempt

# Login attempts are only needed for the 15-minute lockout and the «failed logins
# the last 7 days» figure; 90 days leaves room to look into a break-in attempt
LOGIN_ATTEMPT_DAYS = 90
# The activity log answers «who changed this plot and when» – two years covers
# a whole sales season and the one after it
ACTIVITY_MONTHS = 24


class Command(BaseCommand):
    help = f'Delete login attempts older than {LOGIN_ATTEMPT_DAYS} days and activity older than {ACTIVITY_MONTHS} months.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Only report, delete nothing.')

    def handle(self, *args, dry_run=False, **options):
        now = timezone.now()
        jobs = [
            ('login attempts', LoginAttempt.objects.filter(created_at__lt=now - timedelta(days=LOGIN_ATTEMPT_DAYS))),
            # A month counted as 30 days is close enough for a cleanup
            ('activity log lines', ActivityLog.objects.filter(created_at__lt=now - timedelta(days=30 * ACTIVITY_MONTHS))),
        ]
        verb = 'Would delete' if dry_run else 'Deleted'
        totals = []
        for label, old in jobs:
            count = old.count()
            if count and not dry_run:
                old.delete()
            self.stdout.write(f'{verb} {count} {label}.')
            totals.append(count)
        self.stdout.write(self.style.SUCCESS(f'{verb} {sum(totals)} rows in total.'))
