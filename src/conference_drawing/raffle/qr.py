"""QR codes as inline SVG, for the flyer and the booth page."""

import segno


def qr_svg(url: str) -> str:
    """An SVG code for `url` that CSS can size freely.

    It carries a viewBox, not a fixed size, so the whole code scales, quiet
    zone included; a fixed 410px code in a 3.4in box was cropped.
    """
    return segno.make(url, error="m").svg_inline(omitsize=True)
