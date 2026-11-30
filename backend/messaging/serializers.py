from rest_framework import serializers

from core.validators import mask_phone

from . import compose, outbox
from .models import CustomerMessage, MessageTemplate


def _can_see_contact(context) -> bool:
    request = context.get("request")
    return bool(request and "customers.contact.view" in getattr(request, "perms", ()))


class MessageTemplateSerializer(serializers.ModelSerializer):
    placeholders = serializers.SerializerMethodField()

    class Meta:
        model = MessageTemplate
        fields = ["id", "name", "channel", "purpose", "subject", "body", "attach_bill", "key", "placeholders",
                  "created_at"]
        read_only_fields = ["id", "key", "placeholders", "created_at"]
        extra_kwargs = {"body": {"help_text": "The words, with {name}, {business}, {outlet}, {amount_due}, "
                                              "{last_bill}, {bill_link}, {points} or {date} filled in per customer"},
                        "channel": {"help_text": "whatsapp, email or both"},
                        "purpose": {"help_text": "transactional (bills, reminders) or promotional (offers: only to "
                                                 "customers who agreed)"}}

    def get_placeholders(self, t) -> list[str]:
        return sorted(compose.used_placeholders(t.body, t.subject))

    def validate(self, attrs):
        body = attrs.get("body", getattr(self.instance, "body", ""))
        subject = attrs.get("subject", getattr(self.instance, "subject", ""))
        unknown = compose.unknown_placeholders(body, subject)
        if unknown:
            raise serializers.ValidationError({"body": "Unknown placeholder " + ", ".join("{" + u + "}" for u in unknown)
                                               + ". You can use: " + ", ".join("{" + p + "}" for p in compose.PLACEHOLDERS)
                                               + "."})
        name = (attrs.get("name") or "").strip()
        if name:
            clash = MessageTemplate.objects.filter(name__iexact=name)
            if self.instance is not None:
                clash = clash.exclude(id=self.instance.id)
            if clash.exists():
                raise serializers.ValidationError({"name": f"There is already a template called '{name}'."})
            attrs["name"] = name
        if not (body or "").strip():
            raise serializers.ValidationError({"body": "Write the message."})
        return attrs


class CustomerMessageSerializer(serializers.ModelSerializer):
    title = serializers.SerializerMethodField()
    customer_name = serializers.CharField(source="customer.name", read_only=True)
    status_note = serializers.SerializerMethodField()
    sent_by_name = serializers.SerializerMethodField()

    class Meta:
        model = CustomerMessage
        fields = ["id", "title", "status", "status_note", "channel", "to", "customer", "customer_name", "template",
                  "template_name", "subject", "body", "attachments", "error", "provider", "provider_id", "ack",
                  "allowlist_override", "sent_by_name", "created_at", "sent_at", "delivered_at", "read_at",
                  "status_checked_at"]
        read_only_fields = fields

    def to_representation(self, msg):
        data = super().to_representation(msg)
        if msg.channel == "whatsapp" and not _can_see_contact(self.context):
            data["to"] = mask_phone(msg.to)
        return data

    def get_title(self, m) -> str:
        what = f" · {m.template_name}" if m.template_name else ""
        return f"{m.get_channel_display()} to {m.customer.name or 'customer'}{what}"

    def get_status_note(self, m) -> str:
        return outbox.status_note(m)

    def get_sent_by_name(self, m) -> str:
        if not m.sent_by_id:
            return ""
        user = m.sent_by.user
        return user.name or ""


class SendResultSerializer(CustomerMessageSerializer):
    """The message as it now stands, with `sent` saying plainly whether it went (held and failed are not sent)."""

    sent = serializers.SerializerMethodField()
    can_override = serializers.BooleanField(
        required=False,
        help_text="True when it was held back only because the number isn't on the WhatsApp allow-list and you are "
                  "the owner: ask 'Send it anyway?' and, on a yes, send again with allow_unlisted")

    class Meta(CustomerMessageSerializer.Meta):
        fields = ["sent", "can_override", *CustomerMessageSerializer.Meta.fields]
        read_only_fields = fields

    def get_sent(self, m) -> bool:
        return m.status in ("queued", "sent", "delivered", "read")

    def to_representation(self, msg):
        data = super().to_representation(msg)
        request = self.context.get("request")
        if outbox.held_by_allowlist(msg) and outbox.may_override(getattr(request, "membership", None)):
            data["can_override"] = True
            data["status_note"] = outbox.override_note(msg)
        return data


