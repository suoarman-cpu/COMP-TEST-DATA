"""부분부하 시트가 파이썬 계산(standards.iplv)과 같은 답을 내는지 본다."""

from __future__ import annotations

import math
import sys
from pathlib import Path

import openpyxl
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
openpyxl = pytest.importorskip("openpyxl")

from excel.rules import evaluate  # noqa: E402
from turbochiller import CycleInput, PartLoadData, iplv, solve  # noqa: E402
from turbochiller.retrofit import retrofit  # noqa: E402
from turbochiller.cycle import KW_PER_RT  # noqa: E402
from turbochiller.standards import (ASHRAE_CURVES, LOADS, TABLE_6,  # noqa: E402
                                    entering_temperature, relative_cop)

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
    rows = {wb["부분부하"][f"A{r}"].value: r for r in range(29, 47)}
    values, _ = evaluate(str(path))

    def get(label, col=2):
        return values["부분부하", rows.get(label, label), col]
    return get


def _same(get, engine) -> None:
    for col, p in enumerate(engine.points, start=2):
        for label, want in (("응축온도", p.t_cond), ("COP", p.cop),
                            ("냉동톤당 전력", p.kw_per_rt),
                            ("소비전력", p.input_power)):
            assert get(label, col) == pytest.approx(want, rel=2e-3), (label, col)
        assert abs(get("에너지 수지 오차", col)) < 2e-3
    assert get(6) == pytest.approx(engine.iplv_cop, rel=1e-3)
    assert get(7) == pytest.approx(KW_PER_RT / get(6), rel=1e-9)


@pytest.mark.parametrize("medium", ["air", "water"])
def test_nplv_equations_give_the_standard_table(medium) -> None:
    """AHRI 식 23·24 에 표준 정격 온도를 넣으면 표 6 이 나와야 한다."""
    got = [entering_temperature(medium, x, TABLE_6[medium][0]) for x in LOADS]
    assert got == pytest.approx(TABLE_6[medium], abs=1e-9)


@pytest.mark.parametrize("key", ASHRAE_CURVES)
def test_curves_reproduce_their_published_iplv(key) -> None:
    """곡선에 규정 최소 정격 COP 를 넣으면 규정 최소 IPLV 가 나와야 한다.

    ASHRAE 는 이 곡선을 그 기종의 최소 효율에 맞춰 만들었다. 계수를 하나라도
    잘못 옮기면 여기서 걸린다. 곡선은 화씨 조건(44 °F)에서 만들어졌다.
    """
    medium, path = key
    c = ASHRAE_CURVES[key]
    lwt, t100 = 6.667, TABLE_6[medium][0]
    if medium == "water":
        t100 = (85 - 32) / 1.8
    temps = {"air": TABLE_6["air"],
             "water": [(f - 32) / 1.8 for f in (85, 75, 65, 65)]}[medium]
    got = sum(w * c.min_cop * relative_cop(medium, path, x, t, lwt, t100)
              for w, x, t in zip((0.01, 0.42, 0.45, 0.12), LOADS, temps))
    assert got == pytest.approx(c.min_iplv, rel=0.01)


#: 냉각 방식(B5)별 (방식, 냉각 입구온도, 엔진에 넣을 approach, 이름)
#: 수냉은 approach 3 K 가 출구(입구+5 K) 기준이라 입구 기준으로는 8 K 다.
COOLING = {"공랭": ("air", 35.0, 15.0, "IPLV"),
           "수냉 국내": ("water", 32.0, 8.0, "NPLV"),
           "수냉 AHRI": ("water", 30.0, 8.0, "IPLV")}


@pytest.mark.parametrize("path", "AB")
@pytest.mark.parametrize("kind", COOLING)
@pytest.mark.parametrize("fluid", FLUIDS)
def test_sheet_matches_engine(master, tmp_path, fluid, kind, path) -> None:
    medium, t_in, approach, name = COOLING[kind]
    get = _solve(master, tmp_path, {"B4": fluid, "B5": kind},
                 {"B16": f"Path {path}", "B17": 12})
    inp = CycleInput(refrigerant=fluid, cooling_medium_in=t_in,
                     cond_approach=approach)
    _same(get, iplv(inp, 2, medium, path, aux_kw=12))
    other = iplv(inp, 2, medium, "B" if path == "A" else "A", aux_kw=12)
    assert get(9) == pytest.approx(other.iplv_cop, rel=1e-3)
    assert get(6, 1) == f"{name} (COP)"
    assert get(12) == "-"


