"""근거 시트 — 프로그램이 쓰는 값마다 어느 문서 어디에서 왔는지 적는다."""

from __future__ import annotations

from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Font, PatternFill

from turbochiller.cycle import KW_PER_RT

from .build_workbook import (BLACK, FONT, HEAD_FILL, NOTE, S_CALC, _put)
from .partload_sheet import S_PART

S_SRC = "근거"

_ASHRAE = ("https://www.ashrae.org/file%20library/technical%20resources/"
           "standards%20and%20guidelines/standards%20addenda/")
_NTRS = "https://ntrs.nasa.gov/api/citations/"

#: 출처 번호, 문서, 링크
DOCUMENTS = [
    ("A1", "AHRI Standard 551/591-2026 (SI) 수냉각 냉동기 성능 정격",
     "https://www.ahrinet.org/sites/default/files/"
     "AHRI%20551%20591-2026%20SI.pdf"),
    ("S1", "ANSI/ASHRAE/IES 90.1-2019 Addendum bd, 부속서 J 냉동기 성능 곡선",
     _ASHRAE + "90_1_2019_bd_20220531.pdf"),
    ("S2", "ANSI/ASHRAE 34-2013 Addendum y (R-513B 등록)",
     _ASHRAE + "34_2013_y_20160706.pdf"),
    ("P1", "CoolProp 8.1.0 냉매 물성 라이브러리", "http://www.coolprop.org"),
    ("K1", "효율관리기자재 운용규정 (기후에너지환경부고시 제2026-137호, 2026.5.27) "
           "별표 1, 40. 냉동기",
     "https://www.law.go.kr/LSW/admRulInfoP.do?admRulSeq=2100000279914"),
    ("C", "사내 원본 엑셀 150RT_Cycle_Analysis (150 RT 공랭 2단 설계값)", ""),
]
IMPELLER_DOCUMENTS = [
    ("N1", "NASA TN D-6729 (Galvas, 1972) 원심압축기 탈설계 성능과 형상",
     _NTRS + "19720011352/downloads/19720011352.pdf"),
    ("N2", "NASA TM X-71719 (Galvas, 1975) 압력비 4 원심압축기 설계",
     _NTRS + "19750016044/downloads/19750016044.pdf"),
    ("N3", "NASA TP-1091 (1977) 후곡 임펠러 설계와 시험",
     "https://ntrs.nasa.gov/citations/19780003059"),
    ("N4", "NASA TM-2009-215585 압축기 평균선 해석",
     "https://ntrs.nasa.gov/citations/20090042768"),
]

SPEC, REPORT, COMPANY, LIMIT, NONE = (
    "규격 원문", "보고서 원문", "사내 설계값", "프로그램 판정폭", "근거 없음")
_C, _P = f"'{S_CALC}'!", f"'{S_PART}'!"

MIN_COP = "국내 최저소비효율 (COP)"

