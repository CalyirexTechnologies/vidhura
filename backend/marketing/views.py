from django.db import transaction
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from access.api import AppViewMixin
from audit.services import record
from metering.credits import InsufficientCredits

from . import services, studio
from .models import Campaign, EmailContact, EmailSuppression, Influencer, Offer, Post

MANAGE, SEND, OFFERS = "marketing.campaigns.manage", "marketing.campaigns.send", "marketing.coupons.manage"
IMAGE_QUALITIES = [("low", "Low"), ("medium", "Medium"), ("high", "High")]


def _ai_problem(exc) -> Response:
    if isinstance(exc, InsufficientCredits):
        return Response({"detail": "You're out of credits.", "code": "no_credits"}, status=402)
    return Response({"detail": "The AI can't be reached right now.", "code": "ai_unavailable"}, status=503)


class OfferSerializer(serializers.ModelSerializer):
    class Meta:
        model = Offer
        fields = ["id", "code", "name", "kind", "value", "min_bill_paise", "max_discount_paise", "valid_from",
                  "valid_until", "max_uses", "uses", "is_active", "source"]
        read_only_fields = ["id", "uses"]

    def validate_source(self, value):
        if value == Offer.Source.AI_PROPOSAL:  # only the AI's own proposals are marked as theirs
            raise serializers.ValidationError("Pick manual or influencer.")
        return value

    def validate_code(self, v):
        v = v.strip().upper().replace(" ", "")
        qs = Offer.objects.filter(code=v)
        if self.instance:
            qs = qs.exclude(id=self.instance.id)
        if qs.exists():
            raise serializers.ValidationError("That code is already used.")
        return v


class OfferViewSet(AppViewMixin, mixins.ListModelMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                   viewsets.GenericViewSet):
    perms = {"read": (MANAGE, OFFERS), "write": (OFFERS, MANAGE)}
    serializer_class = OfferSerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Offer.all_objects.none()
        return Offer.objects.all()


class CampaignSerializer(serializers.ModelSerializer):
    offer_code = serializers.CharField(source="offer.code", read_only=True, default="")
    results = serializers.SerializerMethodField()
    email_stats = serializers.SerializerMethodField(help_text="Email campaigns: counts per status and each metric, "
                                                              "labelled with whether it can be known")
    budget = serializers.SerializerMethodField(help_text="A draft: the marketing budget this month with this "
                                                         "campaign's estimated cost (estimate_paise, budget_paise, "
                                                         "spent_paise, left_after_paise, over_after, line); null once sent")

    class Meta:
        model = Campaign
        fields = ["id", "name", "channel", "subject", "message", "offer", "offer_code", "status", "audience", "audience_label",
                  "audience_params", "audience_size", "sent_count", "sent_at", "created_at", "objective", "approved_at",
                  "results", "email_stats", "budget"]
        read_only_fields = ["id", "status", "audience", "audience_params", "audience_size", "sent_count", "sent_at",
                            "created_at", "objective", "approved_at"]

    audience_label = serializers.SerializerMethodField()

    def get_audience_label(self, c) -> str:
        from .emailing import audience_label

        return audience_label(c.audience, c.audience_params) if c.audience else ""

    def get_results(self, c) -> dict:
        return studio.campaign_results(c)

    def get_budget(self, c) -> dict | None:
        if c.status != Campaign.Status.DRAFT:
            return None
        return studio.campaign_budget(c.channel, c.audience_size)

    def get_email_stats(self, c) -> dict:
        from .emailing import email_stats

        return email_stats(c) if c.channel == "email" else {}


EMAIL_ONLY = ["subscribers", "table_scan", "existing_customers", "lapsed_days", "service"]
CAMPAIGN_AUDIENCES = list(studio.AUDIENCES) + EMAIL_ONLY


