"""Make a clean render look like a phone photo of paper: tilt, uneven light, blur, shadow, JPEG."""
from __future__ import annotations

import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter


def phone_photo(src: Path, out: Path, seed: int = 0, strength: float = 1.0) -> Path:
    rnd = random.Random(seed)
    im = Image.open(src).convert("RGB")
    w, h = im.size
    # paper on a darker table, slightly rotated
    angle = rnd.uniform(-5, 5) * strength
    im = im.rotate(angle, resample=Image.BICUBIC, expand=True, fillcolor=(92, 78, 64))
    # perspective-ish squeeze: crop a quad by resizing one edge
    w2, h2 = im.size
    im = im.transform((w2, h2), Image.QUAD,
                      (rnd.randint(0, 25), rnd.randint(0, 25), rnd.randint(0, 30), h2 - rnd.randint(0, 25),
                       w2 - rnd.randint(0, 30), h2 - rnd.randint(0, 30), w2 - rnd.randint(0, 25), rnd.randint(0, 30)),
                      resample=Image.BICUBIC)
    # uneven lighting: a soft shadow from one side
    shade = Image.new("L", im.size, 0)
    d = ImageDraw.Draw(shade)
    for i in range(0, im.size[0], 8):
        d.line([(i, 0), (i, im.size[1])], fill=int(70 * strength * (1 - i / im.size[0]) ** 2), width=8)
    im = Image.composite(Image.new("RGB", im.size, (0, 0, 0)), im, shade.filter(ImageFilter.GaussianBlur(40)))
    im = ImageEnhance.Contrast(im).enhance(rnd.uniform(0.75, 0.95))
    im = im.filter(ImageFilter.GaussianBlur(rnd.uniform(0.6, 1.4) * strength))
    im = im.resize((int(im.size[0] * 0.8), int(im.size[1] * 0.8)))
    out.parent.mkdir(parents=True, exist_ok=True)
    im.save(out, "JPEG", quality=int(55 - 20 * strength))
    return out
