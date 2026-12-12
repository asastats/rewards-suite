"""Module identifying a user's contributor from their wallet or social accounts.

Rules and the reasons behind them: docs/logbook.md, ``core/linking.py``.
"""

import logging

from django.db import transaction

from core.models import Contributor, Handle, Profile, SocialPlatform

logger = logging.getLogger(__name__)

#: allauth provider id -> (SocialPlatform name, extra_data key holding the handle).
PROVIDER_PLATFORMS = {
    "discord": ("Discord", "username"),
    "github": ("GitHub", "login"),
    "reddit": ("Reddit", "name"),
    "twitter": ("Twitter", "screen_name"),
}

#: Platforms matched by exact handle: Reddit never gives a name out again;
#: GitHub and Twitter do, so they match only by stored id (audit W7).
HANDLE_MATCH_PLATFORMS = {"Reddit"}


def _is_empty(contributor):
    """Return True if ``contributor`` has no contributions and no handles.

    :param contributor: contributor to inspect
    :type contributor: :class:`core.models.Contributor`
    :return: Boolean
    """
    return (
        not contributor.contribution_set.exists()
        and not contributor.handle_set.exists()
    )


def _owner(contributor):
    """Return the profile holding ``contributor``, or None.

    :param contributor: contributor to look up
    :type contributor: :class:`core.models.Contributor`
    :return: :class:`core.models.Profile` or None
    """
    return Profile.objects.filter(contributor=contributor).first()


@transaction.atomic
def attach_contributor(user, target):
    """Make ``target`` the contributor of ``user``'s profile when it is safe.

    An empty contributor (created by a wallet sign-in, say) is merged into the
    other one; two contributors that both carry history are never merged.

    :param user: signed-in user
    :type user: :class:`django.contrib.auth.models.User`
    :param target: contributor identified for this user
    :type target: :class:`core.models.Contributor`
    :var profile: the user's profile
    :type profile: :class:`core.models.Profile`
    :var current: contributor the profile holds now, if any
    :type current: :class:`core.models.Contributor`
    :var owner: profile already holding ``target``, if any
    :type owner: :class:`core.models.Profile`
    :return: True when the profile ends up holding ``target``'s identity
    :rtype: bool
    """
    profile = user.profile
    current = profile.contributor
    if current is not None and current.pk == target.pk:
        return True

    owner = _owner(target)
    if owner is not None and owner.pk != profile.pk:
        logger.warning(
            "linking: contributor %s already belongs to profile %s", target.pk, owner.pk
        )
        return False

    if current is None:
        profile.contributor = target
        profile.save()
        return True

    if current.address and target.address and current.address != target.address:
        logger.warning(
            "linking: contributors %s and %s have different addresses",
            current.pk,
            target.pk,
        )
        return False

    if _is_empty(current):
        address = current.address
        profile.contributor = target
        profile.save()
        current.delete()
        if address and not target.address:
            target.address = address
            target.save()
        return True

    if _is_empty(target):
        address = target.address
        target.delete()
        if address and not current.address:
            current.address = address
            current.save()
        return True

    logger.warning(
        "linking: contributors %s and %s both have history", current.pk, target.pk
    )
    return False


def contributor_for_social_account(account):
    """Return the contributor ``account`` identifies, or None.

    Matches the platform's stable id first (``Handle.uid``), then the exact
    handle on Reddit, whose names are never reused. A handle matched by name
    gets the account's id stored.

    :param account: allauth social account
    :type account: :class:`allauth.socialaccount.models.SocialAccount`
    :var platform_name: SocialPlatform name of the account's provider
    :type platform_name: str
    :var username: the account's handle from the provider's data
    :type username: str
    :var handle: matched handle
    :type handle: :class:`core.models.Handle`
    :return: :class:`core.models.Contributor` or None
    """
    mapping = PROVIDER_PLATFORMS.get(account.provider)
    if mapping is None:
        return None

    platform_name, username_key = mapping
    platform = SocialPlatform.objects.filter(name=platform_name).first()
    if platform is None:
        return None

    handle = Handle.objects.filter(platform=platform, uid=str(account.uid)).first()
    username = (account.extra_data or {}).get(username_key) or ""
    if handle is None and username and platform_name in HANDLE_MATCH_PLATFORMS:
        candidates = Handle.objects.filter(
            platform=platform, handle__iexact=username, uid=""
        )
        if candidates.count() == 1:
            handle = candidates.first()
            handle.uid = str(account.uid)
            handle.save(update_fields=["uid", "updated_at"])

    return handle.contributor if handle else None


def link_social_accounts(user):
    """Attach the contributors that ``user``'s social accounts identify.

    :param user: signed-in user
    :type user: :class:`django.contrib.auth.models.User`
    :var linked: contributors attached by this call
    :type linked: list
    :return: list of :class:`core.models.Contributor`
    """
    from allauth.socialaccount.models import SocialAccount

    linked = []
    for account in SocialAccount.objects.filter(user=user):
        contributor = contributor_for_social_account(account)
        if contributor is not None and attach_contributor(user, contributor):
            linked.append(contributor)

    return linked


def contributor_for_address(user, address):
    """Attach the contributor holding ``address`` to signed-in ``user``.

    A user without a contributor gets the address's contributor, or a new one
    when the address is unknown.

    :param user: signed-in user
    :type user: :class:`django.contrib.auth.models.User`
    :param address: verified Algorand address
    :type address: str
    :var target: contributor holding ``address``
    :type target: :class:`core.models.Contributor`
    :return: True when the user's profile now holds ``address``
    :rtype: bool
    """
    target = Contributor.objects.filter(address=address).first()
    profile = user.profile
    if target is None:
        if profile.contributor is None:
            profile.contributor = Contributor.objects.create(
                name=f"{address[:5]}..{address[-5:]}", address=address
            )
            profile.save()
            return True
        if profile.contributor.address and profile.contributor.address != address:
            return False
        profile.contributor.address = address
        profile.contributor.save()
        return True

    return attach_contributor(user, target)
