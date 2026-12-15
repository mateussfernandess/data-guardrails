from datetime import datetime, timedelta

import pandas as pd
import pytest

from data_guardrails import Status, check_freshness, check_volume, evaluate_volume, parse_duration

NOW = datetime(2026, 1, 15, 10, 0)


@pytest.mark.parametrize("text,expected", [
    ("30m", timedelta(minutes=30)), ("24h", timedelta(hours=24)),
    ("2d", timedelta(days=2)), ("1d12h", timedelta(days=1, hours=12)), (90, timedelta(seconds=90)),
])
def test_parse_duration(text, expected):
    assert parse_duration(text) == expected


@pytest.mark.parametrize("bad", ["", "abc", "10x", "5 dias"])
def test_parse_duration_invalid(bad):
    with pytest.raises(ValueError):
        parse_duration(bad)


def test_freshness_pass_and_fail():
    df = pd.DataFrame({"ts": pd.to_datetime(["2026-01-15 08:00", "2026-01-14 09:00"])})
    assert check_freshness(df, "ts", "3h", now=NOW).status == Status.PASS
    r = check_freshness(df, "ts", "1h", now=NOW)
    assert r.status == Status.FAIL
    assert r.details["lag_seconds"] == 2 * 3600


def test_freshness_empty_table_fails():
    df = pd.DataFrame({"ts": pd.to_datetime([])})
    assert check_freshness(df, "ts", "1h", now=NOW).status == Status.FAIL


def test_freshness_timezone_aware_column():
    df = pd.DataFrame({"ts": pd.to_datetime(["2026-01-15 09:30"]).tz_localize("UTC")})
    assert check_freshness(df, "ts", "1h", now=NOW).passed


def test_evaluate_volume_detects_drop():
    s = pd.Series([100, 104, 98, 101, 99, 30])
    out = evaluate_volume(s, z_threshold=3, min_ratio=0.5)
    assert out["anomaly"] and out["z_score"] < -3 and out["ratio"] < 0.5


def test_evaluate_volume_constant_history():
    assert not evaluate_volume(pd.Series([10, 10, 10, 10]))["anomaly"]
    assert evaluate_volume(pd.Series([10, 10, 10, 9]), min_ratio=None)["anomaly"]


def test_evaluate_volume_spike_only_with_both():
    s = pd.Series([100, 104, 98, 101, 99, 400])
    assert not evaluate_volume(s)["anomaly"]
    assert evaluate_volume(s, direction="both")["anomaly"]


def _daily(counts):
    rows = []
    for i, n in enumerate(counts):
        day = pd.Timestamp("2026-01-15") - pd.Timedelta(days=len(counts) - i)
        rows += [day + pd.Timedelta(minutes=j) for j in range(n)]
    return pd.DataFrame({"ts": rows})


def test_check_volume_uses_last_closed_day():
    df = _daily([50, 52, 49, 51, 50, 48, 50, 51])  # último = 14/01 (ontem)
    r = check_volume(df, "ts", lookback=7, now=NOW)
    assert r.passed and r.details["evaluated_period"].startswith("2026-01-14")

    r = check_volume(_daily([50, 52, 49, 51, 50, 48, 50, 10]), "ts", lookback=7, now=NOW)
    assert r.status == Status.FAIL


def test_check_volume_timezone_aware_column():
    # Antes, buckets com fuso não casavam com o índice e tudo contava zero (PASS falso).
    df = _daily([50, 52, 49, 51, 50, 48, 50, 10])
    df["ts"] = df["ts"].dt.tz_localize("UTC")
    r = check_volume(df, "ts", lookback=7, now=NOW)
    assert r.status == Status.FAIL and r.details["current"] == 10
    assert r.details["history"]["2026-01-13T00:00:00"] == 50

    df = _daily([50, 52, 49, 51, 50, 48, 50, 51])
    df["ts"] = df["ts"].dt.tz_localize("UTC")
    r = check_volume(df, "ts", lookback=7, now=NOW)
    assert r.passed and r.details["current"] == 51


def test_check_volume_missing_day_counts_as_zero():
    df = _daily([50, 52, 49, 51, 50, 48, 50, 0])  # nada chegou ontem (14/01)
    r = check_volume(df, "ts", lookback=6, now=NOW)
    assert r.status == Status.FAIL and r.details["current"] == 0
