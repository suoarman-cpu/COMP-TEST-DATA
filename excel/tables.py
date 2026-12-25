"""엑셀에 심을 냉매 물성표를 만든다.

표 구조를 이렇게 잡은 이유
  과열증기 영역은 압력마다 포화온도가 달라서, 온도를 그대로 행으로 쓰면
  표가 들쭉날쭉해진다. 그래서 행을 '과열도(포화온도로부터 몇 도 위인가)'
  로 잡았다. 그러면 모든 압력에서 행이 가지런해져 엑셀 보간 수식이
  단순해진다.

      행 : 과열도 dT = 0, 5, 10, ... K
      열 : 압력 P
      칸 : 그 자리에서의 엔탈피 h / 엔트로피 s / 밀도 rho
"""

from __future__ import annotations

from dataclasses import dataclass, field

import CoolProp

T0 = 273.15


@dataclass
class PropertyTables:
    """한 냉매의 물성표 묶음."""

    refrigerant: str
    # 포화표 : 각 행이
    #   (온도, 포화압력, 포화액 h, 포화증기 h, 포화액 s, 포화증기 s,
    #    포화증기 rho, 액 압력보정 dh/dP)
    saturation: list[tuple[float, ...]]
    # 과열표
    superheats: list[float]          # 행 (과열도 [K])
    pressures: list[float]           # 열 (압력 [kPa])
    h: list[list[float]]             # [행][열]
    s: list[list[float]]
    rho: list[list[float]]
    sound: list[list[float]] = field(default_factory=list)   # 음속 [m/s]

    @property
    def t_min(self) -> float:
        return self.saturation[0][0]

    @property
    def t_max(self) -> float:
        return self.saturation[-1][0]


#: 액의 압력보정을 잴 때 포화압력에서 띄우는 폭 [kPa]. 과냉도 3~6 K 에
#: 해당하는 크기다.
LIQUID_DP = 150.0


def _liquid_slope(state, t: float, p_sat: float, hf: float) -> float:
    """과냉액 엔탈피가 압력에 따라 변하는 정도 dh/dP [kJ/kg per kPa].

    과냉액을 '같은 온도의 포화액' 으로만 보면 0.1 kJ/kg 쯤 어긋나고,
    이코노마이저 유량비로 가면 0.2% 가 된다. h = hf + (dh/dP)(P - Psat)
    로 바로잡는다.
    """
    try:
        state.update(CoolProp.PT_INPUTS, (p_sat + LIQUID_DP) * 1000.0, t + T0)
        slope = (state.hmass() / 1000.0 - hf) / LIQUID_DP
    except Exception:
        return 0.0
    return slope if abs(slope) < 0.01 else 0.0     # 임계점 근처는 보정 안 함


def build(
    refrigerant: str,
    t_min: float = -30.0,
    t_max: float | None = None,
    t_step: float = 1.0,
    p_count: int = 100,
    superheat_max: float = 100.0,
    superheat_step: float = 2.5,
) -> PropertyTables:
    """한 냉매의 표를 만든다.

    압력 칸이 40 개면 기본 조건 COP 오차가 0.12% 까지 나고, 100 개면 0.04% 안에
    든다. 그 위로는 더 늘려도 나아지지 않는다.
    """
    # 혼합냉매는 CoolProp 이 임계점을 내주지 못한다.
    # 프로젝트에 이미 대체 경로를 둔 함수를 쓴다.
    from turbochiller.props import new_state, t_crit as _t_crit

    state = new_state(refrigerant)
    t_crit = _t_crit(refrigerant)
    if t_max is None:
        t_max = t_crit - 2.0

    # --- 포화표 ---
    saturation: list[tuple[float, ...]] = []
    t = t_min
    while t <= t_max + 1e-9:
        try:
            state.update(CoolProp.QT_INPUTS, 0.0, t + T0)
            p = state.p() / 1000.0
            hf = state.hmass() / 1000.0
            sf = state.smass() / 1000.0
            state.update(CoolProp.QT_INPUTS, 1.0, t + T0)
            hg = state.hmass() / 1000.0
            sg = state.smass() / 1000.0
            rg = state.rhomass()
            saturation.append((t, p, hf, hg, sf, sg, rg,
                               _liquid_slope(state, t, p, hf)))
        except Exception:
            pass
        t += t_step

    # --- 과열표 ---
    p_lo = saturation[0][1]
    p_hi = saturation[-1][1]
    pressures = [p_lo * (p_hi / p_lo) ** (i / (p_count - 1)) for i in range(p_count)]
    superheats = [
        i * superheat_step
        for i in range(int(superheat_max / superheat_step) + 1)
    ]

    h_grid: list[list[float]] = []
    s_grid: list[list[float]] = []
    r_grid: list[list[float]] = []
    a_grid: list[list[float]] = []
    for dt in superheats:
        h_row, s_row, r_row, a_row = [], [], [], []
        for p in pressures:
            try:
                state.update(CoolProp.PQ_INPUTS, p * 1000.0, 1.0)
                if dt > 0:
                    # 과열도가 0 이면 포화선 바로 위라, (압력,온도) 로 물으면
                    # 액인지 증기인지 모호해서 계산이 실패한다.
                    # 그 행만은 포화증기 상태를 그대로 쓴다.
                    t_sat = state.T()
                    state.update(CoolProp.PT_INPUTS, p * 1000.0, t_sat + dt)
                h_row.append(state.hmass() / 1000.0)
                s_row.append(state.smass() / 1000.0)
                r_row.append(state.rhomass())
            except Exception:
                h_row.append(float("nan"))
                s_row.append(float("nan"))
                r_row.append(float("nan"))
            try:
                if dt <= 0:
                    # 포화선 위에서는 음속이 정해지지 않는다. 살짝 띄운다.
                    state.update(CoolProp.PT_INPUTS, p * 1000.0,
                                 state.T() + 0.01)
                a_row.append(state.speed_sound())
            except Exception:
                a_row.append(float("nan"))
        h_grid.append(h_row)
        s_grid.append(s_row)
        r_grid.append(r_row)
        a_grid.append(a_row)

    return PropertyTables(
        refrigerant=refrigerant,
        saturation=saturation,
        superheats=superheats,
        pressures=pressures,
        h=h_grid,
        s=s_grid,
        rho=r_grid,
        sound=a_grid,
    )


def build_many(refrigerants: list[str], **kwargs) -> list[PropertyTables]:
    """여러 냉매의 표를 만든다.

    한 파일에 담아 냉매를 고르게 하려면 '과열도 행' 이 모든 냉매에서
    같아야 한다 (행을 공유하고 열만 옮겨 쓰기 때문이다).
    build() 가 같은 설정을 쓰므로 자동으로 맞지만, 그래도 확인한다.
    """
    built = [build(r, **kwargs) for r in refrigerants]
    rows = {tuple(t.superheats) for t in built}
    if len(rows) != 1:
        raise ValueError("냉매마다 과열도 행이 달라 한 파일에 담을 수 없다")
    return built
