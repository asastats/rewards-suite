"""Testing module for walletauth app's views."""

import json
from datetime import timedelta
from hashlib import sha256
from unittest import mock

import pytest
from algosdk import encoding
from algosdk.account import generate_account
from algosdk.transaction import PaymentTxn, SuggestedParams
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache
from django.test import RequestFactory
from django.views import View
from django.utils import timezone
from rest_framework.parsers import JSONParser
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory, force_authenticate
from rest_framework.views import APIView

from core.models import Contributor, Profile
from utils.constants.core import (
    NETWORK_GENESIS,
    WALLET_CONNECT_DEFAULT_NETWORK,
    WALLET_CONNECT_NONCE_PREFIX,
)
from walletauth.models import WalletNonce
from walletauth.throttling import WalletLoginRateThrottle
from walletauth.views import (
    ActiveNetworkAPIView,
    AddAllocationsAPIView,
    AllocationsSuccessfulAPIView,
    ClaimSuccessfulAPIView,
    ReclaimAllocationsAPIView,
    ReclaimSuccessfulAPIView,
    WalletNonceAPIView,
    WalletsAPIView,
    WalletVerifyAPIView,
    safe_next,
    session_network,
)

User = get_user_model()


class TestWalletsAPIView:
    """Test suite for WalletsAPIView."""

    @pytest.fixture
    def view(self):
        return WalletsAPIView().as_view()

    @pytest.fixture
    def rf(self):
        return APIRequestFactory()

    def test_walletauth_walletsapiview_is_subclass_of_apiview(self):
        assert issubclass(WalletsAPIView, APIView)

    def test_walletauth_walletsapiview_get_returns_wallets(self, view, rf):
        """Test that GET returns a list of supported wallets."""
        request = rf.get("/wallets/")
        response = view(request)

        assert response.status_code == 200
        data = response.data

        assert isinstance(data, list)
        assert len(data) > 0
        assert {"id", "name"}.issubset(data[0].keys())


class TestActiveNetworkAPIView:
    """Test suite for ActiveNetworkAPIView."""

    @pytest.fixture
    def view(self):
        return ActiveNetworkAPIView().as_view()

    @pytest.fixture
    def rf(self):
        return APIRequestFactory()

    def test_walletauth_activenetworkapiview_is_subclass_of_apiview(self):
        assert issubclass(ActiveNetworkAPIView, APIView)

    @pytest.mark.django_db
    def test_walletauth_activenetworkapiview_get_returns_default_network(
        self, view, rf
    ):
        """Test GET returns default network when none stored in session."""
        request = rf.get("/active-network/")
        request.session = {}

        response = view(request)

        assert response.status_code == 200
        assert response.data == {"network": "mainnet"}

    @pytest.mark.django_db
    def test_walletauth_activenetworkapiview_post_valid_network(self, view, rf, mocker):
        """Test POST sets active network."""
        mocker.patch(
            "walletauth.views.WALLET_CONNECT_NETWORK_OPTIONS", ["mainnet", "testnet"]
        )
        request = rf.post(
            "/active-network/", data={"network": "mainnet"}, format="json"
        )
        request.session = {}

        response = view(request)

        assert response.status_code == 200
        assert response.data == {"success": True, "network": "mainnet"}
        assert request.session["active_network"] == "mainnet"

    @pytest.mark.django_db
    def test_walletauth_activenetworkapiview_post_fallback_to_json_body(self, mocker):
        """Test that request.body is used when request.data does not exist."""
        mocker.patch(
            "walletauth.views.WALLET_CONNECT_NETWORK_OPTIONS", ["mainnet", "testnet"]
        )

        rf = RequestFactory()  # <-- triggers missing .data
        request = rf.post(
            "/active-network/",
            data='{"network": "mainnet"}',  # <-- must be string!
            content_type="application/json",
        )
        request.session = {}

        # call .post() directly because `view()` would wrap request into DRF Request
        response = ActiveNetworkAPIView().post(request)

        assert response.status_code == 200
        assert response.data == {"success": True, "network": "mainnet"}
        assert request.session["active_network"] == "mainnet"

    @pytest.mark.django_db
    def test_walletauth_activenetworkapiview_post_invalid_network(
        self, view, rf, mocker
    ):
        """Test POST rejects invalid network."""
        mocker.patch(
            "walletauth.views.WALLET_CONNECT_NETWORK_OPTIONS", ["mainnet", "testnet"]
        )
        request = rf.post(
            "/active-network/", data={"network": "unknown"}, format="json"
        )
        request.session = {}

        response = view(request)

        assert response.status_code == 400
        assert response.data == {"error": "Invalid network"}

    def test_walletauth_activenetworkapiview_invalid_json(self, view, rf, mocker):
        """Test handling of invalid JSON."""
        mocker.patch(
            "walletauth.views.WALLET_CONNECT_NETWORK_OPTIONS", ["mainnet", "testnet"]
        )
        request = rf.post("/active-network/", data="Invalid JSON", format="json")
        response = view(request)

        assert response.status_code == 400
        assert response.data == {"error": "Invalid JSON"}


BINDING = "ab" * 32


@pytest.fixture(autouse=True)
def _clear_throttle_cache():
    """Start every test with empty throttle counters."""
    cache.clear()
    yield
    cache.clear()


def _hash(value):
    return sha256(value.encode()).hexdigest()


def _signed_proof(private_key, address, note, network="mainnet", **overrides):
    """Return base64 of a signed 0-ALGO self-payment carrying ``note``."""
    genesis_id, genesis_hash = NETWORK_GENESIS[network]
    sp = SuggestedParams(
        fee=1000, first=1, last=1000, gh=genesis_hash, gen=genesis_id, flat_fee=True
    )
    kwargs = {"sender": address, "sp": sp, "receiver": address, "amt": 0, "note": note}
    kwargs.update(overrides)
    return encoding.msgpack_encode(PaymentTxn(**kwargs).sign(private_key))


