"""Django settings. Values come from environment variables (backend/.env in development)."""

import os
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env_bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


DEBUG = env_bool("DJANGO_DEBUG", False)
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY") or ("dev-only-insecure-key" if DEBUG else "")
if not SECRET_KEY:
    raise RuntimeError("DJANGO_SECRET_KEY is required when DJANGO_DEBUG is off")
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.postgres",
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "drf_spectacular",
    # Platform apps. Spec §3: modules plug into the core, never into each other's tables.
    "core",
    "accounts",
    "tenancy",
    "access",
    "audit",
    "metering",
    "messaging",
    "ads",
    "tasks",
    "resources",
    "catalog",
    "customers",
    "marketing",
    "sales",
    "people",
    "ai",
    "home",
    "money",
    "inventory",
    "integrations",
    "loyalty",
    "cctv",
    "vision",  # Frigate (self-hosted NVR) person events -> table visits and service timings
    "feedback",
    "compliance",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "core.middleware.RequestContextMiddleware",
    "core.middleware.CsrfHeaderMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": []},
    }
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("DB_NAME", "eq"),
        "USER": os.environ.get("DB_USER", "eq_app"),
        "PASSWORD": os.environ.get("DB_PASSWORD", ""),
        "HOST": os.environ.get("DB_HOST", "localhost"),
        "PORT": os.environ.get("DB_PORT", "5440"),
        # Every request is one transaction. The tenant context is written into that transaction
        # with set_config(..., is_local => true), so it can never leak into the next request.
        "ATOMIC_REQUESTS": True,
        "CONN_MAX_AGE": int(os.environ.get("DB_CONN_MAX_AGE", "0")),
    },
    # Read-only, cross-business reporting (cost and margin console, spec §18). No business screen uses it: only
    # management commands and the platform-staff cost page (metering/platform.py).
    "platform": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("DB_NAME", "eq"),
        "USER": os.environ.get("DB_PLATFORM_USER", "eq_platform"),
        "PASSWORD": os.environ.get("DB_PLATFORM_PASSWORD", ""),
        "HOST": os.environ.get("DB_HOST", "localhost"),
        "PORT": os.environ.get("DB_PORT", "5440"),
        "TEST": {"MIRROR": "default"},
    },
}

AUTH_USER_MODEL = "accounts.User"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LANGUAGE_CODE = "en-in"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["accounts.authentication.CookieJWTAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=15),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=30),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": False,
    "SIGNING_KEY": os.environ.get("JWT_SIGNING_KEY") or SECRET_KEY,
    "USER_ID_FIELD": "id",
    "USER_ID_CLAIM": "user_id",
}

# Cookie transport for the JWTs (httpOnly, so page scripts can never read them).
APP_AUTH = {
    "ACCESS_COOKIE": "eq_access",
    "REFRESH_COOKIE": "eq_refresh",
    "REFRESH_COOKIE_PATH": "/api/auth/",
    "COOKIE_SECURE": not DEBUG,
    "COOKIE_SAMESITE": "Lax",
    # Decision 21 Nov 2026: 30 days on phones and counter devices alike. Counters still lock when idle.
    "PIN_SESSION_HOURS": 24 * 30,
    "MAX_OWNERS": 5,
    "PIN_MAX_FAILURES": 5,
    "PIN_LOCKOUT_SECONDS": 15 * 60,
}

# Terms of service and privacy policy. Bump the version when the text changes; people re-accept.
LEGAL = {"VERSION": os.environ.get("LEGAL_VERSION", "2026-11-21-draft")}

