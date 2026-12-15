"""Tampilan data catalog (F48, FR-60) untuk tool data: metrik, catatan tabel, dan pencarian.

Transformasi murni dari `DataCatalog` ke teks untuk model, jadi berupa function (AGENTS.md § Class
vs Function). Tidak ada nama domain di sini: semua isi datang dari file katalog (NFR-13).
"""

from typing import Final

from agent_service.datasource.catalog import (
    CatalogColumn,
    CatalogTable,
    DataCatalog,
    Dimension,
    Join,
    Metric,
)

NO_CATALOG_TEXT: Final = (
    "This data source has no catalog, so there are no metric definitions. Explore it with "
    "search_schema, describe_table, and profile_table."
)
NO_METRICS_TEXT: Final = "The catalog of this data source defines no metrics."
PII_MARK: Final = "personal data, values are hidden"
METRIC_SQL_HINT: Final = (
    "Write your own SQL from this definition: keep the expression and every filter, and say so if "
    "you deviate from it."
)


def metric_names_hint(catalog: DataCatalog | None) -> str | None:
    """Petunjuk singkat di `list_data_sources`: nama metrik katalog, atau `None` tanpa metrik.

    >>> from agent_service.datasource.catalog import CatalogFile
    >>> from agent_service.datasource.inspector import SchemaSnapshot
    >>> file = CatalogFile(metrics=[Metric(name="rows", description="Rows.",
    ...                                    expression="count(*)", table="t")])
    >>> metric_names_hint(DataCatalog.build(file, SchemaSnapshot({"public.t": ("id",)}), "c"))
    'Metrics: rows (definitions via get_metric)'
    """
    if catalog is None or not catalog.metrics:
        return None
    names = ", ".join(metric.name for metric in catalog.metrics)
    return f"Metrics: {names} (definitions via get_metric)"


def render_metrics(catalog: DataCatalog | None) -> str:
    """Hasil `list_metrics`: metrik, dimensi, dan catatan kualitas tingkat data source."""
    if catalog is None:
        return NO_CATALOG_TEXT
    lines: list[str] = []
    if catalog.metrics:
        lines.append("Metrics:")
        for metric in catalog.metrics:
            unit = f" ({metric.unit})" if metric.unit else ""
            lines.append(f"- {metric.name}{unit}: {metric.description}")
    else:
        lines.append(NO_METRICS_TEXT)
    if catalog.dimensions:
        lines.append("\nDimensions:")
        lines.extend(_render_dimension(dimension) for dimension in catalog.dimensions)
    if catalog.notes:
        lines.append("\nData notes:")
        lines.extend(f"- {note}" for note in catalog.notes)
    return "\n".join(lines)


def render_metric(catalog: DataCatalog, metric: Metric) -> str:
    """Hasil `get_metric`: definisi lengkap, join yang relevan, dimensi, dan petunjuk SQL."""
    lines = [f"Metric {metric.name}: {metric.description}"]
    if metric.unit:
        lines.append(f"Unit: {metric.unit}")
    lines.append(f"Expression: {metric.expression}")
    lines.append(f"Base table: {metric.table}")
    if metric.filters:
        lines.append("Filters (always apply):")
        lines.extend(f"- {condition}" for condition in metric.filters)
    if metric.time_column:
        grain = f" (finest sensible grain: {metric.grain})" if metric.grain else ""
        lines.append(f"Time column: {metric.time_column}{grain}")
    joins = catalog.joins_for(catalog.metric_tables(metric))
    if joins:
        lines.append("Joins:")
        lines.extend(f"- {render_join(join)}" for join in joins)
    if catalog.dimensions:
        lines.append("Dimensions:")
        lines.extend(_render_dimension(dimension) for dimension in catalog.dimensions)
    lines.append(METRIC_SQL_HINT)
    return "\n".join(lines)


