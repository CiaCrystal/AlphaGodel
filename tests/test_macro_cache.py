"""Tests for macro mapping, month parsing, failure handling, PIT publication lag & offline cache."""
from __future__ import annotations

import socket

import numpy as np
import pandas as pd
import pytest

from alphagodel.tools import call_tool
from alphagodel.tools.context import ToolContext
from alphagodel.tools.macro_tools import PUBLICATION_LAG_MONTHS, SERIES
from scripts.fetch_macro import (
    MACRO_SPECS,
    REQUIRED_SERIES,
    fetch_all,
    normalize_and_validate_series,
    parse_month,
    verify_offline_cache,
)


def test_series_naming_and_publication_lags():
    assert tuple(SERIES) == REQUIRED_SERIES == ("PMI", "M2_YOY", "TSF_INC", "CPI_YOY") or set(SERIES) == set(REQUIRED_SERIES)
    assert "TSF_YOY" not in SERIES
    assert "TSF_INC" in SERIES
    # PMI released end of month M => +1M; M2/CPI/TSF released mid-(M+1) => +2M conservative lag
    assert PUBLICATION_LAG_MONTHS == {"PMI": 1, "M2_YOY": 2, "TSF_INC": 2, "CPI_YOY": 2}


def test_parse_month_supports_all_upstream_formats():
    raw = pd.Series(["2020年12月份", "2020年1月", "202012", "201501", "2021-03", "2021.04", "2021/05/20", "202099", "bad", None])
    parsed = parse_month(raw)
    assert str(parsed.iloc[0].date()) == "2020-12-01"
    assert str(parsed.iloc[1].date()) == "2020-01-01"
    assert str(parsed.iloc[2].date()) == "2020-12-01"
    assert str(parsed.iloc[3].date()) == "2015-01-01"
    assert str(parsed.iloc[4].date()) == "2021-03-01"
    assert str(parsed.iloc[5].date()) == "2021-04-01"
    assert str(parsed.iloc[6].date()) == "2021-05-01"
    assert pd.isna(parsed.iloc[7])
    assert pd.isna(parsed.iloc[8])
    assert pd.isna(parsed.iloc[9])


def test_normalize_and_validate_rejects_bad_data_and_deduplicates():
    spec_pmi = MACRO_SPECS["PMI"]
    months = pd.date_range("2010-01-01", "2022-06-01", freq="MS")
    df_good = pd.DataFrame({
        "月份": [f"{d.year}年{d.month:02d}月份" for d in months] + ["2020年10月份", "bad_row"],
        "制造业-指数": list(np.linspace(49.0, 52.0, len(months))) + [99.9, np.nan],
    })
    out, stats = normalize_and_validate_series(df_good, spec_pmi)
    assert stats["deduplicated_rows"] == 1
    assert stats["dropped_invalid_rows"] == 1
    assert stats["coverage_2012_2021_months"] == 120
    row_2020_10 = out.loc[out["date"] == "2020-10-01"].iloc[0]
    assert row_2020_10["available_month"] == "2020-11"

    # Empty, missing column, short history, or internal gap must raise
    with pytest.raises(ValueError, match="empty"):
        normalize_and_validate_series(pd.DataFrame(), spec_pmi)
    with pytest.raises(KeyError):
        normalize_and_validate_series(pd.DataFrame({"月份": ["202001"], "wrong": [1.0]}), spec_pmi)
    with pytest.raises(ValueError, match="insufficient"):
        normalize_and_validate_series(df_good.iloc[:12], spec_pmi)

    # Drop 10 consecutive months inside 2016 -> rejected for internal gaps
    gapped = df_good[~df_good["月份"].str.startswith("2016年")].iloc[:-2]
    with pytest.raises(ValueError, match="gaps"):
        normalize_and_validate_series(gapped, spec_pmi)


@pytest.fixture
def fake_ak():
    months_2008 = pd.date_range("2008-01-01", "2022-12-01", freq="MS")
    months_2015 = pd.date_range("2015-01-01", "2022-12-01", freq="MS")

    class FakeAkGood:
        __version__ = "1.20.63-fake"

        @staticmethod
        def macro_china_pmi():
            return pd.DataFrame({"月份": [f"{d.year}年{d.month:02d}月份" for d in months_2008], "制造业-指数": 50.5})

        @staticmethod
        def macro_china_money_supply_em():
            return pd.DataFrame({"月份": [f"{d.year}年{d.month:02d}月份" for d in months_2008], "货币和准货币(M2)-同比增长": 8.5})

        @staticmethod
        def macro_china_cpi():
            return pd.DataFrame({"月份": [f"{d.year}年{d.month:02d}月份" for d in months_2008], "全国-同比增长": 2.0})

        @staticmethod
        def macro_china_social_financing():
            return pd.DataFrame({"月份": [f"{d.year}{d.month:02d}" for d in months_2015], "社会融资规模增量": 20000.0})

    return FakeAkGood