#: 항목, 지금 쓰는 값(수식), 원문 값, 구분, 출처, 위치, 확인한 내용, 표시형식
CYCLE_ROWS = [
    ("1 냉동톤", f"={KW_PER_RT}", KW_PER_RT, SPEC, "A1", "부속서 D",
     "kW/RT = 3.51685 ÷ COP", "0.00000"),
    ("냉수 입구온도", f"={_C}B17", 12, SPEC, "A1", "표 4", "표준 정격 조건", "0.0"),
    ("냉수 출구온도", f"={_C}B18", 7, SPEC, "A1", "표 4, 표 6", "표준 정격 조건", "0.0"),
    ("냉각 입구온도", f"={_C}B21",
     f'=IF({_C}B5="공랭",35,IF({_C}B5="수냉 국내",32,30))', SPEC, "A1·K1",
     "표 4 / 표 1", "공랭 외기 35 [A1]. 수냉은 국내 32 [K1], AHRI 30 [A1]", "0.0"),
    ("냉각수 출구온도 (수냉)", f"={_C}B28",
     f'=IF({_C}B5="공랭","-",IF({_C}B5="수냉 국내",37,35))', SPEC, "A1·K1",
     "표 4 / 표 1", "국내 32→37 (허용차 ±0.3), AHRI 30→35", "0.0"),
    ("국내 고시의 적용 범위", "수냉식 원심", "", SPEC, "K1", "1. 적용범위",
     "냉각 전용·수냉식·전동기 구동, 2,000 USRT 이하. 공랭은 대상이 아니다", "@"),
    (MIN_COP, f'=IF({_C}B5="수냉 국내",{_C}B32/({_C}B73+{_P}B17),"-")',
     f"=IF({_C}B32<=1055,5.02,5.41)", SPEC, "K1", "6. 최저소비효율",
     "수냉 국내일 때만 비교. 1,055 kW 이하 5.02, 초과 5.41. 보조전력은 [부분부하] B17 "
     "값을 더한다(0 이면 빠진 것). 효율이 가정값이면 참고만", "0.00"),
    ("approach 의 정의", "출구 기준", "", SPEC, "A1", "식 3~7, 부속서 F2.1",
     "작은 온도차 = |포화온도 − 물 출구온도|. 공랭 응축기는 외기 입구 기준", "@"),
    ("냉동능력", f"={_C}B16", 150, COMPANY, "C", "", "바꿔 쓰는 설계 입력", "0"),
    ("증발기 approach", f"={_C}B19", 1, COMPANY, "C", "",
     "AHRI 551 과 국내 고시에 정해진 값이 없다. 열교환기 설계·시험값으로 정한다", "0.0"),
    ("과열도", f"={_C}B20", 1, COMPANY, "C", "", "〃", "0.0"),
    ("응축기 approach", f"={_C}B22", f'=IF({_C}B5="공랭",15,3)', COMPANY,
     "C·A1", "", "공랭 15 는 사내값. 수냉 3 은 AHRI 부속서 F2.1 의 계산 예시값이며 "
     "규정이 아니다. 시험값(응축 포화온도 − 냉각수 출구)으로 바꿀 것", "0.0"),
    ("과냉도", f"={_C}B23", 3, COMPANY, "C", "", "설계값", "0.0"),
    ("흡입관 압력손실", f"={_C}B24", 3, COMPANY, "C", "", "설계값", "0.0"),
    ("1단 단열효율", f"={_C}B25", 0.80, COMPANY, "C", "",
     "시험값으로 확인해야 하는 값", "0.000"),
    ("2단 단열효율", f"={_C}B26", 0.80, COMPANY, "C", "", "〃", "0.000"),
    ("wire-to-shaft 효율", f"={_C}B27", 0.89, COMPANY, "C", "",
     "모터·인버터 성적서로 확인", "0.000"),
    ("R513B 조성 (R1234yf/R134a)", "58.5/41.5", "58.5/41.5", SPEC, "S2",
     "표 4-2", "질량 %. 허용차 ±0.5/±0.5, 안전등급 A1", "@"),
    ("냉매 물성", "CoolProp", "", "물성 자료", "P1", "",
     "혼합냉매는 라이브러리의 혼합 모델을 쓴다", "@"),
    ("IPLV 가중치 (100·75·50·25%)", "0.01/0.42/0.45/0.12", "0.01/0.42/0.45/0.12",
     SPEC, "A1", "식 22", "COP 는 가중 산술평균, kW/RT 는 조화평균(부속서 D)", "@"),
    ("부하별 온도, 공랭", "35/27/19/13", "35/27/19/13", SPEC, "A1",
     "표 6, 식 23", "정격 온도가 다르면 식 23 으로 옮기고 NPLV 라 부른다", "@"),
    ("부하별 온도, 수냉", "30/24.5/19/19", "30/24.5/19/19", SPEC, "A1",
     "표 6, 식 24", "정격 온도가 다르면 식 24 로 옮기고 NPLV 라 부른다", "@"),
    ("소비전력의 범위", f'=IF(COUNT({_P}B17)>0,"압축기+보조","압축기만")',
     "압축기+보조", SPEC, "A1", "3.2.1, 3.2.16",
     "AHRI 와 국내 고시 [K1] 모두 오일펌프·제어 전력을 넣는다. 부분부하 시트에 넣는다", "@"),
    ("부분부하 효율", f"={_P}B15", "ASHRAE 곡선", SPEC, "S1", "표 J-1, J-4",
     "대표 성능 곡선이다. 이 기계의 성능이 아니다. 공랭 곡선은 압축기 종류를 "
     "가리지 않은 공랭 냉동기용이다", "@"),
    ("부분부하 approach", "부하에 비례", "", NONE, "", "",
     "유량과 UA 가 일정하다고 본 계산. 곡선을 쓸 때는 COP 에 영향이 없다", "@"),
]


