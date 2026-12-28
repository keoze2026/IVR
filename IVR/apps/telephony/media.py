"""
Serve prompt audio to the carrier over the app's own public URL.

Twilio fetches a ``<Play>`` URL from the public internet, so it cannot use a
presigned link to MinIO on an internal address (``http://minio:9000/...``) —
that host does not resolve outside the compose network. This streams the object
from storage through the app instead, at

    https://<public-base>/webhooks/media/prompt/<asset-id>/

which is already public and HTTPS. The id is an unguessable UUID and the audio
is an operator's own uploaded prompt, so it is served without authentication so
the carrier can fetch it; nothing sensitive (recordings, PII) is exposed here.
"""

from __future__ import annotations

from django.conf import settings
from django.core import signing
from django.http import Http404, StreamingHttpResponse
from rest_framework.permissions import AllowAny
from rest_framework.views import APIView

_SPEECH_SALT = "ivr.speech"


def speech_token(s3_key: str) -> str:
    return signing.dumps(s3_key, salt=_SPEECH_SALT)


def _stream(key: str, mime_type: str = "") -> StreamingHttpResponse:
    from apps.common.storage import s3_client

    obj = s3_client().get_object(Bucket=settings.S3_BUCKET_PROMPTS, Key=key)
    response = StreamingHttpResponse(
        obj["Body"].iter_chunks(),
        content_type=mime_type or obj.get("ContentType") or "audio/mpeg",
    )
    length = obj.get("ContentLength")
    if length is not None:
        response["Content-Length"] = str(length)
    response["Cache-Control"] = "private, max-age=3600"
    return response


class SpeechMediaView(APIView):
    """
    Pre-rendered speech, by a signed and expiring token.

    These files have no record of their own, only a storage key. The signature
    is what stops the URL from being used to read any other object.
    """

    authentication_classes: list = []
    permission_classes = [AllowAny]

    def get(self, request, token):
        try:
            key = signing.loads(token, salt=_SPEECH_SALT,
                                max_age=settings.CALL_STATE_TTL_SECONDS)
        except signing.BadSignature as exc:  # expired ones included
            raise Http404("Unknown audio.") from exc
        return _stream(key)


class PromptMediaView(APIView):
    # Public: the carrier fetches this with no credential and no signature.
    authentication_classes: list = []
    permission_classes = [AllowAny]

    def get(self, request, asset_id):
        from apps.ivr.models import AudioAsset

        asset = (
            AudioAsset.objects.unscoped()
            .filter(pk=asset_id)
            .only("id", "storage_key", "mime_type")
            .first()
        )
        if not asset or not asset.storage_key:
            raise Http404("Unknown audio.")

        return _stream(asset.storage_key, asset.mime_type)
