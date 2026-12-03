"""Rebuild the Flyover WebP images from their PNG masters (W1 frontend performance).

    uv run python scripts/build_webp.py

The PNGs in app/assets/flyover/ stay the source of truth (their history is in that folder's
README). This script writes the small copies the page actually sends:

- The three banners go to app/static/flyover/. Streamlit serves that folder as plain files
  (server.enableStaticServing in .streamlit/config.toml), so the page only carries a short URL
  and the browser caches the image instead of receiving it again on every rerun.
- The header logo stays next to its PNG, because it is drawn inside an SVG that the browser
  loads as an image, and such an SVG can't fetch other files: it is still sent inline, only
  much smaller.

Run it again after replacing a PNG, then commit the .webp files with it.
"""

import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / 'app/assets/flyover'
STATIC = ROOT / 'app/static/flyover'

# name -> (output folder, WebP quality). 82 keeps the low-poly edges crisp at about 1/11
# of the PNG's size. The logo's thin strokes get a higher quality.
IMAGES = {
    'tokyo': (STATIC, 82),
    'san-francisco': (STATIC, 82),
    'las-vegas': (STATIC, 82),
    'logo-header': (ASSETS, 90),
}


def build(name: str, folder: Path, quality: int) -> Path:
    source = ASSETS / f'{name}.png'
    target = folder / f'{name}.webp'
    folder.mkdir(parents=True, exist_ok=True)
    with Image.open(source) as image:
        # method=6: the slowest, smallest encoding. It runs once here, never per request.
        image.save(target, 'WEBP', quality=quality, method=6)
    return target


def main() -> int:
    for name, (folder, quality) in IMAGES.items():
        target = build(name, folder, quality)
        before = (ASSETS / f'{name}.png').stat().st_size
        after = target.stat().st_size
        print(f'{target.relative_to(ROOT)}: {before // 1024} KB -> {after // 1024} KB')
    return 0


if __name__ == '__main__':
    sys.exit(main())
