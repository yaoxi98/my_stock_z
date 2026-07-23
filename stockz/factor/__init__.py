from stockz.factor.base import BaseFactor
from stockz.factor.registry import FactorRegistry
from stockz.factor.validator import FactorValidator, FactorReport

# Trigger auto-registration of built-in factors
import stockz.factor.library  # noqa: F401
