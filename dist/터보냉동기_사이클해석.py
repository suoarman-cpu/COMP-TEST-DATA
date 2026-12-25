"""터보 냉동기 사이클 해석 — 파일 하나로 합친 배포판.

이 파일 하나만 있으면 돌아간다. 폴더 구조가 필요 없다.

쓰는 법
    화면으로 보기 :  python 터보냉동기_사이클해석.py
                     (브라우저가 자동으로 열린다)
    계산만 찍기   :  python 터보냉동기_사이클해석.py --text

설치할 것은 하나뿐이다
    pip install CoolProp

화면은 파이썬에 처음부터 들어 있는 기능(http.server)으로 만들었다.
streamlit / pandas / matplotlib 이 필요 없어서, 32비트나 ARM 윈도우처럼
pyarrow 가 깔리지 않는 PC 에서도 그대로 돌아간다.

원본은 turbochiller 패키지다 (github: suoarman-cpu/COMP-TEST-DATA).
이 파일은 tools/build_single_file.py 가 자동으로 만든 것이라,
고칠 일이 있으면 원본 패키지를 고치고 다시 빌드하는 편이 좋다.
"""

from __future__ import annotations

import argparse
import math
import sys
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Iterable, Literal, Optional, Sequence

from CoolProp.CoolProp import PropsSI


# --- 모듈 별칭 -------------------------------------------------------------
# 원래는 turbochiller.props 처럼 모듈로 나뉘어 있었다.
# 한 파일로 합치면서, 코드 안의 `props.xxx` 호출이 그대로 동작하도록
# 이 파일 자신을 props 라는 이름으로도 가리키게 해 둔다.


class _SelfModule:
    """`props.h_tp(...)` 같은 호출을 이 파일 안의 같은 이름 함수로 연결한다."""

    def __getattr__(self, name: str):
        try:
            return globals()[name]
        except KeyError:
            raise AttributeError(f"{name} 을(를) 찾을 수 없다") from None


props = _SelfModule()



# ==========================================================================
# props.py
# ==========================================================================

#: 섭씨 -> 켈빈 환산
T0 = 273.15

#: 자주 쓰는 냉매의 별칭. 왼쪽 이름으로도 부를 수 있게 한다.
ALIASES = {
    "R1234ZE": "R1234ze(E)",
    "R1234ZE(E)": "R1234ze(E)",
    "HFO1234ZE": "R1234ze(E)",
    "R1234YF": "R1234yf",
    "R134A": "R134a",
    "R513A": "R513A.mix",
    "R513B": "R513B.mix",
    "R454B": "R454B.mix",
    "R1233ZD": "R1233zd(E)",
    "R1233ZD(E)": "R1233zd(E)",
}


#: CoolProp 에 이름이 없는 혼합냉매. 성분과 질량비로 직접 만든다.
#: (성분, 질량분율, 분자량 [g/mol])
MIXTURES = {
    # R1234yf / R134a = 58.5 / 41.5 (±0.5) wt%
    # 근거: ANSI/ASHRAE 34-2013 Addendum y (R-513B 를 처음 실은 문서)
    "R513B.mix": (("R1234yf", 0.585, 114.0416), ("R134a", 0.415, 102.032)),
}


def coolprop_name(refrigerant: str) -> str:
    """PropsSI 에 넘길 이름. 직접 만든 혼합냉매는 몰분율 표기로 바꾼다."""
    name = normalize(refrigerant)
    if name not in MIXTURES:
        return name
    moles = [(f, w / m) for f, w, m in MIXTURES[name]]
    total = sum(n for _f, n in moles)
    return "&".join(f"{f}[{n / total:.12f}]" for f, n in moles)


def new_state(refrigerant: str):
    """그 냉매의 CoolProp 상태 계산기를 새로 만든다."""
    from CoolProp import AbstractState

    name = normalize(refrigerant)
    if name not in MIXTURES:
        return AbstractState("HEOS", name)
    st = AbstractState("HEOS", "&".join(f for f, _w, _m in MIXTURES[name]))
    st.set_mass_fractions([w for _f, w, _m in MIXTURES[name]])
    return st


def normalize(refrigerant: str) -> str:
    """사용자가 적은 냉매 이름을 CoolProp 이름으로 바꾼다."""
    key = refrigerant.strip().upper()
    return ALIASES.get(key, refrigerant.strip())


#: 냉매별 상태 계산기를 재사용한다. 만드는 비용이 제법 크다.
_STATES: dict = {}


def _state(fluid: str):
    """그 냉매의 CoolProp 상태 계산기를 돌려준다 (만들어 두고 재사용)."""
    name = normalize(fluid)
    st = _STATES.get(name)
    if st is None:
        st = new_state(name)
        _STATES[name] = st
    return st


def _props(output: str, n1: str, v1: float, n2: str, v2: float, fluid: str) -> float:
    try:
        return PropsSI(output, n1, v1, n2, v2, coolprop_name(fluid))
    except ValueError as exc:  # CoolProp 은 물성 범위를 벗어나면 ValueError 를 낸다
        raise PropertyError(
            f"{fluid} 물성 계산 실패: {output} @ {n1}={v1}, {n2}={v2}\n  ({exc})"
        ) from exc


class PropertyError(RuntimeError):
    """냉매 물성을 구하지 못했을 때."""


# --- 포화 물성 -------------------------------------------------------------

def p_sat(fluid: str, t_c: float, q: int = 1) -> float:
    """포화 압력 [kPa]. t_c [°C] 에서의 포화 온도 대응 압력."""
    return _props("P", "T", t_c + T0, "Q", q, fluid) / 1000.0


def t_sat(fluid: str, p_kpa: float, q: int = 1) -> float:
    """포화 온도 [°C]. p_kpa [kPa] 에서."""
    return _props("T", "P", p_kpa * 1000.0, "Q", q, fluid) - T0


def h_sat(fluid: str, t_c: float, q: int) -> float:
    """포화 엔탈피 [kJ/kg]. q=0 포화액, q=1 포화증기."""
    return _props("H", "T", t_c + T0, "Q", q, fluid) / 1000.0


def s_sat(fluid: str, t_c: float, q: int) -> float:
    """포화 엔트로피 [kJ/kg·K]."""
    return _props("S", "T", t_c + T0, "Q", q, fluid) / 1000.0


# --- 온도·압력 기준 --------------------------------------------------------

def h_tp(fluid: str, t_c: float, p_kpa: float) -> float:
    """엔탈피 [kJ/kg] (T, P 기준)."""
    return _props("H", "T", t_c + T0, "P", p_kpa * 1000.0, fluid) / 1000.0


def s_tp(fluid: str, t_c: float, p_kpa: float) -> float:
    """엔트로피 [kJ/kg·K] (T, P 기준)."""
    return _props("S", "T", t_c + T0, "P", p_kpa * 1000.0, fluid) / 1000.0


def d_tp(fluid: str, t_c: float, p_kpa: float) -> float:
    """밀도 [kg/m3] (T, P 기준)."""
    return _props("D", "T", t_c + T0, "P", p_kpa * 1000.0, fluid)


# --- 엔트로피·엔탈피 기준 --------------------------------------------------

def t_sp(fluid: str, s: float, p_kpa: float) -> float:
    """온도 [°C] (s, P 기준). 등엔트로피 압축 후 온도를 구할 때 쓴다."""
    return _props("T", "S", s * 1000.0, "P", p_kpa * 1000.0, fluid) - T0


def h_sp(fluid: str, s: float, p_kpa: float) -> float:
    """엔탈피 [kJ/kg] (s, P 기준)."""
    return _props("H", "S", s * 1000.0, "P", p_kpa * 1000.0, fluid) / 1000.0


def t_hp(fluid: str, h: float, p_kpa: float) -> float:
    """온도 [°C] (h, P 기준). 실제 압축 후 토출온도를 구할 때 쓴다."""
    return _props("T", "H", h * 1000.0, "P", p_kpa * 1000.0, fluid) - T0


def d_hp(fluid: str, h: float, p_kpa: float) -> float:
    """밀도 [kg/m3] (h, P 기준)."""
    return _props("D", "H", h * 1000.0, "P", p_kpa * 1000.0, fluid)


def q_hp(fluid: str, h: float, p_kpa: float) -> float:
    """건도 [-] (h, P 기준). 2상 영역이 아니면 -1 또는 범위 밖 값이 나온다."""
    return _props("Q", "H", h * 1000.0, "P", p_kpa * 1000.0, fluid)


def t_crit(fluid: str) -> float:
    """임계온도 [°C].

    혼합냉매(R513A.mix 등)는 CoolProp 이 임계점을 내주지 못하므로
    환산온도(T_reducing)를 대신 쓴다. 운전 범위 확인용으로는 충분하다.
    """
    from CoolProp.CoolProp import PropsSI as _P

    name = coolprop_name(fluid)
    for key in ("Tcrit", "T_reducing"):
        try:
            return _P(key, "", 0, "", 0, name) - T0
        except ValueError:
            continue
    raise PropertyError(f"{fluid}: 임계온도를 구할 수 없다")


def a_tp(fluid: str, t_c: float, p_kpa: float) -> float:
    """음속 [m/s] (T, P 기준). 마하수 계산에 쓴다."""
    return _props("A", "T", t_c + T0, "P", p_kpa * 1000.0, fluid)


def molar_mass(fluid: str) -> float:
    """분자량 [kg/kmol]."""
    from CoolProp.CoolProp import PropsSI as _P

    return _P("M", "", 0, "", 0, coolprop_name(fluid)) * 1000.0


def h_dp(fluid: str, density: float, p_kpa: float) -> float:
    """엔탈피 [kJ/kg] (밀도, P 기준). 등비체적선을 그릴 때 쓴다."""
    return _props("H", "D", density, "P", p_kpa * 1000.0, fluid) / 1000.0


def t_dp(fluid: str, density: float, p_kpa: float) -> float:
    """온도 [°C] (밀도, P 기준)."""
    return _props("T", "D", density, "P", p_kpa * 1000.0, fluid) - T0


def s_hp(fluid: str, h: float, p_kpa: float) -> float:
    """엔트로피 [kJ/kg·K] (h, P 기준)."""
    return _props("S", "H", h * 1000.0, "P", p_kpa * 1000.0, fluid) / 1000.0


def q_sp(fluid: str, s: float, p_kpa: float) -> float:
    """건도 [-] (s, P 기준). 2상 영역이 아니면 -1 또는 범위 밖 값이 나온다."""
    return _props("Q", "S", s * 1000.0, "P", p_kpa * 1000.0, fluid)


def q_dp(fluid: str, density: float, p_kpa: float) -> float:
    """건도 [-] (밀도, P 기준)."""
    return _props("Q", "D", density, "P", p_kpa * 1000.0, fluid)


def in_two_phase(q: float) -> bool:
    """CoolProp 이 돌려준 건도가 2상 영역을 뜻하는지."""
    return 0.0 <= q <= 1.0


def vapor_grid(
    fluid: str,
    p_values: list[float],
    t_span: float,
    n_t: int = 16,
) -> list[tuple[float, list[tuple[float, float, float, float]]]]:
    """과열증기 영역의 (P, T) 격자에서 h·s·밀도를 한 번에 구한다.

    등엔트로피선·등비체적선을 그릴 때 쓴다.
    (s,P) 나 (밀도,P) 로 물성을 구하는 호출은 혼합냉매에서 대단히 느려서
    (한 번에 90ms 가까이 걸린다), 빠른 (T,P) 호출로 격자를 한 번 만들고
    그 안에서 보간해 쓴다. 혼합냉매 기준 30배 넘게 빨라진다.

    p_values : 압력 목록 [kPa]
    t_span   : 각 압력에서 포화온도로부터 몇 도까지 볼지 [K]
    반환     : [(압력, [(온도, 엔탈피, 엔트로피, 밀도), ...]), ...]
    """
    import CoolProp

    try:
        state = _state(fluid)
    except Exception as exc:
        raise PropertyError(f"{fluid} 상태 계산기를 만들 수 없다: {exc}") from exc

    columns: list[tuple[float, list[tuple[float, float, float, float]]]] = []
    for p_kpa in p_values:
        try:
            t_start = t_sat(fluid, p_kpa, q=1) + 0.05
        except PropertyError:
            continue
        rows: list[tuple[float, float, float, float]] = []
        for i in range(n_t):
            t_c = t_start + t_span * i / (n_t - 1)
            try:
                state.update(CoolProp.PT_INPUTS, p_kpa * 1000.0, t_c + T0)
                rows.append(
                    (t_c, state.hmass() / 1000.0, state.smass() / 1000.0,
                     state.rhomass())
                )
            except Exception:
                continue
        if len(rows) >= 2:
            columns.append((p_kpa, rows))
    return columns


def h_tp_many(fluid: str, pairs: list[tuple[float, float]]) -> list[float]:
    """여러 (온도, 압력) 에서의 엔탈피를 한꺼번에 구한다 [kJ/kg].

    한 점씩 PropsSI 를 부르는 것보다 훨씬 빠르다. 특히 혼합냉매에서 차이가 크다.
    계산이 안 되는 점은 nan 으로 돌려준다.
    """
    import CoolProp

    try:
        state = _state(fluid)
    except Exception:
        # 상태 계산기를 못 만들면 한 점씩이라도 구한다
        out = []
        for t_c, p_kpa in pairs:
            try:
                out.append(h_tp(fluid, t_c, p_kpa))
            except PropertyError:
                out.append(float("nan"))
        return out

    out: list[float] = []
    for t_c, p_kpa in pairs:
        try:
            state.update(CoolProp.PT_INPUTS, p_kpa * 1000.0, t_c + T0)
            out.append(state.hmass() / 1000.0)
        except Exception:
            out.append(float("nan"))
    return out


def saturation_table(
    fluid: str, t_min: float, t_max: float, n: int = 140
) -> list[tuple[float, float, float, float]]:
    """포화 물성표를 한 번에 만든다.

    반환: [(온도, 포화압력, 포화액 엔탈피, 포화증기 엔탈피), ...]
    포화선과 등건도선이 같은 표를 나눠 쓰게 해서 중복 계산을 없앤다.
    """
    import CoolProp

    try:
        state = _state(fluid)
    except Exception:
        state = None

    rows: list[tuple[float, float, float, float]] = []
    for i in range(n):
        t_c = t_min + (t_max - t_min) * i / (n - 1)
        try:
            if state is not None:
                state.update(CoolProp.QT_INPUTS, 0.0, t_c + T0)
                p_kpa = state.p() / 1000.0
                h_f = state.hmass() / 1000.0
                state.update(CoolProp.QT_INPUTS, 1.0, t_c + T0)
                h_g = state.hmass() / 1000.0
            else:
                p_kpa = p_sat(fluid, t_c, q=1)
                h_f = h_sat(fluid, t_c, 0)
                h_g = h_sat(fluid, t_c, 1)
        except Exception:
            continue
        rows.append((t_c, p_kpa, h_f, h_g))
    return rows


