"""Module containing views for wallet authorization and authentication."""

import json
import re
from hashlib import sha256
from hmac import compare_digest
from secrets import token_hex

from algosdk.encoding import is_valid_address
from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.utils.http import url_has_allowed_host_and_scheme
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from contract.network import reclaimable_addresses
from core.linking import contributor_for_address
from core.models import Contribution, Contributor, Profile
from rewards.helpers import (
    added_allocations_for_addresses,
    claim_successful_for_address,
    reclaimed_allocation_for_address,
)
from utils.constants.core import (
    ALGORAND_WALLETS,
    NETWORK_GENESIS,
    WALLET_CONNECT_DEFAULT_NETWORK,
    WALLET_CONNECT_NETWORK_OPTIONS,
    WALLET_CONNECT_NONCE_PREFIX,
)
from walletauth.models import WalletNonce
from walletauth.throttling import WalletLoginRateThrottle
from walletauth.verifiers import AlgorandSignedTxnVerifier

User = get_user_model()

#: The page's binding secret: 32 random bytes in hex.
BINDING_RE = re.compile(r"^[0-9a-f]{64}$")


def _binding_hash(value):
    """Return the SHA-256 hex digest stored for a binding secret.

    :param value: the binding secret as sent by the page
    :type value: str
    :return: str
    """
    return sha256(value.encode()).hexdigest()


def session_network(request):
    """Return the session's network, or the default when unset or unknown.

    :param request: HTTP request object
    :return: str
    """
    network = request.session.get("active_network", WALLET_CONNECT_DEFAULT_NETWORK)
    return network if network in NETWORK_GENESIS else WALLET_CONNECT_DEFAULT_NETWORK


def safe_next(request):
    """Return the request's ``next`` when it stays on this host, else None.

    :param request: HTTP request object
    :var target: requested redirect target
    :type target: str
    :return: str or None
    """
    target = request.data.get("next") or ""
    target = target.strip() if isinstance(target, str) else ""
    if target and url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return target

    return None


class WalletsAPIView(APIView):
    """Retrieve a list of supported wallets.

    :param request: HTTP request object
    :return: JSON response containing supported wallets
    """

    def get(self, request, *args, **kwargs):
        """Handle GET request to return supported wallets.

        :param request: HTTP request object
        :return: JSON list of supported wallets, each containing:
            - id (str): wallet identifier
            - name (str): user-friendly wallet name
        """
        wallets = ALGORAND_WALLETS
        return Response(wallets)


class ActiveNetworkAPIView(APIView):
    """Get or update the active network stored in the session.

    - `GET` returns the currently active network (default: `WALLET_CONNECT_DEFAULT_NETWORK`, mainnet)
    - `POST` sets a new active network

    :param request: HTTP request object
    :return: JSON response with network information or error
    """

    def get(self, request, *args, **kwargs):
        """Handle GET request to retrieve the active network.

        :param request: HTTP request object
        :return: JSON response with:
            - network (str): current active network name
        """
        return Response({"network": session_network(request)})

    def post(self, request, *args, **kwargs):
        """Handle POST request to set the active network.

        Expects JSON with:
            - network (str): network to set (must be in `WALLET_CONNECT_NETWORK_OPTIONS`)

        :param request: HTTP request object
        :return: JSON response with:
            - success (bool): True if network was updated
            - network (str): network that was set
            OR
            - error (str): message if invalid input provided
        """
        try:
            # DRF Request gives request.data. Django Request gives request.body.
            data = getattr(request, "data", None)
            if data is None:
                data = json.loads(request.body)

            network = data.get("network")

        except Exception:
            return Response({"error": "Invalid JSON"}, status=400)

        if network not in WALLET_CONNECT_NETWORK_OPTIONS:
            return Response({"error": "Invalid network"}, status=400)

        request.session["active_network"] = network
        return Response({"success": True, "network": network})


