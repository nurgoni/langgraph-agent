"""`DataCatalog` (FR-60, F48): validasi terhadap skema, loader file, dan katalog dataset demo."""

from collections.abc import Mapping
from pathlib import Path

import pytest

from agent_service.core.env import EnvReader
from agent_service.datasource.catalog import CatalogFile, DataCatalog, load_catalog_file
from agent_service.datasource.inspector import SchemaSnapshot
from agent_service.datasource.model import InvalidCatalogError, MetricNotFoundError
from agent_service.datasource.registry import DataSourceRegistry, load_entries

CONFIG_DIR = Path(__file__).resolve().parents[2] / "server" / "config"
SNAPSHOT = SchemaSnapshot(
    {
        "public.orders": ("order_id", "customer_id", "status", "placed_at"),
        "public.lines": ("line_id", "order_id", "amount"),
        "public.customers": ("customer_id", "email"),
    }
)
VALID = {
    "tables": [
        {"name": "customers", "columns": [{"name": "email", "pii": True}]},
        {"name": "public.orders", "description": "Orders.", "notes": ["Some are test orders."]},
    ],
    "metrics": [
        {
            "name": "revenue",
            "description": "Money in.",
            "expression": "sum(lines.amount)",
            "table": "lines",
            "filters": ["orders.status = 'done'"],
            "time_column": "orders.placed_at",
            "grain": "day",
        },
        {
            "name": "order_count",
            "description": "Orders.",
            "expression": "count(*)",
            "table": "orders",
        },
    ],
    "dimensions": [{"name": "status", "column": "orders.status"}],
    "joins": [{"left": "lines.order_id", "right": "orders.order_id"}],
}

BASE_METRIC = {"name": "m", "description": "M.", "expression": "count(*)", "table": "orders"}


def build(content: Mapping[str, object]) -> DataCatalog:
    return DataCatalog.build(CatalogFile.model_validate(content), SNAPSHOT, "catalogs/test.yaml")


def with_metric(**changes: object) -> dict[str, object]:
    return {"metrics": [{**BASE_METRIC, **changes}]}


def test_valid_catalog_resolves_tables_pii_metrics_and_joins() -> None:
    catalog = build(VALID)

    assert catalog.pii_columns == frozenset({("public.customers", "email")})
    assert catalog.pii_columns_of("public.orders") == frozenset()
    assert catalog.table("public.orders") is not None
    assert catalog.metric("Revenue").expression == "sum(lines.amount)"
    assert catalog.metric_tables(catalog.metric("revenue")) == ["public.lines", "public.orders"]
    assert [join.left for join in catalog.joins_for(["public.orders"])] == ["lines.order_id"]


def test_unknown_metric_lists_the_available_ones() -> None:
    with pytest.raises(MetricNotFoundError, match="Available: revenue, order_count"):
        build(VALID).metric("profit")


@pytest.mark.parametrize(
    ("content", "issue"),
    [
        ({"tables": [{"name": "missing"}]}, "table 'missing' does not exist"),
        (
            {"tables": [{"name": "orders", "columns": [{"name": "total"}]}]},
            "column public.orders.total does not exist",
        ),
        (with_metric(table="nowhere"), "metric 'm' table 'nowhere' does not exist"),
        (with_metric(expression="sum(lines.total)"), "lines.total, which does not exist"),
        (with_metric(expression="sum(amount"), "could not be parsed"),
        (with_metric(expression="(SELECT 1)"), "must be an expression, not a query"),
        (with_metric(filters=["state = 'x'"]), "filter refers to state"),
        (with_metric(time_column="orders.created_at"), "time_column refers to orders.created_at"),
        (with_metric(expression="sum(refunds.amount)"), "whose table does not exist"),
        ({"dimensions": [{"name": "d", "column": "orders.region"}]}, "dimension 'd'"),
        ({"joins": [{"left": "lines.order_id", "right": "orders.id"}]}, "orders.id"),
        (
            {"metrics": [BASE_METRIC, BASE_METRIC]},
            "duplicate metric names: m",
        ),
    ],
)
def test_references_that_do_not_match_the_schema_are_reported(
    content: Mapping[str, object], issue: str
) -> None:
    with pytest.raises(InvalidCatalogError, match="Invalid catalog catalogs/test.yaml") as caught:
        build(content)

    assert issue in str(caught.value)


def test_many_issues_are_summarised() -> None:
    content = {"tables": [{"name": f"t{index}"} for index in range(8)]}

    with pytest.raises(InvalidCatalogError, match="and 3 more"):
        build(content)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("tables: [", "Invalid catalog demo.yaml"),
        ("metrics:\n  - name: m\n    description: x\n    expression: count(*)\n", "table"),
        ("tables: []\nextra: 1\n", "Invalid catalog demo.yaml"),
        ("metrics:\n  - {name: Bad Name, description: x, expression: x, table: t}\n", "name"),
    ],
)
def test_broken_catalog_files_fail_with_the_file_name(
    tmp_path: Path, text: str, message: str
) -> None:
    path = tmp_path / "demo.yaml"
    path.write_text(text, encoding="utf-8")

    with pytest.raises(InvalidCatalogError, match=message):
        load_catalog_file(path, "demo.yaml")


def test_missing_catalog_file_is_reported_by_its_label(tmp_path: Path) -> None:
    with pytest.raises(InvalidCatalogError, match="Catalog file catalogs/x.yaml was not found"):
        load_catalog_file(tmp_path / "x.yaml", "catalogs/x.yaml")


async def test_repo_catalogs_match_both_demo_databases(demo_database_urls: dict[str, str]) -> None:
    """Katalog di `catalogs/` valid terhadap database demo hasil seed, dengan kode yang sama."""
    env = EnvReader(
        environ={
            "DEMO_SHOP_DATABASE_URL": demo_database_urls["shop"],
            "DEMO_SENSORS_DATABASE_URL": demo_database_urls["sensors"],
        },
        env_file=None,
    )
    entries = load_entries(CONFIG_DIR / "datasources.yaml")
    registry = DataSourceRegistry(entries, env, timeout_seconds=10, base_dir=CONFIG_DIR)

    await registry.open()
    try:
        assert [(s.id, s.error) for s in registry.statuses()] == [
            ("shop", None),
            ("sensors", None),
        ]
        shop = registry.catalog("shop")
        sensors = registry.catalog("sensors")
        assert shop is not None and sensors is not None
        assert shop.pii_columns == frozenset({("public.customers", "email")})
        assert sensors.pii_columns == frozenset()
        assert "gross_revenue" in [metric.name for metric in shop.metrics]
        assert "energy_used" in [metric.name for metric in sensors.metrics]
    finally:
        await registry.close()
