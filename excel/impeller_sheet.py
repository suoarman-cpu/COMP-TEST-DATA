"""임펠러 시트 — 사이클 계산서 위에 얹는 1차원 기본설계.

계산식은 turbochiller/impeller.py 와 같다. 엑셀은 반복 계산(순환 참조)을
쓰지 않고, 출구 밀도를 맞추는 반복을 숨은 시트에 네 번 펼쳐 놓는다.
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

from turbochiller.impeller import VAPOR_VISCOSITY

from .build_workbook import (BLACK, BLUE, BOX, FONT, INPUT_FILL, NOTE, S_CALC,
                             SR, Lookup, _grid_sheet, _put, bilinear,
                             tidy_titles)
from .version import IMPELLER_CHANGELOG, IMPELLER_REVISION, impeller_label

S_IMP, S_ITER, S_A, S_DRAW = "임펠러", "임펠러_반복", "물성_음속", "임펠러_그림"

#: 출구 밀도를 맞추는 반복 횟수
N_ITER = 4

#: 그림에 그릴 최대 깃 수, 깃 하나를 이루는 점
MAX_BLADES, BLADE_PTS = 30, 6

HEADBAR = PatternFill("solid", fgColor="44546A")
SUBBAR = PatternFill("solid", fgColor="E7E6E6")


class Sheet:
    """줄 이름으로 칸을 찾는 얇은 도우미.

    수식 안의 [이름] 을 그 단의 칸 주소로 바꿔 준다. 줄 번호를 손으로
    세지 않아도 되고, 줄을 끼워 넣어도 수식이 안 깨진다.
    """

    def __init__(self, ws):
        self.ws = ws
        self.addr: dict[str, tuple[str, str]] = {}
        self.todo: list[tuple[object, str, str, int, object]] = []

    def name(self, key: str, row: int, cols: str = "BC", ws=None) -> None:
        title = (ws or self.ws).title
        self.addr[key] = tuple(f"'{title}'!${c}${row}" for c in
                               (cols if len(cols) == 2 else cols * 2))

    def put(self, cell: str, formula: str, stage: int, fmt: str,
            font=BLACK, ws=None) -> None:
        self.todo.append((ws or self.ws, cell, formula, stage, (fmt, font)))

    def flush(self) -> None:
        for ws, cell, formula, stage, (fmt, font) in self.todo:
            text = re.sub(r"\[([^\]]+)\]",
                          lambda m: self.addr[m.group(1)][stage], formula)
            c = ws[cell]
            c.value = text
            c.font = font
            c.number_format = fmt


def _bar(ws, row: int, title: str, last: str = "I") -> None:
    for i in range(1, ord(last) - 63):
        ws.cell(row=row, column=i).fill = HEADBAR
    ws.cell(row=row, column=1, value=f"■ {title}").font = Font(
        name=FONT, size=11, bold=True, color="FFFFFF")


def _heads(ws, row: int, texts: dict[str, str]) -> None:
    for col, t in texts.items():
        c = ws[f"{col}{row}"]
        c.value, c.fill = t, SUBBAR
        c.font = Font(name=FONT, size=9, bold=True)
        c.alignment = Alignment(horizontal="center")


def _sound(lk: Lookup, name: str, t_ref: str, p_ref: str) -> str:
    """음속 조회. 온도·압력으로 표에서 찾는다."""
    lk.superheated(name, t_ref, p_ref)
    r = lk.row - 1
    lk.ws[f"L{r}"] = bilinear(S_A, f"E{r}", f"C{r}", f"F{r}", f"G{r}",
                              lk.n_row, lk.total_cols)
    lk.ws[f"L{r}"].font = BLACK
    lk.ws[f"L{r}"].number_format = "0.00"
    return f"'{lk.ws.title}'!L{r}"


def _density(lk: Lookup, name: str, h_ref: str, p_ref: str) -> tuple[str, str]:
    """엔탈피·압력으로 (온도, 밀도) 를 찾는다."""
    t, _s = lk.temp_from_enthalpy(name, h_ref, p_ref)
    return t, t.replace("!H", "!J")


def add_impeller(wb, lk: Lookup, tabs) -> Sheet:
    """임펠러 시트와 그 뒷계산 시트를 붙인다. 줄 이름표를 돌려준다."""
    _grid_sheet(wb, S_A, tabs, lambda t: t.sound, "음속 [m/s]")
    ws = wb.create_sheet(S_IMP, 1)
    it = wb.create_sheet(S_ITER)
    dr = wb.create_sheet(S_DRAW)
    sh = Sheet(ws)
    for col, w in zip("ABCDEFGHI", (25, 13, 13, 9, 46, 11, 11, 11, 11)):
        ws.column_dimensions[col].width = w
    ws["A1"] = "터보압축기 임펠러 기본설계"
    ws["A1"].font = Font(name=FONT, size=16, bold=True)
    _put(ws, "E1", impeller_label(), Font(name=FONT, size=11, bold=True,
                                          color="1F3864"))
    _put(ws, "E2", next(c for n, _d, c in IMPELLER_CHANGELOG
                        if n == IMPELLER_REVISION), NOTE)
    _put(ws, "A2", "파란 칸만 고치세요. 비워 두면 추천값으로 계산합니다", NOTE)
    _put(ws, "A3", "냉매·용량·온도 조건은 [계산] 시트에서 바꿉니다", NOTE)
    _put(ws, "A4", "='계산'!B4&\"  ·  \"&TEXT('계산'!B16,\"0\")&\" RT  ·  증발 \"&"
         "TEXT('계산'!B30,\"0.0\")&\" °C  ·  응축 \"&TEXT('계산'!B31,\"0.0\")&\" °C\"",
         Font(name=FONT, size=11, bold=True, color="1F3864"))

    # ------------------------------------------------ 결과 한눈에
    _bar(ws, 6, "결과")
    _heads(ws, 7, {"A": "", "B": "1단", "C": "2단", "D": "단위", "E": "뜻"})
    big = Font(name=FONT, size=12, bold=True, color="1F3864")
    top = [
        ("회전수", "=[rpm]", "rpm", "한 축이라 두 단이 같습니다", "#,##0"),
        ("임펠러 외경", "=[d2]", "mm", "", "0.0"),
        ("출구 폭", "=[b2]", "mm", "", "0.00"),
        ("흡입구 지름", "=[d1s]", "mm", "", "0.0"),
        ("주속 U2", "=[u2]", "m/s", "임펠러 바깥 둘레의 속도", "0.0"),
        ("헤드 달성률", "=[ratio]", "%",
         "100 % 보다 작으면 필요한 압력까지 못 올립니다", "0.0%"),
        ("판정", '=[verdict]', "", "아래 ■ 검토 에서 범위를 벗어난 항목 수", "@"),
    ]
    for i, (n, f, u, d, fmt) in enumerate(top):
        r = 8 + i
        _put(ws, f"A{r}", n, Font(name=FONT, size=10, bold=True))
        for k, col in enumerate("BC"):
            sh.put(f"{col}{r}", f, k, fmt, big)
            ws[f"{col}{r}"].alignment = Alignment(horizontal="right")
        _put(ws, f"D{r}", u if u != "%" else "", NOTE)
        _put(ws, f"E{r}", d, NOTE)

    # ------------------------------------------------ 치수 지정
    _bar(ws, 16, "치수 지정 — 비워 두면 추천값을 씁니다")
    _heads(ws, 17, {"A": "", "B": "1단 지정", "C": "2단 지정", "D": "단위",
                    "E": "설명", "F": "1단 추천", "G": "2단 추천",
                    "H": "1단 사용", "I": "2단 사용"})
    dims = [
        ("rpm", "회전수", "rpm", "한 칸만 넣으세요. 추천은 두 단 비속도의 절충", "#,##0",
         "=ROUND(60/2/PI()*SQRT([n_ideal]*[n_other]),-2)"),
        ("d2", "임펠러 외경 D2", "mm", "추천 = 필요한 헤드를 내는 크기", "0.0",
         "=2000*[u2_rec]/[omega]"),
        ("b2", "출구 폭 b2", "mm", "추천 = 위 외경에서 헤드가 딱 맞는 폭", "0.00",
         "=1000*[m]/([rho_t]*[phi_t]*[u2]*(1-[blk2])*PI()*[d2]/1000)"),
        ("d1s", "흡입구 지름 D1s", "mm", "추천 = 깃 끝 상대속도가 최소인 지름", "0.0",
         "=2000*IF([dh#in]=\"\",([kk]/(1-[hub])^2)^(1/6),"
         "SQRT(([dh#in]/2000)^2+[kk]^(1/3)))"),
        ("dh", "허브 지름 Dh", "mm", "축이 지나가는 안쪽 지름", "0.0",
         "=[hubr]*[d1s]"),
        ("beta", "출구 깃각 (후곡)", "°", "반경 방향 기준. 접선 기준은 90 − 이 값 [N2]",
         "0.0", "=30"),
        ("z", "깃 수", "개", "출구에서 센 수. 스플리터 포함 [N2]", "0", "=18"),
    ]
    for i, (key, n, u, d, fmt, rec) in enumerate(dims):
        r = 18 + i
        _put(ws, f"A{r}", n, Font(name=FONT, size=10, bold=True))
        _put(ws, f"D{r}", u, NOTE)
        _put(ws, f"E{r}", d, NOTE)
        single = key == "rpm"
        for k, (ci, cr, cu) in enumerate((("B", "F", "H"), ("C", "G", "I"))):
            sh.put(f"{cr}{r}", rec, 0 if single else k, fmt, NOTE)
            src = f"B{r}" if single else f"{ci}{r}"
            sh.put(f"{cu}{r}", f'=IF({src}="",{cr}{r},{src})', k, fmt,
                   Font(name=FONT, size=10, bold=True))
            if not (single and k):
                _put(ws, f"{ci}{r}", None, BLUE, fmt, INPUT_FILL)
                ws[f"{ci}{r}"].border = BOX
        sh.name(key, r, "HI")
        sh.name(key + "#in", r, "BB" if single else "BC")
        sh.name(key + "#rec", r, "FG")

    # ------------------------------------------------ 설계 가정
    _bar(ws, 26, "설계 가정 — 실제 기계 자료가 있으면 바꾸세요")
    _heads(ws, 27, {"A": "", "B": "1단", "C": "2단", "D": "단위", "E": "설명"})
    assume = [
        ("ns_t", "목표 비속도", 0.70, "-", "회전수 추천에 씁니다 [N1]", "0.00"),
        ("al2_t", "목표 출구 흐름각 α2", 70, "°",
         "외경 추천에 씁니다. 70° 를 넘으면 운전범위가 줍니다 [N2]", "0"),
        ("par", "외부손실", 0.04, "-", "원판마찰·재순환. 아래 NASA 식 값과 견주세요 [N1]",
         "0.0%"),
        ("chi", "임펠러 손실 몫", 0.50, "-", "단 손실 중 임펠러 안에서 생기는 비율 [N2]",
         "0%"),
        ("hubr", "허브비 Dh/D1s", 0.30, "-", "허브 지름을 비웠을 때 씁니다 [N1]", "0.00"),
        ("blk1", "입구 막힘", 0.02, "-", "깃 두께·경계층이 막는 면적 [N4]", "0%"),
        ("blk2", "출구 막힘", 0.10, "-", "깃 두께·경계층이 막는 면적 [N3]", "0%"),
    ]
    for i, (key, n, v, u, d, fmt) in enumerate(assume):
        r = 28 + i
        _put(ws, f"A{r}", n)
        for col in "BC":
            _put(ws, f"{col}{r}", v, BLUE, fmt, INPUT_FILL)
        _put(ws, f"D{r}", u, NOTE)
        _put(ws, f"E{r}", d, NOTE)
        sh.name(key, r)

    # ------------------------------------------------ 요구 조건
    _bar(ws, 36, "사이클이 요구하는 것 ([계산] 시트에서 자동)")
    _heads(ws, 37, {"A": "", "B": "1단", "C": "2단", "D": "단위", "E": "설명"})
    st = f"'{S_CALC}'!"
    s_in = (SR[1], SR[3])
    row = 38

    def line(key, label, forms, unit, desc, fmt="0.000", where=ws):
        nonlocal row
        _put(where, f"A{row}", label)
        _put(where, f"D{row}", unit, NOTE)
        _put(where, f"E{row}", desc, NOTE)
        pair = forms if isinstance(forms, tuple) else (forms, forms)
        for k, col in enumerate("BC"):
            sh.put(f"{col}{row}", pair[k], k, fmt, BLACK, where)
        sh.name(key, row, ws=where)
        row += 1

    line("m", "질량유량", (f"={st}B65", f"={st}B66"), "kg/s", "")
    line("t0", "흡입 온도", tuple(f"={st}C{r}" for r in s_in), "°C", "", "0.00")
    line("p0", "흡입 압력", tuple(f"={st}D{r}" for r in s_in), "kPa", "", "0.0")
    line("h0", "흡입 엔탈피", tuple(f"={st}E{r}" for r in s_in), "kJ/kg", "")
    line("pout", "토출 압력", (f"={st}B35", f"={st}B34"), "kPa", "", "0.0")
    line("his", "단열 헤드", (f"={st}B53", f"={st}B59"), "kJ/kg",
         "손실이 없을 때 필요한 일")
    line("w", "실제 헤드", (f"={st}B54", f"={st}B60"), "kJ/kg",
         "단열 헤드 ÷ 단열효율. 임펠러가 실제로 해야 하는 일")
    line("eta", "단열효율", (f"={st}B25", f"={st}B26"), "-", "", "0.00")
    rho0 = [lk.superheated(f"{k + 1}단 흡입 밀도", sh.addr["t0"][k],
                           sh.addr["p0"][k])[2] for k in (0, 1)]
    line("r0", "흡입 밀도", tuple(f"={x}" for x in rho0), "kg/m³", "", "0.00")
    snd = [_sound(lk, f"{k + 1}단 흡입 음속", sh.addr["t0"][k],
                  sh.addr["p0"][k]) for k in (0, 1)]
    line("a0", "흡입 음속", tuple(f"={x}" for x in snd), "m/s", "", "0.0")
    line("q", "흡입 체적유량", "=[m]/[r0]", "m³/s", "", "0.0000")

    # ------------------------------------------------ 속도삼각형
    row += 1
    _bar(ws, row, "속도와 압력")
    _heads(ws, row + 1, {"A": "", "B": "1단", "C": "2단", "D": "단위", "E": "설명"})
    row += 2
    line("omega", "각속도", "=[rpm]*2*PI()/60", "rad/s", "", "0.0")
    line("u2", "출구 주속 U2", "=[omega]*[d2]/2000", "m/s", "", "0.0")
    line("slip", "미끄럼 계수", "=1-SQRT(COS(RADIANS([beta])))/[z]^0.7", "-",
         "흐름이 깃보다 처지는 정도 (비스너 식) [N1]", "0.000")
    line("cm2", "출구 반경속도 Cm2", f"=[it_cm{N_ITER}]", "m/s", "", "0.0")
    line("ct2", "출구 선회속도 Cθ2", f"=[it_ct{N_ITER}]", "m/s",
         "이 값 × U2 가 임펠러가 하는 일입니다", "0.0")
    line("c2", "출구 절대속도 C2", "=SQRT([cm2]^2+[ct2]^2)", "m/s", "", "0.0")
    line("w2", "출구 상대속도 W2", "=SQRT([cm2]^2+([u2]-[ct2])^2)", "m/s", "", "0.0")
    line("wa", "달성 헤드", "=(1+[par])*[u2]*[ct2]/1000", "kJ/kg",
         "이 치수와 회전수가 하는 일")
    line("p2", "임펠러 출구 정압", f"=[it_p{N_ITER}]", "kPa",
         "나머지는 디퓨저가 속도를 줄여 올립니다", "0.0")
    line("rho2", "임펠러 출구 밀도", f"=[it_r{N_ITER}]", "kg/m³", "", "0.00")
    line("cm1", "입구 축속도 Cm1", f"=[in_c{N_ITER}]", "m/s", "", "0.0")
    line("u1s", "흡입구 끝 주속", "=[omega]*[d1s]/2000", "m/s", "", "0.0")
    line("w1s", "흡입구 끝 상대속도 W1s", "=SQRT([cm1]^2+[u1s]^2)", "m/s", "", "0.0")
    line("b1s", "입구 흐름각 (끝)", "=DEGREES(ATAN([u1s]/[cm1]))", "°",
         "축 방향 기준. 입구 깃각을 이 근처로 잡습니다", "0.0")
    line("b1h", "입구 흐름각 (허브)", "=DEGREES(ATAN([omega]*[dh]/2000/[cm1]))",
         "°", "축 방향 기준", "0.0")
    line("phi2", "출구 유량계수 Cm2/U2", "=[cm2]/[u2]", "-", "", "0.00")
    line("dfac", "확산계수", "=0.3+0.75*[ct2]/[u2]/([w1s]/[u2]*([z]/PI()*"
         "(1-[d1s]/[d2])+2*[d1s]/[d2]))", "-", "NASA 식 B28 [N1]", "0.00")
    line("ext", "외부손실 (NASA 식)",
         "=(0.02*SQRT([ct2]/[cm2])*[dfac]^2*[u2]^2+0.01356*[rho2]"
         f"/([m]*([m]/({VAPOR_VISCOSITY}*[d1s]/1000))^0.2)*[u2]^3*([d2]/1000)^2)"
         "/([u2]*[ct2])", "-",
         "위에 넣은 외부손실과 1%p 넘게 다르면 이 값으로 바꾸세요 [N1]", "0.0%")
    line("power", "축동력", "=[m]*[wa]", "kW", "달성 헤드 기준", "0.0")

    # ------------------------------------------------ 검토
    row += 1
    _bar(ws, row, "검토 — NASA 보고서의 설계 범위와 비교")
    _heads(ws, row + 1, {"A": "", "B": "1단", "C": "2단", "D": "단위", "E": "벗어나면",
                         "F": "1단 판정", "G": "2단 판정", "H": "하한", "I": "상한"})
    row += 2
    checks = [
        ("ratio", "헤드 달성률", "=[wa]/[w]", "낮으면 압력이 모자랍니다. 외경이나 회전수를 키우세요",
         "0.0%", 0.995, 1.10),
        ("ns", "비속도", "=[omega]*SQRT([q])/([his]*1000)^0.75",
         "낮으면 폭이 좁아 마찰이 큽니다. 이 구간이 고효율 [N1]", "0.00", 0.50, 0.95),
        ("mu", "주속 마하수 U2/음속", "=[u2]/[a0]", "높으면 충격파로 운전범위가 좁아집니다 [N2]",
         "0.00", 0.00, 1.50),
        ("m1", "흡입구 상대 마하수", "=[w1s]/[a0]", "높으면 충격파와 초킹이 생깁니다 [N2]",
         "0.00", 0.00, 0.90),
        ("m2", "출구 절대 마하수", "=[c2]/[a2]", "높으면 디퓨저 손실이 큽니다 [N2]", "0.00",
         0.00, 1.00),
        ("dif", "감속비 W1s/W2", "=[w1s]/[w2]", "높으면 임펠러 안에서 흐름이 떨어집니다 [N2]",
         "0.00", 0.00, 1.65),
        ("al2", "출구 흐름각 α2", "=DEGREES(ATAN([ct2]/[cm2]))",
         "높으면 디퓨저 안에서 길게 돌아 불안정합니다 [N1][N2]", "0.0", 55, 75),
        ("rb", "폭비 b2/D2", "=[b2]/[d2]", "낮으면 틈새 누설과 마찰 비중이 큽니다 [N1]", "0.000",
         0.015, 0.08),
        ("rd", "흡입구비 D1s/D2", "=[d1s]/[d2]", "높으면 깃이 짧아 급하게 꺾입니다 [N1]",
         "0.00", 0.30, 0.70),
    ]
    first = row
    for key, n, f, d, fmt, lo, hi in checks:
        line(key, n, f, "", d, fmt)
        r = row - 1
        for col, v in (("H", lo), ("I", hi)):
            _put(ws, f"{col}{r}", v, BLUE, fmt, INPUT_FILL)
        for src, dst in (("B", "F"), ("C", "G")):
            ws[f"{dst}{r}"] = (f'=IF({src}{r}<H{r},"낮음",'
                               f'IF({src}{r}>I{r},"높음","적정"))')
            ws[f"{dst}{r}"].font = Font(name=FONT, size=10, bold=True)
            ws[f"{dst}{r}"].alignment = Alignment(horizontal="center")
    last = row - 1
    line("verdict", "벗어난 항목", tuple(
        f'=IF(COUNTIF({c}{first}:{c}{last},"적정")={last - first + 1},"모두 적정",'
        f'"확인 "&({last - first + 1}-COUNTIF({c}{first}:{c}{last},"적정"))&"건")'
        for c in "FG"), "", "", "@")
    line("rpm_fix", "이 외경에 맞는 회전수", "=[rpm]*SQRT([w]/[wa])", "rpm",
         "외경을 그대로 둘 때 헤드가 맞는 대략의 회전수", "#,##0")
    line("d2_fix", "이 회전수에 맞는 외경", "=[d2#rec]", "mm",
         "회전수를 그대로 둘 때 추천 외경", "0.0")
    good, bad = "C6EFCE", "FFD9D9"
    for rng, top_row in ((f"F{first}:G{last}", first), ("B14:C14", 14)):
        c0 = rng[0]
        ws.conditional_formatting.add(rng, FormulaRule(
            formula=[f'ISNUMBER(SEARCH("적정",{c0}{top_row}))'],
            fill=PatternFill("solid", bgColor=good)))
        ws.conditional_formatting.add(rng, FormulaRule(
            formula=[f'NOT(ISNUMBER(SEARCH("적정",{c0}{top_row})))'],
            fill=PatternFill("solid", bgColor=bad)))
    ws.conditional_formatting.add("B13:C13", FormulaRule(
        formula=["B13<0.995"], fill=PatternFill("solid", bgColor=bad)))
    end_row = row - 1

    # ------------------------------------------------ 뒷계산 (숨은 시트)
    _put(it, "A1", "임펠러 뒷계산 — 고치지 마세요", Font(name=FONT, size=12, bold=True))
    it.column_dimensions["A"].width = 34
    it.column_dimensions["E"].width = 50
    row = 3

    def aux(key, label, f, unit="", desc="", fmt="0.0000"):
        line(key, label, f, unit, desc, fmt, it)

    aux("n_ideal", "그 단만 볼 때 좋은 각속도", "=[ns_t]*([his]*1000)^0.75/SQRT([q])",
        "rad/s")
    aux("n_other", "다른 단의 값", (
        f"='{S_ITER}'!C{row - 1}", f"='{S_ITER}'!B{row - 1}"), "rad/s",
        "축이 하나라 둘을 절충합니다")
    aux("hub", "허브비 제곱", "=[hubr]^2")
    aux("kk", "흡입구 추천용", "=2*([q]/(PI()*[omega]*(1-[blk1])))^2", fmt="0.000E+00")
    aux("phi_d", "목표 흐름각이 되는 Cm2/U2",
        "=[slip]/(TAN(RADIANS([al2_t]))+TAN(RADIANS([beta])))")
    aux("u2_rec", "추천 주속",
        "=SQRT([w]*1000/((1+[par])*([slip]-[phi_d]*TAN(RADIANS([beta])))))", "m/s")
    # 등엔트로피선 위에서 ln(P) 를 엔탈피의 3차식으로 잇는다. 양 끝의 값과
    # 기울기(d lnP / dh = ρ/P)를 실제 물성으로 맞춘다. 압축 지수 k 로 푸는
    # 흔한 식은 k 가 1 근처인 냉매에서 0 으로 나누게 돼 못 쓴다.
    aux("h2s", "토출 등엔트로피 엔탈피", "=[h0]+[his]", "kJ/kg")
    ex = [_density(lk, f"{k + 1}단 토출 등엔트로피 밀도", sh.addr["h2s"][k],
                   sh.addr["pout"][k])[1] for k in (0, 1)]
    aux("r2s", "토출 등엔트로피 밀도", tuple(f"={x}" for x in ex), "kg/m³")
    aux("lnp", "ln(토출압/흡입압)", "=LN([pout]/[p0])")
    aux("m0", "흡입점 기울기", "=[r0]/[p0]*[his]")
    aux("m1p", "토출점 기울기", "=[r2s]/[pout]*[his]")

    def exit_rows(tag: str, cm: str) -> None:
        """출구 반경속도 하나에 대해 선회속도·정압·밀도를 구한다."""
        aux(f"it_cm{tag}", f"[{tag}] Cm2", cm, "m/s")
        aux(f"it_ct{tag}", f"[{tag}] Cθ2",
            f"=MAX(0,[slip]*[u2]-[it_cm{tag}]*TAN(RADIANS([beta])))", "m/s")
        aux(f"it_w{tag}", f"[{tag}] 일", f"=(1+[par])*[u2]*[it_ct{tag}]/1000",
            "kJ/kg")
        aux(f"it_h{tag}", f"[{tag}] 출구 정엔탈피",
            f"=[h0]+[it_w{tag}]-([it_cm{tag}]^2+[it_ct{tag}]^2)/2000", "kJ/kg")
        aux(f"it_x{tag}", f"[{tag}] 등엔트로피 헤드 비율",
            f"=MIN(1.3,MAX(0,([it_h{tag}]-[chi]*(1-[eta])*[it_w{tag}]-[h0])"
            "/[his]))", "", "일에서 임펠러 손실을 뺀 만큼 압력으로 바뀐다")
        x = f"[it_x{tag}]"
        aux(f"it_p{tag}", f"[{tag}] 출구 정압",
            f"=[p0]*EXP([lnp]*(3*{x}^2-2*{x}^3)+[m0]*({x}^3-2*{x}^2+{x})"
            f"+[m1p]*({x}^3-{x}^2))", "kPa")
        den = [_density(lk, f"{k + 1}단 임펠러 출구 [{tag}]",
                        sh.addr[f"it_h{tag}"][k], sh.addr[f"it_p{tag}"][k])
               for k in (0, 1)]
        aux(f"it_t{tag}", f"[{tag}] 출구 온도", tuple(f"={d[0]}" for d in den), "°C")
        aux(f"it_r{tag}", f"[{tag}] 출구 밀도", tuple(f"={d[1]}" for d in den),
            "kg/m³")

    aux("phi_t", "출구 폭 추천용 유량계수",
        "=IF([beta]>0.6,MIN(0.5,MAX(0.1,([slip]-[w]*1000/((1+[par])*[u2]^2))"
        "/TAN(RADIANS([beta])))),[phi_d])", "", "헤드가 딱 맞는 Cm2/U2")
    exit_rows("추천", "=[phi_t]*[u2]")
    sh.addr["rho_t"] = sh.addr["it_r추천"]
    for i in range(1, N_ITER + 1):
        prev = "[rho_t]" if i == 1 else f"[it_r{i - 1}]"
        exit_rows(str(i), f"=[m]/({prev}*PI()*[d2]*[b2]*0.000001*(1-[blk2]))")
    a2 = [_sound(lk, f"{k + 1}단 임펠러 출구 음속", sh.addr[f"it_t{N_ITER}"][k],
                 sh.addr[f"it_p{N_ITER}"][k]) for k in (0, 1)]
    aux("a2", "출구 음속", tuple(f"={x}" for x in a2), "m/s")
    for i in range(1, N_ITER + 1):
        # 엑셀은 EXP(-x^2) 를 EXP((-x)^2) 로 읽는다. 0- 를 붙여야 뺄셈이 된다.
        dens = "[r0]" if i == 1 else f"[r0]*EXP(0-[in_c{i - 1}]^2/(2*[a0]^2))"
        aux(f"in_c{i}", f"[{i}] 입구 축속도", f"=[m]/({dens}*PI()/4*([d1s]^2-[dh]^2)"
            "*0.000001*(1-[blk1]))", "m/s")
    sh.flush()

    _draw(ws, dr, sh)
    ws.freeze_panes = "A5"
    ws.sheet_view.showGridLines = False
    ws.print_area = f"A1:V{end_row}"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    for s in (S_ITER, S_A, S_DRAW):
        wb[s].sheet_state = "hidden"
    wb.active = wb.sheetnames.index(S_IMP)
    return sh


# ---------------------------------------------------------------------------
# 그림
# ---------------------------------------------------------------------------

def _line_series(dr, x: int, y: int, n: int, color: str, width: int,
                 title: str, dash: str | None = None) -> Series:
    s = Series(Reference(dr, min_col=y, min_row=3, max_row=2 + n),
               Reference(dr, min_col=x, min_row=3, max_row=2 + n), title=title)
    ln = LineProperties(solidFill=color, w=width)
    if dash:
        ln.prstDash = dash
    s.graphicalProperties.line = ln
    s.marker = Marker(symbol="none")
    s.smooth = False
    return s


def _tag(dr, x: int, y: int, row: int, text: str, pos: str = "r") -> Series:
    s = Series(Reference(dr, min_col=y, min_row=row, max_row=row),
               Reference(dr, min_col=x, min_row=row, max_row=row), title=text)
    s.graphicalProperties.line = LineProperties(noFill=True)
    s.marker = Marker(symbol="none")
    s.smooth = False
    d = DataLabelList()
    d.showSerName = True
    d.showVal = d.showCatName = d.showLegendKey = d.showBubbleSize = False
    d.dLblPos = pos
    s.dLbls = d
    return s


def _draw(ws, dr, sh: Sheet) -> None:
    """임펠러 정면 모식도와 출구 속도삼각형."""
    _put(dr, "A1", "그림용 좌표 — 고치지 마세요", NOTE)
    big = f"MAX({sh.addr['d2'][0]},{sh.addr['d2'][1]})"
    n_circle = 61
    front = ScatterChart()
    front.title = "임펠러 크기 비교 (모식도, 같은 축척)"
    col = 1
    for k in (0, 1):
        a = {key: sh.addr[key][k] for key in ("d2", "d1s", "dh", "beta", "z")}
        cx = 1.1 + 2.3 * k
        for key, color, width in (("d2", "1F3864", 22000), ("d1s", "2E5FA3", 12000),
                                  ("dh", "808080", 12000)):
            for i in range(n_circle):
                ang = f"{i}*2*PI()/{n_circle - 1}"
                dr.cell(3 + i, col, f"={cx}+{a[key]}/{big}*COS({ang})")
                dr.cell(3 + i, col + 1, f"={a[key]}/{big}*SIN({ang})")
            front.series.append(_line_series(dr, col, col + 1, n_circle, color,
                                             width, key))
            col += 2
        # 깃 : 안에서 밖으로 갔다가 같은 길로 돌아와 다음 깃으로 넘어간다.
        # 한 줄로 이어 그리므로 깃 수가 바뀌어도 계열을 늘릴 필요가 없다.
        path = list(range(BLADE_PTS)) + list(range(BLADE_PTS - 2, -1, -1))
        n = 0
        for b in range(MAX_BLADES):
            for j in path:
                # 접선 쪽으로 눕히는 각은 로그 나선으로 그린다 (모식도)
                rr = f"({a['d1s']}*({a['d2']}/{a['d1s']})^({j}/{BLADE_PTS - 1}))"
                th = (f"(MIN({b},{a['z']})*2*PI()/{a['z']}"
                      f"+TAN(RADIANS({a['beta']}))*LN({rr}/{a['d1s']}))")
                dr.cell(3 + n, col, f"={cx}+{rr}/{big}*COS({th})")
                dr.cell(3 + n, col + 1, f"={rr}/{big}*SIN({th})")
                n += 1
        front.series.append(_line_series(dr, col, col + 1, n, "7F9DB9", 9000, "깃"))
        col += 2
        dr.cell(3, col, cx)
        dr.cell(3, col + 1, -1.12)
        front.series.append(_tag(dr, col, col + 1, 3, f"{k + 1}단", "ctr"))
        col += 2
    front.x_axis.scaling.min, front.x_axis.scaling.max = 0, 4.5
    front.y_axis.scaling.min, front.y_axis.scaling.max = -1.25, 1.1
    for ax in (front.x_axis, front.y_axis):
        ax.delete = True
        ax.majorGridlines = None
    front.width, front.height, front.legend = 17, 10, None
    front.visible_cells_only = False
    tidy_titles(front, 1200)
    ws.add_chart(front, "K6")

    tri = ScatterChart()
    tri.title = "출구 속도삼각형 [m/s] (실선 1단, 점선 2단)"
    for k, dash in ((0, None), (1, "dash")):
        u2, ct, cm = (sh.addr[x][k] for x in ("u2", "ct2", "cm2"))
        for (x1, y1, x2, y2), color, name, pos in (
                (("0", "0", ct, cm), "C00000", "C2 절대속도", "t"),
                ((u2, "0", ct, cm), "2E5FA3", "W2 상대속도", "r"),
                (("0", "0", u2, "0"), "1F3864", "U2 주속", "t")):
            for r, x, y in ((3, x1, y1), (4, x2, y2)):
                dr.cell(r, col, f"={x}")
                dr.cell(r, col + 1, f"={y}")
            dr.cell(5, col, f"=(({x1})+({x2}))/2")
            dr.cell(5, col + 1, f"=(({y1})+({y2}))/2")
            tri.series.append(_line_series(dr, col, col + 1, 2, color, 22000,
                                           name, dash))
            if k == 0:
                tri.series.append(_tag(dr, col, col + 1, 5, name, pos))
            col += 2
    tri.x_axis.title, tri.y_axis.title = "원주 방향", "반경 방향"
    tri.x_axis.axPos = "b"
    grid = GraphicalProperties(ln=LineProperties(solidFill="E5E5E5", w=4000))
    for ax in (tri.x_axis, tri.y_axis):
        ax.delete = False
        ax.numFmt = "0"
        ax.scaling.min = 0
        ax.majorGridlines.spPr = grid
    tri.width, tri.height, tri.legend = 17, 8.5, None
    tri.visible_cells_only = False
    tidy_titles(tri, 1200)
    ws.add_chart(tri, "K28")


