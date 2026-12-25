"""엑셀의 계산 규칙을 그대로 따르는 작은 계산기 (검증용).

LibreOffice 는 엑셀과 규칙이 조금씩 다르다. 리브레로만 확인하다가 엑셀에서만
나는 오류를 두 번 놓쳤다. 그래서 이 프로그램이 쓰는 함수만큼은 엑셀 규칙대로
푸는 계산기를 따로 두고, 모든 칸을 리브레 결과와 맞춰 본다.

일부러 지키는 엑셀 규칙
  - 부호가 거듭제곱보다 먼저다:  -2^2 = 4
  - 문자는 어떤 숫자보다 크다:   ""  >= 5  는 참
  - MATCH(…,1) 은 오름차순을 전제로 이분 탐색한다. 정렬이 안 된 범위를
    만나면 `warnings` 에 남긴다 (엑셀이 엉뚱한 값을 줄 수 있는 자리다)
  - 한 칸의 수식이 8192 자를 넘으면 버려진다
  - 모르는 함수를 만나면 조용히 넘어가지 않고 멈춘다
"""

from __future__ import annotations

import math
import re
import sys
from dataclasses import dataclass

import openpyxl
from openpyxl.utils import column_index_from_string

sys.setrecursionlimit(20000)

TOKEN = re.compile(r"""\s*(?:
    (?P<str>"(?:[^"]|"")*")
  | (?P<ref>(?:'(?:[^']|'')+'!|[A-Za-z_가-힣][\w가-힣]*!)?
        (?:\$?[A-Z]{1,3}\$?\d+(?::\$?[A-Z]{1,3}\$?\d+)?|\$?[A-Z]{1,3}:\$?[A-Z]{1,3})
        (?![\w(]))
  | (?P<func>[A-Z][A-Z0-9.]*)\(
  | (?P<num>\d+\.?\d*(?:[Ee][+-]?\d+)?|\.\d+)
  | (?P<bool>TRUE|FALSE)
  | (?P<op><=|>=|<>|[-+*/^&=<>(),:%])
)""", re.X)


class XlError(Exception):
    """#N/A, #DIV/0! 같은 엑셀 오류 값."""


@dataclass(frozen=True)
class Ref:
    sheet: str
    r1: int
    c1: int
    r2: int
    c2: int


class Workbook:
    def __init__(self, path: str):
        self.wb = openpyxl.load_workbook(path)
        self.memo: dict = {}
        self.warnings: set[str] = set()
        self.at = ""

    # ------------------------------------------------------------ 칸
    def cell(self, sheet: str, r: int, c: int):
        key = (sheet, r, c)
        if key in self.memo:
            out = self.memo[key]
            if isinstance(out, XlError):
                raise out
            if out is Ellipsis:
                raise RuntimeError(f"순환 참조 {key}")
            return out
        v = self.wb[sheet].cell(r, c).value
        if isinstance(v, str) and v.startswith("="):
            if len(v) > 8192:
                self.memo[key] = 0.0            # 엑셀은 조용히 버린다
                self.warnings.add(f"{sheet} {r},{c}: 수식이 {len(v)}자")
                return 0.0
            self.memo[key] = Ellipsis
            before, self.at = self.at, f"{sheet}!R{r}C{c}"
            try:
                v = self.scalar(Parser(self, sheet, v[1:]).parse())
                v = 0.0 if v is None else v     # 빈칸을 가리키면 0
            except XlError as e:
                self.memo[key] = e
                raise
            finally:
                self.at = before
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            v = float(v)
        self.memo[key] = v
        return v

    def scalar(self, x):
        if isinstance(x, Ref):
            if (x.r1, x.c1) != (x.r2, x.c2):
                raise RuntimeError(f"{self.at}: 범위를 한 값으로 썼다 {x}")
            return self.cell(x.sheet, x.r1, x.c1)
        return x

    def values(self, x):
        if not isinstance(x, Ref):
            return [x]
        return [self.cell(x.sheet, r, c) for r in range(x.r1, x.r2 + 1)
                for c in range(x.c1, x.c2 + 1)]

    def num(self, x) -> float:
        x = self.scalar(x)
        if x is None:
            return 0.0
        if isinstance(x, bool):
            return float(x)
        if isinstance(x, float):
            return x
        try:
            return float(x)
        except ValueError:
            raise XlError("#VALUE!") from None

    def text(self, x) -> str:
        x = self.scalar(x)
        if x is None:
            return ""
        if isinstance(x, bool):
            return str(x).upper()
        return f"{x:.15g}" if isinstance(x, float) else x


def _compare(a, b, op: str) -> bool:
    def blank(x, other):
        if x is None:
            return "" if isinstance(other, str) else (
                False if isinstance(other, bool) else 0.0)
        return x

    a, b = blank(a, b), blank(b, a)

    def rank(v):
        return 2 if isinstance(v, bool) else 1 if isinstance(v, str) else 0

    ka = (rank(a), a.lower() if isinstance(a, str) else a)
    kb = (rank(b), b.lower() if isinstance(b, str) else b)
    if ka[0] != kb[0]:
        ka, kb = (ka[0], 0), (kb[0], 0)
    return {"=": ka == kb, "<>": ka != kb, "<": ka < kb, ">": ka > kb,
            "<=": ka <= kb, ">=": ka >= kb}[op]