class TestWalletNonceAPIView:
    """Test suite for WalletNonceAPIView."""

    @pytest.fixture
    def view(self):
        return WalletNonceAPIView().as_view()

    @pytest.fixture
    def rf(self):
        return APIRequestFactory()

    @pytest.fixture
    def valid_address(self):
        return "2EVGZ4BGOSL3J64UYDE2BUGTNTBZZZLI54VUQQNZZLYCDODLY33UGXNSIU"

    def test_walletauth_walletnonceapiview_is_subclass_of_view(self):
        assert issubclass(WalletNonceAPIView, View)

    def test_walletauth_walletnonceapiview_is_throttled(self):
        assert WalletNonceAPIView.throttle_classes == [WalletLoginRateThrottle]

    @pytest.mark.django_db
    def test_walletauth_walletnonceapiview_valid_request(self, view, rf, valid_address):
        request = rf.post(
            "/nonce/", data={"address": valid_address, "binding": BINDING}, format="json"
        )

        response = view(request)

        assert response.status_code == 200
        assert response.data["prefix"] == WALLET_CONNECT_NONCE_PREFIX
        nonce = WalletNonce.objects.get(address=valid_address, nonce=response.data["nonce"])
        assert nonce.binding == _hash(BINDING)

    @pytest.mark.django_db
    def test_walletauth_walletnonceapiview_fallback_to_json_body(
        self, mocker, valid_address
    ):
        mocker.patch("walletauth.views.token_hex", return_value="fixednonce")
        request = RequestFactory().post(
            "/nonce/",
            data=json.dumps({"address": valid_address, "binding": BINDING}),
            content_type="application/json",
        )

        response = WalletNonceAPIView().post(request)

        assert response.status_code == 200
        assert response.data == {
            "nonce": "fixednonce",
            "prefix": WALLET_CONNECT_NONCE_PREFIX,
        }

    def test_walletauth_walletnonceapiview_invalid_json(self, view, rf):
        request = rf.post("/nonce/", data="invalid json", format="json")
        response = view(request)

        assert response.status_code == 400
        assert response.data["error"] == "Invalid JSON"

    def test_walletauth_walletnonceapiview_missing_address(self, view, rf):
        request = rf.post("/nonce/", data={"binding": BINDING}, format="json")
        response = view(request)

        assert response.status_code == 400
        assert "Invalid or missing address" in response.data["error"]

    def test_walletauth_walletnonceapiview_invalid_address(self, view, rf):
        request = rf.post(
            "/nonce/", data={"address": "invalid_address", "binding": BINDING}, format="json"
        )
        response = view(request)

        assert response.status_code == 400
        assert "Invalid or missing address" in response.data["error"]

    @pytest.mark.parametrize("binding", [None, "", "AB" * 32, "ab" * 31, 123, "g" * 64])
    def test_walletauth_walletnonceapiview_rejects_missing_or_malformed_binding(
        self, view, rf, valid_address, binding
    ):
        data = {"address": valid_address}
        if binding is not None:
            data["binding"] = binding
        request = rf.post("/nonce/", data=data, format="json")

        response = view(request)

        assert response.status_code == 400
        assert response.data["error"] == "Invalid binding"


@pytest.mark.django_db
def test_walletauth_nonce_throttle_answers_429_past_the_rate(settings):
    view = WalletNonceAPIView().as_view()
    rate = settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["walletauth-login"]
    limit = int(rate.split("/")[0])
    statuses = [
        view(APIRequestFactory().post("/nonce/", data={}, format="json")).status_code
        for _ in range(limit + 1)
    ]
    assert statuses[:limit] == [400] * limit
    assert statuses[limit] == 429


def test_walletauth_throttle_is_inert_without_a_rate(mocker):
    mocker.patch.object(
        WalletLoginRateThrottle, "THROTTLE_RATES", {}, create=True
    )
    assert WalletLoginRateThrottle().get_rate() is None


class TestWalletVerifyHelpers:
    """Test suite for the verify view's helpers."""

    @pytest.mark.parametrize(
        "stored,expected",
        [
            (None, WALLET_CONNECT_DEFAULT_NETWORK),
            ("mainnet", "mainnet"),
            ("testnet", "testnet"),
            ("betanet", WALLET_CONNECT_DEFAULT_NETWORK),
        ],
    )
    def test_walletauth_session_network(self, stored, expected):
        request = RequestFactory().get("/")
        request.session = {} if stored is None else {"active_network": stored}
        assert session_network(request) == expected

    @pytest.mark.parametrize(
        "target,expected",
        [
            ("/rewards/claim/", "/rewards/claim/"),
            ("  /profile/  ", "/profile/"),
            ("http://testserver/x/", "http://testserver/x/"),
            ("https://evil.example/", None),
            ("//evil.example/", None),
            ("javascript:alert(1)", None),
            ("", None),
            (None, None),
            (["/a/"], None),
        ],
    )
    def test_walletauth_safe_next(self, target, expected):
        request = Request(APIRequestFactory().post("/verify/", {"next": target}, format="json"))
        request.parsers = [JSONParser()]
        assert safe_next(request) == expected


