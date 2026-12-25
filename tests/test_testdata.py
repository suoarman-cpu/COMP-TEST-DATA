"""시험 데이터 역산과 시험비교 시트를 검증한다."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import replace

import pytest

from turbochiller import CycleInput, solve
from turbochiller.testdata import (RHO_CP_CHILLED, RHO_CP_COOLING, TestPoint,
                                   analyse)

openpyxl = pytest.importorskip("openpyxl")

#: 시험비교 시트에서 측정값이 놓이는 줄 (B15 부터)
ORDER = ("rpm", "chilled_flow", "chilled_in", "chilled_out", "power",
         "p1", "t1", "p2", "t2", "p3", "t3", "p4", "t4", "t5", "t7",
         "cooling_flow", "cooling_in", "cooling_out")


def _measured(ref: str, eta1: float, eta2: float, wire: float) -> TestPoint:
    """효율을 아는 사이클에서 '측정값' 을 만든다."""
    r = solve(CycleInput(refrigerant=ref, eta_is_stage1=eta1,
                         eta_is_stage2=eta2, eta_wire_to_shaft=wire), stages=2)
    s = r.state
    return TestPoint(
        ref, r.inp.qe_kw / (RHO_CP_CHILLED * 5) * 3600, 12.0, 7.0,
        r.shaft_power / wire, s(1).p, s(1).t, s(2).p, s(2).t, s(3).p, s(3).t,
        s(4).p, s(4).t, s(5).t, s(7).t,
        r.qc / (RHO_CP_COOLING * 5) * 3600, 35.0, 40.0)


@pytest.mark.parametrize("ref", ["R1234ze(E)", "R134a", "R513B"])
def test_known_efficiency_comes_back(ref) -> None:
    """효율을 알고 만든 측정값이면 그 효율이 그대로 나와야 한다."""
    a = analyse(_measured(ref, 0.77, 0.74, 0.90))
    assert a.eta1 == pytest.approx(0.77, abs=1e-4)
    assert a.eta2 == pytest.approx(0.74, abs=1e-4)
    assert a.wire_to_shaft == pytest.approx(0.90, abs=0.002)
    assert abs(a.heat_balance) < 0.2


def test_thermometer_error_estimate_is_realistic() -> None:
    """추정한 효율 오차가, 온도를 실제로 틀리게 넣었을 때와 비슷해야 한다."""
    m = _measured("R134a", 0.8, 0.8, 0.89)
    base = analyse(m, dt=0.2, dp=0.0)
    off = analyse(replace(m, t2=m.t2 + 0.2))
    real = abs(off.eta1 / base.eta1 - 1)
    assert 0.5 * real < base.eta1_error < 2.0 * real


@pytest.fixture(scope="module")
def workbook(tmp_path_factory) -> str:
    from excel.make_impeller import main

    return main(str(tmp_path_factory.mktemp("tst")))


def _run(workbook: str, tmp_path, m: TestPoint | None, gauge: bool = False):
    wb = openpyxl.load_workbook(workbook)
    ws = wb["시험비교"]
    if m is not None:
        wb["계산"]["B4"] = m.refrigerant
        ws["B13"] = "게이지압" if gauge else "절대압"
        for i, key in enumerate(ORDER):
            v = 18000 if key == "rpm" else getattr(m, key)
            if gauge and key in ("p1", "p2", "p3", "p4"):
                v -= ws["B14"].value
            ws[f"B{15 + i}"] = v
    path = tmp_path / "case.xlsx"
    wb.save(path)
    subprocess.run(
        ["soffice", f"-env:UserInstallation=file://{tmp_path}/lo", "--headless",
         "--convert-to", "xlsx:Calc MS Excel 2007 XML", "--outdir",
         str(tmp_path / "out"), str(path)], capture_output=True, timeout=200)
    ws = openpyxl.load_workbook(tmp_path / "out" / "case.xlsx",
                                data_only=True)["시험비교"]
    for row in ws.iter_rows():
        for c in row:
            assert not str(c.value).startswith("#"), f"{c.coordinate}: {c.value}"
    rows: dict = {}
    for r in range(35, ws.max_row + 1):         # 같은 이름이면 위쪽 줄을 쓴다
        rows.setdefault(ws[f"A{r}"].value, r)
    return ws, rows


needs_office = pytest.mark.skipif(shutil.which("soffice") is None,
                                  reason="LibreOffice 가 필요하다")


@needs_office
@pytest.mark.parametrize("ref,gauge", [("R1234ze(E)", False), ("R513B.mix", True)])
def test_sheet_matches_engine(workbook, tmp_path, ref, gauge) -> None:
    m = _measured(ref, 0.76, 0.73, 0.88)
    if gauge:
        m = replace(m, t7=None, cooling_flow=None)      # 선택 항목을 비운 경우
    ws, at = _run(workbook, tmp_path, m, gauge)
    a = analyse(m)
    for label, value, tol in (
            ("COP", a.cop, 1e-3), ("냉동능력", a.capacity, 1e-3),
            ("1단 실제 헤드", a.work1, 3e-3), ("2단 실제 헤드", a.work2, 3e-3),
            ("1단 냉매유량", a.mass_flow1, 1e-3),
            ("이코노마이저 유량비", a.econ_ratio, 3e-3),
            ("흡입 체적유량", a.volume_flow, 1e-3),
            ("1단 효율의 오차", a.eta1_error, 0.05)):
        assert ws[f"B{at[label]}"].value == pytest.approx(value, rel=tol), label
    assert ws["B8"].value == pytest.approx(a.eta1, abs=0.002)
    assert ws["B9"].value == pytest.approx(a.eta2, abs=0.002)
    assert ws["B10"].value == "정상"


@needs_office
def test_impossible_measurement_is_flagged(workbook, tmp_path) -> None:
    """냉매가 받은 일이 소비전력보다 크면 측정이 틀린 것이다."""
    m = _measured("R134a", 0.8, 0.8, 0.89)
    ws, at = _run(workbook, tmp_path, replace(m, power=m.power * 0.8))
    assert ws[f"D{at['냉매 일 ÷ 소비전력']}"].value == "확인"
    assert ws["B10"].value.startswith("확인")


@needs_office
def test_missing_measurement_asks_for_it(workbook, tmp_path) -> None:
    m = _measured("R134a", 0.8, 0.8, 0.89)
    ws, _at = _run(workbook, tmp_path, replace(m, t2=None))
    assert ws["B10"].value == "값을 채우세요"
