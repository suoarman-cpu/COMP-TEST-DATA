"""수식 칸에 계산된 값을 함께 적어 둔다.

openpyxl 은 수식만 쓰고 값은 비워 둔다. 엑셀이 열면서 계산하므로 보통은
문제가 없지만, '제한된 보기' 나 메일·폰의 미리보기는 계산을 하지 않아
숫자가 텅 빈다. rules.py 로 푼 값을 적어 두면 거기서도 보인다. 편집을
시작하면 엑셀이 다시 계산한다.
"""

from __future__ import annotations

import re
import shutil
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from openpyxl.utils.cell import coordinate_from_string, column_index_from_string

from .rules import evaluate

CELL = re.compile(r'<c r="([A-Z]+\d+)"([^>]*)><f>(.*?)</f><v\s*(?:/>|></v>)</c>',
                  re.S)


def fill_values(path: str) -> int:
    """값을 채운 칸 수를 돌려준다. 오류 칸이 있으면 파일을 내보내지 않는다."""
    values, warnings = evaluate(path)
    broken = [k for k, v in values.items()
              if isinstance(v, str) and v.startswith("#")]
    if broken or warnings:
        raise ValueError(f"오류 칸 {broken[:5]}, 경고 {sorted(warnings)[:5]}")

    tmp = Path(path).with_suffix(".tmp")
    done = 0
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(
            tmp, "w", zipfile.ZIP_DEFLATED) as dst:
        book = src.read("xl/workbook.xml").decode()
        names = re.findall(r'<sheet [^>]*?name="([^"]+)"', book)
        for item in src.infolist():
            data = src.read(item.filename)
            m = re.fullmatch(r"xl/worksheets/sheet(\d+)\.xml", item.filename)
            if m:
                sheet = names[int(m.group(1)) - 1]

                def put(c: re.Match) -> str:
                    nonlocal done
                    col, row = coordinate_from_string(c.group(1))
                    v = values[(sheet, row, column_index_from_string(col))]
                    attrs = re.sub(r'\s+t="[^"]*"', "", c.group(2))
                    if isinstance(v, bool):
                        attrs, text = attrs + ' t="b"', str(int(v))
                    elif isinstance(v, str):
                        attrs, text = attrs + ' t="str"', escape(v)
                    else:
                        text = repr(v)
                    done += 1
                    return (f'<c r="{c.group(1)}"{attrs}><f>{c.group(3)}</f>'
                            f"<v>{text}</v></c>")

                data = CELL.sub(put, data.decode()).encode()
            dst.writestr(item, data)
    shutil.move(tmp, path)
    if done != len(values):
        raise ValueError(f"수식 {len(values)}칸 중 {done}칸만 채웠다")
    return done