# ==========================================================================
# cycle.py
# ==========================================================================

#: 1 냉동톤(RT) [kW]. 근거: AHRI 551/591-2026 (SI) 부속서 D (kW/tonR = 3.51685/COPR)
KW_PER_RT = 3.51685


# ---------------------------------------------------------------------------
# 입력
# ---------------------------------------------------------------------------

@dataclass
class ExcelCompat:
    """엑셀 원본과 똑같은 결과를 보고 싶을 때 켜는 호환 옵션.

    기본값(False)은 열역학적으로 더 맞는 계산을 쓴다.
    엑셀과 숫자를 한 줄씩 맞춰볼 때만 True 로 두면 된다.
    """

    #: 2단 흡입 혼합을 엔탈피가 아니라 온도로 가중평균한다 (엑셀 방식).
    temperature_mixing: bool = False
    #: 응축 열량을 1단 유량만으로 계산한다 (엑셀의 누락된 (1+x) 항).
    condenser_duty_first_stage_flow: bool = False


@dataclass
class CycleInput:
    """사이클 계산에 필요한 입력값 (단위: °C, kPa, kW)."""

    # --- 기본 사양 ---
    refrigerant: str = "R1234ze(E)"
    capacity_rt: float = 150.0          # 정격 냉동능력 [RT]

    # --- 증발기 측 ---
    chilled_water_in: float = 12.0      # 냉수 입구 [°C]
    chilled_water_out: float = 7.0      # 냉수 출구 [°C]
    evap_approach: float = 1.0          # 증발기 approach [°C] -> Te = 냉수출구 - approach
    superheat: float = 1.0              # 과열도 [°C]

    # --- 응축기 측 ---
    cooling_medium_in: float = 35.0     # 공기(수냉이면 냉각수) 입구 [°C]
    cond_approach: float = 15.0         # 응축기 approach [°C] -> Tc = 입구 + approach
    subcool: float = 3.0                # 과냉도 [°C]

    # --- 온도를 직접 지정하고 싶을 때 (approach 계산보다 우선) ---
    t_evap: Optional[float] = None      # 증발온도 [°C]
    t_cond: Optional[float] = None      # 응축온도 [°C]

    # --- 배관 압력손실 ---
    dp_suction: float = 3.0             # 흡입관 [kPa]
    dp_discharge: float = 5.0           # 토출관 [kPa]

    # --- 압축기 ---
    eta_is_stage1: float = 0.80         # 1단 단열효율
    eta_is_stage2: float = 0.80         # 2단 단열효율
    eta_wire_to_shaft: float = 0.89     # 전기 -> 축 효율 (모터+인버터)
    heat_loss_stage1: float = 0.0       # 1단 방열에 의한 토출온도 하강 [°C]
    heat_loss_stage2: float = 0.0       # 2단 방열에 의한 토출온도 하강 [°C]

    # --- 이코노마이저 / 서브콘덴서 (2단에서만) ---
    t_subcond: Optional[float] = None
    """중간(서브콘덴서) 온도 [°C].

    None 이면 중간압을 흡입·토출 압력의 기하평균 sqrt(P1·P2) 로 잡는다.
    (엑셀 시트의 '√(P1P2)' 셀과 같은 개념. 압축비를 두 단에 고르게 나누는 값)
    부분부하처럼 응축온도가 바뀌는 계산에서는 None 으로 두는 편이 안전하다.
    """
    subcond_mass_ratio: Optional[float] = None
    """중간단 추가 유량비 x = m_eco / m_evap.

    기본값 None 은 이코노마이저 에너지 밸런스로 직접 계산한다는 뜻이다.
    숫자를 직접 넣으면 (원본 엑셀처럼) 그 값을 그대로 쓰는데,
    그러면 이코노마이저 에너지 수지가 맞지 않을 수 있다.
    결과의 energy_balance_error 로 확인할 것.
    """

    # --- 최대 운전조건 (기동/고외기 보호 설계점) ---
    t_cond_max: float = 70.0            # 최대 응축온도 [°C]
    eta_is_max: float = 0.80            # 그때의 단열효율

    # --- 2차측(물) 물성 ---
    water_density: float = 997.0        # [kg/m3]
    water_cp: float = 4.18              # [kJ/kg·K]

    compat: ExcelCompat = field(default_factory=ExcelCompat)

    # -- 유도값 ------------------------------------------------------------
    @property
    def te(self) -> float:
        """증발온도 [°C]."""
        if self.t_evap is not None:
            return self.t_evap
        return self.chilled_water_out - self.evap_approach

    @property
    def tc(self) -> float:
        """응축온도 [°C]."""
        if self.t_cond is not None:
            return self.t_cond
        return self.cooling_medium_in + self.cond_approach

    def intermediate_temp(self, p_evap: float, p_cond: float) -> float:
        """서브콘덴서(중간단) 온도 [°C].

        직접 지정한 값이 있으면 그것을, 없으면 기하평균 중간압에 대응하는
        포화온도를 쓴다.
        """
        if self.t_subcond is not None:
            return self.t_subcond
        return props.t_sat(self.refrigerant, math.sqrt(p_evap * p_cond), q=1)

    @property
    def qe_kw(self) -> float:
        """냉동능력 [kW]."""
        return self.capacity_rt * KW_PER_RT

    def at(self, **changes) -> "CycleInput":
        """일부 값만 바꾼 새 입력을 만든다 (부분부하 계산 등에 쓴다)."""
        return replace(self, **changes)


# ---------------------------------------------------------------------------
# 출력
# ---------------------------------------------------------------------------

@dataclass
class StatePoint:
    """사이클 상태점 하나."""

    no: int
    name: str
    t: float            # 온도 [°C]
    p: float            # 압력 [kPa]
    h: float            # 엔탈피 [kJ/kg]
    d: Optional[float] = None   # 밀도 [kg/m3]
    s: Optional[float] = None   # 엔트로피 [kJ/kg·K]


@dataclass
class StageResult:
    """압축기 한 단의 성능."""

    name: str
    p_in: float
    p_out: float
    t_in: float
    t_out: float
    t_out_isentropic: float
    dh_isentropic: float        # [kJ/kg]
    dh_actual: float            # [kJ/kg]
    mass_flow: float            # [kg/s]
    power: float                # 축동력 [kW]
    pressure_ratio: float
    eta_isentropic: float
    suction_density: float      # [kg/m3]

    @property
    def volume_flow_m3h(self) -> float:
        """흡입 체적유량 [m3/h]."""
        return self.mass_flow / self.suction_density * 3600.0


@dataclass
class MaxCondition:
    """최대 응축온도에서의 보호 설계점."""

    t_cond: float
    p_cond: float
    t_discharge: float
    dh_isentropic: float
    dh_actual: float
    pressure_ratio: float
    shaft_power: float
    input_power: float


@dataclass
class CycleResult:
    """사이클 해석 결과."""

    stages: int
    refrigerant: str
    inp: CycleInput
    states: list[StatePoint]
    stage_results: list[StageResult]
    qe: float                   # 냉동능력 [kW]
    qc: float                   # 응축(방열) 열량 [kW]
    mass_flow_evap: float       # 증발기 유량 [kg/s]
    mass_flow_total: float      # 응축기 유량 [kg/s]
    volume_flow_m3h: float      # 1단 흡입 체적유량 [m3/h]
    shaft_power: float          # 총 축동력 [kW]
    input_power: float          # 총 입력전력 [kW]
    total_pressure_ratio: float
    cop: float                  # 축동력 기준 COP
    cop_input: float            # 입력전력 기준 COP
    subcond_mass_ratio: Optional[float]
    max_condition: Optional[MaxCondition]

    def state(self, no: int) -> StatePoint:
        """번호로 상태점을 찾는다."""
        for s in self.states:
            if s.no == no:
                return s
        raise KeyError(f"상태점 {no} 없음")

    @property
    def kw_per_rt(self) -> float:
        """냉동톤당 소비전력 [kW/RT]. 작을수록 좋다."""
        return self.input_power / self.inp.capacity_rt

    @property
    def energy_balance_error(self) -> float:
        """에너지 수지 오차 [%]  ->  (Qc - Qe - W) / Qe * 100.

        이상적으로는 0 이어야 한다. 값이 뜨는 이유는 보통 둘 중 하나다.
          - 배관 압력손실을 (원본 엑셀처럼) 등온으로 모델링해서 생기는 작은 오차
          - 2단에서 중간단 유량비 x 를 손으로 지정해 이코노마이저 수지가
            맞지 않는 경우 (subcond_mass_ratio=None 으로 두면 맞는다)
        """
        return (self.qc - self.qe - self.shaft_power) / self.qe * 100.0


# ---------------------------------------------------------------------------
# 압축 과정
# ---------------------------------------------------------------------------

def compress(
    fluid: str,
    name: str,
    t_in: float,
    p_in: float,
    p_out: float,
    eta_is: float,
    mass_flow: float,
    heat_loss: float = 0.0,
) -> StageResult:
    """단열효율을 이용한 한 단의 압축 계산.

    s1 = s(T1,P1) -> 등엔트로피 출구 엔탈피 -> 실제 엔탈피 상승 = 등엔트로피/η
    """
    if not 0.0 < eta_is <= 1.0:
        raise ValueError(f"{name}: 단열효율은 0~1 사이여야 한다 (입력 {eta_is})")
    if p_out <= p_in:
        raise ValueError(
            f"{name}: 토출압력({p_out:.1f} kPa)이 흡입압력({p_in:.1f} kPa)보다 낮다"
        )

    h_in = props.h_tp(fluid, t_in, p_in)
    s_in = props.s_tp(fluid, t_in, p_in)
    d_in = props.d_tp(fluid, t_in, p_in)

    h_out_is = props.h_sp(fluid, s_in, p_out)
    t_out_is = props.t_sp(fluid, s_in, p_out)

    dh_is = h_out_is - h_in
    dh_actual = dh_is / eta_is
    t_out = props.t_hp(fluid, h_in + dh_actual, p_out) - heat_loss

    return StageResult(
        name=name,
        p_in=p_in,
        p_out=p_out,
        t_in=t_in,
        t_out=t_out,
        t_out_isentropic=t_out_is,
        dh_isentropic=dh_is,
        dh_actual=dh_actual,
        mass_flow=mass_flow,
        power=mass_flow * dh_actual,
        pressure_ratio=p_out / p_in,
        eta_isentropic=eta_is,
        suction_density=d_in,
    )


def _max_condition(
    inp: CycleInput, t_suction: float, p_suction: float, mass_flow_total: float
) -> MaxCondition:
    """최대 응축온도 조건에서의 토출온도와 소요동력."""
    fluid = inp.refrigerant
    p_max = props.p_sat(fluid, inp.t_cond_max, q=1)
    stage = compress(
        fluid, "최대조건", t_suction, p_suction, p_max, inp.eta_is_max, mass_flow_total
    )
    return MaxCondition(
        t_cond=inp.t_cond_max,
        p_cond=p_max,
        t_discharge=stage.t_out,
        dh_isentropic=stage.dh_isentropic,
        dh_actual=stage.dh_actual,
        pressure_ratio=stage.pressure_ratio,
        shaft_power=stage.power,
        input_power=stage.power / inp.eta_wire_to_shaft,
    )


# ---------------------------------------------------------------------------
# 1단 압축 사이클
# ---------------------------------------------------------------------------

def single_stage(inp: CycleInput) -> CycleResult:
    """1단 압축 사이클을 푼다."""
    fluid = inp.refrigerant
    te, tc = inp.te, inp.tc
    _check_temperatures(inp, te, tc)

    p_evap = props.p_sat(fluid, te, q=0)
    p_cond = props.p_sat(fluid, tc, q=1)

    # 1 : 압축기 흡입 (증발기 출구에서 흡입관 압력손실만큼 떨어진 곳)
    t1 = te + inp.superheat
    p1 = p_evap - inp.dp_suction
    h1 = props.h_tp(fluid, t1, p1)

    # 2 : 압축기 토출 (응축압력 + 토출관 손실)
    p2 = p_cond + inp.dp_discharge
    stage = compress(
        fluid, "압축기", t1, p1, p2, inp.eta_is_stage1, 1.0, inp.heat_loss_stage1
    )

    # 3 : 응축기 입구
    t3, p3 = stage.t_out, p_cond
    h3 = props.h_tp(fluid, t3, p3)

    # 4 : 응축기 출구 (과냉 액)
    t4 = tc - inp.subcool
    h4 = props.h_tp(fluid, t4, p_cond)

    # 5 : 증발기 입구 (팽창밸브 등엔탈피)
    h5 = h4
    t5, p5 = te, p_evap

    # 6 : 증발기 출구
    t6, p6 = te + inp.superheat, p_evap
    h6 = props.h_tp(fluid, t6, p6)

    qe = inp.qe_kw
    dh_evap = h6 - h5
    if dh_evap <= 0:
        raise ValueError("증발기 엔탈피 차가 0 이하다. 증발/응축 온도를 확인할 것")
    mdot = qe / dh_evap

    stage = replace(stage, mass_flow=mdot, power=mdot * stage.dh_actual)
    h2 = h1 + stage.dh_actual
    qc = mdot * (h3 - h4)

    states = [
        _pt(1, "압축기 흡입", fluid, t1, p1, h1),
        _pt(2, "압축기 토출", fluid, stage.t_out, p2, h2),
        _pt(3, "응축기 입구", fluid, t3, p3, h3),
        _pt(4, "응축기 출구(과냉액)", fluid, t4, p_cond, h4),
        StatePoint(5, "증발기 입구(팽창후)", t5, p5, h5),
        _pt(6, "증발기 출구", fluid, t6, p6, h6),
    ]

    shaft = stage.power
    return CycleResult(
        stages=1,
        refrigerant=fluid,
        inp=inp,
        states=states,
        stage_results=[stage],
        qe=qe,
        qc=qc,
        mass_flow_evap=mdot,
        mass_flow_total=mdot,
        volume_flow_m3h=stage.volume_flow_m3h,
        shaft_power=shaft,
        input_power=shaft / inp.eta_wire_to_shaft,
        total_pressure_ratio=p2 / p1,
        cop=qe / shaft,
        cop_input=qe / (shaft / inp.eta_wire_to_shaft),
        subcond_mass_ratio=None,
        max_condition=_max_condition(inp, t1, p1, mdot),
    )


# ---------------------------------------------------------------------------
# 2단 압축 + 이코노마이저 사이클
# ---------------------------------------------------------------------------

