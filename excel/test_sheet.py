"""시험비교 시트 — 측정값으로 성능을 거꾸로 구해 설계와 견준다.

계산식은 turbochiller/testdata.py 와 같다.
"""

from __future__ import annotations

from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from turbochiller.cycle import KW_PER_RT
from turbochiller.testdata import WATER_CP, WATER_DENSITY

from .build_workbook import (BLUE, BOX, FONT, INPUT_FILL, NOTE, S_CALC,
                             Lookup, _put, add_ph_chart)
from .chartlines import N_POINTS
from .impeller_sheet import Sheet, _bar, _heads

S_TEST, S_AUX = "시험비교", "시험_뒷계산"

BOLD = Font(name=FONT, size=10, bold=True)
BIG = Font(name=FONT, size=12, bold=True, color="1F3864")

#: 측정값 칸 — (이름표, 이름, 예시값, 단위, 설명, 꼭 필요한가)
MEASURED = [
    ("rpm", "회전수", 18100, "rpm", "임펠러 계수 비교에 씁니다", False),
    ("fw", "냉수 유량", 90.5, "m³/h", "", True),
    ("tw1", "냉수 입구온도", 12.0, "°C", "", True),
    ("tw2", "냉수 출구온도", 7.0, "°C", "", True),
    ("pw", "소비전력", 139.5, "kW", "전력계 값", True),
    ("p1", "1단 흡입 압력", 265.6, "kPa", "", True),
    ("t1", "1단 흡입 온도", 7.0, "°C", "", True),
    ("p2", "1단 토출 압력", 517.6, "kPa", "", True),
    ("t2", "1단 토출 온도", 30.4, "°C", "", True),
    ("p3", "2단 흡입 압력", 517.6, "kPa", "", True),
    ("t3", "2단 흡입 온도", 29.5, "°C", "이코노마이저 증기와 섞인 뒤", True),
    ("p4", "2단 토출 압력", 997.2, "kPa", "", True),
    ("t4", "2단 토출 온도", 55.2, "°C", "", True),
    ("t5", "응축기 출구 액온도", 47.0, "°C", "", True),
    ("t7", "이코노마이저 출구 액온도", 23.3, "°C", "비우면 포화액으로 봅니다", False),
    ("fc", "냉각수 유량", 111.5, "m³/h", "공랭이면 비우세요. 열수지 점검용", False),
    ("tc1", "냉각수 입구온도", 35.0, "°C", "", False),
    ("tc2", "냉각수 출구온도", 40.0, "°C", "", False),
]
M0 = 15                                 # 측정값 첫 줄


def _poly(coef: tuple[float, ...], x: str) -> str:
    """다항식 수식. 첫 항이 양수라 음수 제곱 문제가 생기지 않는다."""
    return "(" + "".join(f"{c:+.12f}".rstrip("0") + (f"*{x}^{k}" if k else "")
                         for k, c in enumerate(coef)).lstrip("+") + ")"


