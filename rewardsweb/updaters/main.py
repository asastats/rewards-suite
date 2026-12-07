"""Module containing main class for updaters management."""

import logging

from updaters.base import BaseUpdater
from updaters.discord import DiscordUpdater
from updaters.reddit import RedditUpdater
from updaters.telegram import TelegramUpdater
from updaters.twitter import TwitterUpdater

UPDATER_PROVIDERS_REGISTRY = {
    "discord": DiscordUpdater,
    "reddit": RedditUpdater,
    "telegram": TelegramUpdater,
    "twitter": TwitterUpdater,
}

logger = logging.getLogger(__name__)


class NullUpdater(BaseUpdater):
    """Updater for platforms without one (e.g. GitHub): reacts to nothing."""

    def add_reaction_to_message(self, url, reaction_name):
        """Nothing to react to, so report success.

        :param url: URL of the message to react to
        :type url: str
        :param reaction_name: name of the reaction to add
        :type reaction_name: str
        :return: True
        :rtype: Boolean
        """
        return True

    def add_reply_to_message(self, url, text):
        """Report failure: a reply can't be posted on this platform.

        :param url: URL of the message to reply to
        :type url: str
        :param text: text to reply with
        :type text: str
        :return: False
        :rtype: Boolean
        """
        logger.warning(f"No updater to post a reply to {url}")
        return False

    def message_from_url(self, url):
        """Return the same failure shape as a message that wasn't found.

        :param url: URL to get message from
        :type url: str
        :return: dictionary with message data
        :rtype: dict
        """
        return {"success": False, "error": f"No updater for URL: {url}"}


class UpdateProvider:
    """Main updater provider class that delegates to the correct platform updater.

    :var UpdateProvider.name: name of the provider to use
    :type UpdateProvider.name: str
    :var UpdateProvider.user: Django user instance
    :type UpdateProvider.user: class:`django.contrib.auth.models.User`
    :var UpdateProvider._updater_instance: instance of the updater provider
    :type UpdateProvider._updater_instance: :class:`BaseUpdater`
    """

    name = None
    _updater_instance = None

    def __init__(self, platform_name):
        """Initialize the update provider"""
        self.name = platform_name.lower()
        self._updater_instance = self._get_updater_instance()

    def _get_updater_instance(self):
        """Get the updater instance from the registry.

        :var updater_class: updater class derived from class instance's name
        :type updater_class: :class:`updaters.base.BaseUpdater`
        :return: An instance of the updater class.
        :rtype: :class:`updaters.base.BaseUpdater`
        """
        updater_class = UPDATER_PROVIDERS_REGISTRY.get(self.name, NullUpdater)
        return updater_class()

    def __getattr__(self, name):
        """Delegate all method calls to the updater instance.

        :param name: The method name to delegate.
        :type name: str
        :return: The method from the updater instance.
        """
        return getattr(self._updater_instance, name)
