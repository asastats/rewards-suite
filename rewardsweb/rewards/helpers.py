"""Module containing rewards app helper functions."""

from django.contrib import messages

from core.models import Contribution
from issues.main import IssueProvider


def archive_tracker_labels(request, issues):
    """Swap the tracker label `addressed` for `archived` on `issues`.

    :param request: HTTP request object
    :param issues: issues just archived by an allocation
    :type issues: list
    :var provider: issue tracker provider
    :type provider: :class:`issues.main.IssueProvider`
    :var failed: numbers of issues whose labels were not changed
    :type failed: list
    """
    if not issues:
        return

    provider = IssueProvider(request.user)
    failed = []
    for issue in issues:
        data = provider.issue_by_number(issue.number)
        if not data["success"]:
            failed.append(issue.number)
            continue

        labels = [
            label for label in data["issue"]["labels"] if label.lower() != "addressed"
        ]
        if "archived" not in labels:
            labels.append("archived")

        if provider.set_labels_to_issue(issue.number, labels)["success"]:
            request.user.profile.log_action(
                "issue_labels_set", f"#{issue.number}: {', '.join(labels)}"
            )
        else:
            failed.append(issue.number)

    if failed:
        messages.warning(
            request,
            "Label archived not set on issue(s): "
            + ", ".join(f"#{number}" for number in failed),
        )


def added_allocations_for_addresses(request, addresses, txid):
    """Process successful allocation transactions and update issue statuses.

    This function handles the successful completion of allocation transactions by:
    - Displaying a success message with the transaction ID
    - Updating the status of addressed issues for the given addresses
    - Swapping the tracker label of the issues archived to `archived`
    - Logging the allocation action in the user's profile

    Args:
        request: The HTTP request object containing user and session data
        addresses (list): List of wallet addresses that received allocations
        txid (str): Transaction ID of the successful allocation transaction

    Note:
        If txid is None or empty, the function returns without performing any actions.
    """
    if txid:
        messages.success(request, f"✅ Allocation successful TXID: {str(txid)}")
        contributions = Contribution.objects.pending_allocation()
        archived = Contribution.objects.update_issue_statuses_for_addresses(
            addresses, contributions
        )
        archive_tracker_labels(request, archived)
        request.user.profile.log_action(
            "boxes_created",
            str(txid)
            + "; "
            + "; ".join([addr[:5] + ".." + addr[-5:] for addr in addresses]),
        )


def claim_successful_for_address(request, address, txid):
    """Process successful claim and log the action.

    This function handles the successful clamation of an allocation by:
    - Displaying a success message with the address and transaction ID
    - Logging the clamation action in the user's profile

    Args:
        request: The HTTP request object containing user and session data
        address (str): Wallet address from which the allocation was claimed
        txid (str): Transaction ID of the successful clamation transaction

    Note:
        If txid is None or empty, the function returns without performing any actions.
    """
    if txid:
        messages.success(request, f"✅ Successfully claimed {address} (TXID: {txid})")
        request.user.profile.log_action("allocation_claimed", address)


def reclaimed_allocation_for_address(request, address, txid):
    """Process successful allocation reclamation and log the action.

    This function handles the successful reclamation of an allocation by:
    - Displaying a success message with the address and transaction ID
    - Logging the reclamation action in the user's profile

    Args:
        request: The HTTP request object containing user and session data
        address (str): Wallet address from which the allocation was reclaimed
        txid (str): Transaction ID of the successful reclamation transaction

    Note:
        If txid is None or empty, the function returns without performing any actions.
    """
    if txid:
        messages.success(request, f"✅ Successfully reclaimed {address} (TXID: {txid})")
        request.user.profile.log_action("allocation_reclaimed", address)
