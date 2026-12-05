"""Build the desktop icon and Android launcher foreground from the shared 大肥鱼 artwork."""
from pathlib import Path
import sys
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
ART = HERE / 'brand-big-fish.png'
ANDROID_FOREGROUND = HERE / 'android' / 'app' / 'src' / 'main' / 'res' / 'drawable-nodpi' / 'ic_launcher_travel.png'
BLUE = (36, 89, 166, 255)
WHITE = (255, 255, 255, 255)
TILE = (233, 238, 255, 255)  # same tile colour as the 大肥鱼 workbench icon
SUPERSAMPLE = 4


def character(size):
    art = Image.open(ART).convert('RGBA').crop((100, 106, 412, 418))
    return art.resize((size, size), Image.LANCZOS)


def badge(image, cx, cy, radius, ring):
    draw = ImageDraw.Draw(image)
    draw.ellipse((cx - radius - ring, cy - radius - ring, cx + radius + ring, cy + radius + ring), fill=WHITE)
    draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=BLUE)
    width = max(2, round(radius * 0.2)); a = radius * 0.42
    points = [(cx - a, cy + a), (cx + a, cy - a), (cx - a * 0.3, cy - a), (cx + a, cy - a), (cx + a, cy + a * 0.3)]
    draw.line(points[:2], fill=WHITE, width=width)
    draw.line(points[2:], fill=WHITE, width=width, joint='curve')
    for x, y in [points[0], points[2], points[4]]:
        draw.ellipse((x - width / 2, y - width / 2, x + width / 2, y + width / 2), fill=WHITE)


def desktop_icon(size=256):
    n = size * SUPERSAMPLE
    tile = Image.new('RGBA', (n, n), TILE)
    tile.alpha_composite(character(n), (0, 0))
    mask = Image.new('L', (n, n), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, n - 1, n - 1), radius=round(n * 0.2), fill=255)
    icon = Image.new('RGBA', (n, n), (0, 0, 0, 0)); icon.paste(tile, (0, 0), mask)
    badge(icon, n * 0.8, n * 0.8, n * 0.13, n * 0.03)
    return icon.resize((size, size), Image.LANCZOS)


def android_foreground(size=432):
    n = size * SUPERSAMPLE
    layer = Image.new('RGBA', (n, n), (0, 0, 0, 0))
    head = round(n * 0.7); layer.alpha_composite(character(head), ((n - head) // 2, round(n * 0.16)))
    badge(layer, n * 0.655, n * 0.655, n * 0.072, n * 0.016)
    return layer.resize((size, size), Image.LANCZOS)


if __name__ == '__main__':
    target = Path(sys.argv[1])
    target.mkdir(parents=True, exist_ok=True)
    icon = desktop_icon()
    icon.save(target / 'app.ico', sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    icon.save(target / 'app.png')
    ANDROID_FOREGROUND.parent.mkdir(parents=True, exist_ok=True)
    android_foreground().save(ANDROID_FOREGROUND)

