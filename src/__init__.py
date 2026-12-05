"""High-Precision Bond Pricing Engine."""

import decimal
from decimal import ROUND_HALF_EVEN

decimal.getcontext().prec = 28
decimal.getcontext().rounding = ROUND_HALF_EVEN