class CampaignIn(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    message = serializers.CharField(max_length=1000)
    audience = serializers.ChoiceField(choices=CAMPAIGN_AUDIENCES)
    channel = serializers.ChoiceField(choices=["whatsapp", "email"], default="whatsapp")
    subject = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    offer = serializers.UUIDField(required=False, allow_null=True)
    days = serializers.IntegerField(required=False, min_value=7, max_value=730,
                                    help_text="For lapsed_days: no purchase in this many days")
    item = serializers.UUIDField(required=False, help_text="For service: the service or product they bought")
    objective = serializers.CharField(required=False, allow_blank=True, max_length=300,
                                      help_text="What the owner asked for, in their words")


class CampaignEdit(serializers.Serializer):
    name = serializers.CharField(max_length=120, required=False)
    subject = serializers.CharField(max_length=150, required=False, allow_blank=True)
    message = serializers.CharField(max_length=1000, required=False)


class CampaignSendIn(serializers.Serializer):
    fingerprint = serializers.CharField(required=False, allow_blank=True, max_length=64,
                                        help_text="Email: the preview's fingerprint, so only what was seen is sent")
    over_budget_ok = serializers.BooleanField(required=False,
                                              help_text="Send even though it takes marketing past this month's "
                                                        "budget (owner or admin only, after they said so)")


class RecipientOut(serializers.Serializer):
    id = serializers.UUIDField()
    email = serializers.CharField(allow_blank=True)
    phone = serializers.CharField(allow_blank=True)
    name = serializers.CharField(allow_blank=True)
    status = serializers.CharField()
    error = serializers.CharField(allow_blank=True)
    sent_at = serializers.DateTimeField(allow_null=True)
    clicked_at = serializers.DateTimeField(allow_null=True)
    unsubscribed_at = serializers.DateTimeField(allow_null=True)


class CampaignViewSet(AppViewMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """WhatsApp and email campaigns to customers who said yes, with what each one brought back."""

    perms = {"read": MANAGE, "create": MANAGE, "partial_update": MANAGE, "send": SEND, "cancel": MANAGE,
             "preview": MANAGE, "recipients": MANAGE}
    serializer_class = CampaignSerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Campaign.all_objects.none()
        return Campaign.objects.select_related("offer")

    @extend_schema(request=CampaignIn, responses=CampaignSerializer)
    def create(self, request):
        ser = CampaignIn(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        offer = Offer.objects.filter(id=d["offer"]).first() if d.get("offer") else None
        if d["channel"] == "email":
            from .emailing import create_email_campaign

            params = {"days": d["days"]} if d["audience"] == "lapsed_days" and d.get("days") else {}
            if d["audience"] == "service" and d.get("item"):
                params = {"item": str(d["item"])}
            with transaction.atomic():
                campaign = create_email_campaign(name=d["name"], subject=d["subject"], message=d["message"],
                                                 audience_key=d["audience"], offer=offer, by=request.membership,
                                                 params=params, objective=d.get("objective", ""))
            record("marketing.campaign_created", entity=campaign,
                   summary=f"{campaign.name}: {campaign.audience_size} people by email")
            return Response(CampaignSerializer(campaign).data, status=201)
        if d["audience"] not in studio.AUDIENCES:
            raise ValidationError({"audience": "Pick an audience from the list."})
        people = studio.audience(d["audience"])
        if not people:
            raise ValidationError({"audience": "Nobody in this group has said yes to offers yet."})
        with transaction.atomic():
            campaign = services.create_campaign(name=d["name"], message=d["message"], customers=people, offer=offer,
                                                by=request.membership)
        campaign.audience = d["audience"]
        campaign.save(update_fields=["audience", "updated_at"])
        record("marketing.campaign_created", entity=campaign, summary=f"{campaign.name}: {campaign.audience_size} people")
        return Response(CampaignSerializer(campaign).data, status=201)

    @extend_schema(request=CampaignEdit, responses=CampaignSerializer)
    def partial_update(self, request, pk=None):
        """Edit a draft campaign's name, subject or message. An approved one can't change."""
        campaign = self.get_object()
        if campaign.status != Campaign.Status.DRAFT:
            raise ValidationError({"detail": "Only a draft can be edited; this one is already approved or cancelled."})
        ser = CampaignEdit(data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        for k, v in ser.validated_data.items():
            setattr(campaign, k, v)
        if campaign.channel == "email" and not campaign.subject.strip():
            raise ValidationError({"subject": "Give the email a subject."})
        campaign.save()
        record("marketing.campaign_edited", entity=campaign, summary=f"{campaign.name}: edited before sending")
        return Response(CampaignSerializer(campaign).data)

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["get"])
    def preview(self, request, pk=None):
        """The email exactly as a customer gets it (a sample name in place of {name}), who it goes to after the consent
        check, the daily limit, and the fingerprint to approve with. Nothing is sent."""
        from messaging.email import from_address, ready

        from . import emailing

        campaign = self.get_object()
        if campaign.channel != "email":
            raise ValidationError({"detail": "Previews are for email campaigns."})
        first = campaign.recipients.select_related("contact", "customer").order_by("created_at").first()
        mail = emailing.render(campaign, None, request.tenant.name)
        s = emailing.email_settings()
        left = emailing.budget()
        queued = campaign.recipients.filter(status__in=["queued", "sending"]).count()
        return Response({
            "subject": mail["subject"], "text": mail["text"], "html": mail["html"],
            "to_count": campaign.audience_size, "queued": queued,
            "first_recipient": first.email if first else "",
            "from_name": request.tenant.name, "from_domain": (from_address().rsplit("@", 1)[-1] if ready() else ""),
            "email_ready": ready(), "daily_cap": s.daily_cap, "left_today": left,
            "days_to_send": (-(-queued // max(left, 1)) if left else None) if ready() else 0,
            "postal_address": emailing.postal_address(), "status": campaign.status,
            "fingerprint": emailing.fingerprint(campaign),
            "checks": ["Only people who said yes to offers; unsubscribed and suppressed addresses are left out and "
                       "checked again just before each email.",
                       "Every email has an unsubscribe link and a List-Unsubscribe header.",
                       "The footer carries the business name and postal address."]})

    @extend_schema(responses=RecipientOut(many=True))
    @action(detail=True, methods=["get"])
    def recipients(self, request, pk=None):
        """Each person the campaign went to, with what happened: accepted, held, failed (and why), skipped, clicked,
        unsubscribed."""
        campaign = self.get_object()
        rows = campaign.recipients.select_related("contact", "customer").order_by("created_at")[:500]
        return Response([{"id": r.id, "email": r.email, "phone": r.phone,
                          "name": (r.contact.name if r.contact_id else "") or (r.customer.name if r.customer_id else ""),
                          "status": r.status, "error": r.error, "sent_at": r.sent_at, "clicked_at": r.clicked_at,
                          "unsubscribed_at": r.unsubscribed_at} for r in rows])

    @extend_schema(request=CampaignSendIn, responses=CampaignSerializer)
    @action(detail=True, methods=["post"])
    def send(self, request, pk=None):
        """Send (WhatsApp) or approve and send (email) a draft campaign. An email campaign is approved exactly as
        previewed (pass the preview's fingerprint), then emailed a few at a time within the daily limit."""
        from messaging.outbox import may_override

        campaign = self.get_object()
        if campaign.status != Campaign.Status.DRAFT:
            raise ValidationError({"detail": "This campaign is already sent or cancelled."})
        ser = CampaignSendIn(data=request.data)
        ser.is_valid(raise_exception=True)
        # The marketing budget: a campaign that would take this month past it waits for the owner's say-so.
        budget = studio.campaign_budget(campaign.channel, campaign.audience_size)
        if budget["over_after"]:
            owner = may_override(request.membership)
            if not (owner and ser.validated_data.get("over_budget_ok")):
                return Response({"detail": f"{budget['line']} " + (
                    "Send it anyway? Say so and it goes." if owner else "Only the owner can send past the budget."),
                    "code": "over_budget", "budget": budget, "can_override": owner}, status=409)
            record("marketing.over_budget_send", entity=campaign,
                   summary=f"{campaign.name}: sent past the marketing budget (owner confirmed). {budget['line']}"[:200])
        if campaign.channel == "email":
            from .emailing import approve_and_send

            approve_and_send(campaign, request.membership, ser.validated_data.get("fingerprint", ""))
            return Response(CampaignSerializer(campaign).data)
        services.send_campaign(campaign)
        studio.campaign_expense(campaign, request.membership)
        return Response(CampaignSerializer(campaign).data)

    @extend_schema(request=None, responses=CampaignSerializer)
    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        """Cancel a draft, or stop an email campaign that is still sending (whoever hasn't had it yet won't; the
        offer code stays valid for those who did)."""
        campaign = self.get_object()
        if campaign.status == Campaign.Status.SENDING:
            from .emailing import finish_if_done
            from .models import CampaignRecipient

            campaign.recipients.filter(status=CampaignRecipient.Status.QUEUED).update(
                status=CampaignRecipient.Status.CANCELLED, error="Stopped by the owner before their turn.")
            finish_if_done(campaign)
            record("marketing.campaign_stopped", entity=campaign, summary=f"{campaign.name}: stopped while sending")
            return Response(CampaignSerializer(campaign).data)
        return Response(CampaignSerializer(services.cancel_campaign(campaign)).data)


class AudiencesView(AppViewMixin, APIView):
    """Who a campaign can go to (everyone who said yes to offers, regulars, new, slipping away, lapsed) and how many in each."""

    perms = {"read": MANAGE}

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request):
        return Response({"audiences": studio.audiences(), "message_price_paise": studio.message_price_paise()})


class WriteIn(serializers.Serializer):
    goal = serializers.CharField(max_length=300, allow_blank=True, default="")
    channel = serializers.ChoiceField(choices=["whatsapp", "instagram", "sms", "email"])
    audience = serializers.CharField(required=False, allow_blank=True, default="")
    offer = serializers.UUIDField(required=False, allow_null=True)
    language = serializers.CharField(default="en")


class WriteView(AppViewMixin, APIView):
    """Three AI-written drafts for a campaign or a post. Nothing is saved or sent."""

    perms = {"write": MANAGE}

    @extend_schema(request=WriteIn, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        from ai.llm import AIUnavailable

        ser = WriteIn(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        offer = Offer.objects.filter(id=d["offer"]).first() if d.get("offer") else None
        try:
            drafts = studio.write(goal=d["goal"], channel=d["channel"], audience_key=d["audience"], offer=offer,
                                  language=d["language"], tenant=request.tenant)
        except (AIUnavailable, InsufficientCredits) as exc:
            return _ai_problem(exc)
        return Response({"drafts": drafts})


class ImageIn(serializers.Serializer):
    prompt = serializers.CharField(max_length=2000)
    quality = serializers.ChoiceField(choices=IMAGE_QUALITIES, default="medium")
    size = serializers.ChoiceField(choices=["1024x1024", "1024x1536", "1536x1024"], default="1024x1024")


class ImageView(AppViewMixin, APIView):
    """An AI image for a post (OpenAI). Square for the feed, tall for stories."""

    perms = {"write": MANAGE}

    @extend_schema(request=ImageIn, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        ser = ImageIn(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        try:
            url = studio.make_image(d["prompt"], quality=d["quality"], size=d["size"])
        except InsufficientCredits as exc:
            return _ai_problem(exc)
        except studio.ImagesUnavailable:
            return Response({"detail": "Images can't be made right now. Try again in a minute.",
                             "code": "images_unavailable"}, status=503)
        return Response({"url": url}, status=201)


class PostSerializer(serializers.ModelSerializer):
    class Meta:
        model = Post
        fields = ["id", "platform", "caption", "hashtags", "image_url", "image_prompt", "status", "posted_at", "offer",
                  "created_at"]
        read_only_fields = ["id", "posted_at", "created_at"]

    def validate_image_url(self, v):
        if v and not v.startswith("/media/marketing/"):
            raise serializers.ValidationError("Use an image made in the studio.")
        return v


class PostViewSet(AppViewMixin, mixins.ListModelMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                  viewsets.GenericViewSet):
    """Social media posts: drafts and posted ones, with their platform, caption, hashtags and image."""

    perms = {"read": MANAGE, "write": MANAGE}
    serializer_class = PostSerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Post.all_objects.none()
        return Post.objects.all()

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.membership)

    def perform_update(self, serializer):
        post = serializer.save()
        if post.status == Post.Status.POSTED and not post.posted_at:
            post.posted_at = timezone.now()
            post.save(update_fields=["posted_at", "updated_at"])


class InfluencerSerializer(serializers.ModelSerializer):
    offer_code = serializers.CharField(source="offer.code", read_only=True, default="")
    results = serializers.SerializerMethodField()

    class Meta:
        model = Influencer
        fields = ["id", "name", "handle", "platform", "followers", "fee_paise", "offer", "offer_code", "status",
                  "posted_on", "post_url", "note", "views", "reach", "likes", "comments", "shares", "saves",
                  "metrics_source", "metrics_at", "results", "created_at"]
        read_only_fields = ["id", "created_at", "metrics_source", "metrics_at"]

    def get_results(self, i) -> dict:
        return studio.influencer_results(i)


class InsightsIn(serializers.Serializer):
    image = serializers.FileField()


class InfluencerViewSet(AppViewMixin, mixins.ListModelMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                        viewsets.GenericViewSet):
    """Collaborations with local creators; each gets its own code so their visits and sales can be counted."""

    perms = {"read": MANAGE, "write": MANAGE, "read_insights": MANAGE, "fetch_stats": MANAGE}
    serializer_class = InfluencerSerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Influencer.all_objects.none()
        return Influencer.objects.select_related("offer")

    def perform_create(self, serializer):
        collab = serializer.save()
        if collab.status in (Influencer.Status.POSTED, Influencer.Status.DONE):
            studio.influencer_expense(collab, self.request.membership)

    def perform_update(self, serializer):
        metric_fields = {"views", "reach", "likes", "comments", "shares", "saves"}
        collab = serializer.save()
        if metric_fields & set(serializer.validated_data):
            collab.metrics_source, collab.metrics_at = "typed", timezone.now()
            collab.save(update_fields=["metrics_source", "metrics_at", "updated_at"])
        if collab.status in (Influencer.Status.POSTED, Influencer.Status.DONE):
            studio.influencer_expense(collab, self.request.membership)

    def _apply(self, collab, numbers: dict, source: str):
        for k, v in numbers.items():
            if v is not None and hasattr(collab, k):
                setattr(collab, k, v)
        collab.metrics_source, collab.metrics_at = source, timezone.now()
        collab.save()
        return Response(InfluencerSerializer(collab).data)

    @extend_schema(request={"multipart/form-data": InsightsIn}, responses=InfluencerSerializer)
    @action(detail=True, methods=["post"], url_path="read-insights", parser_classes=[MultiPartParser])
    def read_insights(self, request, pk=None):
        """Upload a screenshot of the post's insights; the AI reads views, reach, likes, shares and saves."""
        from ai.llm import AIUnavailable

        f = request.data.get("image")
        if f is None or f.size > 6_000_000 or f.content_type not in ("image/jpeg", "image/png", "image/webp"):
            raise ValidationError({"image": "Use a screenshot (JPEG, PNG or WEBP) under 6 MB."})
        try:
            numbers = studio.read_insights(f.read(), f.content_type)
        except (AIUnavailable, InsufficientCredits) as exc:
            return _ai_problem(exc)
        return self._apply(self.get_object(), numbers, "screenshot")

    @extend_schema(request=None, responses=InfluencerSerializer)
    @action(detail=True, methods=["post"], url_path="fetch-stats")
    def fetch_stats(self, request, pk=None):
        """For a YouTube video or Short: fetch its public views, likes and comments."""
        collab = self.get_object()
        try:
            numbers = studio.youtube_stats(collab.post_url)
        except studio.ImagesUnavailable:
            return Response({"detail": "Google isn't set up.", "code": "google_unavailable"}, status=503)
        return self._apply(collab, numbers, "youtube")


class OverviewView(AppViewMixin, APIView):
    """Marketing at a glance: reach, what campaigns and creators brought in, against what they cost."""

    perms = {"read": MANAGE}

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request):
        campaigns = [{"name": c.name, "sent_at": c.sent_at, **studio.campaign_results(c), "sent": c.sent_count}
                     for c in Campaign.objects.filter(status=Campaign.Status.SENT).order_by("-sent_at")[:10]]
        creators = [{"name": i.name, "handle": i.handle, "fee_paise": i.fee_paise, **studio.influencer_results(i)}
                    for i in Influencer.objects.select_related("offer")[:10]]
        spend = sum(c["total_cost_paise"] for c in campaigns) + sum(i["fee_paise"] for i in creators)
        revenue = sum(c["revenue_paise"] for c in campaigns) + sum(i["revenue_paise"] for i in creators)
        return Response({"campaigns": campaigns, "influencers": creators, "spend_paise": spend,
                         "revenue_paise": revenue, "return_x": round(revenue / spend, 1) if spend else None,
                         "posts": Post.objects.count(),
                         "audiences": studio.audiences()})


class ContactOut(serializers.ModelSerializer):
    location_name = serializers.CharField(source="location.name", read_only=True, default="")

    class Meta:
        model = EmailContact
        fields = ["id", "email", "name", "phone", "source", "location_name", "resource_name", "opted_in",
                  "unsubscribed_at", "last_emailed_at", "created_at"]


class ContactIn(serializers.Serializer):
    email = serializers.EmailField()
    name = serializers.CharField(required=False, allow_blank=True, default="")
    opted_in = serializers.BooleanField(default=True, help_text="They said yes to offers by email")


class ContactsView(AppViewMixin, APIView):
    """People who gave their email (counter, menu code, added by hand), and the email audiences."""

    perms = {"read": MANAGE, "write": MANAGE}

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request):
        from messaging.email import ready

        from .emailing import email_audiences

        qs = EmailContact.objects.select_related("location")
        live = qs.filter(opted_in=True, unsubscribed_at__isnull=True)
        return Response({"email_ready": ready(), "total": qs.count(), "subscribed": live.count(),
                         "from_table_scan": live.filter(source="table_scan").count(),
                         "audiences": email_audiences(), "contacts": ContactOut(qs[:200], many=True).data})

    @extend_schema(request=ContactIn, responses=ContactOut)
    def post(self, request):
        from .emailing import upsert_contact

        ser = ContactIn(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        c = upsert_contact(d["email"], name=d["name"], opted_in=d["opted_in"])
        return Response(ContactOut(c).data, status=201)


class MenuLinkOut(serializers.Serializer):
    id = serializers.CharField(help_text="The outlet's or table's id")
    kind = serializers.ChoiceField(choices=["outlet", "table"])
    name = serializers.CharField()
    floor = serializers.CharField(allow_blank=True)
    url = serializers.CharField()


class MenuLinksView(AppViewMixin, APIView):
    """The menu link for each outlet and each table, to print as QR codes. Guests scan, give their email, see the menu."""

    perms = {"read": (MANAGE, "resources.setup.manage")}

    @extend_schema(parameters=[OpenApiParameter("location", str)], responses=MenuLinkOut(many=True))
    def get(self, request):
        from access.api import query_location, scope_to_locations
        from resources.models import Resource
        from tenancy.models import Location

        from .emailing import menu_url

        locs = scope_to_locations(request, Location.objects.filter(is_active=True), field="id").order_by("created_at")
        if loc := query_location(request):
            locs = locs.filter(id=loc)
        out = []
        for loc in locs:
            out.append({"id": str(loc.id), "kind": "outlet", "name": loc.name, "floor": "", "url": menu_url(loc)})
            for r in Resource.objects.filter(location=loc, is_active=True).select_related("floor"):
                out.append({"id": str(r.id), "kind": "table", "name": r.name, "floor": r.floor.name if r.floor_id else "",
                            "url": menu_url(loc, r)})
        return Response(out)


class PublicMenuThrottle(AnonRateThrottle):
    rate = "60/min"


class JoinIn(serializers.Serializer):
    email = serializers.EmailField()
    name = serializers.CharField(required=False, allow_blank=True, default="", max_length=120)
    phone = serializers.CharField(required=False, allow_blank=True, default="", max_length=16)
    opted_in = serializers.BooleanField(default=True)


class PublicMenuView(APIView):
    """The menu a guest opens by scanning the code on their table (no login)."""

    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes = [PublicMenuThrottle]

    @extend_schema(responses=OpenApiTypes.OBJECT, auth=[])
    def get(self, request, token: str):
        from core.context import tenant_context

        from .emailing import public_menu, read_menu_token

        data = read_menu_token(token)
        with tenant_context(data["t"]):
            return Response(public_menu(data))

    @extend_schema(request=JoinIn, responses=OpenApiTypes.OBJECT, auth=[])
    def post(self, request, token: str):
        """The guest gives their email (and says yes or no to offers) to open the menu."""
        from core.context import tenant_context

        from .emailing import join_from_menu, read_menu_token

        data = read_menu_token(token)
        ser = JoinIn(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        with tenant_context(data["t"]):
            c = join_from_menu(data, d["email"], d["name"], d["phone"], d["opted_in"])
            return Response({"ok": True, "email": c.email, "opted_in": c.opted_in}, status=201)


class PublicUnsubscribeView(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes = [PublicMenuThrottle]

    @extend_schema(responses=OpenApiTypes.OBJECT, auth=[])
    def get(self, request, token: str):
        from core.context import tenant_context
        from tenancy.models import Tenant

        from .emailing import read_unsub_token

        data = read_unsub_token(token)
        with tenant_context(data["t"]):
            c = EmailContact.objects.filter(id=data["c"]).first()
            if c is None:
                raise ValidationError({"detail": "This link isn't right."})
            return Response({"business": Tenant.objects.get(id=data["t"]).name, "email": c.email,
                             "unsubscribed": c.unsubscribed_at is not None})

    @extend_schema(request=None, responses=OpenApiTypes.OBJECT, auth=[])
    def post(self, request, token: str):
        from core.context import tenant_context

        from .emailing import read_unsub_token, unsubscribe

        data = read_unsub_token(token)
        with tenant_context(data["t"]):
            c = EmailContact.objects.filter(id=data["c"]).first()
            if c is None:
                raise ValidationError({"detail": "This link isn't right."})
            unsubscribe(c, recipient_id=data.get("r"))
            return Response({"unsubscribed": True, "email": c.email})


class PublicClickView(APIView):
    """A tap on an offer email's button: counted once per person, then the guest goes on to the business's page."""

    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes = [PublicMenuThrottle]

    @extend_schema(request=None, responses=OpenApiTypes.OBJECT, auth=[])
    def post(self, request, token: str):
        from core.context import tenant_context

        from .emailing import click_target, read_click_token
        from .models import CampaignRecipient

        data = read_click_token(token)
        with tenant_context(data["t"]):
            CampaignRecipient.objects.filter(id=data["r"], clicked_at__isnull=True).update(clicked_at=timezone.now())
            return Response({"url": click_target()})


# ---- email campaigns: the AI draft, the dashboard, the limits and the suppression list -------------------------------

class EmailDraftIn(serializers.Serializer):
    objective = serializers.CharField(max_length=300, help_text="What the email is for, in the owner's words, e.g. "
                                                                "'a Diwali offer for my existing customers'")
    audience = serializers.ChoiceField(choices=CAMPAIGN_AUDIENCES, required=False,
                                       help_text="Who gets it; empty: guessed from the objective")
    days = serializers.IntegerField(required=False, min_value=7, max_value=730,
                                    help_text="For lapsed_days: no purchase in this many days")
    item = serializers.UUIDField(required=False, help_text="A service or product to focus on")
    offer = serializers.UUIDField(required=False, allow_null=True, help_text="An offer code to include")
    language = serializers.CharField(required=False, max_length=5)


class EmailDraftView(AppViewMixin, APIView):
    """Draft an email campaign from one sentence: who it should go to (with who is left out for no email, no consent
    or unsubscribed) and an AI-written subject and body using the business's real services and prices. Nothing is
    saved or sent: create the campaign with the draft, preview it, then approve and send."""

    perms = {"write": MANAGE}

    @extend_schema(request=EmailDraftIn, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        from ai.llm import AIUnavailable

        from .email_ai import draft

        ser = EmailDraftIn(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        offer = Offer.objects.filter(id=d["offer"]).first() if d.get("offer") else None
        params = None
        if d.get("audience") == "lapsed_days":
            params = {"days": d.get("days") or 90}
        elif d.get("audience") == "service" and d.get("item"):
            params = {"item": str(d["item"])}
        try:
            out = draft(objective=d["objective"], audience_key=d.get("audience", ""), params=params, offer=offer,
                        item_id=str(d["item"]) if d.get("item") else "", language=d.get("language") or "en",
                        tenant=request.tenant)
        except (AIUnavailable, InsufficientCredits) as exc:
            return _ai_problem(exc)
        return Response(out)


class EmailDashboardView(AppViewMixin, APIView):
    """Email campaigns at a glance: what can be counted (attempted, accepted by the mail server, failed, clicks,
    unsubscribes, customers who came back and their sales) and what can't yet (delivered, bounced, opens), the
    sending account's state and the daily limit."""

    perms = {"read": MANAGE}

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request):
        from messaging.email import ready

        from . import emailing

        rows = []
        for c in Campaign.objects.filter(channel="email").exclude(status=Campaign.Status.DRAFT).select_related(
                "offer").order_by("-created_at")[:20]:
            st = emailing.email_stats(c)
            res = studio.campaign_results(c)
            rows.append({"id": c.id, "name": c.name, "status": c.status, "sent_at": c.sent_at,
                         "audience_label": emailing.audience_label(c.audience, c.audience_params),
                         "recipients": c.audience_size, **{k: st[k] for k in ("queued", "attempted", "accepted", "held",
                                                                                "failed", "skipped", "clicks",
                                                                                "unsubscribes")},
                         "came_back": res["came_back"], "revenue_paise": res["revenue_paise"],
                         "still_counting": res["still_counting"]})
        totals = {k: sum(r[k] for r in rows) for k in ("attempted", "accepted", "held", "failed", "clicks",
                                                       "unsubscribes", "came_back", "revenue_paise", "queued")}
        s = emailing.email_settings()
        return Response({
            "email_ready": ready(), "daily_cap": s.daily_cap, "sent_last_24h": emailing.sent_last_24h(),
            "left_today": emailing.budget(), "suppressed": EmailSuppression.objects.count(),
            "campaigns": rows, "totals": totals,
            "metrics": [
                {"key": "attempted", "label": "Attempted", "tracked": True},
                {"key": "accepted", "label": "Accepted by the mail server (SMTP)", "tracked": True},
                {"key": "failed", "label": "Failed", "tracked": True},
                {"key": "delivered", "label": "Delivered", "tracked": False, "note": emailing.NEEDS_PROVIDER},
                {"key": "bounced", "label": "Bounced", "tracked": False, "note": emailing.NEEDS_PROVIDER},
                {"key": "opens", "label": "Opens", "tracked": False, "note": emailing.NOT_TRACKED_OPENS},
                {"key": "clicks", "label": "Clicks", "tracked": True, "note": "Taps on the email's button."},
                {"key": "unsubscribes", "label": "Unsubscribes", "tracked": True},
                {"key": "came_back", "label": "Came back (conversions)", "tracked": True,
                 "note": "Recipients linked to a customer who paid a bill within 14 days of the email."},
                {"key": "revenue_paise", "label": "Their sales", "tracked": True,
                 "note": "Those customers' bills in that window: attribution by customer, not proof the email "
                         "caused them."}]})


class EmailSettingsIO(serializers.Serializer):
    daily_cap = serializers.IntegerField(min_value=1, max_value=2000, required=False,
                                         help_text="Offer emails per 24 hours (Gmail ~500, Workspace ~2,000 for all mail)")
    gap_seconds = serializers.IntegerField(min_value=0, max_value=60, required=False)
    postal_address = serializers.CharField(max_length=300, required=False, allow_blank=True)
    reply_to = serializers.EmailField(required=False, allow_blank=True)


class EmailSettingsView(AppViewMixin, APIView):
    """How offer emails go out: the daily limit, the pause between emails, the postal address in every footer, and
    where replies go."""

    perms = {"read": MANAGE, "write": MANAGE}

    def _out(self):
        from .emailing import email_settings, postal_address

        s = email_settings()
        return {"daily_cap": s.daily_cap, "gap_seconds": s.gap_seconds, "postal_address": s.postal_address,
                "postal_address_used": postal_address(), "reply_to": s.reply_to}

    @extend_schema(responses=EmailSettingsIO)
    def get(self, request):
        return Response(self._out())

    @extend_schema(request=EmailSettingsIO, responses=EmailSettingsIO)
    def put(self, request):
        from .emailing import email_settings

        ser = EmailSettingsIO(data=request.data)
        ser.is_valid(raise_exception=True)
        s = email_settings()
        for k, v in ser.validated_data.items():
            setattr(s, k, v)
        s.save()
        return Response(self._out())


class SuppressionIn(serializers.Serializer):
    email = serializers.EmailField()
    reason = serializers.ChoiceField(choices=["bounced", "complaint", "manual"], default="manual")
    note = serializers.CharField(max_length=200, required=False, allow_blank=True)


class SuppressionsView(AppViewMixin, APIView):
    """Addresses that never get offer emails: unsubscribed, bounced, complained, or added by hand."""

    perms = {"read": MANAGE, "write": MANAGE}

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request):
        return Response([{"email": s.email, "reason": s.reason, "note": s.note, "created_at": s.created_at}
                         for s in EmailSuppression.objects.all()[:500]])

    @extend_schema(request=SuppressionIn, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        from .emailing import suppress

        ser = SuppressionIn(data=request.data)
        ser.is_valid(raise_exception=True)
        s = suppress(ser.validated_data["email"], ser.validated_data["reason"], ser.validated_data.get("note", ""))
        record("marketing.email_suppressed", entity=s, summary=f"{s.email}: no more offer emails ({s.reason})")
        return Response({"email": s.email, "reason": s.reason}, status=201)