# ---- the preview, for the API schema (the view returns compose.compose()'s dict) -----------------------------------

class RecipientChoiceSerializer(serializers.Serializer):
    to = serializers.CharField()
    label = serializers.CharField()
    position = serializers.IntegerField()
    primary = serializers.BooleanField()
    allowed = serializers.BooleanField(help_text="False: not on the safety allow-list, so it would be held back")


class AttachmentSerializer(serializers.Serializer):
    kind = serializers.CharField()
    order = serializers.CharField()
    bill_number = serializers.CharField()
    label = serializers.CharField()
    file = serializers.CharField()
    link = serializers.CharField()


class TemplateRefSerializer(serializers.Serializer):
    id = serializers.CharField()
    name = serializers.CharField()
    channel = serializers.CharField()
    purpose = serializers.CharField()
    key = serializers.CharField()
    attach_bill = serializers.BooleanField()


class PreviewCustomerSerializer(serializers.Serializer):
    id = serializers.CharField()
    name = serializers.CharField()


class MessagePreviewSerializer(serializers.Serializer):
    customer = PreviewCustomerSerializer()
    channel = serializers.CharField()
    to = serializers.CharField(help_text="The exact number or email it goes to; empty until one is chosen")
    to_label = serializers.CharField()
    choices = RecipientChoiceSerializer(many=True)
    needs_choice = serializers.BooleanField(help_text="The customer has several numbers: ask which one")
    template = TemplateRefSerializer(allow_null=True)
    purpose = serializers.CharField()
    subject = serializers.CharField()
    text = serializers.CharField(help_text="The message exactly as it will be sent")
    attachments = AttachmentSerializer(many=True)
    warnings = serializers.ListField(child=serializers.CharField())
    blocked = serializers.CharField(help_text="Why it can't be sent, or empty")
    can_send = serializers.BooleanField()
    sends_via = serializers.CharField()
    fingerprint = serializers.CharField(help_text="Send it back with the send to make sure nothing changed")
    templates = TemplateRefSerializer(many=True)
    next = serializers.CharField(required=False)


class SendMessageSerializer(serializers.Serializer):
    channel = serializers.ChoiceField(choices=CustomerMessage.Channel.choices)
    to = serializers.CharField(max_length=254, help_text="The number from the preview's choices (or 1, 2 for the "
                                                         "first or second number), or the customer's email")
    template = serializers.CharField(max_length=80, required=False, allow_blank=True,
                                     help_text="A template's id or name (find it with read message_templates_list)")
    text = serializers.CharField(max_length=4000, required=False, allow_blank=True,
                                 help_text="Only for the person's own words; leave out to use the template")
    subject = serializers.CharField(max_length=200, required=False, allow_blank=True, help_text="Email only")
    bill = serializers.CharField(max_length=60, required=False, allow_blank=True,
                                 help_text="Attach a bill: last, a bill's id or number, or none")
    purpose = serializers.ChoiceField(choices=MessageTemplate.Purpose.choices, required=False,
                                      help_text="For your own words: promotional for an offer")
    fingerprint = serializers.CharField(max_length=20, required=False, allow_blank=True,
                                        help_text="From the preview: refuses the send if the message changed")
    allow_unlisted = serializers.BooleanField(required=False, help_text="Send even though the number isn't on the test "
                                                                        "allow-list; only the owner, after confirming")


class SendBillSerializer(serializers.Serializer):
    order = serializers.UUIDField(help_text="The paid bill (find it with read orders_list)")
    channel = serializers.ChoiceField(choices=CustomerMessage.Channel.choices)
    to = serializers.CharField(max_length=254, help_text="The number from the preview's choices (or 1, 2, or the last "
                                                         "digits such as 3210), or the customer's email")
    template = serializers.CharField(max_length=80, required=False, allow_blank=True,
                                     help_text="A template's id or name; the Thank you and bill template if left out")
    fingerprint = serializers.CharField(max_length=20, required=False, allow_blank=True,
                                        help_text="From the preview: refuses the send if the message changed")
    allow_unlisted = serializers.BooleanField(required=False, help_text="Send even though the number isn't on the test "
                                                                        "allow-list; only the owner, after confirming")
