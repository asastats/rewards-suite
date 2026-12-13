"""Testing module for rewards app helper functions."""

from core.models import IssueStatus
from rewards.helpers import (
    added_allocations_for_addresses,
    archive_tracker_labels,
    claim_successful_for_address,
    reclaimed_allocation_for_address,
)


class TestRewardsHelpers:
    """Testing class for :py:mod:`rewards.helpers`"""

    # # added_allocations_for_addresses
    def test_rewards_helpers_added_allocations_for_addresses_for_no_txid(self, mocker):
        request = mocker.MagicMock()
        addresses = "ADDR1AAAAADDR1", "ADDR2AAAAADDR2"
        txid = None
        mocked_success = mocker.patch("rewards.helpers.messages.success")
        mocked_filter = mocker.patch("rewards.helpers.Contribution.objects.filter")
        mocked_update = mocker.patch(
            "rewards.helpers.Contribution.objects.update_issue_statuses_for_addresses"
        )
        added_allocations_for_addresses(request, addresses, txid)
        mocked_success.assert_not_called()
        mocked_filter.assert_not_called()
        mocked_update.assert_not_called()
        request.user.profile.log_action.assert_not_called()

    def test_rewards_helpers_added_allocations_for_addresses_functionality(
        self, mocker
    ):
        request = mocker.MagicMock()
        addresses = "ADDR1AAAAADDR1", "ADDR2AAAAADDR2"
        txid = "txid"
        mocked_success = mocker.patch("rewards.helpers.messages.success")
        contributions = mocker.MagicMock()
        mocked_pending = mocker.patch(
            "rewards.helpers.Contribution.objects.pending_allocation",
            return_value=contributions,
        )
        mocked_update = mocker.patch(
            "rewards.helpers.Contribution.objects.update_issue_statuses_for_addresses"
        )
        mocked_archive = mocker.patch("rewards.helpers.archive_tracker_labels")
        added_allocations_for_addresses(request, addresses, txid)
        mocked_archive.assert_called_once_with(request, mocked_update.return_value)
        mocked_success.assert_called_once_with(
            request, f"✅ Allocation successful TXID: {txid}"
        )
        mocked_pending.assert_called_once_with()
        mocked_update.assert_called_once_with(addresses, contributions)
        request.user.profile.log_action.assert_called_once_with(
            "boxes_created",
            txid
            + "; "
            + "; ".join([addr[:5] + ".." + addr[-5:] for addr in addresses]),
        )

    # # archive_tracker_labels
    def test_rewards_helpers_archive_tracker_labels_for_no_issues(self, mocker):
        request = mocker.MagicMock()
        mocked_provider = mocker.patch("rewards.helpers.IssueProvider")
        archive_tracker_labels(request, [])
        mocked_provider.assert_not_called()

    def test_rewards_helpers_archive_tracker_labels_functionality(self, mocker):
        request = mocker.MagicMock()
        issue1, issue2 = mocker.MagicMock(number=1486), mocker.MagicMock(number=1487)
        provider = mocker.patch("rewards.helpers.IssueProvider").return_value
        provider.issue_by_number.side_effect = [
            {"success": True, "issue": {"labels": ["bug", "Addressed"]}},
            {"success": True, "issue": {"labels": ["archived"]}},
        ]
        provider.set_labels_to_issue.return_value = {"success": True}
        mocked_warning = mocker.patch("rewards.helpers.messages.warning")
        archive_tracker_labels(request, [issue1, issue2])
        assert provider.set_labels_to_issue.call_args_list == [
            mocker.call(1486, ["bug", "archived"]),
            mocker.call(1487, ["archived"]),
        ]
        request.user.profile.log_action.assert_called_with(
            "issue_labels_set", "#1487: archived"
        )
        mocked_warning.assert_not_called()

    def test_rewards_helpers_archive_tracker_labels_for_failures(self, mocker):
        request = mocker.MagicMock()
        issue1, issue2 = mocker.MagicMock(number=1486), mocker.MagicMock(number=1487)
        provider = mocker.patch("rewards.helpers.IssueProvider").return_value
        provider.issue_by_number.side_effect = [
            {"success": False, "error": "error"},
            {"success": True, "issue": {"labels": ["addressed"]}},
        ]
        provider.set_labels_to_issue.return_value = {"success": False}
        mocked_warning = mocker.patch("rewards.helpers.messages.warning")
        archive_tracker_labels(request, [issue1, issue2])
        provider.set_labels_to_issue.assert_called_once_with(1487, ["archived"])
        request.user.profile.log_action.assert_not_called()
        mocked_warning.assert_called_once_with(
            request, "Label archived not set on issue(s): #1486, #1487"
        )

    # # claim_successful_for_address
    def test_rewards_helpers_claim_successful_for_address_for_no_txid(self, mocker):
        request = mocker.MagicMock()
        address = "ADDR1AAAAADDR1"
        txid = None
        mocked_success = mocker.patch("rewards.helpers.messages.success")
        claim_successful_for_address(request, address, txid)
        mocked_success.assert_not_called()
        request.user.profile.log_action.assert_not_called()

    def test_rewards_helpers_claim_successful_for_address_functionality(self, mocker):
        request = mocker.MagicMock()
        address = "ADDR1AAAAADDR1"
        txid = "txid"
        mocked_success = mocker.patch("rewards.helpers.messages.success")
        claim_successful_for_address(request, address, txid)
        mocked_success.assert_called_once_with(
            request, f"✅ Successfully claimed {address} (TXID: {txid})"
        )
        request.user.profile.log_action.assert_called_once_with(
            "allocation_claimed", address
        )

    # # reclaimed_allocation_for_address
    def test_rewards_helpers_reclaimed_allocation_for_address_for_no_txid(self, mocker):
        request = mocker.MagicMock()
        address = "ADDR1AAAAADDR1"
        txid = None
        mocked_success = mocker.patch("rewards.helpers.messages.success")
        reclaimed_allocation_for_address(request, address, txid)
        mocked_success.assert_not_called()
        request.user.profile.log_action.assert_not_called()

    def test_rewards_helpers_reclaimed_allocation_for_address_functionality(
        self, mocker
    ):
        request = mocker.MagicMock()
        address = "ADDR1AAAAADDR1"
        txid = "txid"
        mocked_success = mocker.patch("rewards.helpers.messages.success")
        reclaimed_allocation_for_address(request, address, txid)
        mocked_success.assert_called_once_with(
            request, f"✅ Successfully reclaimed {address} (TXID: {txid})"
        )
        request.user.profile.log_action.assert_called_once_with(
            "allocation_reclaimed", address
        )
