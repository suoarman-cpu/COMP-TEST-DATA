"""임펠러 설계·시험비교 파일을 만든다.

    python -m excel.make_impeller [출력폴더]
"""

from __future__ import annotations

import sys
from pathlib import Path

from .build_workbook import build_workbook
from .chartlines import build_many as build_lines
from .impeller_sheet import add_impeller
from .make_all import REFRIGERANTS
from .tables import build_many
from .test_sheet import add_test_sheet
from .version import IMPELLER_REVISION

FILENAME = f"터보압축기_임펠러설계_Rev{IMPELLER_REVISION}.xlsx"


def _extra(wb, lk, tabs) -> None:
    add_test_sheet(wb, lk, add_impeller(wb, lk, tabs))


def main(out_dir: str = "excel/출력") -> str:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / FILENAME
    build_workbook(build_many(REFRIGERANTS), build_lines(REFRIGERANTS),
                   str(path), extra=_extra,
                   # 시험비교의 예시 측정값이 R1234ze(E) 것이라 그대로 둔다
                   default_refrigerant="R1234ze(E)")
    print(f"  만들었다: {path}")
    return str(path)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "excel/출력")
