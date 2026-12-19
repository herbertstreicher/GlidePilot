import io
import itertools
import re
import secrets

from core import build_prompt, parse_action
from providers import generate


def challenge(cfg, stop):
    """Test the real image and action protocol without accessing desktop or task data."""
    from PIL import Image, ImageDraw
    palette = dict(red="#f00000", green="#00b000", blue="#0030ee", yellow="#ffff00")
    target = secrets.choice(list(itertools.permutations(palette, 3)))
    im = Image.new("RGB", (600, 200), "white")
    pen = ImageDraw.Draw(im)
    for i, name in enumerate(target):
        pen.rectangle((i * 200 + 18, 18, i * 200 + 181, 181), fill=palette[name])
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=95)
    goal = ("Identify the colors of the three squares from left to right. Use red, green, blue or yellow. "
            "Do not interact. Return a done action with only three color names separated by spaces in text.")
    raw = generate(cfg, build_prompt(goal, [], im.size), buf.getvalue(), stop)
    action = parse_action(raw)
    if action.kind != "done" or tuple(re.findall("[a-z]+", action.text.lower())) != target:
        raise ValueError("Vision check failed. Expected a done action with the three colors in order.")
    return "Vision check passed  ·  " + " → ".join(target)