@pytest.mark.parametrize("kind", COOLING)
def test_swap_sheet_matches_engine(master, tmp_path, kind) -> None:
    """냉매교체 시트는 turbochiller 의 R134a 기준 비교와 같아야 한다."""
    _medium, t_in, approach, _name = COOLING[kind]
    _solve(master, tmp_path, {"B5": kind})
    values, _ = evaluate(str(tmp_path / "case.xlsx"))
    base = CycleInput(refrigerant="R134a", cooling_medium_in=t_in,
                      cond_approach=approach)
    order = ["R134a"] + [f for f in FLUIDS if f != "R134a"]
    _machine, points = retrofit(base, order, stages=2)

    def cell(row, col):
        return values["냉매교체", row, col]

    for k, (fluid, p) in enumerate(zip(order, points)):
        own = solve(base.at(refrigerant=fluid), stages=2)
        assert cell(7 + k, 2) == pytest.approx(own.input_power, rel=2e-3)
        speed = math.sqrt(p.work_required / p.work_available)
        assert cell(23 + k, 2) == pytest.approx(speed, rel=2e-3)
        assert cell(23 + k, 3) == pytest.approx(p.capacity_rt * speed, rel=3e-3)
        assert cell(23 + k, 4) == pytest.approx(p.input_power * speed, rel=3e-3)
        if p.head_margin < -0.005:
            assert cell(15 + k, 2) == cell(15 + k, 3) == "-"
            assert cell(15 + k, 6) == "응축압력 못 만듦"
        else:
            assert cell(15 + k, 2) == pytest.approx(p.capacity_rt, rel=3e-3)
            assert cell(15 + k, 3) == pytest.approx(p.input_power, rel=3e-3)


@pytest.mark.parametrize("aux, verdict", [(0, "만족"), (12, "미달")])
def test_korean_minimum_cop_verdict(master, tmp_path, aux, verdict) -> None:
    get = _solve(master, tmp_path, {"B5": "수냉 국내"}, {"B17": aux})
    values, _ = evaluate(str(tmp_path / "case.xlsx"))
    src = openpyxl.load_workbook(master, read_only=True)["근거"]
    row = next(i for i, line in enumerate(src.iter_rows(values_only=True), 1)
               if line and line[0] == "국내 최저소비효율 (COP)")
    assert values["근거", row, 3] == 5.02
    assert values["근거", row, 7] == verdict


def test_full_load_equals_the_calc_sheet(master, tmp_path) -> None:
    """100% 부하는 [계산] 시트와 같은 답이어야 한다."""
    get = _solve(master, tmp_path, {"B21": 33, "B25": 0.77})
    values, _ = evaluate(str(tmp_path / "case.xlsx"))
    assert get("COP") == pytest.approx(values["계산", 7, 2], rel=1e-9)
    assert get("흡입 체적유량") == pytest.approx(values["계산", 10, 2], rel=1e-9)
    assert get("필요 회전수 비") == get("유량계수 비") == 1
    assert get(6, 1) == "NPLV (COP)"


def test_direct_input_replaces_the_curve(master, tmp_path) -> None:
    """직접 입력은 그 효율로 사이클을 풀고, 빈 칸이 있으면 답을 내지 않는다."""
    data = [PartLoadData(0.79, 0.78, 0.88, 11, 0.9, 8.0),
            PartLoadData(0.74, 0.73, 0.86, 7, 0.7, 5.0),
            PartLoadData(0.60, 0.58, 0.80, 4, 0.5, 3.0)]
    part = {"B15": "직접 입력", "B17": 10}
    for col, d in zip("CDE", data):
        for r, v in zip(range(21, 27), (d.eta1, d.eta2, d.wire_to_shaft,
                                        d.cond_approach, d.evap_approach,
                                        d.aux_kw)):
            part[f"{col}{r}"] = v
    get = _solve(master, tmp_path, {"B4": "R1234ze(E)"}, part)
    _same(get, iplv(CycleInput(), 2, measured=tuple(data), aux_kw=10))

    part["D22"] = None
    get = _solve(master, tmp_path, {"B4": "R1234ze(E)"}, part)
    assert get(6) == get(7) == get("COP", 4) == "입력 필요"
    assert isinstance(get("COP", 3), float)


def test_sources_sheet_flags_changed_inputs(master, tmp_path) -> None:
    """근거 시트는 입력이 원문 값과 달라지면 '다름' 이라고 적는다."""
    _solve(master, tmp_path, {"B18": 8})
    path = str(tmp_path / "case.xlsx")
    values, _ = evaluate(path)
    ws = openpyxl.load_workbook(path)["근거"]
    marks = {ws[f"A{r}"].value: values.get(("근거", r, 7))
             for r in range(11, ws.max_row + 1)}
    assert marks["냉수 출구온도"] == "다름"
    assert [k for k, v in marks.items() if v == "다름"] == [
        "냉수 출구온도", "소비전력의 범위"]
