"""Molecule only: one exact handle per sheet name, as production's address files give.

Usage: molecule_users.py <contributions.xlsx> <users_without_addresses.csv>
"""

import csv
import sys

import pandas as pd

# same sheet and column that utils.helpers.convert_and_clean_excel reads
names = pd.read_excel(sys.argv[1], sheet_name=3, header=None).iloc[2:][0]
names = names.dropna().astype(str).str.strip()
names = names[(names != "") & ~names.str.startswith("Period below")]


def bare(full_handle):
    """Handle without its platform prefix, as utils.helpers.parse_full_handle."""
    if "@" in full_handle[:2]:
        return full_handle[full_handle.index("@") + 1 :]
    return full_handle[2:] if full_handle.startswith("u/") else full_handle


# the import looks handles up without the platform: one bare handle, one address
addresses = {}
with open(sys.argv[2], "w", newline="") as out:
    writer = csv.writer(out)
    for name in sorted(set(names)):
        index = addresses.setdefault(bare(name), len(addresses))
        writer.writerow([name, f"MOLECULE{index:06d}".ljust(58, "A")])
