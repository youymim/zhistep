"""Course-local spending guard. Ledger entries remain in tenths of a micro-dollar."""
from decimal import Decimal, InvalidOperation
import json

from .engine import require
from .providers import MAX_OUTPUT, MODEL, TIMEOUT

CENT = 100_000
# Legacy estimates, never treated as a current quote from the provider.
DEFAULTS = {"deepseek-flash": {"input": "0.30", "output": "1.20"}}


def rates(folder):
    """USD per million tokens. A malformed override must never silently become free."""
    try:
        path = folder / "rates.json"
        if path.exists():
            if not path.is_file() or path.stat().st_size > 8192:
                return None
            table = json.loads(path.read_text(encoding="utf-8-sig"), parse_float=Decimal)
        else:
            table = DEFAULTS
        pair = {}
        for key in ("input", "output"):
            price = Decimal(str(table[MODEL][key]))
            if not price.is_finite() or not 0 < price <= 10000 or price.as_tuple().exponent < -6:
                return None
            pair[key] = format(price, "f")
        return pair
    except (OSError, ValueError, KeyError, TypeError, InvalidOperation, RecursionError):
        return None


def estimate(prices, inputs, outputs):
    # Round up once per call, preserving the pre-0.8 ledger unit.
    units = (inputs * Decimal(prices["input"]) + outputs * Decimal(prices["output"])) * 10
    return int(units.to_integral_value(rounding="ROUND_CEILING"))


def attach(run, cmd, folder):
    if run["provider"] == "deepseek":
        prices = rates(folder)
        require(prices, "未找到有效的本机费率。请核对数据目录中的 rates.json，再新建课堂。")
        run.update(prices=prices, maxOutput=cmd.maxOutput, timeout=cmd.timeout, warnAt=cmd.warnAt)


def limits(run):
    return dict(maxOutput=run.get("maxOutput", MAX_OUTPUT), timeout=run.get("timeout", TIMEOUT),
                warnAt=run.get("warnAt", 80), prices=run.get("prices", DEFAULTS.get(MODEL)))
