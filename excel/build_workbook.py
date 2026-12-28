"""애드인 없이 혼자 도는 엑셀 사이클 계산서를 만든다.

구조
    [계산]      입력칸과 사이클 결과. 여기를 고쳐 쓰면 된다.
    [조회]      물성표를 뒤지는 보간 계산. 중간값이 다 보이게 펼쳐 두었다.
    [물성_포화] 포화 물성표
    [물성_h/s/d] 과열증기 표 (행 = 과열도, 열 = 압력)

물성표를 '과열도 x 압력' 으로 잡은 이유
    압력마다 포화온도가 달라서 온도를 그대로 행으로 쓰면 표가 들쭉날쭉해진다.
    행을 과열도(포화온도로부터 몇 도 위인가)로 잡으면 모든 압력에서 행이
    가지런해져 보간 수식이 단순해진다.
"""

from __future__ import annotations

from openpyxl import Workbook
from openpyxl.chart import Reference, ScatterChart, Series
from openpyxl.chart.axis import ChartLines as Gridlines
from openpyxl.chart.label import DataLabelList
from openpyxl.chart.text import RichText
from openpyxl.drawing.text import (CharacterProperties, Paragraph,
                                   ParagraphProperties,
                                   RichTextProperties)
from openpyxl.chart.marker import Marker
from openpyxl.chart.shapes import GraphicalProperties
from openpyxl.drawing.line import LineProperties
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.utils import get_column_letter

from turbochiller.cycle import KW_PER_RT

from .cache import fill_values
from .chartlines import (ENTROPIES, ISOTHERMS, N_POINTS, QUALITIES,
                         VOLUMES, ChartLines, label_plan)
from .tables import PropertyTables
from .version import CHANGELOG, REVISION, revision_label

#: 선도에 그릴 곡선의 이름 — chartlines.build 가 내놓는 순서 그대로다.
CHART_CURVES = (["포화선"]
                + [f"{t:g}" for t in ISOTHERMS]
                + [f"{x:g}" for x in QUALITIES]
                + [f"{v:g}" for v in ENTROPIES]
                + [f"{v:g}" for v in VOLUMES])

#: 같은 순서로 선 종류 (색·굵기를 정하는 데 쓴다)
CHART_KINDS = (["돔"]
               + ["등온"] * len(ISOTHERMS)
               + ["건도"] * len(QUALITIES)
               + ["등엔트로피"] * len(ENTROPIES)
               + ["등비체적"] * len(VOLUMES))

#: 선 위에 붙는 이름표. 순서·개수는 chartlines 가 정한다 — 같은 함수를
#: 보게 해서 어긋날 여지를 없앴다.
LABEL_TEXTS = [sp.text for sp in label_plan()]
LABEL_KINDS = [sp.kind for sp in label_plan()]
LABEL_POS = [sp.pos for sp in label_plan()]
N_LABELS = len(LABEL_TEXTS)

FONT = "맑은 고딕"          # 전부 한글이라 한글 전용 서체를 쓴다

# 색 규칙 (엑셀 모델 관례)
BLUE = Font(name=FONT, size=10, color="0000FF")        # 사람이 넣는 값
BLACK = Font(name=FONT, size=10)                       # 수식
TITLE = Font(name=FONT, size=12, bold=True)
HEAD = Font(name=FONT, size=10, bold=True, color="FFFFFF")
NOTE = Font(name=FONT, size=9, color="808080")
HEAD_FILL = PatternFill("solid", fgColor="44546A")
INPUT_FILL = PatternFill("solid", fgColor="FFF7E0")
BOX = Border(*[Side(style="thin", color="D0D0D0")] * 4)

# 시트 이름
S_CALC, S_LOOK, S_CONF = "계산", "조회", "설정"
S_LINES = "선도데이터"
S_SAT, S_H, S_S, S_D = "물성_포화", "물성_h", "물성_s", "물성_밀도"

#: 과열표가 시작하는 행/열 (1행 = 압력 머리글, A열 = 과열도)
GRID_R0, GRID_C0 = 2, 2


def _grid_sheet(wb: Workbook, name: str, tabs: list[PropertyTables],
                pick, unit: str) -> None:
    """과열증기 표. 행 = 과열도(냉매 공통), 열 = 냉매별 압력 블록을 나란히.

    냉매를 바꾸면 '열 오프셋' 만 달라진다. 시트를 갈아끼우는 방식(INDIRECT)
    보다 빠르고 덜 깨진다.
    """
    ws = wb.create_sheet(name)
    ws["A1"] = "과열도 \\ 압력[kPa]"
    ws["A1"].font = Font(name=FONT, size=9, bold=True)
    superheats = tabs[0].superheats
    for r, dt in enumerate(superheats):
        cell = ws.cell(row=GRID_R0 + r, column=1, value=dt)
        cell.font = Font(name=FONT, size=9, bold=True)
        cell.number_format = "0.0"

    col = GRID_C0
    for t in tabs:
        values = pick(t)
        for c, p in enumerate(t.pressures):
            head = ws.cell(row=1, column=col + c, value=round(p, 4))
            head.font = Font(name=FONT, size=9, bold=True)
            head.number_format = "0.0"
        for r in range(len(superheats)):
            for c in range(len(t.pressures)):
                v = values[r][c]
                cc = ws.cell(row=GRID_R0 + r, column=col + c,
                             value=None if v != v else round(v, 6))
                cc.font = Font(name=FONT, size=9)
                cc.number_format = "0.0000"
        col += len(t.pressures)

    ws.freeze_panes = "B2"
    ws.column_dimensions["A"].width = 11
    note = ws.cell(row=GRID_R0 + len(superheats) + 2, column=1,
                   value=f"과열증기 {unit}. 행=포화온도로부터의 과열도[K], "
                         "열=압력[kPa]. 냉매별 블록이 가로로 이어 붙어 있다. "
                         "CoolProp 으로 미리 계산한 값이다 — 고치지 말 것.")
    note.font = NOTE


