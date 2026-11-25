from datetime import datetime, timedelta, timezone

import pytest

from app.database import UTCDateTime


UTC = timezone.utc
EAST = timezone(timedelta(hours=5))
WEST = timezone(timedelta(hours=-4))


@pytest.mark.parametrize(
    "method_name",
    ["process_bind_param", "process_result_value"],
    ids=["write", "read"],
)
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param(None, None, id="empty"),
        pytest.param(
            datetime(2026, 11, 25, 10),
            datetime(2026, 11, 25, 10, tzinfo=UTC),
            id="naive-assumed-utc",
        ),
        pytest.param(
            datetime(2026, 11, 25, 10, tzinfo=UTC),
            datetime(2026, 11, 25, 10, tzinfo=UTC),
            id="already-utc",
        ),
        pytest.param(
            datetime(2026, 11, 25, 15, tzinfo=EAST),
            datetime(2026, 11, 25, 10, tzinfo=UTC),
            id="positive-offset",
        ),
        pytest.param(
            datetime(2026, 11, 25, 6, tzinfo=WEST),
            datetime(2026, 11, 25, 10, tzinfo=UTC),
            id="negative-offset",
        ),
        pytest.param(
            datetime(2026, 1, 1, 4, 59, 59, 999999, tzinfo=EAST),
            datetime(2025, 12, 31, 23, 59, 59, 999999, tzinfo=UTC),
            id="last-microsecond-of-previous-year",
        ),
        pytest.param(
            datetime(2026, 1, 1, 5, tzinfo=EAST),
            datetime(2026, 1, 1, tzinfo=UTC),
            id="exactly-midnight",
        ),
        pytest.param(
            datetime(2026, 12, 31, 20, tzinfo=WEST),
            datetime(2027, 1, 1, tzinfo=UTC),
            id="next-year",
        ),
    ],
)
def test_database_datetime_normalizes_to_utc(method_name, value, expected):
    convert = getattr(UTCDateTime(), method_name)

    result = convert(value, None)

    assert result == expected
    if result is not None:
        # Даты с разными поясами равны, если обозначают один момент.
        assert result.utcoffset() == timedelta(0)