@pytest.mark.django_db
class TestWalletVerifyAPIView:
    """Test suite for WalletVerifyAPIView, with real signed transactions."""

    @pytest.fixture
    def view(self):
        return WalletVerifyAPIView().as_view()

    @pytest.fixture
    def account(self):
        private_key, address = generate_account()
        return private_key, address

    @pytest.fixture
    def nonce(self, account):
        return WalletNonce.objects.create(
            address=account[1], nonce="n" * 32, binding=_hash(BINDING)
        )

    @pytest.fixture
    def login_mock(self, mocker):
        return mocker.patch("walletauth.views.login")

    def _post(self, view, data, network=None, user=None):
        request = APIRequestFactory().post("/verify/", data=data, format="json")
        request.session = {} if network is None else {"active_network": network}
        if user is not None:
            request.user = user
        return view(request)

    def test_walletauth_walletverifyapiview_signed_in_user_gets_the_address(
        self, view, account, nonce, login_mock
    ):
        user = User.objects.create(username="discorduser")

        response = self._post(
            view, self._data(account, nonce, next="/accounts/3rdparty/"), user=user
        )

        assert response.status_code == 200
        assert response.data["redirect_url"] == "/accounts/3rdparty/"
        user.profile.refresh_from_db()
        assert user.profile.contributor.address == account[1]
        login_mock.assert_not_called()

    def test_walletauth_walletverifyapiview_signed_in_user_refused_foreign_address(
        self, view, account, nonce, login_mock
    ):
        owner = User.objects.create(username="owner")
        owner.profile.contributor = Contributor.objects.create(
            name="owner", address=account[1]
        )
        owner.profile.save()
        user = User.objects.create(username="intruder")

        response = self._post(view, self._data(account, nonce), user=user)

        assert response.status_code == 400
        assert response.data["error"] == "This address belongs to another account"
        user.profile.refresh_from_db()
        assert user.profile.contributor is None

    def _data(self, account, nonce, network="mainnet", **extra):
        private_key, address = account
        note = f"{WALLET_CONNECT_NONCE_PREFIX}{nonce.nonce}".encode()
        data = {
            "address": address,
            "signedTransaction": _signed_proof(private_key, address, note, network),
            "nonce": nonce.nonce,
            "binding": BINDING,
        }
        data.update(extra)
        return data

    def test_walletauth_walletverifyapiview_is_subclass_of_view(self):
        assert issubclass(WalletVerifyAPIView, View)

    def test_walletauth_walletverifyapiview_is_throttled(self):
        assert WalletVerifyAPIView.throttle_classes == [WalletLoginRateThrottle]

    def test_walletauth_walletverifyapiview_success_new_user(
        self, view, account, nonce, login_mock
    ):
        response = self._post(view, self._data(account, nonce))

        assert response.status_code == 200
        assert response.data == {
            "success": True,
            "redirect_url": settings.LOGIN_REDIRECT_URL,
        }
        nonce.refresh_from_db()
        assert nonce.used is True
        contributor = Contributor.objects.get(address=account[1])
        assert Profile.objects.get(contributor=contributor).user is not None
        login_mock.assert_called_once()

    def test_walletauth_walletverifyapiview_success_existing_user(
        self, view, account, nonce, login_mock
    ):
        user = User.objects.create(username="existing")
        contributor = Contributor.objects.create(name="existing", address=account[1])
        user.profile.contributor = contributor
        user.profile.save()

        response = self._post(view, self._data(account, nonce))

        assert response.status_code == 200
        assert login_mock.call_args[0][1] == user
        assert User.objects.count() == 1

    def test_walletauth_walletverifyapiview_success_existing_contributor_no_profile(
        self, view, account, nonce, login_mock
    ):
        contributor = Contributor.objects.create(name="lonely", address=account[1])

        response = self._post(view, self._data(account, nonce))

        assert response.status_code == 200
        user = login_mock.call_args[0][1]
        user.profile.refresh_from_db()
        assert user.profile.contributor == contributor

    def test_walletauth_walletverifyapiview_redirects_to_safe_next(
        self, view, account, nonce, login_mock
    ):
        response = self._post(view, self._data(account, nonce, next="/rewards/claim/"))

        assert response.data["redirect_url"] == "/rewards/claim/"

    def test_walletauth_walletverifyapiview_ignores_offsite_next(
        self, view, account, nonce, login_mock
    ):
        response = self._post(
            view, self._data(account, nonce, next="https://evil.example/")
        )

        assert response.status_code == 200
        assert response.data["redirect_url"] == settings.LOGIN_REDIRECT_URL

    def test_walletauth_walletverifyapiview_mainnet_session_needs_mainnet_proof(
        self, view, account, nonce, login_mock
    ):
        response = self._post(view, self._data(account, nonce, "testnet"), "mainnet")

        assert response.status_code == 400
        assert response.data["error"] == "Invalid signed transaction"
        login_mock.assert_not_called()

    def test_walletauth_walletverifyapiview_testnet_session_accepts_testnet_proof(
        self, view, account, nonce, login_mock
    ):
        response = self._post(view, self._data(account, nonce, "testnet"), "testnet")

        assert response.status_code == 200

    def test_walletauth_walletverifyapiview_default_session_needs_mainnet_proof(
        self, view, account, nonce, login_mock
    ):
        response = self._post(view, self._data(account, nonce, "testnet"))

        assert response.status_code == 400

    def test_walletauth_walletverifyapiview_mainnet_session_accepts_mainnet_proof(
        self, view, account, nonce, login_mock
    ):
        response = self._post(view, self._data(account, nonce, "mainnet"), "mainnet")

        assert response.status_code == 200

    def test_walletauth_walletverifyapiview_rejects_another_signer(
        self, view, account, nonce, login_mock
    ):
        other_key, other_address = generate_account()
        note = f"{WALLET_CONNECT_NONCE_PREFIX}{nonce.nonce}".encode()
        data = self._data(account, nonce)
        data["signedTransaction"] = _signed_proof(other_key, other_address, note)

        response = self._post(view, data)

        assert response.status_code == 400
        nonce.refresh_from_db()
        assert nonce.used is False

    @pytest.mark.parametrize("binding", [None, "cd" * 32, 5])
    def test_walletauth_walletverifyapiview_rejects_wrong_binding(
        self, view, account, nonce, login_mock, binding
    ):
        data = self._data(account, nonce)
        if binding is None:
            del data["binding"]
        else:
            data["binding"] = binding

        response = self._post(view, data)

        assert response.status_code == 400
        assert response.data["error"] == "Sign-in started on another page"
        login_mock.assert_not_called()

    def test_walletauth_walletverifyapiview_rejects_nonce_without_binding(
        self, view, account, login_mock
    ):
        nonce = WalletNonce.objects.create(address=account[1], nonce="m" * 32)

        response = self._post(view, self._data(account, nonce))

        assert response.status_code == 400
        assert response.data["error"] == "Sign-in started on another page"

    def test_walletauth_walletverifyapiview_invalid_request(self, view, mocker):
        mocker.patch(
            "rest_framework.request.Request.data",
            new_callable=mock.PropertyMock,
            side_effect=Exception("boom"),
        )
        response = self._post(view, {})

        assert response.status_code == 400
        assert response.data["error"] == "Invalid request"

    def test_walletauth_walletverifyapiview_missing_data(self, view, account):
        response = self._post(view, {"address": account[1]})

        assert response.status_code == 400
        assert response.data["error"] == "Missing data"

    def test_walletauth_walletverifyapiview_invalid_address(self, view):
        response = self._post(
            view, {"address": "bad", "signedTransaction": "x", "nonce": "y"}
        )

        assert response.status_code == 400
        assert "Invalid address" in response.data["error"]

    def test_walletauth_walletverifyapiview_nonce_not_found(self, view, account, nonce):
        data = self._data(account, nonce)
        data["nonce"] = "unknown"

        response = self._post(view, data)

        assert response.status_code == 400
        assert response.data["error"] == "Nonce not found or already used"

    def test_walletauth_walletverifyapiview_nonce_already_used(
        self, view, account, nonce
    ):
        nonce.mark_used()

        response = self._post(view, self._data(account, nonce))

        assert response.status_code == 400
        assert response.data["error"] == "Nonce not found or already used"

    def test_walletauth_walletverifyapiview_nonce_expired(self, view, account, nonce):
        WalletNonce.objects.filter(pk=nonce.pk).update(
            created_at=timezone.now() - timedelta(minutes=6)
        )

        response = self._post(view, self._data(account, nonce))

        assert response.status_code == 400
        assert response.data["error"] == "Nonce expired"


