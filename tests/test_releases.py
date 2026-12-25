from datetime import UTC, datetime

from bugcheck.releases import parse_releases, version_to_test


def day(number: int) -> datetime:
    return datetime(2026, 12, number, tzinfo=UTC)


# 3.4.15 was uploaded after 4.2.9, as a fix for people still on version 3.
RELEASES = {"4.2.8": day(9), "4.2.9": day(12), "3.4.15": day(13), "4.2.10": day(15)}


def test_reported_version_is_used_if_it_was_out():
    assert version_to_test(RELEASES, "4.2.8", day(14)) == "4.2.8"


def test_unreleased_reported_version_is_ignored():
    assert version_to_test(RELEASES, "4.2.10", day(14)) == "4.2.9"


def test_highest_version_wins_over_the_latest_upload():
    assert version_to_test(RELEASES, None, day(14)) == "4.2.9"


def test_no_release_yet():
    assert version_to_test(RELEASES, None, day(1)) is None


def test_prereleases_and_withdrawn_versions_are_left_out():
    def upload(yanked: bool = False) -> dict:
        return {"yanked": yanked, "upload_time_iso_8601": "2026-12-09T10:00:00.5Z"}

    pypi = {
        "releases": {
            "1.0": [upload()],
            "1.1rc1": [upload()],
            "1.2": [upload(yanked=True)],
            "1.3": [],
        }
    }

    assert list(parse_releases(pypi)) == ["1.0"]