def two_stage(inp: CycleInput) -> CycleResult:
    """2단 압축 + 서브콘덴서(이코노마이저) 사이클을 푼다.

    상태점 번호는 엑셀 시트와 같다.
        1 1단 흡입 / 2 1단 토출 / 3 2단 흡입(혼합후) / 4 2단 토출
        5 응축기 출구 / 6 서브콘덴서 입구 / 7 서브콘덴서 액출구
        8 증발기 입구 / 9 증발기 출구
    """
    fluid = inp.refrigerant
    te, tc = inp.te, inp.tc
    _check_temperatures(inp, te, tc)

    p_evap = props.p_sat(fluid, te, q=0)
    p_cond = props.p_sat(fluid, tc, q=1)
    tm = inp.intermediate_temp(p_evap, p_cond)
    if not te < tm < tc:
        raise ValueError(
            f"서브콘덴서 온도({tm:.2f}°C)는 증발온도({te:.2f}°C)와 "
            f"응축온도({tc:.2f}°C) 사이여야 한다. "
            "t_subcond 를 비워두면 중간압을 자동으로 잡는다"
        )
    p_mid = props.p_sat(fluid, tm, q=1)

    # 9 : 증발기 출구 / 1 : 1단 흡입
    t9, p9 = te + inp.superheat, p_evap
    h9 = props.h_tp(fluid, t9, p9)
    t1, p1 = t9, p9 - inp.dp_suction
    h1 = props.h_tp(fluid, t1, p1)

    # 5 : 응축기 출구 (과냉액)
    t5 = tc - inp.subcool
    h5 = props.h_tp(fluid, t5, p_cond)

    # 7 : 서브콘덴서 액 출구 -> 8 : 증발기 입구 (등엔탈피 팽창)
    t7 = tm - inp.subcool
    if t7 <= te:
        raise ValueError(
            f"서브콘덴서 액 출구온도({t7:.2f}°C)가 증발온도({te:.2f}°C) 이하다. "
            "과냉도를 줄이거나 서브콘덴서 온도를 올릴 것"
        )
    h7 = props.h_tp(fluid, t7, p_mid)
    h8 = h7

    dh_evap = h9 - h8
    if dh_evap <= 0:
        raise ValueError("증발기 엔탈피 차가 0 이하다. 서브콘덴서 온도를 확인할 것")
    mdot1 = inp.qe_kw / dh_evap

    # 중간단으로 빠지는 유량비 x
    h_mid_vapor = props.h_sat(fluid, tm, q=1)
    if inp.subcond_mass_ratio is None:
        # 이코노마이저 에너지 밸런스: (1+x)·h5 = x·hg(tm) + h7
        denom = h_mid_vapor - h5
        if denom <= 0:
            raise ValueError("서브콘덴서 에너지 밸런스를 만족할 수 없다")
        x = (h5 - h7) / denom
    else:
        x = inp.subcond_mass_ratio
    if x < 0:
        raise ValueError(f"중간단 유량비가 음수다 (x={x:.3f})")
    mdot_total = mdot1 * (1.0 + x)

    # 1단 압축 : p1 -> p_mid
    st1 = compress(
        fluid, "1단", t1, p1, p_mid, inp.eta_is_stage1, mdot1, inp.heat_loss_stage1
    )
    t2, p2 = st1.t_out, p_mid
    h2 = h1 + st1.dh_actual

    # 3 : 1단 토출 + 서브콘덴서 증기의 혼합
    if inp.compat.temperature_mixing:
        t3 = (t2 + x * tm) / (1.0 + x)
        h3 = props.h_tp(fluid, t3, p_mid)
    else:
        h3 = (h2 + x * h_mid_vapor) / (1.0 + x)
        t3 = props.t_hp(fluid, h3, p_mid)
    p3 = p_mid

    # 2단 압축 : p_mid -> p_cond
    st2 = compress(
        fluid, "2단", t3, p3, p_cond, inp.eta_is_stage2, mdot_total, inp.heat_loss_stage2
    )
    t4, p4 = st2.t_out, p_cond
    h4 = h3 + st2.dh_actual

    # 6 : 서브콘덴서 입구 (응축기 액이 중간압까지 등엔탈피 팽창)
    t6, p6, h6 = tm, p_mid, h5

    qe = inp.qe_kw
    flow_for_qc = mdot1 if inp.compat.condenser_duty_first_stage_flow else mdot_total
    qc = flow_for_qc * (h4 - h5)

    states = [
        _pt(1, "1단 흡입", fluid, t1, p1, h1),
        _pt(2, "1단 토출", fluid, t2, p2, h2),
        _pt(3, "2단 흡입(혼합후)", fluid, t3, p3, h3),
        _pt(4, "2단 토출", fluid, t4, p4, h4),
        _pt(5, "응축기 출구(과냉액)", fluid, t5, p_cond, h5),
        StatePoint(6, "서브콘덴서 입구", t6, p6, h6),
        _pt(7, "서브콘덴서 액출구", fluid, t7, p_mid, h7),
        StatePoint(8, "증발기 입구(팽창후)", te, p_evap, h8),
        _pt(9, "증발기 출구", fluid, t9, p9, h9),
    ]

    shaft = st1.power + st2.power
    return CycleResult(
        stages=2,
        refrigerant=fluid,
        inp=inp,
        states=states,
        stage_results=[st1, st2],
        qe=qe,
        qc=qc,
        mass_flow_evap=mdot1,
        mass_flow_total=mdot_total,
        volume_flow_m3h=st1.volume_flow_m3h,
        shaft_power=shaft,
        input_power=shaft / inp.eta_wire_to_shaft,
        total_pressure_ratio=p_cond / p1,
        cop=qe / shaft,
        cop_input=qe / (shaft / inp.eta_wire_to_shaft),
        subcond_mass_ratio=x,
        max_condition=_max_condition(inp, t1, p1, mdot_total),
    )


def solve(inp: CycleInput, stages: int = 2) -> CycleResult:
    """단수를 골라 사이클을 푼다."""
    if stages == 1:
        return single_stage(inp)
    if stages == 2:
        return two_stage(inp)
    raise ValueError(f"1단 또는 2단만 지원한다 (입력 {stages})")


# ---------------------------------------------------------------------------
# 내부 도우미
# ---------------------------------------------------------------------------

def _pt(no: int, name: str, fluid: str, t: float, p: float, h: float) -> StatePoint:
    """상태점을 만들면서 밀도·엔트로피까지 채운다."""
    return StatePoint(
        no=no,
        name=name,
        t=t,
        p=p,
        h=h,
        d=props.d_tp(fluid, t, p),
        s=props.s_tp(fluid, t, p),
    )


def _check_temperatures(inp: CycleInput, te: float, tc: float) -> None:
    if te >= tc:
        raise ValueError(f"증발온도({te}°C)가 응축온도({tc}°C)보다 높거나 같다")
    t_crit = props.t_crit(inp.refrigerant)
    if tc >= t_crit:
        raise ValueError(
            f"응축온도({tc}°C)가 {inp.refrigerant} 임계온도({t_crit:.1f}°C) 이상이다"
        )


# ==========================================================================
# hx.py
# ==========================================================================

@dataclass
class HXResult:
    """열교환기 2차측 계산 결과."""

    name: str
    duty: float             # 교환 열량 [kW]
    t_refrigerant: float    # 냉매측 포화온도 [°C]
    t_in: float             # 2차측 입구 [°C]
    t_out: float            # 2차측 출구 [°C]
    delta_t: float          # 2차측 온도변화 [°C]
    volume_flow_m3h: float  # 2차측 체적유량 [m3/h]
    mass_flow: float        # 2차측 질량유량 [kg/s]
    td_in: float            # 입구측 온도차 [°C]
    td_out: float           # 출구측 온도차 [°C]
    lmtd: float             # 대수평균온도차 [°C]
    ua: float               # UA [kW/K]

    def __str__(self) -> str:
        return (
            f"{self.name}: Q={self.duty:.1f} kW, "
            f"{self.t_in:.2f} -> {self.t_out:.2f}°C, "
            f"{self.volume_flow_m3h:.1f} m3/h, LMTD={self.lmtd:.2f}K, "
            f"UA={self.ua:.1f} kW/K"
        )


def _lmtd(td_in: float, td_out: float) -> float:
    """대수평균온도차. 두 온도차가 같으면 그 값을 그대로 쓴다."""
    if td_in <= 0 or td_out <= 0:
        raise ValueError(
            f"온도차가 0 이하다 (입구 {td_in:.2f}K, 출구 {td_out:.2f}K). "
            "approach 나 유량 설정을 확인할 것"
        )
    if math.isclose(td_in, td_out, rel_tol=1e-9):
        return td_in
    return (td_in - td_out) / math.log(td_in / td_out)


def _side(
    name: str,
    duty: float,
    t_ref: float,
    t_in: float,
    spec_volume: float,
    density: float,
    cp: float,
    heating: bool,
) -> HXResult:
    """2차측 공통 계산.

    spec_volume : 단위 열량당 유량 [liter/s per kW] (AHRI 550/590 기준값)
    heating     : True 면 2차측이 데워진다(응축기), False 면 식는다(증발기)
    """
    volume_flow_m3h = spec_volume * duty / 1000.0 * 3600.0
    mass_flow = density * volume_flow_m3h / 3600.0
    delta_t = duty / (mass_flow * cp)

    if heating:
        t_out = t_in + delta_t
        td_in, td_out = t_ref - t_in, t_ref - t_out
    else:
        t_out = t_in - delta_t
        td_in, td_out = t_in - t_ref, t_out - t_ref

    lmtd = _lmtd(td_in, td_out)
    return HXResult(
        name=name,
        duty=duty,
        t_refrigerant=t_ref,
        t_in=t_in,
        t_out=t_out,
        delta_t=delta_t,
        volume_flow_m3h=volume_flow_m3h,
        mass_flow=mass_flow,
        td_in=td_in,
        td_out=td_out,
        lmtd=lmtd,
        ua=duty / lmtd,
    )


def condenser_side(
    duty: float,
    t_cond: float,
    t_in: float,
    spec_volume: float = 0.054,
    density: float = 995.67,
    cp: float = 4.18,
) -> HXResult:
    """응축기 2차측(냉각수). spec_volume 기본값은 AHRI 550 의 0.054 L/s·kW."""
    return _side("응축기", duty, t_cond, t_in, spec_volume, density, cp, heating=True)


def evaporator_side(
    duty: float,
    t_evap: float,
    t_in: float,
    spec_volume: float = 0.043,
    density: float = 999.45,
    cp: float = 4.19,
) -> HXResult:
    """증발기 2차측(냉수). spec_volume 기본값은 AHRI 550 의 0.043 L/s·kW."""
    return _side("증발기", duty, t_evap, t_in, spec_volume, density, cp, heating=False)


# ==========================================================================
# standards.py
# ==========================================================================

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


# ==========================================================================
# retrofit.py
# ==========================================================================

@dataclass
class MachineSpec:
    """기존 압축기를 사이클 관점에서 표현한 것."""

    suction_volume_flow: float      # 1단 흡입 체적유량 [m3/s]
    stage_works: list[float]        # 단별 실제 엔탈피 상승 [kJ/kg]
    eta_is: list[float]             # 단별 단열효율
    eta_wire_to_shaft: float
    stages: int
    source_refrigerant: str

    @classmethod
    def from_result(cls, res: CycleResult) -> "MachineSpec":
        """설계 계산 결과에서 기계 사양을 뽑아낸다."""
        first = res.stage_results[0]
        return cls(
            suction_volume_flow=first.mass_flow / first.suction_density,
            stage_works=[st.dh_actual for st in res.stage_results],
            eta_is=[st.eta_isentropic for st in res.stage_results],
            eta_wire_to_shaft=res.inp.eta_wire_to_shaft,
            stages=res.stages,
            source_refrigerant=res.refrigerant,
        )

    @property
    def total_work(self) -> float:
        """단위질량당 총 일 [kJ/kg]."""
        return sum(self.stage_works)

    @property
    def suction_volume_flow_m3h(self) -> float:
        return self.suction_volume_flow * 3600.0


@dataclass
class RetrofitPoint:
    """냉매 하나를 기존 기계에 넣었을 때의 결과.

    운전조건(증발온도·응축온도)은 설계 그대로 두고 본다.
    응축온도는 압축기가 아니라 응축기와 외기가 정하는 값이기 때문이다.
    기계에서 고정되는 것은 '삼키는 부피' 와 '단위질량당 하는 일' 두 가지다.
    """

    refrigerant: str
    ok: bool
    message: str = ""

    # 운전조건 (설계와 동일)
    t_evap: float = 0.0
    t_cond: float = 0.0
    p_evap: float = 0.0
    p_cond: float = 0.0
    pressure_ratio: float = 0.0

    # 기계가 삼키는 부피는 같고, 밀도가 달라져 질량유량이 달라진다
    suction_density: float = 0.0        # [kg/m3]
    mass_flow: float = 0.0              # [kg/s]
    refrigerating_effect: float = 0.0   # 냉동효과 [kJ/kg]
    volumetric_capacity: float = 0.0    # 체적 냉동능력 [kJ/m3]

    # 능력과 동력
    capacity_kw: float = 0.0
    capacity_rt: float = 0.0
    capacity_ratio: float = 0.0         # 기준 냉매 대비
    shaft_power: float = 0.0
    input_power: float = 0.0
    cop: float = 0.0
    cop_ratio: float = 0.0
    discharge_temp: float = 0.0

    # 헤드(일) 여유 — 이 조건을 만들 수 있는가
    work_required: float = 0.0          # 이 조건에 필요한 일 [kJ/kg]
    work_available: float = 0.0         # 기계가 하는 일 [kJ/kg]
    head_margin: float = 0.0            # 여유율 [-] (0.1 이면 10% 여유)
    reachable_t_cond: Optional[float] = None   # 이 일로 갈 수 있는 최대 응축온도

    result: Optional[CycleResult] = None

    @property
    def head_ok(self) -> bool:
        return self.head_margin >= 0.0


def _required_work(inp: CycleInput, t_cond: float, stages: int) -> Optional[float]:
    """그 응축온도까지 올리는 데 필요한 단위질량당 일 [kJ/kg]."""
    try:
        res = solve(inp.at(t_cond=t_cond, t_evap=inp.te), stages=stages)
    except (ValueError, RuntimeError):
        return None
    return sum(st.dh_actual for st in res.stage_results)


