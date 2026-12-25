import datetime
import zoneinfo
from zoneinfo import ZoneInfo

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from conference_drawing.raffle.timezones import (
    REGIONS,
    default_deadline,
    group_time_zones,
    parse_deadline,
    time_zone_choices,
    to_local,
    to_utc,
)

UTC = datetime.UTC
LA = "America/Los_Angeles"


def test_scheduled_local_time_across_dst() -> None:
    # US clocks spring forward on 2027-03-14; 14:00 local is already PDT (UTC-7).
    assert to_utc(datetime.datetime(2027, 3, 14, 14, 0), LA) == datetime.datetime(
        2027, 3, 14, 21, 0, tzinfo=UTC
    )


def test_day_before_dst_uses_standard_offset() -> None:
    assert to_utc(datetime.datetime(2027, 3, 13, 14, 0), LA) == datetime.datetime(
        2027, 3, 13, 22, 0, tzinfo=UTC
    )


def test_to_local_known_answer() -> None:
    local = to_local(datetime.datetime(2027, 3, 14, 21, 0, tzinfo=UTC), LA)
    assert local.replace(tzinfo=None) == datetime.datetime(2027, 3, 14, 14, 0)
    assert local.tzinfo == ZoneInfo(LA)


@given(
    st.datetimes(
        min_value=datetime.datetime(2000, 1, 1), max_value=datetime.datetime(2100, 1, 1)
    ),
    st.sampled_from([LA, "Europe/Berlin", "Asia/Kolkata", "UTC"]),
)
# Los Angeles falls back at 09:00 UTC on 2000-10-29: both sides of the repeated
# 1 am hour. Python's inter-zone `==` is False for a time inside a fold (PEP 495).
@example(datetime.datetime(2000, 10, 29, 8, 0), LA)
@example(datetime.datetime(2000, 10, 29, 9, 0), LA)
def test_utc_instant_survives_local_round_trip(
    naive: datetime.datetime, tz: str
) -> None:
    utc = naive.replace(tzinfo=UTC)
    # to_local never changes the instant, and to_utc always returns UTC. Compare
    # instants by converting back to UTC: `==` across zones is deliberately False
    # for a time inside a DST fold, so it cannot state this invariant.
    local = to_local(utc, tz)
    assert local.astimezone(UTC) == utc
    assert local.timestamp() == utc.timestamp()
    assert to_utc(naive, tz).utcoffset() == datetime.timedelta(0)


# --- the time zone dropdown ---------------------------------------------------

ALL_ZONES = sorted(zoneinfo.available_timezones())


Choices = dict[str, str | dict[str, str]]


def _flat(choices: Choices) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in choices.items():
        if isinstance(value, dict):
            out.update(value)
        else:
            out[key] = value
    return out


def _group(choices: Choices, region: str) -> dict[str, str]:
    group = choices[region]
    assert isinstance(group, dict)
    return group


def test_choices_label_zones_by_city_under_their_region() -> None:
    choices = time_zone_choices()
    assert _group(choices, "Asia")["Asia/Jerusalem"] == "Jerusalem"
    assert _group(choices, "America")["America/Los_Angeles"] == "Los Angeles"
    assert (
        _group(choices, "America")["America/Argentina/Buenos_Aires"]
        == "Argentina / Buenos Aires"
    )
    assert list(choices)[0] == "UTC"
    assert choices["UTC"] == "UTC"


def test_choices_leave_out_legacy_aliases() -> None:
    flat = _flat(time_zone_choices())
    for alias in ("US/Eastern", "Etc/GMT+3", "EST5EDT", "Israel", "GMT", "Zulu"):
        assert alias not in flat


def test_choices_are_sorted_for_typing_to_jump() -> None:
    choices = time_zone_choices()
    groups = [k for k in choices if k != "UTC"]
    assert groups == sorted(groups)
    for group in groups:
        labels = list(_group(choices, group).values())
        assert labels == sorted(labels, key=str.casefold)


