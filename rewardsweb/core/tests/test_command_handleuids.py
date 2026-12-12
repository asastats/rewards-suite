"""Testing module for the handleuids management command."""

from io import StringIO

import pytest
from django.core.management import call_command

from core.models import Contributor, Handle, SocialPlatform

HEADER = "person,platform,handle,uid\n"


@pytest.fixture
def platforms(db):
    return {
        name: SocialPlatform.objects.create(name=name, prefix=prefix)
        for name, prefix in [("Discord", ""), ("Twitter", "@")]
    }


def _handle(platforms, name, platform="Discord", uid=""):
    contributor = Contributor.objects.create(name=name)
    return Handle.objects.create(
        contributor=contributor, platform=platforms[platform], handle=name, uid=uid
    )


def _run(tmp_path, body, apply=False):
    path = tmp_path / "handles.csv"
    path.write_text(HEADER + body)
    out = StringIO()
    args = [str(path)] + (["--apply"] if apply else [])
    call_command("handleuids", *args, stdout=out)
    return out.getvalue()


@pytest.mark.django_db
class TestHandleUidsCommand:
    def test_handleuids_dry_run_changes_nothing(self, platforms, tmp_path):
        handle = _handle(platforms, "WXIVD")
        out = _run(tmp_path, "WXIVD,Discord,wxivd,901\n")

        assert "1 handle(s) to update" in out
        handle.refresh_from_db()
        assert handle.uid == ""

    def test_handleuids_apply(self, platforms, tmp_path):
        handle = _handle(platforms, "WXIVD")
        tw = _handle(platforms, "HRCOBB4", "Twitter")
        out = _run(
            tmp_path,
            "WXIVD ,Discord,wxivd,901\n@hrcobb4,Twitter,HRCOBB4,55\nNobody,Discord,,\n",
            apply=True,
        )

        assert "2 handle(s) updated" in out
        handle.refresh_from_db()
        tw.refresh_from_db()
        assert (handle.uid, tw.uid) == ("901", "55")

    def test_handleuids_reports_unknown_platform_and_missing_handle(
        self, platforms, tmp_path
    ):
        out = _run(tmp_path, "x,Myspace,x,1\nGhost,Discord,ghost,2\n")
        assert "UNKNOWN PLATFORM Myspace: x" in out
        assert "NO HANDLE Discord: Ghost" in out

    def test_handleuids_reports_one_account_under_two_contributors(
        self, platforms, tmp_path
    ):
        _handle(platforms, "kerrilija")
        _handle(platforms, "kerr")
        out = _run(tmp_path, "kerrilija,Discord,k,7\nkerr,Discord,k,7\n", apply=True)

        assert "SAME ACCOUNT Discord 7: kerr and contributor" in out
        assert "1 handle(s) updated" in out

    def test_handleuids_same_account_same_contributor_is_fine(
        self, platforms, tmp_path
    ):
        handle = _handle(platforms, "Mocha")
        out = _run(tmp_path, "Mocha,Discord,m,8\nmocha,Discord,m,8\n")
        assert "SAME ACCOUNT" not in out
        assert "1 handle(s) to update" in out
        assert handle.uid == ""

    def test_handleuids_reports_conflicts(self, platforms, tmp_path):
        _handle(platforms, "Stored", uid="1")
        _handle(platforms, "Taken", uid="9")
        _handle(platforms, "Fresh")
        out = _run(tmp_path, "Stored,Discord,s,2\nFresh,Discord,f,9\n")

        assert "CONFLICT Discord: Stored (2)" in out
        assert "CONFLICT Discord: Fresh (9)" in out
        assert "0 handle(s) to update" in out

    def test_handleuids_already_stored_is_skipped(self, platforms, tmp_path):
        _handle(platforms, "Stored", uid="1")
        out = _run(tmp_path, "Stored,Discord,s,1\n")
        assert "0 handle(s) to update" in out
