"""Optional system tray icon (pystray). Returns None when unavailable."""
from __future__ import annotations

from typing import Callable, Optional


def create_tray_icon(on_show: Callable[[], None], on_quit: Callable[[], None]):
    """Build a tray icon with "창 열기" / "종료" items, or None."""
    try:
        import pystray
        from PIL import Image, ImageDraw
    except Exception:
        return None
    try:
        image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((2, 2, 62, 62), radius=14, fill=(37, 99, 235, 255))
        draw.rounded_rectangle((21, 10, 43, 54), radius=6, fill=(255, 255, 255, 255))
        draw.rectangle((27, 17, 37, 20), fill=(37, 99, 235, 255))
        draw.ellipse((28, 30, 36, 38), fill=(37, 99, 235, 255))
        draw.ellipse((28, 43, 36, 51), fill=(37, 99, 235, 255))
        menu = pystray.Menu(
            pystray.MenuItem("창 열기", lambda icon, item: on_show(), default=True),
            pystray.MenuItem("종료", lambda icon, item: on_quit()),
        )
        return pystray.Icon("btremote", image, "BT Remote Server", menu)
    except Exception:
        return None