def _solve_reachable_cond(
    inp: CycleInput, machine: MachineSpec, stages: int,
) -> tuple[Optional[float], str]:
    """기계가 낼 수 있는 일로 도달 가능한 응축온도를 찾는다.

    필요한 일은 응축온도가 올라갈수록 커진다. 다만 응축온도가 너무 낮으면
    서브콘덴서나 과냉 조건이 성립하지 않아 계산 자체가 안 되는 구간이 있다.
    그래서 먼저 계산 가능한 구간을 훑어 찾고, 그 안에서 이분법을 쓴다.
    """
    te = inp.te
    hi_limit = min(props.t_crit(inp.refrigerant) - 3.0, 130.0)
    lo_limit = te + 1.0
    if hi_limit <= lo_limit:
        return None, "증발온도가 임계온도에 너무 가깝다"

    target = machine.total_work

    # 1) 계산 가능한 (응축온도, 필요한 일) 을 훑는다
    samples: list[tuple[float, float]] = []
    steps = 18
    for i in range(steps + 1):
        t = lo_limit + (hi_limit - lo_limit) * i / steps
        w = _required_work(inp, t, stages)
        if w is not None:
            samples.append((t, w))
    if not samples:
        return None, "이 냉매로는 주어진 조건에서 사이클이 성립하지 않는다"

    lowest_t, lowest_w = samples[0]
    highest_t, highest_w = samples[-1]

    if lowest_w > target:
        return None, (
            f"기계의 일({target:.1f} kJ/kg)로는 가장 낮은 응축온도"
            f"({lowest_t:.0f}°C, {lowest_w:.1f} kJ/kg 필요)조차 만들지 못한다"
        )
    if highest_w < target:
        return highest_t, (
            f"임계점 부근({highest_t:.0f}°C)까지 여유가 있다. "
            "실제로는 다른 조건이 먼저 걸린다"
        )

    # 2) 필요한 일이 기계의 일을 넘어서는 지점을 찾는다
    lo, hi = lowest_t, highest_t
    for (t_a, w_a), (t_b, w_b) in zip(samples, samples[1:]):
        if w_a <= target <= w_b:
            lo, hi = t_a, t_b
            break

    for _ in range(24):
        mid = 0.5 * (lo + hi)
        w = _required_work(inp, mid, stages)
        if w is None:
            lo = mid          # 계산이 안 되는 구간은 위로 밀어낸다
            continue
        if w < target:
            lo = mid
        else:
            hi = mid
        if hi - lo < 0.02:
            break
    return 0.5 * (lo + hi), ""


def retrofit_one(
    machine: MachineSpec,
    base: CycleInput,
    refrigerant: str,
    stages: Optional[int] = None,
    baseline: Optional[RetrofitPoint] = None,
) -> RetrofitPoint:
    """냉매 하나를 기존 기계에 넣어 본다 (운전조건은 설계 그대로)."""
    stages = stages or machine.stages
    inp = base.at(refrigerant=refrigerant)

    try:
        t_crit = props.t_crit(refrigerant)
    except Exception as exc:
        return RetrofitPoint(refrigerant, False, f"물성을 읽을 수 없다: {exc}")
    if inp.tc >= t_crit - 1.0:
        return RetrofitPoint(
            refrigerant, False,
            f"응축온도({inp.tc:.0f}°C)가 임계온도({t_crit:.0f}°C)를 넘거나 붙는다",
        )

    try:
        res = solve(inp, stages=stages)
    except (ValueError, RuntimeError) as exc:
        return RetrofitPoint(refrigerant, False, f"사이클 계산 실패: {exc}")

    # 기계가 삼키는 부피는 그대로, 밀도가 달라져 질량유량이 달라진다
    first = res.stage_results[0]
    rho1 = first.suction_density
    mdot = rho1 * machine.suction_volume_flow

    dh_evap = (
        res.state(9).h - res.state(8).h if stages == 2
        else res.state(6).h - res.state(5).h
    )
    qe = mdot * dh_evap
    mdot_total = mdot * (1.0 + (res.subcond_mass_ratio or 0.0))

    work_required = sum(st.dh_actual for st in res.stage_results)
    work_available = machine.total_work
    margin = work_available / work_required - 1.0 if work_required > 0 else 0.0

    shaft = sum(
        st.dh_actual * (mdot if i == 0 else mdot_total)
        for i, st in enumerate(res.stage_results)
    )

    # 도달 가능 응축온도는 탐색 비용이 커서, 헤드가 모자랄 때만 구한다
    reachable: Optional[float] = None
    note = ""
    if margin < 0:
        reachable, _ = _solve_reachable_cond(inp, machine, stages)
        note = (
            f"헤드가 {abs(margin) * 100:.0f}% 모자란다. 이 기계로는 "
            f"응축 {inp.tc:.0f}°C 를 만들 수 없다"
        )
        if reachable is not None:
            note += f" (갈 수 있는 최대 응축온도 약 {reachable:.0f}°C)"

    point = RetrofitPoint(
        refrigerant=refrigerant,
        ok=True,
        message=note,
        t_evap=inp.te,
        t_cond=inp.tc,
        p_evap=res.state(1).p,
        p_cond=res.stage_results[-1].p_out,
        pressure_ratio=res.total_pressure_ratio,
        suction_density=rho1,
        mass_flow=mdot,
        refrigerating_effect=dh_evap,
        volumetric_capacity=rho1 * dh_evap,
        capacity_kw=qe,
        capacity_rt=qe / KW_PER_RT,
        shaft_power=shaft,
        input_power=shaft / machine.eta_wire_to_shaft,
        cop=qe / shaft if shaft > 0 else 0.0,
        discharge_temp=res.stage_results[-1].t_out,
        work_required=work_required,
        work_available=work_available,
        head_margin=margin,
        reachable_t_cond=reachable,
        result=res,
    )
    if baseline is not None and baseline.ok:
        point.capacity_ratio = point.capacity_kw / baseline.capacity_kw
        point.cop_ratio = point.cop / baseline.cop
    else:
        point.capacity_ratio = 1.0
        point.cop_ratio = 1.0
    return point


def retrofit(
    base: CycleInput,
    refrigerants: Sequence[str],
    stages: int = 2,
    machine: Optional[MachineSpec] = None,
) -> tuple[MachineSpec, list[RetrofitPoint]]:
    """기준 냉매로 설계한 기계에 여러 냉매를 넣어 비교한다.

    base         : 기준 냉매와 운전조건이 담긴 입력
    refrigerants : 비교할 냉매 목록 (기준 냉매를 맨 앞에 두면 보기 좋다)
    machine      : 기계 사양을 직접 줄 때. 없으면 base 로 설계 계산해서 뽑는다
    """
    if machine is None:
        machine = MachineSpec.from_result(solve(base, stages=stages))

    points: list[RetrofitPoint] = []
    baseline: Optional[RetrofitPoint] = None
    for ref in refrigerants:
        pt = retrofit_one(machine, base, ref, stages, baseline)
        if baseline is None and pt.ok:
            baseline = pt
            pt.capacity_ratio = 1.0
            pt.cop_ratio = 1.0
        points.append(pt)
    return machine, points


# ==========================================================================
# report.py
# ==========================================================================

LINE = "=" * 78
THIN = "-" * 78


def format_report(res: CycleResult) -> str:
    """사이클 결과 전체를 문자열로 만든다."""
    inp = res.inp
    out: list[str] = []
    add = out.append

    add(LINE)
    add(f" 터보 냉동기 사이클 해석 — {res.refrigerant} / {res.stages}단 압축")
    add(LINE)

    add("")
    add("[ 운전 조건 ]")
    add(f"  냉동능력        : {inp.capacity_rt:8.1f} RT   ({res.qe:.1f} kW)")
    add(f"  증발온도 Te     : {inp.te:8.2f} °C   (냉수 {inp.chilled_water_in:.1f} -> "
        f"{inp.chilled_water_out:.1f}°C, approach {inp.evap_approach:.1f}K)")
    add(f"  응축온도 Tc     : {inp.tc:8.2f} °C   (냉각 입구 {inp.cooling_medium_in:.1f}°C, "
        f"approach {inp.cond_approach:.1f}K)")
    add(f"  과열도 / 과냉도 : {inp.superheat:8.2f} / {inp.subcool:.2f} K")
    if res.stages == 2:
        tm = res.state(6).t
        auto = " (중간압 자동)" if inp.t_subcond is None else ""
        add(f"  서브콘덴서 온도 : {tm:8.2f} °C{auto}   "
            f"(중간단 유량비 x = {res.subcond_mass_ratio:.4f})")

    add("")
    add("[ 상태점 ]")
    add(f"  {'No':>2}  {'위치':<20} {'T[°C]':>9} {'P[kPa]':>10} "
        f"{'h[kJ/kg]':>10} {'d[kg/m3]':>10}")
    add(f"  {THIN[:72]}")
    for s in res.states:
        d = f"{s.d:10.2f}" if s.d is not None else " " * 10
        add(f"  {s.no:>2}  {s.name:<20} {s.t:9.2f} {s.p:10.2f} {s.h:10.2f} {d}")

    add("")
    add("[ 압축기 ]")
    for stage in res.stage_results:
        add(f"  - {stage.name}")
        add(f"      흡입/토출 압력   : {stage.p_in:9.2f} -> {stage.p_out:.2f} kPa "
            f"(압축비 {stage.pressure_ratio:.3f})")
        add(f"      흡입/토출 온도   : {stage.t_in:9.2f} -> {stage.t_out:.2f} °C "
            f"(등엔트로피 {stage.t_out_isentropic:.2f}°C)")
        add(f"      단열 헤드        : {stage.dh_isentropic:9.3f} kJ/kg "
            f"(실제 {stage.dh_actual:.3f}, η_is {stage.eta_isentropic:.3f})")
        add(f"      질량/체적 유량   : {stage.mass_flow:9.4f} kg/s, "
            f"{stage.volume_flow_m3h:.1f} m3/h")
        add(f"      축동력           : {stage.power:9.2f} kW")

    add("")
    add("[ 종합 성능 ]")
    add(f"  총 압축비       : {res.total_pressure_ratio:8.3f}")
    add(f"  냉매 유량       : 증발기 {res.mass_flow_evap:.4f} kg/s, "
        f"응축기 {res.mass_flow_total:.4f} kg/s")
    add(f"  1단 흡입 체적유량: {res.volume_flow_m3h:7.1f} m3/h")
    add(f"  응축 열량 Qc    : {res.qc:8.2f} kW")
    add(f"  총 축동력       : {res.shaft_power:8.2f} kW")
    add(f"  총 입력전력     : {res.input_power:8.2f} kW "
        f"(wire-to-shaft {inp.eta_wire_to_shaft:.3f})")
    add(f"  COP (축동력)    : {res.cop:8.3f}")
    add(f"  COP (입력전력)  : {res.cop_input:8.3f}   ({res.kw_per_rt:.4f} kW/RT)")
    err = res.energy_balance_error
    mark = "" if abs(err) < 0.5 else "   <- 확인 필요"
    add(f"  에너지 수지 오차: {err:8.3f} %   (Qc - Qe - W){mark}")

    if res.max_condition is not None:
        mc = res.max_condition
        add("")
        add(f"[ 최대 조건 (응축 {mc.t_cond:.1f}°C) ]")
        add(f"  최대 응축압력   : {mc.p_cond:8.2f} kPa (압축비 {mc.pressure_ratio:.3f})")
        add(f"  최대 토출온도   : {mc.t_discharge:8.2f} °C")
        add(f"  최대 축동력     : {mc.shaft_power:8.2f} kW")
        add(f"  최대 입력전력   : {mc.input_power:8.2f} kW")

    add(LINE)
    return "\n".join(out)


def format_hx(results: list[HXResult]) -> str:
    """열교환기 2차측 결과."""
    out = ["", "[ 열교환기 2차측 ]"]
    for r in results:
        out.append(f"  - {r.name}")
        out.append(f"      열량             : {r.duty:9.2f} kW")
        out.append(f"      2차측 온도       : {r.t_in:9.2f} -> {r.t_out:.2f} °C "
                   f"(Δ{r.delta_t:.2f}K)")
        out.append(f"      유량             : {r.volume_flow_m3h:9.2f} m3/h "
                   f"({r.mass_flow:.2f} kg/s)")
        out.append(f"      온도차 입구/출구 : {r.td_in:9.2f} / {r.td_out:.2f} K")
        out.append(f"      LMTD / UA        : {r.lmtd:9.3f} K / {r.ua:.2f} kW/K")
    return "\n".join(out)


def format_iplv(res: IplvResult) -> str:
    """IPLV 결과 표."""
    out = ["", f"[ IPLV — {'공랭' if res.medium == 'air' else '수냉'} 기준 ]"]
    out.append(f"  {'부하':>6} {'냉각입구':>9} {'응축온도':>9} {'능력[kW]':>10} "
               f"{'입력[kW]':>10} {'COP':>7} {'kW/RT':>8}")
    out.append("  " + THIN[:64])
    for p in res.points:
        out.append(
            f"  {p.load * 100:5.0f}% {p.medium_in:9.1f} "
            f"{p.t_cond:9.1f} {p.qe:10.1f} "
            f"{p.input_power:10.2f} {p.cop:7.3f} {p.kw_per_rt:8.4f}"
        )
    out.append("  " + THIN[:64])
    out.append(f"  {res.name} : COP {res.iplv_cop:.3f} / {res.iplv_kw_per_rt:.4f} kW/RT")
    out.append(f"  부분부하 효율 근거 : {res.basis}")
    return "\n".join(out)


def format_retrofit(machine, points) -> str:
    """같은 압축기에 냉매만 바꿨을 때의 비교표."""
    out = ["", LINE, " 냉매 교체 검토 — 같은 압축기, 같은 운전조건", LINE, ""]
    out.append(f"  기준 냉매        : {machine.source_refrigerant}")
    out.append(f"  흡입 체적유량    : {machine.suction_volume_flow_m3h:9.1f} m3/h  (고정)")
    out.append(f"  단위질량당 일    : {machine.total_work:9.2f} kJ/kg  (고정)")
    out.append("")
    out.append(
        f"  {'냉매':<12}{'흡입밀도':>9}{'체적능력':>10}{'능력':>11}{'능력비':>8}"
        f"{'압축비':>8}{'축동력':>10}{'COP':>7}{'COP비':>7}{'헤드여유':>9}"
    )
    out.append(
        f"  {'':<12}{'kg/m3':>9}{'kJ/m3':>10}{'RT':>11}{'':>8}{'':>8}{'kW':>10}"
        f"{'':>7}{'':>7}{'':>9}"
    )
    out.append("  " + THIN[:90])
    for p in points:
        if not p.ok:
            out.append(f"  {p.refrigerant:<12}  {p.message}")
            continue
        out.append(
            f"  {p.refrigerant:<12}{p.suction_density:>9.2f}"
            f"{p.volumetric_capacity:>10.0f}{p.capacity_rt:>11.1f}"
            f"{p.capacity_ratio * 100:>7.0f}%{p.pressure_ratio:>8.2f}"
            f"{p.shaft_power:>10.1f}{p.cop:>7.3f}{p.cop_ratio * 100:>6.0f}%"
            f"{p.head_margin * 100:>8.0f}%"
        )
    out.append("  " + THIN[:90])
    for p in points:
        if p.ok and p.message:
            out.append(f"  ! {p.refrigerant}: {p.message}")
    out.append("")
    out.append("  읽는 법")
    out.append("    체적능력 : 흡입 1 m3 당 낼 수 있는 냉동능력. 같은 기계면")
    out.append("               능력이 이 값에 비례한다")
    out.append("    헤드여유 : 이 운전조건에 필요한 일 대비 기계가 하는 일의 여유.")
    out.append("               음수면 그 응축온도를 만들지 못한다")
    out.append(LINE)
    return "\n".join(out)


