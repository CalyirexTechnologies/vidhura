"""People and sign-in. These tables are global (not per business): one person, one identity (spec §4.1, §5)."""

import uuid

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models
from django.utils import timezone

from core.i18n import DEFAULT_LANGUAGE, LANGUAGE_CHOICES
from core.validators import normalize_phone


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, phone=None, name="", email=None, **extra):
        """phone=None makes a PIN-only person (counter staff with no phone): they can never sign in with OTP."""
        user = self.model(phone=normalize_phone(phone) if phone else None, name=name or "", email=email or None, **extra)
        user.set_unusable_password()  # people sign in with OTP; passwords are for platform staff only
        user.save(using=self._db)
        return user

    def create_superuser(self, phone, password=None, **extra):
        extra.setdefault("is_platform_staff", True)
        user = self.create_user(phone, **extra)
        if password:
            user.set_password(password)
            user.save(using=self._db)
        return user


class User(AbstractBaseUser):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    phone = models.CharField(
        max_length=20, unique=True, null=True, blank=True,
        help_text="E.164, e.g. +919876543210. Empty for PIN-only counter staff.",
    )
    email = models.EmailField(unique=True, null=True, blank=True)
    name = models.CharField(max_length=120, blank=True)
    language = models.CharField(max_length=5, choices=LANGUAGE_CHOICES, default=DEFAULT_LANGUAGE)
    is_active = models.BooleanField(default=True)
    is_platform_staff = models.BooleanField(default=False)
    date_joined = models.DateTimeField(default=timezone.now)
    terms_accepted_at = models.DateTimeField(null=True, blank=True)
    terms_version = models.CharField(max_length=40, blank=True)

    USERNAME_FIELD = "phone"
    REQUIRED_FIELDS: list[str] = []

    objects = UserManager()

    def __str__(self) -> str:
        return self.name or self.phone or str(self.id)


class OtpChallenge(models.Model):
    """One OTP sent to a phone. Only a keyed hash of the code is stored."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    phone = models.CharField(max_length=20)
    code_hash = models.CharField(max_length=64)
    purpose = models.CharField(max_length=20, default="login")
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    consumed_at = models.DateTimeField(null=True, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["phone", "-created_at"])]

    def __str__(self) -> str:
        return f"OTP for {self.phone} at {self.created_at:%Y-%m-%d %H:%M}"


class LoginEvent(models.Model):
    """Every sign-in attempt, success or failure (spec §5: audit of sign-ins and PIN switches)."""

    class Kind(models.TextChoices):
        OTP_REQUEST = "otp_request"
        OTP_VERIFY = "otp_verify"
        PIN = "pin"
        REFRESH = "refresh"
        LOGOUT = "logout"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    phone = models.CharField(max_length=20, blank=True)
    kind = models.CharField(max_length=20, choices=Kind.choices)
    success = models.BooleanField()
    tenant_id = models.UUIDField(null=True, blank=True)
    device_id = models.UUIDField(null=True, blank=True)
    detail = models.CharField(max_length=200, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["phone", "-created_at"]), models.Index(fields=["user", "-created_at"])]

    def __str__(self) -> str:
        return f"{self.kind} {'ok' if self.success else 'failed'} {self.phone}"
