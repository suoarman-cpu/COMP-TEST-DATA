"""냉매교체 시트 — R134a 를 기준으로 냉매를 바꾸면 어떻게 되는지 보여 준다.

운전조건과 효율은 [계산] 시트 값을 쓴다. 냉매마다 사이클을 한 열씩 푼다.
같은 압축기 계산은 turbochiller/retrofit.py 와 같은 가정이다.
  - 회전수가 같으면 흡입 체적유량과 단위질량당 일이 같다
  - 회전수를 바꾸면 유량은 회전수에, 일은 회전수의 제곱에 비례한다
  - 효율은 냉매와 회전수에 따라 바뀌지 않는다
"""

from __future__ import annotations

import re
from contextlib import contextmanager

from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from turbochiller.cycle import KW_PER_RT

from . import build_workbook as bw
from .build_workbook import BLACK, FONT, NOTE, S_CALC, S_CONF, _put

S_SWAP, S_SAUX = "냉매교체", "냉매교체_뒷계산"
BASE = "R134a"
BOLD = Font(name=FONT, size=10, bold=True)
HEADBAR = PatternFill("solid", fgColor="44546A")
SUBBAR = PatternFill("solid", fgColor="E7E6E6")


@contextmanager
def _fluid(cells: dict[str, str]):
    """조회 수식이 [계산]의 냉매 대신 이 열의 냉매 표를 보게 한다."""
    keep = {k: getattr(bw, k) for k in cells}
    try:
        for k, v in cells.items():
            setattr(bw, k, v)
        yield
    finally:
        for k, v in keep.items():
            setattr(bw, k, v)


