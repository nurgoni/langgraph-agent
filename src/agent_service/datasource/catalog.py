"""`DataCatalog`: semantic layer terstruktur per data source (FR-60, ADR 0006).

Satu file YAML per data source berisi deskripsi tabel dan kolom, penanda kolom `pii`, metrik,
dimensi, join, dan catatan kualitas data. Katalog divalidasi saat data source dibuka terhadap
`SchemaSnapshot`: tabel dan kolom yang dirujuk harus ada, dan ekspresi metrik serta filter harus
bisa diparse `sqlglot`. Katalog bukan compiler metrik: model menulis SQL sendiri dari definisinya.

>>> snapshot = SchemaSnapshot({"public.orders": ("order_id", "status", "amount")})
>>> file = CatalogFile.model_validate({
...     "tables": [{"name": "orders", "columns": [{"name": "status", "description": "State."}]}],
...     "metrics": [{"name": "revenue", "description": "Money in.", "expression": "sum(amount)",
...                  "table": "orders", "filters": ["status = 'completed'"]}],
... })
>>> catalog = DataCatalog.build(file, snapshot, "catalogs/demo.yaml")
>>> catalog.metric("revenue").expression
'sum(amount)'
>>> DataCatalog.build(file, SchemaSnapshot({}), "catalogs/demo.yaml")
Traceback (most recent call last):
...
agent_service.datasource.model.InvalidCatalogError: Invalid catalog catalogs/demo.yaml: \
table 'orders' does not exist or cannot be read; ...
"""

from collections.abc import Iterable, Sequence
from enum import StrEnum
from pathlib import Path
from typing import Final

import sqlglot
import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlglot import exp
from sqlglot.errors import ParseError

from agent_service.datasource.inspector import SchemaSnapshot
from agent_service.datasource.model import InvalidCatalogError, MetricNotFoundError

FILE_ENCODING: Final = "utf-8"
SQL_DIALECT: Final = "postgres"
NAME_PATTERN: Final = r"^[a-z][a-z0-9_]*$"
NAME_MAX_LENGTH: Final = 64
TEXT_MAX_LENGTH: Final = 2000
MAX_REPORTED_ISSUES: Final = 5


class TimeGrain(StrEnum):
    """Grain waktu paling halus yang masuk akal untuk sebuah metrik."""

    HOUR = "hour"
    DAY = "day"
    WEEK = "week"
    MONTH = "month"
    QUARTER = "quarter"
    YEAR = "year"


class Relationship(StrEnum):
    """Kardinalitas join dari sisi kiri ke kanan."""

    MANY_TO_ONE = "many_to_one"
    ONE_TO_ONE = "one_to_one"
    ONE_TO_MANY = "one_to_many"


