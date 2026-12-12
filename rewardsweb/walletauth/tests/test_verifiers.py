"""Testing module for walletauth app's sign-in proof verifier."""

import base64
import os
from unittest import mock

import pytest
from algosdk import encoding
from algosdk.account import generate_account
from algosdk.error import AlgodHTTPError
from algosdk.transaction import (
    LogicSigAccount,
    LogicSigTransaction,
    PaymentTxn,
    PQSig,
    PQSignedTransaction,
    SuggestedParams,
)

from utils.constants.core import NETWORK_GENESIS
from walletauth.verifiers import (
    MAX_SIGNED_TXN_B64_LENGTH,
    AlgorandSignedTxnVerifier,
    _short,
    algod_for_network,
)

PREFIX = "Login to Rewards Suite website: "
NONCE = "a1" * 16
NOTE = f"{PREFIX}{NONCE}".encode()


def _txn(address, network="testnet", **overrides):
    genesis_id, genesis_hash = NETWORK_GENESIS[network]
    sp = SuggestedParams(
        fee=1000, first=1, last=1000, gh=genesis_hash, gen=genesis_id, flat_fee=True
    )
    kwargs = {"sender": address, "sp": sp, "receiver": address, "amt": 0, "note": NOTE}
    kwargs.update(overrides)
    return PaymentTxn(**kwargs)


def _signed(private_key, txn):
    return encoding.msgpack_encode(txn.sign(private_key))


@pytest.fixture
def account():
    return generate_account()


@pytest.fixture
def verifier():
    return AlgorandSignedTxnVerifier("testnet", algod_factory=mock.MagicMock())


def _verify(verifier, address, signed_b64, nonce=NONCE):
    return verifier.verify(
        address=address, nonce=nonce, prefix=PREFIX, signed_b64=signed_b64
    )