# ==========================================================================
# svg.py
# ==========================================================================

# ---------------------------------------------------------------------------
# 색
# ---------------------------------------------------------------------------
# 사이클(파랑·주황)은 눈에 띄게, 보조선은 뒤로 물러나게 잡았다.
# 보조선끼리는 색만이 아니라 '선 모양'과 '라벨'로도 구분되므로
# 색을 못 알아봐도 읽을 수 있다.

COLORS_LIGHT = {
    "cycle": "#2a78d6",
    "compression": "#eb6834",
    "dome": "#6f6e68",
    "isotherm": "#5d9c74",
    "quality": "#9a9992",
    "isentrope": "#8b82bb",
    "isochore": "#a98a5e",
    "grid": "#ebeae5",
    "axis": "#cfcec8",
    "text": "#52514e",
    "text_strong": "#0b0b0b",
    "surface": "#fcfcfb",
}
COLORS_DARK = {
    "cycle": "#3987e5",
    "compression": "#d95926",
    "dome": "#9b9a92",
    "isotherm": "#5fa87b",
    "quality": "#6f6e68",
    "isentrope": "#9085e9",
    "isochore": "#b08f5c",
    "grid": "#262625",
    "axis": "#3a3a37",
    "text": "#c3c2b7",
    "text_strong": "#ffffff",
    "surface": "#1a1a19",
}

#: 보조선의 선 모양 (색을 못 구분해도 알아볼 수 있게)
DASH = {
    "isotherm": "",
    "quality": "1.5 3",
    "isentrope": "6 3",
    "isochore": "8 2.5 1.5 2.5",
}


@dataclass
class ChartOptions:
    """선도에 무엇을 그릴지."""

    isotherms: bool = True
    quality: bool = True
    isentropes: bool = True
    isochores: bool = True
    labels: bool = True
    width: float = 900.0
    height: float = 640.0
    dark: bool = False
    #: 사이클 주변을 얼마나 넓게 보여줄지 (0.3 이면 양옆 30% 여유)
    margin: float = 0.32
    legend: bool = True


@dataclass
class _Box:
    """그림 좌표계. 데이터 좌표를 화면 좌표로 옮긴다."""

    width: float
    height: float
    pad_left: float
    pad_right: float
    pad_top: float
    pad_bottom: float
    h_min: float
    h_max: float
    log_p_min: float
    log_p_max: float

    def x(self, h: float) -> float:
        span = self.h_max - self.h_min or 1.0
        inner = self.width - self.pad_left - self.pad_right
        return self.pad_left + (h - self.h_min) / span * inner

    def y(self, p: float) -> float:
        span = self.log_p_max - self.log_p_min or 1.0
        inner = self.height - self.pad_top - self.pad_bottom
        frac = (math.log10(max(p, 1e-9)) - self.log_p_min) / span
        return self.height - self.pad_bottom - frac * inner

    @property
    def p_min(self) -> float:
        return 10.0**self.log_p_min

    @property
    def p_max(self) -> float:
        return 10.0**self.log_p_max

    def inside(self, h: float, p: float) -> bool:
        return self.h_min <= h <= self.h_max and self.p_min <= p <= self.p_max


def _sig(value: float, digits: int = 2) -> str:
    """유효숫자 몇 자리로 짧게 적는다 (0.01147 -> 0.011)."""
    if value == 0:
        return "0"
    exp = math.floor(math.log10(abs(value)))
    rounded = round(value, -(exp - digits + 1))
    text = f"{rounded:.{max(0, digits - 1 - exp)}f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _esc(text) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


# ---------------------------------------------------------------------------
# 눈금
# ---------------------------------------------------------------------------

def _pressure_ticks(p_min: float, p_max: float) -> list[float]:
    """로그 축 눈금 (1·2·3·5 × 10^n)."""
    ticks: list[float] = []
    exp = math.floor(math.log10(p_min))
    while 10.0**exp <= p_max * 10:
        for m in (1, 2, 3, 5):
            v = m * 10.0**exp
            if p_min <= v <= p_max:
                ticks.append(v)
        exp += 1
    return ticks


def _enthalpy_ticks(h_min: float, h_max: float, target: int = 8) -> list[float]:
    span = h_max - h_min
    if span <= 0:
        return [h_min]
    raw = span / target
    exp = math.floor(math.log10(raw))
    step = 10.0**exp
    for m in (1, 2, 2.5, 5, 10):
        if m * 10.0**exp >= raw:
            step = m * 10.0**exp
            break
    ticks: list[float] = []
    v = math.ceil(h_min / step) * step
    while v <= h_max:
        ticks.append(v)
        v += step
    return ticks


def _nice_step(span: float, target: int) -> float:
    """보조선 간격을 보기 좋은 값으로 고른다."""
    if span <= 0:
        return 1.0
    raw = span / max(target, 1)
    exp = math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if m * 10.0**exp >= raw:
            return m * 10.0**exp
    return 10.0**(exp + 1)


# ---------------------------------------------------------------------------
# 보조선 계산
# ---------------------------------------------------------------------------

def _p_grid(box: _Box, n: int = 46) -> list[float]:
    """압력 축을 로그로 균등 분할한다."""
    lo, hi = box.log_p_min, box.log_p_max
    return [10.0 ** (lo + (hi - lo) * i / (n - 1)) for i in range(n)]


def _sat_table(fluid: str, box: _Box, n: int = 140):
    """화면 범위를 덮는 포화 물성표. 포화선과 등건도선이 함께 쓴다."""
    t_crit = props.t_crit(fluid)
    t_hi = t_crit - 0.15
    t_lo = props.t_sat(fluid, box.p_min, q=1) - 25.0
    return props.saturation_table(fluid, t_lo, t_hi, n)


def _saturation(table) -> tuple[list, list]:
    """포화액선·포화증기선을 (h, p) 목록으로."""
    liq = [(h_f, p) for _, p, h_f, _ in table]
    vap = [(h_g, p) for _, p, _, h_g in table]
    return liq, vap


def _isotherm(fluid: str, t: float, box: _Box) -> list[tuple[float, float]]:
    """등온선 하나. 액 -> 2상(수평) -> 과열증기 순으로 이어 붙인다.

    과냉액 구간은 거의 수직, 2상 구간은 수평, 과열 구간은 오른쪽 아래로
    휘는 곡선이 된다. 실제 냉매 선도의 등온선 모양이다.
    """
    t_crit = props.t_crit(fluid)

    if t >= t_crit:
        pressures = list(reversed(_p_grid(box, 40)))
        hs = props.h_tp_many(fluid, [(t, p) for p in pressures])
        return [(h, p) for h, p in zip(hs, pressures)]

    try:
        p_sat = props.p_sat(fluid, t, q=1)
        h_f = props.h_sat(fluid, t, 0)
        h_g = props.h_sat(fluid, t, 1)
    except Exception:
        return []

    # 1) 과냉 액 구간 : 높은 압력에서 포화압까지 (거의 수직)
    liquid_p = sorted((p for p in _p_grid(box, 16) if p > p_sat), reverse=True)
    # 3) 과열 증기 구간 : 포화압에서 낮은 압력으로
    vapor_p = sorted(p for p in _p_grid(box, 30) if p < p_sat)

    hs = props.h_tp_many(fluid, [(t, p) for p in liquid_p + vapor_p])
    n_liq = len(liquid_p)

    pts: list[tuple[float, float]] = []
    for h, p in zip(hs[:n_liq], liquid_p):
        if h == h:
            pts.append((h, p))
    pts.append((h_f, p_sat))      # 2) 2상 구간 : 포화압에서 수평
    pts.append((h_g, p_sat))
    for h, p in zip(hs[n_liq:], vapor_p):
        if h == h:
            pts.append((h, p))
    return pts


def _quality_line(table, x: float) -> list[tuple[float, float]]:
    """등건도선 (포화 영역 안). 포화표를 그대로 쓴다."""
    return [(h_f + x * (h_g - h_f), p) for _, p, h_f, h_g in table]


def _grid_line(
    grid: list[tuple[float, list[tuple[float, float, float, float]]]],
    index: int,
    value: float,
) -> list[tuple[float, float]]:
    """격자에서 어떤 물성이 주어진 값이 되는 자리를 찾아 선을 만든다.

    index 3 은 엔트로피, 4 는 밀도 (격자 한 칸은 (T, h, s, d) 순서다).
    압력마다 한 줄씩 훑으면서 값이 걸치는 구간을 선형보간한다.
    """
    pts: list[tuple[float, float]] = []
    col = index - 1          # (T, h, s, d) 에서의 위치
    for p_kpa, rows in grid:
        hit = None
        for a, b in zip(rows, rows[1:]):
            va, vb = a[col], b[col]
            if (va - value) * (vb - value) <= 0 and va != vb:
                f = (value - va) / (vb - va)
                hit = a[1] + f * (b[1] - a[1])      # 엔탈피 보간
                break
        pts.append((hit if hit is not None else float("nan"), p_kpa))
    return pts


def _grid_range(
    grid: list[tuple[float, list[tuple[float, float, float, float]]]],
    index: int,
) -> tuple[float, float]:
    """격자 안에서 그 물성이 갖는 최소·최대."""
    col = index - 1
    values = [row[col] for _, rows in grid for row in rows]
    return (min(values), max(values)) if values else (0.0, 0.0)


# -----------------------------------------------------------------------# ---------------------------------------------------------------------------
# 그리기 도우미
# ---------------------------------------------------------------------------

def _polyline(pts: Iterable[tuple[float, float]], box: _Box) -> str:
    """보이는 구간만 이어서 path 문자열을 만든다.

    엔탈피가 nan 이면 그 자리에서 선을 끊는다 (2상 영역을 건너뛸 때 쓴다).
    """
    d: list[str] = []
    pen = False
    prev_inside = False
    for h, p in pts:
        if h != h:            # nan
            pen = False
            prev_inside = False
            continue
        inside = box.inside(h, p)
        if not inside and not prev_inside:
            pen = False
            prev_inside = False
            continue
        # 경계를 넘나드는 점은 한 번 더 찍어 선이 끊기지 않게 한다
        d.append(("L" if pen else "M") + f"{box.x(h):.1f},{box.y(p):.1f}")
        pen = True
        prev_inside = inside
    return " ".join(d)


@dataclass
class _Labeller:
    """라벨이 서로 겹치지 않게 놓는다."""

    placed: list[tuple[float, float]] = field(default_factory=list)
    min_gap: float = 26.0

    def try_place(self, x: float, y: float) -> bool:
        for px, py in self.placed:
            if abs(px - x) < self.min_gap and abs(py - y) < 13:
                return False
        self.placed.append((x, y))
        return True


def _label_at_edge(
    pts: list[tuple[float, float]], box: _Box, side: str
) -> Optional[tuple[float, float]]:
    """선이 화면 가장자리에 닿는 지점을 찾아 라벨 자리로 준다."""
    inside = [(h, p) for h, p in pts if box.inside(h, p)]
    if not inside:
        return None
    if side == "bottom":
        h, p = min(inside, key=lambda hp: hp[1])
    elif side == "top":
        h, p = max(inside, key=lambda hp: hp[1])
    elif side == "right":
        h, p = max(inside, key=lambda hp: hp[0])
    else:
        h, p = min(inside, key=lambda hp: hp[0])
    return box.x(h), box.y(p)


# ---------------------------------------------------------------------------
# 본체
# ---------------------------------------------------------------------------