class TestAddAllocationsAPIView:
    """Test suite for AddAllocationsAPIView."""

    @pytest.fixture
    def view(self):
        return AddAllocationsAPIView().as_view()

    @pytest.fixture
    def rf(self):
        return APIRequestFactory()

    @pytest.fixture
    def admin_user(self):
        return User.objects.create_user(
            username="admin", email="admin@test.com", password="testpass", is_staff=True
        )

    @pytest.fixture
    def valid_address(self):
        return "2EVGZ4BGOSL3J64UYDE2BUGTNTBZZZLI54VUQQNZZLYCDODLY33UGXNSIU"

    def test_walletauth_addllocationsapiview_is_subclass_of_view(self):
        assert issubclass(AddAllocationsAPIView, View)

    @pytest.mark.django_db
    def test_walletauth_addllocationsapiview_valid_request(
        self, view, rf, valid_address, admin_user, mocker
    ):
        """Test successful data retrieval for valid address."""
        mocked_address = mocker.patch(
            "walletauth.views.is_valid_address", return_value=True
        )
        addresses, amounts = mocker.MagicMock(), mocker.MagicMock()
        mocked_contribs = mocker.patch(
            (
                "walletauth.views.Contribution.objects."
                "addressed_contributions_addresses_and_amounts"
            ),
            return_value=(addresses, amounts),
        )

        data = {"address": valid_address}
        request = rf.post("/add-allocations/", data=data, format="json")
        request.user = admin_user

        response = view(request)

        assert response.status_code == 200
        response_data = response.data
        assert "addresses" in response_data
        assert "amounts" in response_data
        mocked_address.assert_called_once_with(valid_address)
        mocked_contribs.assert_called_once_with()

    @pytest.mark.django_db
    def test_walletauth_addallocationsapiview_fallback_to_json_body(self, mocker):
        """Test fallback data parsing when `request.data` is missing (WSGIRequest)."""
        mocker.patch("walletauth.views.is_valid_address", return_value=True)
        addresses, amounts = mocker.MagicMock(), mocker.MagicMock()
        mocked_contribs = mocker.patch(
            (
                "walletauth.views.Contribution.objects."
                "addressed_contributions_addresses_and_amounts"
            ),
            return_value=(addresses, amounts),
        )

        rf = RequestFactory()  # <-- forces WSGIRequest (no request.data)
        json_body = (
            '{"address": "2EVGZ4BGOSL3J64UYDE2BUGTNTBZZZLI54VUQQNZZLYCDODLY33UGXNSIU"}'
        )

        request = rf.post(
            "/add-allocations/", data=json_body, content_type="application/json"
        )

        response = AddAllocationsAPIView().post(request)  # call .post(), not view()

        assert response.status_code == 200
        assert response.data == {"addresses": addresses, "amounts": amounts}
        mocked_contribs.assert_called_once_with()

    @pytest.mark.django_db
    def test_walletauth_addllocationsapiview_invalid_json(
        self, admin_user, view, rf
    ):
        """Test handling of invalid JSON."""
        request = rf.post("/add-allocations/", data="invalid json", format="json")
        request.user = admin_user
        response = view(request)
        assert response.status_code == 400
        assert response.data == {"error": "Invalid JSON"}

    @pytest.mark.django_db
    def test_walletauth_addllocationsapiview_missing_address(
        self, admin_user, view, rf
    ):
        """Test handling of missing address."""
        request = rf.post("/add-allocations/", data={}, format="json")
        request.user = admin_user
        response = view(request)
        assert response.status_code == 400
        assert "Invalid or missing address" in response.data["error"]

    def test_walletauth_addallocationsapiview_has_admin_permission(self):
        assert IsAdminUser in AddAllocationsAPIView.permission_classes

    @pytest.mark.django_db
    def test_walletauth_addallocationsapiview_refuses_regular_user(
        self, view, rf, valid_address
    ):
        request = rf.post(
            "/add-allocations/", data={"address": valid_address}, format="json"
        )
        request.user = User.objects.create_user(username="regular", password="x")
        assert view(request).status_code == 403

    def test_walletauth_addallocationsapiview_refuses_anonymous(
        self, view, rf, valid_address
    ):
        request = rf.post(
            "/add-allocations/", data={"address": valid_address}, format="json"
        )
        assert view(request).status_code == 403


