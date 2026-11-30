"""Sign-in endpoints. These run without a tenant; PIN sign-in opens the device's tenant itself."""

import uuid

from django.conf import settings
from django.contrib.auth.hashers import check_password
from django.core.cache import cache
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.tokens import RefreshToken

from core.context import activate, request_meta
from core.validators import normalize_phone

from . import otp
from .models import LoginEvent, User
from .tokens import clear_auth_cookies, issue_pin_token, issue_user_tokens, set_auth_cookies


def _meta():
    meta = request_meta()
    return {"ip": meta.ip if meta else None, "user_agent": meta.user_agent if meta else ""}


def _phone(raw) -> str:
    try:
        return normalize_phone(raw)
    except DjangoValidationError as exc:
        raise serializers.ValidationError({"phone": exc.messages}) from exc


def _allowed() -> set:
    return getattr(settings, "LOGIN", {}).get("ALLOW_ONLY") or set()


def may_sign_in(phone: str | None) -> bool:
    """Only the authorized numbers may sign in while the list is set (settings.LOGIN)."""
    allow = _allowed()
    return not allow or (phone or "") in allow


def _not_authorized(phone: str | None, kind: str, **extra) -> Response:
    LoginEvent.objects.create(phone=phone or "", kind=kind, success=False, detail="not authorized", **extra, **_meta())
    n = len(_allowed())
    return Response({"detail": f"This number doesn't have access. Vidhura is open to {n} authorized mobile numbers only.",
                     "code": "not_authorized"}, status=403)


class PublicAuthView(APIView):
    authentication_classes: list = []  # a stale cookie must never block signing in
    permission_classes = [AllowAny]


class OtpRequestView(PublicAuthView):
    @extend_schema(
        request=inline_serializer("OtpRequest", {"phone": serializers.CharField()}),
        responses=inline_serializer("OtpSent", {"sent": serializers.BooleanField(), "expires_in": serializers.IntegerField(),
                                                "dev_code": serializers.CharField(required=False),
                                                "via": serializers.CharField(required=False)}),
    )
    def post(self, request):
        phone = _phone(request.data.get("phone"))
        if not may_sign_in(phone):
            return _not_authorized(phone, "otp_request")
        try:
            code, how = otp.issue(phone, ip=_meta()["ip"])
        except otp.OtpThrottled:
            LoginEvent.objects.create(phone=phone, kind="otp_request", success=False, detail="throttled", **_meta())
            return Response({"detail": "Too many codes requested. Try again in an hour."}, status=429)
        except otp.OtpDeliveryUnavailable:
            return Response({"detail": "Sign-in codes cannot be sent right now."}, status=503)
        LoginEvent.objects.create(phone=phone, kind="otp_request", success=True, **_meta())
        body = {"sent": True, "expires_in": settings.OTP["TTL_SECONDS"]}
        if how == "screen":
            body["dev_code"] = code
        elif how in ("whatsapp", "sms"):
            body["via"] = how
        return Response(body)


SignedInUser = inline_serializer("SignedInUser", {
    "id": serializers.UUIDField(), "name": serializers.CharField(), "phone": serializers.CharField(),
    "language": serializers.CharField()})
PinRosterMember = inline_serializer("PinRosterMember", {
    "id": serializers.UUIDField(), "name": serializers.CharField(), "title": serializers.CharField(),
    "role": serializers.CharField()}, many=True)
PinDevice = inline_serializer("PinDevice", {
    "id": serializers.UUIDField(), "name": serializers.CharField(), "location": serializers.CharField()})


class OtpVerifyView(PublicAuthView):
    @extend_schema(
        request=inline_serializer("OtpVerify", {"phone": serializers.CharField(), "code": serializers.CharField()}),
        responses=inline_serializer("OtpVerified", {"is_new": serializers.BooleanField(), "user": SignedInUser}),
    )
    def post(self, request):
        phone = _phone(request.data.get("phone"))
        if not may_sign_in(phone):
            return _not_authorized(phone, "otp_verify")
        code = str(request.data.get("code", ""))
        if not otp.verify(phone, code):
            LoginEvent.objects.create(phone=phone, kind="otp_verify", success=False, detail="wrong or expired", **_meta())
            # Return (not raise) so the attempt counter is committed, not rolled back.
            return Response({"detail": "That code is wrong or has expired."}, status=400)
        user = User.objects.filter(phone=phone).first()
        is_new = user is None
        if is_new:
            user = User.objects.create_user(phone)
        if not user.is_active:
            return Response({"detail": "This account is disabled."}, status=403)
        access, refresh = issue_user_tokens(user)
        LoginEvent.objects.create(user=user, phone=phone, kind="otp_verify", success=True, **_meta())
        response = Response({"is_new": is_new, "user": {"id": str(user.id), "name": user.name, "phone": user.phone,
                                                        "language": user.language}})
        set_auth_cookies(response, access, refresh)
        return response


class RefreshView(PublicAuthView):
    @extend_schema(request=None, responses=inline_serializer("Refreshed", {"refreshed": serializers.BooleanField()}))
    def post(self, request):
        raw = request.COOKIES.get(settings.APP_AUTH["REFRESH_COOKIE"])
        if not raw:
            return Response({"detail": "Not signed in."}, status=401)
        # A number taken off the authorized list loses its session here, at the next renewal (within 15 minutes).
        if _allowed():
            try:
                user_id = RefreshToken(raw).get(settings.SIMPLE_JWT.get("USER_ID_CLAIM", "user_id"))
            except TokenError:
                user_id = None
            if user_id is not None:
                phone = User.objects.filter(id=user_id).values_list("phone", flat=True).first()
                if not may_sign_in(phone):
                    response = _not_authorized(phone, "refresh")
                    clear_auth_cookies(response)
                    return response
        ser = TokenRefreshSerializer(data={"refresh": raw})
        try:
            ser.is_valid(raise_exception=True)
        except (TokenError, InvalidToken):
            response = Response({"detail": "Session expired. Please sign in again."}, status=401)
            clear_auth_cookies(response)
            return response
        response = Response({"refreshed": True})
        set_auth_cookies(response, ser.validated_data["access"], ser.validated_data.get("refresh"))
        return response