class TestAlgorandSignedTxnVerifier:
    """Test suite for AlgorandSignedTxnVerifier."""

    def test_walletauth_verifier_accepts_own_key_proof(self, verifier, account):
        private_key, address = account
        assert _verify(verifier, address, _signed(private_key, _txn(address)))

    def test_walletauth_verifier_pins_network(self, account):
        private_key, address = account
        mainnet = AlgorandSignedTxnVerifier("mainnet")
        assert not _verify(mainnet, address, _signed(private_key, _txn(address)))
        assert _verify(mainnet, address, _signed(private_key, _txn(address, "mainnet")))

    def test_walletauth_verifier_rejects_right_id_wrong_hash(self, verifier, account):
        private_key, address = account
        txn = _txn(address)
        txn.genesis_hash = NETWORK_GENESIS["mainnet"][1]
        assert not _verify(verifier, address, _signed(private_key, txn))

    def test_walletauth_verifier_normalizes_raw_genesis_hash(self, verifier, account):
        txn = _txn(account[1])
        txn.genesis_hash = base64.b64decode(NETWORK_GENESIS["testnet"][1])
        assert verifier._network_ok(txn)

    def test_walletauth_verifier_rejects_missing_genesis_hash(self, verifier, account):
        txn = _txn(account[1])
        txn.genesis_hash = None
        assert not verifier._network_ok(txn)

    def test_walletauth_verifier_rejects_another_claimed_address(
        self, verifier, account
    ):
        private_key, address = account
        _, other = generate_account()
        assert not _verify(verifier, other, _signed(private_key, _txn(address)))

    def test_walletauth_verifier_rejects_wrong_nonce(self, verifier, account):
        private_key, address = account
        signed = _signed(private_key, _txn(address))
        assert not _verify(verifier, address, signed, nonce="b2" * 16)

    def test_walletauth_verifier_rejects_note_with_trailing_bytes(
        self, verifier, account
    ):
        private_key, address = account
        signed = _signed(private_key, _txn(address, note=NOTE + b"x"))
        assert not _verify(verifier, address, signed)

    @pytest.mark.parametrize(
        "overrides",
        [
            {"amt": 1},
            {"close_remainder_to": "receiver"},
            {"rekey_to": "receiver"},
            {"receiver": "receiver"},
        ],
    )
    def test_walletauth_verifier_rejects_wrong_shape(
        self, verifier, account, overrides
    ):
        private_key, address = account
        _, other = generate_account()
        overrides = {k: (other if v == "receiver" else v) for k, v in overrides.items()}
        signed = _signed(private_key, _txn(address, **overrides))
        assert not _verify(verifier, address, signed)

    def test_walletauth_verifier_rejects_grouped_transaction(self, verifier, account):
        private_key, address = account
        txn = _txn(address)
        txn.group = b"\x01" * 32
        assert not _verify(verifier, address, _signed(private_key, txn))

    def test_walletauth_verifier_rejects_bad_signature(self, verifier, account):
        private_key, address = account
        other_key, _ = generate_account()
        stxn = _txn(address).sign(other_key)
        assert not _verify(verifier, address, encoding.msgpack_encode(stxn))

    def test_walletauth_verifier_accepts_confirmed_rekey(self, account):
        _, address = account
        auth_key, auth_address = generate_account()
        algod = mock.MagicMock()
        algod.account_info.return_value = {"auth-addr": auth_address}
        verifier = AlgorandSignedTxnVerifier("testnet", algod_factory=lambda n: algod)
        stxn = _txn(address).sign(auth_key)
        stxn.authorizing_address = auth_address

        assert _verify(verifier, address, encoding.msgpack_encode(stxn))
        algod.account_info.assert_called_once_with(address)

    @pytest.mark.parametrize("auth_addr", [None, "OTHER"])
    def test_walletauth_verifier_rejects_unconfirmed_rekey(self, account, auth_addr):
        _, address = account
        auth_key, auth_address = generate_account()
        algod = mock.MagicMock()
        algod.account_info.return_value = (
            {} if auth_addr is None else {"auth-addr": auth_addr}
        )
        verifier = AlgorandSignedTxnVerifier("testnet", algod_factory=lambda n: algod)
        stxn = _txn(address).sign(auth_key)
        stxn.authorizing_address = auth_address

        assert not _verify(verifier, address, encoding.msgpack_encode(stxn))

    def test_walletauth_verifier_rejects_rekey_when_algod_fails(self, account):
        _, address = account
        auth_key, auth_address = generate_account()
        algod = mock.MagicMock()
        algod.account_info.side_effect = Exception("down")
        verifier = AlgorandSignedTxnVerifier("testnet", algod_factory=lambda n: algod)
        stxn = _txn(address).sign(auth_key)
        stxn.authorizing_address = auth_address

        assert not _verify(verifier, address, encoding.msgpack_encode(stxn))

    def test_walletauth_verifier_asks_algod_of_its_own_network(self, account):
        _, address = account
        auth_key, auth_address = generate_account()
        factory = mock.MagicMock()
        factory.return_value.account_info.return_value = {"auth-addr": auth_address}
        verifier = AlgorandSignedTxnVerifier("mainnet", algod_factory=factory)
        stxn = _txn(address, "mainnet").sign(auth_key)
        stxn.authorizing_address = auth_address

        assert _verify(verifier, address, encoding.msgpack_encode(stxn))
        factory.assert_called_once_with("mainnet")

    @pytest.mark.parametrize("signed_b64", [None, "", 123, ["x"]])
    def test_walletauth_verifier_rejects_missing_payload(
        self, verifier, account, signed_b64
    ):
        assert not _verify(verifier, account[1], signed_b64)

    def test_walletauth_verifier_rejects_oversized_payload(self, verifier, account):
        assert not _verify(verifier, account[1], "A" * (MAX_SIGNED_TXN_B64_LENGTH + 1))

    def test_walletauth_verifier_rejects_undecodable_payload(self, verifier, account):
        assert not _verify(verifier, account[1], "not base64 msgpack!")

    def test_walletauth_verifier_rejects_unsigned_transaction(self, verifier, account):
        _, address = account
        assert not _verify(verifier, address, encoding.msgpack_encode(_txn(address)))

    def test_walletauth_verifier_rejects_logicsig_transaction(self, verifier, account):
        _, address = account
        lsig = LogicSigAccount(b"\x01\x20\x01\x01\x22")  # int 1
        lstx = LogicSigTransaction(_txn(lsig.address()), lsig)
        assert not _verify(verifier, lsig.address(), encoding.msgpack_encode(lstx))

    def test_walletauth_verifier_rejects_unknown_network(self):
        with pytest.raises(KeyError):
            AlgorandSignedTxnVerifier("betanet")