def ph_diagram_svg(
    res: CycleResult,
    width: Optional[float] = None,
    height: Optional[float] = None,
    dark: bool = False,
    options: Optional[ChartOptions] = None,
) -> str:
    """사이클을 실제 냉매 선도 모양의 P-h 선도로 그린다."""
    opt = options or ChartOptions()
    if width is not None:
        opt.width = width
    if height is not None:
        opt.height = height
    opt.dark = dark or opt.dark

    c = COLORS_DARK if opt.dark else COLORS_LIGHT
    fluid = res.refrigerant
    W, H = opt.width, opt.height

    # --- 표시 범위 ---
    hs = [s.h for s in res.states]
    ps = [s.p for s in res.states]
    h_pad = (max(hs) - min(hs)) * opt.margin
    box = _Box(
        W, H, 78, 30, 74 if opt.legend else 46, 56,
        min(hs) - h_pad, max(hs) + h_pad,
        math.log10(min(ps) * 0.42), math.log10(max(ps) * 2.6),
    )

    out: list[str] = []
    add = out.append
    add(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.0f} {H:.0f}" '
        f'width="100%" role="img" aria-label="P-h 선도" '
        f'style="max-width:{W:.0f}px;height:auto;'
        f'font-family:system-ui,-apple-system,sans-serif">'
    )
    add(f'<rect width="{W}" height="{H}" fill="{c["surface"]}"/>')
    pw = W - box.pad_left - box.pad_right
    ph = H - box.pad_top - box.pad_bottom
    add(
        f'<clipPath id="pl"><rect x="{box.pad_left}" y="{box.pad_top}" '
        f'width="{pw}" height="{ph}"/></clipPath>'
    )

    # --- 격자 ---
    for p in _pressure_ticks(box.p_min, box.p_max):
        y = box.y(p)
        add(f'<line x1="{box.pad_left}" y1="{y:.1f}" x2="{W - box.pad_right}" '
            f'y2="{y:.1f}" stroke="{c["grid"]}" stroke-width="1"/>')
        add(f'<text x="{box.pad_left - 8}" y="{y + 4:.1f}" text-anchor="end" '
            f'font-size="11" fill="{c["text"]}">{p:,.0f}</text>')
    for h in _enthalpy_ticks(box.h_min, box.h_max):
        x = box.x(h)
        add(f'<line x1="{x:.1f}" y1="{box.pad_top}" x2="{x:.1f}" '
            f'y2="{H - box.pad_bottom}" stroke="{c["grid"]}" stroke-width="1"/>')
        add(f'<text x="{x:.1f}" y="{H - box.pad_bottom + 18:.1f}" '
            f'text-anchor="middle" font-size="11" fill="{c["text"]}">{h:,.0f}</text>')

    add('<g clip-path="url(#pl)">')
    labeller = _Labeller()
    label_bits: list[str] = []

    def draw(pts, color, dash, wdt=1.0, opacity=1.0):
        d = _polyline(pts, box)
        if d:
            dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
            add(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{wdt}"'
                f'{dash_attr} stroke-opacity="{opacity}" stroke-linejoin="round"/>')
        return d

    def put_label(pts, side, text, color, dx=0.0, dy=0.0, anchor="middle"):
        if not opt.labels:
            return
        spot = _label_at_edge(pts, box, side)
        if spot is None:
            return
        x, y = spot[0] + dx, spot[1] + dy
        # 글자가 그래프 밖으로 삐져나가지 않게 가둔다
        half = len(str(text)) * 3.2
        x = min(max(x, box.pad_left + half + 2), W - box.pad_right - half - 2)
        y = min(max(y, box.pad_top + 11), H - box.pad_bottom - 4)
        if not labeller.try_place(x, y):
            return
        label_bits.append(
            f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" font-size="10" '
            f'fill="{color}" paint-order="stroke" stroke="{c["surface"]}" '
            f'stroke-width="3" stroke-linejoin="round">{_esc(text)}</text>'
        )

    t_crit = props.t_crit(fluid)
    sat_table = _sat_table(fluid, box)

    # --- 등온선 ---
    if opt.isotherms:
        t_lo = props.t_sat(fluid, box.p_min, q=1)
        t_hi = min(t_crit + 10.0, props.t_hp(fluid, box.h_max, box.p_min))
        step = _nice_step(t_hi - t_lo, 11)
        t = math.ceil(t_lo / step) * step
        while t <= t_hi:
            pts = _isotherm(fluid, t, box)
            if draw(pts, c["isotherm"], DASH["isotherm"], 0.9, 0.85):
                put_label(pts, "bottom", f"{t:g}°C", c["isotherm"], 0, -5)
            t += step

    # --- 등건도선 ---
    if opt.quality:
        for x_q in (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9):
            pts = _quality_line(sat_table, x_q)
            if draw(pts, c["quality"], DASH["quality"], 0.9, 0.9):
                put_label(pts, "bottom", f"{x_q:.1f}", c["quality"], 0, -5)

    # --- 과열증기 격자 (등엔트로피선·등비체적선에 쓴다) ---
    grid = []
    if opt.isentropes or opt.isochores:
        try:
            p_grid = _p_grid(box, 26)
            t_top = props.t_hp(fluid, box.h_max, box.p_min)
            t_bot = props.t_sat(fluid, box.p_min, q=1)
            grid = props.vapor_grid(
                fluid, p_grid, max(30.0, min(t_top - t_bot, 160.0)), 16
            )
        except Exception:
            grid = []

    # --- 등엔트로피선 ---
    if opt.isentropes and grid:
        try:
            # 화면에 보이는 '과열증기 영역' 안에서만 s 범위를 잡는다.
            # 과냉액까지 포함하면 범위가 지나치게 넓어져,
            # 정작 압축 구간 주변에는 선이 한 줄도 안 그려진다.
            lo, hi = _grid_range(grid, 3)
            step = _nice_step(hi - lo, 9)
            sv = math.ceil(lo / step) * step
            while sv <= hi + 1e-9:
                pts = _grid_line(grid, 3, sv)
                if draw(pts, c["isentrope"], DASH["isentrope"], 0.9, 0.85):
                    put_label(pts, "top", f"s={sv:g}", c["isentrope"], 0, 13)
                sv += step
        except Exception:
            pass

    # --- 등비체적선 ---
    if opt.isochores and grid:
        try:
            d_lo, d_hi = _grid_range(grid, 4)
            steps = 5
            for i in range(steps + 1):
                dens = d_lo * (d_hi / d_lo) ** (i / steps)
                pts = _grid_line(grid, 4, dens)
                if draw(pts, c["isochore"], DASH["isochore"], 0.9, 0.8):
                    put_label(pts, "right", f"v={_sig(1 / dens)}", c["isochore"],
                              -4, -5, "end")
        except Exception:
            pass

    # --- 포화선 ---
    liq, vap = _saturation(sat_table)
    draw(liq, c["dome"], "", 2.2)
    draw(vap, c["dome"], "", 2.2)

    # --- 임계점 ---
    try:
        from CoolProp.CoolProp import PropsSI as _P

        name = props.coolprop_name(fluid)
        p_crit = _P("Pcrit", "", 0, "", 0, name) / 1000.0
        h_crit = props.h_tp(fluid, t_crit + 0.05, p_crit)
        if box.inside(h_crit, p_crit):
            add(f'<circle cx="{box.x(h_crit):.1f}" cy="{box.y(p_crit):.1f}" r="3.5" '
                f'fill="none" stroke="{c["dome"]}" stroke-width="1.6"/>')
            label_bits.append(
                f'<text x="{box.x(h_crit):.1f}" y="{box.y(p_crit) - 8:.1f}" '
                f'text-anchor="middle" font-size="10" fill="{c["text"]}" '
                f'paint-order="stroke" stroke="{c["surface"]}" stroke-width="3">'
                f'임계점</text>'
            )
    except Exception:
        pass

    # --- 사이클 ---
    cycle = [(s.h, s.p) for s in res.states]
    d = " ".join(
        ("M" if i == 0 else "L") + f"{box.x(h):.1f},{box.y(p):.1f}"
        for i, (h, p) in enumerate(cycle + cycle[:1])
    )
    add(f'<path d="{d}" fill="none" stroke="{c["cycle"]}" stroke-width="2.4" '
        f'stroke-linejoin="round"/>')

    for a, b in (((1, 2),) if res.stages == 1 else ((1, 2), (3, 4))):
        sa, sb = res.state(a), res.state(b)
        add(f'<line x1="{box.x(sa.h):.1f}" y1="{box.y(sa.p):.1f}" '
            f'x2="{box.x(sb.h):.1f}" y2="{box.y(sb.p):.1f}" '
            f'stroke="{c["compression"]}" stroke-width="4" stroke-linecap="round"/>')

    add("".join(label_bits))
    add("</g>")

    # --- 상태점 ---
    for s, (dx, dy) in zip(res.states, _state_offsets(res, box)):
        px, py = box.x(s.h), box.y(s.p)
        add(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="4.8" fill="{c["cycle"]}" '
            f'stroke="{c["surface"]}" stroke-width="2">'
            f'<title>{_esc(f"{s.no}. {s.name} / {s.t:.2f}°C / {s.p:.1f} kPa / {s.h:.2f} kJ/kg")}'
            f'</title></circle>')
        add(f'<text x="{px + dx:.1f}" y="{py + dy:.1f}" font-size="12.5" '
            f'font-weight="700" fill="{c["text_strong"]}" paint-order="stroke" '
            f'stroke="{c["surface"]}" stroke-width="3.5" stroke-linejoin="round">'
            f'{s.no}</text>')

    # --- 축 ---
    add(f'<line x1="{box.pad_left}" y1="{box.pad_top}" x2="{box.pad_left}" '
        f'y2="{H - box.pad_bottom}" stroke="{c["axis"]}" stroke-width="1"/>')
    add(f'<line x1="{box.pad_left}" y1="{H - box.pad_bottom}" '
        f'x2="{W - box.pad_right}" y2="{H - box.pad_bottom}" '
        f'stroke="{c["axis"]}" stroke-width="1"/>')
    add(f'<text x="{W / 2:.0f}" y="{H - 10:.0f}" text-anchor="middle" font-size="12" '
        f'fill="{c["text"]}">엔탈피 h [kJ/kg]</text>')
    add(f'<text x="17" y="{H / 2:.0f}" text-anchor="middle" font-size="12" '
        f'fill="{c["text"]}" transform="rotate(-90 17 {H / 2:.0f})">'
        f'압력 P [kPa] (로그)</text>')
    add(f'<text x="{box.pad_left}" y="26" font-size="13.5" font-weight="700" '
        f'fill="{c["text_strong"]}">{_esc(fluid)} · {res.stages}단 압축 · '
        f'COP {res.cop:.2f}</text>')

    # --- 범례 ---
    if opt.legend:
        add(_legend(c, opt, W, box))


    add("</svg>")
    return "".join(out)


def _legend(c: dict, opt: ChartOptions, W: float, box: _Box) -> str:
    """범례를 그래프 위쪽 바깥에 가로로 한 줄 놓는다.

    그래프 안에 두면 포화선이나 보조선을 가려서 밖으로 뺐다.
    """
    rows = [
        (c["cycle"], "", "사이클"),
        (c["compression"], "", "압축"),
        (c["dome"], "", "포화선"),
    ]
    if opt.isotherms:
        rows.append((c["isotherm"], DASH["isotherm"], "등온선 [°C]"))
    if opt.quality:
        rows.append((c["quality"], DASH["quality"], "등건도선 x"))
    if opt.isentropes:
        rows.append((c["isentrope"], DASH["isentrope"], "등엔트로피선 s [kJ/kg·K]"))
    if opt.isochores:
        rows.append((c["isochore"], DASH["isochore"], "등비체적선 v [m³/kg]"))

    out: list[str] = []
    x = box.pad_left
    y = 46.0
    line_h = 17.0
    avail = W - box.pad_left - box.pad_right

    for color, dash, name in rows:
        w = 30 + len(name) * 6.6 + 14   # 글자 폭 어림
        if x - box.pad_left + w > avail:   # 줄이 넘치면 다음 줄로
            x = box.pad_left
            y += line_h
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        out.append(
            f'<line x1="{x:.1f}" y1="{y:.1f}" x2="{x + 22:.1f}" y2="{y:.1f}" '
            f'stroke="{color}" stroke-width="2.2"{dash_attr} stroke-linecap="round"/>'
        )
        out.append(
            f'<text x="{x + 27:.1f}" y="{y + 3.5:.1f}" font-size="10.5" '
            f'fill="{c["text"]}">{_esc(name)}</text>'
        )
        x += w
    return "".join(out)


def _state_offsets(res: CycleResult, box: _Box) -> list[tuple[float, float]]:
    """상태점 번호가 겹치지 않게 흩어 놓는다."""
    offsets: list[tuple[float, float]] = []
    placed: list[tuple[float, float]] = []
    for s in res.states:
        px, py = box.x(s.h), box.y(s.p)
        crowded = sum(1 for qx, qy in placed if abs(qx - px) < 15 and abs(qy - py) < 15)
        offsets.append([(9, -8), (9, 16), (-16, -8), (-16, 16)][crowded % 4])
        placed.append((px, py))
    return offsets


# ==========================================================================
# webui.py
# ==========================================================================

import html as html_mod
import os
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


#: 이미 떠 있는 프로그램을 찾을 때 뒤져볼 포트 범위
PORT_RANGE = range(8765, 8785)

#: /ping 이 돌려주는 표시. 우리 프로그램인지 확인하는 용도.
PING_TOKEN = "turbochiller-ok"

REFRIGERANTS = [
    "R1234ze(E)",
    "R134a",
    "R1234yf",
    "R513A.mix",
    "R513B.mix",
    "R1233zd(E)",
    "R245fa",
    "R1336mzz(Z)",
]


@dataclass
class Field:
    """입력 칸 하나의 정의."""

    key: str
    label: str
    default: Any
    kind: str = "number"          # number | select | check
    step: str = "0.1"
    choices: tuple = ()
    group: str = ""
    hint: str = ""


FIELDS: tuple[Field, ...] = (
    Field("stages", "압축 단수", 2, "select", choices=((2, "2단 압축"), (1, "1단 압축")),
          group="기본 사양"),
    Field("refrigerant", "냉매", "R1234ze(E)", "select",
          choices=tuple((r, r) for r in REFRIGERANTS), group="기본 사양"),
    Field("capacity_rt", "냉동능력 [RT]", 150.0, step="1", group="기본 사양"),

    Field("chilled_water_in", "냉수 입구온도 [°C]", 12.0, group="증발기 (냉수)"),
    Field("chilled_water_out", "냉수 출구온도 [°C]", 7.0, group="증발기 (냉수)"),
    Field("evap_approach", "증발기 approach [K]", 1.0, group="증발기 (냉수)"),
    Field("superheat", "과열도 [K]", 1.0, group="증발기 (냉수)"),

    Field("cooling_medium_in", "냉각 공기/물 입구온도 [°C]", 35.0, step="0.5",
          group="응축기"),
    Field("cond_approach", "응축기 approach [K]", 15.0, step="0.5", group="응축기"),
    Field("subcool", "과냉도 [K]", 3.0, group="응축기"),

    Field("eta_is_stage1", "1단 단열효율", 0.80, step="0.01", group="압축기"),
    Field("eta_is_stage2", "2단 단열효율", 0.80, step="0.01", group="압축기"),
    Field("eta_wire_to_shaft", "wire-to-shaft 효율", 0.89, step="0.01", group="압축기"),
    Field("dp_suction", "흡입관 압력손실 [kPa]", 3.0, step="0.5", group="압축기"),
    Field("dp_discharge", "토출관 압력손실 [kPa]", 5.0, step="0.5", group="압축기"),

    Field("t_subcond", "서브콘덴서 온도 [°C]", "", step="0.5", group="서브콘덴서",
          hint="비워두면 중간압을 √(P1·P2) 로 자동"),
    Field("subcond_mass_ratio", "중간단 유량비 x", "", step="0.01", group="서브콘덴서",
          hint="비워두면 에너지 밸런스로 계산"),

    Field("t_cond_max", "최대 응축온도 [°C]", 70.0, step="1", group="기타"),

    Field("show_retrofit", "냉매 교체 검토 (같은 압축기)", False, "check",
          group="기타",
          hint="지금 냉매로 만든 기계에 다른 냉매를 넣으면 어떻게 되는지"),
    Field("excel_compat", "엑셀 호환 모드", False, "check", group="기타",
          hint="원본 엑셀과 똑같이 계산"),
    Field("show_iplv", "IPLV 계산 (조금 느림)", False, "check", group="기타"),
)

FIELD_BY_KEY = {f.key: f for f in FIELDS}


# ---------------------------------------------------------------------------
# 입력 해석
# ---------------------------------------------------------------------------

def parse_query(query: dict[str, list[str]]) -> dict[str, Any]:
    """주소창의 값들을 읽어 필드 값 사전으로 만든다."""
    values: dict[str, Any] = {}
    first_visit = not query

    for f in FIELDS:
        raw = query.get(f.key, [None])[0]

        if f.kind == "check":
            # 체크박스는 꺼져 있으면 아예 전송되지 않는다
            values[f.key] = f.default if first_visit else (raw is not None)
            continue

        if raw is None or raw == "":
            values[f.key] = f.default if first_visit else ("" if f.default == "" else f.default)
            if raw == "":
                values[f.key] = ""
            continue

        if f.kind == "select":
            values[f.key] = int(raw) if f.key == "stages" else raw
        else:
            try:
                values[f.key] = float(raw)
            except ValueError:
                values[f.key] = f.default
    return values


