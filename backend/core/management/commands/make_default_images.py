"""Make the default pictures shown on items that have no photo of their own, with OpenAI images (one-off, platform
cost): three per kind of business, written as small WebP files to web/static/defaults/<template>-<n>.webp (dev only).

Files already there are skipped, so a re-run costs nothing. Name some (e.g. `salon-2`) to make just those again.
The web app picks one of the three from the item's category (web/src/lib/ui/defaultImage.ts).
Shrinking needs Pillow; it is checked before anything is paid for.
"""

import base64
import io
import json
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from metering.services import record_cost

SIDE = 480  # px, square
MAX_BYTES = 60 * 1024

STYLE = ("Square photograph for the item tile of a small Indian business's menu or catalogue. Warm, soft natural "
         "window light; a close, simple composition with one clear subject and a little space around it; shallow depth "
         "of field; a warm off-white background with soft orange accents; realistic, clean and inviting. Strictly no "
         "text, no letters or numbers, no labels, no logos, no brand names, no printed packaging. No faces in view "
         "(hands are fine). Subject: ")

# Three per template, covering its main starter categories (catalog/starter.py), in the order defaultImage.ts maps.
SUBJECTS = {
    "cafe": [
        "South Indian filter coffee in a steel tumbler and davara beside a small glass of masala chai on a light "
        "wooden counter, gentle steam rising",
        "a crisp golden masala dosa with two idlis, a medu vada, coconut chutney and a small bowl of sambar on a "
        "banana leaf on a steel plate",
        "a chocolate brownie on a small ceramic plate beside a bowl of two glossy gulab jamuns",
    ],
    "salon": [
        "hair service: a stylist's hands blow-drying and brushing long, glossy dark hair, seen from behind the "
        "client's head, the salon softly blurred",
        "skin care: a ceramic bowl of creamy face pack with a soft brush, rolled white towels, a few rose petals and "
        "a slice of cucumber on a calm spa counter",
        "nails: a woman's relaxed hands resting on a folded towel, freshly painted in soft coral, two small plain "
        "glass polish bottles beside them",
    ],
    "retail": [
        "grains and staples: open jute sacks and steel bowls of rice, toor dal, wheat and red chillies with a steel "
        "scoop at a kirana store",
        "packaged goods: neat rows of plain unprinted packets, glass jars of biscuits and namkeen and a few boxes on "
        "a small kirana shop's wooden shelf",
        "fresh daily needs: a steel can of milk, a clay pot of curd, a loaf of white bread, a tray of brown eggs and "
        "fresh tomatoes and greens in a cane basket",
    ],
    "bakery": [
        "cakes: a black forest cake with cherries and chocolate curls, one slice cut out, beside two small pastries "
        "on a cake stand",
        "breads: a freshly baked milk bread loaf, soft golden pav buns and flaky puffs on a wooden tray",
        "Indian sweets: kaju katli diamonds, Mysore pak and motichoor laddus arranged on a steel plate with a few "
        "marigold petals",
    ],
    "boutique": [
        "clothes on a rack: colourful cotton kurtas and shirts on wooden hangers along a simple rail in a small, "
        "bright boutique",
        "sarees and ethnic wear: neatly folded silk and cotton sarees stacked on a shelf, one draped open to show a "
        "woven zari border",
        "tailoring: a tailor's hands guiding fabric under a sewing machine needle, with a measuring tape, scissors "
        "and chalk nearby",
    ],
    "gym": [
        "weights and training: a hand gripping a dumbbell above a rack of dumbbells and a kettlebell on a rubber gym "
        "floor",
        "classes and yoga: rolled yoga mats and one mat laid out on a wooden studio floor with a steel water bottle, "
        "in morning light",
        "supplements: a plain unlabelled protein tub, a plain shaker bottle and a glass of protein shake with a "
        "banana on a counter",
    ],
    "custom": [
        "a neutral small shop counter: a clean wooden counter with a small brass bell, a potted plant and a plain "
        "paper bag, the shop softly blurred behind",
        "a service desk: a tidy front desk with a closed notebook, a pen, a small plant and a cup of tea",
        "a product shelf: neat wooden shelves with plain unprinted boxes, glass jars and cane baskets",
    ],
}


def shrink(raw: bytes) -> bytes:
    """A centred SIDE x SIDE WebP at about quality 80, lowered a little if it would be over MAX_BYTES."""
    from PIL import Image, ImageOps

    img = ImageOps.fit(Image.open(io.BytesIO(raw)).convert("RGB"), (SIDE, SIDE), Image.Resampling.LANCZOS)
    for quality in (80, 75, 70, 65):
        buf = io.BytesIO()
        img.save(buf, "WEBP", quality=quality, method=6)
        if buf.tell() <= MAX_BYTES:
            break
    return buf.getvalue()


class Command(BaseCommand):
    help = "Make the default item pictures with OpenAI images into web/static/defaults (dev only)."

    def add_arguments(self, parser):
        parser.add_argument("names", nargs="*", help="Make just these again, e.g. salon-2 (default: the missing ones)")

    def handle(self, *args, names, **opts):
        try:
            import PIL  # noqa: F401
        except ImportError:
            raise CommandError("Pillow is needed to shrink the pictures; run this with a Python that has it.") from None
        key = settings.OPENAI["API_KEY"]
        if not key:
            raise CommandError("OPENAI_API_KEY isn't set.")
        out = Path(settings.BASE_DIR).parent / "web" / "static" / "defaults"
        out.mkdir(parents=True, exist_ok=True)
        jobs = {f"{tpl}-{n}": subject for tpl, subjects in SUBJECTS.items() for n, subject in enumerate(subjects, 1)}
        unknown = set(names) - set(jobs)
        if unknown:
            raise CommandError(f"Unknown: {', '.join(sorted(unknown))}. Names look like cafe-1 … custom-3.")
        todo = {n: s for n, s in jobs.items() if n in names} if names else {
            n: s for n, s in jobs.items() if not (out / f"{n}.webp").exists()}
        if not todo:
            self.stdout.write("All pictures are there; nothing to make.")
            return

        def draw(item):
            name, subject = item
            body = {"model": settings.OPENAI["IMAGE_MODEL"], "prompt": STYLE + subject, "size": "1024x1024",
                    "quality": "medium", "n": 1}
            req = urllib.request.Request("https://api.openai.com/v1/images/generations", data=json.dumps(body).encode(),
                                         method="POST", headers={"Authorization": f"Bearer {key}",
                                                                 "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=240) as r:
                    data = json.loads(r.read())
            except urllib.error.HTTPError as e:
                return name, f"failed {e.code}: {(e.read() or b'')[:200]!r}", None
            except (urllib.error.URLError, TimeoutError) as e:
                return name, f"failed: {e}", None
            usage = data.get("usage") or {}  # paid for from here on, so it is metered whatever happens next
            try:
                small = shrink(base64.b64decode(data["data"][0]["b64_json"]))
            except Exception as e:
                return name, f"couldn't shrink: {e}", usage
            (out / f"{name}.webp").write_bytes(small)
            return name, f"{len(small) // 1024} KB", usage

        with ThreadPoolExecutor(max_workers=7) as pool:
            for name, result, usage in pool.map(draw, todo.items()):
                if usage is not None:
                    record_cost(feature="image.generate", module="platform", provider="openai",
                                sku=settings.OPENAI["IMAGE_MODEL"],
                                quantities={"input_tokens": usage.get("input_tokens", 0),
                                            "output_tokens": usage.get("output_tokens", 0), "images": 1})
                self.stdout.write(f"{name}: {result}")
