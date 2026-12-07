"""Testing module for :py:mod:`updaters.main` module."""

import pytest

import updaters
from updaters.base import BaseUpdater
from updaters.main import UPDATER_PROVIDERS_REGISTRY, NullUpdater, UpdateProvider


class TestUpdatersMainConstants:
    """Testing class for :py:mod:`updaters.main` fconstants."""

    # UPDATER_PROVIDERS_REGISTRY
    @pytest.mark.parametrize(
        "provider",
        list(UPDATER_PROVIDERS_REGISTRY.keys()),
    )
    def test_updaters_main_updater_providers_registry_functionality(self, provider):
        assert UPDATER_PROVIDERS_REGISTRY[provider] == getattr(
            getattr(updaters, provider), f"{provider.capitalize()}Updater"
        )


class TestUpdatersMainNullUpdater:
    """Testing class for :class:`updaters.main.NullUpdater`."""

    def test_updaters_main_nullupdater_is_subclass_of_baseupdater(self):
        assert issubclass(NullUpdater, BaseUpdater)

    def test_updaters_main_nullupdater_add_reaction_to_message_returns_true(self):
        assert NullUpdater().add_reaction_to_message("url", "wontfix") is True

    def test_updaters_main_nullupdater_add_reply_to_message_returns_false(self, mocker):
        mocked_logger = mocker.patch("updaters.main.logger")
        assert NullUpdater().add_reply_to_message("some_url", "text") is False
        mocked_logger.warning.assert_called_once_with(
            "No updater to post a reply to some_url"
        )

    def test_updaters_main_nullupdater_message_from_url_functionality(self):
        assert NullUpdater().message_from_url("some_url") == {
            "success": False,
            "error": "No updater for URL: some_url",
        }


class TestUpdatersMainUpdateProvider:
    """Testing class for :class:`updaters.main.UpdateProvider`."""

    @pytest.mark.parametrize(
        "attr",
        ["name", "_updater_instance"],
    )
    def test_updaters_main_updateprovider_inits_attribute_as_none(self, attr):
        assert getattr(UpdateProvider, attr) is None

    # # __init__
    def test_updaters_main_updateprovider_init_functionality(self, mocker):
        mock_get_updater = mocker.patch.object(UpdateProvider, "_get_updater_instance")
        provider = UpdateProvider(platform_name="discord")
        assert provider.name == "discord"
        mock_get_updater.assert_called_once_with()

    # # __getattr__
    def test_updaters_main_updateprovider_getattr(self, mocker):
        provider = UpdateProvider(platform_name="discord")
        assert hasattr(provider, "add_reaction_to_message")

    # # _get_updater_instance
    @pytest.mark.parametrize("provider", list(UPDATER_PROVIDERS_REGISTRY.keys()))
    def test_updaters_main_updateprovider_get_updater_instance_registered(
        self, mocker, provider
    ):
        mocked_class = mocker.MagicMock()
        mocker.patch.dict(UPDATER_PROVIDERS_REGISTRY, {provider: mocked_class})
        provider_instance = UpdateProvider(platform_name=provider.title())
        assert provider_instance._updater_instance == mocked_class.return_value

    def test_updaters_main_updateprovider_get_updater_instance_for_github(self):
        provider = UpdateProvider(platform_name="GitHub")
        assert isinstance(provider._updater_instance, NullUpdater)
        assert provider.add_reaction_to_message("url", "noted") is True
