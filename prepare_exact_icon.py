from pathlib import Path
from PIL import Image, ImageOps
import base64, hashlib

ROOT = Path(__file__).resolve().parent
ENCODED_SOURCE = ROOT / "assets" / "local_music_moon.png.b64"
SOURCE = ROOT / "image.png"
ASSET_SOURCE = ROOT / "assets" / "local_music_moon.png"
ICO = ROOT / "local_music.ico"
SHORTCUT_ICO = ROOT / "local_music_moon.ico"
EXPECTED_SHA256 = "73df74ce1701fbb7631c198f9cc581c6a0ba3d59eb2f26db458584566bc75579"

data = base64.b64decode(ENCODED_SOURCE.read_text(encoding="ascii").strip())
sha = hashlib.sha256(data).hexdigest()
if sha != EXPECTED_SHA256:
    raise SystemExit(f"Source PNG SHA256 mismatch: {sha}")
SOURCE.write_bytes(data)
ASSET_SOURCE.parent.mkdir(parents=True, exist_ok=True)
ASSET_SOURCE.write_bytes(data)

source = Image.open(SOURCE).convert("RGBA")
if source.size != (347, 330):
    raise SystemExit(f"Unexpected image dimensions: {source.size}")
icon_sizes = (16, 24, 32, 48, 64, 128, 256)
frames = []
for size in icon_sizes:
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 255))
    scaled = ImageOps.contain(source, (size, size), method=Image.Resampling.LANCZOS)
    canvas.alpha_composite(scaled, ((size-scaled.width)//2, (size-scaled.height)//2))
    frames.append(canvas)
frames[-1].save(ICO, format="ICO", sizes=[(n,n) for n in icon_sizes], append_images=frames[:-1])
test = Image.open(ICO)
if not all((n,n) in test.ico.sizes() for n in icon_sizes):
    raise SystemExit(f"ICO sizes not found: {test.ico.sizes()}")
print(f"Verified original PNG exactly: {source.size}, SHA256={sha}")
SHORTCUT_ICO.write_bytes(ICO.read_bytes())
shortcut_test = Image.open(SHORTCUT_ICO)
if shortcut_test.ico.sizes() != test.ico.sizes():
    raise SystemExit("Shortcut ICO verification failed")
print(f"Generated EXE and shortcut ICO; sizes={sorted(test.ico.sizes())}")
