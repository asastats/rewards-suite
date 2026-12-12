"""Testing module for core app's contributor identification."""

from unittest import mock

import pytest
from allauth.socialaccount.models import SocialAccount
from django.contrib.auth import get_user_model
from django.contrib.messages.storage.fallback import FallbackStorage
from django.test import RequestFactory

from core.linking import (
    attach_contributor,
    contributor_for_address,
    contributor_for_social_account,
    link_social_accounts,
)
from core.models import Contributor, Handle, SocialPlatform
from core.signals import link_contributor_on_connect, link_contributor_on_login

User = get_user_model()

ADDRESS_A = "2EVGZ4BGOSL3J64UYDE2BUGTNTBZZZLI54VUQQNZZLYCDODLY33UGXNSIU"
ADDRESS_B = "VW55KZ3NF4GDOWI7IPWLGZDFWNXWKSRD5PETRLDABZVU5XPKRJJRK3CBSU"


@pytest.fixture
def platforms(db):
    return {
        name: SocialPlatform.objects.create(name=name, prefix=prefix)
        for name, prefix in [
            ("Discord", ""),
            ("Twitter", "@"),
            ("Reddit", "u/"),
            ("GitHub", "g@"),
        ]
    }


@pytest.fixture
def user(db):
    return User.objects.create(username="someone")


def _contributor(
    platforms, name, platform="Discord", handle=None, uid="", address=None
):
    contributor = Contributor.objects.create(name=name, address=address)
    Handle.objects.create(
        contributor=contributor,
        platform=platforms[platform],
        handle=handle or name,
        uid=uid,
    )
    return contributor


def _account(user, provider, uid, **extra):
    return SocialAccount.objects.create(
        user=user, provider=provider, uid=uid, extra_data=extra
    )


@pytest.mark.django_db
class TestContributorForSocialAccount:
    def test_core_linking_matches_discord_by_uid(self, platforms, user):
        contributor = _contributor(platforms, "Chris Swenor", uid="901")
        account = _account(user, "discord", "901", username="chris")
        assert contributor_for_social_account(account) == contributor

    def test_core_linking_never_matches_discord_by_name(self, platforms, user):
        _contributor(platforms, "chris")
        account = _account(user, "discord", "901", username="chris")
        assert contributor_for_social_account(account) is None

    def test_core_linking_matches_reddit_handle_and_stores_uid(self, platforms, user):
        contributor = _contributor(platforms, "Germankiwi22", "Reddit")
        account = _account(user, "reddit", "777", name="GERMANKIWI22")

        assert contributor_for_social_account(account) == contributor
        assert Handle.objects.get(contributor=contributor).uid == "777"

    @pytest.mark.parametrize(
        "provider,platform,key,stored",
        [
            ("twitter", "Twitter", "screen_name", "HRCOBB4"),
            ("github", "GitHub", "login", "moloch10"),
        ],
    )
    def test_core_linking_never_matches_reusable_names(
        self, platforms, user, provider, platform, key, stored
    ):
        contributor = _contributor(platforms, stored, platform)
        account = _account(user, provider, "777", **{key: stored})

        assert contributor_for_social_account(account) is None
        assert Handle.objects.get(contributor=contributor).uid == ""

    @pytest.mark.parametrize(
        "provider,platform",
        [("twitter", "Twitter"), ("github", "GitHub")],
    )
    def test_core_linking_matches_reusable_platforms_by_uid(
        self, platforms, user, provider, platform
    ):
        contributor = _contributor(platforms, "HRCOBB4", platform, uid="777")
        account = _account(user, provider, "777", screen_name="someone_else")
        assert contributor_for_social_account(account) == contributor

    def test_core_linking_handle_with_another_uid_is_not_matched(self, platforms, user):
        _contributor(platforms, "Germankiwi22", "Reddit", uid="555")
        account = _account(user, "reddit", "777", name="Germankiwi22")
        assert contributor_for_social_account(account) is None

    def test_core_linking_unknown_provider(self, platforms, user):
        assert contributor_for_social_account(_account(user, "google", "1")) is None

    def test_core_linking_missing_platform(self, user, db):
        account = _account(user, "discord", "901", username="x")
        assert contributor_for_social_account(account) is None

    def test_core_linking_no_username_no_match(self, platforms, user):
        _contributor(platforms, "Germankiwi22", "Reddit")
        assert contributor_for_social_account(_account(user, "reddit", "777")) is None