class WalletNonceAPIView(APIView):
    """Generate nonce for wallet authentication."""

    throttle_classes = [WalletLoginRateThrottle]

    def post(self, request, *args, **kwargs):
        """Create nonce linked to address.

        Expected JSON:
            - address (str)
            - binding (str): the page's secret, 64 lower-case hex characters

        :param request: HTTP request object
        :return: JSON response with:
            - nonce (str)
            - prefix (str)
        """

        try:
            data = getattr(request, "data", None)
            if data is None:
                data = json.loads(request.body.decode())

            address = data.get("address")
            binding = data.get("binding")

        except Exception:
            return Response({"error": "Invalid JSON"}, status=400)

        if not address or not is_valid_address(address):
            return Response(
                {"error": f"Invalid or missing address: {address}"}, status=400
            )

        if not isinstance(binding, str) or not BINDING_RE.match(binding):
            return Response({"error": "Invalid binding"}, status=400)

        nonce = token_hex(16)
        WalletNonce.objects.create(
            address=address, nonce=nonce, binding=_binding_hash(binding)
        )

        return Response({"nonce": nonce, "prefix": WALLET_CONNECT_NONCE_PREFIX})


class WalletVerifyAPIView(APIView):
    """Verify wallet signature and log the user in."""

    throttle_classes = [WalletLoginRateThrottle]

    def post(self, request, *args, **kwargs):
        """Verify signed transaction and authenticate the user.

        Expected JSON:
            - address (str)
            - signedTransaction (str)
            - nonce (str)
            - binding (str): the secret sent with the nonce request
            - next (str, optional): same-host redirect target

        :return: JSON { "success": bool, "redirect_url": "/" } on success
        """
        try:
            address = request.data.get("address")
            signed_transaction_base64 = request.data.get("signedTransaction")
            nonce_str = request.data.get("nonce")
            binding = request.data.get("binding")
        except Exception:
            return Response({"success": False, "error": "Invalid request"}, status=400)

        if not address or not signed_transaction_base64 or not nonce_str:
            return Response({"success": False, "error": "Missing data"}, status=400)

        if not is_valid_address(address):
            return Response(
                {"success": False, "error": f"Invalid address: {address}"}, status=400
            )

        try:
            nonce_obj = WalletNonce.objects.get(
                nonce=nonce_str, address=address, used=False
            )
        except WalletNonce.DoesNotExist:
            return Response(
                {"success": False, "error": "Nonce not found or already used"},
                status=400,
            )

        if nonce_obj.is_expired():
            return Response({"success": False, "error": "Nonce expired"}, status=400)

        if not (
            nonce_obj.binding
            and isinstance(binding, str)
            and compare_digest(nonce_obj.binding, _binding_hash(binding))
        ):
            return Response(
                {"success": False, "error": "Sign-in started on another page"},
                status=400,
            )

        verifier = AlgorandSignedTxnVerifier(session_network(request))
        if not verifier.verify(
            address=address,
            nonce=nonce_str,
            prefix=WALLET_CONNECT_NONCE_PREFIX,
            signed_b64=signed_transaction_base64,
        ):
            return Response(
                {"success": False, "error": "Invalid signed transaction"}, status=400
            )

        nonce_obj.mark_used()

        redirect_url = safe_next(request) or settings.LOGIN_REDIRECT_URL

        # Signed in already (e.g. through Discord): the address joins that profile.
        if request.user.is_authenticated:
            if not contributor_for_address(request.user, address):
                return Response(
                    {
                        "success": False,
                        "error": "This address belongs to another account",
                    },
                    status=400,
                )
            return Response({"success": True, "redirect_url": redirect_url})

        # Link or create user via Contributor
        contributor = Contributor.objects.filter(address=address).first()
        if contributor:
            profile = Profile.objects.filter(contributor=contributor).first()
            if profile:
                user = profile.user
            else:
                user = User.objects.create(username=f"{address[:5]}..{address[-5:]}")
                user.profile.contributor = contributor
                user.profile.save()
        else:
            user = User.objects.create(username=f"{address[:5]}..{address[-5:]}")
            contributor = Contributor.objects.create(
                name=user.username, address=address
            )
            user.profile.contributor = contributor
            user.profile.save()

        # Set the backend and log in the user
        user.backend = "django.contrib.auth.backends.ModelBackend"
        login(request, user)

        return Response({"success": True, "redirect_url": redirect_url})


