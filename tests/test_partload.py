"""부분부하 시트가 파이썬 계산(standards.iplv)과 같은 답을 내는지 본다."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
openpyxl = pytest.importorskip("openpyxl")

from excel.rules import evaluate  # noqa: E402
from turbochiller import CycleInput, iplv  # noqa: E402
from turbochiller.standards import LoadCondition  # noqa: E402

FLUIDS = ["R1234ze(E)", "R134a", "R1234yf", "R513A.mix", "R513B.mix"]


@pytest.fixture(scope="module")
def master(tmp_path_factory) -> str:
    from excel.make_all import main

    return main(str(tmp_path_factory.mktemp("part")))


def _solve(master, tmp_path, calc=None, part=None):
    """칸을 바꿔 다시 계산하고, 줄 이름으로 값을 찾는 함수를 돌려준다."""
    path = tmp_path / "case.xlsx"
    wb = openpyxl.load_workbook(master)
    for cell, v in (calc or {}).items():
        wb["계산"][cell] = v
    for cell, v in (part or {}).items():
        wb["부분부하"][cell] = v
    wb.save(path)
    rows = {wb["부분부하"][f"A{r}"].value: r for r in range(24, 48)}
    values, _ = evaluate(str(path))

    def get(label, col=2):
        return values["부분부하", rows.get(label, label), col]
    return get


def _same(get, engine) -> None:
    for col, p in enumerate(engine.points, start=2):
        for label, want in (("응축온도", p.condition.t_cond), ("COP", p.cop),
                            ("냉동톤당 전력", p.kw_per_rt),
                            ("소비전력", p.result.input_power)):
            assert get(label, col) == pytest.approx(want, rel=2e-3), (label, col)
        assert abs(get("에너지 수지 오차", col)) < 2e-3
    assert get(6) == pytest.approx(engine.iplv_cop, rel=1e-3)
    assert get(7) == pytest.approx(3.516 / get(6), rel=1e-9)


@pytest.mark.parametrize("medium", ["air", "water"])
@pytest.mark.parametrize("fluid", FLUIDS)
def test_sheet_matches_engine(master, tmp_path, fluid, medium) -> None:
    get = _solve(master, tmp_path, {"B4": fluid},
                 {"B13": "수냉" if medium == "water" else "공랭"})
    _same(get, iplv(CycleInput(refrigerant=fluid), 2, medium))
    assert get(6, 1) == "IPLV (COP)"


def test_full_load_equals_the_calc_sheet(master, tmp_path) -> None:
    """기본값에서는 두 시트의 조건이 같으므로 답도 같아야 한다."""
    get = _solve(master, tmp_path)
    values, _ = evaluate(master)
    assert get("COP") == pytest.approx(values["계산", 7, 2], rel=1e-9)
    assert get("흡입 체적유량") == pytest.approx(values["계산", 10, 2], rel=1e-9)
    assert get("필요 회전수 비") == get("유량계수 비") == 1


def test_user_values_win_over_the_standard_ones(master, tmp_path) -> None:
    """파란 칸에 넣은 값이 쓰이고, 온도를 바꾸면 NPLV 로 이름이 바뀐다."""
    get = _solve(master, tmp_path, {"B25": 0.82, "B26": 0.78}, {
        "D17": 22, "E18": 5, "C20": 0.8, "C21": 0.8})
    table = (LoadCondition(1.0, 35, 15), LoadCondition(.75, 27, 10),
             LoadCondition(.5, 22, 7), LoadCondition(.25, 13, 5))

    def curve(load, rated):
        return 0.8 if load == 0.75 else rated * (1 - 0.45 * (1 - load) ** 2)

    _same(get, iplv(CycleInput(eta_is_stage1=0.82, eta_is_stage2=0.78), 2,
                    conditions=table, eta_curve=curve))
    assert get(6, 1) == "NPLV (COP)"
