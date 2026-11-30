"""Licences, registrations and certificates an Indian small business keeps renewing, in plain words.

Used to prefill a new licence: its name, who issues it, how long it usually lasts and how early to start renewing.
`for_` lists the business types it usually applies to (empty = every business); the rest can still pick it.
`months` is a typical validity; None means it never expires (keep the details, no reminders).
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class LicenceKind:
    key: str
    label: str
    issuer: str
    months: int | None
    remind_days: int
    hint: str
    for_: tuple[str, ...] = ()


FOOD = ("cafe", "bakery", "retail")

KINDS: dict[str, LicenceKind] = {k.key: k for k in [
    LicenceKind("fssai", "FSSAI food licence", "FSSAI", 12, 60,
                "Renew on the FoSCoS website well before it expires. You can pick 1 to 5 years; once it lapses "
                "you may have to apply afresh.", FOOD),
    LicenceKind("trade", "Trade licence", "BBMP / municipality", 12, 30,
                "From BBMP or your town's municipality. Renew every year, before it lapses, to avoid a penalty."),
    LicenceKind("shop_establishment", "Shop & establishment registration", "Labour Department", 60, 45,
                "From the state Labour Department. Some states give it for life, others for 1 to 5 years: check "
                "your certificate."),
    LicenceKind("fire_noc", "Fire NOC", "Fire & Emergency Services", 12, 60,
                "From the state Fire & Emergency Services, for bigger premises. Book the inspection early; it can "
                "take weeks."),
    LicenceKind("fire_extinguisher", "Fire extinguisher refill / service", "Fire safety vendor", 12, 15,
                "Get every extinguisher refilled or serviced and the tag dated. Usually once a year."),
    LicenceKind("pest_control", "Pest control certificate", "Pest control company", 3, 10,
                "Keep the latest service certificate for food inspections. Most kitchens book a service every "
                "1 to 3 months.", FOOD),
    LicenceKind("signage", "Signboard / advertisement licence", "BBMP / municipality", 12, 30,
                "For the shop's name board and outdoor ads, from the municipality. Usually renewed yearly."),
    LicenceKind("music", "Music licence (PPL / IPRS)", "PPL / IPRS", 12, 30,
                "Needed to play recorded music to customers. PPL covers recordings, IPRS covers songs. Usually "
                "yearly.", ("cafe", "gym")),
    LicenceKind("legal_metrology", "Weighing scale stamping (Legal Metrology)", "Legal Metrology Department", 12, 30,
                "Every scale used to sell by weight must be checked and stamped by Legal Metrology, usually once a "
                "year.", ("retail", "bakery")),
    LicenceKind("equipment_amc", "Equipment AMC", "Equipment vendor", 12, 30,
                "The yearly maintenance contract for treadmills and machines. Renew before it lapses so breakdowns "
                "stay covered.", ("gym",)),
    LicenceKind("insurance", "Business insurance", "Insurance company", 12, 30,
                "Shop, fire and stock cover. Compare quotes a month before it ends so there's no gap in cover."),
    LicenceKind("rent_agreement", "Rent agreement", "Landlord", 11, 60,
                "Many shop agreements run 11 months. Talk to the landlord early about the new rent and terms."),
    LicenceKind("medical_fitness", "Staff medical fitness certificates", "Doctor / clinic", 12, 30,
                "FSSAI asks for a yearly medical fitness certificate for everyone who handles food.",
                ("cafe", "bakery")),
    LicenceKind("gst", "GST registration", "GST department", None, 0,
                "GST registration does not expire. Keep the details here; no reminders."),
    LicenceKind("custom", "Something else", "", 12, 30, "Any other licence, permit or certificate you renew."),
]}

CUSTOM = "custom"


def get(key: str) -> LicenceKind:
    return KINDS.get(key) or KINDS[CUSTOM]


def expires(key: str) -> bool:
    return get(key).months is not None


def for_business(template: str) -> list[tuple[LicenceKind, bool]]:
    """Every kind, with whether it usually applies to this type of business (those first)."""
    rows = [(k, not k.for_ or template in k.for_) for k in KINDS.values()]
    return sorted(rows, key=lambda r: (r[0].key == CUSTOM, not r[1]))