@pytest.mark.django_db
class TestAttachContributor:
    def test_core_linking_attach_to_profile_without_contributor(self, platforms, user):
        target = _contributor(platforms, "WXIVD", uid="1")
        assert attach_contributor(user, target)
        user.profile.refresh_from_db()
        assert user.profile.contributor == target

    def test_core_linking_attach_same_contributor(self, platforms, user):
        target = _contributor(platforms, "WXIVD", uid="1")
        user.profile.contributor = target
        user.profile.save()
        assert attach_contributor(user, target)

    def test_core_linking_refuses_contributor_of_another_profile(self, platforms, user):
        target = _contributor(platforms, "WXIVD", uid="1")
        other = User.objects.create(username="other")
        other.profile.contributor = target
        other.profile.save()

        assert not attach_contributor(user, target)
        user.profile.refresh_from_db()
        assert user.profile.contributor is None

    def test_core_linking_merges_empty_wallet_contributor(self, platforms, user):
        wallet = Contributor.objects.create(name="2EVGZ..NSIU", address=ADDRESS_A)
        user.profile.contributor = wallet
        user.profile.save()
        target = _contributor(platforms, "WXIVD", uid="1")

        assert attach_contributor(user, target)
        user.profile.refresh_from_db()
        target.refresh_from_db()
        assert user.profile.contributor == target
        assert target.address == ADDRESS_A
        assert not Contributor.objects.filter(pk=wallet.pk).exists()

    def test_core_linking_merge_keeps_target_address(self, platforms, user):
        empty = Contributor.objects.create(name="empty")
        user.profile.contributor = empty
        user.profile.save()
        target = _contributor(platforms, "WXIVD", uid="1", address=ADDRESS_A)

        assert attach_contributor(user, target)
        target.refresh_from_db()
        assert target.address == ADDRESS_A

    def test_core_linking_absorbs_empty_target(self, platforms, user):
        current = _contributor(platforms, "WXIVD", uid="1")
        user.profile.contributor = current
        user.profile.save()
        target = Contributor.objects.create(name="2EVGZ..NSIU", address=ADDRESS_A)

        assert attach_contributor(user, target)
        current.refresh_from_db()
        assert current.address == ADDRESS_A
        assert not Contributor.objects.filter(pk=target.pk).exists()

    def test_core_linking_absorbs_empty_target_keeps_own_address(self, platforms, user):
        current = _contributor(platforms, "WXIVD", uid="1", address=ADDRESS_A)
        user.profile.contributor = current
        user.profile.save()
        target = Contributor.objects.create(name="empty")

        assert attach_contributor(user, target)
        current.refresh_from_db()
        assert current.address == ADDRESS_A

    def test_core_linking_refuses_different_addresses(self, platforms, user):
        current = Contributor.objects.create(name="a", address=ADDRESS_A)
        user.profile.contributor = current
        user.profile.save()
        target = _contributor(platforms, "WXIVD", uid="1", address=ADDRESS_B)

        assert not attach_contributor(user, target)
        assert Contributor.objects.filter(pk=current.pk).exists()

    def test_core_linking_never_merges_two_histories(self, platforms, user):
        current = _contributor(platforms, "kerrilija", uid="1")
        user.profile.contributor = current
        user.profile.save()
        target = _contributor(platforms, "RandomTask", uid="2")

        assert not attach_contributor(user, target)
        user.profile.refresh_from_db()
        assert user.profile.contributor == current


@pytest.mark.django_db
class TestLinkSocialAccounts:
    def test_core_linking_link_social_accounts(self, platforms, user):
        contributor = _contributor(platforms, "WXIVD", uid="901")
        _account(user, "discord", "901", username="wxivd")
        _account(user, "google", "g1")

        assert link_social_accounts(user) == [contributor]
        user.profile.refresh_from_db()
        assert user.profile.contributor == contributor

    def test_core_linking_link_social_accounts_nothing_found(self, platforms, user):
        _account(user, "discord", "901", username="wxivd")
        assert link_social_accounts(user) == []


@pytest.mark.django_db
class TestContributorForAddress:
    def test_core_linking_address_new_for_user_without_contributor(self, user):
        assert contributor_for_address(user, ADDRESS_A)
        user.profile.refresh_from_db()
        assert user.profile.contributor.address == ADDRESS_A
        assert user.profile.contributor.name == "2EVGZ..XNSIU"

    def test_core_linking_address_new_set_on_own_contributor(self, platforms, user):
        current = _contributor(platforms, "WXIVD", uid="1")
        user.profile.contributor = current
        user.profile.save()

        assert contributor_for_address(user, ADDRESS_A)
        current.refresh_from_db()
        assert current.address == ADDRESS_A

    def test_core_linking_address_new_refused_when_own_differs(self, platforms, user):
        current = _contributor(platforms, "WXIVD", uid="1", address=ADDRESS_B)
        user.profile.contributor = current
        user.profile.save()

        assert not contributor_for_address(user, ADDRESS_A)
        current.refresh_from_db()
        assert current.address == ADDRESS_B

    def test_core_linking_address_known_is_attached(self, platforms, user):
        target = _contributor(platforms, "WXIVD", uid="1", address=ADDRESS_A)
        assert contributor_for_address(user, ADDRESS_A)
        user.profile.refresh_from_db()
        assert user.profile.contributor == target


@pytest.mark.django_db
class TestLinkingSignals:
    def _request(self):
        request = RequestFactory().get("/")
        request.session = {}
        request._messages = FallbackStorage(request)
        return request

    def test_core_signals_login_links(self, platforms, user):
        contributor = _contributor(platforms, "WXIVD", uid="901")
        _account(user, "discord", "901", username="wxivd")

        link_contributor_on_login(sender=User, request=self._request(), user=user)
        user.profile.refresh_from_db()
        assert user.profile.contributor == contributor

    def test_core_signals_connect_links_and_tells(self, platforms, user):
        contributor = _contributor(platforms, "WXIVD", uid="901")
        account = _account(user, "discord", "901", username="wxivd")
        sociallogin = mock.MagicMock(user=user, account=account)
        request = self._request()

        link_contributor_on_connect(
            sender=None, request=request, sociallogin=sociallogin
        )

        user.profile.refresh_from_db()
        assert user.profile.contributor == contributor
        text = [str(m) for m in request._messages]
        assert text == ["Your Discord account identifies you as contributor WXIVD."]

    def test_core_signals_connect_skips_unsaved_user(self, platforms):
        sociallogin = mock.MagicMock(user=User(username="new"))
        request = self._request()
        link_contributor_on_connect(
            sender=None, request=request, sociallogin=sociallogin
        )
        assert list(request._messages) == []
