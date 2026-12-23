from pathlib import Path
import json
import math

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SIZE = 1024
# A balance between the area covered by the subject and its geometric footprint.
TARGET_OPTICAL_SIZE = 0.705
MAX_EXTENT = 0.92
TARGET_CENTER = (0.5, 0.497)
ICNS_SIZES = (32, 64, 128, 256, 512)
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)


def resize_alpha(image, size):
    return image.convert('RGBa').resize((size, size), Image.Resampling.LANCZOS).convert('RGBA')


def normalize(image):
    canvas = image.width
    alpha = np.asarray(image.getchannel('A'), dtype=np.float64) / 255
    ys, xs = np.where(alpha >= 0.5)
    left, top, right, bottom = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
    width, height = right - left, bottom - top
    fill = alpha.sum() / canvas**2
    footprint = math.sqrt(width * height) / canvas
    optical_size = 0.6 * math.sqrt(fill) + 0.4 * footprint
    scale = min(TARGET_OPTICAL_SIZE / optical_size, MAX_EXTENT * canvas / max(width, height))
    centroid = ((alpha * np.arange(canvas)[None, :]).sum() / alpha.sum(),
                (alpha * np.arange(canvas)[:, None]).sum() / alpha.sum())
    bbox_center = ((left + right) / 2, (top + bottom) / 2)
    visual_center = ((centroid[0] + bbox_center[0]) / 2, (centroid[1] + bbox_center[1]) / 2)
    size = round(SIZE * scale)
    offset = tuple(round(SIZE * target - coord * size / canvas) for target, coord in zip(TARGET_CENTER, visual_center))
    output = Image.new('RGBA', (SIZE, SIZE))
    output.paste(resize_alpha(image, size), offset)
    solid_box = output.getchannel('A').point(lambda a: 255 if a >= 128 else 0).getbbox()
    assert solid_box and min(solid_box[0], solid_box[1], SIZE - solid_box[2], SIZE - solid_box[3]) >= 15, solid_box
    return output, scale


def main():
    png_dir = ROOT / 'png'
    icns_dir = ROOT / 'icns'
    ico_dir = ROOT / 'ico'
    png_dir.mkdir(exist_ok=True)
    icns_dir.mkdir(exist_ok=True)
    ico_dir.mkdir(exist_ok=True)
    catalog = json.loads((ROOT / 'catalog.json').read_text())
    for item in catalog:
        original = Image.open(ROOT / 'sources' / f"{item['source']}.png").convert('RGBA')
        assert original.width == original.height
        balanced, scale = normalize(original)
        slug = item['slug']
        balanced.save(png_dir / f'{slug}.png')
        resized = {size: resize_alpha(balanced, size) for size in sorted(set(ICNS_SIZES) | set(ICO_SIZES))}
        balanced.save(icns_dir / f'{slug}.icns', append_images=[resized[size] for size in ICNS_SIZES])
        balanced.save(
            ico_dir / f'{slug}.ico',
            sizes=[(size, size) for size in ICO_SIZES],
            append_images=[resized[size] for size in ICO_SIZES],
        )
        print(f'{slug:18} {scale - 1:+.1%} (scale {scale:.3f})')


if __name__ == '__main__':
    main()