# Message delivery (spec §5, §18). MODE=dev sends nothing: codes are logged and echoed in dev.
# MODE=msg91 sends WhatsApp first, then SMS. Templates must be pre-approved (WhatsApp) / DLT-registered (SMS).
# Email through a Gmail / Google Workspace account with an app password (SMTP). Empty = preview only.
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = os.environ.get("SMTP_HOST", "smtp.gmail.com")
EMAIL_PORT = int(os.environ.get("SMTP_PORT", "587"))
EMAIL_USE_TLS = True
EMAIL_HOST_USER = os.environ.get("SMTP_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("SMTP_PASSWORD", "").replace(" ", "")  # Google shows app passwords in groups of 4
# The From address. Empty: the SMTP account itself (Gmail/Workspace). Amazon SES needs a verified address here.
EMAIL_FROM = os.environ.get("SMTP_FROM", "")
EMAIL_TIMEOUT = 20

# WhatsApp from the business's own number through the local bridge (whatsapp-bridge/, WPPConnect). "msg91" uses
# MSG91 templates instead.
WHATSAPP = {"PROVIDER": os.environ.get("WHATSAPP_PROVIDER", "msg91"),
            "BRIDGE_URL": os.environ.get("WHATSAPP_BRIDGE_URL", "http://127.0.0.1:21465"),
            "BRIDGE_TOKEN": os.environ.get("WHATSAPP_BRIDGE_TOKEN", ""),
            # Offers go out slowly so the number isn't flagged: seconds between messages and a daily cap.
            "OFFER_GAP_SECONDS": int(os.environ.get("WHATSAPP_OFFER_GAP_SECONDS", "10")),
            "OFFER_DAILY_CAP": int(os.environ.get("WHATSAPP_OFFER_DAILY_CAP", "150")),
            # Demos: only these numbers (last 10 digits) get WhatsApp; empty sends to everyone.
            "ALLOW_ONLY": {d[-10:] for d in ("".join(ch for ch in x if ch.isdigit())
                           for x in os.environ.get("WHATSAPP_ALLOW_ONLY", "").split(",")) if len(d) >= 10}}

# Where people open links we send them (the digital bill, rate your visit).
def _lan_ip() -> str:
    """This machine's address on the local network (so phones on the same Wi-Fi can open links we send)."""
    import socket

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))  # no packet is sent; it only picks the outgoing interface
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


LAN_IP = _lan_ip() if DEBUG else ""
WEB_URL = (os.environ.get("WEB_URL") or (f"http://{LAN_IP}:5173" if DEBUG else "http://127.0.0.1:5173")).rstrip("/")
if DEBUG and LAN_IP and LAN_IP not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(LAN_IP)  # the web dev server forwards phone requests with this host

MESSAGING = {
    "MODE": os.environ.get("MESSAGING_MODE", "dev"),
    "CHANNELS": [c.strip() for c in os.environ.get("MESSAGING_CHANNELS", "whatsapp,sms").split(",") if c.strip()],
    "MSG91_AUTH_KEY": os.environ.get("MSG91_AUTH_KEY", ""),
    "MSG91_WA_NUMBER": os.environ.get("MSG91_WA_NUMBER", ""),
    "MSG91_WA_LANGUAGE": os.environ.get("MSG91_WA_LANGUAGE", "en"),
    "MSG91_WA_OTP_TEMPLATE": os.environ.get("MSG91_WA_OTP_TEMPLATE", ""),
    "MSG91_WA_OTP_HAS_BUTTON": env_bool("MSG91_WA_OTP_HAS_BUTTON", True),
    "MSG91_WA_INVITE_TEMPLATE": os.environ.get("MSG91_WA_INVITE_TEMPLATE", ""),
    "MSG91_WA_MARKETING_TEMPLATE": os.environ.get("MSG91_WA_MARKETING_TEMPLATE", ""),
    "MSG91_WA_DIGEST_TEMPLATE": os.environ.get("MSG91_WA_DIGEST_TEMPLATE", ""),
    # "7" for the daily-sales template with 7 values (shop, date, sales, bills, outlets, payments, items).
    "MSG91_WA_DIGEST_PARAMS": os.environ.get("MSG91_WA_DIGEST_PARAMS", "1"),
    # Bill template, 4 variables: customer first name, business, "bill 123 for Rs 240", bill link.
    "MSG91_WA_BILL_TEMPLATE": os.environ.get("MSG91_WA_BILL_TEMPLATE", ""),
    "MSG91_SMS_OTP_TEMPLATE_ID": os.environ.get("MSG91_SMS_OTP_TEMPLATE_ID", ""),
    "MSG91_SMS_OTP_VAR": os.environ.get("MSG91_SMS_OTP_VAR", "otp"),
    # DLT route: the 6-letter sender ID and the approved text, with ##code## and ##number## where they go.
    "MSG91_SMS_SENDER": os.environ.get("MSG91_SMS_SENDER", ""),
    "MSG91_SMS_OTP_TEXT": os.environ.get("MSG91_SMS_OTP_TEXT", ""),
    "MSG91_SMS_INVITE_TEMPLATE_ID": os.environ.get("MSG91_SMS_INVITE_TEMPLATE_ID", ""),
}

