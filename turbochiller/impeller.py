"""원심 임펠러 1차원 기본설계 (평균선 해석).

사이클이 정해 준 '단마다 얼마나 일을 해야 하는가' 를 받아서, 그 일을 하는
임펠러의 회전수·외경·출구 폭·흡입구 치수와 속도삼각형을 구한다.

약속
  - 1단과 2단은 한 축에 붙어 있다. **회전수는 하나뿐이다.**
  - 회전수·외경·폭·흡입구를 지정하면 그 값으로 계산하고, 비워 두면
    추천값을 쓴다. 지정한 치수로 헤드가 모자라면 모자란다고 알려 준다.
  - 각도는 모두 '반경 방향(출구) / 축 방향(입구)' 에서 잰 값이다.
    뒤로 눕힌 깃(후곡)이 +.
  - 단효율은 입력이다. 손실 모델로 효율을 예측하지 않는다.

다루지 않는 것 : 깃 3차원 형상, 서징·초킹선, 디퓨저, 응력·진동.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from . import props


@dataclass
class StageDuty:
    """사이클이 그 단에 요구하는 일."""

    refrigerant: str
    mass_flow: float            # [kg/s]
    t_in: float                 # 흡입 전온도 [°C]
    p_in: float                 # 흡입 전압력 [kPa]
    p_out: float                # 토출 압력 [kPa]
    eta: float                  # 단 단열효율


@dataclass
class StageGeometry:
    """치수. None 이면 추천값을 쓴다. 길이는 mm, 각도는 도."""

    d2: float | None = None             # 임펠러 외경
    b2: float | None = None             # 출구 폭
    d1s: float | None = None            # 흡입구(깃 끝) 지름
    dh: float | None = None             # 허브 지름
    beta2b: float | None = None         # 출구 깃각 (반경 방향 기준 후곡)
    blades: float | None = None         # 출구에서 센 깃 수


@dataclass
class Assumptions:
    """예비설계 가정. 실제 기계 자료가 있으면 바꾼다.

    근거
      N1 NASA TN D-6729 (1972)  원심압축기 최고효율 형상과 비속도
      N2 NASA TM X-71719 (1975) 압력비 4.08 압축기 설계
      N3 NASA TP-1091 (1977)    후곡 임펠러 설계·시험
      N4 NASA TM-2009-215585    평균선 해석법
    """

    specific_speed: float = 0.70        # 목표 비속도. N1 그림 3 의 고효율 구간
    alpha2: float = 70.0                # 목표 출구 흐름각 [°]. N2 8쪽
    beta2b: float = 30.0                # N2 7쪽 : 효율과 운전범위가 가장 좋았던 값
    blades: float = 18.0                # N2 8쪽
    hub_ratio: float = 0.30             # 허브 / 흡입구 지름. N1 그림 6
    parasitic: float = 0.04             # 외부손실. N1 식 B34·B35 로 확인한다
    impeller_loss_share: float = 0.50   # 단 손실 중 임펠러 몫. N2 표 2
    inlet_blockage: float = 0.02        # N4
    exit_blockage: float = 0.10         # N3 그림 4


@dataclass
class StageResult:
    """한 단의 계산 결과. 속도 m/s, 길이 mm, 일 kJ/kg."""

    rpm: float
    d2: float
    b2: float
    d1s: float
    dh: float
    beta2b: float
    blades: float
    recommended: dict = field(default_factory=dict)

    head_required: float = 0.0          # 필요한 실제 일
    head_achieved: float = 0.0          # 이 치수가 하는 실제 일
    specific_speed: float = 0.0
    u2: float = 0.0
    slip: float = 0.0
    cm2: float = 0.0
    ctheta2: float = 0.0
    c2: float = 0.0
    w2: float = 0.0
    alpha2: float = 0.0
    phi2: float = 0.0
    p2: float = 0.0                     # 임펠러 출구 정압 [kPa]
    rho2: float = 0.0
    m2: float = 0.0                     # 출구 절대 마하수
    cm1: float = 0.0
    u1s: float = 0.0
    w1s: float = 0.0
    m1s_rel: float = 0.0
    beta1s: float = 0.0
    beta1h: float = 0.0
    machine_mach: float = 0.0

    @property
    def head_ratio(self) -> float:
        """달성한 일 / 필요한 일. 1 보다 작으면 압력이 모자란다."""
        return self.head_achieved / self.head_required

    @property
    def diffusion(self) -> float:
        """임펠러 안 감속비 W1s/W2. 크면 흐름이 떨어진다."""
        return self.w1s / self.w2


def wiesner_slip(beta2b_deg: float, blades: float) -> float:
    """비스너 미끄럼 계수 (NASA TN D-6729 식 B4 와 같다)."""
    return 1.0 - math.sqrt(math.cos(math.radians(beta2b_deg))) / blades ** 0.7


#: 냉매 증기의 점도 [Pa·s]. CoolProp 값(흡입 조건)은 R1234ze(E)·R134a·R1234yf
#: 에서 1.10~1.30e-5 이고, 손실식에 0.2 제곱으로만 들어가 영향이 작다.
VAPOR_VISCOSITY = 1.2e-5


def external_loss(r: "StageResult", mass_flow: float,
                  viscosity: float = VAPOR_VISCOSITY) -> float:
    """재순환 + 원판마찰이 임펠러 일에서 차지하는 비율.

    NASA TN D-6729 식 B28(확산계수), B34(재순환), B35(원판마찰).
    누설은 이 식에 들어 있지 않다.
    """
    rd, q = r.d1s / r.d2, r.ctheta2 / r.u2
    df = 0.3 + 0.75 * q / (r.w1s / r.u2 * (
        r.blades / math.pi * (1 - rd) + 2 * rd))
    recirculation = 0.02 * math.sqrt(r.ctheta2 / r.cm2) * df ** 2 * r.u2 ** 2
    reynolds = mass_flow / (viscosity * r.d1s / 1000.0)
    disk = (0.01356 * r.rho2 / (mass_flow * reynolds ** 0.2)
            * r.u2 ** 3 * (r.d2 / 1000.0) ** 2)
    return (recirculation + disk) / (r.u2 * r.ctheta2)


def _pressure_on_isentrope(ref: str, s: float, h: float,
                           lo: float, hi: float) -> float:
    """등엔트로피선 위에서 엔탈피가 h 가 되는 압력 [kPa]."""
    for _ in range(50):
        mid = math.sqrt(lo * hi)
        if props.h_sp(ref, s, mid) < h:
            lo = mid
        else:
            hi = mid
    return math.sqrt(lo * hi)


def _required(duty: StageDuty) -> dict:
    ref = duty.refrigerant
    h01 = props.h_tp(ref, duty.t_in, duty.p_in)
    s1 = props.s_tp(ref, duty.t_in, duty.p_in)
    rho01 = props.d_tp(ref, duty.t_in, duty.p_in)
    dh_is = props.h_sp(ref, s1, duty.p_out) - h01
    return {"h01": h01, "s1": s1, "rho01": rho01, "dh_is": dh_is,
            "w": dh_is / duty.eta, "q": duty.mass_flow / rho01,
            "a01": props.a_tp(ref, duty.t_in, duty.p_in)}


def recommend_rpm(duties: list[StageDuty],
                  assume: Assumptions = Assumptions()) -> float:
    """모든 단의 비속도가 목표값 언저리에 오는 공통 회전수.

    단마다 가장 좋은 회전수가 다르지만 축은 하나다. 기하평균을 쓴다.
    """
    log_sum = 0.0
    for d in duties:
        r = _required(d)
        omega = (assume.specific_speed * (r["dh_is"] * 1000.0) ** 0.75
                 / math.sqrt(r["q"]))
        log_sum += math.log(omega * 60.0 / (2.0 * math.pi))
    return round(math.exp(log_sum / len(duties)), -2)


def analyse_stage(duty: StageDuty, rpm: float,
                  geometry: StageGeometry = StageGeometry(),
                  assume: Assumptions = Assumptions()) -> StageResult:
    """한 단을 계산한다. 비워 둔 치수는 추천값으로 채운다."""
    ref, a, g = duty.refrigerant, assume, geometry
    req = _required(duty)
    omega = rpm * 2.0 * math.pi / 60.0
    beta = g.beta2b if g.beta2b is not None else a.beta2b
    z = g.blades if g.blades is not None else a.blades
    tan_b = math.tan(math.radians(beta))
    slip = wiesner_slip(beta, z)
    # 목표 흐름각이 되는 출구 유량계수 : tan(α2) = (σ − φ·tanβ)/φ
    phi_goal = slip / (math.tan(math.radians(a.alpha2)) + tan_b)
    w_req = req["w"] * 1000.0                                 # [J/kg]

    # --- 외경 : 목표 출구 흐름각에서 필요한 일을 하는 크기 ---
    u2_rec = math.sqrt(w_req / ((1 + a.parasitic) * (slip - phi_goal * tan_b)))
    d2_rec = 2.0 * u2_rec / omega * 1000.0
    d2 = g.d2 if g.d2 is not None else d2_rec
    u2 = omega * d2 / 2000.0

    def exit_state(cm2: float) -> tuple[float, float, float, float]:
        """출구 반경속도 → (Cθ2, 일, 정압, 밀도)."""
        ct = max(0.0, slip * u2 - cm2 * tan_b)
        work = (1 + a.parasitic) * u2 * ct
        h2 = req["h01"] + (work - (cm2 ** 2 + ct ** 2) / 2.0) / 1000.0
        loss = a.impeller_loss_share * (1 - duty.eta) * work / 1000.0
        p2 = _pressure_on_isentrope(ref, req["s1"], h2 - loss,
                                    duty.p_in, duty.p_out * 1.5)
        return ct, work, p2, props.d_hp(ref, h2, p2)

    # --- 출구 폭 : 그 외경에서 헤드가 딱 맞는 폭 ---
    mu_req = w_req / ((1 + a.parasitic) * u2 ** 2)
    phi_t = (min(0.50, max(0.10, (slip - mu_req) / tan_b)) if tan_b > 0.01
             else phi_goal)
    rho_t = exit_state(phi_t * u2)[3]
    area = duty.mass_flow / (rho_t * phi_t * u2 * (1 - a.exit_blockage))
    b2_rec = area / (math.pi * d2 / 1000.0) * 1000.0
    b2 = g.b2 if g.b2 is not None else b2_rec

    a2 = math.pi * d2 * b2 * 1e-6 * (1 - a.exit_blockage)
    rho2 = rho_t
    for _ in range(12):
        cm2 = duty.mass_flow / (rho2 * a2)
        ct2, work, p2, rho2 = exit_state(cm2)

    # --- 흡입구 : 깃 끝 상대속도가 최소가 되는 지름 ---
    k = 2.0 * (req["q"] / (math.pi * omega * (1 - a.inlet_blockage))) ** 2
    if g.dh is None:
        r1 = (k / (1 - a.hub_ratio ** 2) ** 2) ** (1 / 6)
    else:
        r1 = math.sqrt((g.dh / 2000.0) ** 2 + k ** (1 / 3))
    d1s_rec = 2000.0 * r1
    d1s = g.d1s if g.d1s is not None else d1s_rec
    dh_rec = a.hub_ratio * d1s
    dh = g.dh if g.dh is not None else dh_rec
    a1 = math.pi / 4 * (d1s ** 2 - dh ** 2) * 1e-6 * (1 - a.inlet_blockage)
    rho1 = req["rho01"]
    for _ in range(12):
        cm1 = duty.mass_flow / (rho1 * a1)
        h1 = req["h01"] - cm1 ** 2 / 2000.0
        p1 = _pressure_on_isentrope(ref, req["s1"], h1,
                                    duty.p_in * 0.4, duty.p_in)
        rho1 = props.d_hp(ref, h1, p1)
    u1s, u1h = omega * d1s / 2000.0, omega * dh / 2000.0
    w1s = math.hypot(cm1, u1s)
    a_1 = props.a_tp(ref, props.t_hp(ref, h1, p1), p1)

    c2 = math.hypot(cm2, ct2)
    h2 = req["h01"] + (work - c2 ** 2 / 2.0) / 1000.0
    a_2 = props.a_tp(ref, props.t_hp(ref, h2, p2), p2)
    return StageResult(
        rpm=rpm, d2=d2, b2=b2, d1s=d1s, dh=dh, beta2b=beta, blades=z,
        recommended={"d2": d2_rec, "b2": b2_rec, "d1s": d1s_rec, "dh": dh_rec},
        head_required=req["w"], head_achieved=work / 1000.0,
        specific_speed=(omega * math.sqrt(req["q"])
                        / (req["dh_is"] * 1000.0) ** 0.75),
        u2=u2, slip=slip, cm2=cm2, ctheta2=ct2, c2=c2,
        w2=math.hypot(cm2, u2 - ct2),
        alpha2=math.degrees(math.atan2(ct2, cm2)), phi2=cm2 / u2,
        p2=p2, rho2=rho2, m2=c2 / a_2, cm1=cm1, u1s=u1s, w1s=w1s,
        m1s_rel=w1s / a_1, beta1s=math.degrees(math.atan2(u1s, cm1)),
        beta1h=math.degrees(math.atan2(u1h, cm1)),
        machine_mach=u2 / req["a01"],
    )


def duties_from_cycle(res) -> list[StageDuty]:
    """2단 사이클 결과에서 단별 요구조건을 뽑는다."""
    x = res.subcond_mass_ratio
    s1, s2, s3, s4 = (res.state(i) for i in (1, 2, 3, 4))
    return [
        StageDuty(res.refrigerant, res.mass_flow_evap, s1.t, s1.p, s2.p,
                  res.inp.eta_is_stage1),
        StageDuty(res.refrigerant, res.mass_flow_evap * (1 + x), s3.t, s3.p,
                  s4.p, res.inp.eta_is_stage2),
    ]


def design(duties: list[StageDuty], rpm: float | None = None,
           geometry: list[StageGeometry] | None = None,
           assume: Assumptions = Assumptions()) -> list[StageResult]:
    """모든 단을 같은 회전수로 계산한다."""
    n = rpm if rpm is not None else recommend_rpm(duties, assume)
    geometry = geometry or [StageGeometry() for _ in duties]
    return [analyse_stage(d, n, g, assume) for d, g in zip(duties, geometry)]
