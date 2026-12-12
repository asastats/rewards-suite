---
orphan: true
---

# Rewards suite logbook

Why the code in this repository is the way it is: the measurements, the
outages, the decisions taken and the ones reversed.

One section per module, under its path from the repository root. Inside it,
`## Module` holds notes about the file as a whole and a subsection per
function, method or constant carries the rest.

The code carries what a reader needs to *use* it correctly. This carries what
they would need to *change* it safely. Nothing here is required reading to work
in a module; it is here so that nobody has to reconstruct a decision from a
diff, and so that the decision survives the comment being edited away.

Entries are dated where the date is known, and append-only: a note that turned
out to be wrong gets a correction beneath it rather than an edit, because "we
believed X until 2026-09-19" is the useful part.

---

## deploy/roles/postgresql/templates/pg_backup_rotated.sh: weekly and monthly backups never ran (2026-11-09)

Same bug and same fix as frontend `b254a9c` (frontend `docs/logbook.md`, same
date), found by againer's restore drill. `HOUR_OF_DAY` comes from `date +%H`,
which is zero-padded ("04"), and the weekly and monthly checks compared it as a
string with `= 4` and `= 3`. Those never match, so those slots fell through to
an hourly dump; only the daily slot (19, two digits) worked. Retention was 24
hours of hourly dumps plus 8 daily ones, never the weekly (5 weeks) or monthly
copies. The comparisons are now `-eq`, and the file is identical to frontend's
fixed copy. Takes effect on the next provisioning run that copies the backup
files.

---

## rewardsweb/updaters/main.py: NullUpdater for platforms without an updater (2026-12-07)

Production 500 on `GET /contribution/1534/invalidate/wontfix`: the contribution
is on platform "GitHub", which has no entry in `UPDATER_PROVIDERS_REGISTRY`, so
`_get_updater_instance` called `None()` (`TypeError: 'NoneType' object is not
callable`). The same crash waited in every `UpdateProvider` caller for a GitHub
contribution: closing an issue (reactions loop in `core/views.py`), creating a
contribution (the "noted" reaction) and `issues/main.py` building an issue body.

Unregistered platforms now get `NullUpdater`:

- a reaction returns True, because there is nothing to react to and the action
  (wontfix, duplicate, noted, issue close) should go ahead;
- a reply returns False and logs a warning, because the text would otherwise be
  silently lost. In the invalidate form this shows "Failed to add reply …" and
  the contribution is not confirmed; leave the reply empty for GitHub ones.
  Posting the reply as a GitHub issue comment would be the real feature, if
  wanted;
- `message_from_url` returns the same `success: False` shape as a missing
  Mention, so the views show no original comment.

The fallback was chosen over a check in each of the five callers so a new
platform can't bring the crash back.

## rewardsweb/utils/helpers.py

### 2026-12-12: splice point 855 -> 919

`convert_and_clean_excel` moves the 2023-12-16 to 2024-01-12 block, which sits
at the bottom of the sheet, back to its place by row position. The position
counts data rows only (period headers and blank rows are dropped first).

64 rows for April to August 2022 were added to the sheet above that point, so
855 became 919. **This matches only an export made after those rows are in the
sheet**; an older `contributions.xlsx` needs 855.

Those 2022 rows were already paid (GitHub discussions #119, #157, #187, #205);
their Comment column says so, because the period headers are not imported.