OTP = {
    "LENGTH": 6,
    "TTL_SECONDS": 300,
    "MAX_ATTEMPTS": 5,
    "MAX_PER_HOUR": 5,
    # Dev only: return the code in the API response instead of sending WhatsApp/SMS.
    "DEV_ECHO": env_bool("OTP_DEV_ECHO", DEBUG),
    # Numbers that get their code on WhatsApp from the linked business number (the local bridge), while everyone
    # else gets it filled in on screen in development.
    "WHATSAPP_NUMBERS": {("+91" + d[-10:]) for d in ("".join(ch for ch in x if ch.isdigit())
                         for x in os.environ.get("OTP_WHATSAPP_NUMBERS", "").split(",")) if len(d) >= 10},
    # Numbers that get a real SMS code even while everyone else sees it on screen (e.g. the owner's phone).
    "SMS_NUMBERS": {("+91" + d[-10:]) for d in ("".join(ch for ch in x if ch.isdigit())
                    for x in os.environ.get("OTP_SMS_NUMBERS", "").split(",")) if len(d) >= 10},
}

# Who may sign in: only these mobile numbers, when the list is set (LOGIN_ALLOW_ONLY, comma separated). Checked by
# the server at every way in: asking for a code, checking it, renewing a session, and PIN sign-in on a counter device.
# Empty: anyone may sign in.
LOGIN = {
    "ALLOW_ONLY": {("+91" + d[-10:]) for d in ("".join(ch for ch in x if ch.isdigit())
                   for x in os.environ.get("LOGIN_ALLOW_ONLY", "").split(",")) if len(d) >= 10},
}

# FX used to convert provider bills into INR (spec §18). Placeholder until a daily rate feed exists;
# every cost event stores the rate it used, so changing this never rewrites history.
METERING_FX_TO_INR = {"USD": os.environ.get("METERING_FX_USD_INR", "88.00")}

