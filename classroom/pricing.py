"""Informational estimates only. One unit is 10^-8 CNY. Legacy reservations are ignored."""
from datetime import date
from decimal import Decimal
from .providers import MAX_OUTPUT, MODEL, TIMEOUT


UNIT = 100_000_000
# https://api-docs.deepseek.com/zh-cn/quick_start/pricing/
# CNY / 1M tokens. Keep both tariffs: server billing time and holidays
# cannot be determined reliably from the local PC clock.
FLASH = dict(currency="CNY", checked="2026-12-30", expires="2027-03-30",
             idle=dict(hit="0.02", input="1", output="4"),
             peak=dict(hit="0.04", input="2", output="8"))


def rates(folder):
    # Old rates.json overrides were unverified USD estimates. Never relabel
    # one of those as CNY, silently override it or block an otherwise valid call.
    try:
        if (folder / "rates.json").exists() or MODEL != "deepseek-flash":
            return None
    except OSError:
        return None
    if date.today().isoformat() <= FLASH["expires"]:
        return FLASH
    return None


def estimate(prices, tokens, hits):
    if not prices or not tokens or None in tokens:
        return None, None
    inputs, outputs = tokens

    def amount(row, cached):
        total = (cached * Decimal(row["hit"]) + (inputs - cached) * Decimal(row["input"])
                 + outputs * Decimal(row["output"]))
        return int(total * (UNIT // 1_000_000))

    # No cache breakdown means a wider range, not a claim that no cache was hit.
    return (amount(prices["idle"], inputs if hits is None else hits),
            amount(prices["peak"], 0 if hits is None else hits))


def attach(run, cmd, folder):
    if run["provider"] == "deepseek":
        run.update(maxOutput=cmd.maxOutput, timeout=cmd.timeout)


def limits(run):
    return dict(maxOutput=run.get("maxOutput", MAX_OUTPUT), timeout=run.get("timeout", TIMEOUT))
