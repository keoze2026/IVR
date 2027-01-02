"""
API v1 router aggregation (spec 11).

One router for the whole versioned surface keeps the URL namespace flat and
predictable for the frontend:

    /api/v1/campaigns/
    /api/v1/contact-lists/
    /api/v1/contacts/
    /api/v1/flows/
    /api/v1/caller-ids/
    /api/v1/calls/
    /api/v1/dnc/
    /api/v1/consent/
"""

from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.accounts.platform import (
    PlatformViewSet,
    platform_overview,
    platform_schema,
)
from apps.accounts.support import (
    ContactDetailsView,
    SupportChatView,
    SupportInboxView,
    SupportReplyView,
)
from apps.accounts.views import (
    APIKeyViewSet,
    EmployeeViewSet,
    LoginView,
    MeView,
    MFAView,
)
from apps.campaigns.pool_views import (
    AudioPoolViewSet,
    CLIPoolViewSet,
    PaymentWebhookView,
    TariffViewSet,
    WalletViewSet,
)
from apps.campaigns.quickdial import QuickDialView
from apps.campaigns.views import CallerIDViewSet, CampaignViewSet
from apps.compliance.views import (
    CallingWindowViewSet,
    ConsentRecordViewSet,
    DNCEntryViewSet,
)
from apps.contacts.views import ContactListViewSet, ContactViewSet
from apps.ivr.audio_views import AudioAssetViewSet
from apps.ivr.views import (
    IVRFlowVersionViewSet,
    IVRFlowViewSet,
    TransferEndpointViewSet,
)
from apps.telephony.views import CallLogViewSet, CarrierHealthView

router = DefaultRouter()
router.register("campaigns", CampaignViewSet, basename="campaign")
router.register("caller-ids", CallerIDViewSet, basename="caller-id")
router.register("contact-lists", ContactListViewSet, basename="contact-list")
router.register("contacts", ContactViewSet, basename="contact")
router.register("flows", IVRFlowViewSet, basename="flow")
router.register("flow-versions", IVRFlowVersionViewSet, basename="flow-version")
router.register("calls", CallLogViewSet, basename="call")
router.register("dnc", DNCEntryViewSet, basename="dnc")
router.register("consent", ConsentRecordViewSet, basename="consent")
router.register("calling-windows", CallingWindowViewSet, basename="calling-window")
router.register("api-keys", APIKeyViewSet, basename="api-key")
router.register("employees", EmployeeViewSet, basename="employee")
router.register("audio", AudioAssetViewSet, basename="audio")
router.register("audio-pools", AudioPoolViewSet, basename="audio-pool")
router.register("cli-pools", CLIPoolViewSet, basename="cli-pool")
router.register("wallet", WalletViewSet, basename="wallet")
router.register("tariffs", TariffViewSet, basename="tariff")
router.register("transfer-endpoints", TransferEndpointViewSet,
                basename="transfer-endpoint")

urlpatterns = [
    # Not a viewset: there is no collection here, only the caller. Registered
    # before the router so "me" cannot be shadowed by a future detail route.
    path("me/", MeView.as_view(), name="me"),
    path("auth/login/", LoginView.as_view(), name="login"),
    path("auth/mfa/", MFAView.as_view(), name="mfa"),
    path("support/contact/", ContactDetailsView.as_view(), name="support-contact"),
    path("support/messages/", SupportChatView.as_view(), name="support-chat"),
    path("payments/webhook/<str:provider>/", PaymentWebhookView.as_view(),
         name="payment-webhook"),
    path("quick-dial/", QuickDialView.as_view(), name="quick-dial"),
    path("carriers/health/", CarrierHealthView.as_view(), name="carrier-health"),

    # Platform administration. Superuser-only and deliberately not
    # tenant-scoped; see apps/accounts/platform.py.
    path("platform/schema/", platform_schema, name="platform-schema"),
    path("platform/overview/", platform_overview, name="platform-overview"),
    # Before the generic routes, which would read "support" as a model name.
    path("platform/support/", SupportInboxView.as_view(), name="support-inbox"),
    path("platform/support/<uuid:user_id>/", SupportReplyView.as_view(),
         name="support-reply"),
    path(
        "platform/<str:resource>/",
        PlatformViewSet.as_view({"get": "list", "post": "create"}),
        name="platform-list",
    ),
    path(
        "platform/<str:resource>/<str:pk>/reset-code/",
        PlatformViewSet.as_view({"post": "reset_code"}),
        name="platform-reset-code",
    ),
    path(
        "platform/<str:resource>/<str:pk>/reset-2fa/",
        PlatformViewSet.as_view({"post": "reset_2fa"}),
        name="platform-reset-2fa",
    ),
    path(
        "platform/<str:resource>/<str:pk>/",
        PlatformViewSet.as_view(
            {"get": "retrieve", "patch": "partial_update",
             "put": "update", "delete": "destroy"}
        ),
        name="platform-detail",
    ),

    path("", include(router.urls)),
]