class LogoutView(PublicAuthView):
    @extend_schema(request=None, responses={204: None})
    def post(self, request):
        raw = request.COOKIES.get(settings.APP_AUTH["REFRESH_COOKIE"])
        if raw:
            try:
                RefreshToken(raw).blacklist()
            except TokenError:
                pass
        response = Response(status=status.HTTP_204_NO_CONTENT)
        clear_auth_cookies(response)
        return response


def _open_device(token: str):
    """Device tokens look like '<tenant id>.<secret>'. Activate that tenant, then find the device."""
    from tenancy.services import find_device

    tenant_part = (token or "").split(".", 1)[0]
    try:
        tenant_id = uuid.UUID(tenant_part)
    except ValueError:
        return None, None
    activate(tenant_id, None)
    return tenant_id, find_device(token)


class PinRosterView(PublicAuthView):
    """The 'who are you?' screen on a counter device: names of people at this location who have a PIN."""

    @extend_schema(
        request=inline_serializer("PinRosterRequest", {"device_token": serializers.CharField()}),
        responses=inline_serializer("PinRoster", {"device": PinDevice, "members": PinRosterMember}),
    )
    def post(self, request):
        from tenancy.models import Membership, MembershipLocation

        _, device = _open_device(request.data.get("device_token", ""))
        if device is None:
            return Response({"detail": "This device is not registered."}, status=404)
        here = MembershipLocation.objects.filter(location=device.location).values("membership_id")
        members = (
            Membership.objects.select_related("user", "role")
            .filter(status="active")
            .exclude(pin_hash="")
            .filter(models_q_all_or_here(here))
            .filter(**({"user__phone__in": _allowed()} if _allowed() else {}))
            .order_by("user__name")
        )
        return Response({
            "device": {"id": str(device.id), "name": device.name, "location": device.location.name},
            "members": [{"id": str(m.id), "name": m.user.name or "Team member", "title": m.title, "role": m.role.name}
                        for m in members],
        })


def models_q_all_or_here(here_subquery):
    from django.db.models import Q

    return Q(all_locations=True) | Q(id__in=here_subquery)


class PinLoginView(PublicAuthView):
    @extend_schema(
        request=inline_serializer("PinLogin", {
            "device_token": serializers.CharField(), "member_id": serializers.UUIDField(), "pin": serializers.CharField()}),
        responses=inline_serializer("PinSession", {
            "member": inline_serializer("PinMember", {"id": serializers.UUIDField(), "name": serializers.CharField()}),
            "tenant_id": serializers.UUIDField()}),
    )
    def post(self, request):
        from tenancy.models import Membership

        cfg = settings.APP_AUTH
        tenant_id, device = _open_device(request.data.get("device_token", ""))
        if device is None:
            return Response({"detail": "This device is not registered."}, status=404)
        member_id = str(request.data.get("member_id", ""))
        lock_key = f"pinfail:{device.id}:{member_id}"
        if cache.get(lock_key, 0) >= cfg["PIN_MAX_FAILURES"]:
            return Response({"detail": "Too many wrong PINs. Ask a manager, or wait 15 minutes."}, status=429)

        membership = Membership.objects.select_related("user").filter(id=member_id, status="active").first() \
            if _is_uuid(member_id) else None
        pin = str(request.data.get("pin", ""))
        ok = (
            membership is not None
            and membership.pin_hash
            and check_password(pin, membership.pin_hash)
            and (membership.all_locations or device.location_id in membership.location_ids())
        )
        if not ok:
            cache.set(lock_key, cache.get(lock_key, 0) + 1, cfg["PIN_LOCKOUT_SECONDS"])
            LoginEvent.objects.create(user=membership.user if membership else None, kind="pin", success=False,
                                      tenant_id=tenant_id, device_id=device.id, detail="wrong pin", **_meta())
            return Response({"detail": "Wrong PIN."}, status=400)

        if not may_sign_in(membership.user.phone):
            return _not_authorized(membership.user.phone, "pin", tenant_id=tenant_id, device_id=device.id)
        cache.delete(lock_key)
        device.last_seen_at = timezone.now()
        device.save(update_fields=["last_seen_at", "updated_at"])
        token = issue_pin_token(membership, device)
        LoginEvent.objects.create(user=membership.user, kind="pin", success=True, tenant_id=tenant_id,
                                  device_id=device.id, **_meta())
        response = Response({"member": {"id": str(membership.id), "name": membership.user.name},
                             "tenant_id": str(tenant_id)})
        set_auth_cookies(response, token, access_max_age=cfg["PIN_SESSION_HOURS"] * 3600)
        return response


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
        return True
    except ValueError:
        return False


class AccessView(PublicAuthView):
    """What the sign-in page says about who may sign in: how many numbers are authorized, and each one masked to its
    last five digits (the full numbers never leave the server)."""

    @extend_schema(request=None, responses=inline_serializer("SignInAccess", {
        "restricted": serializers.BooleanField(), "numbers": serializers.IntegerField(),
        "masked": serializers.ListField(child=serializers.CharField())}))
    def get(self, request):
        from core.validators import mask_phone

        allowed = _allowed()
        return Response({"restricted": bool(allowed), "numbers": len(allowed),
                         "masked": sorted(mask_phone(p) for p in allowed)})
