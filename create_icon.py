"""Script to generate a modern Windows 11 Fluent App Icon for Hyper Video Win."""

import os
import math
from PIL import Image, ImageDraw, ImageFilter

def create_app_icon():
    os.makedirs("resources", exist_ok=True)
    # Render at 1024x1024 for 2x supersampled anti-aliasing
    size = 1024
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # 1. Drop shadow layer for the rounded squircle
    shadow_offset = 24
    shadow_blur = 36
    shadow_box = [64, 64 + shadow_offset, size - 64, size - 64 + shadow_offset]
    shadow_img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    shadow_draw = ImageDraw.Draw(shadow_img)
    shadow_draw.rounded_rectangle(shadow_box, radius=220, fill=(0, 0, 0, 140))
    shadow_img = shadow_img.filter(ImageFilter.GaussianBlur(shadow_blur))
    img.paste(shadow_img, (0, 0), shadow_img)

    # 2. Main squircle background with vertical/diagonal gradient
    # Gradient: Royal Cobalt #0B3C95 -> Electric Azure #0066FF -> Cyan Glow #00E5FF
    base_box = [64, 64, size - 64, size - 64]
    mask = Image.new("L", (size, size), 0)
    mask_draw = ImageDraw.Draw(mask)
    mask_draw.rounded_rectangle(base_box, radius=210, fill=255)

    grad = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    for y in range(size):
        ratio = y / float(size)
        # Interpolate colors:
        # Top: #102A6B (16, 42, 107) -> Mid: #0056D2 (0, 86, 210) -> Bottom: #00B4D8 (0, 180, 216)
        if ratio < 0.5:
            r_local = ratio * 2.0
            r = int(16 + (0 - 16) * r_local)
            g = int(42 + (86 - 42) * r_local)
            b = int(107 + (210 - 107) * r_local)
        else:
            r_local = (ratio - 0.5) * 2.0
            r = 0
            g = int(86 + (180 - 86) * r_local)
            b = int(210 + (216 - 210) * r_local)
        ImageDraw.Draw(grad).line([(0, y), (size, y)], fill=(r, g, b, 255))

    img.paste(grad, (0, 0), mask)

    # 3. Inner border / glass edge reflection
    border_img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    b_draw = ImageDraw.Draw(border_img)
    b_draw.rounded_rectangle(base_box, radius=210, outline=(255, 255, 255, 70), width=6)
    img.paste(border_img, (0, 0), border_img)

    # 4. Foreground Graphics: Hyper Video Speed Chevrons + Film / Lightning Motif
    # Draw double fast-forward chevrons with glowing white-cyan gradient
    fg = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    fg_draw = ImageDraw.Draw(fg)

    # Left Play Chevron
    # Triangle points: (x1, y1), (x2, y2), (x3, y3)
    p1 = [(320, 280), (520, 512), (320, 744)]
    # Right Play Chevron
    p2 = [(540, 280), (740, 512), (540, 744)]

    # Draw glow shadow behind chevrons
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    glow_draw = ImageDraw.Draw(glow)
    glow_draw.polygon(p1, fill=(0, 229, 255, 180))
    glow_draw.polygon(p2, fill=(0, 229, 255, 180))
    glow = glow.filter(ImageFilter.GaussianBlur(28))
    img.paste(glow, (0, 0), glow)

    # Draw pure crisp chevrons on fg
    fg_draw.polygon(p1, fill=(255, 255, 255, 250))
    fg_draw.polygon(p2, fill=(255, 255, 255, 250))

    # Add speed streak lines on the left side
    streak_y_coords = [380, 440, 512, 584, 644]
    streak_lengths = [80, 130, 160, 120, 70]
    for y, length in zip(streak_y_coords, streak_lengths):
        start_x = 180
        end_x = start_x + length
        fg_draw.line([(start_x, y), (end_x, y)], fill=(255, 255, 255, 190), width=14)

    img.paste(fg, (0, 0), fg)

    # 5. Downsample to master 512x512 with high-quality Lanczos antialiasing
    master_512 = img.resize((512, 512), Image.Resampling.LANCZOS)
    master_512.save("resources/icon.png", format="PNG")
    print("Saved resources/icon.png (512x512)")

    # 6. Save multi-resolution Windows ICO file
    ico_sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    master_512.save("resources/icon.ico", format="ICO", sizes=ico_sizes)
    print("Saved resources/icon.ico with multi-resolution sizes:", ico_sizes)

if __name__ == "__main__":
    create_app_icon()
