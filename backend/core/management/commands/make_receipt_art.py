"""Draw the bill landscapes with OpenAI images (one-off, platform cost): black-ink stipple bands that print well on
thermal paper. Saves WebP files into the web app's static folder (dev only)."""

import base64
import json
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from metering.services import record_cost

STYLE = ("Wide panoramic illustration for the bottom of a printed shop bill. Pure black ink only: fine stipple dots "
         "and engraving lines on a plain white background. No grey wash, no colour, no text, no border, no frame. "
         "The scene sits in the middle band of the image with empty white above and below. Subject: ")
SCENES = {
    "western_ghats": "misty Western Ghats hills at sunrise, layered ridges, a winding road and a few trees",
    "temple_town": "a South Indian temple town with a tall gopuram, coconut palms and a stepped temple tank",
    "paddy_fields": "paddy fields in neat rows with coconut palms, a small tiled-roof hut and birds in the sky",
    "toy_train": "a little hill-station train crossing a curved stone bridge among tea gardens and tall trees",
    "lighthouse": "a striped lighthouse on coastal rocks with wooden fishing boats and gentle waves",
    "filter_coffee": "a South Indian filter coffee tumbler and davara beside a crisp dosa on a banana leaf, steam rising",
}


class Command(BaseCommand):
    help = "Draw the bill landscapes with OpenAI images into web/static/receipt-art (dev only)."

    def handle(self, *args, **opts):
        out = Path(settings.BASE_DIR).parent / "web" / "static" / "receipt-art"
        out.mkdir(parents=True, exist_ok=True)
        key = settings.OPENAI["API_KEY"]

        def draw(item):
            name, scene = item
            body = {"model": settings.OPENAI["IMAGE_MODEL"], "prompt": STYLE + scene, "size": "1536x1024",
                    "quality": "medium", "n": 1, "output_format": "webp", "output_compression": 70}
            req = urllib.request.Request("https://api.openai.com/v1/images/generations", data=json.dumps(body).encode(),
                                         method="POST", headers={"Authorization": f"Bearer {key}",
                                                                 "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=240) as r:
                    data = json.loads(r.read())
            except urllib.error.HTTPError as e:
                return name, f"failed {e.code}: {(e.read() or b'')[:200]!r}", {}
            raw = base64.b64decode(data["data"][0]["b64_json"])
            (out / f"{name}.webp").write_bytes(raw)
            return name, f"{len(raw) // 1024} KB", data.get("usage") or {}

        with ThreadPoolExecutor(max_workers=6) as pool:
            for name, result, usage in pool.map(draw, SCENES.items()):
                if usage:
                    record_cost(feature="image.generate", module="platform", provider="openai",
                                sku=settings.OPENAI["IMAGE_MODEL"],
                                quantities={"input_tokens": usage.get("input_tokens", 0),
                                            "output_tokens": usage.get("output_tokens", 0), "images": 1})
                self.stdout.write(f"{name}: {result}")
