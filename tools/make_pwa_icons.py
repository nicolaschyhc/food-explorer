"""
用 logo 原檔產生 PWA 主畫面圖示（static/icons/ 裡的四張圖）。

圖示有三層，從下到上：
  1. 橘色底（BG_COLOR）
  2. 米黃色圓角框（BOX_COLOR，跟舊圖示的米黃色圓一樣）
  3. 黑色手寫字（從 logo 裡取出來，去掉原本的底色）

用法：python tools/make_pwa_icons.py
換了 logo、想改顏色或框的大小，改下面的設定後重跑一次，再把 static/sw.js 的 VERSION 加 1。

小知識：
- "any" 圖示：照原樣顯示，可以滿版。
- "maskable" 圖示：Android 會把它裁成圓形、圓角方形等形狀，
  只有中間直徑 80% 的圓一定看得到（安全區），所以整個框要縮小，讓框的四個角都在安全區內。
"""
import math
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
LOGO = ROOT / "assets" / "NTHU EAT 改版設計 (3)" / "Logo 商標.png"  # 512×512 的原檔
OUT = ROOT / "static" / "icons"

BG_COLOR = "#FF896E"   # 最底層：網站主色橘（跟 manifest.webmanifest 的 theme_color 一樣）
INK_COLOR = "#000000"  # 字的顏色
BOX_COLOR = "#FAF3C8"  # 中間層：米黃色框（舊圖示圓形的顏色）
BOX_RATIO = 0.90       # 框的邊長，以「字跟原 logo 一樣大」時來算（框要大到包住字，不要再改小）
GROUP_SCALE = 0.90     # 框＋字一起縮放的比例：調小框就變小、橘邊變寬（字也會一起縮小）
CORNER_RATIO = 0.18    # 圓角半徑佔框邊長的比例：0 是直角、0.5 會變成圓形
SAFE_RADIUS = 0.40     # maskable 安全區的半徑（佔圖示邊長）


def extract_ink(logo):
    """把 logo 的米白底去掉，只留下字，回傳「透明底＋字」的圖。

    做法：把圖轉成灰階，越黑的地方越不透明、越接近底色的地方越透明。
    這樣字的邊緣會是半透明，疊到別的顏色上不會有白邊。
    """
    gray = logo.convert("L")                 # 灰階：0 是黑、255 是白
    paper = gray.getpixel((0, 0))            # 左上角的顏色當作底色的亮度
    # 底色亮度以上 → 完全透明（0）；全黑 → 完全不透明（255）
    alpha = gray.point(lambda v: max(0, min(255, round((paper - v) * 255 / paper))))
    ink = Image.new("RGBA", logo.size, INK_COLOR)
    ink.putalpha(alpha)
    return ink


def rounded_box(size, box_size, color):
    """畫一張透明底、正中間有圓角方框的圖。

    直接用 PIL 畫圓角，邊緣會有鋸齒；所以先放大 4 倍畫，再縮回來，邊緣就會平滑
    （這個技巧叫「超取樣」）。
    """
    scale = 4
    big = Image.new("RGBA", (size * scale, size * scale), (0, 0, 0, 0))
    left = (size - box_size) / 2 * scale
    right = left + box_size * scale
    radius = box_size * CORNER_RATIO * scale
    ImageDraw.Draw(big).rounded_rectangle([left, left, right, right], radius=radius, fill=color)
    return big.resize((size, size), Image.LANCZOS)


def make_icon(ink, size, scale):
    """做一張 size×size 的圖示。scale 是整組（框＋字）的縮放：1.0 = 字跟原 logo 一樣大。"""
    canvas = Image.new("RGBA", (size, size), BG_COLOR)

    box = rounded_box(size, size * BOX_RATIO * scale, BOX_COLOR)
    canvas.alpha_composite(box)

    inner = round(size * scale)
    # LANCZOS 是放大縮小時比較清楚的演算法
    text = ink.resize((inner, inner), Image.LANCZOS)
    offset = (size - inner) // 2
    canvas.alpha_composite(text, (offset, offset))
    return canvas.convert("RGB")


def maskable_scale():
    """算出 maskable 圖示要縮多小，框的圓角才會剛好在安全區裡。

    框的一半邊長 h、圓角半徑 r，離中心最遠的點在圓角的弧上，
    距離是 √2 ×(h − r) + r。讓它等於安全區半徑，就能算出縮放比例。
    """
    h = BOX_RATIO / 2
    r = BOX_RATIO * CORNER_RATIO
    farthest = math.sqrt(2) * (h - r) + r
    # 如果 GROUP_SCALE 本來就比較小，就用 GROUP_SCALE，兩種圖示看起來才一樣大
    return min(GROUP_SCALE, SAFE_RADIUS / farthest)


def main():
    logo_rgb = Image.open(LOGO).convert("RGB")
    ink = extract_ink(logo_rgb)
    targets = [
        ("icon-192.png", 192, GROUP_SCALE),
        ("icon-512.png", 512, GROUP_SCALE),
        ("maskable-512.png", 512, maskable_scale()),  # 整組縮小放進安全區
        ("apple-touch-icon.png", 180, GROUP_SCALE),   # iPhone 會自己再裁圓角
    ]
    for name, size, scale in targets:
        make_icon(ink, size, scale).save(OUT / name, optimize=True)
        print(f"已產生 static/icons/{name}（{size}×{size}，縮放 {scale:.2f}）")


if __name__ == "__main__":
    main()
