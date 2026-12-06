"""SDK oficial de Inter-Pay para Python (servidor). Sin dependencias.

Usa tu llave secreta (ip_live_… o ip_test_…) SOLO en tu backend.
"""

from ._http import VERSION as __version__
from .client import DEFAULT_BASE_URL, InterPay, is_final, is_paid
from .errors import APIConnectionError, APIError, InterPayError, SignatureError
from .webhook import SIGNATURE_HEADER, construct_event, sign

__all__ = [
    "InterPay", "is_paid", "is_final", "DEFAULT_BASE_URL",
    "InterPayError", "APIError", "APIConnectionError", "SignatureError",
    "construct_event", "sign", "SIGNATURE_HEADER", "__version__",
]