def render_join(join: Join) -> str:
    """Satu jalur join katalog.

    >>> render_join(Join(left="a.x_id", right="b.id", description="Each a has one b."))
    'a.x_id = b.id (many_to_one): Each a has one b.'
    """
    description = f": {join.description}" if join.description else ""
    return f"{join.left} = {join.right} ({join.relationship}){description}"


def column_note(column: CatalogColumn | None, comment: str | None) -> str:
    """Keterangan kolom di `describe_table`: deskripsi katalog (atau komentar database) dan PII.

    >>> column_note(CatalogColumn(name="email", description="Contact.", pii=True), "old")
    ': Contact. [personal data, values are hidden]'
    >>> column_note(None, "From the database.")
    ': From the database.'
    """
    description = column.description if column and column.description else comment
    parts: list[str] = []
    if description:
        parts.append(description)
    if column is not None and column.pii:
        parts.append(f"[{PII_MARK}]")
    return f": {' '.join(parts)}" if parts else ""


def catalog_column(table: CatalogTable | None, name: str) -> CatalogColumn | None:
    """Entri katalog untuk satu kolom tabel, tidak peka huruf besar."""
    if table is None:
        return None
    for column in table.columns:
        if column.name.lower() == name.lower():
            return column
    return None


def table_catalog_lines(catalog: DataCatalog, qualified_table: str) -> list[str]:
    """Bagian tambahan `describe_table`: catatan kualitas, join katalog, dan metrik tabel ini."""
    lines: list[str] = []
    table = catalog.table(qualified_table)
    if table is not None and table.notes:
        lines.append("\nData quality notes:")
        lines.extend(f"- {note}" for note in table.notes)
    joins = catalog.joins_for([qualified_table])
    if joins:
        lines.append("\nCatalog joins:")
        lines.extend(f"- {render_join(join)}" for join in joins)
    metrics = [m.name for m in catalog.metrics if qualified_table in catalog.metric_tables(m)]
    if metrics:
        lines.append(f"\nMetrics using this table: {', '.join(metrics)} (see get_metric)")
    return lines


def search_catalog(catalog: DataCatalog, keyword: str) -> list[str]:
    """Baris `search_schema` dari katalog: metrik, dimensi, tabel, dan kolom yang cocok."""
    needle = keyword.strip().lower()
    if not needle:
        return []
    lines: list[str] = []
    for metric in catalog.metrics:
        if _contains(needle, metric.name, metric.description):
            lines.append(f"- metric {metric.name}: {metric.description}")
    for dimension in catalog.dimensions:
        if _contains(needle, dimension.name, dimension.description):
            lines.append(f"- dimension {_render_dimension(dimension)[2:]}")
    for table in _described_tables(catalog):
        lines.extend(_search_table(needle, table))
    return lines


def _search_table(needle: str, table: CatalogTable) -> list[str]:
    """Tabel dan kolom katalog yang deskripsinya memuat `needle`."""
    lines: list[str] = []
    if _contains(needle, table.description):
        lines.append(f"- table {table.name}: {table.description}")
    for column in table.columns:
        if _contains(needle, column.description):
            lines.append(f"- column {table.name}.{column.name}: {column.description}")
    return lines


def _described_tables(catalog: DataCatalog) -> list[CatalogTable]:
    """Tabel katalog yang dikenal skema, urut nama `schema.table`."""
    tables: list[CatalogTable] = []
    for qualified in sorted(catalog.snapshot.tables):
        table = catalog.table(qualified)
        if table is not None:
            tables.append(table)
    return tables


def _render_dimension(dimension: Dimension) -> str:
    """Satu dimensi: nama, kolom, dan deskripsi."""
    description = f": {dimension.description}" if dimension.description else ""
    return f"- {dimension.name} ({dimension.column}){description}"


def _contains(needle: str, *texts: str | None) -> bool:
    """Cek apakah salah satu teks memuat `needle` (huruf kecil)."""
    return any(text is not None and needle in text.lower() for text in texts)
