"""Tool katalog dan masking PII (FR-60, F48) lewat graph `ToolCallingAgent`, `FakeModel`, dan
database demo dengan katalog di `catalogs/`.

Acceptance F48: `FakeModel` memanggil `get_metric` dan menerima definisinya.
"""

import io
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver

from agent_service.agents.tool_calling import ToolCallingAgent
from agent_service.agents.tools.data import DataAccess, DataToolkit
from agent_service.core.env import EnvReader
from agent_service.datasource.model import DataSourceEntry
from agent_service.datasource.registry import DataSourceRegistry, load_entries
from agent_service.files.workspace import InMemoryWorkspace
from agent_service.harness.context import ContextBuilder
from agent_service.harness.runtime import HarnessContext
from agent_service.llm.fake import FakeModel
from agent_service.memory.artifacts import ArtifactRecord

CONFIG_DIR = Path(__file__).resolve().parents[3] / "server" / "config"
MAX_ROWS = 50
WORKSPACE_MAX_BYTES = 5_000_000
EMAIL_DOMAIN = "@example.com"


class NoPublisher:
    """`ArtifactPublisher` yang tidak dipakai tool data."""

    async def publish(
        self, owner_id: str, thread_id: str, filename: str, content: bytes
    ) -> ArtifactRecord:
        return ArtifactRecord("a", owner_id, thread_id, filename, "x", 0, "a", datetime.now(UTC))


@pytest.fixture
async def registry(demo_database_urls: dict[str, str]) -> AsyncIterator[DataSourceRegistry]:
    """Registry `datasources.yaml` repo beserta katalog, plus satu data source tanpa katalog."""
    env = EnvReader(
        environ={
            "DEMO_SHOP_DATABASE_URL": demo_database_urls["shop"],
            "DEMO_SENSORS_DATABASE_URL": demo_database_urls["sensors"],
        },
        env_file=None,
    )
    plain = DataSourceEntry(id="plain", description="No catalog", url_env="DEMO_SHOP_DATABASE_URL")
    entries = [*load_entries(CONFIG_DIR / "datasources.yaml"), plain]
    opened = DataSourceRegistry(entries, env, timeout_seconds=10, base_dir=CONFIG_DIR)
    await opened.open()
    yield opened
    await opened.close()


@pytest.fixture
def workspace() -> InMemoryWorkspace:
    return InMemoryWorkspace(max_file_bytes=WORKSPACE_MAX_BYTES)


def tool_call(tool_name: str, /, **args: object) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": tool_name, "args": dict(args), "id": "c1"}])


def project_config(*data_source_ids: str) -> RunnableConfig:
    return RunnableConfig(
        configurable={
            "thread_id": "t1",
            "user_id": "u1",
            "project_data_source_ids": list(data_source_ids),
        }
    )


async def run_tool(
    registry: DataSourceRegistry, workspace: InMemoryWorkspace, call: AIMessage, *ids: str
) -> ToolMessage:
    data = DataToolkit(DataAccess(registry, MAX_ROWS, profile_exact_max_rows=1_000_000))
    agent = ToolCallingAgent("analyst", "Analyst", [], ContextBuilder(), data=data)
    graph = agent.build(FakeModel(responses=[call, "done"]), InMemorySaver())
    context = HarnessContext(workspace, NoPublisher())
    config = project_config(*ids)
    result = await graph.ainvoke({"messages": [HumanMessage("go")]}, config, context=context)
    [message] = [m for m in result["messages"] if isinstance(m, ToolMessage)]
    return message


async def test_fake_model_calls_get_metric_and_receives_its_definition(
    registry: DataSourceRegistry, workspace: InMemoryWorkspace
) -> None:
    """Acceptance F48."""
    message = await run_tool(
        registry, workspace, tool_call("get_metric", name="gross_revenue"), "shop"
    )

    content = str(message.content)
    assert message.status != "error"
    assert "Expression: sum(order_items.quantity * order_items.unit_price)" in content
    assert "- orders.status = 'completed'" in content
    assert "Time column: orders.ordered_at (finest sensible grain: day)" in content
    assert "order_items.order_id = orders.order_id" in content
    assert "- region (customers.region)" in content


async def test_unknown_metric_is_an_error_listing_the_metrics(
    registry: DataSourceRegistry, workspace: InMemoryWorkspace
) -> None:
    message = await run_tool(registry, workspace, tool_call("get_metric", name="profit"), "shop")

    assert message.status == "error"
    assert "Available: order_count, completed_order_count, gross_revenue" in str(message.content)


@pytest.mark.parametrize("tool_name", ["list_metrics", "get_metric"])
async def test_data_sources_without_a_catalog_point_to_exploration(
    registry: DataSourceRegistry, workspace: InMemoryWorkspace, tool_name: str
) -> None:
    args = {"name": "x"} if tool_name == "get_metric" else {}
    message = await run_tool(registry, workspace, tool_call(tool_name, **args), "plain")

    assert "has no catalog" in str(message.content)


