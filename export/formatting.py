"""全站收盤價顯示，保留輸入精度；百分比與試算價另依各欄規則。"""
from decimal import Decimal, InvalidOperation


def format_price(value) -> str:
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return "—"
    if not number.is_finite():
        return "—"
    if not number:
        return "0"
    s = format(number, ",f")
    return s.rstrip("0").rstrip(".") if "." in s else s


PRICE_JS = """
function fmtPrice(value) {
  if (value == null || value === '' || !Number.isFinite(Number(value))) return '—';
  return Number(value).toLocaleString('en-US', {maximumFractionDigits:20});
}
"""
