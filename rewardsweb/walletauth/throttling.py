"""Module containing throttling for walletauth app's views."""

from django.core.exceptions import ImproperlyConfigured
from rest_framework.throttling import AnonRateThrottle


class WalletLoginRateThrottle(AnonRateThrottle):
    """Per-IP throttle for the wallet nonce and verify endpoints.

    The rate is ``REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["walletauth-login"]``;
    the throttle is inert while that scope is unset.

    :var WalletLoginRateThrottle.scope: throttle scope key for the rate lookup
    :type WalletLoginRateThrottle.scope: str
    """

    scope = "walletauth-login"

    def get_rate(self):
        """Return the configured rate, or ``None`` when the scope is unset.

        :return: rate string such as ``"10/min"``, or None
        :rtype: str | None
        """
        try:
            return super().get_rate()
        except ImproperlyConfigured:
            return None
