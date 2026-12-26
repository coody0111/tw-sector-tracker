"""台股普通股跳動單位與漲停價（規格 §3）。ETF 規則不同，不適用。"""
import math

_TICKS = [(10, 0.01), (50, 0.05), (100, 0.1), (500, 0.5), (1000, 1.0)]


def tick_size(price: float) -> float:
    for upper, tick in _TICKS:
        if price < upper:
            return tick
    return 5.0


def limit_up_price(ref: float) -> float:
    """參考價 × 1.10，無條件捨去到「該價位」的跳動單位。"""
    raw = ref * 1.10
    tick = tick_size(raw)
    return round(math.floor(raw / tick + 1e-9) * tick, 2)


def limit_down_price(ref: float) -> float:
    """參考價 × 0.90，無條件進位到「該價位」的跳動單位。"""
    raw = ref * 0.90
    tick = tick_size(raw)
    return round(math.ceil(raw / tick - 1e-9) * tick, 2)


def tick_down(price: float) -> float | None:
    """往下一檔。剛好在級距交界時用下面那級的跳動單位（50 → 49.95）；不在檔位上就取下方最近一檔。"""
    tick = tick_size(price - 1e-9)
    out = round((math.ceil(price / tick - 1e-6) - 1) * tick, 2)
    return out if out > 0 else None


def round_tick(price: float, up: bool) -> float:
    """取到跳動單位；換算除權息後的價位用。"""
    tick = tick_size(price)
    steps = price / tick
    return round((math.ceil(steps - 1e-6) if up else math.floor(steps + 1e-6)) * tick, 2)
