"""규격 조건과 부분부하 효율(IPLV) 계산.

근거로 삼은 원문
  - AHRI 551/591-2026 (SI) : Table 4(정격 조건), Table 6(부분부하 조건),
    식 22(가중치), 식 23·24(NPLV 온도), 부속서 D(kW/RT 합산)
  - ANSI/ASHRAE/IES 90.1-2019 Addendum bd, 부속서 J : 부하와 온도에 따른
    냉동기 소비전력 곡선 (Table J-1, J-3, J-4)

부분부하 효율을 재지 않았으면 ASHRAE 곡선을 쓴다. 이 곡선은 "실제 기계
자료를 모를 때 쓰라" 고 규격이 준 대표 성능이지, 이 기계의 성능이 아니다.
재거나 예측한 효율이 있으면 measured 로 넘긴다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Optional

from .cycle import KW_PER_RT, CycleInput, CycleResult, solve

#: 부하율과 가중치 (AHRI 551/591-2026 식 22)
LOADS = (1.00, 0.75, 0.50, 0.25)
IPLV_WEIGHTS = (0.01, 0.42, 0.45, 0.12)

#: IPLV 표준 조건 (Table 6): 냉수 출구온도와 100% 부하의 냉각 입구온도
STANDARD_LWT = 7.0
STANDARD_ENTERING = {"air": 35.0, "water": 30.0}

#: Table 6 의 부하별 냉각 입구온도 [°C]. 식 23·24 가 이 값을 내야 한다.
TABLE_6 = {"air": (35.0, 27.0, 19.0, 13.0), "water": (30.0, 24.5, 19.0, 19.0)}


def entering_temperature(medium: str, load: float, t100: float) -> float:
    """부하별 냉각 입구온도 [°C]. AHRI 551/591-2026 식 23(공랭), 24(수냉)."""
    if medium == "air":
        if load <= 0.3125:
            return 13.0
        return 16.0 / 11.0 * (t100 - 13.0) * (load - 0.3125) + 13.0
    if load <= 0.5:
        return 19.0
    return 2.0 * (t100 - 19.0) * (load - 0.5) + 19.0


@dataclass(frozen=True)
class ChillerCurve:
    """ASHRAE 90.1 부속서 J 의 성능 곡선 한 벌. 온도는 °F 로 넣는다."""

    name: str
    eir_t: tuple[float, ...]        # 온도에 따른 소비전력비
    cap_t: tuple[float, ...]        # 온도에 따른 냉동능력비
    eir_plr: tuple[float, ...]      # 부하에 따른 소비전력비
    min_cop: float                  # 그 기종의 규정 최소 효율 (정격 COP)
    min_iplv: float                 #                          (IPLV COP)
    tons: tuple[float, float]       # 곡선이 정해진 용량 범위 [RT]


def _surface(c: tuple[float, ...], x: float, y: float) -> float:
    return c[0] + c[1] * x + c[2] * x * x + c[3] * y + c[4] * y * y + c[5] * x * y


#: (냉각 방식, Path) → 곡선. 90.1-2019 Addendum bd, Table J-1 과 J-4.
#: 수냉은 '원심', 공랭은 압축기 종류를 나누지 않은 '공랭식' 전체의 곡선이다.
ASHRAE_CURVES = {
    ("water", "A"): ChillerCurve(
        "H", (0.474969, -0.036087, 0.000223, 0.030749, -0.000178, 0.000094),
        (-0.454052, 0.056252, -0.000669, 0.000736, -0.000099, 0.000249),
        (0.304206, 0.073866, 0.621457, 0.0),
        KW_PER_RT / 0.610, KW_PER_RT / 0.550, (0, 300)),
    ("water", "B"): ChillerCurve(
        "S", (0.582513, -0.033786, 0.000227, 0.027678, -0.000157, 0.000067),
        (0.015941, 0.049796, -0.000573, -0.007266, -0.000041, 0.000219),
        (0.064979, 0.151829, 0.779131, 0.0),
        KW_PER_RT / 0.635, KW_PER_RT / 0.400, (150, 300)),
    ("air", "A"): ChillerCurve(
        "B", (1.872341, -0.041886, 0.000442, -0.006710, 0.000123, -0.000086),
        (-1.153535, 0.075066, -0.000622, 0.009777, -0.000071, -0.000057),
        (0.118081, 0.107477, 1.570838, -0.794051),
        10.1 / 3.412142, 14.0 / 3.412142, (150, 1e9)),
    ("air", "B"): ChillerCurve(
        "L", (1.673814, -0.041178, 0.000429, -0.003424, 0.000109, -0.000084),
        (-0.939345, 0.074488, -0.000615, 0.005127, -0.000048, -0.000048),
        (0.095711, 0.009903, 1.543396, -0.646737),
        9.7 / 3.412142, 16.1 / 3.412142, (150, 1e9)),
}

#: 곡선이 유효한 온도 [°C] (Table J-3): 냉수 출구, 냉각 입구(공랭/수냉)
CURVE_LWT = (4.0, 16.0)
CURVE_ENTERING = {"air": (12.8, 52.0), "water": (12.8, 40.0)}


def relative_cop(medium: str, path: str, load: float, t_in: float, lwt: float,
                 t100: float) -> float:
    """100% 부하 COP 에 대한 그 부하 COP 의 비율 (ASHRAE 90.1 부속서 J)."""
    c = ASHRAE_CURVES[medium, path]
    x = lwt * 1.8 + 32.0

    def cop(ld: float, t: float) -> float:
        y = t * 1.8 + 32.0
        # 부하율은 '그 온도에서 낼 수 있는 능력' 에 대한 비율이다
        plr = ld * _surface(c.cap_t, x, t100 * 1.8 + 32.0) / _surface(c.cap_t, x, y)
        k = c.eir_plr
        power = k[0] + k[1] * plr + k[2] * plr ** 2 + k[3] * plr ** 3
        return plr / (_surface(c.eir_t, x, y) * power)

    return cop(load, t_in) / cop(1.0, t100)


@dataclass(frozen=True)
class PartLoadData:
    """재거나 예측한 부분부하 한 점. '직접 입력' 에 쓴다."""

    eta1: float                     # 1단 단열효율
    eta2: float                     # 2단 단열효율
    wire_to_shaft: float
    cond_approach: float            # [K]
    evap_approach: float            # [K]
    aux_kw: float = 0.0             # 팬·제어 전력 [kW]


@dataclass
class LoadPoint:
    """부분부하 한 점의 계산 결과."""

    load: float
    medium_in: float                # 냉각 입구온도 [°C]
    result: CycleResult             # 그 온도에서의 사이클
    input_power: float              # 보조전력까지 더한 소비전력 [kW]

    @property
    def t_cond(self) -> float:
        return self.result.inp.tc

    @property
    def qe(self) -> float:
        return self.result.qe

    @property
    def cop(self) -> float:
        return self.qe / self.input_power

    @property
    def kw_per_rt(self) -> float:
        return KW_PER_RT / self.cop


@dataclass
class IplvResult:
    """IPLV 계산 결과."""

    points: list[LoadPoint]
    iplv_cop: float
    iplv_kw_per_rt: float
    medium: str
    path: str
    name: str                       # 표준 조건이면 IPLV, 아니면 NPLV
    basis: str                      # 부분부하 효율의 근거

    def __str__(self) -> str:
        return (f"{self.name} (COP 기준) = {self.iplv_cop:.3f}, "
                f"{self.iplv_kw_per_rt:.4f} kW/RT")


def iplv(
    inp: CycleInput,
    stages: int = 2,
    medium: Literal["air", "water"] = "air",
    path: Literal["A", "B"] = "B",
    measured: Optional[tuple[PartLoadData, PartLoadData, PartLoadData]] = None,
    aux_kw: float = 0.0,
) -> IplvResult:
    """AHRI 551/591 방식의 IPLV (조건이 표준이 아니면 NPLV) 를 계산한다.

    100% 부하는 inp 의 조건 그대로 사이클을 푼다. 나머지 부하는
      - measured 가 없으면 ASHRAE 90.1 곡선의 COP 비율을 곱하고,
      - 있으면 (75·50·25% 순서) 그 효율로 사이클을 다시 푼다.
    """
    t100, lwt = inp.cooling_medium_in, inp.chilled_water_out
    points: list[LoadPoint] = []
    for k, load in enumerate(LOADS):
        t_in = entering_temperature(medium, load, t100)
        d = measured[k - 1] if measured and k else None
        case = inp.at(
            capacity_rt=inp.capacity_rt * load, cooling_medium_in=t_in,
            t_cond=None, t_subcond=None,
            # 자료가 없으면 유량과 UA 가 일정한 열교환기로 본다. 그러면
            # 온도효율이 일정해 approach 가 부하에 비례한다 (ε-NTU).
            cond_approach=d.cond_approach if d else inp.cond_approach * load,
            evap_approach=d.evap_approach if d else inp.evap_approach * load,
            eta_is_stage1=d.eta1 if d else inp.eta_is_stage1,
            eta_is_stage2=d.eta2 if d else inp.eta_is_stage2,
            eta_wire_to_shaft=d.wire_to_shaft if d else inp.eta_wire_to_shaft,
        )
        res = solve(case, stages=stages)
        power = res.input_power + (d.aux_kw if d else aux_kw)
        if k and not measured:
            ratio = relative_cop(medium, path, load, t_in, lwt, t100)
            power = res.qe / (points[0].cop * ratio)
        points.append(LoadPoint(load, t_in, res, power))

    cop = sum(w * p.cop for w, p in zip(IPLV_WEIGHTS, points))
    # COP 는 가중 산술평균, kW/RT 는 가중 조화평균이다 (부속서 D 식 D1·D2).
    kw = 1.0 / sum(w / p.kw_per_rt for w, p in zip(IPLV_WEIGHTS, points))
    standard = (abs(t100 - STANDARD_ENTERING[medium]) < 0.005
                and abs(lwt - STANDARD_LWT) < 0.005)
    curve = ASHRAE_CURVES[medium, path].name
    return IplvResult(points, cop, kw, medium, path,
                      "IPLV" if standard else "NPLV",
                      "직접 입력" if measured
                      else f"ASHRAE 90.1 부속서 J 곡선 {curve} (Path {path})")
