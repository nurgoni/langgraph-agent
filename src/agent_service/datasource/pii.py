"""`PiiGuard`: kolom hasil query mana yang berasal dari kolom bertanda `pii` (F48, FR-60).

Keputusan user F48: kolom hasil yang nilainya diturunkan dari kolom `pii` di-mask di output tool
(pratinjau dan Parquet), sedangkan `count(...)`, `IS NULL`, `WHERE`, dan `JOIN` pada kolom `pii`
tetap boleh. Analisanya memakai `qualify` sqlglot (expand `*`, resolusi alias, CTE, dan subquery)
lalu menelusuri scope sampai kolom tabel dasar.

Query yang tidak bisa dipastikan (rujukan seluruh baris seperti `row_to_json(t)`, tabel di luar
skema seperti `pg_stats`, `*` yang tidak bisa di-expand) ditolak, tapi hanya di data source yang
punya kolom `pii`. Tanpa kolom `pii`, guard tidak dipakai sama sekali.

>>> snapshot = SchemaSnapshot({"public.people": ("id", "email", "city")})
>>> guard = PiiGuard(snapshot, frozenset({("public.people", "email")}))
>>> guard.inspect("SELECT p.email AS contact, city FROM people AS p").masked_outputs
(True, False)
>>> guard.inspect("SELECT count(email), city FROM people GROUP BY city").masked_outputs
(False, False)
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

import sqlglot
from sqlglot import exp
from sqlglot.errors import OptimizeError, ParseError
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import Scope, build_scope

from agent_service.datasource.inspector import SchemaSnapshot
from agent_service.datasource.model import QueryRejectedError, QueryResult

SQL_DIALECT: Final = "postgres"
# Tipe kolom tidak memengaruhi resolusi nama, jadi semua kolom diberi tipe yang sama.
PLACEHOLDER_TYPE: Final = "text"
MASK_TEXT: Final = "[masked]"
UNVERIFIABLE_TEMPLATE: Final = (
    "This data source has columns marked as personal data, and the query could not be checked "
    "({reason}). Select columns explicitly, as table.column, from tables shown by describe_table."
)


@dataclass(frozen=True)
class PiiCheck:
    """Hasil analisa satu query.

    Attributes:
        masked_outputs: Per kolom hasil (urut posisi), apakah nilainya harus di-mask.
        reads_pii: Query merujuk kolom `pii` di mana pun (termasuk `WHERE`), jadi detail error
            database bisa memuat nilainya.
    """

    masked_outputs: tuple[bool, ...]
    reads_pii: bool


class _Unverifiable(Exception):
    """Bagian query yang alurnya ke kolom dasar tidak bisa dipastikan."""


class PiiGuard:
    """Menganalisa query `SELECT` terhadap kolom `pii` satu data source."""

    def __init__(self, snapshot: SchemaSnapshot, pii_columns: frozenset[tuple[str, str]]) -> None:
        """Inisialisasi guard.

        Args:
            snapshot: Skema database data source.
            pii_columns: Pasangan `(schema.table, kolom huruf kecil)` bertanda `pii`.
        """
        self._snapshot = snapshot
        self._pii = pii_columns
        self._schema = _sqlglot_schema(snapshot)

    def inspect(self, sql: str) -> PiiCheck:
        """Kolom hasil mana yang di-mask, dan apakah query membaca kolom `pii`.

        Args:
            sql: Query asli dari model yang sudah lolos `QueryGuard`.

        Raises:
            QueryRejectedError: Alur data query tidak bisa dipastikan.
        """
        try:
            root = self._root_scope(sql)
            analysis = _ScopeAnalysis(self._snapshot, self._pii, root)
            masked = tuple(analysis.output_sensitive(root, i) for i in range(_width(root)))
            return PiiCheck(masked, analysis.reads_pii())
        except _Unverifiable as error:
            raise QueryRejectedError(UNVERIFIABLE_TEMPLATE.format(reason=error)) from error

    def _root_scope(self, sql: str) -> Scope:
        """Parse, qualify, lalu bangun scope query."""
        try:
            parsed = sqlglot.parse_one(sql, read=SQL_DIALECT)
            qualified = qualify(parsed, schema=self._schema, dialect=SQL_DIALECT)
        except (ParseError, OptimizeError) as error:
            raise _Unverifiable(str(error).splitlines()[0]) from error
        root = build_scope(qualified)
        if root is None:
            raise _Unverifiable("not a query")
        return root


class _ScopeAnalysis:
    """Penelusuran scope satu query. Class karena semua langkah memakai indeks scope yang sama."""

    def __init__(
        self, snapshot: SchemaSnapshot, pii: frozenset[tuple[str, str]], root: Scope
    ) -> None:
        """Inisialisasi analisa dan indeks scope per node ekspresi."""
        self._snapshot = snapshot
        self._pii = pii
        self._scopes = {id(scope.expression): scope for scope in root.traverse()}

    def output_sensitive(self, scope: Scope, position: int) -> bool:
        """Apakah kolom hasil ke-`position` dari `scope` berasal dari kolom `pii`.

        Rujukan diri di CTE rekursif diarahkan sqlglot ke scope cabang anchor, jadi penelusuran
        tidak berputar. Cabang rekursif tetap diperiksa sebagai sisi kanan `UNION`.
        """
        return self._node_output_sensitive(scope.expression, position)

    def reads_pii(self) -> bool:
        """Apakah ada kolom di query yang langsung merujuk kolom `pii` tabel dasar."""
        for scope in self._scopes.values():
            for column in scope.columns:
                if self._base_column_is_pii(column, scope):
                    return True
        return False

    def _node_output_sensitive(self, node: exp.Expr, position: int) -> bool:
        """Kolom hasil ke-`position` dari node `SELECT` atau operasi set (`UNION`, ...)."""
        node = _unwrap(node)
        if isinstance(node, exp.SetOperation):
            left = self._node_output_sensitive(node.left, position)
            return left or self._node_output_sensitive(node.right, position)
        scope = self._scopes.get(id(node))
        if not isinstance(node, exp.Select) or scope is None:
            raise _Unverifiable("unsupported query shape")
        if position >= len(node.selects):
            raise _Unverifiable("column count mismatch")
        return self._expression_sensitive(node.selects[position], scope)

    def _expression_sensitive(self, node: exp.Expr, scope: Scope) -> bool:
        """Apakah nilai ekspresi bisa memuat nilai kolom `pii`."""
        if isinstance(node, exp.Count) or _is_null_test(node):
            return False
        if isinstance(node, exp.Star):
            raise _Unverifiable("a * that could not be expanded")
        if isinstance(node, exp.TableColumn):
            raise _Unverifiable(f"a whole-row reference {node.sql(dialect=SQL_DIALECT)}")
        if isinstance(node, exp.Query):
            return self._query_sensitive(node)
        if isinstance(node, exp.Column):
            return self._column_sensitive(node, scope)
        return any(self._expression_sensitive(child, scope) for child in node.iter_expressions())

    def _query_sensitive(self, node: exp.Query) -> bool:
        """Subquery di dalam ekspresi: sensitif jika salah satu kolom hasilnya sensitif."""
        width = len(_leftmost_select(node).selects)
        return any(self._node_output_sensitive(node, i) for i in range(width))

    def _column_sensitive(self, column: exp.Column, scope: Scope) -> bool:
        """Ikuti kolom ke sumbernya: tabel dasar, scope turunan, atau fungsi tabel."""
        if isinstance(column.this, exp.Star):
            raise _Unverifiable(f"{column.sql(dialect=SQL_DIALECT)} could not be expanded")
        source, source_scope = self._source_of(column, scope)
        if isinstance(source, exp.Table):
            if not isinstance(source.this, exp.Identifier):
                return self._contains_sensitive(source, source_scope)
            return self._table_column_is_pii(source, column.name)
        if source.is_udtf:
            return self._contains_sensitive(source.expression, source)
        names = _leftmost_select(source.expression).named_selects
        if column.name not in names:
            raise _Unverifiable(f"column {column.name!r} of a subquery could not be resolved")
        return self.output_sensitive(source, names.index(column.name))

    def _contains_sensitive(self, node: exp.Expr, scope: Scope) -> bool:
        """Fungsi tabel (`unnest`, `VALUES`, ...): sensitif jika argumennya sensitif."""
        columns = node.find_all(exp.Column)
        return any(self._column_sensitive(column, scope) for column in columns)

    def _source_of(self, column: exp.Column, scope: Scope) -> tuple[exp.Table | Scope, Scope]:
        """Sumber alias tabel kolom, dicari dari scope ini lalu scope induk (subquery korelasi)."""
        if not column.table:
            raise _Unverifiable(f"{column.name!r} is not a column of a known table")
        current: Scope | None = scope
        while current is not None:
            source = current.sources.get(column.table)
            if isinstance(source, exp.Table | Scope):
                return source, current
            current = current.parent
        raise _Unverifiable(f"the source of {column.sql(dialect=SQL_DIALECT)} is unknown")

    def _table_column_is_pii(self, table: exp.Table, column: str) -> bool:
        """Kolom tabel dasar: tabel harus ada di skema, lalu dicek terhadap daftar `pii`."""
        name = f"{table.db}.{table.name}" if table.db else table.name
        qualified = self._snapshot.resolve(name)
        if qualified is None:
            raise _Unverifiable(f"table {name!r} is not one of the readable tables")
        return (qualified, column.lower()) in self._pii

    def _base_column_is_pii(self, column: exp.Column, scope: Scope) -> bool:
        """Kolom yang langsung merujuk tabel dasar bertanda `pii` (tanpa mengikuti scope)."""
        try:
            source, _ = self._source_of(column, scope)
        except _Unverifiable:
            return False
        if not isinstance(source, exp.Table) or not isinstance(source.this, exp.Identifier):
            return False
        try:
            return self._table_column_is_pii(source, column.name)
        except _Unverifiable:
            return False


def mask_columns(result: QueryResult, masked: Sequence[bool]) -> QueryResult:
    """Ganti nilai kolom yang ditandai dengan `MASK_TEXT`. `NULL` tetap `NULL`.

    >>> masked = mask_columns(QueryResult(["a", "b"], ["text", "int4"], [("x", 1), (None, 2)]),
    ...                       [True, False])
    >>> list(masked.rows), list(masked.types)
    ([('[masked]', 1), (None, 2)], ['text', 'int4'])
    """
    if not any(masked):
        return result
    rows: list[tuple[object, ...]] = []
    for row in result.rows:
        rows.append(tuple(_mask(value, hide) for value, hide in zip(row, masked, strict=True)))
    types = [
        PLACEHOLDER_TYPE if hide else kind for kind, hide in zip(result.types, masked, strict=True)
    ]
    return QueryResult(result.columns, types, rows)


def masked_by_name(result: QueryResult, pii_names: frozenset[str]) -> list[bool]:
    """Penanda mask per kolom hasil berdasarkan nama kolom (untuk `SELECT *` satu tabel).

    >>> masked_by_name(QueryResult(["id", "Email"], ["int4", "text"], []), frozenset({"email"}))
    [False, True]
    """
    return [column.lower() in pii_names for column in result.columns]


def _mask(value: object, hide: bool) -> object:
    """Satu nilai: di-mask jika `hide` dan bukan `NULL`."""
    if hide and value is not None:
        return MASK_TEXT
    return value


def _is_null_test(node: exp.Expr) -> bool:
    """`x IS NULL` atau `x IS NOT NULL`: hanya membuka ada atau tidaknya nilai."""
    if isinstance(node, exp.Not):
        return _is_null_test(node.this)
    return isinstance(node, exp.Is) and isinstance(node.expression, exp.Null)


def _leftmost_select(node: exp.Expr) -> exp.Select:
    """`SELECT` paling kiri sebuah operasi set, yang menentukan nama kolom hasil."""
    node = _unwrap(node)
    while isinstance(node, exp.SetOperation):
        node = _unwrap(node.left)
    if not isinstance(node, exp.Select):
        raise _Unverifiable("unsupported query shape")
    return node


def _unwrap(node: exp.Expr) -> exp.Expr:
    """Isi query di dalam kurung (`exp.Subquery`), yang scope-nya dicatat pada `SELECT` dalamnya."""
    while isinstance(node, exp.Subquery):
        node = node.this
    return node


def _width(scope: Scope) -> int:
    """Jumlah kolom hasil scope teratas."""
    return len(_leftmost_select(scope.expression).selects)


def _sqlglot_schema(snapshot: SchemaSnapshot) -> dict[str, object]:
    """Skema bertingkat `{schema: {table: {kolom: tipe}}}` untuk `qualify`."""
    schema: dict[str, dict[str, dict[str, str]]] = {}
    for qualified, columns in snapshot.tables.items():
        db, _, table = qualified.partition(".")
        schema.setdefault(db, {})[table] = {column: PLACEHOLDER_TYPE for column in columns}
    return {db: tables for db, tables in schema.items()}


if __name__ == "__main__":
    demo = PiiGuard(
        SchemaSnapshot({"public.people": ("id", "email")}), frozenset({("public.people", "email")})
    )
    print(demo.inspect("WITH x AS (SELECT email AS e FROM people) SELECT e, 1 FROM x"))
