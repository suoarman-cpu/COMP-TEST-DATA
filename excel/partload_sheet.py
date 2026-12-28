"""부분부하 시트 — 네 부하에서 사이클을 다시 풀어 IPLV 를 구한다.

계산식은 turbochiller/standards.py 의 iplv() 와 같다. 100% 부하는 [계산]
시트 그대로다. 나머지 부하의 COP 는 ASHRAE 90.1 부속서 J 의 곡선으로 구하거나,
'직접 입력' 을 고르면 넣은 효율로 사이클을 다시 풀어 구한다.
"""

from __future__ import annotations

import re

from openpyxl.chart import Reference, ScatterChart, Series
from openpyxl.chart.label import DataLabelList
from openpyxl.chart.marker import Marker
from openpyxl.chart.shapes import GraphicalProperties
from openpyxl.drawing.line import LineProperties
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from turbochiller.cycle import KW_PER_RT
from turbochiller.standards import (ASHRAE_CURVES, CURVE_ENTERING, CURVE_LWT,
                                    IPLV_WEIGHTS, LOADS)

from .build_workbook import (BLACK, BLUE, BOX, FONT, INPUT_FILL, NOTE, S_CALC,
                             Lookup, _put, tidy_titles)

S_PART, S_PAUX = "부분부하", "부분부하_뒷계산"
COLS = "BCDE"
BOLD = Font(name=FONT, size=10, bold=True)
BIG = Font(name=FONT, size=13, bold=True, color="1F3864")
HEADBAR = PatternFill("solid", fgColor="44546A")
SUBBAR = PatternFill("solid", fgColor="E7E6E6")


def _bar(ws, row: int, title: str) -> None:
    for i in range(1, 8):
        ws.cell(row=row, column=i).fill = HEADBAR
    ws.cell(row=row, column=1, value=f"■ {title}").font = Font(
        name=FONT, size=11, bold=True, color="FFFFFF")