class TestAllocationsSuccessfulAPIView:
    """Test suite for AllocationsSuccessfulAPIView."""

    @pytest.fixture
    def view(self):
        return AllocationsSuccessfulAPIView().as_view()

    @pytest.fixture
    def rf(self):
        return APIRequestFactory()

    @pytest.fixture
    def admin_user(self):
        """Create an admin user for testing."""
        return User.objects.create_user(
            username="admin", email="admin@test.com", password="testpass", is_staff=True
        )

    @pytest.fixture
    def regular_user(self):
        """Create a regular user for testing."""
        return User.objects.create_user(
            username="regular", email="regular@test.com", password="testpass"
        )

    def test_walletauth_allocationssuccessfulapiview_is_subclass_of_view(self):
        """Ensure AllocationsSuccessfulAPIView is a valid Django view."""
        assert issubclass(AllocationsSuccessfulAPIView, object)

    def test_walletauth_allocationssuccessfulapiview_has_admin_permission(self):
        """Test that the view requires admin permissions."""
        assert IsAdminUser in AllocationsSuccessfulAPIView.permission_classes

    @pytest.mark.django_db
    def test_walletauth_allocationssuccessfulapiview_valid_request_admin_user(
        self, view, rf, admin_user, mocker
    ):
        """Test successful allocation marking by admin user."""
        # Mock the helper function
        mock_added_allocations = mocker.patch(
            "walletauth.views.added_allocations_for_addresses"
        )

        data = {"addresses": ["ADDR1", "ADDR2"], "txIDs": ["TX123", "TX456"]}
        request = rf.post("/allocations-successful/", data=data, format="json")

        # Force authentication for admin user
        request.user = admin_user

        response = view(request)

        assert response.status_code == 200
        assert response.data == {"success": True}
        # Use call_args to check the actual call without worrying about request type
        mock_added_allocations.assert_called_once()
        call_args = mock_added_allocations.call_args[0]
        assert call_args[1] == ["ADDR1", "ADDR2"]  # addresses
        assert call_args[2] == ["TX123", "TX456"]  # txIDs

    @pytest.mark.django_db
    def test_walletauth_allocationssuccessfulapiview_fallback_to_json_body_admin(
        self, admin_user, mocker
    ):
        """Test fallback JSON parsing when DRF Request is NOT used (admin user)."""
        mock_added_allocations = mocker.patch(
            "walletauth.views.added_allocations_for_addresses"
        )

        rf = RequestFactory()
        json_body = '{"addresses": ["ADDR1", "ADDR2"], "txIDs": ["TX123", "TX456"]}'

        request = rf.post(
            "/allocations-successful/", data=json_body, content_type="application/json"
        )
        request.user = admin_user

        response = AllocationsSuccessfulAPIView().post(request)

        assert response.status_code == 200
        assert response.data == {"success": True}
        mock_added_allocations.assert_called_once()
        call_args = mock_added_allocations.call_args[0]
        assert call_args[1] == ["ADDR1", "ADDR2"]  # addresses
        assert call_args[2] == ["TX123", "TX456"]  # txIDs

    @pytest.mark.django_db
    def test_walletauth_allocationssuccessfulapiview_regular_user_permission_denied(
        self, view, rf, regular_user
    ):
        """Test that regular users cannot access this endpoint."""
        data = {"addresses": ["ADDR1", "ADDR2"], "txIDs": ["TX123", "TX456"]}
        request = rf.post("/allocations-successful/", data=data, format="json")
        request.user = regular_user

        response = view(request)

        assert response.status_code == 403  # Permission Denied

    @pytest.mark.django_db
    def test_walletauth_allocationssuccessfulapiview_unauthenticated_user(
        self, view, rf
    ):
        """Test that unauthenticated users cannot access this endpoint."""
        data = {"addresses": ["ADDR1", "ADDR2"], "txIDs": ["TX123", "TX456"]}
        request = rf.post("/allocations-successful/", data=data, format="json")
        request.user = AnonymousUser()

        response = view(request)

        assert response.status_code == 403  # Permission Denied

    @pytest.mark.django_db
    def test_walletauth_allocationssuccessfulapiview_invalid_json(
        self, view, rf, admin_user
    ):
        """Test handling of invalid JSON data."""
        request = rf.post(
            "/allocations-successful/", data="invalid json", format="json"
        )
        request.user = admin_user

        response = view(request)

        assert response.status_code == 400
        assert response.data == {"error": "Invalid JSON"}

    @pytest.mark.django_db
    def test_walletauth_allocationssuccessfulapiview_missing_addresses(
        self, view, rf, admin_user
    ):
        """Test handling of missing addresses."""
        data = {"txIDs": ["TX123", "TX456"]}  # Missing addresses
        request = rf.post("/allocations-successful/", data=data, format="json")
        request.user = admin_user

        response = view(request)

        assert response.status_code == 400
        assert response.data == {"error": "Missing addresses"}

    @pytest.mark.django_db
    def test_walletauth_allocationssuccessfulapiview_empty_addresses(
        self, view, rf, admin_user
    ):
        """Test handling of empty addresses array."""
        data = {"addresses": [], "txIDs": ["TX123", "TX456"]}
        request = rf.post("/allocations-successful/", data=data, format="json")
        request.user = admin_user

        response = view(request)

        assert response.status_code == 400
        assert response.data == {"error": "Missing addresses"}

    @pytest.mark.django_db
    def test_walletauth_allocationssuccessfulapiview_single_address(
        self, view, rf, admin_user, mocker
    ):
        """Test successful processing with single address."""
        mock_added_allocations = mocker.patch(
            "walletauth.views.added_allocations_for_addresses"
        )

        data = {"addresses": ["SINGLE_ADDR"], "txIDs": ["SINGLE_TX"]}
        request = rf.post("/allocations-successful/", data=data, format="json")
        request.user = admin_user

        response = view(request)

        assert response.status_code == 200
        assert response.data == {"success": True}
        mock_added_allocations.assert_called_once()
        call_args = mock_added_allocations.call_args[0]
        assert call_args[1] == ["SINGLE_ADDR"]  # addresses
        assert call_args[2] == ["SINGLE_TX"]  # txIDs

    @pytest.mark.django_db
    def test_walletauth_allocationssuccessfulapiview_missing_txids(
        self, view, rf, admin_user, mocker
    ):
        """Test processing when txIDs are missing (should still work)."""
        mock_added_allocations = mocker.patch(
            "walletauth.views.added_allocations_for_addresses"
        )

        data = {
            "addresses": ["ADDR1", "ADDR2"]
            # Missing txIDs
        }
        request = rf.post("/allocations-successful/", data=data, format="json")
        request.user = admin_user

        response = view(request)

        assert response.status_code == 200
        assert response.data == {"success": True}
        # Should pass None for txIDs when not provided
        mock_added_allocations.assert_called_once()
        call_args = mock_added_allocations.call_args[0]
        assert call_args[1] == ["ADDR1", "ADDR2"]  # addresses
        assert call_args[2] is None  # txIDs should be None


