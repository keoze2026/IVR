"""
Pools, wallet and tariffs — the resources a job is assembled from.

Audio pools and CLI pools are collections the dispatcher rotates across; the
wallet is the credit a job spends; tariffs are what a minute costs. All are
org-scoped and edited by an operator, so they sit on the ordinary tenant
viewset base rather than the platform-admin surface.
"""

from __future__ import annotations

from decimal import Decimal

from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import HasCapability, IsOrganizationMember
from apps.campaigns import payments
from apps.campaigns.models import CLIPool, Tariff, Wallet, WalletEntry
from apps.common.mixins import AuditedActionMixin, TenantViewSetMixin
from apps.common.pagination import SmallPageNumberPagination
from apps.common.utils import acting_user
from apps.ivr.models import AudioPool


class AudioPoolSerializer(serializers.ModelSerializer):
    member_count = serializers.SerializerMethodField()
    user = serializers.SerializerMethodField()

    class Meta:
        model = AudioPool
        fields = ["id", "name", "description", "rotation", "members",
                  "member_count", "user", "created_at"]
        read_only_fields = ["id", "created_at", "member_count", "user"]

    def get_member_count(self, obj) -> int:
        return obj.members.count()

    def get_user(self, obj) -> str:
        return getattr(obj.created_by, "username", "") or ""

    def validate_members(self, value):
        org = self.context["request"].organization
        for asset in value:
            if asset.organization_id != org.id:
                raise serializers.ValidationError("A sound from another organisation.")
        return value


class AudioPoolViewSet(TenantViewSetMixin, AuditedActionMixin, viewsets.ModelViewSet):
    """/api/v1/audio-pools/ — collections of sounds a job plays from."""

    queryset = AudioPool.objects.prefetch_related("members").order_by("name")
    serializer_class = AudioPoolSerializer
    permission_classes = [IsOrganizationMember, HasCapability]
    pagination_class = SmallPageNumberPagination
    required_capabilities = {
        "list": "flow.view", "retrieve": "flow.view",
        "create": "flow.edit", "update": "flow.edit",
        "partial_update": "flow.edit", "destroy": "flow.edit",
        "default": "flow.view",
    }

    def perform_create(self, serializer):
        user = self.request.user if hasattr(self.request.user, "_meta") else None
        serializer.save(organization=self.request.organization, created_by=user)

class CLIPoolSerializer(serializers.ModelSerializer):
    member_count = serializers.SerializerMethodField()
    user = serializers.SerializerMethodField()

    class Meta:
        model = CLIPool
        fields = ["id", "name", "description", "rotation", "members",
                  "member_count", "user", "created_at"]
        read_only_fields = ["id", "created_at", "member_count", "user"]

    def get_member_count(self, obj) -> int:
        return obj.members.count()

    def get_user(self, obj) -> str:
        return getattr(obj.created_by, "username", "") or ""

    def validate_members(self, value):
        org = self.context["request"].organization
        for caller in value:
            if caller.organization_id != org.id:
                raise serializers.ValidationError("A number from another organisation.")
        return value


class CLIPoolViewSet(TenantViewSetMixin, AuditedActionMixin, viewsets.ModelViewSet):
    """/api/v1/cli-pools/ — collections of caller IDs a job dials from."""

    queryset = CLIPool.objects.prefetch_related("members").order_by("name")
    serializer_class = CLIPoolSerializer
    permission_classes = [IsOrganizationMember, HasCapability]
    pagination_class = SmallPageNumberPagination
    required_capabilities = {
        "list": "campaign.view", "retrieve": "campaign.view",
        "create": "org.manage", "update": "org.manage",
        "partial_update": "org.manage", "destroy": "org.manage",
        "default": "campaign.view",
    }

class WalletEntrySerializer(serializers.ModelSerializer):
    class Meta:
        model = WalletEntry
        fields = ["id", "kind", "amount", "description", "created_at"]


class WalletSerializer(serializers.ModelSerializer):
    recent = serializers.SerializerMethodField()
    topup_enabled = serializers.SerializerMethodField()

    class Meta:
        model = Wallet
        fields = ["id", "balance", "currency", "low_balance_threshold", "recent",
                  "topup_enabled"]
        read_only_fields = fields

    def get_recent(self, obj):
        return WalletEntrySerializer(
            obj.entries.order_by("-created_at")[:20], many=True
        ).data

    def get_topup_enabled(self, _obj) -> bool:
        return payments.ready()


class TopUpSerializer(serializers.Serializer):
    amount = serializers.DecimalField(
        max_digits=10, decimal_places=2, min_value=Decimal("5"),
        max_value=Decimal("5000"),
    )


class WalletViewSet(TenantViewSetMixin, AuditedActionMixin,
                    viewsets.ReadOnlyModelViewSet):
    """
    /api/v1/wallet/ — the organisation's calling credit.

    Read-only to operators: money moves through top-ups and reconciled call
    costs, never by editing the balance directly. A settable balance is a
    settable invoice.
    """

    queryset = Wallet.objects.all()
    serializer_class = WalletSerializer
    permission_classes = [IsOrganizationMember, HasCapability]
    required_capabilities = {"topup": "org.manage"}
    pagination_class = SmallPageNumberPagination

    def list(self, request, *args, **kwargs):
        # One wallet per org; create it lazily so a fresh tenant is not a 404.
        Wallet.objects.get_or_create(organization=request.organization)
        return super().list(request, *args, **kwargs)

    @action(detail=False, methods=["post"])
    def topup(self, request):
        """Open the payment company's page. The wallet changes once it is paid."""
        if not payments.ready():
            raise ValidationError("Online payment is not set up yet.")
        # A plain serializer: get_serializer() here is the wallet's own.
        asked = TopUpSerializer(data=request.data)
        asked.is_valid(raise_exception=True)
        amount = asked.validated_data["amount"]
        try:
            url = payments.start(request.organization, amount, acting_user(request))
        except payments.PaymentError as exc:
            raise ValidationError(str(exc)) from None
        self.audit("wallet.topup_started", request.organization, amount=str(amount))
        return Response({"url": url}, status=status.HTTP_201_CREATED)


class PaymentWebhookView(APIView):
    """
    `POST /api/v1/payments/webhook/{provider}/` — the payment company's news.

    Not under /webhooks/, which only the phone carriers' addresses may reach.
    The signature is the only thing that proves who is calling.
    """

    authentication_classes: list = []
    permission_classes: list = []
    throttle_classes: list = []

    def post(self, request, provider):
        if not payments.configured(provider):
            raise NotFound()
        event = payments.read_event(provider, request.headers, request.body)
        if event is None:
            raise PermissionDenied("Signature not accepted.")
        if event:
            payments.credit(provider, event["topup"], event["cents"], event["currency"])
        return Response({"received": True})


class TariffSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tariff
        fields = ["id", "name", "prefix", "per_minute", "connect_fee",
                  "increment_seconds", "currency", "is_active", "created_at"]
        read_only_fields = ["id", "created_at"]


class TariffViewSet(TenantViewSetMixin, AuditedActionMixin, viewsets.ModelViewSet):
    """/api/v1/tariffs/ — per-destination call pricing."""

    queryset = Tariff.objects.order_by("-prefix")
    serializer_class = TariffSerializer
    permission_classes = [IsOrganizationMember, HasCapability]
    pagination_class = SmallPageNumberPagination
    required_capabilities = {
        "list": "campaign.view", "retrieve": "campaign.view",
        "create": "org.manage", "update": "org.manage",
        "partial_update": "org.manage", "destroy": "org.manage",
        "default": "campaign.view",
    }