def test_fetch_all_handles_success_and_partial_failure(tmp_path, fake_ak):
    out1 = tmp_path / "m_ok"
    out1.mkdir()
    (out1 / "TSF_YOY.csv").write_text("stale\n")
    code, manifest = fetch_all(out1, ak_module=fake_ak)
    assert code == 0 and manifest["status"] == "complete"
    assert not (out1 / "TSF_YOY.csv").exists()
    v_code, _ = verify_offline_cache(out1)
    assert v_code == 0

    # Partial failure: CPI raises ConnectionError -> non-zero exit code 2, no empty CPI_YOY.csv created
    class FakeAkPartial(fake_ak):
        @staticmethod
        def macro_china_cpi():
            raise ConnectionError("simulated upstream outage")

    out2 = tmp_path / "m_partial"
    code2, manifest2 = fetch_all(out2, ak_module=FakeAkPartial)
    assert code2 == 2 and manifest2["status"] == "partial_failure"
    assert not (out2 / "CPI_YOY.csv").exists()
    assert (out2 / "PMI.csv").exists()
    v_code2, _ = verify_offline_cache(out2)
    assert v_code2 == 1


def test_macro_ic_link_publication_lag_prevents_same_month_leakage_and_is_offline(tmp_path, monkeypatch):
    # Construct deterministic monthly IC where IC(month T) == month_index(T)
    tr_dates = pd.bdate_range("2016-01-04", "2019-12-31")
    va_dates = pd.bdate_range("2020-01-02", "2021-12-31")
    instr = [f"S{i:02d}" for i in range(15)]
    stock_rank = np.linspace(-1.0, 1.0, len(instr))

    def det_provider(expr: str, seg: str) -> pd.Series:
        dts = tr_dates if seg == "factor_train" else va_dates
        rows = []
        for d in dts:
            m_idx = (d.year - 2016) * 12 + d.month  # 1 .. 72
            # Make daily cross-sectional corr(f, y) alternate +1 / -1 by m_idx parity unless matched
            if expr == "F":
                rows.append(stock_rank)
            else:
                sign = 1.0 if (m_idx % 2 == 0) else -1.0
                rows.append(sign * stock_rank + 1e-4 * np.arange(len(instr)))
        arr = np.concatenate(rows)
        idx = pd.MultiIndex.from_product([dts, instr], names=["datetime", "instrument"])
        return pd.Series(arr, index=idx)

    macro_dir = tmp_path / "macro"
    macro_dir.mkdir()
    ref_months = pd.date_range("2015-10-01", "2021-12-01", freq="MS")

    # For M2_YOY (lag=+2M): macro(ref_month M) is used at target month T = M + 2.
    # Since (M + 2) has the SAME parity as M, setting M2_YOY(M) = +1 on even M and -1 on odd M gives corr == +1.0!
    # Whereas if M2_YOY wrongly used +1M lag, parity would flip and corr would be -1.0!
    m2_vals = [10.0 if (((d.year - 2016) * 12 + d.month) % 2 == 0) else 5.0 for d in ref_months]
    pd.DataFrame({"date": ref_months.strftime("%Y-%m-%d"), "value": m2_vals}).to_csv(macro_dir / "M2_YOY.csv", index=False)

    # For PMI (lag=+1M): target month T = M + 1 has OPPOSITE parity to M, so setting PMI(M) by parity of (M+1) gives +1.0!
    pmi_vals = [52.0 if ((((d.year - 2016) * 12 + d.month) + 1) % 2 == 0) else 48.0 for d in ref_months]
    pd.DataFrame({"date": ref_months.strftime("%Y-%m-%d"), "value": pmi_vals}).to_csv(macro_dir / "PMI.csv", index=False)

    # Block all network sockets to guarantee offline execution
    def _forbid_socket(*args, **kwargs):
        raise AssertionError("macro_ic_link attempted a network socket connection!")

    monkeypatch.setattr(socket, "socket", _forbid_socket)

    ctx = ToolContext(det_provider, "F", {}, None, macro_dir)
    res_m2 = call_tool("macro_ic_link", {"series": "M2_YOY"}, ctx)
    res_pmi = call_tool("macro_ic_link", {"series": "PMI"}, ctx)
    assert res_m2["publication_lag_months"] == 2
    assert res_m2["corr_monthly_ic_vs_macro"] > 0.99
    assert res_pmi["publication_lag_months"] == 1
    assert res_pmi["corr_monthly_ic_vs_macro"] > 0.99


def test_verify_synthetic_macro_cache_offline(tmp_path, monkeypatch, fake_ak):
    macro_dir = tmp_path / "macro"
    status, _ = fetch_all(macro_dir, ak_module=fake_ak)
    assert status == 0

    def _forbid_socket(*args, **kwargs):
        raise AssertionError("verify_offline_cache attempted network access!")

    monkeypatch.setattr(socket, "socket", _forbid_socket)
    code, report = verify_offline_cache(macro_dir)
    assert code == 0, report
    assert set(report["verified"].keys()) == {"PMI", "M2_YOY", "CPI_YOY", "TSF_INC"}
    assert not (macro_dir / "TSF_YOY.csv").exists()

    # Changing valid CSV content must invalidate the locally generated digest.
    pmi = macro_dir / "PMI.csv"
    pmi.write_text(pmi.read_text().replace("50.5", "51.5", 1))
    code, report = verify_offline_cache(macro_dir)
    assert code == 1
    assert "sha256 mismatch" in report["errors"]["PMI"]
