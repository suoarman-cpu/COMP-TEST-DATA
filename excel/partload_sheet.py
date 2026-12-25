"""부분부하 시트 — 네 부하에서 사이클을 다시 풀어 IPLV 를 구한다.

계산식은 turbochiller/standards.py 의 iplv() 와 같다. 사이클 식은 [계산]
시트와 같고, 부하마다 한 열씩 네 번 푼다.
"""

from __future__ import annotations

import re

from openpyxl.chart import Reference, ScatterChart, Series
from openpyxl.chart.label import DataLabelList
from openpyxl.chart.marker import Marker
from openpyxl.chart.shapes import GraphicalProperties
from openpyxl.drawing.line import LineProperties
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from turbochiller.standards import AIR_COOLED, IPLV_WEIGHTS, WATER_COOLED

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
    _put(ws, "A2", "냉매·용량·냉수온도·정격효율은 [계산] 시트에서 가져옵니다", NOTE)
    _put(ws, "A3", "부분부하 효율은 가정값입니다. 실제 기계 값을 아시면 파란 칸에 "
         "넣으세요", Font(name=FONT, size=9, bold=True, color="C00000"))
    c = f"'{S_CALC}'!"

    # ------------------------------------------------ 조건
    _bar(ws, 12, "조건 — 파란 칸을 비워 두면 표준값을 씁니다")
    _put(ws, "A13", "냉각 방식", BOLD)
    _put(ws, "B13", "공랭", Font(name=FONT, size=11, bold=True, color="0000FF"),
         None, INPUT_FILL)
    ws["B13"].border = BOX
    _put(ws, "G13", "공랭 또는 수냉을 고르면 표준 온도가 바뀝니다", NOTE)
    dv = DataValidation(type="list", formula1='"공랭,수냉"', allow_blank=False)
    ws.add_data_validation(dv)
    dv.add(ws["B13"])
    row(ws, 14, "load", "부하율", lambda k: AIR_COOLED[k].load, "", "", "0%", BOLD)
    row(ws, 15, "weight", "IPLV 가중치", lambda k: IPLV_WEIGHTS[k], "",
        "AHRI 551/591. 1년 중 그 부하로 도는 비중에서 나온 값", "0%")

    def by_medium(name: str):
        return lambda k: (f"=IF('{S_PART}'!$B$13=\"수냉\","
                          f"{getattr(WATER_COOLED[k], name):g},"
                          f"{getattr(AIR_COOLED[k], name):g})")

    options = [
        ("tin", "냉각 입구온도", by_medium("medium_in"), "°C",
         "공랭은 외기, 수냉은 냉각수", "0.0"),
        ("app_c", "응축기 approach", by_medium("approach"), "K",
         "부하가 줄면 보통 작아집니다", "0.0"),
        ("app_e", "증발기 approach", f"={c}$B$19", "K",
         "비우면 정격값 그대로 (안전한 쪽 가정)", "0.0"),
        ("eta1", "1단 단열효율", f"=MAX(0.25,{c}$B$25*[factor])", "",
         "비우면 정격 × (1 − 0.45·(1−부하)²)", "0.0%"),
        ("eta2", "2단 단열효율", f"=MAX(0.25,{c}$B$26*[factor])", "", "", "0.0%"),
        ("wire", "wire-to-shaft 효율", f"={c}$B$27", "",
         "비우면 정격값. 저부하에서는 실제로 더 떨어집니다", "0.0%"),
    ]
    row(ax, 3, "factor", "가정 효율 보정", "=1-0.45*(1-[load])^2", fmt="0.0000")
    for i, (key, name, std, unit, desc, fmt) in enumerate(options):
        r = 17 + i
        row(ax, 4 + i, key + "#std", f"표준 {name}", std, fmt=fmt)
        _put(ws, f"A{r}", f"{name} 지정")
        _put(ws, f"F{r}", unit, NOTE)
        _put(ws, f"G{r}", desc, NOTE)
        where[key + "#in"] = (S_PART, r)
        for col in COLS:
            _put(ws, f"{col}{r}", None, BLUE, fmt, INPUT_FILL)
            ws[f"{col}{r}"].border = BOX
        row(ws, 25 + i, key, f"{name}",
            f'=IF([{key}#in]="",[{key}#std],[{key}#in])', unit, "", fmt)
    heads(16, "설명")
    _bar(ws, 23, "실제로 쓰인 조건")
    heads(24)

    # ------------------------------------------------ 사이클 (숨은 시트)
    _put(ax, "A1", "부분부하 뒷계산 — 고치지 마세요", Font(name=FONT, size=12, bold=True))
    n = 12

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

    tag = [f"부분부하{int(x.load * 100)}% " for x in AIR_COOLED]
    aux("te", "증발온도", f"={c}$B$18-[app_e]")
    aux("tc", "응축온도", "=[tin]+[app_c]")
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
    aux("qe", "냉동능력 kW", f"={c}$B$16*3.516*[load]")
    aux("m1", "1단 유량", "=[qe]/([h9]-[h7])")
    aux("shaft", "축동력", "=[m1]*([w1]+(1+[x])*[w2])")
    aux("head", "두 단 단열 헤드 합", "=[h2s]-[h1]+[h4s]-[h3]")

    # ------------------------------------------------ 결과 표
    _bar(ws, 32, "부하별 성능")
    heads(33, "뜻")
    results = [
        ("cap", "냉동능력", f"={c}$B$16*[load]", "RT", "", "0.0"),
        ("te_", "증발온도", "=[te]", "°C", "", "0.0"),
        ("tc_", "응축온도", "=[tc]", "°C", "", "0.0"),
        ("pr", "총 압축비", "=[pc]/[p1]", "", "", "0.00"),
        ("t4_", "2단 토출온도", "=[t4]", "°C", "", "0.0"),
        ("vol", "흡입 체적유량", "=[m1]/[d1]*3600", "m³/h", "", "0.0"),
        ("shaft_", "축동력", "=[shaft]", "kW", "", "0.0"),
        ("power", "소비전력", "=[shaft]/[wire]", "kW", "", "0.0"),
        ("cop", "COP", "=[qe]/[power]", "", "소비전력 기준", "0.000"),
        ("kw", "냉동톤당 전력", "=[power]/[cap]", "kW/RT", "작을수록 좋습니다",
         "0.0000"),
        ("speed", "필요 회전수 비", None, "",
         "정격 대비. 헤드의 제곱근에 비례한다고 본 어림값", "0%"),
        ("flow", "유량계수 비", None, "",
         "정격 대비. 100%보다 많이 작으면 서징에 가까워집니다", "0%"),
        ("bal", "에너지 수지 오차",
         "=([m1]*(1+[x])*([h4]-[h5])-[qe]-[shaft])/[qe]", "",
         "0 에 가까워야 정상입니다", "0.00%"),
    ]
    for i, (key, name, f, unit, desc, fmt) in enumerate(results):
        if key == "speed":
            f = lambda k: f"=SQRT([head]/{at('head', 0)})"      # noqa: E731
        elif key == "flow":
            f = lambda k: f"=[vol]/{at('vol', 0)}/[speed]"      # noqa: E731
        row(ws, 34 + i, key, name, f, unit, desc, fmt,
            BOLD if key in ("cop", "kw") else BLACK)

    for sheet, cell, f, k, fmt, font in todo:
        if isinstance(f, str):
            f = re.sub(r"\[([^\]]+)\]", lambda m: at(m.group(1), k), f)
        _put(sheet, cell, f, font, fmt)

    # ------------------------------------------------ 맨 위 결과
    _bar(ws, 5, "결과")

    def whole(key: str) -> str:
        r = where[key][1]
        return f"$B${r}:$E${r}"

    std_t = " ".join(["AND(", f"COUNT({whole('tin#in')})=0,",
                      f"ROUND({c}B18,2)=7)"]).replace(" ", "")
    _put(ws, "A6", f'=IF({std_t},"IPLV","NPLV")&" (COP)"', BOLD)
    _put(ws, "B6", "=" + "+".join(
        f"{at('weight', k)}*{at('cop', k)}" for k in range(4)), BIG, "0.000")
    _put(ws, "G6", "표준 온도 조건이면 IPLV, 온도를 바꾸면 NPLV 라고 부릅니다", NOTE)
    _put(ws, "A7", f'=IF({std_t},"IPLV","NPLV")&" (kW/RT)"', BOLD)
    _put(ws, "B7", "=1/(" + "+".join(
        f"{at('weight', k)}/{at('kw', k)}" for k in range(4)) + ")", BIG, "0.0000")
    _put(ws, "G7", "작을수록 좋습니다. 3.516 ÷ COP 와 같습니다", NOTE)
    _put(ws, "A8", "정격(100%) COP", BOLD)
    _put(ws, "B8", f"={at('cop', 0)}", BIG, "0.000")
    _put(ws, "G8", "표준 조건의 100% 부하. [계산] 시트와 조건이 다르면 값도 다릅니다",
         NOTE)
    _put(ws, "A9", "효율이 5% 낮다면", BOLD)
    _put(ws, "B9", "=B6*0.95", BIG, "0.000")
    _put(ws, "G9", "부분부하 효율 가정이 5% 틀리면 IPLV 도 그만큼 바뀝니다", NOTE)
    flow = where["flow"][1]
    _put(ws, "A10", "서징 주의", BOLD)
    _put(ws, "B10", f'=IF(MIN({whole("flow")})<0.5,"확인 필요","-")', BIG)
    _put(ws, "G10", "유량계수 비가 50% 아래인 부하가 있으면 표시합니다. 서징을 계산한 "
         "것은 아닙니다", NOTE)
    for r in range(6, 11):
        ws[f"B{r}"].alignment = Alignment(horizontal="right")
    amber = PatternFill("solid", bgColor="FFE699")
    ws.conditional_formatting.add(f"B{flow}:E{flow}", FormulaRule(
        formula=[f"B{flow}<0.5"], fill=amber))
    ws.conditional_formatting.add("B10", FormulaRule(
        formula=['B10="확인 필요"'], fill=amber))

    _chart(ws, where)
    ws.freeze_panes = "A5"
    ws.sheet_view.showGridLines = False
    ws.print_area = "A1:T47"
    ws.page_setup.orientation = "landscape"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ax.sheet_state = "hidden"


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
