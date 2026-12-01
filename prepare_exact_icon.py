from pathlib import Path
from PIL import Image, ImageOps
import hashlib

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "image.png"
ICO = ROOT / "local_music.ico"
EXPECTED_SHA256 = "f3c36367abcc239e07151695f70478fd8e2a615c"

data = SOURCE.read_bytes()
sha = hashlib.sha256(data).hexdigest()
if sha != EXPECTED_SHA256:
    raise SystemExit(f"Wrong source image! SHA256={sha}")
source = Image.open(SOURCE).convert("RGBA")
if source.size != (347, 330):
    raise SystemExit(f"Unexpected image dimensions: {source.size}")

icon_sizes = (16, 24, 32, 48, 64, 128, 256)
frames = []
for size in icon_sizes:
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 255))
    fitted = ImageOps.contain(source, (size, size), method=Image.Resampling.LANCZOS)
    canvas.alpha_composite(fitted, ((size-fitted.width)//2, (size-fitted.height)//2))
    frames.append(canvas)

frames[-1].save(ICO, format="ICO", sizes=[(n,n) for n in icon_sizes], append_images=frames[:-1])
test = Image.open(ICO)
if not all((n,n) in test.ico.sizes() for n in icon_sizes):
    raise SystemExit(f"Missing ICO sizes: {test.ico.sizes()}")
print(f"Verified source image unchanged: {source.size}, SHA256={sha}")
print(f"Generated ICO resolutions: {sorted(test.ico.sizes())}")
