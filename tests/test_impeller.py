"""임펠러 설계 계산과 엑셀 시트를 검증한다."""

from __future__ import annotations

import shutil

import pytest

from turbochiller import CycleInput, solve
from turbochiller.impeller import (Assumptions, StageDuty, StageGeometry,
                                   analyse_stage, design, duties_from_cycle,
                                   external_loss, wiesner_slip)

openpyxl = pytest.importorskip("openpyxl")

G = StageGeometry


@pytest.fixture(scope="module")
def duties():
    return duties_from_cycle(solve(CycleInput(refrigerant="R134a"), stages=2))


def test_eckardt_impeller_work_matches_measurement() -> None:
    """공개된 실제 임펠러(에카르트 O)의 실측 일을 재현해야 한다.

    D2 400, b2 26, 흡입구 280/90 mm, 반경 깃 20 개, 14000 rpm, 공기 5.31 kg/s
    에서 실측 전압력비 2.094, 단열효율 0.88. 외부손실은 이 프로그램의
    기본 가정을 그대로 쓴다 (맞추려고 조정하지 않았다).
    """
    duty = StageDuty("Air", 5.31, 14.95, 101.325, 101.325 * 2.094, 0.88)
    r = analyse_stage(duty, 14000, G(400, 26, 280, 90, 0, 20))
    assert r.u2 == pytest.approx(293.2, abs=0.2)
    assert r.head_ratio == pytest.approx(1.0, abs=0.02)


def test_both_stages_share_one_shaft(duties) -> None:
    """1단과 2단은 직결이다. 회전수가 다르면 안 된다."""
    a, b = design(duties)
    assert a.rpm == b.rpm


def test_recommended_size_does_the_required_work(duties) -> None:
    for r in design(duties):
        assert r.head_ratio == pytest.approx(1.0, abs=1e-3)


def test_smaller_wheel_falls_short_and_slower_wheel_grows(duties) -> None:
    base = design(duties)[0]
    small = analyse_stage(duties[0], base.rpm, G(d2=base.d2 * 0.9, b2=base.b2))
    assert small.head_ratio < 0.9
    slow = analyse_stage(duties[0], base.rpm / 2)
    assert slow.d2 == pytest.approx(base.d2 * 2, rel=1e-6)


def test_euler_work(duties) -> None:
    """오일러 식: 일 = U2·Cθ2·(1+외부손실)."""
    r = design(duties)[0]
    assert r.head_achieved * 1000 == pytest.approx(
        r.u2 * r.ctheta2 * (1 + Assumptions().parasitic), rel=1e-9)
    assert 0.8 < wiesner_slip(40, 16) < 0.95


def test_nasa_compressor_design_point() -> None:
    """NASA TM X-71719 의 설계점(압력비 4.08, 58500 rpm)을 재현해야 한다.

    출구 막힘은 원문에 값이 없다. 0 이면 헤드가 0.1%, 이 프로그램의 기본값
    10% 이면 3% 안에서 맞는다.
    """
    duty = StageDuty("Air", 0.59, 302.8 - 273.15, 99.8, 99.8 * 4.08, 0.775)
    geometry = G(166.4, 4.01, 89.5, 50.8, 30, 18)
    for blockage, tol in ((0.0, 0.005), (0.10, 0.03)):
        r = analyse_stage(duty, 58500, geometry, Assumptions(
            parasitic=0.025, exit_blockage=blockage))
        assert r.head_ratio == pytest.approx(1.0, abs=tol)
        assert r.u2 == pytest.approx(509.6, rel=2e-3)
        assert r.w1s == pytest.approx(304.7, rel=5e-3)
        assert r.m1s_rel == pytest.approx(0.88, abs=0.01)
        assert r.alpha2 == pytest.approx(70.4, abs=3.0)


def test_assumed_external_loss_agrees_with_the_nasa_equations(duties) -> None:
    for r, duty in zip(design(duties), duties):
        assert external_loss(r, duty.mass_flow) == pytest.approx(
            Assumptions().parasitic, abs=0.01)


needs_office = pytest.mark.skipif(shutil.which("soffice") is None,
                                  reason="LibreOffice 가 필요하다")

CASES = [
    ("R1234ze(E)", None, (G(), G())),
    ("R513B.mix", 15000, (G(190, 6, 85, 40, 30, 18), G(180, 5, 80, 40, 50, 14))),
    ("R134a", 18000, (G(d2=150), G(d2=170, dh=30))),
]


@pytest.fixture(scope="module")
def workbook(tmp_path_factory) -> str:
    from excel.make_impeller import main

    return main(str(tmp_path_factory.mktemp("imp")))


@needs_office
@pytest.mark.parametrize("refrigerant,rpm,geometry", CASES)
def test_sheet_matches_engine(workbook, tmp_path, refrigerant, rpm,
                              geometry) -> None:
    from test_excel import _recalc

    path = tmp_path / "case.xlsx"
    wb = openpyxl.load_workbook(workbook)
    wb["계산"]["B4"] = refrigerant
    ws = wb["임펠러"]
    ws["B18"] = rpm
    keys = ("d2", "b2", "d1s", "dh", "beta2b", "blades")
    for col, g in zip("BC", geometry):
        for row, key in zip(range(19, 25), keys):
            ws[f"{col}{row}"] = getattr(g, key)
    wb.save(path)
    _recalc(str(path))                      # 오류 칸이 있으면 여기서 걸린다

    ws = openpyxl.load_workbook(path, data_only=True)["임펠러"]
    rows = {ws[f"A{r}"].value: r for r in range(26, ws.max_row + 1)}
    engine = design(
        duties_from_cycle(solve(CycleInput(refrigerant=refrigerant), stages=2)),
        rpm, list(geometry))
    names = {"출구 주속 U2": "u2", "출구 반경속도 Cm2": "cm2",
             "출구 선회속도 Cθ2": "ctheta2", "달성 헤드": "head_achieved",
             "임펠러 출구 정압": "p2", "임펠러 출구 밀도": "rho2",
             "입구 축속도 Cm1": "cm1", "비속도": "specific_speed",
             "출구 절대 마하수": "m2", "흡입구 상대 마하수": "m1s_rel",
             "감속비 W1s/W2": "diffusion"}
    for res, value, used in zip(engine, "BC", "HI"):
        for label, attr in names.items():
            assert ws[f"{value}{rows[label]}"].value == pytest.approx(
                getattr(res, attr), rel=0.01), label
        for row, attr in zip(range(18, 23), ("rpm", "d2", "b2", "d1s", "dh")):
            assert ws[f"{used}{row}"].value == pytest.approx(
                getattr(res, attr), rel=0.005), attr


def test_impeller_file_shows_only_working_sheets(workbook) -> None:
    wb = openpyxl.load_workbook(workbook)
    assert [n for n in wb.sheetnames
            if wb[n].sheet_state == "visible"] == [
                "계산", "임펠러", "시험비교", "부분부하", "근거"]
    assert len(wb["임펠러"]._charts) == 2
