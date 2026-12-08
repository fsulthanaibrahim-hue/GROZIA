"""A fake camera feed for Chromium (--use-file-for-fake-video-capture): an MJPEG of a GROZIA product QR code
(grozia:product:3 = Brown Bread in the seeded test DB), so the browser tests exercise real camera decoding.
Made on demand in out/ (not kept in Git). Needs qrcode and Pillow in the browser-test venv (see README.md)."""
import io
from pathlib import Path

VIDEO = Path(__file__).resolve().parent / "out" / "qr_bread.mjpeg"


def qr_video() -> Path:
    if not VIDEO.exists():
        import qrcode
        from PIL import Image

        qr = qrcode.make("grozia:product:3", box_size=10, border=4).convert("RGB").resize((360, 360))
        frame = Image.new("RGB", (640, 480), "white")
        frame.paste(qr, ((640 - 360) // 2, (480 - 360) // 2))
        buf = io.BytesIO()
        frame.save(buf, "JPEG", quality=90)
        VIDEO.parent.mkdir(parents=True, exist_ok=True)
        VIDEO.write_bytes(buf.getvalue() * 30)  # MJPEG: JPEG frames back to back
    return VIDEO


if __name__ == "__main__":
    print(qr_video())