class TestVerifierHelpers:
    """Test suite for the verifier module's helpers."""

    def test_walletauth_short(self):
        assert _short("ABCDEFGHIJKLMNOP") == "ABCDE..LMNOP"
        assert _short("SHORT") == "SHORT"
        assert _short("") == ""

    def test_walletauth_algod_for_network(self, mocker):
        mocker.patch(
            "walletauth.verifiers.environment_variables",
            return_value={
                "algod_token_mainnet": "token",
                "algod_address_mainnet": "https://node.example",
            },
        )
        client = mocker.patch("walletauth.verifiers.AlgodClient")

        assert algod_for_network("mainnet") == client.return_value
        client.assert_called_once_with("token", "https://node.example")


def _pq_stxn(pk=None, sender=None, authorizing_address=None, network="testnet", **sig):
    """A ``pqsig`` transaction with correctly shaped, meaningless material.

    Validity is the node's call (simulate), which the tests fake.
    """
    pk = pk if pk is not None else os.urandom(1793)
    derived, salt = encoding.address_from_pq_key(b"f1", pk)
    fields = {
        "scheme": b"f1",
        "salt": salt,
        "public_key": pk,
        "signature": os.urandom(1230),
    }
    fields.update(sig)
    txn = _txn(sender or derived, network)
    pqsig = PQSig(
        fields["scheme"], fields["salt"], fields["public_key"], fields["signature"]
    )
    return PQSignedTransaction(txn, pqsig, authorizing_address=authorizing_address)


def _node(auth_addr=None, valid=True, reachable=True):
    client = mock.MagicMock()
    client.account_info.return_value = {"auth-addr": auth_addr} if auth_addr else {}
    if not reachable:
        client.simulate_raw_transactions.side_effect = ConnectionError("down")
    elif not valid:
        client.simulate_raw_transactions.side_effect = AlgodHTTPError(
            "At least one signature didn't pass verification"
        )
    return client


