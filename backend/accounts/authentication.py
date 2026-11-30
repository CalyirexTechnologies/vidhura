from django.conf import settings
from rest_framework_simplejwt.authentication import JWTAuthentication


class CookieJWTAuthentication(JWTAuthentication):
    """Reads the access token from the httpOnly cookie (browsers) or the Authorization header (API clients).

    request.auth is the validated token. PIN sessions carry scope="pin" plus tid/mid/did claims.
    """

    def authenticate(self, request):
        header = self.get_header(request)
        raw = self.get_raw_token(header) if header is not None else None
        if raw is None:
            raw = request.COOKIES.get(settings.APP_AUTH["ACCESS_COOKIE"])
        if not raw:
            return None
        validated = self.get_validated_token(raw)
        return self.get_user(validated), validated
