"""시험 데이터에서 성능을 거꾸로 구한다.

압축기 앞뒤의 압력·온도를 재면 단열효율이 나오고, 냉수 쪽 열량으로 냉매
유량을 알 수 있다. 그 둘로 압축 동력을 구해 전력계 값과 견준다.

가정
  - 증발기 출구 엔탈피 = 1단 흡입 엔탈피 (흡입관 열손실 무시)
  - 응축기 압력 = 2단 토출 압력 (토출관 압력손실 무시)
  - 이코노마이저에서 나온 증기는 중간압 포화증기
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from . import props

#: 물의 밀도·비열 다항식 계수 (AHRI 551/591-2026 식 37, 38). 낮은 차수부터.
WATER_DENSITY = (1000.2, 4.6734e-2, -7.3948e-3, 4.0229e-5, -1.2556e-7)
WATER_CP = (4.2160, -3.1103e-3, 9.4433e-5, -1.3901e-6, 1.0770e-8, -3.2220e-11)


def water_heat(flow: float, t_in: float, t_out: float) -> float:
    """물이 잃은 열량 [kW]. 데워졌으면 음수다. flow 는 m³/h.

    밀도는 입구온도에서, 비열은 입·출구 평균온도에서 구한다
    (AHRI 551/591-2026 의 5.1.3 과 5.1.4).
    """
    mean = (t_in + t_out) / 2.0
    rho = sum(c * t_in ** k for k, c in enumerate(WATER_DENSITY))
    cp = sum(c * mean ** k for k, c in enumerate(WATER_CP))
    return flow / 3600.0 * rho * cp * (t_in - t_out)


@dataclass
class TestPoint:
    """측정값. 압력은 절대압 kPa, 온도 °C, 유량 m³/h, 전력 kW."""

    __test__ = False                    # pytest 가 시험 클래스로 오해하지 않게

    refrigerant: str
    chilled_flow: float
    chilled_in: float
    chilled_out: float
    power: float
    p1: float
    t1: float
    p2: float
    t2: float
    p3: float
    t3: float
    p4: float
    t4: float
    t5: float                           # 응축기 출구 액
    t7: float | None = None             # 이코노마이저 출구 액 (없으면 포화액)
    cooling_flow: float | None = None
    cooling_in: float | None = None
    cooling_out: float | None = None


@dataclass
class TestResult:
    __test__ = False

    capacity: float                     # [kW]
    eta1: float
    eta2: float
    work1: float                        # 실제 헤드 [kJ/kg]
    work2: float
    mass_flow1: float
    mass_flow2: float
    econ_ratio: float
    compression_power: float            # 냉매가 받은 일 [kW]
    cop: float
    wire_to_shaft: float
    volume_flow: float                  # [m³/h]
    t_evap: float
    t_cond: float
    superheat: float
    subcool: float
    heat_balance: float | None          # (Qc − Qe − W)/Qc [%]
    eta1_error: float                   # 계측 오차가 효율에 주는 영향 (상대)
    eta2_error: float


def _stage(ref: str, p_in: float, t_in: float, p_out: float, t_out: float,
           dt: float, dp: float) -> tuple[float, float, float]:
    """(단열효율, 실제 헤드, 효율의 상대 오차)."""
    h_in, h_out = props.h_tp(ref, t_in, p_in), props.h_tp(ref, t_out, p_out)
    s_in = props.s_tp(ref, t_in, p_in)
    ideal, actual = props.h_sp(ref, s_in, p_out) - h_in, h_out - h_in
    cp_in = props.h_tp(ref, t_in + 1, p_in) - h_in
    cp_out = props.h_tp(ref, t_out + 1, p_out) - h_out
    e_t = dt * math.hypot(cp_in, cp_out) / actual
    e_p = dp * math.hypot(p_in / props.d_tp(ref, t_in, p_in),
                          p_out / props.d_tp(ref, t_out, p_out)) / ideal
    return ideal / actual, actual, math.hypot(e_t, e_p)


def analyse(m: TestPoint, dt: float = 0.2, dp: float = 0.005) -> TestResult:
    """측정값 한 벌을 푼다. dt [K], dp [비율] 는 계측기 오차."""
    ref = m.refrigerant
    eta1, w1, e1 = _stage(ref, m.p1, m.t1, m.p2, m.t2, dt, dp)
    eta2, w2, e2 = _stage(ref, m.p3, m.t3, m.p4, m.t4, dt, dp)
    te, tm, tc = (props.t_sat(ref, p) for p in (m.p1, m.p3, m.p4))
    h1 = props.h_tp(ref, m.t1, m.p1)
    h5 = props.h_tp(ref, m.t5, m.p4)
    h7 = (props.h_sat(ref, tm, 0) if m.t7 is None
          else props.h_tp(ref, m.t7, m.p3))
    hg = props.h_sat(ref, tm, 1)
    x = (h5 - h7) / (hg - h5)
    qe = water_heat(m.chilled_flow, m.chilled_in, m.chilled_out)
    m1 = qe / (h1 - h7)
    m2 = m1 * (1 + x)
    work = m1 * w1 + m2 * w2
    balance = None
    if None not in (m.cooling_flow, m.cooling_in, m.cooling_out):
        qc = -water_heat(m.cooling_flow, m.cooling_in, m.cooling_out)
        balance = (qc - qe - work) / qc * 100
    return TestResult(
        capacity=qe, eta1=eta1, eta2=eta2, work1=w1, work2=w2,
        mass_flow1=m1, mass_flow2=m2, econ_ratio=x, compression_power=work,
        cop=qe / m.power, wire_to_shaft=work / m.power,
        volume_flow=m1 / props.d_tp(ref, m.t1, m.p1) * 3600,
        t_evap=te, t_cond=tc, superheat=m.t1 - te, subcool=tc - m.t5,
        heat_balance=balance, eta1_error=e1, eta2_error=e2)
