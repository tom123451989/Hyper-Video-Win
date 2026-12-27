"""Generate Windows 11 Fluent Prism Halo v7 master icon and per-app .ico badges."""

from __future__ import annotations

import os
from typing import Dict, Tuple

from PIL import Image, ImageDraw, ImageFilter

try:
    from PySide6.QtCore import QByteArray, QRectF, Qt
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    _HAS_QTSVG = True
except Exception:  # pragma: no cover - optional QtSvg fallback
    QSvgRenderer = None  # type: ignore[assignment]
    _HAS_QTSVG = False


ICO_SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]

_RGB = Tuple[int, int, int]

# Color-coded Windows 11 Fluent v7 satin squircle palettes (top, mid, bottom) per workspace
_APP_BADGE_PALETTES: Dict[str, Tuple[_RGB, _RGB, _RGB]] = {
    "hypervideo": ((10, 14, 28), (30, 64, 152), (14, 214, 255)),      # Satin Obsidian -> Cobalt -> Halo Cyan
    "mp4auto": ((14, 22, 44), (37, 99, 235), (68, 198, 252)),         # Satin Slate -> Royal Blue -> Sky
    "renamer": ((24, 22, 52), (109, 44, 224), (196, 142, 255)),       # Satin Indigo -> Violet -> Lavender
    "textwriter": ((12, 24, 42), (13, 148, 138), (56, 222, 200)),     # Satin Slate -> Teal -> Mint
    "mantrajaap": ((46, 19, 10), (202, 72, 16), (252, 200, 52)),      # Satin Saffron -> Amber -> Gold
    "spreadsheet": ((7, 42, 30), (6, 156, 110), (64, 218, 162)),      # Satin Forest -> Emerald -> Mint
    "mc6": ((44, 14, 52), (170, 32, 184), (246, 122, 190)),           # Satin Plum -> Fuchsia -> Rose
    "vl1": ((16, 23, 42), (82, 74, 236), (48, 218, 244)),             # Satin Charcoal -> Indigo -> Aqua
    "pdfviewer4": ((50, 12, 20), (192, 32, 36), (252, 120, 140)),     # Satin Crimson -> Ruby -> Coral
    "500i": ((18, 25, 56), (6, 112, 172), (112, 236, 252)),           # Satin Navy -> Ocean -> Ice Cyan
    "loop100": ((19, 20, 48), (128, 62, 242), (66, 196, 252)),        # Satin Midnight -> Purple -> Cyan
}


