"""Check the email and Telegram settings by sending one message on each."""

from django.core.management.base import BaseCommand

from apps.common import notify
from apps.common.tasks import NotSent, send_email, send_telegram


class Command(BaseCommand):
    help = "Send a test message by Telegram, and by email when --to is given."

    def add_arguments(self, parser):
        parser.add_argument("--to", help="email address to send the test to")

    def handle(self, *args, to=None, **options):
        text = "Test message from the IVR system. Messages are working."
        checks = [("Telegram", notify.telegram_ready(), lambda: send_telegram(text))]
        if to:
            checks.append(("Email", notify.email_ready(),
                           lambda: send_email(to, "IVR test message", text)))
        for name, ready, send in checks:
            if not ready:
                self.stdout.write(f"{name}: not set up in .env")
                continue
            try:
                send()
                self.stdout.write(f"{name}: sent")
            except NotSent as exc:
                self.stdout.write(f"{name}: FAILED ({exc})")