class Parser:
    """수식 하나를 바로 계산한다. IF·IFERROR 는 필요한 쪽만 계산한다."""

    def __init__(self, book: Workbook, sheet: str, text: str):
        self.b, self.sheet = book, sheet
        self.tok = []
        i = 0
        while i < len(text):
            m = TOKEN.match(text, i)
            if not m or m.end() == i:
                raise RuntimeError(f"{book.at}: 못 읽는 수식 …{text[i:i + 40]}")
            self.tok.append((m.lastgroup, m.group(m.lastgroup)))
            i = m.end()
        self.i = 0

    def peek(self):
        return self.tok[self.i] if self.i < len(self.tok) else (None, None)

    def eat(self, op=None):
        t = self.peek()
        if op is not None and t != ("op", op):
            raise RuntimeError(f"{self.b.at}: '{op}' 자리에 {t}")
        self.i += 1
        return t

    def parse(self):
        node = self.compare()
        if self.i != len(self.tok):
            raise RuntimeError(f"{self.b.at}: 남은 글자 {self.tok[self.i:][:4]}")
        return node()

    # 각 단계는 '나중에 계산할 함수' 를 돌려준다
    def _left(self, below, ops, fn):
        a = below()
        while self.peek()[0] == "op" and self.peek()[1] in ops:
            op, b = self.eat()[1], below()
            a = (lambda a=a, b=b, op=op: fn(a(), b(), op))
        return a

    def compare(self):
        return self._left(self.concat, ("=", "<>", "<", ">", "<=", ">="),
                          lambda a, b, op: _compare(self.b.scalar(a),
                                                    self.b.scalar(b), op))

    def concat(self):
        return self._left(self.add, ("&",),
                          lambda a, b, op: self.b.text(a) + self.b.text(b))

    def add(self):
        return self._left(self.mul, "+-", lambda a, b, op: (
            self.b.num(a) + self.b.num(b) if op == "+"
            else self.b.num(a) - self.b.num(b)))

    def mul(self):
        def f(a, b, op):
            a, b = self.b.num(a), self.b.num(b)
            if op == "*":
                return a * b
            if b == 0:
                raise XlError("#DIV/0!")
            return a / b
        return self._left(self.power, "*/", f)

    def power(self):
        def f(a, b, op):
            try:
                r = self.b.num(a) ** self.b.num(b)
            except (ZeroDivisionError, OverflowError):
                raise XlError("#NUM!") from None
            if isinstance(r, complex):
                raise XlError("#NUM!")
            return r
        return self._left(self.unary, "^", f)

    def unary(self):                    # 부호가 ^ 보다 먼저 묶인다
        if self.peek() in (("op", "-"), ("op", "+")):
            sign = self.eat()[1]
            x = self.unary()
            return (lambda: -self.b.num(x())) if sign == "-" else x
        x = self.span()
        while self.peek() == ("op", "%"):
            self.eat()
            x = (lambda x=x: self.b.num(x()) / 100)
        return x

    def span(self):
        a = self.atom()
        while self.peek() == ("op", ":"):
            self.eat()
            b = self.atom()

            def join(a=a, b=b):
                p, q = a(), b()
                return Ref(p.sheet, min(p.r1, q.r1), min(p.c1, q.c1),
                           max(p.r2, q.r2), max(p.c2, q.c2))
            a = join
        return a

    def atom(self):
        kind, v = self.eat()
        if kind == "num":
            return lambda: float(v)
        if kind == "str":
            return lambda: v[1:-1].replace('""', '"')
        if kind == "bool":
            return lambda: v == "TRUE"
        if kind == "ref":
            return lambda r=self.ref(v): r
        if kind == "func":
            args = []
            if self.peek() != ("op", ")"):
                args.append(self.compare())
                while self.peek() == ("op", ","):
                    self.eat()
                    args.append(self.compare())
            self.eat(")")
            fn = getattr(self, "f_" + v, None)
            if fn is None:
                raise RuntimeError(f"{self.b.at}: 모르는 함수 {v}")
            return lambda: fn(*args)
        if (kind, v) == ("op", "("):
            x = self.compare()
            self.eat(")")
            return x
        raise RuntimeError(f"{self.b.at}: 뜻밖의 {v}")

    def ref(self, text: str) -> Ref:
        sheet = self.sheet
        if "!" in text:
            sheet, text = text.rsplit("!", 1)
            sheet = sheet.strip("'").replace("''", "'")
        a, _, z = text.replace("$", "").partition(":")
        z = z or a
        if a.isalpha():
            return Ref(sheet, 1, column_index_from_string(a), 1048576,
                       column_index_from_string(z))
        (ca, ra), (cz, rz) = (re.match(r"([A-Z]+)(\d+)", t).groups()
                              for t in (a, z))
        return Ref(sheet, int(ra), column_index_from_string(ca), int(rz),
                   column_index_from_string(cz))

    # ------------------------------------------------------------ 함수
    def f_IF(self, c, a, b=lambda: False):
        t = self.b.scalar(c())
        if isinstance(t, str):
            raise XlError("#VALUE!")
        return a() if t else b()

    def f_IFERROR(self, a, b):
        try:
            x = self.b.scalar(a())
            return 0.0 if x is None else x
        except XlError:
            return b()

    def f_INDEX(self, ref, row, col=None):
        r = ref()
        i = int(self.b.num(row()))
        j = int(self.b.num(col())) if col else None
        nr, nc = r.r2 - r.r1 + 1, r.c2 - r.c1 + 1
        if j is None:
            i, j = (1, i) if nr == 1 else (i, 1)
        if not (1 <= i <= nr and 1 <= j <= nc):
            raise XlError("#REF!")
        return Ref(r.sheet, r.r1 + i - 1, r.c1 + j - 1, r.r1 + i - 1,
                   r.c1 + j - 1)

    def f_MATCH(self, what, where, kind=lambda: 1.0):
        x, ref = self.b.scalar(what()), where()
        vals = self.b.values(ref)
        if self.b.num(kind()) == 0:
            for i, v in enumerate(vals, 1):
                if v is not None and _compare(v, x, "="):
                    return float(i)
            raise XlError("#N/A")
        nums = [(i, v) for i, v in enumerate(vals, 1) if isinstance(v, float)]
        if any(b < a for (_i, a), (_j, b) in zip(nums, nums[1:])):
            self.b.warnings.add(f"{self.b.at}: MATCH 범위가 오름차순이 아니다 {ref}")
        hit = [i for i, v in nums if v <= x]
        if not hit:
            raise XlError("#N/A")
        return float(hit[-1])

    def _nums(self, args):
        out = []
        for a in args:
            x = a()
            out += ([v for v in self.b.values(x) if isinstance(v, float)]
                    if isinstance(x, Ref) else [self.b.num(x)])
        return out

    def f_MIN(self, *a):
        return min(self._nums(a), default=0.0)

    def f_MAX(self, *a):
        return max(self._nums(a), default=0.0)

    def f_COUNT(self, *a):
        return float(sum(isinstance(v, float) for x in a
                         for v in self.b.values(x())))

    def f_COUNTIF(self, ref, crit):
        c = self.b.scalar(crit())
        return float(sum(v is not None and _compare(v, c, "=")
                         for v in self.b.values(ref())))

    def f_AND(self, *a):
        return all([bool(self.b.scalar(x())) for x in a])

    def f_OR(self, *a):
        return any([bool(self.b.scalar(x())) for x in a])

    def f_NOT(self, a):
        return not self.b.scalar(a())

    def f_ISNUMBER(self, a):
        try:
            return isinstance(self.b.scalar(a()), float)
        except XlError:
            return False

    def f_TEXT(self, x, fmt):
        f = self.b.text(fmt())
        if not re.fullmatch(r"0(\.0+)?", f):
            raise RuntimeError(f"{self.b.at}: 모르는 서식 {f}")
        # 엑셀은 5 를 올림한다 (파이썬은 짝수 쪽으로 간다)
        n = len(f.partition(".")[2])
        v = self.b.num(x())
        q = math.floor(abs(v) * 10 ** n + 0.5) / 10 ** n
        return f"{math.copysign(q, v):.{n}f}"

    def f_ROUND(self, x, n):
        v, k = self.b.num(x()), int(self.b.num(n()))
        return math.copysign(math.floor(abs(v) * 10.0 ** k + 0.5) / 10.0 ** k, v)

    def f_PI(self):
        return math.pi

    def _math(self, fn, a):
        try:
            return fn(self.b.num(a()))
        except (ValueError, OverflowError):
            raise XlError("#NUM!") from None

    def f_SQRT(self, a):
        return self._math(math.sqrt, a)

    def f_EXP(self, a):
        return self._math(math.exp, a)

    def f_LN(self, a):
        return self._math(math.log, a)

    def f_SIN(self, a):
        return self._math(math.sin, a)

    def f_COS(self, a):
        return self._math(math.cos, a)

    def f_TAN(self, a):
        return self._math(math.tan, a)

    def f_ATAN(self, a):
        return self._math(math.atan, a)

    def f_ABS(self, a):
        return self._math(abs, a)

    def f_RADIANS(self, a):
        return self._math(math.radians, a)

    def f_DEGREES(self, a):
        return self._math(math.degrees, a)


def evaluate(path: str) -> tuple[dict, set[str]]:
    """모든 수식 칸을 푼다. {(시트, 행, 열): 값 또는 '#오류'}, 경고."""
    book = Workbook(path)
    out = {}
    for ws in book.wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                if isinstance(c.value, str) and c.value.startswith("="):
                    try:
                        v = book.cell(ws.title, c.row, c.column)
                    except XlError as e:
                        v = str(e)
                    out[(ws.title, c.row, c.column)] = v
    return out, book.warnings