def add_partload(wb, lk: Lookup) -> None:
    """부분부하 시트와 그 뒷계산 시트를 붙인다."""
    ws = wb.create_sheet(S_PART, 1)
    ax = wb.create_sheet(S_PAUX)
    where: dict[str, tuple[str, int]] = {}
    todo: list[tuple] = []

    def at(key: str, k: int) -> str:
        """줄 이름과 부하 번호로 칸 주소를 돌려준다."""
        sheet, r = where[key]
        return f"'{sheet}'!${COLS[k]}${r}"

    def row(sheet, r: int, key: str, label: str, formula, unit: str = "",
            desc: str = "", fmt: str = "0.000", font=BLACK) -> None:
        _put(sheet, f"A{r}", label)
        if sheet is ws:
            _put(sheet, f"F{r}", unit, NOTE)
            _put(sheet, f"G{r}", desc, NOTE)
        where[key] = (sheet.title, r)
        for k in range(4):
            f = formula(k) if callable(formula) else formula
            todo.append((sheet, f"{COLS[k]}{r}", f, k, fmt, font))

    def heads(r: int, last: str = "") -> None:
        for k in range(4):
            todo.append((ws, f"{COLS[k]}{r}", "=[load]", k, '0%" 부하"', BOLD))
        for c, t in (("A", ""), ("F", "단위"), ("G", last)):
            _put(ws, f"{c}{r}", t, Font(name=FONT, size=9, bold=True))
        for c in "ABCDEFG":
            ws[f"{c}{r}"].fill = SUBBAR
            ws[f"{c}{r}"].alignment = Alignment(horizontal="center")

    for col, w in zip("ABCDEFG", (25, 12, 12, 12, 12, 8, 66)):
        ws.column_dimensions[col].width = w
    ax.column_dimensions["A"].width = 30
    ws["A1"] = "부분부하 성능과 IPLV"
    ws["A1"].font = Font(name=FONT, size=16, bold=True)
    _put(ws, "A2", "100% 부하는 [계산] 시트 값 그대로입니다. 온도와 가중치는 "
         "AHRI 551/591-2026 [A1]", NOTE)
    _put(ws, "A3", "곡선은 규격이 준 대표 성능이지 이 기계의 성능이 아닙니다. "
         "실측이나 예측 효율이 있으면 '직접 입력' 을 쓰세요",
         Font(name=FONT, size=9, bold=True, color="C00000"))
    c = f"'{S_CALC}'!"
    p = f"'{S_PART}'!"
    water, direct, path_a = (f'{p}$B$14="수냉"', f'{p}$B$15="직접 입력"',
                             f'{p}$B$16="Path A"')

    # ------------------------------------------------ 선택
    _bar(ws, 13, "선택 — 파란 칸만 고치세요")
    for r, name, value, choices, desc in (
            (15, "부분부하 효율", "ASHRAE 곡선", "ASHRAE 곡선,직접 입력",
             "곡선: ASHRAE 90.1 부속서 J [S1] / 직접 입력: 아래 표의 값"),
            (16, "곡선 종류", "Path B", "Path A,Path B",
             "Path A = 정격 효율 위주, Path B = 부분부하 효율 위주(인버터형) [S1]"),
            (17, "보조전력 (100%)", None, None,
             "팬·제어·오일펌프. AHRI 의 COP 에는 들어갑니다. 비우면 압축기 전력만 [A1]")):
        _put(ws, f"A{r}", name, BOLD)
        _put(ws, f"B{r}", value, Font(name=FONT, size=10, bold=True,
                                      color="0000FF"), "0.0", INPUT_FILL)
        ws[f"B{r}"].border = BOX
        _put(ws, f"G{r}", desc, NOTE)
        if choices:
            dv = DataValidation(type="list", formula1=f'"{choices}"',
                                allow_blank=False)
            ws.add_data_validation(dv)
            dv.add(ws[f"B{r}"])
    _put(ws, "F17", "kW", NOTE)
    _put(ws, "A14", "냉각 방식", BOLD)
    _put(ws, "B14", f'=IF({c}B5="공랭","공랭","수냉")', BOLD)
    _put(ws, "G14", "[계산] 시트의 냉각 방식을 따라갑니다", NOTE)

    # ------------------------------------------------ 직접 입력
    _bar(ws, 19, "직접 입력 — '직접 입력' 을 골랐을 때만 씁니다. 다섯 줄을 다 채우세요")
    heads(20, "설명")
    options = [
        ("eta1", "1단 단열효율", f"={c}$B$25", "", "시험값 또는 성능 예측값", "0.0%"),
        ("eta2", "2단 단열효율", f"={c}$B$26", "", "", "0.0%"),
        ("wire", "wire-to-shaft 효율", f"={c}$B$27", "",
         "모터·인버터 효율. 저부하에서 떨어집니다", "0.0%"),
        ("app_c", "응축기 approach", f"={c}$B$22*[load]", "K",
         "공랭은 외기 기준, 수냉은 냉각수 출구 기준", "0.0"),
        ("app_e", "증발기 approach", f"={c}$B$19*[load]", "K", "", "0.0"),
        ("aux", "보조전력", f"={p}$B$17+0", "kW", "비우면 0 으로 봅니다", "0.0"),
    ]
    for i, (key, name, std, unit, desc, fmt) in enumerate(options):
        r = 21 + i
        row(ws, r, key + "#in", f"{name} 입력",
            lambda k, f=std: f if k == 0 else None, unit, desc, fmt)
        for col in COLS[1:]:
            ws[f"{col}{r}"].fill = INPUT_FILL
            ws[f"{col}{r}"].border = BOX
    # 다 채운 부하만 직접 입력으로 푼다. 빈 칸은 0 이 아니라 "입력 필요" 다.
    row(ax, 3, "use", "직접 입력으로 푸나", lambda k: 0 if k == 0 else (
        f"=IF(AND({direct},COUNT({p}{COLS[k]}$21:{COLS[k]}$25)=5),1,0)"), fmt="0")
    row(ax, 4, "ok", "답을 낼 수 있나", lambda k: 1 if k == 0 else (
        f"=IF(AND({direct},[use]=0),0,1)"), fmt="0")
    for i, (key, name, std, _u, _d, fmt) in enumerate(options):
        row(ax, 5 + i, key, name,
            lambda k, key=key, f=std: f if k == 0
            else f"=IF([use]=1,[{key}#in],{f[1:]})", fmt=fmt)

    # ------------------------------------------------ 사이클 (숨은 시트)
    _put(ax, "A1", "부분부하 뒷계산 — 고치지 마세요", Font(name=FONT, size=12, bold=True))
    n = 13

    def aux(key: str, label: str, formula, fmt: str = "0.0000") -> None:
        nonlocal n
        row(ax, n, key, label, formula, fmt=fmt)
        n += 1

    def look(fn):
        """부하마다 물성을 한 번씩 찾는다. 결과가 여럿이면 순서대로 나눈다."""
        out = [fn(k) for k in range(4)]
        if isinstance(out[0], tuple):
            return [lambda k, j=j: "=" + out[k][j] for j in range(len(out[0]))]
        return lambda k: "=" + out[k]

    tag = [f"부분부하{int(x * 100)}% " for x in LOADS]
    aux("tin#", "냉각 입구온도", lambda k: f"={c}$B$21" if k == 0 else (
        f"=IF({water},IF([load]>0.5,2*({c}$B$21-19)*([load]-0.5)+19,19),"
        f"IF([load]>0.3125,16/11*({c}$B$21-13)*([load]-0.3125)+13,13))"))
    aux("te", "증발온도", f"={c}$B$18-[app_e]")
    # 수냉은 approach 가 출구 기준이다. 유량이 일정하면 냉각수 온도차는
    # 부하에 비례한다 (AHRI Table 6 Note 3).
    aux("tc", "응축온도", f"=[tin#]+IF({water},({c}$B$28-{c}$B$21)*[load],0)"
        "+[app_c]")
    aux("pe", "증발압력", look(lambda k: lk.sat(tag[k] + "Pe", 1, 2, at("te", k))))
    aux("pc", "응축압력", look(lambda k: lk.sat(tag[k] + "Pc", 1, 2, at("tc", k))))
    aux("pm", "중간압", "=SQRT([pe]*[pc])")
    aux("tm", "중간온도", look(lambda k: lk.sat(tag[k] + "Tm", 2, 1, at("pm", k))))
    aux("t1", "1단 흡입 온도", f"=[te]+{c}$B$20")
    aux("p1", "1단 흡입 압력", f"=[pe]-{c}$B$24")
    h1, s1, d1 = look(lambda k: lk.superheated(tag[k] + "상태1", at("t1", k),
                                               at("p1", k)))
    aux("h1", "h1", h1)
    aux("s1", "s1", s1, "0.00000")
    aux("d1", "흡입 밀도", d1)
    h9 = look(lambda k: lk.superheated(tag[k] + "상태9", at("t1", k), at("pe", k)))
    aux("h9", "h9", h9[0])
    aux("t5", "과냉액 온도", f"=[tc]-{c}$B$23")
    aux("h5", "h5", look(lambda k: lk.subcooled(tag[k] + "상태5", at("t5", k),
                                                at("pc", k))))
    aux("t7", "이코노마이저 액온도", f"=[tm]-{c}$B$23")
    aux("h7", "h7", look(lambda k: lk.subcooled(tag[k] + "상태7", at("t7", k),
                                                at("pm", k))))
    aux("hg", "중간압 포화증기", look(lambda k: lk.sat(tag[k] + "hg", 1, 4,
                                                at("tm", k))))
    aux("h2s", "h2s", look(lambda k: lk.from_entropy(tag[k] + "h2s 등엔트로피",
                                                     at("s1", k), at("pm", k))))
    aux("w1", "1단 실제 헤드", "=([h2s]-[h1])/[eta1]")
    aux("x", "이코노마이저 유량비", "=([h5]-[h7])/([hg]-[h5])")
    aux("h3", "h3", "=([h1]+[w1]+[x]*[hg])/(1+[x])")
    s3 = look(lambda k: lk.temp_from_enthalpy(tag[k] + "상태3", at("h3", k),
                                              at("pm", k)))
    aux("s3", "s3", s3[1], "0.00000")
    aux("h4s", "h4s", look(lambda k: lk.from_entropy(tag[k] + "h4s 등엔트로피",
                                                     at("s3", k), at("pc", k))))
    aux("w2", "2단 실제 헤드", "=([h4s]-[h3])/[eta2]")
    aux("h4", "h4", "=[h3]+[w2]")
    t4 = look(lambda k: lk.temp_from_enthalpy(tag[k] + "상태4", at("h4", k),
                                              at("pc", k)))
    aux("t4", "2단 토출온도", t4[0])
    aux("qe", "냉동능력 kW", f"={c}$B$16*{KW_PER_RT}*[load]")
    aux("m1", "1단 유량", "=[qe]/([h9]-[h7])")
    aux("shaft", "축동력", "=[m1]*([w1]+(1+[x])*[w2])")
    aux("head", "두 단 단열 헤드 합", "=[h2s]-[h1]+[h4s]-[h3]")

    # ------------------------------------------------ ASHRAE 곡선 (숨은 시트)
    keys = [("air", "A"), ("air", "B"), ("water", "A"), ("water", "B")]

    def pick(value) -> str:
        """고른 냉각 방식과 Path 의 값을 돌려주는 식."""
        aa, ab, wa, wb_ = (repr(value(ASHRAE_CURVES[k])) for k in keys)
        return f"IF({water},IF({path_a},{wa},{wb_}),IF({path_a},{aa},{ab}))"

    names = {"et": ("eir_t", 6), "ct": ("cap_t", 6), "pl": ("eir_plr", 4)}
    coef = {}
    r = n + 1
    _put(ax, f"A{r}", "ASHRAE 90.1 부속서 J 곡선 계수 (고른 것 / 다른 Path)", BOLD)
    for tag_, (attr, size) in names.items():
        for j in range(size):
            r += 1
            _put(ax, f"A{r}", f"{attr} {j + 1}")
            _put(ax, f"B{r}", "=" + pick(lambda v: getattr(v, attr)[j]),
                 BLACK, "0.000000")
            swap = {"A": "B", "B": "A"}
            vals = [repr(getattr(ASHRAE_CURVES[m, swap[q]], attr)[j])
                    for m, q in keys]
            _put(ax, f"C{r}", f"=IF({water},IF({path_a},{vals[2]},{vals[3]}),"
                 f"IF({path_a},{vals[0]},{vals[1]}))", BLACK, "0.000000")
            coef[tag_, j] = r
    n = r + 2

    def cf(name: str, j: int, which: int) -> str:
        return f"'{S_PAUX}'!${'BC'[which]}${coef[name, j]}"

    aux("fx", "냉수 출구 °F", f"={c}$B$18*1.8+32", "0.00")
    aux("fy", "냉각 입구 °F", "=[tin#]*1.8+32", "0.00")
    for w, title in ((0, "고른 곡선"), (1, "다른 Path")):
        def surface(name: str) -> str:
            t = [cf(name, j, w) for j in range(6)]
            return (f"={t[0]}+{t[1]}*[fx]+{t[2]}*[fx]^2+{t[3]}*[fy]"
                    f"+{t[4]}*[fy]^2+{t[5]}*[fx]*[fy]")

        t = [cf("pl", j, w) for j in range(4)]
        aux(f"eT{w}", f"{title} EIRfT", surface("et"))
        aux(f"cT{w}", f"{title} CAPfT", surface("ct"))
        aux(f"plr{w}", f"{title} 부하율", lambda k, w=w:
            f"=[load]*{at(f'cT{w}', 0)}/[cT{w}]")
        aux(f"rc{w}", f"{title} COP", f"=[plr{w}]/([eT{w}]*({t[0]}+{t[1]}*[plr{w}]"
            f"+{t[2]}*[plr{w}]^2+{t[3]}*[plr{w}]^3))")
        aux(f"rel{w}", f"{title} COP 비", lambda k, w=w:
            f"=[rc{w}]/{at(f'rc{w}', 0)}")
    aux("cop#", "COP", lambda k: "=[qe]/([shaft]/[wire]+[aux])" if k == 0 else (
        f"=IF([use]=1,[qe]/([shaft]/[wire]+[aux]),{at('cop#', 0)}*[rel0])"))

    # ------------------------------------------------ 결과 표
    _bar(ws, 28, "부하별 성능")
    heads(29, "뜻")

    def shown(f: str):
        """값이 모자란 부하에는 숫자 대신 '입력 필요' 를 적는다."""
        return lambda k: f if k == 0 else f'=IF([ok]=1,{f[1:]},"입력 필요")'

    results = [
        ("load", "부하율", lambda k: LOADS[k], "", "", "0%"),
        ("weight", "IPLV 가중치", lambda k: IPLV_WEIGHTS[k], "", "AHRI 식 22 [A1]",
         "0%"),
        ("tin", "냉각 입구온도", "=[tin#]", "°C",
         "AHRI 식 23(공랭)·24(수냉). 35 / 30 °C 에서 시작하면 표 6 과 같습니다 [A1]", "0.0"),
        ("cap", "냉동능력", f"={c}$B$16*[load]", "RT", "", "0.0"),
        ("cop", "COP", shown("=[cop#]"), "", "소비전력 기준", "0.000"),
        ("kw", "냉동톤당 전력", shown(f"={KW_PER_RT}/[cop#]"), "kW/RT",
         "작을수록 좋습니다", "0.0000"),
        ("power", "소비전력", shown("=[qe]/[cop#]"), "kW", "", "0.0"),
        ("rel", "정격 대비 COP", None, "", "", "0%"),
        ("over", "종합효율", shown("=[ideal]*[cop#]/[qe]"), "",
         "이상적인 압축동력 ÷ 소비전력. 100% 부하보다 크게 높으면 이 기계로는 "
         "어려운 값입니다", "0.0%"),
        ("te_", "증발온도", shown("=[te]"), "°C",
         "곡선일 때는 approach 가 부하에 비례한다고 본 참고값", "0.0"),
        ("tc_", "응축온도", shown("=[tc]"), "°C", "〃", "0.0"),
        ("pr", "총 압축비", shown("=[pc]/[p1]"), "", "", "0.00"),
        ("vol", "흡입 체적유량", shown("=[m1]/[d1]*3600"), "m³/h", "", "0.0"),
        ("speed", "필요 회전수 비", shown("=[spd]"), "",
         "정격 대비. 헤드의 제곱근에 비례한다고 본 어림값", "0%"),
        ("flow", "유량계수 비", shown("=[flw]"), "",
         "정격 대비. 많이 작으면 서징에 가까워집니다", "0%"),
        ("bal", "에너지 수지 오차",
         "=([m1]*(1+[x])*([h4]-[h5])-[qe]-[shaft])/[qe]", "",
         "0 에 가까워야 정상입니다", "0.00%"),
    ]
    for i, (key, *_r) in enumerate(results):
        where[key] = (S_PART, 30 + i)
    aux("ideal", "이상 압축동력", "=[m1]*([h2s]-[h1]+(1+[x])*([h4s]-[h3]))")
    aux("spd", "회전수 비", lambda k: f"=SQRT([head]/{at('head', 0)})")
    aux("volr", "체적유량 비", lambda k:
        f"=[m1]/[d1]/({at('m1', 0)}/{at('d1', 0)})")
    aux("flw", "유량계수 비", "=[volr]/[spd]")
    for i, (key, name, f, unit, desc, fmt) in enumerate(results):
        if key == "rel":
            f = lambda k: ("=1" if k == 0 else                  # noqa: E731
                           f'=IF([ok]=1,[cop#]/{at("cop#", 0)},"입력 필요")')
        row(ws, 30 + i, key, name, f, unit, desc, fmt,
            BOLD if key in ("load", "cop", "kw") else BLACK)

    for sheet, cell, f, k, fmt, font in todo:
        if isinstance(f, str):
            f = re.sub(r"\[([^\]]+)\]", lambda m: at(m.group(1), k), f)
        _put(sheet, cell, f, font, fmt)
    for r in range(21, 27):
        for col in COLS[1:]:
            ws[f"{col}{r}"].font = BLUE

    # ------------------------------------------------ 맨 위 결과
    _bar(ws, 5, "결과")
    ready = f"MIN({_span(where, 'ok')})=1"
    std = (f"AND(ABS({c}B21-IF({water},30,35))<0.005,ABS({c}B18-7)<0.005)")
    total = "+".join(f"{at('weight', k)}*{at('cop#', k)}" for k in range(4))
    other = "+".join(f"{at('weight', k)}*{at('cop#', 0)}*{at('rel1', k)}"
                     for k in range(4))
    _put(ws, "A6", f'=IF({std},"IPLV","NPLV")&" (COP)"', BOLD)
    _put(ws, "B6", f'=IF({ready},{total},"입력 필요")', BIG, "0.000")
    _put(ws, "G6", "냉수 출구 7 °C, 냉각 입구 35(공랭)·30(수냉) °C 이면 IPLV, "
         "아니면 NPLV 입니다 [A1]", NOTE)
    _put(ws, "A7", f'=IF({std},"IPLV","NPLV")&" (kW/RT)"', BOLD)
    _put(ws, "B7", f'=IF({ready},{KW_PER_RT}/({total}),"입력 필요")', BIG, "0.0000")
    _put(ws, "G7", f"작을수록 좋습니다. {KW_PER_RT} ÷ COP [A1]", NOTE)
    _put(ws, "A8", "정격(100%) COP", BOLD)
    _put(ws, "B8", f"={at('cop#', 0)}", BIG, "0.000")
    _put(ws, "G8", f'=IF(COUNT(B17)>0,"보조전력을 넣은 값입니다",'
         '"압축기 전력만 넣은 값입니다. 팬·제어 전력을 넣으면 내려갑니다")', NOTE)
    _put(ws, "A9", "다른 Path 곡선이면", BOLD)
    _put(ws, "B9", f"={other}", BIG, "0.000")
    _put(ws, "G9", "곡선 선택에 따라 IPLV 가 이만큼 달라집니다", NOTE)
    _put(ws, "A10", "ASHRAE 최소 정격 COP", BOLD)
    _put(ws, "B10", "=" + pick(lambda v: round(v.min_cop, 4)), BIG, "0.000")
    _put(ws, "G10", "고른 Path 의 규정 최소값 (수냉은 150~300 RT 원심). "
         "공랭은 팬까지 넣은 COP 와 견주세요 [S1]", NOTE)
    _put(ws, "A11", "ASHRAE 최소 IPLV", BOLD)
    _put(ws, "B11", "=" + pick(lambda v: round(v.min_iplv, 4)), BIG, "0.000")
    _put(ws, "G11", "정격과 IPLV 를 둘 다 넘어야 합니다 [S1]", NOTE)
    lo, hi = CURVE_LWT
    (alo, ahi), (wlo, whi) = CURVE_ENTERING["air"], CURVE_ENTERING["water"]
    _put(ws, "A12", "확인할 점", BOLD)
    _put(ws, "B12", (
        f'=IF(AND({direct},NOT({ready})),"직접 입력 표에 빈 칸이 있습니다",'
        f'IF({direct},"-",'
        f'IF(OR({c}B18<{lo:g},{c}B18>{hi:g},{c}B21<IF({water},{wlo:g},{alo:g}),'
        f'{c}B21>IF({water},{whi:g},{ahi:g})),"곡선이 유효한 온도 범위를 벗어났습니다",'
        f'IF(OR({c}B16<150,AND({water},{c}B16>300)),'
        f'"곡선이 정해진 용량 범위(공랭 150 RT 이상, 수냉 150~300 RT) 밖입니다",'
        f'"-"))))'), Font(name=FONT, size=10, bold=True, color="C00000"))
    for r in range(6, 12):
        ws[f"B{r}"].alignment = Alignment(horizontal="right")

    _chart(ws, where)
    ws.freeze_panes = "A5"
    ws.sheet_view.showGridLines = False
    ws.print_area = "A1:T46"
    ws.page_setup.orientation = "landscape"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ax.sheet_state = "hidden"


