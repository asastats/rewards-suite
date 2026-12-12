"""Module containing the wallet sign-in proof verifier.

Ported from the ASA Stats frontend's ``walletauth/verifiers.py`` and
``crypto.py``, Ed25519 and Falcon-1024 (docs/logbook.md).
"""

import base64
import logging

from algosdk.encoding import address_from_pq_sig, msgpack_decode
from algosdk.error import AlgodHTTPError
from algosdk.transaction import PQSignedTransaction, SignedTransaction
from algosdk.v2client.algod import AlgodClient

from contract.helpers import environment_variables
from utils.constants.core import NETWORK_GENESIS
from utils.helpers import verify_signed_transaction

logger = logging.getLogger(__name__)

#: Upper bound on the base64 signed-transaction payload (~5 KiB for Falcon-1024).
MAX_SIGNED_TXN_B64_LENGTH = 16384

#: Falcon-1024 public key size and deterministic signature ceiling (Algorand's deterministic.h).
FALCON_PUBLIC_KEY_SIZE = 1793
FALCON_DET1024_SIG_MAXSIZE = 1423


def _short(address):
    """Return a log-safe truncation of an address.

    :param address: address to truncate for logging
    :type address: str
    :return: truncated ``AAAAA..ZZZZZ`` form, or the input unchanged when short
    :rtype: str
    """
    return (
        f"{address[:5]}..{address[-5:]}" if address and len(address) > 10 else address
    )


def algod_for_network(network):
    """Return an algod client for ``network`` from the contract's environment.

    :param network: network name (e.g. ``"mainnet"``)
    :type network: str
    :var env: environment variables collection
    :type env: dict
    :return: :class:`AlgodClient`
    """
    env = environment_variables()
    return AlgodClient(
        env.get(f"algod_token_{network}"), env.get(f"algod_address_{network}")
    )


