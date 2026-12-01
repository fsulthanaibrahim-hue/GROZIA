"""Units of measurement for products. Every quantity of a product - stock, reorder level, deliveries, batches, sales,
returns - is a whole number of that product's unit, so quantities of different units are never added together.

A product's unit names what one counted unit is: Rice in "kg" with stock 5 means 5 kg (sold by the kilogram).
"""


# code -> (one, many)
UNITS: dict[str, tuple[str, str]] = {
    "piece": ("piece", "pieces"),
    "pack": ("pack", "packs"),
    "box": ("box", "boxes"),
    "kg": ("kg", "kg"),
    "g": ("g", "g"),
    "litre": ("litre", "litres"),
    "ml": ("ml", "ml"),
    "bottle": ("bottle", "bottles"),
    "packet": ("packet", "packets"),
    "dozen": ("dozen", "dozen"),
}


DEFAULT_UNIT = "piece"


UNIT_CODES = tuple(UNITS)


def unit_word(unit: str | None, n: int | float = 2) -> str:
    one, many = UNITS.get(unit or DEFAULT_UNIT, UNITS[DEFAULT_UNIT])
    return one if n == 1 else many


def qty_text(n: int | None, unit: str | None) -> str:
    """'8 packs', '1 pack', '5 kg', '2 litres'. None (never counted) stays a plain dash for the caller to handle."""
    if n is None:
        return "-"
    return f"{n:,} {unit_word(unit, n)}"
