"""
Customer service: contact details, and the support chat.

The chat is built in rather than bought, so customers' messages stay in this
database. A person writes from the Help page; the message also goes to the
company's Telegram and support address; a platform administrator answers from
the administration area.
"""

from django.conf import settings
from django.db.models import Count, Max, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import SupportMessage, User
from apps.accounts.platform import IsPlatformAdministrator
from apps.common import notify
from apps.common.utils import acting_user

#: The latest messages shown. Older ones stay in the database.
SHOWN = 200
#: Messages one person may send in an hour, so the chat cannot flood Telegram.
MAX_PER_HOUR = 60


class MessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = SupportMessage
        fields = ["id", "from_staff", "body", "created_at"]
        read_only_fields = ["id", "from_staff", "created_at"]


def _conversation(user) -> list:
    latest = SupportMessage.objects.filter(user=user).order_by("-created_at")[:SHOWN]
    return MessageSerializer(list(latest)[::-1], many=True).data


class ContactDetailsView(APIView):
    """`GET /api/v1/support/contact/` — public: how to reach the company."""

    authentication_classes: list = []
    permission_classes: list = []

    def get(self, request):
        return Response({
            "email": settings.SUPPORT_EMAIL,
            "phone": settings.SUPPORT_PHONE,
            "hours": settings.SUPPORT_HOURS,
        })


class SupportChatView(APIView):
    """`/api/v1/support/messages/` — the signed-in person's own conversation."""

    permission_classes = [IsAuthenticated]

    def _person(self, request):
        user = acting_user(request)
        if user is None:
            raise PermissionDenied("The support chat is for people, not access keys.")
        return user

    def get(self, request):
        user = self._person(request)
        SupportMessage.objects.filter(
            user=user, from_staff=True, read_at=None
        ).update(read_at=timezone.now())
        return Response({"messages": _conversation(user)})

    def post(self, request):
        user = self._person(request)
        incoming = MessageSerializer(data=request.data)
        incoming.is_valid(raise_exception=True)
        hour_ago = timezone.now() - timezone.timedelta(hours=1)
        if SupportMessage.objects.filter(
            user=user, from_staff=False, created_at__gte=hour_ago
        ).count() >= MAX_PER_HOUR:
            return Response(
                {"error": {"code": "too_many_messages",
                           "message": "Too many messages. Try again in an hour."}},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )
        message = incoming.save(user=user, author=user)
        organization = user.organization.name if user.organization else "no organisation"
        text = f"💬 Support message from {user.username} ({organization}):\n{message.body}"
        notify.telegram(text)
        notify.email(settings.SUPPORT_EMAIL, f"Support message from {user.username}",
                     text)
        return Response(MessageSerializer(message).data, status=status.HTTP_201_CREATED)


class SupportInboxView(APIView):
    """`GET /api/v1/platform/support/` — every conversation, newest first."""

    permission_classes = [IsPlatformAdministrator]

    def get(self, request):
        people = (
            User.objects.filter(support_messages__isnull=False)
            .annotate(
                latest=Max("support_messages__created_at"),
                unread=Count("support_messages", filter=Q(
                    support_messages__from_staff=False,
                    support_messages__read_at=None)),
            )
            .select_related("organization").order_by("-latest")[:SHOWN]
        )
        return Response({"conversations": [
            {"user": str(p.pk), "username": p.username,
             "organization": p.organization.name if p.organization else None,
             "latest": p.latest, "unread": p.unread}
            for p in people
        ]})


class SupportReplyView(APIView):
    """`/api/v1/platform/support/{user}/` — read one conversation and answer it."""

    permission_classes = [IsPlatformAdministrator]

    def get(self, request, user_id):
        user = get_object_or_404(User, pk=user_id)
        SupportMessage.objects.filter(
            user=user, from_staff=False, read_at=None
        ).update(read_at=timezone.now())
        return Response({"username": user.username, "messages": _conversation(user)})

    def post(self, request, user_id):
        user = get_object_or_404(User, pk=user_id)
        incoming = MessageSerializer(data=request.data)
        incoming.is_valid(raise_exception=True)
        message = incoming.save(user=user, author=request.user, from_staff=True)
        notify.email(user.email, "Support has answered you",
                     f"{message.body}\n\nReply on the Help page: "
                     f"{settings.PUBLIC_BASE_URL}/help")
        return Response(MessageSerializer(message).data, status=status.HTTP_201_CREATED)