class AlgorandSignedTxnVerifier:
    """Verify a signed 0-ALGO self-payment carrying the nonce in its note.

    Rekeyed accounts are accepted only when algod confirms the sender's
    ``auth-addr`` is the claimed authorizing address.
    """

    def __init__(self, network, algod_factory=algod_for_network):
        """Pin the verifier to ``network``.

        :param network: network the transaction must belong to
        :type network: str
        :param algod_factory: callable taking a network name and returning an
            algod client, used only to confirm rekey claims
        :type algod_factory: collections.abc.Callable
        """
        self.network = network
        self.expected_genesis_id, self.expected_genesis_hash = NETWORK_GENESIS[network]
        self.algod_factory = algod_factory

    def verify(self, *, address, nonce, prefix, signed_b64):
        """Return True when ``signed_b64`` proves control of ``address``.

        :param address: address the user signs in with
        :type address: str
        :param nonce: server-issued single-use challenge
        :type nonce: str
        :param prefix: domain-scoped nonce prefix
        :type prefix: str
        :param signed_b64: base64 msgpack of the signed transaction
        :type signed_b64: str
        :var stxn: decoded signed transaction
        :type stxn: :class:`algosdk.transaction.SignedTransaction`
        :var txn: the inner transaction
        :type txn: :class:`algosdk.transaction.Transaction`
        :return: Boolean
        """
        if not isinstance(signed_b64, str) or not signed_b64:
            return False
        if len(signed_b64) > MAX_SIGNED_TXN_B64_LENGTH:
            logger.warning("walletauth: oversized signedTransaction rejected")
            return False

        try:
            stxn = msgpack_decode(signed_b64)
        except Exception:  # noqa: BLE001 - any decode failure is a rejected proof
            logger.warning("walletauth: undecodable signed transaction")
            return False

        if not isinstance(stxn, (SignedTransaction, PQSignedTransaction)):
            logger.warning(
                "walletauth: unsupported signed transaction class %s",
                type(stxn).__name__,
            )
            return False

        txn = stxn.transaction
        if not self._shape_ok(txn) or txn.sender != address:
            logger.warning(
                "walletauth: wrong transaction shape for %s", _short(address)
            )
            return False
        if not self._note_ok(txn, prefix, nonce):
            logger.warning("walletauth: note mismatch for %s", _short(address))
            return False
        if not self._network_ok(txn):
            logger.warning("walletauth: genesis mismatch for %s", _short(address))
            return False
        if isinstance(stxn, PQSignedTransaction):
            accepted = self._pq_signature_ok(stxn)
        else:
            accepted = self._signature_ok(stxn)
        if not accepted:
            logger.warning("walletauth: signature rejected for %s", _short(address))
            return False

        return True

    @staticmethod
    def _shape_ok(txn):
        """Require a lone 0-amount self-payment that cannot close or rekey.

        :param txn: transaction to inspect
        :type txn: :class:`algosdk.transaction.Transaction`
        :return: Boolean
        """
        sender = getattr(txn, "sender", None)
        return (
            getattr(txn, "type", None) == "pay"
            and getattr(txn, "amt", 0) == 0
            and bool(sender)
            and getattr(txn, "receiver", None) == sender
            and not getattr(txn, "close_remainder_to", None)
            and not getattr(txn, "rekey_to", None)
            and not getattr(txn, "group", None)
        )

    @staticmethod
    def _note_ok(txn, prefix, nonce):
        """Require the note to equal exactly ``prefix + nonce``.

        :param txn: transaction whose note is checked
        :type txn: :class:`algosdk.transaction.Transaction`
        :param prefix: domain-scoped nonce prefix
        :type prefix: str
        :param nonce: server-issued challenge
        :type nonce: str
        :return: Boolean
        """
        return txn.note == f"{prefix}{nonce}".encode()

    def _network_ok(self, txn):
        """Pin the transaction to the verifier's network.

        :param txn: transaction whose genesis id/hash are checked
        :type txn: :class:`algosdk.transaction.Transaction`
        :var gh: transaction genesis hash normalized to a base64 str
        :type gh: str
        :return: Boolean
        """
        if txn.genesis_id != self.expected_genesis_id:
            return False
        gh = txn.genesis_hash or b""
        # algosdk 2.x keeps genesis_hash as a base64 str; normalize raw bytes.
        if isinstance(gh, (bytes, bytearray)):
            gh = base64.b64encode(gh).decode()
        return gh == self.expected_genesis_hash

    def _signature_ok(self, stxn):
        """Verify the signature, confirming any claimed rekey on-chain first.

        :param stxn: signed transaction to check
        :type stxn: :class:`algosdk.transaction.SignedTransaction`
        :var auth: authorizing (rekey) address claimed by the transaction, if any
        :type auth: str | None
        :var sender: transaction sender address
        :type sender: str
        :return: Boolean
        """
        auth = stxn.authorizing_address
        sender = stxn.transaction.sender
        if auth is not None and auth != sender:
            if not self._rekey_confirmed(sender, auth):
                logger.warning(
                    "walletauth: unconfirmed rekey claim, sender=%s", _short(sender)
                )
                return False
        return verify_signed_transaction(stxn)

    def _pq_signature_ok(self, stxn):
        """Verify a Falcon-1024 (``pqsig``) signature through the node.

        The key must derive the sender's address, or the authorizing address of
        a rekey confirmed on-chain. The signature itself is checked by algod's
        simulate: HTTP 200 means every signature verified (docs/logbook.md).

        :param stxn: post-quantum signed transaction to check
        :type stxn: :class:`algosdk.transaction.PQSignedTransaction`
        :var derived: address derived from the ``pqsig`` public key
        :type derived: str
        :var auth: authorizing (rekey) address claimed by the transaction, if any
        :type auth: str | None
        :return: Boolean
        """
        if not self._pq_shape_ok(stxn.pqsig):
            return False
        try:
            derived = address_from_pq_sig(stxn.pqsig)
        except Exception:  # noqa: BLE001 - an underivable key is a rejected proof
            return False

        sender = stxn.transaction.sender
        auth = getattr(stxn, "authorizing_address", None)
        if auth is not None and auth != sender:
            if derived != auth or not self._rekey_confirmed(sender, auth):
                return False
        elif derived != sender:
            return False

        try:
            self.algod_factory(self.network).simulate_raw_transactions([stxn])
        except AlgodHTTPError as error:
            logger.warning("walletauth: node refused the PQ signature: %s", error)
            return False
        except Exception:  # noqa: BLE001 - an unreachable node is not a pass
            logger.exception("walletauth: no node to verify the PQ signature")
            return False

        return True

    @staticmethod
    def _pq_shape_ok(pqsig):
        """Require Falcon-1024 (``f1``) material of the right sizes.

        :param pqsig: the transaction's post-quantum signature envelope
        :type pqsig: :class:`algosdk.transaction.PQSig`
        :var scheme: signature scheme identifier
        :type scheme: bytes
        :return: Boolean
        """
        scheme = getattr(pqsig, "scheme", b"")
        if isinstance(scheme, str):
            scheme = scheme.encode("ascii")
        salt = getattr(pqsig, "salt", None)
        public_key = getattr(pqsig, "public_key", None)
        signature = getattr(pqsig, "signature", None)
        return (
            scheme == b"f1"
            and isinstance(salt, int)
            and 0 <= salt <= 255
            and isinstance(public_key, (bytes, bytearray))
            and len(public_key) == FALCON_PUBLIC_KEY_SIZE
            and isinstance(signature, (bytes, bytearray))
            and 64 <= len(signature) <= FALCON_DET1024_SIG_MAXSIZE
        )

    def _rekey_confirmed(self, address, auth_address):
        """Return True only if ``address`` is on-chain rekeyed to ``auth_address``.

        :param address: account whose signing authority is in question
        :type address: str
        :param auth_address: authorizing address claimed by the signed txn
        :type auth_address: str
        :var info: algod account information for ``address``
        :type info: dict
        :return: Boolean
        """
        try:
            info = self.algod_factory(self.network).account_info(address)
        except Exception:  # noqa: BLE001 - treat any lookup failure as unconfirmed
            logger.exception("walletauth: algod account_info failed")
            return False
        return info.get("auth-addr") == auth_address