class _CatalogModel(BaseModel):
    """Basis model katalog: field asing ditolak supaya salah ketik ketahuan."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class CatalogColumn(_CatalogModel):
    """Arti satu kolom, dan apakah nilainya data pribadi (`pii`)."""

    name: str = Field(min_length=1)
    description: str | None = Field(default=None, max_length=TEXT_MAX_LENGTH)
    pii: bool = False


class CatalogTable(_CatalogModel):
    """Deskripsi tabel, kolom yang dijelaskan, dan catatan kualitas datanya."""

    name: str = Field(min_length=1)
    description: str | None = Field(default=None, max_length=TEXT_MAX_LENGTH)
    columns: list[CatalogColumn] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class Metric(_CatalogModel):
    """Definisi metrik: ekspresi agregat di atas tabel dasar, filter wajib, dan kolom waktu."""

    name: str = Field(pattern=NAME_PATTERN, max_length=NAME_MAX_LENGTH)
    description: str = Field(min_length=1, max_length=TEXT_MAX_LENGTH)
    expression: str = Field(min_length=1)
    table: str = Field(min_length=1)
    filters: list[str] = Field(default_factory=list)
    time_column: str | None = None
    grain: TimeGrain | None = None
    unit: str | None = None


class Dimension(_CatalogModel):
    """Kolom yang lazim dipakai untuk mengelompokkan atau memfilter metrik."""

    name: str = Field(pattern=NAME_PATTERN, max_length=NAME_MAX_LENGTH)
    column: str = Field(min_length=1)
    description: str | None = Field(default=None, max_length=TEXT_MAX_LENGTH)


class Join(_CatalogModel):
    """Jalur join `left = right` (keduanya `table.column`), termasuk yang tanpa foreign key."""

    left: str = Field(min_length=1)
    right: str = Field(min_length=1)
    relationship: Relationship = Relationship.MANY_TO_ONE
    description: str | None = Field(default=None, max_length=TEXT_MAX_LENGTH)


class CatalogFile(_CatalogModel):
    """Isi satu file katalog."""

    tables: list[CatalogTable] = Field(default_factory=list)
    metrics: list[Metric] = Field(default_factory=list)
    dimensions: list[Dimension] = Field(default_factory=list)
    joins: list[Join] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


def load_catalog_file(path: Path, label: str) -> CatalogFile:
    """Baca file katalog.

    Args:
        path: Lokasi file.
        label: Nama file untuk pesan error (path relatif dari registry, bukan path server).

    Raises:
        InvalidCatalogError: File tidak ada, YAML rusak, atau field tidak valid.
    """
    try:
        raw = yaml.safe_load(path.read_text(encoding=FILE_ENCODING)) or {}
        return CatalogFile.model_validate(raw)
    except FileNotFoundError as error:
        raise InvalidCatalogError(f"Catalog file {label} was not found.") from error
    except ValidationError as error:
        raise InvalidCatalogError(f"Invalid catalog {label}: {_field_errors(error)}") from error
    except yaml.YAMLError as error:
        detail = str(error).splitlines()[0]
        raise InvalidCatalogError(f"Invalid catalog {label}: {detail}") from error


def _field_errors(error: ValidationError) -> str:
    """Ringkasan error Pydantic: lokasi field dan pesannya, maksimal `MAX_REPORTED_ISSUES`.

    >>> try:
    ...     CatalogFile.model_validate({"metrics": [{"name": "m"}], "extra": 1})
    ... except ValidationError as caught:
    ...     print(_field_errors(caught))
    metrics.0.description: Field required; metrics.0.expression: Field required; ...
    """
    parts: list[str] = []
    for item in error.errors()[:MAX_REPORTED_ISSUES]:
        location = ".".join(str(part) for part in item["loc"])
        parts.append(f"{location}: {item['msg']}")
    return "; ".join(parts)


class DataCatalog:
    """Katalog yang sudah divalidasi terhadap skema database satu data source.

    Nama tabel disimpan dalam bentuk `schema.table` hasil resolusi, supaya tool bisa mencocokkan
    tabel dari `describe_table` dan analisa PII tanpa menebak schema.
    """

    def __init__(
        self, file: CatalogFile, snapshot: SchemaSnapshot, tables: dict[str, CatalogTable]
    ) -> None:
        """Inisialisasi katalog. Pakai `build`, yang memvalidasi lebih dulu.

        Args:
            file: Isi file katalog.
            snapshot: Skema database saat data source dibuka.
            tables: Tabel katalog per nama `schema.table`.
        """
        self._file = file
        self._snapshot = snapshot
        self._tables = tables

    @classmethod
    def build(cls, file: CatalogFile, snapshot: SchemaSnapshot, label: str) -> "DataCatalog":
        """Validasi `file` terhadap `snapshot`, lalu buat katalog.

        Raises:
            InvalidCatalogError: Ada rujukan yang tidak cocok dengan skema, dengan daftar masalah.
        """
        issues = CatalogValidator(snapshot).issues(file)
        if issues:
            shown = "; ".join(issues[:MAX_REPORTED_ISSUES])
            more = len(issues) - MAX_REPORTED_ISSUES
            suffix = f"; and {more} more" if more > 0 else ""
            raise InvalidCatalogError(f"Invalid catalog {label}: {shown}{suffix}")
        tables: dict[str, CatalogTable] = {}
        for table in file.tables:
            qualified = snapshot.resolve(table.name)
            if qualified is not None:
                tables[qualified] = table
        return cls(file, snapshot, tables)

    @property
    def snapshot(self) -> SchemaSnapshot:
        """Skema database yang dipakai saat validasi."""
        return self._snapshot

    @property
    def metrics(self) -> list[Metric]:
        """Semua metrik, urut sesuai file."""
        return list(self._file.metrics)

    @property
    def dimensions(self) -> list[Dimension]:
        """Semua dimensi, urut sesuai file."""
        return list(self._file.dimensions)

    @property
    def notes(self) -> list[str]:
        """Catatan kualitas data tingkat data source."""
        return list(self._file.notes)

    @property
    def pii_columns(self) -> frozenset[tuple[str, str]]:
        """Pasangan `(schema.table, kolom)` yang bertanda `pii`, nama kolom huruf kecil."""
        marked: set[tuple[str, str]] = set()
        for qualified, table in self._tables.items():
            for column in table.columns:
                if column.pii:
                    marked.add((qualified, column.name.lower()))
        return frozenset(marked)

    def table(self, qualified_table: str) -> CatalogTable | None:
        """Entri katalog untuk tabel `schema.table`, atau `None` jika tidak dijelaskan."""
        return self._tables.get(qualified_table)

    def pii_columns_of(self, qualified_table: str) -> frozenset[str]:
        """Nama kolom (huruf kecil) bertanda `pii` di satu tabel."""
        return frozenset(column for table, column in self.pii_columns if table == qualified_table)

    def metric(self, name: str) -> Metric:
        """Metrik bernama `name` (tidak peka huruf besar).

        Raises:
            MetricNotFoundError: Metrik tidak ada, dengan daftar nama yang tersedia.
        """
        for metric in self._file.metrics:
            if metric.name == name.strip().lower():
                return metric
        available = ", ".join(metric.name for metric in self._file.metrics) or "none"
        raise MetricNotFoundError(f"Metric {name!r} is not in the catalog. Available: {available}.")

    def joins_for(self, tables: Iterable[str]) -> list[Join]:
        """Join yang salah satu sisinya menyentuh salah satu tabel `schema.table` di `tables`."""
        wanted = set(tables)
        selected: list[Join] = []
        for join in self._file.joins:
            sides = {self._table_of(join.left), self._table_of(join.right)}
            if sides & wanted:
                selected.append(join)
        return selected

    def metric_tables(self, metric: Metric) -> list[str]:
        """Tabel `schema.table` yang dirujuk metrik: tabel dasar, ekspresi, filter, kolom waktu."""
        found = [self._snapshot.resolve(metric.table)]
        texts = [metric.expression, *metric.filters]
        for text in texts:
            for column in _parse_columns(text):
                if column.table:
                    found.append(self._snapshot.resolve(_column_table(column)))
        if metric.time_column and "." in metric.time_column:
            found.append(self._table_of(metric.time_column))
        unique: list[str] = []
        for table in found:
            if table is not None and table not in unique:
                unique.append(table)
        return unique

    def _table_of(self, column_ref: str) -> str | None:
        """Tabel `schema.table` dari rujukan `table.column`."""
        return self._snapshot.resolve(column_ref.rpartition(".")[0])


class CatalogValidator:
    """Mengumpulkan semua rujukan katalog yang tidak cocok dengan skema database.

    Class karena setiap pemeriksaan memakai snapshot dan daftar masalah yang sama.
    """

    def __init__(self, snapshot: SchemaSnapshot) -> None:
        """Inisialisasi validator.

        Args:
            snapshot: Skema database data source.
        """
        self._snapshot = snapshot
        self._issues: list[str] = []

    def issues(self, file: CatalogFile) -> list[str]:
        """Daftar masalah di `file`, kosong jika katalog cocok dengan skema."""
        self._issues = []
        for table in file.tables:
            self._check_table(table)
        for metric in file.metrics:
            self._check_metric(metric)
        for dimension in file.dimensions:
            self._check_column_ref(dimension.column, None, f"dimension {dimension.name!r}")
        for join in file.joins:
            label = f"join {join.left} = {join.right}"
            self._check_column_ref(join.left, None, label)
            self._check_column_ref(join.right, None, label)
        self._check_unique("metric", [metric.name for metric in file.metrics])
        self._check_unique("dimension", [dimension.name for dimension in file.dimensions])
        return list(self._issues)

    def _check_table(self, table: CatalogTable) -> None:
        """Tabel harus ada, begitu juga setiap kolom yang dijelaskan."""
        qualified = self._resolve_table(table.name, "table")
        if qualified is None:
            return
        for column in table.columns:
            if not self._snapshot.has_column(qualified, column.name):
                self._issues.append(f"column {qualified}.{column.name} does not exist")

    def _check_metric(self, metric: Metric) -> None:
        """Tabel dasar, ekspresi, filter, dan kolom waktu metrik harus cocok dengan skema."""
        label = f"metric {metric.name!r}"
        base = self._resolve_table(metric.table, label + " table")
        self._check_sql(metric.expression, base, f"{label} expression")
        for condition in metric.filters:
            self._check_sql(condition, base, f"{label} filter")
        if metric.time_column:
            self._check_column_ref(metric.time_column, base, f"{label} time_column")

    def _check_sql(self, text: str, base: str | None, label: str) -> None:
        """Ekspresi SQL harus bisa diparse, bukan query, dan semua kolomnya ada."""
        try:
            parsed = sqlglot.parse_one(text, read=SQL_DIALECT)
        except ParseError:
            self._issues.append(f"{label} {text!r} could not be parsed")
            return
        if isinstance(parsed, exp.Query) or parsed.find(exp.Query) is not None:
            self._issues.append(f"{label} {text!r} must be an expression, not a query")
            return
        for column in parsed.find_all(exp.Column):
            table = self._snapshot.resolve(_column_table(column)) if column.table else base
            self._check_column(table, column.name, label, column.sql(dialect=SQL_DIALECT))

    def _check_column_ref(self, ref: str, base: str | None, label: str) -> None:
        """Rujukan `table.column`, atau `column` di tabel `base`, harus ada."""
        table_name, _, column = ref.strip().rpartition(".")
        table = self._snapshot.resolve(table_name) if table_name else base
        self._check_column(table, column, label, ref)

    def _check_column(self, table: str | None, column: str, label: str, shown: str) -> None:
        """Catat masalah jika tabel tidak dikenal atau kolomnya tidak ada."""
        if table is None:
            self._issues.append(f"{label} refers to {shown}, whose table does not exist")
            return
        if not self._snapshot.has_column(table, column):
            self._issues.append(f"{label} refers to {shown}, which does not exist in {table}")

    def _resolve_table(self, name: str, label: str) -> str | None:
        """Nama `schema.table`, atau catat masalah jika tabel tidak ada."""
        qualified = self._snapshot.resolve(name)
        if qualified is None:
            self._issues.append(f"{label} {name!r} does not exist or cannot be read")
        return qualified

    def _check_unique(self, kind: str, names: Sequence[str]) -> None:
        """Nama metrik atau dimensi tidak boleh ganda."""
        duplicates = sorted({name for name in names if names.count(name) > 1})
        if duplicates:
            self._issues.append(f"duplicate {kind} names: {', '.join(duplicates)}")


def _parse_columns(text: str) -> list[exp.Column]:
    """Kolom yang dirujuk ekspresi SQL yang sudah lolos validasi."""
    return list(sqlglot.parse_one(text, read=SQL_DIALECT).find_all(exp.Column))


def _column_table(column: exp.Column) -> str:
    """Nama tabel (`schema.table` jika ada schema) dari kolom sqlglot.

    >>> _column_table(sqlglot.parse_one("public.orders.status"))
    'public.orders'
    """
    return f"{column.db}.{column.table}" if column.db else column.table


if __name__ == "__main__":
    example = CatalogFile(
        metrics=[Metric(name="rows", description="Row count.", expression="count(*)", table="t")]
    )
    print(DataCatalog.build(example, SchemaSnapshot({"public.t": ("id",)}), "demo").metrics)