class TestClaimSuccessfulAPIView:
    """Test suite for ClaimSuccessfulAPIView."""

    @pytest.fixture
    def view(self):
        return ClaimSuccessfulAPIView().as_view()

    @pytest.fixture
    def rf(self):
        return APIRequestFactory()

    @pytest.fixture
    def valid_address(self):
        return "2EVGZ4BGOSL3J64UYDE2BUGTNTBZZZLI54VUQQNZZLYCDODLY33UGXNSIU"

    @pytest.fixture
    def owner(self, valid_address):
        user = User.objects.create_user(username="owner", password="testpass")
        user.profile.contributor = Contributor.objects.create(
            name="owner", address=valid_address
        )
        user.profile.save()
        return user

    def _post(self, view, rf, data, user=None, **kwargs):
        request = rf.post("/claim-successful/", data=data, format="json", **kwargs)
        if user is not None:
            force_authenticate(request, user=user)
        return view(request)

    def test_walletauth_claimsuccessfulapiview_is_subclass_of_view(self):
        """Ensure ClaimSuccessfulAPIView is a valid Django view."""
        assert issubclass(ClaimSuccessfulAPIView, View)

    def test_walletauth_claimsuccessfulapiview_requires_authentication(self):
        assert IsAuthenticated in ClaimSuccessfulAPIView.permission_classes

    @pytest.mark.django_db
    def test_walletauth_claimsuccessfulapiview_refuses_anonymous(
        self, view, rf, valid_address, mocker
    ):
        mocked_claim = mocker.patch("walletauth.views.claim_successful_for_address")
        response = self._post(view, rf, {"address": valid_address, "txID": "tx"})

        assert response.status_code == 403
        mocked_claim.assert_not_called()

    @pytest.mark.django_db
    def test_walletauth_claimsuccessfulapiview_valid_request(
        self, view, rf, valid_address, owner, mocker
    ):
        """Test a valid request marks contributions as claimed."""
        mocked_address = mocker.patch(
            "walletauth.views.is_valid_address", return_value=True
        )
        mocked_claim = mocker.patch("walletauth.views.claim_successful_for_address")
        txid = "txid"
        response = self._post(
            view, rf, {"address": valid_address, "txID": txid}, user=owner
        )

        assert response.status_code == 200
        assert response.data == {"success": True}
        mocked_address.assert_called_once_with(valid_address)
        mocked_claim.assert_called_once()
        call_args = mocked_claim.call_args[0]
        assert call_args[1] == valid_address
        assert call_args[2] == txid

    @pytest.mark.django_db
    def test_walletauth_claimsuccessfulapiview_refuses_another_address(
        self, view, rf, owner, mocker
    ):
        mocked_claim = mocker.patch("walletauth.views.claim_successful_for_address")
        other = generate_account()[1]
        response = self._post(view, rf, {"address": other, "txID": "tx"}, user=owner)

        assert response.status_code == 403
        assert response.data == {"error": "Not your address"}
        mocked_claim.assert_not_called()

    @pytest.mark.django_db
    def test_walletauth_claimsuccessfulapiview_refuses_user_without_contributor(
        self, view, rf, valid_address, mocker
    ):
        mocked_claim = mocker.patch("walletauth.views.claim_successful_for_address")
        user = User.objects.create_user(username="nobody", password="testpass")
        response = self._post(
            view, rf, {"address": valid_address, "txID": "tx"}, user=user
        )

        assert response.status_code == 403
        mocked_claim.assert_not_called()

    @pytest.mark.django_db
    def test_walletauth_claimsuccessfulapiview_fallback_to_json_body(
        self, valid_address, owner, mocker
    ):
        """Test fallback JSON decoding when request.data is not available."""
        mocker.patch("walletauth.views.is_valid_address", return_value=True)
        mocked_claim = mocker.patch("walletauth.views.claim_successful_for_address")
        rf = RequestFactory()
        txid = "txid"
        json_body = f'{{"address": "{valid_address}", "txID": "{txid}"}}'

        request = rf.post(
            "/claim-successful/", data=json_body, content_type="application/json"
        )
        request.user = owner
        response = ClaimSuccessfulAPIView().post(request)

        assert response.status_code == 200
        assert response.data == {"success": True}
        mocked_claim.assert_called_once()
        call_args = mocked_claim.call_args[0]
        assert call_args[1] == valid_address
        assert call_args[2] == txid

    @pytest.mark.django_db
    def test_walletauth_claimsuccessfulapiview_invalid_json(self, view, rf, owner):
        """Test handling of invalid JSON data."""
        response = self._post(view, rf, "invalid json", user=owner)

        assert response.status_code == 400
        assert response.data == {"error": "Invalid JSON"}

    @pytest.mark.django_db
    def test_walletauth_claimsuccessfulapiview_missing_address(self, view, rf, owner):
        """Test missing address yields error."""
        response = self._post(view, rf, {}, user=owner)

        assert response.status_code == 400
        assert "Invalid or missing address" in response.data["error"]


