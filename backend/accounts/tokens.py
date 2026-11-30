"""JWTs carried in httpOnly cookies (spec §5)."""

from datetime import timedelta

from django.conf import settings
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken


def issue_user_tokens(user) -> tuple[str, str]:
    refresh = RefreshToken.for_user(user)
    return str(refresh.access_token), str(refresh)


def issue_pin_token(membership, device) -> str:
    """A shift token for a shared device. No refresh token: when the shift ends, sign in with the PIN again."""
    token = AccessToken.for_user(membership.user)
    token.set_exp(lifetime=timedelta(hours=settings.APP_AUTH["PIN_SESSION_HOURS"]))
    token["scope"] = "pin"
    token["tid"] = str(membership.tenant_id)
    token["mid"] = str(membership.id)
    token["did"] = str(device.id)
    return str(token)


def _cookie_kwargs(path: str) -> dict:
    cfg = settings.APP_AUTH
    return {"httponly": True, "secure": cfg["COOKIE_SECURE"], "samesite": cfg["COOKIE_SAMESITE"], "path": path}


def set_auth_cookies(response, access: str, refresh: str | None = None, access_max_age: int | None = None) -> None:
    cfg = settings.APP_AUTH
    jwt = settings.SIMPLE_JWT
    response.set_cookie(
        cfg["ACCESS_COOKIE"],
        access,
        max_age=access_max_age or int(jwt["ACCESS_TOKEN_LIFETIME"].total_seconds()),
        **_cookie_kwargs("/"),
    )
    if refresh:
        response.set_cookie(
            cfg["REFRESH_COOKIE"],
            refresh,
            max_age=int(jwt["REFRESH_TOKEN_LIFETIME"].total_seconds()),
            **_cookie_kwargs(cfg["REFRESH_COOKIE_PATH"]),
        )


def clear_auth_cookies(response) -> None:
    cfg = settings.APP_AUTH
    response.delete_cookie(cfg["ACCESS_COOKIE"], path="/", samesite=cfg["COOKIE_SAMESITE"])
    response.delete_cookie(cfg["REFRESH_COOKIE"], path=cfg["REFRESH_COOKIE_PATH"], samesite=cfg["COOKIE_SAMESITE"])