class AddAllocationsAPIView(APIView):
    """Provide data for adding new allocations."""

    permission_classes = [IsAdminUser]

    def post(self, request, *args, **kwargs):
        """Return allocation data for the received address.

        Expected JSON:
            - address (str): Algorand wallet address

        :param request: HTTP request object
        :return: JSON response with:
            - addresses (list[str])
            - amounts (list[int])
            OR error message
        """
        try:
            data = getattr(request, "data", None)
            if data is None:
                data = json.loads(request.body.decode())

            address = data.get("address")

        except Exception:
            return Response({"error": "Invalid JSON"}, status=400)

        if not address or not is_valid_address(address):
            return Response(
                {"error": f"Invalid or missing address: {address}"}, status=400
            )

        addresses, amounts = (
            Contribution.objects.addressed_contributions_addresses_and_amounts()
        )
        allocations = {"addresses": addresses, "amounts": amounts}
        return Response(allocations)


class AllocationsSuccessfulAPIView(APIView):
    """Mark allocations as successful."""

    permission_classes = [IsAdminUser]

    def post(self, request, *args, **kwargs):
        """Update status of related issues to PROCESSED.

        Expected JSON:
            - addresses (list[str])
            - txIDs (list[str])

        :param request: HTTP request object
        :return: JSON response with:
            - success (bool)
            OR error message
        """
        try:
            data = getattr(request, "data", None)
            if data is None:
                data = json.loads(request.body.decode())

            addresses = data.get("addresses")
            txid = data.get("txIDs")

        except Exception:
            return Response({"error": "Invalid JSON"}, status=400)

        if not addresses:
            return Response({"error": "Missing addresses"}, status=400)

        added_allocations_for_addresses(request, addresses, txid)

        return Response({"success": True})


class ClaimSuccessfulAPIView(APIView):
    """Mark the signed-in user's claimed contributions as claimed."""

    permission_classes = [IsAuthenticated]

    def post(self, request, *args, **kwargs):
        """Show the claim message; issues were archived at allocation.

        Expected JSON:
            - address (str)
            - txID (str)

        :param request: HTTP request object
        :return: JSON response with:
            - success (bool)
            OR error message
        """
        try:
            data = getattr(request, "data", None)
            if data is None:
                data = json.loads(request.body.decode())

            address = data.get("address")
            txid = data.get("txID")

        except Exception:
            return Response({"error": "Invalid JSON"}, status=400)

        if not address or not is_valid_address(address):
            return Response(
                {"error": f"Invalid or missing address: {address}"}, status=400
            )

        contributor = getattr(request.user.profile, "contributor", None)
        if contributor is None or contributor.address != address:
            return Response({"error": "Not your address"}, status=403)

        claim_successful_for_address(request, address, txid)

        return Response({"success": True})


class ReclaimAllocationsAPIView(APIView):
    """Provide a list of allocations that can be reclaimed."""

    permission_classes = [IsAdminUser]

    def post(self, request, *args, **kwargs):
        """Return reclaimable allocation data.

        Expected JSON:
            - address (str)

        :param request: HTTP request object
        :return: JSON response with reclaimable allocation data
        """
        try:
            data = getattr(request, "data", None)
            if data is None:
                data = json.loads(request.body.decode())

            address = data.get("address")

        except Exception:
            return Response({"error": "Invalid JSON"}, status=400)

        if not address or not is_valid_address(address):
            return Response(
                {"error": f"Invalid or missing address: {address}"}, status=400
            )

        reclaimable_allocations = {"addresses": reclaimable_addresses()}
        return Response(reclaimable_allocations)


class ReclaimSuccessfulAPIView(APIView):
    """Mark reclaim allocation as successful."""

    permission_classes = [IsAdminUser]

    def post(self, request, *args, **kwargs):
        """Update status of related issues to PROCESSED.

        Expected JSON:
            - address (str)
            - txID (str)

        :param request: HTTP request object
        :return: JSON response with:
            - success (bool)
            OR error message
        """
        try:
            data = getattr(request, "data", None)
            if data is None:
                data = json.loads(request.body.decode())

            address = data.get("address")
            txid = data.get("txID")

        except Exception:
            return Response({"error": "Invalid JSON"}, status=400)

        if not address:
            return Response({"error": "Missing address"}, status=400)

        reclaimed_allocation_for_address(request, address, txid)

        return Response({"success": True})
