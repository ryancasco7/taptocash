"""Integer reward unit <-> Philippine Peso (PHP) formatting utilities.

1 internal reward unit = ₱0.0001
10,000 internal reward units = ₱1.00
"""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from app.constants import PHP_SYMBOL, UNITS_PER_PHP


def units_to_decimal(units: int) -> Decimal:
    """Convert integer reward units to a Decimal PHP amount (4 decimal places)."""
    if units is None:
        return Decimal("0.0000")
    return (Decimal(int(units)) / Decimal(UNITS_PER_PHP)).quantize(Decimal("0.0001"))


def format_php(units: int, decimals: int = 2, include_symbol: bool = True) -> str:
    """Format integer reward units as a Philippine Peso string.

    Uses 4 decimals automatically when value has sub-centavo precision and decimals=4,
    otherwise displays the requested number of decimals.
    """
    value = units_to_decimal(units)
    quant = Decimal("10") ** (-decimals)
    formatted = f"{value.quantize(quant, rounding=ROUND_HALF_UP):,.{decimals}f}"
    return f"{PHP_SYMBOL}{formatted}" if include_symbol else formatted


def format_php_exact(units: int, include_symbol: bool = True) -> str:
    """Format integer reward units showing exact ₱0.0001 precision."""
    return format_php(units, decimals=4, include_symbol=include_symbol)


def php_to_units(amount: str | int | float | Decimal) -> int:
    """Safely parse a PHP amount string/number into integer reward units."""
    try:
        dec = Decimal(str(amount).replace(",", "").replace(PHP_SYMBOL, "").strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Invalid PHP amount: {amount}") from exc
    if dec < 0:
        raise ValueError("Amount cannot be negative.")
    units = (dec * Decimal(UNITS_PER_PHP)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(units)
