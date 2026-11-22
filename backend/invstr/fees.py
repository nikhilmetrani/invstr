"""FX conversion fee: a percentage of the CAD side, or a fixed CAD amount per conversion."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy.orm import Session

from invstr.accounts import account_settings
from invstr.money import cash


@dataclass(frozen=True)
class FxFee:
    kind: str  # PCT|FIXED
    value: Decimal


def fx_fee_of(s: Session, account_id: int) -> FxFee:
    a = account_settings(s, account_id)
    return FxFee(a.fx_fee_kind, a.fx_fee_value)


def fee_cad(fee: FxFee, cad_amount: Decimal) -> Decimal:
    if fee.kind == "FIXED":
        return cash(fee.value) if cad_amount > 0 else Decimal("0.00")
    return cash(cad_amount * fee.value / 100)


def cad_needed_for_usd(usd: Decimal, rate: Decimal, fee: FxFee) -> Decimal:
    """CAD debited to obtain `usd`: the CAD side plus the fee, rounded as convert() does."""
    cad_amt = cash(usd * rate)
    return cad_amt + fee_cad(fee, cad_amt)