def build_input(values: dict[str, Any]) -> tuple[CycleInput, int]:
    """필드 값으로 CycleInput 을 만든다."""

    def num(key: str) -> float:
        v = values.get(key, FIELD_BY_KEY[key].default)
        return float(v) if v != "" else float(FIELD_BY_KEY[key].default)

    def opt(key: str) -> Optional[float]:
        v = values.get(key, "")
        return None if v == "" or v is None else float(v)

    compat = bool(values.get("excel_compat"))
    inp = CycleInput(
        refrigerant=str(values.get("refrigerant", "R1234ze(E)")),
        capacity_rt=num("capacity_rt"),
        chilled_water_in=num("chilled_water_in"),
        chilled_water_out=num("chilled_water_out"),
        evap_approach=num("evap_approach"),
        superheat=num("superheat"),
        cooling_medium_in=num("cooling_medium_in"),
        cond_approach=num("cond_approach"),
        subcool=num("subcool"),
        dp_suction=num("dp_suction"),
        dp_discharge=num("dp_discharge"),
        eta_is_stage1=num("eta_is_stage1"),
        eta_is_stage2=num("eta_is_stage2"),
        eta_wire_to_shaft=num("eta_wire_to_shaft"),
        t_subcond=opt("t_subcond"),
        subcond_mass_ratio=opt("subcond_mass_ratio"),
        t_cond_max=num("t_cond_max"),
        eta_is_max=num("eta_is_stage1"),
        compat=ExcelCompat(
            temperature_mixing=compat, condenser_duty_first_stage_flow=compat
        ),
    )
    return inp, int(values.get("stages", 2))


# ---------------------------------------------------------------------------
# HTML 만들기
# ---------------------------------------------------------------------------

def esc(text: Any) -> str:
    return html_mod.escape(str(text), quote=True)


STYLE = """
:root{
  color-scheme: light dark;
  --bg:#f6f6f4; --panel:#fcfcfb; --line:#e0dfd9;
  --ink:#0b0b0b; --ink2:#52514e; --ink3:#86857e;
  --accent:#2a78d6; --warn:#eb6834; --ok:#1baf7a;
}
@media (prefers-color-scheme: dark){
  :root{ --bg:#121211; --panel:#1a1a19; --line:#2f2f2c;
         --ink:#ffffff; --ink2:#c3c2b7; --ink3:#8b8a82; --accent:#3987e5; }
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);
     font-family:'Malgun Gothic','Apple SD Gothic Neo',system-ui,sans-serif;
     font-size:14px;line-height:1.55}
.wrap{display:flex;gap:18px;align-items:flex-start;padding:18px;max-width:1500px;margin:0 auto}
aside{flex:0 0 288px;position:sticky;top:18px}
main{flex:1;min-width:0}
h1{font-size:21px;margin:0 0 4px}
.sub{color:var(--ink2);margin:0 0 16px;font-size:13px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:12px;
      padding:16px;margin-bottom:16px}
fieldset{border:0;padding:0;margin:0 0 14px}
legend{font-weight:700;font-size:12px;color:var(--ink2);padding:0 0 6px;
       text-transform:none;letter-spacing:.02em}
label{display:block;margin-bottom:9px}
label .t{display:block;font-size:12px;color:var(--ink2);margin-bottom:3px}
label .hint{display:block;font-size:11px;color:var(--ink3);margin-top:2px}
input[type=number],select{width:100%;padding:7px 9px;border:1px solid var(--line);
  border-radius:8px;background:var(--bg);color:var(--ink);font-size:14px;
  font-family:inherit}
input[type=checkbox]{margin-right:6px;vertical-align:-1px}
button{width:100%;padding:11px;border:0;border-radius:9px;background:var(--accent);
  color:#fff;font-size:15px;font-weight:700;cursor:pointer;font-family:inherit}
button:hover{filter:brightness(1.07)}
.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}
.metric .k{font-size:12px;color:var(--ink2)}
.metric .v{font-size:25px;font-weight:700;letter-spacing:-.02em}
.metric .u{font-size:14px;font-weight:600;color:var(--ink2);margin-left:3px}
h2{font-size:15px;margin:0 0 10px}
table{width:100%;border-collapse:collapse;font-size:13px}
th,td{padding:6px 9px;text-align:right;border-bottom:1px solid var(--line);
      font-variant-numeric:tabular-nums}
th{color:var(--ink2);font-weight:600;font-size:12px;white-space:nowrap}
td:nth-child(2),th:nth-child(2){text-align:left}
tbody tr:last-child td{border-bottom:0}
.msg{padding:12px 14px;border-radius:9px;margin-bottom:14px;font-size:13px}
.msg.err{background:#fdecea;color:#8a1d18;border:1px solid #f5c2bd}
.msg.warn{background:#fdf2e6;color:#7a3c12;border:1px solid #f3d3b0}
@media (prefers-color-scheme: dark){
  .msg.err{background:#3a1512;color:#ffb3ab;border-color:#5e241e}
  .msg.warn{background:#38230f;color:#ffca92;border-color:#5b3a1a}
}
.note{color:var(--ink3);font-size:12px;margin-top:8px}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(380px,1fr));gap:14px}
.cell{border:1px solid var(--line);border-radius:10px;padding:10px;background:var(--bg)}
.cap{font-size:12.5px;font-weight:600;color:var(--ink2);margin-bottom:6px}
.head{display:flex;justify-content:space-between;align-items:flex-start;gap:14px}
.quit{flex:0 0 auto;padding:7px 15px;border:1px solid var(--line);border-radius:8px;
  background:var(--panel);color:var(--ink2);text-decoration:none;font-size:13px;
  font-weight:600;white-space:nowrap}
.quit:hover{border-color:var(--warn);color:var(--warn)}
.bye{max-width:520px;margin:12vh auto;text-align:center;padding:26px;
  background:var(--panel);border:1px solid var(--line);border-radius:12px}
.bye h1{font-size:19px;margin-bottom:8px}
/* --- 폰 화면 --- */
@media (max-width:900px){
  /* 결과를 먼저 보여준다. 입력칸이 20개라 그게 먼저 나오면
     결과까지 한참 스크롤해야 한다. */
  .wrap{flex-direction:column;padding:12px 12px 72px}
  aside{position:static;flex:1 1 auto;width:100%;order:2}
  main{order:1;width:100%}
  h1{font-size:19px}
  .metric .v{font-size:22px}
  .card{padding:13px}
  /* 표가 화면보다 넓으면 카드 안에서만 옆으로 넘긴다.
     페이지 전체가 가로로 밀리지 않게 한다. */
  .scroll{overflow-x:auto;-webkit-overflow-scrolling:touch}
  .scroll table{min-width:520px}
  .grid2{grid-template-columns:1fr}
  /* 입력칸으로 바로 내려가는 단추 */
  .jump{position:fixed;right:14px;bottom:14px;z-index:9;
        padding:12px 18px;border-radius:999px;background:var(--accent);
        color:#fff;text-decoration:none;font-size:14px;font-weight:700;
        box-shadow:0 3px 12px rgba(0,0,0,.28)}
}
@media (min-width:901px){ .jump{display:none} }
"""


def render_form(values: dict[str, Any]) -> str:
    out = ['<form method="get" action="/">']
    groups: list[str] = []
    for f in FIELDS:
        if f.group not in groups:
            groups.append(f.group)

    for group in groups:
        out.append(f"<fieldset><legend>{esc(group)}</legend>")
        for f in (x for x in FIELDS if x.group == group):
            v = values.get(f.key, f.default)
            hint = f'<span class="hint">{esc(f.hint)}</span>' if f.hint else ""
            if f.kind == "check":
                checked = " checked" if v else ""
                out.append(
                    f'<label><input type="checkbox" name="{f.key}" value="1"{checked}>'
                    f'{esc(f.label)}{hint}</label>'
                )
            elif f.kind == "select":
                opts = "".join(
                    f'<option value="{esc(cv)}"'
                    f'{" selected" if str(cv) == str(v) else ""}>{esc(cl)}</option>'
                    for cv, cl in f.choices
                )
                out.append(
                    f'<label><span class="t">{esc(f.label)}</span>'
                    f'<select name="{f.key}">{opts}</select>{hint}</label>'
                )
            else:
                out.append(
                    f'<label><span class="t">{esc(f.label)}</span>'
                    f'<input type="number" step="{f.step}" name="{f.key}" '
                    f'value="{esc(v)}">{hint}</label>'
                )
        out.append("</fieldset>")

    out.append("<button type=\"submit\">다시 계산</button></form>")
    return "".join(out)


def _metric(key: str, value: str, unit: str = "") -> str:
    u = f'<span class="u">{esc(unit)}</span>' if unit else ""
    return (
        f'<div class="metric"><div class="k">{esc(key)}</div>'
        f'<div class="v">{esc(value)}{u}</div></div>'
    )


def _table(headers: list[str], rows: list[list[str]]) -> str:
    head = "".join(f"<th>{esc(h)}</th>" for h in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{esc(c)}</td>" for c in r) + "</tr>" for r in rows
    )
    return (
        f'<div class="scroll"><table><thead><tr>{head}</tr></thead>'
        f"<tbody>{body}</tbody></table></div>"
    )


def render_results(res: CycleResult, values: dict[str, Any]) -> str:
    inp = res.inp
    out: list[str] = []

    out.append('<div class="card"><div class="metrics">')
    out.append(_metric("COP (입력전력 기준)", f"{res.cop_input:.3f}"))
    out.append(_metric("소비전력", f"{res.input_power:.1f}", " kW"))
    out.append(_metric("냉동톤당 전력", f"{res.kw_per_rt:.4f}", " kW/RT"))
    out.append(_metric("총 압축비", f"{res.total_pressure_ratio:.3f}"))
    out.append(_metric("증발온도", f"{inp.te:.2f}", " °C"))
    out.append(_metric("응축온도", f"{inp.tc:.2f}", " °C"))
    out.append(_metric("냉매 유량", f"{res.mass_flow_evap:.3f}", " kg/s"))
    out.append(_metric("1단 흡입 체적유량", f"{res.volume_flow_m3h:.0f}", " m³/h"))
    out.append("</div>")

    err = res.energy_balance_error
    if abs(err) >= 0.5:
        out.append(
            f'<div class="msg warn" style="margin-top:14px">'
            f"에너지 수지 오차 {err:+.2f} % — 이코노마이저 유량비를 직접 넣었거나 "
            f"배관 손실이 큽니다. '중간단 유량비 x' 를 비워두면 수지가 맞습니다.</div>"
        )
    out.append("</div>")

    # P-h 선도
    out.append('<div class="card"><h2>P-h 선도</h2>')
    out.append(ph_diagram_svg(res, width=760, height=520))
    out.append(
        '<p class="note">점 위에 마우스를 올리면 상태점 값이 보입니다. '
        "주황색이 압축 구간입니다.</p></div>"
    )

    # 상태점
    out.append('<div class="card"><h2>상태점</h2>')
    out.append(_table(
        ["No", "위치", "온도 [°C]", "압력 [kPa]", "엔탈피 [kJ/kg]", "밀도 [kg/m³]"],
        [
            [
                s.no, s.name, f"{s.t:.2f}", f"{s.p:.2f}", f"{s.h:.2f}",
                f"{s.d:.2f}" if s.d is not None else "-",
            ]
            for s in res.states
        ],
    ))
    out.append("</div>")

    # 압축기
    out.append('<div class="card"><h2>압축기</h2>')
    out.append(_table(
        ["단", "압축비", "흡입 [°C]", "토출 [°C]", "단열헤드 [kJ/kg]",
         "유량 [kg/s]", "흡입체적 [m³/h]", "축동력 [kW]"],
        [
            [
                st.name, f"{st.pressure_ratio:.3f}", f"{st.t_in:.2f}",
                f"{st.t_out:.2f}", f"{st.dh_isentropic:.3f}",
                f"{st.mass_flow:.4f}", f"{st.volume_flow_m3h:.1f}",
                f"{st.power:.2f}",
            ]
            for st in res.stage_results
        ],
    ))
    mc = res.max_condition
    if mc is not None:
        out.append(
            f'<p class="note">최대 조건 (응축 {mc.t_cond:.0f}°C): '
            f"토출온도 {mc.t_discharge:.1f}°C, 압축비 {mc.pressure_ratio:.2f}, "
            f"입력전력 {mc.input_power:.1f} kW</p>"
        )
    out.append("</div>")

    # 열교환기
    hx = [
        evaporator_side(res.qe, inp.te, inp.chilled_water_in),
        condenser_side(res.qc, inp.tc, inp.cooling_medium_in),
    ]
    out.append('<div class="card"><h2>열교환기 2차측</h2>')
    out.append(_table(
        ["열교환기", "열량 [kW]", "입구 [°C]", "출구 [°C]", "유량 [m³/h]",
         "LMTD [K]", "UA [kW/K]"],
        [
            [
                x.name, f"{x.duty:.1f}", f"{x.t_in:.2f}", f"{x.t_out:.2f}",
                f"{x.volume_flow_m3h:.1f}", f"{x.lmtd:.3f}", f"{x.ua:.2f}",
            ]
            for x in hx
        ],
    ))
    out.append("</div>")

    # 냉매 교체 검토 (같은 압축기)
    if values.get("show_retrofit"):
        out.append(_retrofit_section(res, inp, values))

    # IPLV
    if values.get("show_iplv"):
        out.append('<div class="card"><h2>IPLV (부분부하 효율)</h2>')
        try:
            r = iplv(inp, stages=res.stages, medium="air")
        except (ValueError, RuntimeError) as exc:
            out.append(f'<div class="msg err">IPLV 계산 실패: {esc(exc)}</div>')
        else:
            out.append(_table(
                ["부하 [%]", "냉각 입구 [°C]", "응축온도 [°C]", "능력 [kW]",
                 "입력전력 [kW]", "COP", "kW/RT"],
                [
                    [
                        f"{p.load * 100:.0f}", f"{p.medium_in:.1f}",
                        f"{p.t_cond:.1f}", f"{p.qe:.1f}",
                        f"{p.input_power:.2f}", f"{p.cop:.3f}",
                        f"{p.kw_per_rt:.4f}",
                    ]
                    for p in r.points
                ],
            ))
            out.append(
                f'<p class="note">{r.name}: COP {r.iplv_cop:.3f} / '
                f"{r.iplv_kw_per_rt:.4f} kW/RT — 부분부하 효율 근거: {r.basis}. "
                "압축기 전력만 넣은 값입니다(팬 제외).</p>"
            )
        out.append("</div>")

    return "".join(out)


#: 냉매 교체 검토에서 비교할 냉매들
RETROFIT_CANDIDATES = [
    "R134a", "R1234ze(E)", "R1234yf", "R513A.mix", "R513B.mix",
    "R1233zd(E)", "R245fa",
]


