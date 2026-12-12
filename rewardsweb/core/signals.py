"""Module containing core app signals."""

from allauth.socialaccount.signals import social_account_added, social_account_updated
from django.contrib import messages
from django.contrib.auth.models import User
from django.contrib.auth.signals import user_logged_in
from django.db.models.signals import post_save
from django.dispatch import receiver

from core.linking import link_social_accounts
from core.models import Profile


@receiver(post_save, sender=User)
def create_user_profile(sender, instance, created, **kwargs):
    """Create profile instance if user is successfully created.

    Method is called by signal sent from django infrastructure
    after sender instance is saved.

    :param sender: class responsible for signal sending
    :type sender: type
    :param instance: instance of the sender class
    :type instance: :class:`User`
    :param created: value that determines is sender is created or not
    :type created: boolean
    """
    if created:
        Profile.objects.create(user=instance)


@receiver(post_save, sender=User)
def save_user_profile(sender, instance, **kwargs):
    """Update profile instance after related user is updated.

    Method is called by signal sent from django infrastructure
    after sender instance is updated.

    :param sender: class responsible for signal sending
    :type sender: :class:`User`
    :param instance: instance of the sender class
    :type instance: object of :class:`User`
    """
    instance.profile.save()


@receiver(user_logged_in)
def link_contributor_on_login(sender, request, user, **kwargs):
    """Identify the user's contributor from their social accounts on every login.

    :param sender: class responsible for signal sending
    :type sender: type
    :param request: HTTP request object
    :param user: the user who logged in
    :type user: :class:`User`
    """
    link_social_accounts(user)


@receiver(social_account_added)
@receiver(social_account_updated)
def link_contributor_on_connect(sender, request, sociallogin, **kwargs):
    """Identify the user's contributor when a social account is connected.

    :param sender: class responsible for signal sending
    :type sender: type
    :param request: HTTP request object
    :param sociallogin: allauth social login carrying the connected account
    :type sociallogin: :class:`allauth.socialaccount.models.SocialLogin`
    """
    user = sociallogin.user
    if not user.pk:
        return

    for contributor in link_social_accounts(user):
        messages.success(
            request,
            f"Your {sociallogin.account.get_provider().name} account "
            f"identifies you as contributor {contributor.name}.",
        )