@given(
    st.lists(st.one_of(st.sampled_from(ALL_ZONES), st.text(max_size=30)), max_size=40)
)
def test_grouping_keeps_exactly_the_regional_zones(zones: list[str]) -> None:
    flat = _flat(group_time_zones(zones))
    expected = {
        z for z in zones if z == "UTC" or z.split("/", 1)[0] in REGIONS and "/" in z
    }
    assert set(flat) == expected
    assert all(label.strip() for label in flat.values())


def test_grouping_reads_a_generator_once() -> None:
    zones = ["UTC", "Asia/Jerusalem"]
    assert group_time_zones(z for z in zones) == {
        "UTC": "UTC",
        "Asia": {"Asia/Jerusalem": "Jerusalem"},
    }


def test_to_utc_labels_the_result_utc_not_the_machine_zone() -> None:
    # The same instant in the server's local zone compares equal, so pin the
    # label itself: stored and logged times must read as UTC.
    result = to_utc(datetime.datetime(2027, 5, 11, 14, 0), LA)
    assert result.tzinfo is UTC


def _utc(*parts: int) -> datetime.datetime:
    return datetime.datetime(*parts, tzinfo=datetime.UTC)  # type: ignore[arg-type,misc]


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (_utc(2027, 5, 11, 14, 0), _utc(2027, 5, 11, 15, 0)),
        (_utc(2027, 5, 11, 14, 0, 1), _utc(2027, 5, 11, 15, 15)),
        (_utc(2027, 5, 11, 14, 1), _utc(2027, 5, 11, 15, 15)),
        (_utc(2027, 5, 11, 23, 30), _utc(2027, 5, 12, 0, 30)),
    ],
)
def test_default_deadline_is_an_hour_on_at_a_quarter(
    now: datetime.datetime, expected: datetime.datetime
) -> None:
    assert default_deadline(now, "UTC") == expected


def test_default_deadline_is_a_whole_minute() -> None:
    now = _utc(2027, 5, 11, 12, 0).replace(second=1, microsecond=5)
    assert default_deadline(now, "UTC") == _utc(2027, 5, 11, 13, 15)


def test_default_deadline_rounds_on_the_local_clock() -> None:
    """Nepal is 5:45 ahead; its quarters are still quarters."""
    chosen = default_deadline(_utc(2027, 5, 11, 14, 1), "Asia/Kathmandu")
    assert to_local(chosen, "Asia/Kathmandu").strftime("%H:%M") == "21:00"


def test_deadline_is_read_in_the_conference_zone() -> None:
    assert parse_deadline("2027-05-11T16:00", "Asia/Jerusalem") == _utc(
        2027, 5, 11, 13, 0
    )
    assert parse_deadline("2027-05-11T16:00:30", "UTC") == _utc(2027, 5, 11, 16, 0, 30)


@pytest.mark.parametrize(
    "value",
    ["", "soon", "2027-05-11", "16:00", "2027-05-11T16:00Z", "2027-13-01T10:00"],
)
def test_a_deadline_that_is_not_a_time_is_refused(value: str) -> None:
    with pytest.raises(ValueError, match=r"^Choose a day and a time\.$"):
        parse_deadline(value, "UTC")


def test_a_time_the_clocks_skip_is_refused() -> None:
    with pytest.raises(ValueError, match="clocks change"):
        parse_deadline("2027-03-14T02:30", "America/New_York")


@given(st.text(max_size=30), st.sampled_from(["UTC", "Asia/Jerusalem"]))
@example("9999-12-31T23:59", "America/New_York")
@example("0001-01-01T00:00", "Asia/Jerusalem")
def test_parse_deadline_never_crashes(value: str, zone: str) -> None:
    try:
        assert parse_deadline(value, zone).tzinfo is not None
    except ValueError as exc:
        assert str(exc).endswith(".")  # one of our own sentences