def _retrofit_section(res: CycleResult, inp: CycleInput, values: dict) -> str:
    """같은 압축기에 냉매만 바꿨을 때의 비교."""
    out = ['<div class="card"><h2>냉매 교체 검토 — 같은 압축기</h2>']

    # 지금 냉매를 맨 앞에 두고, 나머지를 뒤에 붙인다
    order = [inp.refrigerant] + [
        r for r in RETROFIT_CANDIDATES if r != inp.refrigerant
    ]
    try:
        machine, points = retrofit(inp, order, stages=res.stages)
    except (ValueError, RuntimeError) as exc:
        return f'<div class="card"><div class="msg err">비교 실패: {esc(exc)}</div></div>'

    out.append(
        '<p class="note" style="margin:0 0 10px">'
        f'기준 <b>{esc(machine.source_refrigerant)}</b> 로 만든 기계에 '
        "다른 냉매를 넣었을 때입니다. 운전조건(증발 "
        f"{inp.te:.1f}°C / 응축 {inp.tc:.1f}°C)은 그대로 두고, "
        "압축기에서 <b>흡입 체적유량 "
        f"{machine.suction_volume_flow_m3h:,.0f} m³/h</b> 와 "
        f"<b>단위질량당 일 {machine.total_work:.2f} kJ/kg</b> 를 고정했습니다."
        "</p>"
    )

    rows = []
    for p in points:
        if not p.ok:
            rows.append([p.refrigerant, "—", "—", "—", "—", "—", "—", "—", "—",
                         p.message])
            continue
        rows.append([
            p.refrigerant,
            f"{p.suction_density:.2f}",
            f"{p.volumetric_capacity:,.0f}",
            f"{p.capacity_rt:.1f}",
            f"{p.capacity_ratio * 100:.0f}%",
            f"{p.pressure_ratio:.2f}",
            f"{p.shaft_power:.1f}",
            f"{p.cop:.3f}",
            f"{p.cop_ratio * 100:.0f}%",
            f"{p.head_margin * 100:+.0f}%",
        ])
    out.append(_table(
        ["냉매", "흡입밀도 [kg/m³]", "체적능력 [kJ/m³]", "능력 [RT]", "능력비",
         "압축비", "축동력 [kW]", "COP", "COP비", "헤드여유"],
        rows,
    ))

    for p in points:
        if p.ok and p.message:
            out.append(f'<div class="msg warn">{esc(p.refrigerant)}: {esc(p.message)}</div>')

    out.append(
        '<p class="note"><b>체적능력</b>은 흡입 1 m³ 당 낼 수 있는 냉동능력입니다. '
        "같은 기계라면 능력이 이 값에 비례합니다. "
        "<b>헤드여유</b>가 음수면 그 응축온도를 만들지 못합니다.<br>"
        "설계점 근처에서만 맞는 근사입니다. 냉매가 바뀌면 마하수가 달라져 "
        "실제로는 효율도 조금 변합니다.</p>"
    )

    # 냉매별 P-h 선도
    out.append('<h2 style="margin-top:20px">냉매별 P-h 선도</h2>')
    out.append('<div class="grid2">')
    for p in points:
        if not p.ok or p.result is None:
            continue
        out.append('<div class="cell">')
        out.append(
            f'<div class="cap">{esc(p.refrigerant)} &nbsp;·&nbsp; '
            f"{p.capacity_rt:.1f} RT ({p.capacity_ratio * 100:.0f}%) "
            f"&nbsp;·&nbsp; 압축비 {p.pressure_ratio:.2f} "
            f"&nbsp;·&nbsp; {p.shaft_power:.1f} kW</div>"
        )
        out.append(ph_diagram_svg(
            p.result,
            options=ChartOptions(
                width=560, height=400, isochores=False, legend=False,
            ),
        ))
        out.append("</div>")
    out.append("</div></div>")
    return "".join(out)


def render_page(query: dict[str, list[str]], hosted: bool = False) -> str:
    values = parse_query(query)
    try:
        inp, stages = build_input(values)
        res = solve(inp, stages=stages)
        body = render_results(res, values)
    except (ValueError, RuntimeError) as exc:
        body = (
            f'<div class="msg err"><b>계산할 수 없는 조건입니다.</b><br>{esc(exc)}</div>'
        )

    # 인터넷에 올린 경우에는 '종료' 를 빼둔다.
    # 누구든 눌러 서버를 내릴 수 있으면 안 된다.
    quit_button = (
        "" if hosted
        else '<a class="quit" href="/quit" title="프로그램을 완전히 끝냅니다">종료</a>'
    )
    # 폰에서는 입력칸이 결과 아래로 내려가므로 '왼쪽' 이라고 하면 안 맞는다
    hint = "값을 고치고 '다시 계산'을 누르세요. (폰에서는 아래쪽에 입력칸이 있습니다)"

    return f"""<!doctype html>
<html lang="ko"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>터보 냉동기 사이클 해석</title>
<style>{STYLE}</style>
</head><body>
<div class="wrap">
  <aside id="inputs"><div class="card">{render_form(values)}</div></aside>
  <main>
    <div class="head">
      <div>
        <h1>터보 냉동기 사이클 해석</h1>
        <p class="sub">{hint}</p>
      </div>
      {quit_button}
    </div>
    {body}
  </main>
</div>
<a class="jump" href="#inputs">입력값 고치기 ↓</a>
</body></html>"""


# ---------------------------------------------------------------------------
# 서버
# ---------------------------------------------------------------------------

BYE_PAGE = f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>종료했습니다</title><style>{STYLE}</style></head>
<body><div class="bye">
  <h1>프로그램을 종료했습니다</h1>
  <p class="sub">이 탭은 닫으셔도 됩니다.<br>
     다시 쓰시려면 실행 파일을 두 번 누르세요.</p>
</div></body></html>"""


class _Handler(BaseHTTPRequestHandler):
    server_version = "turbochiller"

    def do_GET(self) -> None:  # noqa: N802  (내장 클래스가 정한 이름)
        parsed = urllib.parse.urlparse(self.path)

        if parsed.path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return

        # 이미 떠 있는 우리 프로그램인지 확인하는 용도
        if parsed.path == "/ping":
            self._send(PING_TOKEN.encode(), "text/plain; charset=utf-8")
            return

        if parsed.path == "/quit":
            self._send(BYE_PAGE.encode("utf-8"))
            # 응답을 보낸 뒤에 서버를 내린다
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return

        query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
        try:
            page = render_page(query)
        except Exception as exc:  # 어떤 오류든 화면에 보여준다
            page = (
                "<!doctype html><meta charset='utf-8'>"
                "<body style='font-family:sans-serif;padding:24px'>"
                f"<h2>오류가 났습니다</h2><pre>{html_mod.escape(repr(exc))}</pre>"
                "</body>"
            )
        self._send(page.encode("utf-8"))

    def _send(self, data: bytes, content_type: str = "text/html; charset=utf-8") -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass   # 브라우저가 먼저 닫은 경우

    def log_message(self, *args) -> None:
        """요청 로그는 찍지 않는다 (창을 깨끗하게)."""


# ---------------------------------------------------------------------------
# 포트 찾기 / 이미 떠 있는지 확인
# ---------------------------------------------------------------------------

def _port_free(port: int) -> bool:
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def free_port(preferred: int = 8765) -> int:
    """쓸 수 있는 포트를 고른다."""
    for port in range(preferred, preferred + 20):
        if _port_free(port):
            return port
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def find_running(timeout: float = 0.3) -> Optional[int]:
    """이미 떠 있는 이 프로그램을 찾는다. 있으면 그 포트를 돌려준다.

    실행 파일을 여러 번 눌러도 프로그램이 쌓이지 않게 하려는 것이다.
    """
    for port in PORT_RANGE:
        if _port_free(port):
            continue          # 아무도 안 쓰는 포트
        try:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/ping", timeout=timeout
            ) as resp:
                if resp.read().decode().strip() == PING_TOKEN:
                    return port
        except (urllib.error.URLError, OSError, ValueError):
            continue          # 다른 프로그램이 쓰는 포트
    return None


def _wait_until_up(port: int, timeout: float = 25.0) -> bool:
    """서버가 응답할 때까지 기다린다."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/ping", timeout=0.5
            ) as resp:
                if resp.read().decode().strip() == PING_TOKEN:
                    return True
        except (urllib.error.URLError, OSError, ValueError):
            time.sleep(0.25)
    return False


# ---------------------------------------------------------------------------
# 서버 실행
# ---------------------------------------------------------------------------

def serve(
    port: Optional[int] = None,
    open_browser: bool = True,
    host: str = "127.0.0.1",
    quiet: bool = False,
) -> None:
    """이 프로세스에서 웹 화면을 돌린다. Ctrl+C 로 끝낸다."""
    port = port or free_port()
    url = f"http://127.0.0.1:{port}/"
    server = ThreadingHTTPServer((host, port), _Handler)

    if not quiet:
        print("=" * 46)
        print("  터보 냉동기 사이클 해석")
        print("=" * 46)
        print()
        print(f"  브라우저에서 열렸습니다: {url}")
        print()
        print("  끝내려면 이 창에서 Ctrl+C 를 누르거나,")
        print("  브라우저 오른쪽 위의 '종료' 를 누르세요.")
        print()

    if open_browser:
        threading.Timer(0.7, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        if not quiet:
            print("\n종료합니다.")
    finally:
        server.server_close()


def _spawn_detached(port: int) -> bool:
    """창 없이 백그라운드로 서버를 띄운다. 성공하면 True.

    윈도우에서는 pythonw.exe 를 써서 검은 창이 아예 뜨지 않게 한다.
    """
    base = _relaunch_command()
    if base is None:
        return False
    args = base + ["--serve", "--port", str(port), "--no-browser"]
    log_path = os.path.join(_app_dir(), "실행오류.log")

    kwargs: dict = {}
    if os.name == "nt":
        # CREATE_NO_WINDOW(0x08000000) + DETACHED_PROCESS(0x00000008)
        kwargs["creationflags"] = 0x08000000 | 0x00000008
    else:
        kwargs["start_new_session"] = True

    try:
        log = open(log_path, "w", encoding="utf-8")
        subprocess.Popen(args, stdout=log, stderr=log, stdin=subprocess.DEVNULL,
                         **kwargs)
    except Exception:
        return False
    return _wait_until_up(port)


def _app_dir() -> str:
    """오류 기록을 남길 폴더."""
    script = os.path.abspath(sys.argv[0]) if sys.argv and sys.argv[0] else ""
    if script and os.path.isfile(script):
        return os.path.dirname(script) or "."
    return os.getcwd()


def _relaunch_command() -> Optional[list[str]]:
    """자기 자신을 다시 띄우는 명령을 만든다.

    한 파일로 합친 배포판이면 그 파일을 직접 실행하고,
    패키지로 설치돼 있으면 `-m turbochiller.webui` 로 실행한다.
    """
    python = _background_python()
    package = globals().get("__package__") or ""
    if package:
        return [python, "-m", "turbochiller.webui"]

    script = os.path.abspath(sys.argv[0]) if sys.argv and sys.argv[0] else ""
    if script and os.path.isfile(script):
        return [python, script]
    return None


def _background_python() -> str:
    """창 없이 돌릴 파이썬 실행 파일 경로."""
    exe = sys.executable
    if os.name == "nt":
        candidate = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.isfile(candidate):
            return candidate
    return exe


def run(port: Optional[int] = None, background: bool = True) -> None:
    """실행 파일에서 부르는 진입점.

    background=True 면 창을 남기지 않고 백그라운드로 띄운 뒤 바로 빠져나온다.
    (검은 창을 계속 켜두지 않아도 되게 하려는 것이다)
    """
    existing = find_running()
    if existing is not None:
        url = f"http://127.0.0.1:{existing}/"
        print(f"이미 실행 중입니다. 브라우저를 엽니다: {url}")
        webbrowser.open(url)
        return

    port = port or free_port()

    if background and _spawn_detached(port):
        url = f"http://127.0.0.1:{port}/"
        webbrowser.open(url)
        print("=" * 52)
        print("  터보 냉동기 사이클 해석 — 실행했습니다")
        print("=" * 52)
        print()
        print(f"  주소 : {url}")
        print()
        print("  이 창은 닫으셔도 됩니다. 프로그램은 계속 돌아갑니다.")
        print("  끝내실 때는 브라우저 오른쪽 위의 '종료' 를 누르세요.")
        print()
        return

    # 백그라운드 실행이 안 되면 이 창에서 그대로 돌린다
    if background:
        print("(백그라운드 실행에 실패해 이 창에서 직접 실행합니다)")
        print()
    serve(port=port, open_browser=True)


def _cli(argv: Optional[list[str]] = None) -> None:
    """명령줄에서 부를 때."""
    import argparse as _argparse

    parser = _argparse.ArgumentParser(description="터보 냉동기 사이클 해석 — 웹 화면")
    parser.add_argument(
        "--serve", action="store_true",
        help="이 창에서 서버를 직접 돌린다 (백그라운드로 띄운 쪽이 쓰는 옵션)",
    )
    parser.add_argument("--port", type=int, help="포트 (기본: 8765부터 빈 곳)")
    parser.add_argument("--no-browser", action="store_true", help="브라우저를 열지 않는다")
    parser.add_argument(
        "--console", action="store_true",
        help="백그라운드로 보내지 않고 이 창에서 실행한다",
    )
    args = parser.parse_args(argv)

    if args.serve:
        serve(port=args.port, open_browser=not args.no_browser, quiet=True)
    else:
        run(port=args.port, background=not args.console)


# ==========================================================================
# 실행 진입점
# ==========================================================================

def _main() -> None:
    parser = argparse.ArgumentParser(
        description="터보 냉동기 사이클 해석 (파일 하나 배포판)"
    )
    parser.add_argument(
        "--text", action="store_true",
        help="화면 대신 계산 결과를 글자로만 찍는다",
    )
    parser.add_argument("--port", type=int, help="웹 화면 포트 (기본: 8765부터 빈 곳)")
    parser.add_argument("--no-browser", action="store_true", help="브라우저를 열지 않는다")
    parser.add_argument("--refrigerant", default="R1234ze(E)", help="냉매")
    parser.add_argument("--capacity", type=float, default=150.0, help="냉동능력 [RT]")
    parser.add_argument("--stages", type=int, choices=(1, 2), default=2, help="압축 단수")
    parser.add_argument("--t-evap", type=float, help="증발온도 [°C]")
    parser.add_argument("--t-cond", type=float, help="응축온도 [°C]")
    args = parser.parse_args()

    if args.text:
        inp = CycleInput(
            refrigerant=args.refrigerant,
            capacity_rt=args.capacity,
            t_evap=args.t_evap,
            t_cond=args.t_cond,
        )
        print(format_report(solve(inp, stages=args.stages)))
        return

    serve(port=args.port, open_browser=not args.no_browser)


if __name__ == "__main__":
    _main()