def add_test_sheet(wb, lk: Lookup, imp: Sheet) -> None:
    """시험비교 시트와 그 뒷계산 시트를 붙인다."""
    ws = wb.create_sheet(S_TEST, 2)
    ax = wb.create_sheet(S_AUX)
    sh = Sheet(ws)
    for col, w in zip("ABCDEF", (27, 14, 14, 12, 9, 48)):
        ws.column_dimensions[col].width = w
    ax.column_dimensions["A"].width = 34

    ws["A1"] = "시험 데이터 비교"
    ws["A1"].font = Font(name=FONT, size=16, bold=True)
    _put(ws, "A2", "파란 칸에 측정값을 넣으세요. 지금 들어 있는 값은 "
         "실제 시험이 아니라 예시입니다", Font(name=FONT, size=9, bold=True,
                                       color="C00000"))
    _put(ws, "A3", "냉매와 설계값은 [계산]·[임펠러] 시트에서 가져옵니다", NOTE)

    # ------------------------------------------------ 측정값
    _bar(ws, 12, "측정값", "F")
    _put(ws, "A13", "압력 기준")
    _put(ws, "B13", "절대압", BLUE, None, INPUT_FILL)
    dv = DataValidation(type="list", formula1='"절대압,게이지압"', allow_blank=False)
    ws.add_data_validation(dv)
    dv.add(ws["B13"])
    _put(ws, "F13", "압력계 값이면 게이지압을 고르세요 (대기압을 더합니다)", NOTE)
    _put(ws, "A14", "대기압")
    _put(ws, "B14", 101.3, BLUE, "0.0", INPUT_FILL)
    _put(ws, "E14", "kPa", NOTE)
    for i, (key, name, value, unit, desc, _req) in enumerate(MEASURED):
        r = M0 + i
        _put(ws, f"A{r}", name)
        _put(ws, f"B{r}", value, BLUE, "#,##0" if key == "rpm" else "0.0",
             INPUT_FILL)
        ws[f"B{r}"].border = BOX
        _put(ws, f"E{r}", unit, NOTE)
        _put(ws, f"F{r}", desc, NOTE)
        sh.name(key + "#", r, "BB")
    r = M0 + len(MEASURED)
    for key, name, v, unit, fmt, desc in (
            ("dt", "온도계 오차", 0.2, "K", "0.00",
             "국내 고시의 온도계 불확도 ±0.2 °C [K1]"),
            ("dp", "압력계 오차", 0.005, "", "0.0%",
             "예시값. 읽은 값 기준. 성적서 값을 넣으세요")):
        _put(ws, f"A{r}", name)
        _put(ws, f"B{r}", v, BLUE, fmt, INPUT_FILL)
        ws[f"B{r}"].border = BOX
        _put(ws, f"E{r}", unit, NOTE)
        _put(ws, f"F{r}", desc, NOTE)
        sh.name(key, r, "BB")
        r += 1

    # ------------------------------------------------ 뒷계산 (숨은 시트)
    _put(ax, "A1", "시험 뒷계산 — 고치지 마세요", Font(name=FONT, size=12, bold=True))
    row = 3

    def aux(key: str, label: str, formula: str, fmt: str = "0.0000") -> str:
        nonlocal row
        _put(ax, f"A{row}", label)
        sh.put(f"B{row}", formula, 0, fmt, ws=ax)
        sh.name(key, row, "BB", ax)
        row += 1
        return sh.addr[key][0]

    need = [k for k, *_x, req in MEASURED if req]
    aux("ready", "필요한 값이 다 있나",
        "=AND(" + ",".join(f"ISNUMBER([{k}#])" for k in need) + ")", "@")
    for k in ("p1", "p2", "p3", "p4"):
        aux(k, f"{k} 절대압", f"=[{k}#]+IF('{S_TEST}'!$B$13=\"게이지압\","
            f"'{S_TEST}'!$B$14,0)")
    for k in ("t1", "t2", "t3", "t4", "t5"):
        aux(k, k, f"=[{k}#]")

    def point(tag: str, t: str, p: str):
        h, s, d = lk.superheated(f"시험 {tag}", sh.addr[t][0], sh.addr[p][0])
        aux(f"h_{tag}", f"h {tag}", f"={h}")
        aux(f"s_{tag}", f"s {tag}", f"={s}")
        aux(f"r_{tag}", f"밀도 {tag}", f"={d}")
        aux(f"tp_{tag}", f"{tag} 온도+1K", f"=[{t}]+1")
        hot = lk.superheated(f"시험 {tag} +1K", sh.addr[f"tp_{tag}"][0],
                             sh.addr[p][0])[0]
        aux(f"c_{tag}", f"정압비열 {tag}", f"={hot}-[h_{tag}]")

    for i in "1234":
        point(i, f"t{i}", f"p{i}")
    for a, b, k in (("1", "2", "1"), ("3", "4", "2")):
        hs = lk.from_entropy(f"시험 {k}단 등엔트로피", sh.addr[f"s_{a}"][0],
                             sh.addr[f"p{b}"][0])
        aux(f"ideal{k}", f"{k}단 단열 헤드", f"={hs}-[h_{a}]")
        aux(f"work{k}", f"{k}단 실제 헤드", f"=[h_{b}]-[h_{a}]")
        aux(f"eta{k}", f"{k}단 효율", f"=[ideal{k}]/[work{k}]")
        aux(f"err{k}", f"{k}단 효율 오차",
            f"=SQRT(([dt]/[work{k}])^2*([c_{a}]^2+[c_{b}]^2)"
            f"+([dp]/[ideal{k}])^2*(([p{a}]/[r_{a}])^2+([p{b}]/[r_{b}])^2))")
    for k, p in (("te", "p1"), ("tm", "p3"), ("tc", "p4")):
        aux(k, f"포화온도 {p}", "=" + lk.sat(f"시험 Tsat({p})", 2, 1,
                                          sh.addr[p][0]))
    aux("t7", "이코노마이저 출구 액온도", '=IF([t7#]="",[tm],[t7#])')
    aux("h5", "h5", "=" + lk.subcooled("시험 5", sh.addr["t5"][0],
                                       sh.addr["p4"][0]))
    aux("h7", "h7", "=" + lk.subcooled("시험 7", sh.addr["t7"][0],
                                       sh.addr["p3"][0]))
    aux("hg", "중간압 포화증기", "=" + lk.sat("시험 hg(Tm)", 1, 4,
                                          sh.addr["tm"][0]))
    aux("x", "이코노마이저 유량비", "=([h5]-[h7])/([hg]-[h5])")
    # 물 물성은 AHRI 551/591 식 37·38, 밀도는 입구온도, 비열은 평균온도에서
    aux("twm", "냉수 평균온도", "=([tw1#]+[tw2#])/2")
    aux("qe", "냉동능력", f"=[fw#]/3600*{_poly(WATER_DENSITY, '[tw1#]')}*"
        f"{_poly(WATER_CP, '[twm]')}*([tw1#]-[tw2#])")
    aux("tcm", "냉각수 평균온도", '=IF(COUNT([tc1#],[tc2#])=2,([tc1#]+[tc2#])/2,"")')
    aux("m1", "1단 유량", "=[qe]/([h_1]-[h7])")
    aux("m2", "2단 유량", "=[m1]*(1+[x])")
    aux("work", "냉매가 받은 일", "=[m1]*[work1]+[m2]*[work2]")
    aux("qc", "응축 열량 (냉각수)", f'=IF(COUNT([fc#],[tc1#],[tc2#])=3,[fc#]/3600*'
        f"{_poly(WATER_DENSITY, '[tc1#]')}*{_poly(WATER_CP, '[tcm]')}"
        '*([tc2#]-[tc1#]),"")')
    for k in "12":
        d2 = imp.addr["d2"][int(k) - 1]
        aux(f"u{k}", f"{k}단 주속", f"=PI()*{d2}/1000*[rpm#]/60")
        inlet = {"1": "[r_1]", "2": "[r_3]"}[k]
        aux(f"phi{k}", f"{k}단 유량계수",
            f"=[m{k}]/{inlet}/(PI()/4*({d2}/1000)^2*[u{k}])")
        i = int(k) - 1
        aux(f"phid{k}", f"{k}단 설계 유량계수",
            f"={imp.addr['q'][i]}/(PI()/4*({d2}/1000)^2*{imp.addr['u2'][i]})")
    # 선도에 겹칠 시험 사이클 : 1-2-3-4-5-6-7-8-1
    c0 = row + 1
    _put(ax, f"A{c0 - 1}", "선도용 좌표 (h, P)", NOTE)
    for i, (h, p) in enumerate((("h_1", "p1"), ("h_2", "p2"), ("h_3", "p3"),
                                ("h_4", "p4"), ("h5", "p4"), ("h5", "p3"),
                                ("h7", "p3"), ("h7", "p1"), ("h_1", "p1"))):
        sh.put(f"C{c0 + i}", f"=[{h}]", 0, "0.000", ws=ax)
        sh.put(f"D{c0 + i}", f"=[{p}]", 0, "0.0", ws=ax)

    # ------------------------------------------------ 결과 비교
    r += 1
    _bar(ws, r, "시험과 설계 비교", "F")
    _heads(ws, r + 1, {"A": "", "B": "시험", "C": "설계", "D": "차이", "E": "단위",
                       "F": "뜻"})
    r += 2
    c = f"'{S_CALC}'!"
    compare = [
        ("냉동능력", "[qe]", f"{c}B32", "kW", "냉수 유량 × 온도차", "0.0", "%"),
        ("COP", "[qe]/[pw#]", f"{c}B76", "", "냉동능력 ÷ 소비전력", "0.000", "%"),
        ("1단 단열효율", "[eta1]", f"{c}B25", "", "압력·온도에서 거꾸로 구한 값",
         "0.0%", "p"),
        ("2단 단열효율", "[eta2]", f"{c}B26", "", "", "0.0%", "p"),
        ("1단 실제 헤드", "[work1]", f"{c}B54", "kJ/kg", "", "0.00", "%"),
        ("2단 실제 헤드", "[work2]", f"{c}B60", "kJ/kg", "", "0.00", "%"),
        ("wire-to-shaft 효율", "[work]/[pw#]", f"{c}B27", "",
         "냉매가 받은 일 ÷ 소비전력 (모터·인버터·베어링 손실)", "0.0%", "p"),
        ("1단 냉매유량", "[m1]", f"{c}B65", "kg/s", "", "0.000", "%"),
        ("이코노마이저 유량비", "[x]", f"{c}B56", "", "", "0.000", "%"),
        ("흡입 체적유량", "[m1]/[r_1]*3600", f"{c}B68", "m³/h", "", "0.0", "%"),
        ("증발온도", "[te]", f"{c}B30", "°C", "흡입 압력의 포화온도", "0.0", "d"),
        ("응축온도", "[tc]", f"{c}B31", "°C", "2단 토출 압력의 포화온도", "0.0", "d"),
        ("1단 일계수", "[work1]*1000/[u1]^2",
         f"{imp.addr['wa'][0]}*1000/{imp.addr['u2'][0]}^2", "",
         "실제 헤드 ÷ 주속². 회전수가 달라도 견줄 수 있습니다", "0.000", "%"),
        ("2단 일계수", "[work2]*1000/[u2]^2",
         f"{imp.addr['wa'][1]}*1000/{imp.addr['u2'][1]}^2", "", "", "0.000", "%"),
        ("1단 유량계수", "[phi1]", "[phid1]", "",
         "체적유량 ÷ (면적 × 주속). 다르면 다른 운전점입니다", "0.000", "%"),
        ("2단 유량계수", "[phi2]", "[phid2]", "", "", "0.000", "%"),
    ]
    first = r
    for name, test, plan, unit, desc, fmt, kind in compare:
        guard = "AND([ready],ISNUMBER([rpm#]))" if "계수" in name else "[ready]"
        _put(ws, f"A{r}", name)
        sh.put(f"B{r}", f'=IF({guard},IFERROR({test},""),"")', 0, fmt, BOLD)
        sh.put(f"C{r}", f"={plan}", 0, fmt)
        diff = {"%": f"B{r}/C{r}-1", "p": f"(B{r}-C{r})*100",
                "d": f"B{r}-C{r}"}[kind]
        sh.put(f"D{r}", f'=IF(ISNUMBER(B{r}),{diff},"")', 0,
               {"%": "+0.0%;-0.0%", "p": '+0.0"%p";-0.0"%p"',
                "d": '+0.0"K";-0.0"K"'}[kind])
        _put(ws, f"E{r}", unit, NOTE)
        _put(ws, f"F{r}", desc, NOTE)
        r += 1
    at = {name: first + i for i, (name, *_r) in enumerate(compare)}

    # ------------------------------------------------ 측정 신뢰도
    r += 1
    _bar(ws, r, "측정값을 믿어도 되나", "F")
    _heads(ws, r + 1, {"A": "", "B": "값", "C": "기준", "D": "판정", "E": "단위",
                       "F": "벗어나면"})
    r += 2
    checks = [
        ("열수지 오차", 'IF([qc]="","측정 없음",([qc]-[qe]-[work])/[qc])', "±AHRI 허용차",
         "ABS({v})<=0.035+0.0833/([tw1#]-[tw2#])", "",
         "유량계나 온도계를 의심하세요. 기준은 AHRI 표 7 냉동능력 허용차 (5 K 이면 5.2%)", "0.0%"),
        ("냉매 일 ÷ 소비전력", "[work]/[pw#]", "75~98%", "AND({v}>=0.75,{v}<=0.98)",
         "", "100%를 넘으면 물리적으로 불가능합니다. 측정이 틀렸습니다", "0.0%"),
        ("1단 흡입 과열도", "[t1]-[te]", "0.5 이상", "{v}>=0.5", "K",
         "액이 섞였을 수 있어 효율을 믿을 수 없습니다", "0.0"),
        ("2단 흡입 과열도", "[t3]-[tm]", "0.5 이상", "{v}>=0.5", "K",
         "이코노마이저에서 액이 넘어왔을 수 있습니다", "0.0"),
        ("1단 효율의 오차", "[err1]", "±3% 이내", "{v}<=0.03", "",
         "압축비가 작으면 온도계 오차가 크게 번집니다", '"±"0.0%'),
        ("2단 효율의 오차", "[err2]", "±3% 이내", "{v}<=0.03", "", "", '"±"0.0%'),
        ("효율 범위", "MAX(ABS([eta1]-0.75),ABS([eta2]-0.75))", "0.15 이내", "{v}<=0.15",
         "", "두 단 효율이 0.60~0.90 밖이면 측정부터 확인하세요", "0.00"),
    ]
    c1 = r
    for name, f, limit, rule, unit, desc, fmt in checks:
        _put(ws, f"A{r}", name)
        sh.put(f"B{r}", f'=IF([ready],IFERROR({f},""),"")', 0, fmt, BOLD)
        _put(ws, f"C{r}", limit, NOTE)
        ok = rule.replace("{v}", f"B{r}")
        sh.put(f"D{r}", f'=IF(ISNUMBER(B{r}),IF({ok},"정상","확인"),"-")', 0,
               "@", BOLD)
        ws[f"D{r}"].alignment = Alignment(horizontal="center")
        _put(ws, f"E{r}", unit, NOTE)
        _put(ws, f"F{r}", desc, NOTE)
        r += 1
    c2 = r - 1

    # ------------------------------------------------ 계산 시트에 넣을 값
    r += 1
    _bar(ws, r, "같은 조건으로 다시 계산하려면 — [계산] 시트에 이 값을 넣으세요", "F")
    _heads(ws, r + 1, {"A": "", "B": "넣을 값", "C": "넣을 칸", "D": "", "E": "단위",
                       "F": "설명"})
    r += 2
    for name, f, cell, unit, desc, fmt in (
            ("냉동능력", f"[qe]/{KW_PER_RT}", "B16", "RT", "", "0.0"),
            ("냉수 입구온도", "[tw1#]", "B17", "°C", "", "0.0"),
            ("냉수 출구온도", "[tw2#]", "B18", "°C", "", "0.0"),
            ("증발기 approach", "[tw2#]-[te]", "B19", "K",
             "흡입 압력 기준이라 흡입관 손실이 포함됩니다", "0.00"),
            ("과열도", "[t1]-[te]", "B20", "K", "", "0.00"),
            ("냉각 입구온도", f'IF([tc1#]="",\'{S_CALC}\'!B21,[tc1#])', "B21",
             "°C", "비웠으면 [계산] 값 그대로", "0.0"),
            ("응축기 approach", f'IF(\'{S_CALC}\'!B5="공랭",[tc]-IF([tc1#]="",'
             f'\'{S_CALC}\'!B21,[tc1#]),[tc]-IF([tc2#]="",IF([tc1#]="",'
             f'\'{S_CALC}\'!B21,[tc1#])+5,[tc2#]))', "B22", "K",
             "[계산] 의 냉각 방식에 맞는 기준입니다", "0.00"),
            ("과냉도", "[tc]-[t5]", "B23", "K", "", "0.00"),
            ("흡입관 압력손실", "0", "B24", "kPa", "approach 에 이미 들어 있습니다", "0.0"),
            ("1단 단열효율", "[eta1]", "B25", "", "", "0.000"),
            ("2단 단열효율", "[eta2]", "B26", "", "", "0.000"),
            ("wire-to-shaft 효율", "[work]/[pw#]", "B27", "", "", "0.000")):
        _put(ws, f"A{r}", name)
        sh.put(f"B{r}", f'=IF([ready],IFERROR({f},""),"")', 0, fmt, BOLD)
        _put(ws, f"C{r}", cell, NOTE)
        ws[f"C{r}"].alignment = Alignment(horizontal="center")
        _put(ws, f"E{r}", unit, NOTE)
        _put(ws, f"F{r}", desc, NOTE)
        r += 1

    # ------------------------------------------------ 맨 위 요약
    _bar(ws, 5, "결과", "F")
    _heads(ws, 6, {"A": "", "B": "시험", "C": "설계", "D": "차이", "E": "", "F": ""})
    for i, name in enumerate(("COP", "1단 단열효율", "2단 단열효율")):
        q = 7 + i
        _put(ws, f"A{q}", name, BOLD)
        for col in "BCD":
            ws[f"{col}{q}"] = f"={col}{at[name]}"
            ws[f"{col}{q}"].font = BIG
            ws[f"{col}{q}"].alignment = Alignment(horizontal="right")
    _put(ws, "A10", "측정 신뢰도", BOLD)
    sh.put("B10", f'=IF([ready],IF(COUNTIF(D{c1}:D{c2},"확인")=0,"정상",'
           f'"확인 "&COUNTIF(D{c1}:D{c2},"확인")&"건"),"값을 채우세요")', 0, "@", BIG)
    ws["B10"].alignment = Alignment(horizontal="right")
    _put(ws, "F10", "확인이 뜨면 아래 ■ 측정값을 믿어도 되나 를 보세요", NOTE)
    sh.flush()
    for i, name in enumerate(("COP", "1단 단열효율", "2단 단열효율")):
        for col in "BCD":
            ws[f"{col}{7 + i}"].number_format = (
                ws[f"{col}{at[name]}"].number_format)

    good = PatternFill("solid", bgColor="C6EFCE")
    bad = PatternFill("solid", bgColor="FFD9D9")
    for rng, cell in ((f"D{c1}:D{c2}", f"D{c1}"), ("B10", "B10")):
        ws.conditional_formatting.add(rng, FormulaRule(
            formula=[f'{cell}="정상"'], fill=good))
        ws.conditional_formatting.add(rng, FormulaRule(
            formula=[f'LEFT({cell},2)="확인"'], fill=bad))

    add_ph_chart(ws, N_POINTS, "H5", "P-h 선도 (자홍 = 설계, 주황 점선 = 시험)",
                 (ax, 3, 4, c0, c0 + 8))
    ws.freeze_panes = "A5"
    ws.sheet_view.showGridLines = False
    ws.print_area = f"A1:W{r}"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ax.sheet_state = "hidden"