def add_retrofit(wb, lk, tabs) -> None:
    names = [t.refrigerant for t in tabs]
    names = [BASE] + [n for n in names if n != BASE]
    ws = wb.create_sheet(S_SWAP, 1)
    ax = wb.create_sheet(S_SAUX)
    cols = [get_column_letter(2 + i) for i in range(len(names))]
    ax.column_dimensions["A"].width = 30
    for col in cols:
        ax.column_dimensions[col].width = 16
    c = f"'{S_CALC}'!"
    where: dict[str, int] = {}
    _put(ax, "A1", "냉매교체 뒷계산 — 고치지 마세요", Font(name=FONT, size=12, bold=True))

    def at(key: str, k: int) -> str:
        return f"'{S_SAUX}'!${cols[k]}${where[key]}"

    n = 2

    def aux(key: str, label: str, formula, fmt: str = "0.0000") -> None:
        nonlocal n
        _put(ax, f"A{n}", label)
        where[key] = n
        for k, col in enumerate(cols):
            f = formula(k) if callable(formula) else formula
            if isinstance(f, str):
                f = re.sub(r"\[([^\]]+)\]", lambda m: at(m.group(1), k), f)
            _put(ax, f"{col}{n}", f, BLACK, fmt)
        n += 1

    aux("name", "냉매", lambda k: names[k], "@")
    last = 3 + len(tabs)
    for key, letter in (("s0", "B"), ("s1_", "C"), ("off", "D"), ("num", "E")):
        aux(key, f"표 위치 {key}", f"=INDEX('{S_CONF}'!${letter}$4:${letter}${last},"
            f"MATCH([name],'{S_CONF}'!$A$4:$A${last},0))", "0")

    def cells(k: int) -> dict[str, str]:
        return {"SAT_START": at("s0", k), "SAT_END": at("s1_", k),
                "COL_OFF": at("off", k), "N_COLS": at("num", k)}

    def look(fn):
        out = []
        for k in range(len(names)):
            with _fluid(cells(k)):
                out.append(fn(k))
        if isinstance(out[0], tuple):
            return [lambda k, j=j: "=" + out[k][j] for j in range(len(out[0]))]
        return lambda k: "=" + out[k]

    tag = [f"교체 {x} " for x in names]
    aux("te", "증발온도", f"={c}$B$30")
    aux("tc", "응축온도", f"={c}$B$31")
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
    aux("w1", "1단 실제 헤드", f"=([h2s]-[h1])/{c}$B$25")
    aux("x", "이코노마이저 유량비", "=([h5]-[h7])/([hg]-[h5])")
    aux("h3", "h3", "=([h1]+[w1]+[x]*[hg])/(1+[x])")
    s3 = look(lambda k: lk.temp_from_enthalpy(tag[k] + "상태3", at("h3", k),
                                              at("pm", k)))
    aux("s3", "s3", s3[1], "0.00000")
    aux("h4s", "h4s", look(lambda k: lk.from_entropy(tag[k] + "h4s 등엔트로피",
                                                     at("s3", k), at("pc", k))))
    aux("w2", "2단 실제 헤드", f"=([h4s]-[h3])/{c}$B$26")
    aux("work", "두 단 일 합", "=[w1]+[w2]")
    aux("per", "1단 1 kg/s 당 입력전력", f"=([w1]+(1+[x])*[w2])/{c}$B$27")

    # (1) 같은 용량
    aux("m_a", "같은 용량: 1단 유량", f"={c}$B$32/([h9]-[h7])")
    aux("p_a", "같은 용량: 소비전력", "=[m_a]*[per]", "0.0")
    aux("cop_a", "같은 용량: COP", f"={c}$B$32/[p_a]", "0.000")
    aux("v_a", "같은 용량: 흡입 체적유량", "=[m_a]/[d1]*3600", "0.0")
    # (2) 기준 냉매 압축기, 같은 회전수
    aux("m_b", "같은 압축기: 1단 유량", lambda k: f"=[d1]*{at('v_a', 0)}/3600")
    aux("rt_b", "같은 압축기: RT", f"=[m_b]*([h9]-[h7])/{KW_PER_RT}", "0.0")
    aux("p_b", "같은 압축기: 소비전력", "=[m_b]*[per]", "0.0")
    aux("marg", "헤드 여유", lambda k: f"={at('work', 0)}/[work]-1", "0.0%")
    # (3) 회전수를 맞춘다
    aux("spd", "필요 회전수 비", lambda k: f"=SQRT([work]/{at('work', 0)})", "0.0%")
    aux("rt_c", "회전수 맞춤: RT", "=[rt_b]*[spd]", "0.0")
    aux("p_c", "회전수 맞춤: 소비전력", "=[p_b]*[spd]", "0.0")
    ax.sheet_state = "hidden"

    # ------------------------------------------------ 보이는 시트
    for col, w in zip("ABCDEFG", (18, 16, 16, 16, 18, 16, 16)):
        ws.column_dimensions[col].width = w
    _put(ws, "A1", f"냉매를 바꾸면 — 기준 {BASE}", Font(name=FONT, size=16, bold=True))
    _put(ws, "A2", "운전조건과 효율은 [계산] 시트 값입니다. 효율은 냉매가 바뀌어도 "
         "같다고 가정합니다", Font(name=FONT, size=9, bold=True, color="C00000"))
    _put(ws, "A3", f'="냉각 방식 "&{c}B5&" · 증발 "&TEXT({c}B30,"0.0")&" °C · 응축 "'
         f'&TEXT({c}B31,"0.0")&" °C · 기준 용량 "&TEXT({c}B16,"0")&" RT"', BOLD)

    def table(r: int, title: str, heads, rows) -> None:
        for i in range(1, 8):
            ws.cell(row=r, column=i).fill = HEADBAR
        _put(ws, f"A{r}", f"■ {title}",
             Font(name=FONT, size=11, bold=True, color="FFFFFF"))
        for col, t in zip("ABCDEFG", ("냉매",) + heads):
            _put(ws, f"{col}{r + 1}", t, Font(name=FONT, size=9, bold=True),
                 None, SUBBAR)
            ws[f"{col}{r + 1}"].alignment = Alignment(horizontal="center",
                                                      wrap_text=True)
        for k in range(len(names)):
            line = r + 2 + k
            _put(ws, f"A{line}", names[k], BOLD if k == 0 else BLACK)
            for col, (f, fmt) in zip("BCDEFG", rows):
                text = re.sub(r"\[([^\]]+)\]", lambda m: at(m.group(1), k), f)
                text = text.replace("{r}", str(line)).replace("{base}", str(r + 2))
                _put(ws, f"{col}{line}", text, BOLD if k == 0 else BLACK, fmt)
                ws[f"{col}{line}"].alignment = Alignment(horizontal="right")

    table(5, "① 용량이 같을 때 — 냉매마다 압축기를 새로 맞춘 경우",
          ("소비전력 [kW]", f"{BASE} 대비", "COP", "흡입 체적유량 [m³/h]",
           "증발압력 [kPa]", "응축압력 [kPa]"),
          [("=[p_a]", "0.0"), ("=B{r}/B{base}-1", "+0.0%;-0.0%;0.0%"),
           ("=[cop_a]", "0.000"), ("=[v_a]", "0.0"), ("=[pe]", "0.0"),
           ("=[pc]", "0.0")])
    table(13, f"② {BASE} 압축기에 냉매만 바꿀 때 — 회전수 그대로",
          ("냉동능력 [RT]", "소비전력 [kW]", f"{BASE} 전력 대비", "헤드 여유", "판정"),
          [('=IF([marg]<-0.005,"-",[rt_b])', "0.0"),
           ('=IF([marg]<-0.005,"-",[p_b])', "0.0"),
           ('=IF(ISNUMBER(C{r}),C{r}/C{base}-1,"-")', "+0.0%;-0.0%;0.0%"),
           ("=[marg]", "+0.0%;-0.0%;0.0%"),
           ('=IF([marg]<-0.005,"응축압력 못 만듦",IF([marg]>0.005,"가능 (회전수 낮출 여지)","가능"))',
            "@")])
    table(21, f"③ 같은 압축기에서 회전수를 맞출 때",
          ("회전수 비", "냉동능력 [RT]", "소비전력 [kW]", f"{BASE} 전력 대비"),
          [("=[spd]", "0.0%"), ("=[rt_c]", "0.0"), ("=[p_c]", "0.0"),
           ("=D{r}/D{base}-1", "+0.0%;-0.0%;0.0%")])
    notes = (
        "② 회전수가 같으면 흡입 체적유량과 단위질량당 일이 같다고 봅니다. "
        "헤드가 모자라면 그 응축온도에 도달하지 못합니다",
        "③ 유량은 회전수에, 일은 회전수의 제곱에 비례한다고 본 값입니다. "
        "실제 성능곡선, 마하수, 모터 용량은 따로 확인해야 합니다",
    )
    for i, t in enumerate(notes):
        _put(ws, f"A{29 + i}", t, NOTE)
    ws.conditional_formatting.add("F15:F19", FormulaRule(
        formula=['F15="응축압력 못 만듦"'],
        fill=PatternFill("solid", bgColor="FFD9D9")))
    ws.sheet_view.showGridLines = False
    ws.print_area = "A1:G30"
    ws.page_setup.orientation = "landscape"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