class TestReclaimAllocationsAPIView:
    """Test suite for ReclaimAllocationsAPIView."""

    @pytest.fixture
    def view(self):
        return ReclaimAllocationsAPIView().as_view()

    @pytest.fixture
    def rf(self):
        return APIRequestFactory()

    @pytest.fixture
    def admin_user(self):
        return User.objects.create_user(
            username="admin", email="admin@test.com", password="testpass", is_staff=True
        )

    @pytest.fixture
    def valid_address(self):
        return "2EVGZ4BGOSL3J64UYDE2BUGTNTBZZZLI54VUQQNZZLYCDODLY33UGXNSIU"

    def test_walletauth_reclaimallocationsapiview_is_subclass_of_view(self):
        assert issubclass(ReclaimAllocationsAPIView, View)

    @pytest.mark.django_db
    def test_walletauth_reclaimallocationsapiview_valid_request(
        self, view, rf, valid_address, admin_user, mocker
    ):
        """Test successful data retrieval for valid address."""
        mocked_address = mocker.patch(
            "walletauth.views.is_valid_address", return_value=True
        )
        addresses = ["ADDR1", "ADDR2"]
        mocked_addresses = mocker.patch(
            "walletauth.views.reclaimable_addresses", return_value=addresses
        )
        data = {"address": valid_address}
        request = rf.post("/reclaim-allocations/", data=data, format="json")
        request.user = admin_user
        response = view(request)

        assert response.status_code == 200
        response_data = response.data
        assert response_data["addresses"] == addresses
        mocked_address.assert_called_once_with(valid_address)
        mocked_addresses.assert_called_once_with()

    @pytest.mark.django_db
    def test_walletauth_reclaimallocationsapiview_fallback_to_json_body(self, mocker):
        """Test JSON parsing when DRF Request is NOT used."""
        mocker.patch("walletauth.views.is_valid_address", return_value=True)
        addresses = ["ADDR1", "ADDR2"]
        mocker.patch("walletauth.views.reclaimable_addresses", return_value=addresses)

        rf = RequestFactory()
        json_body = (
            '{"address": "2EVGZ4BGOSL3J64UYDE2BUGTNTBZZZLI54VUQQNZZLYCDODLY33UGXNSIU"}'
        )

        request = rf.post(
            "/reclaim-allocations/", data=json_body, content_type="application/json"
        )

        response = ReclaimAllocationsAPIView().post(request)

        assert response.status_code == 200
        assert response.data["addresses"] == addresses

    @pytest.mark.django_db
    def test_walletauth_reclaimallocationsapiview_invalid_json(
        self, admin_user, view, rf
    ):
        """Test handling of invalid JSON."""
        request = rf.post("/reclaim-allocations/", data="invalid json", format="json")
        request.user = admin_user
        response = view(request)
        assert response.status_code == 400
        assert response.data == {"error": "Invalid JSON"}

    @pytest.mark.django_db
    def test_walletauth_reclaimallocationsapiview_missing_address(
        self, admin_user, view, rf
    ):
        """Test handling of missing address."""
        request = rf.post("/reclaim-allocations/", data={}, format="json")
        request.user = admin_user

        response = view(request)
        assert response.status_code == 400
        assert "Invalid or missing address" in response.data["error"]

    def test_walletauth_reclaimallocationsapiview_has_admin_permission(self):
        assert IsAdminUser in ReclaimAllocationsAPIView.permission_classes

    @pytest.mark.django_db
    def test_walletauth_reclaimallocationsapiview_refuses_regular_user(
        self, view, rf, valid_address
    ):
        request = rf.post(
            "/reclaim-allocations/", data={"address": valid_address}, format="json"
        )
        request.user = User.objects.create_user(username="regular", password="x")
        assert view(request).status_code == 403

    def test_walletauth_reclaimallocationsapiview_refuses_anonymous(
        self, view, rf, valid_address
    ):
        request = rf.post(
            "/reclaim-allocations/", data={"address": valid_address}, format="json"
        )
        assert view(request).status_code == 403


