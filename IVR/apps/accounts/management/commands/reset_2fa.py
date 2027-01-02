"""Clear somebody's two-step sign-in from the server, e.g. a lost phone."""

from django.core.management.base import BaseCommand, CommandError

from apps.accounts import mfa
from apps.accounts.models import User


class Command(BaseCommand):
    help = "Forget a person's authenticator app; they set up a new one at next sign-in."

    def add_arguments(self, parser):
        parser.add_argument("username", nargs="?")
        parser.add_argument("--everyone", action="store_true",
                            help="needed after changing DJANGO_SECRET_KEY")

    def handle(self, *args, username=None, everyone=False, **options):
        if bool(username) == everyone:
            raise CommandError("Give one username, or --everyone.")
        people = (User.objects.exclude(mfa_secret="") if everyone
                  else User.objects.filter(username__iexact=username))
        if username and not people:
            raise CommandError(f"Nobody is called {username}.")
        for user in people:
            mfa.reset(user)
            self.stdout.write(f"{user.username}: two-step sign-in cleared")