def _span(where: dict, key: str) -> str:
    """그 줄의 네 부하 칸 범위."""
    sheet, r = where[key]
    return f"'{sheet}'!$B${r}:$E${r}"


def _chart(ws, where: dict) -> None:
    """부하에 따른 COP."""
    chart = ScatterChart()
    chart.title = "부하에 따른 COP"
    ref = {k: Reference(ws, min_col=2, max_col=5, min_row=where[k][1],
                        max_row=where[k][1]) for k in ("load", "cop")}
    s = Series(ref["cop"], ref["load"], title="COP")
    s.graphicalProperties.line = LineProperties(solidFill="1F3864", w=22000)
    s.marker = Marker(symbol="circle", size=8)
    s.marker.graphicalProperties = GraphicalProperties(solidFill="1F3864")
    s.smooth = False
    d = DataLabelList()
    d.showVal = True
    d.showSerName = d.showCatName = d.showLegendKey = d.showBubbleSize = False
    d.numFmt = "0.00"
    d.dLblPos = "t"
    s.dLbls = d
    chart.series.append(s)
    chart.x_axis.title, chart.y_axis.title = "부하율", "COP"
    chart.x_axis.axPos = "b"
    chart.x_axis.scaling.min, chart.x_axis.scaling.max = 0, 1.1
    chart.x_axis.majorUnit = 0.25
    chart.y_axis.scaling.min = 0
    chart.x_axis.numFmt, chart.y_axis.numFmt = "0%", "0"
    grid = GraphicalProperties(ln=LineProperties(solidFill="E5E5E5", w=4000))
    for a in (chart.x_axis, chart.y_axis):
        a.delete = False
        a.majorGridlines.spPr = grid
    chart.width, chart.height, chart.legend = 17, 10, None
    tidy_titles(chart, 1200)
    ws.add_chart(chart, "I5")