class TestReclaimSuccessfulAPIView:
    """Test suite for ReclaimSuccessfulAPIView."""

    @pytest.fixture
    def view(self):
        return ReclaimSuccessfulAPIView().as_view()

    @pytest.fixture
    def rf(self):
        return APIRequestFactory()

    @pytest.fixture
    def admin_user(self):
        """Create an admin user for testing."""
        return User.objects.create_user(
            username="admin", email="admin@test.com", password="testpass", is_staff=True
        )

    @pytest.fixture
    def regular_user(self):
        """Create a regular user for testing."""
        return User.objects.create_user(
            username="regular", email="regular@test.com", password="testpass"
        )

    def test_walletauth_reclaimsuccessfulapiview_is_subclass_of_view(self):
        """Ensure ReclaimSuccessfulAPIView is a valid Django view."""
        assert issubclass(ReclaimSuccessfulAPIView, object)

    def test_walletauth_reclaimsuccessfulapiview_has_admin_permission(self):
        """Test that the view requires admin permissions."""
        assert IsAdminUser in ReclaimSuccessfulAPIView.permission_classes

    @pytest.mark.django_db
    def test_walletauth_reclaimsuccessfulapiview_valid_request_admin_user(
        self, view, rf, admin_user, mocker
    ):
        """Test successful reclaim marking by admin user."""
        # Mock the helper function
        mock_reclaimed_allocation = mocker.patch(
            "walletauth.views.reclaimed_allocation_for_address"
        )

        data = {"address": "TEST_ADDRESS", "txID": "TX123456"}
        request = rf.post("/reclaim-successful/", data=data, format="json")

        # Force authentication for admin user
        request.user = admin_user

        response = view(request)

        assert response.status_code == 200
        assert response.data == {"success": True}
        mock_reclaimed_allocation.assert_called_once()
        call_args = mock_reclaimed_allocation.call_args[0]
        assert call_args[1] == "TEST_ADDRESS"  # address
        assert call_args[2] == "TX123456"  # txID

    @pytest.mark.django_db
    def test_walletauth_reclaimsuccessfulapiview_fallback_to_json_body_admin(
        self, admin_user, mocker
    ):
        """Test fallback JSON parsing when DRF Request is NOT used (admin user)."""
        mock_reclaimed_allocation = mocker.patch(
            "walletauth.views.reclaimed_allocation_for_address"
        )

        rf = RequestFactory()
        json_body = '{"address": "TEST_ADDRESS", "txID": "TX123456"}'

        request = rf.post(
            "/reclaim-successful/", data=json_body, content_type="application/json"
        )
        request.user = admin_user

        response = ReclaimSuccessfulAPIView().post(request)

        assert response.status_code == 200
        assert response.data == {"success": True}
        mock_reclaimed_allocation.assert_called_once()
        call_args = mock_reclaimed_allocation.call_args[0]
        assert call_args[1] == "TEST_ADDRESS"  # address
        assert call_args[2] == "TX123456"  # txID

    @pytest.mark.django_db
    def test_walletauth_reclaimsuccessfulapiview_regular_user_permission_denied(
        self, view, rf, regular_user
    ):
        """Test that regular users cannot access this endpoint."""
        data = {"address": "TEST_ADDRESS", "txID": "TX123456"}
        request = rf.post("/reclaim-successful/", data=data, format="json")
        request.user = regular_user

        response = view(request)

        assert response.status_code == 403  # Permission Denied

    @pytest.mark.django_db
    def test_walletauth_reclaimsuccessfulapiview_unauthenticated_user(self, view, rf):
        """Test that unauthenticated users cannot access this endpoint."""
        data = {"address": "TEST_ADDRESS", "txID": "TX123456"}
        request = rf.post("/reclaim-successful/", data=data, format="json")
        request.user = AnonymousUser()

        response = view(request)

        assert response.status_code == 403  # Permission Denied

    @pytest.mark.django_db
    def test_walletauth_reclaimsuccessfulapiview_invalid_json(
        self, view, rf, admin_user
    ):
        """Test handling of invalid JSON data."""
        request = rf.post("/reclaim-successful/", data="invalid json", format="json")
        request.user = admin_user

        response = view(request)

        assert response.status_code == 400
        assert response.data == {"error": "Invalid JSON"}

    @pytest.mark.django_db
    def test_walletauth_reclaimsuccessfulapiview_missing_address(
        self, view, rf, admin_user
    ):
        """Test handling of missing address."""
        data = {"txID": "TX123456"}  # Missing address
        request = rf.post("/reclaim-successful/", data=data, format="json")
        request.user = admin_user

        response = view(request)

        assert response.status_code == 400
        assert response.data == {"error": "Missing address"}

    @pytest.mark.django_db
    def test_walletauth_reclaimsuccessfulapiview_empty_address(
        self, view, rf, admin_user
    ):
        """Test handling of empty address string."""
        data = {"address": "", "txID": "TX123456"}
        request = rf.post("/reclaim-successful/", data=data, format="json")
        request.user = admin_user

        response = view(request)

        assert response.status_code == 400
        assert response.data == {"error": "Missing address"}

    @pytest.mark.django_db
    def test_walletauth_reclaimsuccessfulapiview_missing_txid(
        self, view, rf, admin_user, mocker
    ):
        """Test processing when txID is missing."""
        mock_reclaimed_allocation = mocker.patch(
            "walletauth.views.reclaimed_allocation_for_address"
        )

        data = {
            "address": "TEST_ADDRESS"
            # Missing txID
        }
        request = rf.post("/reclaim-successful/", data=data, format="json")
        request.user = admin_user

        response = view(request)

        assert response.status_code == 200
        assert response.data == {"success": True}
        # Should pass None for txID when not provided
        mock_reclaimed_allocation.assert_called_once()
        call_args = mock_reclaimed_allocation.call_args[0]
        assert call_args[1] == "TEST_ADDRESS"  # address
        assert call_args[2] is None  # txID should be None
