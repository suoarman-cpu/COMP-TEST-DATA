"""엑셀 규칙으로 직접 풀어 본다 — LibreOffice 와 엑셀이 갈리는 곳을 잡는다."""

from __future__ import annotations

import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

openpyxl = pytest.importorskip("openpyxl")

from excel.rules import evaluate  # noqa: E402

SCHEMAS = Path("/mnt/skills/public/xlsx/scripts/office/schemas/ISO-IEC29500-4_2016")


@pytest.fixture(scope="module", params=["사이클", "임펠러"])
def workbook(request, tmp_path_factory) -> str:
    from excel import make_all, make_impeller

    maker = make_all if request.param == "사이클" else make_impeller
    return maker.main(str(tmp_path_factory.mktemp("rules")))


def _one(tmp_path, **cells) -> dict:
    wb = openpyxl.Workbook()
    for k, v in cells.items():
        wb.active[k] = v
    wb.save(tmp_path / "x.xlsx")
    values, _w = evaluate(str(tmp_path / "x.xlsx"))
    return {f"{chr(64 + c)}{r}": v for (_s, r, c), v in values.items()}


def test_rules_that_differ_from_common_sense(tmp_path) -> None:
    """엑셀 특유의 규칙을 정말 지키는지."""
    v = _one(tmp_path, A1=3, B1="=-A1^2", B2="=0-A1^2", B3='=""&""',
             B4="=IF(B3>=5,1,0)", B5="=2^3^2", B6='=TEXT(0.125,"0.00")',
             B7="=" + "+".join(["1"] * 5000))
    assert v["B1"] == 9 and v["B2"] == -9       # 부호가 거듭제곱보다 먼저
    assert v["B4"] == 1                          # 문자는 숫자보다 크다
    assert v["B5"] == 64                         # 왼쪽부터
    assert v["B6"] == "0.13"
    assert v["B7"] == 0                          # 8192 자를 넘으면 버린다


@pytest.mark.skipif(shutil.which("soffice") is None, reason="LibreOffice 필요")
@pytest.mark.parametrize("refrigerant", ["R1234yf", "R513B.mix"])
def test_every_cell_agrees_with_libreoffice(workbook, tmp_path,
                                            refrigerant) -> None:
    wb = openpyxl.load_workbook(workbook)
    wb["계산"]["B4"] = refrigerant
    path = tmp_path / "in.xlsx"
    wb.save(path)
    values, warnings = evaluate(str(path))
    assert not warnings
    subprocess.run(
        ["soffice", f"-env:UserInstallation=file://{tmp_path}/lo", "--headless",
         "--convert-to", "xlsx:Calc MS Excel 2007 XML", "--outdir",
         str(tmp_path / "out"), str(path)], capture_output=True, timeout=200)
    other = openpyxl.load_workbook(tmp_path / "out" / "in.xlsx", data_only=True)
    for (sheet, r, c), v in values.items():
        x = other[sheet].cell(r, c).value
        where = f"{sheet} {r},{c}: {v!r} / {x!r}"
        if isinstance(v, float) and isinstance(x, (int, float)):
            assert v == pytest.approx(x, rel=1e-6, abs=1e-6), where
        else:
            assert (v or "") == (x or ""), where


def test_values_are_stored_for_previews(workbook) -> None:
    ws = openpyxl.load_workbook(workbook, data_only=True)["계산"]
    # 사이클 계산서는 R134a, 임펠러 계산서는 R1234ze(E) 가 기본이다
    cop = {"R134a": 3.971, "R1234ze(E)": 3.978}[ws["B4"].value]
    assert ws["B7"].value == pytest.approx(cop, abs=0.002)


def test_only_one_sheet_is_selected(workbook) -> None:
    wb = openpyxl.load_workbook(workbook)
    assert sum(bool(ws.sheet_view.tabSelected) for ws in wb.worksheets) == 1


@pytest.mark.skipif(not SCHEMAS.exists(), reason="규격 파일이 없다")
def test_file_follows_the_official_schema(workbook) -> None:
    """규격에 어긋나면 엑셀이 '복구' 하면서 일부를 지울 수 있다."""
    etree = pytest.importorskip("lxml.etree")
    kinds = {"xl/charts/chart": "dml-chart.xsd",
             "xl/drawings/drawing": "dml-spreadsheetDrawing.xsd",
             "xl/worksheets/sheet": "sml.xsd", "xl/workbook": "sml.xsd",
             "xl/styles": "sml.xsd"}
    with zipfile.ZipFile(workbook) as z:
        for name in z.namelist():
            xsd = next((x for k, x in kinds.items() if name.startswith(k)), None)
            if xsd is None or not name.endswith(".xml"):
                continue
            schema = etree.XMLSchema(etree.parse(str(SCHEMAS / xsd)))
            schema.validate(etree.fromstring(z.read(name)))
            assert not schema.error_log, f"{name}: {schema.error_log[0].message}"
