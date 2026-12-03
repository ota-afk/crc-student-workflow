# Flyover artwork

The user supplied the hand-drawn logo and three travel photographs in this chat on
2026-11-17. `logo-original.png` preserves the source drawing; an SVG color matrix maps
its black strokes to `#629677` at render time without retracing it or changing the file.

The built-in imagegen tool generated these local illustrations from the respective
reference photographs. No CLI or paid OpenAI API integration was used by the app.

- `tokyo.png`: Shibuya Crossing, Tokyo at blue hour, broad diagonal zebra crossing,
  blocky storefront towers and illuminated billboards.
- `san-francisco.png`: Bay Bridge suspension towers and diagonal roadway sweeping
  toward the San Francisco skyline, bay water at sunset.
- `las-vegas.png`: Las Vegas Strip at dusk, Bellagio fountain lake, Paris Las Vegas
  Eiffel Tower replica, hotel blocks and little glowing lights.

## Prompt set

Each built-in call used its corresponding user photograph as a geographic reference,
with this shared prompt and the scene description above substituted for `[scene]`:

> Use case: style-transfer. Asset type: wide website travel banner illustration.
> Use the input photo as a geographic reference, transform it into an original
> playful educational-app low-poly illustration: [scene]. Flat geometric shapes,
> softly rounded edges, simple faceted architecture, uncluttered charming toy-like
> forms reminiscent of Duolingo's environmental illustration aesthetic, no mascots.
> Muted but lively palette of sage #629677, peach #E6CCBE and twilight periwinkle
> #777DA7, warm cloud ivory, restrained yellow window lights. Wide landscape 3:1
> composition, recognizable landmarks concentrated in center and right; quiet
> lighter open space on the left behind a profile form. No text, no logos, no
> labels, no lettering, no watermark, no photographic texture, no UI. Make this
> a finished illustration filling the full canvas.

## WebP copies (W1 frontend performance)

The PNGs here are the masters and are never sent to the browser. `scripts/build_webp.py`
writes the copies the page uses, with no change to the pictures themselves:

- `app/static/flyover/{tokyo,san-francisco,las-vegas}.webp` (quality 82, same 1536x1024
  size, about 150 KB each instead of 1.7 MB). Streamlit serves `app/static/` as files
  (`server.enableStaticServing` in `.streamlit/config.toml`), so the banner HTML only carries
  their URLs and the browser keeps the images between reruns.
- `logo-header.webp` (quality 90, about 10 KB instead of 80 KB). It stays inline in the
  header's SVG, which the browser shows as an image and which therefore can't load files.

After replacing a PNG, run `uv run python scripts/build_webp.py` and commit both.

The three-piece SVG map is decorative geographic artwork, not a navigational map.
Its reveals are driven by completed backend tasks. Cached assets contain no student data.


## First-page revision - 17 November 2026

Replaced the three city PNGs using the original photographs extracted from page 5
of the supplied flyover-ai-handoff.pdf. Built-in imagegen was used, one call per
photo. Prompts required matching the original camera and landmark placement,
crisp opaque polygon faces, stronger city-specific colors, and no haze/pastel wash.
Tokyo retains diagonal crossings, curved billboard facade and right glass tower;
San Francisco retains the X-braced Bay Bridge tower and diagonal orange roadway;
Las Vegas retains Bellagio fountain rings, Paris tower, hotel and blue balloon.

logo-original.png remains untouched. logo-peach.png is a generated recoloring
reference preserving the hand-drawn composition, green interiors and white
outlines on peach. It is an imagegen derivative, not a pixel-exact tracing.
CSS header background is exactly #E6CCBE. Generated raster tones can vary slightly.

The map now reveals more of its three interlocking pieces on every confirmed
completion. Full-piece milestones remain first completion / halfway / final.

## AI Help logo (STU-D06-FE-airshow-popup)

`ai-help-icon.svg` (the header launcher, drawn at 46px) and `ai-help.svg` (the badge at the
top of the chat dropdown) are hand-written SVG traced from the owner's pencil sketch: an
"AI HELP" speech bubble with a four-point sparkle, a graduation cap with tassel at the upper
left, an open book at the upper right, a flight-path swoosh underneath and a small plane at
the lower right. No image generator or stock art. Colours are the Flyover palette: charcoal
#28323C outlines and text, ivory #F7F4EF bubble, peach #E6CCBE cap, twilight #777DA7 book and
sparkle, deep sage #3D6350 swoosh, sage #629677 plane. The compact icon shows "AI" only,
because "HELP" is unreadable at 46px; the button's accessible name is "AI Help".