def _chamfer_rect_points(box: Tuple[int, int, int, int], chamfer: int):
    """Return vertices of an 8-point chamfered rectangle inside ``box``."""
    x0, y0, x1, y1 = box
    c = max(0, min(chamfer, (x1 - x0) // 2, (y1 - y0) // 2))
    return [
        (x0 + c, y0),
        (x1 - c, y0),
        (x1, y0 + c),
        (x1, y1 - c),
        (x1 - c, y1),
        (x0 + c, y1),
        (x0, y1 - c),
        (x0, y0 + c),
    ]


def _lerp_rgb(a: _RGB, b: _RGB, t: float) -> _RGB:
    return (
        int(round(a[0] + (b[0] - a[0]) * t)),
        int(round(a[1] + (b[1] - a[1]) * t)),
        int(round(a[2] + (b[2] - a[2]) * t)),
    )


def _make_diagonal_gradient(size: int, c_top: _RGB, c_mid: _RGB, c_bot: _RGB) -> Image.Image:
    """Create a smooth diagonal 3-stop RGBA gradient image of ``size x size``."""
    grid_dim = 128
    denom = float(2 * (grid_dim - 1))
    buf = bytearray(grid_dim * grid_dim * 4)
    idx = 0
    for y in range(grid_dim):
        for x in range(grid_dim):
            t = (x + y) / denom
            if t < 0.5:
                r, g, b = _lerp_rgb(c_top, c_mid, t * 2.0)
            else:
                r, g, b = _lerp_rgb(c_mid, c_bot, (t - 0.5) * 2.0)
            buf[idx] = r
            buf[idx + 1] = g
            buf[idx + 2] = b
            buf[idx + 3] = 255
            idx += 4
    small = Image.frombytes("RGBA", (grid_dim, grid_dim), bytes(buf))
    return small.resize((size, size), Image.Resampling.BICUBIC)


def _build_squircle_base(
    size: int,
    pad: int,
    radius: int,
    palette: Tuple[_RGB, _RGB, _RGB],
    shadow_offset: int,
    shadow_blur: int,
) -> Tuple[Image.Image, Image.Image]:
    """Render a rounded Fluent squircle with drop shadow, diagonal gradient, and Aurora ribbon."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    base_box = [pad, pad, size - pad, size - pad]

    # 1. Soft ambient drop shadow
    shadow_box = [pad, pad + shadow_offset, size - pad, size - pad + shadow_offset]
    shadow_img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(shadow_img).rounded_rectangle(shadow_box, radius=radius, fill=(0, 0, 0, 145))
    shadow_img = shadow_img.filter(ImageFilter.GaussianBlur(shadow_blur))
    img.paste(shadow_img, (0, 0), shadow_img)

    # 2. Clipped diagonal gradient squircle
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(base_box, radius=radius, fill=255)
    grad = _make_diagonal_gradient(size, *palette)
    img.paste(grad, (0, 0), mask)

    # 3. Diagonal Aurora glass highlight ribbon (clipped to squircle mask)
    ribbon_layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    r_draw = ImageDraw.Draw(ribbon_layer)
    s = float(size)
    ribbon_poly = [
        (int(s * 0.04), int(s * 0.34)),
        (int(s * 0.38), int(s * 0.04)),
        (int(s * 0.66), int(s * 0.04)),
        (int(s * 0.04), int(s * 0.64)),
    ]
    r_draw.polygon(ribbon_poly, fill=(255, 255, 255, 34))
    ribbon_poly_2 = [
        (int(s * 0.36), int(s * 0.96)),
        (int(s * 0.96), int(s * 0.36)),
        (int(s * 0.96), int(s * 0.56)),
        (int(s * 0.56), int(s * 0.96)),
    ]
    r_draw.polygon(ribbon_poly_2, fill=(186, 230, 253, 24))
    ribbon_clipped = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ribbon_clipped.paste(ribbon_layer, (0, 0), mask)
    img = Image.alpha_composite(img, ribbon_clipped)

    # 4. Inner glass border highlight
    border_img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    stroke_w = max(2, int(round(size * 0.006)))
    ImageDraw.Draw(border_img).rounded_rectangle(
        base_box, radius=radius, outline=(255, 255, 255, 85), width=stroke_w
    )
    img = Image.alpha_composite(img, border_img)
    return img, mask


def create_app_icon(output_dir: str = "resources") -> Dict[str, str]:
    """Render the flagship v7 Prism Halo 3D squircle icon (512x512 PNG + multi-res ICO)."""
    os.makedirs(output_dir, exist_ok=True)
    size = 1024
    # Deep satin obsidian-indigo-cyan glass chassis with concentric room for outer Prism Halo
    chassis_palette = ((9, 13, 28), (29, 44, 98), (14, 132, 168))
    img, mask = _build_squircle_base(
        size=size,
        pad=88,
        radius=196,
        palette=chassis_palette,
        shadow_offset=18,
        shadow_blur=28,
    )

    # 0. Concentric chamfered outer Prism Halo ring floating cleanly outside the squircle
    halo_outer_pts = _chamfer_rect_points((40, 40, size - 40, size - 40), chamfer=152)
    halo_inner_pts = _chamfer_rect_points((56, 56, size - 56, size - 56), chamfer=144)

    halo_glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    hg_draw = ImageDraw.Draw(halo_glow)
    hg_draw.polygon(halo_outer_pts, outline=(56, 189, 248, 155), width=20)
    hg_draw.polygon(halo_inner_pts, outline=(129, 140, 248, 130), width=12)
    halo_glow = halo_glow.filter(ImageFilter.GaussianBlur(10))
    img = Image.alpha_composite(img, halo_glow)

    halo_crisp = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    hc_draw = ImageDraw.Draw(halo_crisp)
    hc_draw.line(halo_outer_pts + [halo_outer_pts[0]], fill=(125, 211, 252, 225), width=8, joint="curve")
    hc_draw.line(halo_inner_pts + [halo_inner_pts[0]], fill=(167, 139, 250, 175), width=4, joint="curve")
    # Crisp specular highlight along top-left chamfered crown
    hc_draw.line([halo_outer_pts[7], halo_outer_pts[0], halo_outer_pts[1]], fill=(240, 249, 255, 240), width=8, joint="curve")
    img = Image.alpha_composite(img, halo_crisp)

    # 1. Iridescent dual-rim inner bezel glow (violet top-left, cyan bottom-right)
    rim = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    rm_draw = ImageDraw.Draw(rim)
    rm_draw.rounded_rectangle([96, 96, size - 96, size - 96], radius=188, outline=(129, 140, 248, 125), width=6)
    rm_draw.rounded_rectangle([108, 108, size - 108, size - 108], radius=176, outline=(34, 211, 238, 105), width=4)
    img = Image.alpha_composite(img, rim)

    # 2. Volumetric crystal octagon prism backdrop
    prism_layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    p_draw = ImageDraw.Draw(prism_layer)
    cx, cy = 512, 512
    top_pt = (cx, 182)
    right_pt = (832, cy)
    bot_pt = (cx, 842)
    left_pt = (192, cy)
    p_draw.polygon([top_pt, right_pt, (cx, cy)], fill=(129, 140, 248, 58))
    p_draw.polygon([top_pt, (cx, cy), left_pt], fill=(255, 255, 255, 48))
    p_draw.polygon([left_pt, (cx, cy), bot_pt], fill=(34, 211, 238, 42))
    p_draw.polygon([(cx, cy), right_pt, bot_pt], fill=(56, 189, 248, 66))
    p_draw.line([top_pt, right_pt, bot_pt, left_pt, top_pt], fill=(224, 242, 254, 150), width=5)
    p_draw.line([top_pt, bot_pt], fill=(255, 255, 255, 96), width=3)
    p_draw.line([left_pt, right_pt], fill=(255, 255, 255, 96), width=3)

    prism_clipped = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    prism_clipped.paste(prism_layer, (0, 0), mask)
    img = Image.alpha_composite(img, prism_clipped)

    # 3. Orbital Prism Aperture Ring (frosted violet-cyan halo)
    ring_glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    rg_draw = ImageDraw.Draw(ring_glow)
    rg_draw.ellipse([226, 226, 798, 798], outline=(56, 189, 248, 185), width=30)
    rg_draw.ellipse([244, 244, 780, 780], outline=(167, 139, 250, 155), width=18)
    ring_glow = ring_glow.filter(ImageFilter.GaussianBlur(20))
    img = Image.alpha_composite(img, ring_glow)

    ring_crisp = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    rc_draw = ImageDraw.Draw(ring_crisp)
    rc_draw.ellipse([238, 238, 786, 786], outline=(186, 230, 253, 210), width=14)
    rc_draw.ellipse([256, 256, 768, 768], outline=(196, 181, 253, 130), width=6)
    img = Image.alpha_composite(img, ring_crisp)

    # 4. High-contrast sculpted dual hyper-prism chevrons (clean 20px separation, crisp at 16x16)
    p1 = [(276, 276), (496, 512), (276, 748)]
    p2 = [(516, 276), (748, 512), (516, 748)]
    fg_shadow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    fs_draw = ImageDraw.Draw(fg_shadow)
    fs_draw.polygon([(x, y + 16) for x, y in p1], fill=(4, 8, 22, 185))
    fs_draw.polygon([(x, y + 16) for x, y in p2], fill=(4, 8, 22, 185))
    fg_shadow = fg_shadow.filter(ImageFilter.GaussianBlur(14))
    img = Image.alpha_composite(img, fg_shadow)

    chev_glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    cg_draw = ImageDraw.Draw(chev_glow)
    cg_draw.polygon(p1, fill=(129, 140, 248, 210))
    cg_draw.polygon(p2, fill=(34, 211, 238, 225))
    chev_glow = chev_glow.filter(ImageFilter.GaussianBlur(22))
    img = Image.alpha_composite(img, chev_glow)

    fg = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    fg_draw = ImageDraw.Draw(fg)
    p1_top = [p1[0], p1[1], (276, 512)]
    p1_bot = [(276, 512), p1[1], p1[2]]
    fg_draw.polygon(p1_top, fill=(255, 255, 255, 255))
    fg_draw.polygon(p1_bot, fill=(214, 224, 255, 252))

    p2_top = [p2[0], p2[1], (516, 512)]
    p2_bot = [(516, 512), p2[1], p2[2]]
    fg_draw.polygon(p2_top, fill=(238, 250, 255, 255))
    fg_draw.polygon(p2_bot, fill=(116, 236, 252, 252))
    fg_draw.line([p1[0], p1[1], p1[2]], fill=(255, 255, 255, 235), width=6)
    fg_draw.line([p2[0], p2[1], p2[2]], fill=(255, 255, 255, 245), width=7)
    img = Image.alpha_composite(img, fg)

    # 5. Downsample to 512x512 Lanczos + multi-resolution ICO
    master_512 = img.resize((512, 512), Image.Resampling.LANCZOS)
    png_path = os.path.join(output_dir, "icon.png")
    ico_path = os.path.join(output_dir, "icon.ico")
    master_512.save(png_path, format="PNG")
    master_512.save(ico_path, format="ICO", sizes=ICO_SIZES)
    print(f"Saved {png_path} (512x512) and {ico_path}")
    return {"png": png_path, "ico": ico_path}


def _render_svg_glyph_pil(icon_name: str, glyph_px: int) -> Image.Image:
    """Render white SVG glyph from gui.icons.APP_ICON_KEYS via QtSvg (or Pillow fallback)."""
    from gui.icons import APP_ICON_KEYS

    body = APP_ICON_KEYS.get(icon_name) or APP_ICON_KEYS.get("welcome", "")
    svg_doc = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
        'fill="none" stroke="#FFFFFF" stroke-width="2.1" '
        'stroke-linecap="round" stroke-linejoin="round">'
        f"{body}</svg>"
    )

    if _HAS_QTSVG and QSvgRenderer is not None:
        try:
            renderer = QSvgRenderer(QByteArray(svg_doc.encode("utf-8")))
            if renderer.isValid():
                qimg = QImage(glyph_px, glyph_px, QImage.Format_RGBA8888)
                qimg.fill(Qt.transparent)
                painter = QPainter(qimg)
                painter.setRenderHint(QPainter.Antialiasing, True)
                painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
                renderer.render(painter, QRectF(0.0, 0.0, float(glyph_px), float(glyph_px)))
                painter.end()
                raw = bytes(qimg.constBits())
                return Image.frombytes("RGBA", (glyph_px, glyph_px), raw)
        except Exception:
            pass

    # Pure-Pillow fallback when QtSvg is absent or fails
    fb = Image.new("RGBA", (glyph_px, glyph_px), (0, 0, 0, 0))
    draw = ImageDraw.Draw(fb)
    m = int(glyph_px * 0.16)
    w = glyph_px - 2 * m
    stroke = max(6, int(glyph_px * 0.085))
    if icon_name in ("hypervideo", "loop100"):
        draw.polygon([(m + int(w * 0.15), m), (m + int(w * 0.9), glyph_px // 2), (m + int(w * 0.15), m + w)], outline=(255, 255, 255, 245), width=stroke)
    elif icon_name in ("mantrajaap", "mc6"):
        draw.ellipse([m, m, m + w, m + w], outline=(255, 255, 255, 245), width=stroke)
        inner = int(glyph_px * 0.34)
        draw.ellipse([inner, inner, glyph_px - inner, glyph_px - inner], outline=(255, 255, 255, 245), width=max(4, stroke - 2))
    else:
        draw.rounded_rectangle([m, m, m + w, m + w], radius=max(10, glyph_px // 10), outline=(255, 255, 255, 245), width=stroke)
        draw.line([(m + int(w * 0.25), glyph_px // 2), (m + int(w * 0.75), glyph_px // 2)], fill=(255, 255, 255, 245), width=stroke)
    return fb


def create_workspace_ico_badges(output_dir: str = "resources/app_icons") -> Dict[str, str]:
    """Generate color-coded 256x256 PNG + multi-res .ico badges for all 11 workspaces."""
    from gui.workspace_registry import WORKSPACE_SPECS

    os.makedirs(output_dir, exist_ok=True)
    render_size = 512
    glyph_px = 276
    results: Dict[str, str] = {}

    for spec in WORKSPACE_SPECS:
        palette = _APP_BADGE_PALETTES.get(spec.key, _APP_BADGE_PALETTES["hypervideo"])
        badge, _ = _build_squircle_base(
            size=render_size,
            pad=50,
            radius=98,
            palette=palette,
            shadow_offset=10,
            shadow_blur=14,
        )

        # Concentric v7 chamfered Prism Halo rim floating cleanly around each workspace badge
        halo_pts = _chamfer_rect_points((24, 24, render_size - 24, render_size - 24), chamfer=74)
        c_bot = palette[2]
        badge_halo = Image.new("RGBA", (render_size, render_size), (0, 0, 0, 0))
        bh_draw = ImageDraw.Draw(badge_halo)
        bh_draw.line(halo_pts + [halo_pts[0]], fill=(c_bot[0], c_bot[1], c_bot[2], 190), width=4, joint="curve")
        badge = Image.alpha_composite(badge, badge_halo)

        glyph = _render_svg_glyph_pil(spec.icon_name, glyph_px)
        offset = (render_size - glyph_px) // 2

        # Soft glow behind glyph
        glow_alpha = glyph.split()[3].point(lambda a: int(a * 0.55))
        glow = Image.new("RGBA", glyph.size, (255, 255, 255, 0))
        glow.putalpha(glow_alpha)
        glow_canvas = Image.new("RGBA", (render_size, render_size), (0, 0, 0, 0))
        glow_canvas.paste(glow, (offset, offset), glow)
        glow_canvas = glow_canvas.filter(ImageFilter.GaussianBlur(12))
        badge = Image.alpha_composite(badge, glow_canvas)

        fg_canvas = Image.new("RGBA", (render_size, render_size), (0, 0, 0, 0))
        fg_canvas.paste(glyph, (offset, offset), glyph)
        badge = Image.alpha_composite(badge, fg_canvas)

        out_256 = badge.resize((256, 256), Image.Resampling.LANCZOS)
        png_path = os.path.join(output_dir, f"{spec.key}.png")
        ico_path = os.path.join(output_dir, f"{spec.key}.ico")
        out_256.save(png_path, format="PNG")
        out_256.save(ico_path, format="ICO", sizes=ICO_SIZES)
        results[spec.key] = ico_path

    print(f"Saved {len(results)} workspace icon badges in {output_dir}")
    return results


if __name__ == "__main__":
    create_app_icon()
    create_workspace_ico_badges()