async def test_list_metrics_and_sources_show_catalog_hints(
    registry: DataSourceRegistry, workspace: InMemoryWorkspace
) -> None:
    metrics = await run_tool(registry, workspace, tool_call("list_metrics"), "sensors")
    sources = await run_tool(
        registry, workspace, tool_call("list_data_sources"), "sensors", "plain"
    )

    assert "- energy_used (kWh): Energy used." in str(metrics.content)
    assert "Dimensions:\n- site (sites.site_name)" in str(metrics.content)
    assert "Data notes:\n- Never average" in str(metrics.content)
    lines = str(sources.content).splitlines()
    assert lines[1].startswith("  Metrics: average_temperature,")
    assert lines[2].startswith("- plain: No catalog")


async def test_describe_table_adds_catalog_notes_and_hides_pii_samples(
    registry: DataSourceRegistry, workspace: InMemoryWorkspace
) -> None:
    customers = await run_tool(
        registry, workspace, tool_call("describe_table", table="customers"), "shop"
    )
    orders = await run_tool(
        registry, workspace, tool_call("describe_table", table="orders"), "shop"
    )

    content = str(customers.content)
    assert "- email (text): Contact email. Missing for some customers. [personal data" in content
    assert EMAIL_DOMAIN not in content
    assert "[masked]" in content
    assert "Catalog joins:\n- orders.customer_id = customers.customer_id" in content
    assert "Metrics using this table: order_count, completed_order_count" in str(orders.content)


async def test_profile_hides_pii_values_but_keeps_counts(
    registry: DataSourceRegistry, workspace: InMemoryWorkspace
) -> None:
    call = tool_call("profile_table", table="customers", columns=["email", "region"])

    message = await run_tool(registry, workspace, call, "shop")

    content = str(message.content)
    assert EMAIL_DOMAIN not in content
    assert "- email (text): nulls " in content and "values hidden (personal data)" in content
    assert "most common: " in content.split("- region")[1]


async def test_run_sql_masks_outputs_derived_from_pii_in_preview_and_parquet(
    registry: DataSourceRegistry, workspace: InMemoryWorkspace
) -> None:
    sql = (
        "WITH c AS (SELECT customer_id, lower(email) AS contact FROM customers) "
        "SELECT customer_id, contact FROM c WHERE contact IS NOT NULL ORDER BY 1 LIMIT 5"
    )

    message = await run_tool(registry, workspace, tool_call("run_sql", sql=sql, name="c"), "shop")

    content = str(message.content)
    assert "Masked columns (derived from personal data): contact" in content
    assert EMAIL_DOMAIN not in content
    saved = pq.read_table(io.BytesIO(await workspace.read("t1", "data/c.parquet"))).to_pylist()
    assert {row["contact"] for row in saved} == {"[masked]"}
    assert all(isinstance(row["customer_id"], int) for row in saved)


async def test_run_sql_allows_counting_pii_without_masking(
    registry: DataSourceRegistry, workspace: InMemoryWorkspace
) -> None:
    sql = "SELECT count(email) AS with_email, count(*) AS total FROM customers"

    message = await run_tool(registry, workspace, tool_call("run_sql", sql=sql, name="n"), "shop")

    assert "Masked columns" not in str(message.content)
    assert "| with_email | total |" in str(message.content)


async def test_untraceable_queries_are_rejected_only_where_pii_exists(
    registry: DataSourceRegistry, workspace: InMemoryWorkspace
) -> None:
    shop = tool_call("run_sql", sql="SELECT row_to_json(c) FROM customers AS c", name="x")
    sensors = tool_call("run_sql", sql="SELECT row_to_json(d) FROM devices AS d", name="x")

    rejected = await run_tool(registry, workspace, shop, "shop")
    allowed = await run_tool(registry, workspace, sensors, "sensors")

    assert rejected.status == "error"
    assert "whole-row reference" in str(rejected.content)
    assert allowed.status != "error"


async def test_database_errors_are_redacted_when_the_query_reads_pii(
    registry: DataSourceRegistry, workspace: InMemoryWorkspace
) -> None:
    sql = "SELECT customer_id FROM customers WHERE email::int > 0"

    message = await run_tool(registry, workspace, tool_call("run_sql", sql=sql, name="x"), "shop")

    assert message.status == "error"
    assert "SQLSTATE 22P02" in str(message.content)
    assert EMAIL_DOMAIN not in str(message.content)


async def test_search_schema_includes_catalog_matches(
    registry: DataSourceRegistry, workspace: InMemoryWorkspace
) -> None:
    call = tool_call("search_schema", keyword="revenue")

    message = await run_tool(registry, workspace, call, "shop")

    content = str(message.content)
    assert "Catalog:" in content
    assert "- metric gross_revenue: Money from completed orders" in content
