"""Draw numbered defect boxes on the photo."""
import io

from PIL import Image, ImageDraw, ImageFont

from .schemas import Finding, label

COLOURS = {"low": "#3FA7D6", "medium": "#F2C14E", "high": "#F28C28", "critical": "#E5484D"}


def to_pixels(box: list[int] | None, width: int, height: int) -> tuple[int, int, int, int] | None:
    """Convert [ymin, xmin, ymax, xmax] on a 0-1000 scale to x0, y0, x1, y1 pixels."""
    if not box or len(box) != 4:
        return None
    y0, x0, y1, x1 = (min(max(v, 0), 1000) for v in box)
    x0, x1 = sorted((x0, x1))
    y0, y1 = sorted((y0, y1))
    if x1 == x0 or y1 == y0:
        return None
    return (x0 * width // 1000, y0 * height // 1000, x1 * width // 1000, y1 * height // 1000)


def annotate(jpeg: bytes, findings: list[Finding]) -> bytes:
    image = Image.open(io.BytesIO(jpeg)).convert("RGB")
    draw = ImageDraw.Draw(image)
    stroke = max(2, image.width // 300)
    font = ImageFont.load_default(size=max(14, image.width // 55))
    for finding in findings:
        box = to_pixels(finding.box_2d, *image.size)
        if box is None:
            continue
        colour = COLOURS[finding.severity]
        draw.rectangle(box, outline=colour, width=stroke)
        text = f"{finding.id}. {label(finding.type)}"
        x, y = box[0], max(0, box[1] - font.size - 8)
        draw.rectangle(draw.textbbox((x + 4, y + 2), text, font=font), fill=colour)
        draw.text((x + 4, y + 2), text, fill="black", font=font)
    out = io.BytesIO()
    image.save(out, "JPEG", quality=90)
    return out.getvalue()