SPECTACULAR_SETTINGS = {
    "TITLE": "Platform API",
    "DESCRIPTION": "AI business manager for every business.",
    "VERSION": "0.1.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
    # Distinct enum names where several models share a field name (kind, status).
    "ENUM_NAME_OVERRIDES": {
        "CampaignAudienceEnum": "marketing.views.CAMPAIGN_AUDIENCES",
        "SeverityEnum": ["high", "medium", "low"],  # the home feed's (cameras have their own order)
        "CameraFeedKindEnum": "cctv.models.Camera.FeedKind",
        "CameraAlertRuleEnum": "cctv.models.Alert.Rule",
        "CameraAlertSeverityEnum": "cctv.models.Alert.Severity",
        "CameraAlertStatusEnum": "cctv.models.Alert.Status",
        "ResourceKindEnum": "resources.models.Resource.Kind",
        "CustomerSourceEnum": "customers.models.Customer.Source",
        "CustomerServiceSourceEnum": "customers.models.CustomerService.Source",
        "CustomerPhoneLabelEnum": "customers.models.CustomerPhone.Label",
        "MessageTemplateChannelEnum": "messaging.models.MessageTemplate.Channel",
        "MessageTemplatePurposeEnum": "messaging.models.MessageTemplate.Purpose",
        "CustomerMessageChannelEnum": "messaging.models.CustomerMessage.Channel",
        "CustomerMessageStatusEnum": "messaging.models.CustomerMessage.Status",
        "ResourceStatusEnum": "resources.models.Resource.Status",
        "TaskKindEnum": "tasks.models.Task.Kind",
        "TaskStatusEnum": "tasks.models.Task.Status",
        "ChecklistKindEnum": "tasks.models.Checklist.Kind",
        "DeviceKindEnum": "tenancy.models.Device.Kind",
        "MembershipStatusEnum": "tenancy.models.Membership.Status",
        "ItemKindEnum": "catalog.models.Item.Kind",
        "OrderStatusEnum": "sales.models.Order.Status",
        "OrderChannelEnum": "sales.models.Order.Channel",
        "OrderModeEnum": "sales.models.Order.Mode",
        "PaymentMethodEnum": "sales.models.Payment.Method",
        "RefundStatusEnum": "sales.models.Refund.Status",
        "ShiftStatusEnum": "sales.models.CashShift.Status",
        "ProposalKindEnum": "ai.models.Proposal.Kind",
        "ProposalStatusEnum": "ai.models.Proposal.Status",
        "ClockKindEnum": "people.models.ClockEvent.Kind",
        "ClockSourceEnum": "people.models.ClockEvent.Source",
        "LeaveStatusEnum": "people.models.LeaveRequest.Status",
        "ActionKindEnum": "ai.models.PendingAction.Kind",
        "ActionStatusEnum": "ai.models.PendingAction.Status",
        "TicketStatusEnum": "sales.models.KitchenTicket.Status",
        "LanguageEnum": "core.i18n.LANGUAGE_CHOICES",
        "CancelReasonEnum": "sales.services.CANCEL_REASON_CHOICES",
        "WastageReasonEnum": "inventory.models.Movement.Reason",
        "ReplyLanguageEnum": "ai.agent.REPLY_LANGUAGE_CHOICES",
        "ConversationSourceEnum": "ai.models.Conversation.Source",
        "ExpenseKindEnum": "money.models.Expense.Kind",
        "CameraAreaEnum": "cctv.models.Camera.Area",
        "CameraAudienceEnum": "cctv.models.Camera.Audience",
        "OnlinePaymentStatusEnum": "sales.models.OnlinePayment.Status",
        "FeedbackStatusEnum": "feedback.models.Feedback.Status",
        "PurchaseOrderStatusEnum": "inventory.models.PurchaseOrder.Status",
        "CampaignStatusEnum": "marketing.models.Campaign.Status",
        "ImageQualityEnum": "marketing.views.IMAGE_QUALITIES",
        "PostStatusEnum": "marketing.models.Post.Status",
        "InfluencerStatusEnum": "marketing.models.Influencer.Status",
        "ExpenseSourceEnum": "money.models.Expense.Source",
        "PayBasisEnum": "people.models.PayProfile.Basis",
        "ExpenseStatusEnum": "money.models.Expense.Status",
        "ExpensePaidByEnum": "money.models.Expense.PaidBy",
        "RecurringFrequencyEnum": "money.models.RecurringExpense.Frequency",
    },
    "SERVE_PERMISSIONS": ["rest_framework.permissions.AllowAny"] if DEBUG else ["rest_framework.permissions.IsAdminUser"],
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(levelname)s %(name)s: %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {"django.db.backends": {"level": "WARNING"}},
}

if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_CONTENT_TYPE_NOSNIFF = True
    SECURE_REFERRER_POLICY = "same-origin"