class TestAlgorandSignedTxnVerifierPostQuantum:
    """Test suite for Falcon-1024 (post-quantum) sign-in proofs."""

    def _verifier(self, node, network="testnet"):
        return AlgorandSignedTxnVerifier(network, algod_factory=lambda n: node)

    def test_walletauth_verifier_accepts_pq_proof_the_node_accepts(self):
        stxn = _pq_stxn()
        node = _node()
        verifier = self._verifier(node)
        address = stxn.transaction.sender

        assert _verify(verifier, address, encoding.msgpack_encode(stxn))
        node.simulate_raw_transactions.assert_called_once()

    def test_walletauth_verifier_rejects_pq_proof_the_node_refuses(self):
        stxn = _pq_stxn()
        verifier = self._verifier(_node(valid=False))
        assert not _verify(
            verifier, stxn.transaction.sender, encoding.msgpack_encode(stxn)
        )

    def test_walletauth_verifier_rejects_pq_proof_without_a_node(self):
        stxn = _pq_stxn()
        verifier = self._verifier(_node(reachable=False))
        assert not _verify(
            verifier, stxn.transaction.sender, encoding.msgpack_encode(stxn)
        )

    def test_walletauth_verifier_rejects_pq_key_of_another_account(self):
        _, other = generate_account()
        stxn = _pq_stxn(sender=other)
        node = _node()
        assert not _verify(self._verifier(node), other, encoding.msgpack_encode(stxn))
        node.simulate_raw_transactions.assert_not_called()

    def test_walletauth_verifier_accepts_confirmed_pq_rekey(self):
        _, legacy = generate_account()
        pk = os.urandom(1793)
        auth, _ = encoding.address_from_pq_key(b"f1", pk)
        stxn = _pq_stxn(pk=pk, sender=legacy, authorizing_address=auth)
        verifier = self._verifier(_node(auth_addr=auth))
        assert _verify(verifier, legacy, encoding.msgpack_encode(stxn))

    def test_walletauth_verifier_rejects_unconfirmed_pq_rekey(self):
        _, legacy = generate_account()
        pk = os.urandom(1793)
        auth, _ = encoding.address_from_pq_key(b"f1", pk)
        stxn = _pq_stxn(pk=pk, sender=legacy, authorizing_address=auth)
        assert not _verify(
            self._verifier(_node()), legacy, encoding.msgpack_encode(stxn)
        )

    def test_walletauth_verifier_rejects_pq_rekey_to_another_key(self):
        _, legacy = generate_account()
        _, fake_auth = generate_account()
        stxn = _pq_stxn(sender=legacy, authorizing_address=fake_auth)
        verifier = self._verifier(_node(auth_addr=fake_auth))
        assert not _verify(verifier, legacy, encoding.msgpack_encode(stxn))

    def test_walletauth_verifier_pins_pq_proof_to_network(self):
        stxn = _pq_stxn(network="testnet")
        node = _node()
        verifier = self._verifier(node, "mainnet")
        assert not _verify(
            verifier, stxn.transaction.sender, encoding.msgpack_encode(stxn)
        )
        node.simulate_raw_transactions.assert_not_called()

    @pytest.mark.parametrize(
        "sig",
        [
            {"scheme": b"f5"},
            {"public_key": os.urandom(1792)},
            {"signature": os.urandom(63)},
            {"signature": os.urandom(1424)},
        ],
    )
    def test_walletauth_verifier_rejects_misshapen_pq_material(self, sig):
        stxn = _pq_stxn(**sig)
        node = _node()
        address = stxn.transaction.sender
        assert not _verify(self._verifier(node), address, encoding.msgpack_encode(stxn))
        node.simulate_raw_transactions.assert_not_called()

    @pytest.mark.parametrize(
        "pqsig",
        [
            mock.MagicMock(
                scheme="f1", salt=300, public_key=b"x" * 1793, signature=b"x" * 100
            ),
            mock.MagicMock(
                scheme="f1", salt=None, public_key=b"x" * 1793, signature=b"x" * 100
            ),
            mock.MagicMock(
                scheme="f1", salt=1, public_key="text", signature=b"x" * 100
            ),
            mock.MagicMock(
                scheme="f1", salt=1, public_key=b"x" * 1793, signature="text"
            ),
        ],
    )
    def test_walletauth_verifier_pq_shape_rejects(self, pqsig):
        assert not AlgorandSignedTxnVerifier._pq_shape_ok(pqsig)

    def test_walletauth_verifier_pq_shape_accepts_str_scheme(self):
        pqsig = mock.MagicMock(
            scheme="f1", salt=1, public_key=b"x" * 1793, signature=b"x" * 100
        )
        assert AlgorandSignedTxnVerifier._pq_shape_ok(pqsig)

    def test_walletauth_verifier_rejects_underivable_pq_key(self, mocker):
        stxn = _pq_stxn()
        mocker.patch(
            "walletauth.verifiers.address_from_pq_sig", side_effect=ValueError("bad")
        )
        verifier = self._verifier(_node())
        assert not verifier._pq_signature_ok(stxn)