def write_tables(wb: Workbook, tabs: list[PropertyTables]) -> dict:
    """물성표와 설정 시트를 쓴다. 냉매별 위치 정보를 돌려준다."""
    # --- 포화표 : 냉매별로 세로로 이어 붙인다 ---
    ws = wb.create_sheet(S_SAT)
    headers = ["온도 [°C]", "포화압력 [kPa]", "포화액 h [kJ/kg]",
               "포화증기 h [kJ/kg]", "포화액 s [kJ/kg·K]",
               "포화증기 s [kJ/kg·K]", "포화증기 밀도 [kg/m³]",
               "액 압력보정 dh/dP", "냉매"]
    for c, h in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=c, value=h)
        cell.font = HEAD
        cell.fill = HEAD_FILL
        cell.alignment = Alignment(horizontal="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(c)].width = 15
    layout = {}
    row = 2
    for ti, t in enumerate(tabs):
        start = row
        for values in t.saturation:
            for c, v in enumerate(values, start=1):
                cell = ws.cell(row=row, column=c, value=round(v, 9))
                cell.font = Font(name=FONT, size=9)
                cell.number_format = "0.0000"
            ws.cell(row=row, column=9, value=t.refrigerant).font = Font(
                name=FONT, size=9)
            row += 1
        layout[t.refrigerant] = {
            "sat_start": start,
            "sat_end": row - 1,
            "col_offset": ti * len(t.pressures),
            "n_cols": len(t.pressures),
        }
    ws.freeze_panes = "A2"
    ws.cell(row=row + 2, column=1,
            value="포화 물성표. 냉매별로 세로로 이어 붙어 있다. "
                  "CoolProp 으로 미리 계산한 값이다 — 고치지 말 것.").font = NOTE

    _grid_sheet(wb, S_H, tabs, lambda t: t.h, "엔탈피 [kJ/kg]")
    _grid_sheet(wb, S_S, tabs, lambda t: t.s, "엔트로피 [kJ/kg·K]")
    _grid_sheet(wb, S_D, tabs, lambda t: t.rho, "밀도 [kg/m³]")

    # --- 설정 시트 : 냉매별 표 위치 ---
    conf = wb.create_sheet(S_CONF)
    conf["A1"] = "냉매별 표 위치"
    conf["A1"].font = TITLE
    conf["A2"] = "계산 시트에서 냉매를 고르면 여기서 위치를 찾아 쓴다 — 고치지 말 것."
    conf["A2"].font = NOTE
    for c, h in enumerate(["냉매", "포화 시작행", "포화 끝행", "과열 열오프셋",
                           "과열 열수", "선도 열오프셋"], start=1):
        cell = conf.cell(row=3, column=c, value=h)
        cell.font = HEAD
        cell.fill = HEAD_FILL
        conf.column_dimensions[get_column_letter(c)].width = 15
    for i, t in enumerate(tabs):
        info = layout[t.refrigerant]
        for c, v in enumerate([t.refrigerant, info["sat_start"], info["sat_end"],
                               info["col_offset"], info["n_cols"],
                               i * LINE_COLS], start=1):
            conf.cell(row=4 + i, column=c, value=v).font = BLACK
    # 고른 냉매의 표 위치를 여기서 찾아 둔다. 조회 수식들이 이 칸을 본다.
    n = len(tabs)
    conf["G1"] = "고른 냉매의 표 위치 (자동)"
    conf["G1"].font = HEAD
    for i, (label, col) in enumerate(
            [("포화 시작행", 2), ("포화 끝행", 3), ("과열 열오프셋", 4),
             ("과열 열수", 5), ("선도 열오프셋", 6)]):
        r = 2 + i
        conf[f"G{r}"] = label
        conf[f"G{r}"].font = NOTE
        letter = get_column_letter(col)
        conf[f"H{r}"] = (
            f"=INDEX($={letter}$4:${letter}${3 + n},"
            f"MATCH('{S_CALC}'!$B$4,$A$4:$A${3 + n},0))".replace("$=", "$"))
        conf[f"H{r}"].font = BLACK
    conf.column_dimensions["G"].width = 16

    layout["_conf_rows"] = len(tabs)
    layout["_n_sh"] = len(tabs[0].superheats)
    return layout



# ---------------------------------------------------------------------------
# 보간 수식 조각
# ---------------------------------------------------------------------------
# 엑셀에 없는 함수는 쓰지 않는다. INDEX / MATCH / 사칙연산만 쓴다.
#
# 냉매를 바꾸면 '표에서 볼 자리' 가 달라진다. 그 자리를 가리키는 칸을
# 계산 시트에 두고(SAT_START/SAT_END/COL_OFF/N_COLS), 아래 수식들이 그걸
# 참조한다. 시트 이름을 바꿔 끼우는 INDIRECT 보다 빠르고 덜 깨진다.

#: 선택된 냉매의 표 위치가 들어 있는 칸.
#: 계산 시트에 두면 선도 옆에 숫자가 비어져 나온다. 숨긴 설정 시트에
#: 둬야 쓰는 사람 눈에 안 띈다.
SAT_START = f"'{S_CONF}'!$H$2"
SAT_END = f"'{S_CONF}'!$H$3"
COL_OFF = f"'{S_CONF}'!$H$4"
N_COLS = f"'{S_CONF}'!$H$5"
LINE_OFF = f"'{S_CONF}'!$H$6"


def sat_col(column: int) -> str:
    """포화표의 한 열에서, 지금 고른 냉매에 해당하는 구간만 잘라낸다.

    INDEX(열,시작):INDEX(열,끝) 은 범위를 동적으로 만드는 방법이다.
    OFFSET 과 달리 '휘발성' 이 아니라 다시 계산할 일이 적다.
    """
    letter = get_column_letter(column)
    whole = f"'{S_SAT}'!${letter}:${letter}"
    return f"INDEX({whole},{SAT_START}):INDEX({whole},{SAT_END})"


def sat_lookup(key_col: int, value_col: int, key_ref: str) -> str:
    """포화표에서 한 값으로 다른 값을 찾는다 (1차원 선형보간)."""
    keys = sat_col(key_col)
    vals = sat_col(value_col)
    n = f"({SAT_END}-{SAT_START})"          # 구간 길이 - 1
    i = f"MIN(MATCH({key_ref},{keys},1),{n})"
    k0, k1 = f"INDEX({keys},{i})", f"INDEX({keys},{i}+1)"
    v0, v1 = f"INDEX({vals},{i})", f"INDEX({vals},{i}+1)"
    return f"={v0}+({key_ref}-{k0})/({k1}-{k0})*({v1}-{v0})"


def grid_block(sheet: str, n_rows: int, total_cols: int) -> str:
    """과열표의 값 부분 전체 (모든 냉매 블록을 포함한다)."""
    c1 = get_column_letter(GRID_C0)
    c2 = get_column_letter(GRID_C0 + total_cols - 1)
    return f"'{sheet}'!${c1}${GRID_R0}:${c2}${GRID_R0 + n_rows - 1}"


def grid_pressures(total_cols: int) -> str:
    """과열표 머리글(압력) 전체 범위."""
    c1 = get_column_letter(GRID_C0)
    c2 = get_column_letter(GRID_C0 + total_cols - 1)
    return f"'{S_H}'!${c1}$1:${c2}$1"


def my_pressures(total_cols: int) -> str:
    """지금 고른 냉매의 압력 머리글 구간만 잘라낸다."""
    whole = grid_pressures(total_cols)
    return f"INDEX({whole},{COL_OFF}+1):INDEX({whole},{COL_OFF}+{N_COLS})"


def grid_superheats(n_rows: int) -> str:
    """과열표 첫 열(과열도). 냉매 공통이다."""
    return f"'{S_H}'!$A${GRID_R0}:$A${GRID_R0 + n_rows - 1}"


def bilinear(sheet: str, dt_ref: str, p_ref: str, ri_ref: str, ci_ref: str,
             n_rows: int, total_cols: int) -> str:
    """과열표에서 2방향 보간. ci_ref 는 '냉매 블록 안에서의' 열 번호다."""
    blk = grid_block(sheet, n_rows, total_cols)
    ps = my_pressures(total_cols)
    ds = grid_superheats(n_rows)
    c = f"({ci_ref}+{COL_OFF})"             # 전체 표에서의 실제 열 번호
    p0, p1 = f"INDEX({ps},{ci_ref})", f"INDEX({ps},{ci_ref}+1)"
    d0, d1 = f"INDEX({ds},{ri_ref})", f"INDEX({ds},{ri_ref}+1)"
    v00 = f"INDEX({blk},{ri_ref},{c})"
    v10 = f"INDEX({blk},{ri_ref}+1,{c})"
    v01 = f"INDEX({blk},{ri_ref},{c}+1)"
    v11 = f"INDEX({blk},{ri_ref}+1,{c}+1)"
    a = f"({v00}+({dt_ref}-{d0})/({d1}-{d0})*({v10}-{v00}))"
    b = f"({v01}+({dt_ref}-{d0})/({d1}-{d0})*({v11}-{v01}))"
    return f"={a}+({p_ref}-{p0})/({p1}-{p0})*({b}-{a})"


def inverse_dt(sheet: str, target_ref: str, p_ref: str, ci_ref: str,
               n_rows: int, total_cols: int) -> str:
    """그 압력에서 어떤 물성이 목표값이 되는 '과열도' 를 거꾸로 찾는다."""
    blk = grid_block(sheet, n_rows, total_cols)
    ps = my_pressures(total_cols)
    ds = grid_superheats(n_rows)
    c = f"({ci_ref}+{COL_OFF})"
    p0, p1 = f"INDEX({ps},{ci_ref})", f"INDEX({ps},{ci_ref}+1)"

    def in_column(col_expr: str) -> str:
        # INDEX(범위,0,열) 로도 한 열을 통째로 집을 수 있지만, 행 번호 0 을
        # 어떻게 보느냐가 엑셀 버전마다 미묘하다. 시작·끝을 또박또박 적어
        # INDEX(..):INDEX(..) 로 잡으면 해석의 여지가 없다.
        col = (f"INDEX({blk},1,{col_expr}):"
               f"INDEX({blk},{n_rows},{col_expr})")
        # 포화선 바로 옆이면 이웃 압력 열에서는 목표값이 표 첫 줄보다 작을
        # 수 있다. MATCH 가 #N/A 를 내므로 첫 구간으로 이어서 잡는다.
        i = f"MIN(IFERROR(MATCH({target_ref},{col},1),1),{n_rows - 1})"
        v0, v1 = f"INDEX({col},{i})", f"INDEX({col},{i}+1)"
        s0, s1 = f"INDEX({ds},{i})", f"INDEX({ds},{i}+1)"
        return f"({s0}+({target_ref}-{v0})/({v1}-{v0})*({s1}-{s0}))"

    left, right = in_column(c), in_column(f"{c}+1")
    return f"={left}+({p_ref}-{p0})/({p1}-{p0})*({right}-{left})"


# ---------------------------------------------------------------------------
# 조회 시트 — 물성 조회를 한 줄씩 펼쳐 놓는다
# ---------------------------------------------------------------------------
# 한 칸에 긴 수식을 몰아넣지 않고 중간값(포화온도·과열도·행·열 번호)을
# 옆 칸에 드러낸다. 값이 이상할 때 어디서 틀어졌는지 바로 보인다.

class Lookup:
    """조회 시트를 채우면서, 각 결과가 있는 칸 주소를 돌려준다."""

    def __init__(self, ws, tabs: list[PropertyTables]):
        self.ws = ws
        self.n_row = len(tabs[0].superheats)
        self.total_cols = sum(len(t.pressures) for t in tabs)
        self.row = 4
        ws["A1"] = "물성 조회"
        ws["A1"].font = TITLE
        ws["A2"] = ("물성표를 뒤져 보간하는 칸이다. 중간값을 일부러 펼쳐 두었다. "
                    "계산 시트가 여기 결과를 가져다 쓴다 — 직접 고치지 말 것.")
        ws["A2"].font = NOTE
        for col, head in zip("ABCDEFGHIJKLMNOPQ",
                             ["이름", "입력1", "입력2", "포화온도", "과열도",
                              "행", "열", "결과1", "결과2", "결과3", "비고",
                              "sf", "sg", "hf", "hg", "건도", "과열 h"]):
            c = ws[f"{col}3"]
            c.value = head
            c.font = HEAD
            c.fill = HEAD_FILL
        ws.column_dimensions["A"].width = 26
        ws.column_dimensions["K"].width = 34
        for col in "BCDEFGHIJLMNOPQ":
            ws.column_dimensions[col].width = 13

    def _label(self, name: str, note: str = "") -> int:
        r = self.row
        self.ws[f"A{r}"] = name
        self.ws[f"A{r}"].font = BLACK
        if note:
            self.ws[f"K{r}"] = note
            self.ws[f"K{r}"].font = NOTE
        self.row += 1
        return r

    def sat(self, name: str, key_col: int, val_col: int, key_ref: str,
            note: str = "") -> str:
        """포화표 1차원 조회. 결과 칸 주소를 돌려준다."""
        r = self._label(name, note)
        self.ws[f"B{r}"] = f"={key_ref}"
        self.ws[f"H{r}"] = sat_lookup(key_col, val_col, f"B{r}")
        for col in "BH":
            self.ws[f"{col}{r}"].font = BLACK
            self.ws[f"{col}{r}"].number_format = "0.0000"
        return f"'{S_LOOK}'!H{r}"

    def subcooled(self, name: str, t_ref: str, p_ref: str) -> str:
        """과냉액 엔탈피. 포화액 값에 압력 차이만큼 보정을 더한다."""
        t = f"{name} "
        hf = self.sat(t + "hf(T)", 1, 3, t_ref)
        ps = self.sat(t + "Psat(T)", 1, 2, t_ref)
        slope = self.sat(t + "dh/dP", 1, 8, t_ref)
        self.ws[slope.split("!")[1]].number_format = "0.000000"
        r = self._label(t + "h", "hf + dh/dP × (P − Psat)")
        self.ws[f"B{r}"] = f"={t_ref}"
        self.ws[f"C{r}"] = f"={p_ref}"
        self.ws[f"H{r}"] = f"={hf}+{slope}*(C{r}-{ps})"
        for col in "BCH":
            self.ws[f"{col}{r}"].font = BLACK
            self.ws[f"{col}{r}"].number_format = "0.0000"
        return f"'{S_LOOK}'!H{r}"

    def superheated(self, name: str, t_ref: str, p_ref: str,
                    note: str = "") -> tuple[str, str, str]:
        """과열증기 2차원 조회. (h, s, 밀도) 칸 주소를 돌려준다."""
        r = self._label(name, note)
        w = self.ws
        w[f"B{r}"] = f"={t_ref}"
        w[f"C{r}"] = f"={p_ref}"
        w[f"D{r}"] = sat_lookup(2, 1, f"C{r}")
        w[f"E{r}"] = f"=B{r}-D{r}"
        w[f"F{r}"] = (f"=MIN(MATCH(E{r},{grid_superheats(self.n_row)},1),"
                      f"{self.n_row - 1})")
        w[f"G{r}"] = (f"=MIN(MATCH(C{r},{my_pressures(self.total_cols)},1),"
                      f"{N_COLS}-1)")
        w[f"H{r}"] = bilinear(S_H, f"E{r}", f"C{r}", f"F{r}", f"G{r}",
                              self.n_row, self.total_cols)
        w[f"I{r}"] = bilinear(S_S, f"E{r}", f"C{r}", f"F{r}", f"G{r}",
                              self.n_row, self.total_cols)
        w[f"J{r}"] = bilinear(S_D, f"E{r}", f"C{r}", f"F{r}", f"G{r}",
                              self.n_row, self.total_cols)
        for col in "BCDEHIJ":
            w[f"{col}{r}"].font = BLACK
            w[f"{col}{r}"].number_format = "0.0000"
        for col in "FG":
            w[f"{col}{r}"].font = BLACK
        return (f"'{S_LOOK}'!H{r}", f"'{S_LOOK}'!I{r}", f"'{S_LOOK}'!J{r}")

    def from_entropy(self, name: str, s_ref: str, p_ref: str,
                     note: str = "") -> str:
        """등엔트로피 압축: s 와 압력으로 엔탈피를 찾는다.

        압축 후가 포화영역 안으로 들어가는 경우(습압축)가 있다. 그때는
        과열표에 값이 없으므로, 건도를 구해 포화액·포화증기 사이를 비례
        배분한다. R1234yf 처럼 포화증기선 기울기가 다른 냉매에서 실제로
        일어난다.
        """
        r = self._label(name, note or "과열이면 표 보간, 습압축이면 건도로 계산")
        w = self.ws
        w[f"B{r}"] = f"={s_ref}"
        w[f"C{r}"] = f"={p_ref}"
        w[f"D{r}"] = sat_lookup(2, 1, f"C{r}")          # 포화온도
        w[f"G{r}"] = (f"=MIN(MATCH(C{r},{my_pressures(self.total_cols)},1),"
                      f"{N_COLS}-1)")
        # 그 압력에서의 포화 물성. 한 칸씩 따로 둔다 — 수식 안에 통째로
        # 끼워 넣으면 엑셀의 수식 길이 한도(8192자)를 넘겨 버린다.
        w[f"L{r}"] = sat_lookup(1, 5, f"D{r}")          # sf
        w[f"M{r}"] = sat_lookup(1, 6, f"D{r}")          # sg
        w[f"N{r}"] = sat_lookup(1, 3, f"D{r}")          # hf
        w[f"O{r}"] = sat_lookup(1, 4, f"D{r}")          # hg
        w[f"P{r}"] = f"=(B{r}-L{r})/(M{r}-L{r})"        # 건도
        w[f"K{r}"] = (f"=IF(B{r}>=M{r},\"과열\",\"습압축 (건도 \"&"
                      f"TEXT(P{r},\"0.000\")&\")\")")
        w[f"K{r}"].font = NOTE
        # 과열 쪽 계산 (표 역보간)
        dt = inverse_dt(S_S, f"B{r}", f"C{r}", f"G{r}",
                        self.n_row, self.total_cols)[1:]
        w[f"E{r}"] = f"=IF(B{r}>=M{r},{dt},0)"
        w[f"F{r}"] = (f"=MIN(MATCH(MAX(E{r},0),{grid_superheats(self.n_row)},1),"
                      f"{self.n_row - 1})")
        w[f"Q{r}"] = bilinear(S_H, f"E{r}", f"C{r}", f"F{r}", f"G{r}",
                              self.n_row, self.total_cols)
        # 과열이면 표 보간값, 습압축이면 건도로 포화액·포화증기 사이 배분
        w[f"H{r}"] = f"=IF(B{r}>=M{r},Q{r},N{r}+P{r}*(O{r}-N{r}))"
        for col in "BCDEHLMNOPQ":
            w[f"{col}{r}"].font = BLACK
            w[f"{col}{r}"].number_format = "0.0000"
        return f"'{S_LOOK}'!H{r}"

    def temp_from_enthalpy(self, name: str, h_ref: str, p_ref: str,
                           note: str = "") -> tuple[str, str]:
        """엔탈피와 압력으로 온도를 찾는다. (온도, 엔트로피) 칸 주소."""
        r = self._label(name, note)
        w = self.ws
        w[f"B{r}"] = f"={h_ref}"
        w[f"C{r}"] = f"={p_ref}"
        w[f"D{r}"] = sat_lookup(2, 1, f"C{r}")
        w[f"G{r}"] = (f"=MIN(MATCH(C{r},{my_pressures(self.total_cols)},1),"
                      f"{N_COLS}-1)")
        # 2상 영역이면 온도는 포화온도 그대로다 (과열도 0)
        w[f"O{r}"] = sat_lookup(1, 4, f"D{r}")          # hg
        w[f"O{r}"].number_format = "0.0000"
        dt = inverse_dt(S_H, f"B{r}", f"C{r}", f"G{r}",
                        self.n_row, self.total_cols)[1:]
        w[f"E{r}"] = f"=IF(B{r}>=O{r},{dt},0)"
        w[f"F{r}"] = (f"=MIN(MATCH(MAX(E{r},0),{grid_superheats(self.n_row)},1),"
                      f"{self.n_row - 1})")
        w[f"H{r}"] = f"=D{r}+E{r}"
        w[f"I{r}"] = bilinear(S_S, f"E{r}", f"C{r}", f"F{r}", f"G{r}",
                              self.n_row, self.total_cols)
        w[f"J{r}"] = bilinear(S_D, f"E{r}", f"C{r}", f"F{r}", f"G{r}",
                              self.n_row, self.total_cols)
        for col in "BCDEHIJ":
            w[f"{col}{r}"].font = BLACK
            w[f"{col}{r}"].number_format = "0.0000"
        return (f"'{S_LOOK}'!H{r}", f"'{S_LOOK}'!I{r}")


# ---------------------------------------------------------------------------
# 계산 시트
# ---------------------------------------------------------------------------
# 보는 순서를 "냉매 고르기 → 결과 한눈에 → 입력 → 상세" 로 잡았다.
# 쓰는 사람이 제일 먼저 보고 싶은 건 COP 와 소비전력이지, 중간 계산이 아니다.

#: 냉각 방식 (B5 목록)
AIR, WATER_KR, WATER_AHRI = "공랭", "수냉 국내", "수냉 AHRI"

#: 입력칸 — (행, 이름, 기본값, 단위, 설명)
INPUTS = [
    (16, "냉동능력",            150.0, "RT",  "정격 냉동능력 [C]"),
    (17, "냉수 입구온도",        12.0, "°C",  "표준 12 °C [A1]"),
    (18, "냉수 출구온도",         7.0, "°C",  "표준 7 °C [A1]"),
    (19, "증발기 approach",      1.0, "K",
     "냉수 출구 − 증발온도 [A1]. 규격값 없음, 사내값 [C]"),
    (20, "과열도",               1.0, "K",   "흡입가스 과열. 규격값 없음, 사내값 [C]"),
    # 21, 22 는 냉각 방식(B5)을 따라 바뀐다. 다른 값이 필요하면 덮어쓴다.
    (21, "냉각 공기/물 입구온도",
     f'=IF($B$5="{AIR}",35,IF($B$5="{WATER_KR}",32,30))', "°C",
     f'=IF($B$5="{AIR}",IF($B$21=35,"외기 35 °C: AHRI 551 표 4 [A1]",'
     f'"표준(35 °C)과 다른 값입니다"),IF($B$5="{WATER_KR}",'
     f'IF($B$21=32,"냉각수 32 °C: 국내 고시 표 1 [K1]","국내 표준(32 °C)과 다른 값입니다"),'
     f'IF($B$21=30,"냉각수 30 °C: AHRI 551 표 4 [A1]","AHRI(30 °C)와 다른 값입니다")))'),
    (22, "응축기 approach", f'=IF($B$5="{AIR}",15,3)', "K",
     f'=IF($B$5="{AIR}","응축온도 − 외기. 규격값 없음, 사내값 [C]",'
     '"응축온도 − 냉각수 출구 [A1]. 3 은 AHRI 예시")'),
    (23, "과냉도",               3.0, "K",   "규격값 없음, 사내 설계값 [C]"),
    (24, "흡입관 압력손실",       3.0, "kPa", "규격값 없음, 사내 설계값 [C]"),
    (25, "1단 단열효율",         0.80, "-",   "사내값 [C]. 시험값으로 확인하세요"),
    (26, "2단 단열효율",         0.80, "-",   "사내값 [C]. 시험값으로 확인하세요"),
    (27, "wire-to-shaft 효율",  0.89, "-",   "모터·인버터 효율. 사내값 [C]"),
]

#: 상태점 이름과 행
STATE_ROW0 = 40
STATE_NAMES = {
    1: "1단 흡입", 2: "1단 토출", 3: "2단 흡입(혼합후)", 4: "2단 토출",
    5: "응축기 출구(과냉액)", 6: "서브콘덴서 입구", 7: "서브콘덴서 액출구",
    8: "증발기 입구(팽창후)", 9: "증발기 출구",
}
SR = {n: STATE_ROW0 + n - 1 for n in STATE_NAMES}


def _put(ws, cell, value, font=BLACK, fmt=None, fill=None):
    ws[cell] = value
    ws[cell].font = font
    if fmt:
        ws[cell].number_format = fmt
    if fill:
        ws[cell].fill = fill


def _section(ws, row: int, title: str, span: str = "ABCD") -> None:
    ws[f"A{row}"] = title
    ws[f"A{row}"].font = Font(name=FONT, size=11, bold=True, color="FFFFFF")
    for col in span:
        ws[f"{col}{row}"].fill = HEAD_FILL


def _row(ws, r: int, name: str, formula, unit: str = "", desc: str = "",
         fmt: str = "0.000", bold: bool = False) -> None:
    _put(ws, f"A{r}", name,
         Font(name=FONT, size=10, bold=True) if bold else BLACK)
    _put(ws, f"B{r}", formula, Font(name=FONT, size=10, bold=True) if bold
         else BLACK, fmt)
    if unit:
        _put(ws, f"C{r}", unit, NOTE)
    if desc:
        _put(ws, f"D{r}", desc, NOTE)


def write_calc(ws, lk: "Lookup", tabs: list[PropertyTables], layout: dict,
               default_refrigerant: str | None = None) -> None:
    """계산 시트를 쓴다."""
    names = [t.refrigerant for t in tabs]

    ws["A1"] = "터보 냉동기 사이클 계산"
    ws["A1"].font = Font(name=FONT, size=16, bold=True)
    ws["A2"] = "2단 압축 + 이코노마이저 ·  파란 칸만 고치면 됩니다"
    ws["A2"].font = Font(name=FONT, size=10, color="808080")
    # 리비전은 눈에 띄는 자리에 찍는다. 파일 이름이 비슷해서 옛 판을
    # 열어 놓고 새 판인 줄 아는 일이 실제로 있었다.
    _put(ws, "D1", revision_label(),
         Font(name=FONT, size=11, bold=True, color="1F3864"))
    _put(ws, "D2", next(c for n, _, c in CHANGELOG if n == REVISION), NOTE)
    ws.column_dimensions["A"].width = 22
    # D 는 설명 글과 상태점 표의 '압력' 을 겸한다. E/F 는 엔탈피·밀도라
    # 숫자가 들어갈 만큼 넓혀야 한다 (좁으면 ### 으로 깨진다).
    for col, w in zip("BCDEFGH", (19, 9, 44, 15, 14, 12, 10)):
        ws.column_dimensions[col].width = w

    # ---- 냉매 고르기 ----
    _put(ws, "A4", "냉매", Font(name=FONT, size=12, bold=True))
    _put(ws, "B4", default_refrigerant or names[0], Font(name=FONT, size=12, bold=True, color="0000FF"),
         fill=INPUT_FILL)
    ws["B4"].border = Border(*[Side(style="medium", color="0000FF")] * 4)
    _put(ws, "D4", "← 칸을 누르면 목록이 나옵니다", NOTE)
    dv = DataValidation(type="list", formula1=f'"{",".join(names)}"',
                        allow_blank=False, showDropDown=False)
    ws.add_data_validation(dv)
    dv.add(ws["B4"])

    # ---- 냉각 방식 ----
    _put(ws, "A5", "냉각 방식", Font(name=FONT, size=12, bold=True))
    _put(ws, "B5", AIR, Font(name=FONT, size=12, bold=True, color="0000FF"),
         fill=INPUT_FILL)
    ws["B5"].border = Border(*[Side(style="medium", color="0000FF")] * 4)
    _put(ws, "D5", "← 공랭 / 수냉 국내(32 °C) / 수냉 AHRI(30 °C)", NOTE)
    kind = DataValidation(type="list", allow_blank=False,
                          formula1=f'"{AIR},{WATER_KR},{WATER_AHRI}"')
    ws.add_data_validation(kind)
    kind.add(ws["B5"])

    # ---- 결과 한눈에 ----
    _section(ws, 6, "■ 결과")
    summary = [
        (7, "COP (입력전력 기준)", "=B76", "", "0.000"),
        (8, "소비전력", "=B73", "kW", "0.0"),
        (9, "냉동톤당 전력", "=B77", "kW/RT", "0.0000"),
        (10, "흡입 체적유량", "=B68", "m³/h", "0.0"),
        (11, "총 압축비", "=B74", "", "0.000"),
        (12, "2단 토출온도", f"=C{SR[4]}", "°C", "0.0"),
        (13, "에너지 수지 오차", "=B79", "%", "0.000"),
    ]
    for r, name, f, unit, fmt in summary:
        _put(ws, f"A{r}", name, Font(name=FONT, size=10, bold=True))
        _put(ws, f"B{r}", f, Font(name=FONT, size=13, bold=True,
                                  color="1F3864"), fmt)
        if unit:
            _put(ws, f"C{r}", unit, NOTE)
    _put(ws, "D13", "0 에서 멀어지면 입력 조합이 말이 안 된다는 뜻입니다", NOTE)

    # ---- 입력 ----
    _section(ws, 15, "■ 입력 — 파란 칸만 고치세요 ([ ] 는 [근거] 시트의 출처 번호)")
    for r, name, default, unit, desc in INPUTS:
        _put(ws, f"A{r}", name)
        _put(ws, f"B{r}", default, BLUE, "0.00", INPUT_FILL)
        _put(ws, f"C{r}", unit, NOTE)
        if desc:
            _put(ws, f"D{r}", desc, NOTE)

    _put(ws, "A28", "냉각수 출구온도")
    _put(ws, "B28", f'=IF($B$5="{AIR}","-",B21+5)', BLUE, "0.00", INPUT_FILL)
    _put(ws, "C28", "°C", NOTE)
    _put(ws, "D28", f'=IF($B$5="{AIR}","공랭은 쓰지 않습니다",'
         '"입구 + 5 K: 국내 32→37 [K1], AHRI 30→35 [A1]")', NOTE)

    # ---- 운전조건 ----
    _section(ws, 29, "■ 운전조건 (입력에서 자동 계산)")
    _row(ws, 30, "증발온도 Te", "=B18-B19", "°C", "냉수 출구 − 증발기 approach")
    _row(ws, 31, "응축온도 Tc", f'=IF($B$5="{AIR}",B21,B28)+B22', "°C",
         f'=IF($B$5="{AIR}","외기 + 응축기 approach","냉각수 출구 + 응축기 approach")')
    _row(ws, 32, "냉동능력", f"=B16*{KW_PER_RT}", "kW",
         f"1 RT = {KW_PER_RT} kW [A1]")

    p_evap = lk.sat("증발압력 Psat(Te)", 1, 2, f"'{S_CALC}'!B30")
    p_cond = lk.sat("응축압력 Psat(Tc)", 1, 2, f"'{S_CALC}'!B31")
    _row(ws, 33, "증발압력 Pe", f"={p_evap}", "kPa", "", "0.00")
    _row(ws, 34, "응축압력 Pc", f"={p_cond}", "kPa", "", "0.00")
    _row(ws, 35, "중간압 Pm", "=SQRT(B33*B34)", "kPa",
         "흡입·토출 압력의 기하평균. 두 단의 압축비가 고르게 나뉩니다", "0.00")
    t_mid = lk.sat("서브콘덴서 온도 Tsat(Pm)", 2, 1, f"'{S_CALC}'!B35")
    _row(ws, 36, "서브콘덴서 온도 Tm", f"={t_mid}", "°C")

    # ---- 상태점 ----
    _section(ws, 38, "■ 상태점")
    for c, h in enumerate(["No", "위치", "온도 [°C]", "압력 [kPa]",
                           "엔탈피 [kJ/kg]", "밀도 [kg/m³]"], start=1):
        cell = ws.cell(row=39, column=c, value=h)
        cell.font = Font(name=FONT, size=10, bold=True)
        cell.fill = PatternFill("solid", fgColor="E7E6E6")
        cell.border = BOX
        cell.alignment = Alignment(horizontal="center")
    for n, label in STATE_NAMES.items():
        _put(ws, f"A{SR[n]}", n)
        _put(ws, f"B{SR[n]}", label)
        for col in "ABCDEF":
            ws[f"{col}{SR[n]}"].border = BOX

    # 1 : 1단 흡입
    _put(ws, f"C{SR[1]}", "=B30+B20", BLACK, "0.00")
    _put(ws, f"D{SR[1]}", "=B33-B24", BLACK, "0.00")
    h1, s1, d1 = lk.superheated("상태1 1단 흡입",
                                f"'{S_CALC}'!C{SR[1]}", f"'{S_CALC}'!D{SR[1]}")
    _put(ws, f"E{SR[1]}", f"={h1}", BLACK, "0.000")
    _put(ws, f"F{SR[1]}", f"={d1}", BLACK, "0.00")

    # 9 : 증발기 출구
    _put(ws, f"C{SR[9]}", "=B30+B20", BLACK, "0.00")
    _put(ws, f"D{SR[9]}", "=B33", BLACK, "0.00")
    h9, _, _ = lk.superheated("상태9 증발기 출구",
                              f"'{S_CALC}'!C{SR[9]}", f"'{S_CALC}'!D{SR[9]}")
    _put(ws, f"E{SR[9]}", f"={h9}", BLACK, "0.000")

    # 5 / 6 / 7 / 8
    _put(ws, f"C{SR[5]}", "=B31-B23", BLACK, "0.00")
    _put(ws, f"D{SR[5]}", "=B34", BLACK, "0.00")
    h5 = lk.subcooled("상태5 과냉액", f"'{S_CALC}'!C{SR[5]}",
                      f"'{S_CALC}'!D{SR[5]}")
    _put(ws, f"E{SR[5]}", f"={h5}", BLACK, "0.000")
    _put(ws, f"C{SR[6]}", "=B36", BLACK, "0.00")
    _put(ws, f"D{SR[6]}", "=B35", BLACK, "0.00")
    _put(ws, f"E{SR[6]}", f"=E{SR[5]}", BLACK, "0.000")
    _put(ws, f"C{SR[7]}", "=B36-B23", BLACK, "0.00")
    _put(ws, f"D{SR[7]}", "=B35", BLACK, "0.00")
    h7 = lk.subcooled("상태7 서브콘덴서 액", f"'{S_CALC}'!C{SR[7]}",
                      f"'{S_CALC}'!D{SR[7]}")
    _put(ws, f"E{SR[7]}", f"={h7}", BLACK, "0.000")
    _put(ws, f"C{SR[8]}", "=B30", BLACK, "0.00")
    _put(ws, f"D{SR[8]}", "=B33", BLACK, "0.00")
    _put(ws, f"E{SR[8]}", f"=E{SR[7]}", BLACK, "0.000")

    # ---- 압축기 ----
    _section(ws, 50, "■ 압축 계산")
    _row(ws, 51, "1단 흡입 엔트로피 s1", f"={s1}", "kJ/kg·K", "", "0.0000")
    h2s = lk.from_entropy("1단 등엔트로피 h2s", f"'{S_CALC}'!B51",
                          f"'{S_CALC}'!B35")
    _row(ws, 52, "1단 등엔트로피 h2s", f"={h2s}", "kJ/kg")
    _row(ws, 53, "1단 단열 헤드", f"=B52-E{SR[1]}", "kJ/kg")
    _row(ws, 54, "1단 실제 헤드", "=B53/B25", "kJ/kg", "단열 헤드 ÷ 1단 효율")
    _put(ws, f"D{SR[2]}", "=B35", BLACK, "0.00")
    _put(ws, f"E{SR[2]}", f"=E{SR[1]}+B54", BLACK, "0.000")
    t2, _ = lk.temp_from_enthalpy("상태2 1단 토출", f"'{S_CALC}'!E{SR[2]}",
                                  f"'{S_CALC}'!D{SR[2]}")
    _put(ws, f"C{SR[2]}", f"={t2}", BLACK, "0.00")

    hg_mid = lk.sat("중간압 포화증기 hg(Tm)", 1, 4, f"'{S_CALC}'!B36")
    _row(ws, 55, "중간압 포화증기 hg", f"={hg_mid}", "kJ/kg")
    _row(ws, 56, "중간단 유량비 x", f"=(E{SR[5]}-E{SR[7]})/(B55-E{SR[5]})", "",
         "이코노마이저 에너지 수지: (1+x)·h5 = x·hg + h7", "0.0000")

    _put(ws, f"D{SR[3]}", "=B35", BLACK, "0.00")
    _put(ws, f"E{SR[3]}", f"=(E{SR[2]}+B56*B55)/(1+B56)", BLACK, "0.000")
    t3, s3 = lk.temp_from_enthalpy("상태3 2단 흡입", f"'{S_CALC}'!E{SR[3]}",
                                   f"'{S_CALC}'!D{SR[3]}")
    _put(ws, f"C{SR[3]}", f"={t3}", BLACK, "0.00")
    _row(ws, 57, "2단 흡입 엔트로피 s3", f"={s3}", "kJ/kg·K", "", "0.0000")
    h4s = lk.from_entropy("2단 등엔트로피 h4s", f"'{S_CALC}'!B57",
                          f"'{S_CALC}'!B34")
    _row(ws, 58, "2단 등엔트로피 h4s", f"={h4s}", "kJ/kg")
    _row(ws, 59, "2단 단열 헤드", f"=B58-E{SR[3]}", "kJ/kg")
    _row(ws, 60, "2단 실제 헤드", "=B59/B26", "kJ/kg")
    _put(ws, f"D{SR[4]}", "=B34", BLACK, "0.00")
    _put(ws, f"E{SR[4]}", f"=E{SR[3]}+B60", BLACK, "0.000")
    t4, _ = lk.temp_from_enthalpy("상태4 2단 토출", f"'{S_CALC}'!E{SR[4]}",
                                  f"'{S_CALC}'!D{SR[4]}")
    _put(ws, f"C{SR[4]}", f"={t4}", BLACK, "0.00")

    # ---- 최종 ----
    _section(ws, 63, "■ 계산 결과")
    _row(ws, 64, "냉동효과", f"=E{SR[9]}-E{SR[8]}", "kJ/kg", "증발기에서 받는 열")
    _row(ws, 65, "증발기 유량", "=B32/B64", "kg/s", "냉동능력 ÷ 냉동효과", "0.0000")
    _row(ws, 66, "전체 유량", "=B65*(1+B56)", "kg/s", "1단 유량 × (1+x)", "0.0000")
    _row(ws, 67, "흡입 밀도", f"=F{SR[1]}", "kg/m³", "", "0.00")
    _row(ws, 68, "흡입 체적유량", "=B65/B67*3600", "m³/h",
         "압축기 크기를 정하는 값", "0.0")
    _row(ws, 69, "체적 냉동능력", "=B67*B64", "kJ/m³", "흡입 1 m³ 당 냉동능력", "0.0")
    _row(ws, 70, "1단 축동력", "=B65*B54", "kW")
    _row(ws, 71, "2단 축동력", "=B66*B60", "kW")
    _row(ws, 72, "총 축동력", "=B70+B71", "kW", "", "0.000", bold=True)
    _row(ws, 73, "총 입력전력", "=B72/B27", "kW", "축동력 ÷ wire-to-shaft 효율",
         "0.000", bold=True)
    _row(ws, 74, "총 압축비", f"=B34/D{SR[1]}", "", "", "0.000")
    _row(ws, 75, "COP (축동력)", "=B32/B72", "", "", "0.0000")
    _row(ws, 76, "COP (입력전력)", "=B32/B73", "", "", "0.0000", bold=True)
    _row(ws, 77, "냉동톤당 전력", "=B73/B16", "kW/RT", "작을수록 좋습니다",
         "0.0000")
    _row(ws, 78, "응축 열량 Qc", f"=B66*(E{SR[4]}-E{SR[5]})", "kW",
         "응축기가 버리는 열")
    _row(ws, 79, "에너지 수지 오차", "=(B78-B32-B72)/B32*100", "%",
         "Qc − Qe − W. 0 에 가까워야 정상입니다", "0.000")


# ---------------------------------------------------------------------------
# P-h 선도
# ---------------------------------------------------------------------------

S_CHART = "차트데이터"

#: 곡선 하나가 쓰는 열 수 (h, P)
CURVE_COLS = 2

#: 한 냉매가 선도데이터 시트에서 차지하는 열 수
LINE_COLS = len(CHART_CURVES) * CURVE_COLS

#: 사이클 경로 (상태점 번호 순서). 1 로 돌아와 고리를 닫는다.
CYCLE_ORDER = [1, 2, 3, 4, 5, 6, 7, 8, 9, 1]

#: 사이클 좌표가 들어가는 열 (선도 곡선들 다음 자리)
CYCLE_C0 = 2 + LINE_COLS

#: 이름표 좌표가 들어가는 열 / 선도데이터 시트에서의 시작 행
LABEL_C0 = CYCLE_C0 + 2
LABEL_R0 = 3 + N_POINTS + 2


def write_lines_sheet(wb: Workbook, lines: list[ChartLines]) -> None:
    """등온선·건도선·포화돔을 냉매별로 나란히 심는다.

    이 선들은 냉매만 정해지면 결정된다. 운전조건과 무관하므로 엑셀이
    매번 풀 이유가 없고, CoolProp 으로 미리 계산한 값을 그대로 둔다.
    """
    ws = wb.create_sheet(S_LINES)
    ws["A1"] = "P-h 선도 보조선 (미리 계산한 값 — 고치지 말 것)"
    ws["A1"].font = TITLE
    for i, cl in enumerate(lines):
        base = 2 + i * LINE_COLS
        for j, curve in enumerate(cl.curves):
            c0 = base + j * CURVE_COLS
            head = f"{cl.refrigerant} {curve.label}"
            ws.cell(row=2, column=c0, value=f"{head} h").font = HEAD
            ws.cell(row=2, column=c0 + 1, value=f"{head} P").font = HEAD
            for k, (h, pp) in enumerate(zip(curve.h, curve.p)):
                ws.cell(row=3 + k, column=c0, value=round(h, 4))
                ws.cell(row=3 + k, column=c0 + 1, value=round(pp, 4))
        # 이름표 좌표는 곡선 블록 아래에 따로 쌓는다.
        ws.cell(row=LABEL_R0 - 1, column=base, value="이름표 h").font = HEAD
        ws.cell(row=LABEL_R0 - 1, column=base + 1, value="이름표 P").font = HEAD
        for k, (_text, h, pp) in enumerate(cl.labels):
            ws.cell(row=LABEL_R0 + k, column=base, value=round(h, 4))
            ws.cell(row=LABEL_R0 + k, column=base + 1, value=round(pp, 4))


def write_chart_data(wb: Workbook, lines: list[ChartLines]) -> int:
    """고른 냉매의 선들을 차트가 읽을 자리로 옮겨 적는다.

    차트는 참조 범위를 고정해 두어야 한다. 그래서 '고른 냉매의 블록을
    여기로 베껴 오는' 칸을 따로 두고, 차트는 늘 이 자리만 본다.
    """
    ws = wb.create_sheet(S_CHART)
    ws["A1"] = "P-h 선도용 데이터"
    ws["A1"].font = TITLE
    ws["A2"] = ("계산 시트에서 고른 냉매의 선을 선도데이터 시트에서 "
                "가져온다 — 고치지 말 것.")
    ws["A2"].font = NOTE

    n_pt = N_POINTS
    last_col = get_column_letter(1 + len(lines) * LINE_COLS)
    block = f"'{S_LINES}'!$B$3:${last_col}${2 + n_pt}"

    for j, label in enumerate(CHART_CURVES):
        c0 = 2 + j * CURVE_COLS
        ws.cell(row=2, column=c0, value=f"{label} h").font = HEAD
        ws.cell(row=2, column=c0 + 1, value=f"{label} P").font = HEAD
        for k in range(n_pt):
            for d in (0, 1):
                col_in_block = f"({j * CURVE_COLS + 1 + d}+{LINE_OFF})"
                ws.cell(row=3 + k, column=c0 + d,
                        value=f"=INDEX({block},{k + 1},{col_in_block})")

    # 사이클 경로는 운전조건에 따라 변하므로 계산 시트에서 직접 끌어온다.
    ws.cell(row=2, column=CYCLE_C0, value="사이클 h").font = HEAD
    ws.cell(row=2, column=CYCLE_C0 + 1, value="사이클 P").font = HEAD
    for k, n in enumerate(CYCLE_ORDER):
        ws.cell(row=3 + k, column=CYCLE_C0, value=f"='{S_CALC}'!E{SR[n]}")
        ws.cell(row=3 + k, column=CYCLE_C0 + 1, value=f"='{S_CALC}'!D{SR[n]}")

    # 이름표 좌표. 한 점짜리 계열을 여기에 걸어 선 위에 글자를 띄운다.
    lbl_last = get_column_letter(1 + len(lines) * LINE_COLS)
    lbl_block = (f"'{S_LINES}'!$B${LABEL_R0}:"
                 f"${lbl_last}${LABEL_R0 + N_LABELS - 1}")
    ws.cell(row=2, column=LABEL_C0, value="이름표 h").font = HEAD
    ws.cell(row=2, column=LABEL_C0 + 1, value="이름표 P").font = HEAD
    for k in range(N_LABELS):
        for d in (0, 1):
            ws.cell(row=3 + k, column=LABEL_C0 + d,
                    value=f"=INDEX({lbl_block},{k + 1},{1 + d}+{LINE_OFF})")
    return n_pt


#: 선 모양 — (색, 굵기, 점선). 색은 실제 P-h 선도의 약속을 따른다.
#: 온도 빨강 · 엔트로피 초록 · 비체적 파랑 · 건도 회색.
LINE_STYLE = {
    "돔": ("000000", 20000, None),
    "등온": ("C00000", 3500, None),
    "건도": ("808080", 3500, "sysDash"),
    "등엔트로피": ("1F7A3D", 3500, None),
    "등비체적": ("2E5FA3", 3500, None),
    #: 선이 아니라 압력축 눈금 글자다 (색만 쓴다)
    "압력눈금": ("404040", 0, None),
}


def tidy_titles(chart, size: int = 1400) -> None:
    """제목이 그림을 덮지 않게 하고 모서리를 각지게 한다.

    overlay 를 안 적으면 엑셀은 제목과 축 이름을 그림 위에 겹쳐 놓는다.
    LibreOffice 는 겹치지 않게 그려 주므로 리브레 화면으로는 못 알아챈다.
    """
    chart.title.tx.rich.p[0].r[0].rPr = CharacterProperties(sz=size, b=True)
    for t in (chart.title, chart.x_axis.title, chart.y_axis.title):
        if t is not None:
            t.overlay = False
    chart.roundedCorners = False
    chart.scatterStyle = "lineMarker"     # 규격상 꼭 있어야 하는 항목이다


def add_ph_chart(calc_ws, n_points: int, anchor: str = "F6",
                 title: str = "P-h 선도", overlay=None) -> None:
    """시트에 P-h 선도를 붙인다.

    overlay=(시트, h 열, P 열, 첫 행, 끝 행) 를 주면 사이클 하나를 주황
    점선으로 겹쳐 그린다 (설계와 시험 비교용).
    """
    chart = ScatterChart()
    chart.title = title
    chart.style = 2
    chart.x_axis.title = "엔탈피 h [kJ/kg]"
    chart.y_axis.title = "압력 P [kPa]"
    chart.y_axis.scaling.logBase = 10          # 압력축은 로그로 본다
    chart.height = 16
    chart.width = 25
    chart.x_axis.delete = False
    chart.y_axis.delete = False
    # openpyxl 은 두 축 모두 'l'(왼쪽) 로 내놓는다. 가로축은 아래가 맞다.
    chart.x_axis.axPos = "b"
    # 눈금 숫자는 정수로. 안 그러면 '100.000' 처럼 길어져 비스듬히 눕는다.
    chart.x_axis.numFmt = "0"
    chart.y_axis.numFmt = "0"
    # 모든 냉매를 담는 범위로 고정한다. 냉매를 바꿔도 축이 출렁이지
    # 않아야 선도끼리 눈으로 비교가 된다.
    chart.x_axis.scaling.min = 100
    chart.x_axis.scaling.max = 600
    # 로그축의 눈금은 최솟값에서 열 배씩 올라간다. 50~5000 이라야
    # 50 / 500 / 5000 셋이 다 찍힌다 (chartlines 의 P_MIN/P_MAX 와 같다).
    chart.y_axis.scaling.min = 50
    chart.y_axis.scaling.max = 5000
    # 로그 모눈종이처럼 눈금선을 깐다. 압력을 눈으로 읽을 때 한 자리
    # 사이를 가늠할 수 있어야 한다. 다만 선이 진하면 정작 봐야 할
    # 등온선·사이클이 묻히므로, 보조선은 아주 연하게 깐다.
    def _grid(color: str, width: int) -> Gridlines:
        return Gridlines(spPr=GraphicalProperties(
            ln=LineProperties(solidFill=color, w=width)))

    chart.y_axis.minorGridlines = _grid("ECECEC", 3000)
    chart.y_axis.majorGridlines = _grid("D9D9D9", 4500)
    chart.x_axis.majorGridlines = _grid("D9D9D9", 4500)
    # 보조선 데이터는 숨긴 시트에 있다. 이 값이 참이면 엑셀이 숨은 칸을
    # 빼고 그려서 선이 통째로 사라진다.
    chart.visible_cells_only = False

    data = calc_ws.parent[S_CHART]

    def series(x_col: int, y_col: int, rows: int, title: str,
               color: str, width: int, dash: str | None, marker: bool):
        xs = Reference(data, min_col=x_col, min_row=3, max_row=2 + rows)
        ys = Reference(data, min_col=y_col, min_row=3, max_row=2 + rows)
        ser = Series(ys, xs, title=title)
        ln = LineProperties(solidFill=color, w=width)
        if dash:
            ln.prstDash = dash
        ser.graphicalProperties.line = ln
        ser.marker = Marker(symbol="circle" if marker else "none", size=5)
        ser.smooth = False
        return ser

    for j, label in enumerate(CHART_CURVES):
        kind = CHART_KINDS[j]
        color, width, dash = LINE_STYLE[kind]
        c0 = 2 + j * CURVE_COLS
        chart.series.append(
            series(c0, c0 + 1, n_points, label, color, width, dash, False))

    chart.series.append(
        series(CYCLE_C0, CYCLE_C0 + 1, len(CYCLE_ORDER), "사이클",
               "C0008C", 26000, None, True))

    if overlay is not None:
        o_ws, h_col, p_col, r0, r1 = overlay
        ser = Series(Reference(o_ws, min_col=p_col, min_row=r0, max_row=r1),
                     Reference(o_ws, min_col=h_col, min_row=r0, max_row=r1),
                     title="시험")
        ser.graphicalProperties.line = LineProperties(
            solidFill="FF8C00", w=26000, prstDash="dash")
        ser.marker = Marker(symbol="diamond", size=6)
        ser.marker.graphicalProperties = GraphicalProperties(solidFill="FF8C00")
        ser.smooth = False
        chart.series.append(ser)

    # 선 위에 숫자를 직접 붙인다. 범례로 빼면 어느 선이 몇 도인지 알 수가
    # 없다 — 실제 P-h 선도가 그러듯 온도와 건도를 선 옆에 적는다.
    # 한 점짜리 계열에 '계열 이름 표시' 를 켜는 방식이라야 엑셀과
    # LibreOffice 둘 다에서 똑같이 나온다 (점마다 지정하는 방식은
    # LibreOffice 가 무시하고 모든 점에 값을 찍어 버린다).
    for k, text in enumerate(LABEL_TEXTS):
        color = LINE_STYLE[LABEL_KINDS[k]][0]
        xs = Reference(data, min_col=LABEL_C0, min_row=3 + k, max_row=3 + k)
        ys = Reference(data, min_col=LABEL_C0 + 1, min_row=3 + k,
                       max_row=3 + k)
        ser = Series(ys, xs, title=text)
        ser.graphicalProperties.line = LineProperties(noFill=True)
        ser.marker = Marker(symbol="none")
        # 이 줄이 없으면 <c:smooth> 가 빠지고, LibreOffice 는 그걸 차트
        # 전체에 적용해 사이클과 등온선까지 곡선으로 뭉개 버린다.
        ser.smooth = False
        lbls = DataLabelList()
        lbls.showSerName = True
        lbls.showVal = False
        lbls.showCatName = False
        lbls.showLegendKey = False
        lbls.showBubbleSize = False
        lbls.dLblPos = LABEL_POS[k]
        # 숫자만 적으므로 (40, 0.4, 1.8 …) 글자색으로 무슨 선인지 가른다.
        # 빨강이면 온도, 초록이면 엔트로피 — 실제 선도와 같은 약속이다.
        rpr = CharacterProperties(solidFill=color, sz=750, b=False)
        lbls.txPr = RichText(
            bodyPr=RichTextProperties(lIns=0, tIns=0, rIns=0, bIns=0),
            p=[Paragraph(pPr=ParagraphProperties(defRPr=rpr),
                         endParaRPr=rpr)])
        # 온도와 건도는 제 선 위에 앉는다. 뒤를 희게 비워야 읽힌다.
        if LABEL_KINDS[k] in ("등온", "건도"):
            lbls.spPr = GraphicalProperties(solidFill="FFFFFF")
            lbls.spPr.line.noFill = True
        ser.dLbls = lbls
        chart.series.append(ser)

    # 범례는 없앤다. 숫자가 선 위에 적혀 있으니 군더더기인 데다, 계열이
    # 80 개라 범례를 켜면 그림의 절반을 잡아먹는다.
    chart.legend = None
    tidy_titles(chart)

    # 결과 바로 옆에 붙인다. 입력칸(B~D)을 가리지 않으면서 한 화면에 들어온다.
    calc_ws.add_chart(chart, anchor)


#: 엑셀의 수식 한 칸 길이 한도. 넘으면 엑셀이 파일을 열면서 그 수식을
#: 조용히 버린다 — 오류 표시도 없이 값만 0 이 된다. LibreOffice 에는
#: 이 한도가 없어서, 리브레로만 검사하면 절대 못 잡는다.
EXCEL_FORMULA_LIMIT = 8192

#: 여유를 두고 살펴볼 선. 한도의 절반이다.
SAFE_FORMULA_LEN = 4096


def check_formula_lengths(wb: Workbook) -> list[tuple[str, str, int]]:
    """한도에 가까운 수식을 모두 찾아 돌려준다 (긴 것부터)."""
    found = []
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                v = cell.value
                if isinstance(v, str) and v.startswith("=") \
                        and len(v) > SAFE_FORMULA_LEN:
                    found.append((ws.title, cell.coordinate, len(v)))
    return sorted(found, key=lambda t: -t[2])


def build_workbook(tabs: list[PropertyTables], lines: list[ChartLines],
                   path: str, extra=None, default_refrigerant: str | None = None) -> str:
    """냉매 여러 개를 담은 계산서 하나를 만든다.

    extra(wb, lk, tabs) 를 주면 저장 직전에 불러, 시트를 덧붙일 수 있다
    (임펠러 설계 파일이 이 사이클 계산서 위에 얹힌다).
    """
    wb = Workbook()
    wb.remove(wb.active)
    calc = wb.create_sheet(S_CALC)
    look = wb.create_sheet(S_LOOK)
    layout = write_tables(wb, tabs)
    lk = Lookup(look, tabs)
    write_calc(calc, lk, tabs, layout, default_refrigerant)
    write_lines_sheet(wb, lines)
    n_points = write_chart_data(wb, lines)
    add_ph_chart(calc, n_points)
    calc.sheet_view.showGridLines = False
    # 인쇄 범위를 안 잡으면 빈 칸까지 끌고 가 수십 장이 나온다.
    calc.print_area = "A1:T85"
    calc.sheet_properties.pageSetUpPr.fitToPage = True
    calc.page_setup.fitToWidth = 1
    calc.page_setup.fitToHeight = 0
    calc.page_setup.orientation = "portrait"

    # 보조 시트는 숨긴다. 화면이 깔끔해지고 실수로 고칠 일도 줄어든다.
    # (엑셀에서 시트 탭 오른쪽 클릭 > 숨기기 취소 로 다시 볼 수 있다)
    for name in (S_LOOK, S_CONF, S_SAT, S_H, S_S, S_D, S_CHART, S_LINES):
        wb[name].sheet_state = "hidden"
    wb.active = 0
    from .partload_sheet import add_partload      # 서로 부르므로 여기서 가져온다

    add_partload(wb, lk)
    if extra is None:                       # 사이클 계산서에만 붙인다
        from .retrofit_sheet import add_retrofit

        add_retrofit(wb, lk, tabs)
    if extra is not None:
        extra(wb, lk, tabs)
    from .sources_sheet import add_sources

    add_sources(wb)

    # 저장하기 전에 수식 길이를 본다. 한도를 넘긴 파일은 엑셀에서 조용히
    # 망가지므로 (리브레는 멀쩡히 돈다) 아예 내보내지 않는다.
    long_ones = check_formula_lengths(wb)
    over = [t for t in long_ones if t[2] > EXCEL_FORMULA_LIMIT]
    if over:
        lines = "\n".join(f"  {sh}!{cell}  {n}자" for sh, cell, n in over)
        raise ValueError(
            f"엑셀 수식 길이 한도({EXCEL_FORMULA_LIMIT}자)를 넘는 수식이 있다.\n"
            f"{lines}\n중간값을 옆 칸으로 빼서 수식을 짧게 나눠야 한다."
        )
    if long_ones:
        sh, cell, n = long_ones[0]
        print(f"  제일 긴 수식: {sh}!{cell} {n}자 "
              f"(한도 {EXCEL_FORMULA_LIMIT}자)")

    # 연 시트 하나만 골라 둔다. 둘 이상 골라져 있으면 엑셀은 '그룹' 으로
    # 보고, 한 시트에 쓴 값을 다른 시트에도 똑같이 쓴다.
    for ws in wb.worksheets:
        ws.sheet_view.tabSelected = ws is wb.active
    wb.save(path)
    fill_values(path)
    return path