# AI Manager (spec decision 8): Claude through Amazon Bedrock. Credentials come from the standard AWS chain.
AI = {
    "REGION": os.environ.get("AI_REGION", "us-west-2"),
    "MODEL": os.environ.get("AI_MODEL", "us.anthropic.claude-sonnet-5-5"),
    "FAST_MODEL": os.environ.get("AI_FAST_MODEL", "us.anthropic.claude-haiku-5-5"),
    "MAX_TOOL_ROUNDS": int(os.environ.get("AI_MAX_TOOL_ROUNDS", "6")),
    # When Bedrock can't be reached (e.g. an expired event token), the same request goes to OpenAI.
    "OPENAI_BACKUP": env_bool("AI_OPENAI_BACKUP", True),
    "OPENAI_MODEL": os.environ.get("AI_OPENAI_MODEL", "gpt-5.4"),
    "OPENAI_FAST_MODEL": os.environ.get("AI_OPENAI_FAST_MODEL", "gpt-5.4-mini"),
}

# OpenAI: images for the marketing studio, the spoken replies (marin), Focus mode's live voice, and the typed AI's
# backup when Bedrock can't be reached (AI["OPENAI_MODEL"]). Typed answers run on Claude first.
OPENAI = {"API_KEY": os.environ.get("OPENAI_API_KEY", "").strip(),
          "IMAGE_MODEL": os.environ.get("OPENAI_IMAGE_MODEL", "gpt-image-2"),
          # Focus mode: full-duplex speech-to-speech over WebRTC (it listens while it speaks, so you can interrupt).
          # The transcribe model only writes the person's words on screen and in History; the voice model hears audio.
          "REALTIME_MODEL": os.environ.get("OPENAI_REALTIME_MODEL", "gpt-realtime-2.1"),
          "REALTIME_VOICE": os.environ.get("OPENAI_REALTIME_VOICE", "marin"),
          "REALTIME_TRANSCRIBE": os.environ.get("OPENAI_REALTIME_TRANSCRIBE", "gpt-4o-mini-transcribe")}

# Cashfree: UPI QR for the exact bill amount that confirms itself (sandbox until going live).
CASHFREE = {"APP_ID": os.environ.get("CASHFREE_APP_ID", "").strip(),
            "SECRET_KEY": os.environ.get("CASHFREE_SECRET_KEY", "").strip(),
            "ENV": os.environ.get("CASHFREE_ENV", "sandbox").strip().lower() or "sandbox"}

# Google Places (API New): find the business while signing up; rating and reviews on Home.
GOOGLE = {"PLACES_API_KEY": os.environ.get("GOOGLE_PLACES_API_KEY", "").strip()}

# Voice for the AI Manager (Sarvam): speech to text and text to speech in 11 Indian languages.
VOICE = {
    "SARVAM_API_KEY": os.environ.get("SARVAM_API_KEY", "").strip(),
    "STT_MODEL": os.environ.get("VOICE_STT_MODEL", "saaras:v4"),
    "TTS_MODEL": os.environ.get("VOICE_TTS_MODEL", "bulbul:v3"),
    "TTS_SPEAKER": os.environ.get("VOICE_TTS_SPEAKER", "kavya"),
    "TTS_PACE": float(os.environ.get("VOICE_TTS_PACE", "1.05")),
    # Who speaks the replies: "openai" (the marin voice, Sarvam as the fallback) or "sarvam".
    "TTS_PROVIDER": os.environ.get("VOICE_TTS_PROVIDER", "openai"),
    "OPENAI_TTS_MODEL": os.environ.get("VOICE_OPENAI_TTS_MODEL", "gpt-4o-mini-tts"),
    "OPENAI_TTS_VOICE": os.environ.get("VOICE_OPENAI_TTS_VOICE", "marin"),
}

# Frigate (self-hosted NVR on the outlet's own box): the live frame and person events at a table become table visits
# (vision app). No secrets: Frigate's API is reached on a local address with its auth off (e.g. an SSH tunnel to the
# box). VERIFY_TLS is off because Frigate's own certificate is self-signed on 127.0.0.1; turn it on for anything else.
FRIGATE = {
    "URL": os.environ.get("FRIGATE_URL", "https://127.0.0.1:18971").rstrip("/"),
    "VERIFY_TLS": env_bool("FRIGATE_VERIFY_TLS", False),
    "TIMEOUT": float(os.environ.get("FRIGATE_TIMEOUT", "8")),
}