def _impeller_rows() -> list[tuple]:
    from .impeller_sheet import S_IMP

    i = f"'{S_IMP}'!"
    return [
        ("목표 비속도", f"={i}B28", 0.70, REPORT, "N1", "그림 3",
         "효율이 높은 구간 0.5~0.95 의 가운데", "0.00"),
        ("목표 출구 흐름각", f"={i}B29", 70, REPORT, "N2", "8쪽",
         "약 70°. 넘으면 운전범위가 줄고 75° 를 넘기지 말라고 한다", "0"),
        ("외부손실", f"={i}B30", 0.04, REPORT, "N1", "식 B28·B34·B35",
         "식으로 구한 값을 임펠러 시트에서 나란히 보여 준다", "0.0%"),
        ("임펠러 손실 몫", f"={i}B31", 0.50, REPORT, "N2", "표 2",
         "깃 부하·마찰·원판·재순환이 전체 손실의 절반", "0%"),
        ("허브비", f"={i}B32", 0.30, REPORT, "N1", "그림 6",
         "비속도 0.5 이상에서 가장 좋았던 값", "0.00"),
        ("입구 막힘", f"={i}B33", 0.02, REPORT, "N4", "",
         "축류 회전익에서 쓴 값이라 참고용이다", "0%"),
        ("출구 막힘", f"={i}B34", 0.10, REPORT, "N3", "그림 4",
         "임펠러 출구의 공력 막힘", "0%"),
        ("출구 깃각 (후곡)", f"={i}H23", 30, REPORT, "N2", "7쪽",
         "0~45° 가운데 효율과 운전범위가 가장 좋았던 값", "0"),
        ("깃 수", f"={i}H24", 18, REPORT, "N2", "8쪽", "15·17·18 매를 견줘 고른 값",
         "0"),
        ("미끄럼 계수", "비스너 식", "비스너 식", REPORT, "N1", "식 B4", "", "@"),
        ("검토 범위", "임펠러 시트", "", REPORT, "N1·N2", "",
         "NASA 가 다룬 형상과 설계점의 범위. 냉매 압축기 전용 한계는 아니다", "@"),
        ("물의 밀도와 비열", "온도의 다항식", "온도의 다항식", SPEC, "A1",
         "식 37, 38", "밀도는 입구온도, 비열은 평균온도에서 구한다", "@"),
        ("열수지 판정 기준", "3.5% + 8.33/온도차 %", "", SPEC, "A1", "표 7, 식 34",
         "냉동능력 허용차(100% 부하)를 열수지에 빌려 쓴 것이다", "@"),
        ("온도계 불확도", "0.2 K", "0.2 K", SPEC, "K1", "표 2",
         "온도 ±0.2 °C. 유량 ±2%, 클램프 전력계 ±0.5%", "@"),
        ("압력계 오차", "0.5%", "", NONE, "", "",
         "예시값. 쓰는 계측기의 성적서 값으로 바꿔야 한다", "@"),
        ("시험비교의 나머지 판정폭", "시험비교 시트", "", LIMIT, "", "",
         "측정 실수를 거르려고 넉넉히 정한 폭이다. 규격 값이 아니다", "@"),
    ]


def add_sources(wb) -> None:
    """근거 시트를 맨 뒤에 붙인다."""
    from .impeller_sheet import S_IMP

    has_impeller = S_IMP in wb.sheetnames
    rows = CYCLE_ROWS + (_impeller_rows() if has_impeller else [])
    documents = DOCUMENTS + (IMPELLER_DOCUMENTS if has_impeller else [])
    ws = wb.create_sheet(S_SRC)
    for col, w in zip("ABCDEFGH", (30, 22, 20, 14, 9, 17, 13, 72)):
        ws.column_dimensions[col].width = w
    _put(ws, "A1", "값의 근거", Font(name=FONT, size=16, bold=True))
    _put(ws, "A2", "시트 곳곳의 [A1] 같은 표시는 아래 출처 번호입니다. "
         "'지금 값' 은 입력을 바꾸면 따라 바뀝니다", NOTE)
    head = Font(name=FONT, size=10, bold=True, color="FFFFFF")

    def heads(r: int, texts) -> None:
        for col, t in zip("ABCDEFGH", texts):
            _put(ws, f"{col}{r}", t, head, None, HEAD_FILL)

    heads(4, ("출처 번호", "문서", "", "", "", "", "", "링크"))
    r = 5
    for code, title, link in documents:
        _put(ws, f"A{r}", f"[{code}]", Font(name=FONT, size=10, bold=True))
        _put(ws, f"B{r}", title)
        if link:
            ws[f"H{r}"].hyperlink = link
            _put(ws, f"H{r}", link, Font(name=FONT, size=9, underline="single",
                                         color="0563C1"))
        r += 1
    r += 1
    heads(r, ("항목", "지금 값", "원문 값", "구분", "출처", "표·식", "비교",
              "확인한 내용"))
    first = r + 1
    for name, now, origin, kind, code, place, memo, fmt in rows:
        r += 1
        for col, v in zip("ABCDEFH", (name, now, origin, kind,
                                      f"[{code}]" if code else "", place, memo)):
            _put(ws, f"{col}{r}", v if v != "" else None, BLACK,
                 fmt if col in "BC" else None)
            ws[f"{col}{r}"].alignment = Alignment(
                horizontal="center" if col in "BCDEF" else "left",
                vertical="center", wrap_text=col == "H")
        if now is not None and origin != "":
            _put(ws, f"G{r}", f'=IF(B{r}=C{r},"같음","다름")' if name != MIN_COP
                 else f'=IF(ISNUMBER(B{r}),IF(B{r}>=C{r},"만족","미달"),"-")')
            ws[f"G{r}"].alignment = Alignment(horizontal="center",
                                              vertical="center")
    for word, col, color in (("다름", "G", "FFE699"), (NONE, "D", "FFD9D9")):
        ws.conditional_formatting.add(f"{col}{first}:{col}{r}", FormulaRule(
            formula=[f'{col}{first}="{word}"'],
            fill=PatternFill("solid", bgColor=color)))
    ws.freeze_panes = "A4"
    ws.sheet_view.showGridLines = False
    ws.print_area = f"A1:H{r}"
    ws.page_setup.orientation = "landscape"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
