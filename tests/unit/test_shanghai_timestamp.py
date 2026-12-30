from datetime import UTC, datetime

import pytest
from sqlalchemy.dialects import postgresql

from app.models.base import ShanghaiTimestamp


def test_timestamp_rejects_naive_writes_but_reads_naive_values_as_local_time():
    timestamp = ShanghaiTimestamp()
    dialect = postgresql.dialect()
    local = datetime(2026, 1, 1, 1, 30)
    with pytest.raises(ValueError, match="timezone-aware"):
        timestamp.process_bind_param(local, dialect)
    assert timestamp.process_result_value(local, dialect).isoformat() == "2026-01-01T01:30:00+08:00"


def test_timestamp_preserves_instant_across_year_boundary():
    timestamp = ShanghaiTimestamp()
    dialect = postgresql.dialect()
    instant = datetime(2025, 12, 31, 17, 30, tzinfo=UTC)
    for convert in (timestamp.process_bind_param, timestamp.process_result_value):
        result = convert(instant, dialect)
        assert result == instant
        assert result.isoformat() == "2026-01-01T01:30:00+08:00"
        assert convert(None, dialect) is None
