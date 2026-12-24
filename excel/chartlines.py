"""P-h 선도에 그릴 보조선을 미리 계산한다.

등온선·건도선·등엔트로피선·등비체적선·포화 돔은 **냉매만 정해지면
결정된다**. 운전조건과는 상관이 없다. 그래서 엑셀 수식으로 매번 풀 이유가
없고, 여기서 CoolProp 으로 미리 계산해 시트에 심어 둔다. 엑셀은 고른
냉매의 블록을 INDEX 로 집어 오기만 하면 된다.

두 가지를 지킨다.

**값은 절대값으로 고른다.** 등엔트로피선을 '포화증기선 위 어느 점' 으로
잡으면 선들이 한데 뭉친다(포화증기 엔트로피는 온도가 변해도 거의 같다).
실제 선도가 그러듯 s = 1.6, 1.7, … 처럼 값을 못 박는다. 그래야 선이
화면 전체에 고르게 퍼지고, 이름표 글자도 냉매와 무관하게 맞는다
(엑셀 차트의 계열 이름은 냉매에 따라 바꿀 수 없다).

**선은 화면 끝까지 그린다.** 포화선 근처에서 끊으면 선도가 아니라
그림이 된다.

모든 곡선의 점 개수를 똑같이(N_POINTS) 맞춘다. 엑셀 차트는 참조 범위를
고정해 두어야 하므로, 냉매를 바꿔도 길이가 변하면 안 되기 때문이다.
점이 모자라면 마지막 점을 되풀이해 채운다 (길이 0 인 선분이라 안 보인다).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import CoolProp
from CoolProp import AbstractState

T0 = 273.15

#: 곡선 하나당 점 개수
N_POINTS = 60

#: 선도가 그려지는 창
H_MIN, H_MAX = 100.0, 600.0        # [kJ/kg]
# 로그축의 눈금은 최솟값에서 열 배씩 올라간다. 50~5000 으로 잡아야
# 50 / 500 / 5000 셋이 다 찍힌다. 10~5000 으로 두면 10 / 100 / 1000 만
# 찍히고 위쪽 1000~5000 (그림의 1/3) 에 눈금 숫자가 하나도 없다.
# 50 kPa 은 이 냉매들로 약 -35°C 다. 터보 냉동기 운전 범위 한참 아래다.
P_MIN, P_MAX = 50.0, 5000.0        # [kPa]

#: 등온선 [°C]. 5°C 간격으로 촘촘히 깐다. -40°C 는 포화압력이 50 kPa
#: 아래라 과열 쪽이 창 밖으로 나간다. -30°C 부터 잡는다.
ISOTHERMS = [-30.0 + 5.0 * i for i in range(23)]        # -30 ~ 80

#: 숫자를 적을 등온선. 23 개에 다 적으면 읽을 수가 없다 — 10°C 마다만.
ISOTHERM_LABELS = [t for t in ISOTHERMS if round(t) % 10 == 0]

#: 과냉액 구간에도 온도를 적을 등온선. 전부 적으면 왼쪽이 숫자로 메워진다.
LIQUID_LABELS = [-30.0, -10.0, 10.0, 30.0, 50.0, 70.0]

#: 압력축에 손으로 달 눈금 [kPa].
#: 엑셀 로그축은 열 배 간격(50/500/5000)만 찍는다. 그 사이를 읽을 수
#: 있어야 선도 구실을 하므로, 선 이름표와 같은 방식으로 직접 단다.
PRESSURE_TICKS = [70.0, 100.0, 150.0, 200.0, 300.0,
                  700.0, 1000.0, 1500.0, 2000.0, 3000.0]

#: 건도선
QUALITIES = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]

#: 등엔트로피선 [kJ/kg·K]. 2.3 은 창 오른쪽 밖이라 뺐다.
ENTROPIES = [1.6, 1.7, 1.8, 1.9, 2.0, 2.1, 2.2]

#: 등비체적선 [m³/kg]. 1.0 은 너무 묽어 50 kPa 위로 안 올라온다.
VOLUMES = [0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5]

#: 글자가 차지하는 세로 높이 (창 크기를 1 로 본 상대 크기).
LABEL_H = 0.036

#: 글자 한 자의 가로 폭. 한글·°C 는 영문 숫자보다 넓다.
#: 7.5 pt 글자를 25 cm 선도에 찍은 실제 폭(약 0.006)보다 넉넉히 잡는다.
CHAR_W_ASCII = 0.0090
CHAR_W_WIDE = 0.0180


def label_width(text: str) -> float:
    """글자가 가로로 차지하는 폭. '0.4' 와 '-40' 은 다르다."""
    wide = sum(1 for ch in text if ord(ch) > 0x2000)
    return max(0.022, (len(text) - wide) * CHAR_W_ASCII + wide * CHAR_W_WIDE)


@dataclass
class Curve:
    """선 하나."""

    kind: str                       # 돔 / 등온 / 건도 / 등엔트로피 / 등비체적
    label: str                      # 이름표 글자
    h: list[float] = field(default_factory=list)      # [kJ/kg]
    p: list[float] = field(default_factory=list)      # [kPa]
    #: 선 위에 이름표를 붙일 점의 번호. None 이면 이름표 없음.
    label_idx: int | None = None
    #: 이름표를 놓아도 되는 점 번호들
    candidates: tuple[int, ...] = ()
    #: 두 번째 이름표(등온선의 과냉액 쪽)를 놓아도 되는 점 번호들
    candidates2: tuple[int, ...] = ()

    @property
    def label_point(self) -> tuple[str, float, float] | None:
        if self.label_idx is None:
            return None
        i = min(self.label_idx, len(self.h) - 1)
        return (self.label, self.h[i], self.p[i])


@dataclass
class ChartLines:
    """한 냉매의 선도 보조선 묶음."""

    refrigerant: str
    curves: list[Curve]
    #: 선 위에 찍을 이름표들. (글자, h, P) — label_plan() 순서다.
    #: 범례로 빼면 어느 선이 몇 도인지 알 수가 없다. 실제 P-h 선도가
    #: 그렇듯 선 옆에 숫자를 직접 붙인다.
    labels: list[tuple[str, float, float]] = field(default_factory=list)


def _inside(h: float, pp: float) -> bool:
    return H_MIN <= h <= H_MAX and P_MIN <= pp <= P_MAX


def _pad(h: list[float], p: list[float]) -> tuple[list[float], list[float]]:
    """점 개수를 N_POINTS 로 맞춘다."""
    if not h:
        return [float("nan")] * N_POINTS, [float("nan")] * N_POINTS
    h, p = list(h), list(p)
    while len(h) < N_POINTS:
        h.append(h[-1])
        p.append(p[-1])
    return h[:N_POINTS], p[:N_POINTS]


def _log_steps(a: float, b: float, n: int) -> list[float]:
    """a 에서 b 까지 로그 간격으로 n 개."""
    return [a * (b / a) ** (i / (n - 1)) for i in range(n)]


def _top_temp(state, t_crit: float) -> float:
    """돔을 어디까지 그릴지. 풀이가 되는 가장 높은 온도를 이분법으로 찾는다.

    혼합냉매(R513A)는 임계점 바로 밑에서 밀도 풀이가 깨진다.
    """
    lo, hi = t_crit - 25.0, t_crit
    for _ in range(30):
        mid = (lo + hi) / 2
        try:
            state.update(CoolProp.QT_INPUTS, 0.0, mid + T0)
            state.update(CoolProp.QT_INPUTS, 1.0, mid + T0)
            lo = mid
        except Exception:
            hi = mid
    return lo


def _p_sat(state, t: float) -> float | None:
    try:
        state.update(CoolProp.QT_INPUTS, 1.0, t + T0)
        return state.p() / 1000.0
    except Exception:
        return None


def _temp_at_floor(state, t_min: float, t_top: float) -> float:
    """포화압력이 창 바닥(P_MIN)이 되는 온도. 돔이 바닥에 딱 닿게 한다."""
    lo, hi = t_min, t_top
    for _ in range(40):
        mid = (lo + hi) / 2
        pp = _p_sat(state, mid)
        if pp is not None and pp < P_MIN:
            lo = mid
        else:
            hi = mid
    return hi


def _dome_temps(t_min: float, t_top: float, n: int) -> list[float]:
    """임계점으로 갈수록 촘촘하게. 고르게 나누면 돔 꼭대기가 각진다."""
    return [t_min + (t_top - t_min) * (1 - (1 - i / (n - 1)) ** 2.5)
            for i in range(n)]


def _dome(state, t_min: float, t_top: float) -> Curve:
    """포화 돔. 포화액선을 올라갔다가 임계점을 돌아 포화증기선을 내려온다."""
    half = N_POINTS // 2
    temps = _dome_temps(t_min, t_top, half)

    liq_h, liq_p, vap_h, vap_p = [], [], [], []
    for t in temps:
        try:
            state.update(CoolProp.QT_INPUTS, 0.0, t + T0)
            hf, pf = state.hmass() / 1000.0, state.p() / 1000.0
            state.update(CoolProp.QT_INPUTS, 1.0, t + T0)
            hg, pg = state.hmass() / 1000.0, state.p() / 1000.0
        except Exception:
            continue                    # 혼합냉매가 군데군데 안 풀린다
        if _inside(hf, pf):
            liq_h.append(hf)
            liq_p.append(pf)
        if _inside(hg, pg):
            vap_h.append(hg)
            vap_p.append(pg)
    h, p = _pad(liq_h + vap_h[::-1], liq_p + vap_p[::-1])
    return Curve("돔", "포화선", h, p)


def _isotherm(state, t: float) -> Curve:
    """등온선. 과냉액(거의 수직) → 2상(수평) → 과열증기(완만히 하강).

    화면 위끝에서 아래끝까지 그린다.
    """
    name = f"{t:g}"
    p_sat = _p_sat(state, t)
    if p_sat is None:
        return Curve("등온", name, *_pad([], []))
    try:
        state.update(CoolProp.QT_INPUTS, 0.0, t + T0)
        hf, p_bub = state.hmass() / 1000.0, state.p() / 1000.0
        state.update(CoolProp.QT_INPUTS, 1.0, t + T0)
        hg = state.hmass() / 1000.0
    except Exception:
        return Curve("등온", name, *_pad([], []))

    n_liq, n_vap = 14, N_POINTS - 16
    h: list[float] = []
    p: list[float] = []

    # 과냉액 : 화면 위끝에서 포화압력 바로 앞까지. 포화압력 그 자체를
    # 넣으면 액인지 증기인지 애매해, R513A 에서 증기 값이 나와 선이 돔을
    # 비스듬히 가로질렀다. 마지막 점은 아래에서 포화액 값으로 잇는다.
    for pp in _log_steps(P_MAX * 0.97, p_bub, n_liq)[:-1]:
        try:
            state.update(CoolProp.PT_INPUTS, pp * 1000.0, t + T0)
        except Exception:
            continue
        hh = state.hmass() / 1000.0
        if _inside(hh, pp):
            h.append(hh)
            p.append(pp)

    # 2상 : 포화압력에서 수평
    h += [hf, hg]
    p += [p_bub, p_sat]
    vapor0 = len(h) - 1

    # 과열증기 : 포화압력에서 화면 아래끝까지
    for pp in _log_steps(p_sat, P_MIN * 1.03, n_vap + 1)[1:]:
        try:
            state.update(CoolProp.PT_INPUTS, pp * 1000.0, t + T0)
        except Exception:
            continue
        hh = state.hmass() / 1000.0
        if _inside(hh, pp):
            h.append(hh)
            p.append(pp)

    n_liq_real = vapor0 - 1          # 2상 두 점 앞까지가 과냉액 구간
    h, p = _pad(h, p)
    return Curve("등온", name, h, p,
                 # 포화증기점 하나로 못 박는다. 그 왼쪽(돔 안쪽)에 적는다.
                 candidates=(vapor0,),
                 candidates2=tuple(range(max(0, n_liq_real))))


def _quality(state, x: float, t_min: float, t_top: float) -> Curve:
    """건도선. 돔 안에서 포화온도를 따라 올라간다."""
    h: list[float] = []
    p: list[float] = []
    for t in _dome_temps(t_min, t_top, N_POINTS):
        try:
            state.update(CoolProp.QT_INPUTS, x, t + T0)
        except Exception:
            continue
        hh, pp = state.hmass() / 1000.0, state.p() / 1000.0
        if _inside(hh, pp):
            h.append(hh)
            p.append(pp)
    n_real = len(h)
    h, p = _pad(h, p)
    # 돔 아래쪽에 적는다. 위로 갈수록 선이 모여 숫자가 겹친다.
    return Curve("건도", f"{x:g}", h, p,
                 candidates=tuple(range(0, max(1, n_real // 3))))


def _h_at_entropy(state, pp: float, s_val: float) -> float:
    """압력과 엔트로피로 엔탈피를 구한다.

    혼합냉매는 과열도가 크면 PSmass 풀이가 실패한다. 그때는 온도를
    이분법으로 찾는다 (같은 압력에서 온도가 오르면 엔트로피도 오른다).
    """
    try:
        state.update(CoolProp.PSmass_INPUTS, pp * 1000.0, s_val * 1000.0)
        return state.hmass() / 1000.0
    except Exception:
        pass
    try:
        state.update(CoolProp.PQ_INPUTS, pp * 1000.0, 1.0)
    except Exception:
        lo = 20.0 + T0                  # 초임계. 돔이 없어 온도만 찾으면 된다
    else:
        if s_val * 1000.0 <= state.smass():
            raise ValueError("2상 영역")
        lo = state.T() + 0.01
    hi = 300.0 + T0
    for _ in range(40):
        mid = (lo + hi) / 2
        state.update(CoolProp.PT_INPUTS, pp * 1000.0, mid)
        if state.smass() < s_val * 1000.0:
            lo = mid
        else:
            hi = mid
    return state.hmass() / 1000.0


def _isentrope(state, s_val: float) -> Curve:
    """등엔트로피선. 압축기가 지나는 길이다.

    실제 압축선이 이 선과 얼마나 벌어지는지가 곧 단열효율이므로,
    선도에서 제일 쓸모 있는 보조선이다.
    """
    h: list[float] = []
    p: list[float] = []
    for pp in _log_steps(P_MIN * 1.03, P_MAX * 0.97, N_POINTS):
        try:
            hh = _h_at_entropy(state, pp, s_val)
        except Exception:
            continue
        if _inside(hh, pp):
            h.append(hh)
            p.append(pp)
    n_real = len(h)
    h, p = _pad(h, p)
    # 위쪽 끝부터 자리를 찾는다. 아래로 내려가면 등온선 다발과 압축선에
    # 묻혀 숫자가 안 보인다.
    return Curve("등엔트로피", f"{s_val:g}", h, p,
                 candidates=tuple(reversed(range(n_real))))


def _isochore(state, v_val: float, t_crit: float) -> Curve:
    """등비체적선. 흡입 비체적이 곧 압축기 크기라서 같이 본다.

    돔 안쪽은 건도로 직접 구한다: x = (v - vf) / (vg - vf). 밀도와 온도
    (DmassT)를 그대로 넘기면 CoolProp 8 은 혼합냉매를 2상으로 보지 않고
    한 상으로 풀어, R513A 에서 엔탈피가 100 kJ/kg 넘게 틀어진다.

    돔 바깥은 밀도와 온도로 푼다. 밀도와 압력(DmassP)은 혼합냉매에서
    'DP_flash not ready for mixtures' 로 깨진다.
    """
    points: list[tuple[float, float, bool]] = []      # (h, P, 돔 바깥인가)
    n = N_POINTS * 3
    for i in range(n):
        t = -60.0 + 320.0 * i / (n - 1)
        outside = True
        try:
            if t < t_crit:
                state.update(CoolProp.QT_INPUTS, 0.0, t + T0)
                hf, pf, vf = state.hmass(), state.p(), 1.0 / state.rhomass()
                state.update(CoolProp.QT_INPUTS, 1.0, t + T0)
                hg, pg, vg = state.hmass(), state.p(), 1.0 / state.rhomass()
                outside = not vf < v_val < vg
            if outside:
                state.update(CoolProp.DmassT_INPUTS, 1.0 / v_val, t + T0)
                hh, pp = state.hmass(), state.p()
            else:
                x = (v_val - vf) / (vg - vf)
                hh, pp = hf + x * (hg - hf), pf + x * (pg - pf)
        except Exception:
            continue                    # 임계점 근처의 혼합냉매. 건너뛴다
        if _inside(hh / 1000.0, pp / 1000.0):
            points.append((hh / 1000.0, pp / 1000.0, outside))
    # 점이 많으면 고르게 솎아 N_POINTS 로 맞춘다.
    if len(points) > N_POINTS:
        step = (len(points) - 1) / (N_POINTS - 1)
        points = [points[round(i * step)] for i in range(N_POINTS)]
    # 돔 안에 적으면 건도 숫자와 엉킨다. 실제 선도처럼 오른쪽 끝에 적고,
    # 자리가 없으면 선을 따라 왼쪽으로 물러난다. 돔 안으로는 안 들어간다.
    cand = tuple(i for i in reversed(range(len(points))) if points[i][2])
    h, p = _pad([q[0] for q in points], [q[1] for q in points])
    return Curve("등비체적", f"{v_val:g}", h, p, candidates=cand)


def _norm(h: float, pp: float) -> tuple[float, float]:
    """선도 창 안에서의 상대 위치 (0~1). 글자가 겹치는지 재는 자다."""
    x = (h - H_MIN) / (H_MAX - H_MIN)
    y = (math.log10(pp) - math.log10(P_MIN)) / (
        math.log10(P_MAX) - math.log10(P_MIN))
    return x, y


def label_center(h: float, pp: float, text: str,
                 pos: str) -> tuple[float, float]:
    """글자 한가운데의 위치 (0~1). 점의 어느 쪽에 적느냐에 따라 다르다."""
    x, y = _norm(h, pp)
    half = label_width(text) / 2 + 0.005
    if pos == "t":
        return x, y + LABEL_H * 0.6
    return (x - half, y) if pos == "l" else (x + half, y)


def _clearance(x: float, y: float, w: float,
               taken: list[tuple[float, float, float]]) -> float:
    """이미 놓인 이름표에서 얼마나 떨어졌나. 1 이상이면 안 겹친다."""
    if not taken:
        return 9.9
    return min(max(abs(x - tx) / ((w + tw) / 2), abs(y - ty) / LABEL_H)
               for tx, ty, tw in taken)


@dataclass
class LabelSpec:
    """이름표 하나를 어디에 붙일지.

    `curve` 가 있으면 그 선 위의 후보 가운데서 고른다. 없으면 `at` 에
    못 박는다 (압력 눈금은 축에 딱 붙어야 하므로 자리를 고르면 안 된다).
    """

    text: str
    kind: str
    curve: int | None = None
    which: int = 1                  # 1 = 기본, 2 = 등온선의 과냉액 쪽
    at: tuple[float, float] | None = None       # (h, P)
    #: 점의 어느 쪽에 적을지. r 오른쪽 / l 왼쪽 / t 위.
    pos: str = "r"


def label_plan() -> list[LabelSpec]:
    """이름표를 붙일 순서.

    엑셀 차트의 계열 이름은 고정이라, 이 순서가 냉매와 무관하게 늘 같아야
    한다. 선도 데이터를 만드는 쪽과 엑셀을 쓰는 쪽이 같은 함수를 보게
    해서 어긋날 여지를 없앴다.

    곡선 번호는 build() 가 만드는 순서 그대로다 (0 번은 포화 돔).
    """
    i0 = 1
    i_q = i0 + len(ISOTHERMS)
    i_s = i_q + len(QUALITIES)
    i_v = i_s + len(ENTROPIES)

    plan: list[LabelSpec] = []
    # 압력 눈금을 먼저 박는다. 자리를 양보할 수 없는 쪽이 우선이다.
    for pp in PRESSURE_TICKS:
        plan.append(LabelSpec(f"{pp:g}", "압력눈금", at=(H_MIN, pp),
                              pos="l"))
    for t in ISOTHERM_LABELS:
        # 포화증기선 안쪽에 적는다. 바깥쪽은 압축선이 지나가는 자리라
        # 숫자가 사이클에 가려진다.
        plan.append(LabelSpec(f"{t:g}", "등온", curve=i0 + ISOTHERMS.index(t),
                              pos="l"))
    for k, x in enumerate(QUALITIES):
        plan.append(LabelSpec(f"{x:g}", "건도", curve=i_q + k))
    for k, v in enumerate(ENTROPIES):
        plan.append(LabelSpec(f"{v:g}", "등엔트로피", curve=i_s + k))
    for k, v in enumerate(VOLUMES):
        # 거의 누운 선이라 오른쪽에 적으면 선이 글자를 가로지른다. 위에
        # 적는다. 0.002 만 돔 꼭대기 위로 가파르게 서 있어, 비어 있는
        # 왼쪽에 적는다 (오른쪽은 등엔트로피선 1.6 자리다).
        plan.append(LabelSpec(f"{v:g}", "등비체적", curve=i_v + k,
                              pos="l" if v < 0.005 else "t"))
    # 과냉액 쪽 온도는 맨 나중에 — 자리가 남을 때만 들어가라는 뜻이다.
    for t in LIQUID_LABELS:
        plan.append(LabelSpec(f"{t:g}", "등온",
                              curve=i0 + ISOTHERMS.index(t), which=2))
    return plan


def _place_labels(curves: list[Curve]) -> list[tuple[str, float, float]]:
    """이름표를 서로 겹치지 않는 자리에 놓는다.

    자리를 미리 못 박아 두면 냉매에 따라 숫자가 서로 포개진다. 선마다
    '여기면 된다' 하는 후보 구간을 받아 두고, 이미 놓은 이름표와 겹치지
    않는 자리를 고른다.

    개수는 냉매와 상관없이 늘 같아야 한다(차트 계열이 고정이라서).
    그래서 끝내 자리가 없으면 창 밖 좌표를 줘서 안 보이게 한다 — 빈 칸으로
    두면 INDEX 가 0 을 돌려줘 (0, 0) 에 숫자가 찍힌다.
    """
    taken: list[tuple[float, float, float]] = []
    out: list[tuple[str, float, float]] = []
    for spec in label_plan():
        w = label_width(spec.text)
        if spec.at is not None:              # 자리를 못 박은 것 (압력 눈금)
            h, pp = spec.at
            taken.append((*label_center(h, pp, spec.text, spec.pos), w))
            out.append((spec.text, h, pp))
            continue

        c = curves[spec.curve]
        cand = c.candidates if spec.which == 1 else c.candidates2
        best, best_score = None, -1.0
        for i in cand:
            if i >= len(c.h) or math.isnan(c.h[i]):
                continue
            x, y = label_center(c.h[i], c.p[i], spec.text, spec.pos)
            if not (w / 2 < x < 1 - w / 2 and 0.03 < y < 0.98):
                continue                # 글자가 창 밖으로 나간다
            score = min(_clearance(x, y, w, taken), 1.1)
            if score > best_score + 1e-9:
                best, best_score = i, score
        if best is None:
            out.append((spec.text, H_MIN - 1000.0, P_MIN))
            continue
        x, y = label_center(c.h[best], c.p[best], spec.text, spec.pos)
        taken.append((x, y, w))
        out.append((spec.text, c.h[best], c.p[best]))
    return out


def build(refrigerant: str, t_min: float = -60.0) -> ChartLines:
    """한 냉매의 보조선을 모두 만든다."""
    from turbochiller.props import t_crit as _t_crit

    state = AbstractState("HEOS", refrigerant)
    t_crit = _t_crit(refrigerant)
    t_top = _top_temp(state, t_crit)
    t_min = _temp_at_floor(state, t_min, t_top)

    curves = [_dome(state, t_min, t_top)]
    curves += [_isotherm(state, t) for t in ISOTHERMS]
    curves += [_quality(state, x, t_min, t_top) for x in QUALITIES]
    curves += [_isentrope(state, s) for s in ENTROPIES]
    curves += [_isochore(state, v, t_crit) for v in VOLUMES]
    return ChartLines(refrigerant, curves, _place_labels(curves))


def build_many(refrigerants: list[str],
               t_min: float = -60.0) -> list[ChartLines]:
    """여러 냉매의 보조선을 만든다. 곡선 구성이 같은지 확인한다."""
    out = [build(r, t_min) for r in refrigerants]
    labels = [[c.label for c in cl.curves] for cl in out]
    assert all(lb == labels[0] for lb in labels), "냉매마다 곡선 구성이 다르다"
    return out
