"""`GET /datasources` dan `ProjectSettings.data_source_ids` lewat API (FR-51).

Acceptance F48: katalog yang merujuk kolom yang tidak ada membuat data source unavailable, dan
service tetap start.
"""

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from agent_api.core.settings import ServerSettings
from agent_api.main import create_app
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.store.base import BaseStore

from agent_service.agents.base import AgentGraph, BaseAgent, Checkpointer
from agent_service.agents.chatbot import ChatbotAgent
from agent_service.memory.users import UserRecord
from agent_service.schema.datasources import DataSourceList
from agent_service.schema.projects import Project

REGISTRY_YAML = """\
data_sources:
  - id: shop
    description: Store orders
    url_env: TEST_SHOP_URL
  - id: sensors
    description: Sensor readings
    url_env: TEST_SENSORS_URL
  - id: offline
    description: Not configured
    url_env: TEST_OFFLINE_URL
"""


class DataSourceEchoAgent(BaseAgent):
    """Membalas dengan data source project dari `configurable`."""

    def build(
        self, model: BaseChatModel, checkpointer: Checkpointer, store: BaseStore | None = None
    ) -> AgentGraph:
        async def reply(state: MessagesState, config: RunnableConfig) -> dict[str, list[AIMessage]]:
            ids = config["configurable"].get("project_data_source_ids")
            return {"messages": [AIMessage(content=str(ids))]}

        # pyrefly tidak mengenali TypedDict sebagai TypedDictLike milik LangGraph.
        builder = StateGraph(MessagesState)  # pyrefly: ignore[bad-specialization]
        builder.add_node("reply", reply)
        builder.add_edge(START, "reply")
        builder.add_edge("reply", END)
        return builder.compile(checkpointer=checkpointer)


@pytest.fixture
async def data_client(
    database_url: str,
    demo_database_urls: dict[str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[tuple[AsyncClient, FastAPI]]:
    registry_file = tmp_path / "datasources.yaml"
    registry_file.write_text(REGISTRY_YAML, encoding="utf-8")
    monkeypatch.setenv("TEST_SHOP_URL", demo_database_urls["shop"])
    monkeypatch.setenv("TEST_SENSORS_URL", demo_database_urls["sensors"])
    monkeypatch.delenv("TEST_OFFLINE_URL", raising=False)
    settings = ServerSettings(
        _env_file=None,
        use_fake_model=True,
        database_url=database_url,
        data_sources_file=registry_file,
    )
    echo = DataSourceEchoAgent(agent_id="echo", description="Echoes project data sources")
    app = create_app(settings, agents=[ChatbotAgent(), echo], builtin_projects=[])
    async with app.router.lifespan_context(app):
        user = UserRecord(user_id="user-a", username="user-a", password_hash="", role="user")
        token = app.state.container.authenticator.issue_token(user).access_token
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://testserver",
            headers={"Authorization": f"Bearer {token}"},
        ) as client:
            yield client, app


async def test_datasources_lists_status_without_connection_details(
    data_client: tuple[AsyncClient, FastAPI], demo_database_urls: dict[str, str]
) -> None:
    client, _ = data_client

    response = await client.get("/datasources")

    assert response.status_code == 200
    listing = DataSourceList.model_validate(response.json())
    assert [(s.id, s.available) for s in listing.data_sources] == [
        ("shop", True),
        ("sensors", True),
        ("offline", False),
    ]
    assert listing.data_sources[2].error == "Environment variable TEST_OFFLINE_URL is not set."
    for url in demo_database_urls.values():
        assert url.split("@")[0] not in response.text


async def test_datasources_need_a_token(anonymous_client: AsyncClient) -> None:
    assert (await anonymous_client.get("/datasources")).status_code == 401


async def test_project_data_sources_are_validated_and_reach_the_run(
    data_client: tuple[AsyncClient, FastAPI],
) -> None:
    client, _ = data_client
    body = {"name": "Analysis", "base_agent_id": "echo", "settings": {"data_source_ids": ["shop"]}}

    created = await client.post("/projects", json=body)
    project = Project.model_validate(created.json())
    reply = await client.post(f"/projects/{project.id}/invoke", json={"message": "hi"})

    assert created.status_code == 201
    assert project.settings.data_source_ids == ["shop"]
    assert reply.json()["content"] == "['shop']"


async def test_unknown_data_sources_are_rejected_on_create_and_update(
    data_client: tuple[AsyncClient, FastAPI],
) -> None:
    client, _ = data_client
    unknown = {"data_source_ids": ["missing"]}

    created = await client.post(
        "/projects", json={"name": "A", "base_agent_id": "echo", "settings": unknown}
    )
    project = await client.post("/projects", json={"name": "B", "base_agent_id": "echo"})
    patched = await client.patch(f"/projects/{project.json()['id']}", json={"settings": unknown})

    assert created.status_code == 422
    assert "Unknown data sources: ['missing']" in created.text
    assert patched.status_code == 422


async def test_unavailable_but_registered_data_source_can_be_chosen(
    data_client: tuple[AsyncClient, FastAPI],
) -> None:
    client, _ = data_client
    body = {"name": "Later", "base_agent_id": "echo", "settings": {"data_source_ids": ["offline"]}}

    response = await client.post("/projects", json=body)

    assert response.status_code == 201


async def test_agent_routes_have_no_data_sources(data_client: tuple[AsyncClient, FastAPI]) -> None:
    client, _ = data_client

    response = await client.post("/echo/invoke", json={"message": "hi"})

    assert response.json()["content"] == "None"


BROKEN_CATALOG_YAML = """\
tables:
  - name: orders
    columns:
      - name: no_such_column
"""


async def test_invalid_catalog_makes_only_that_data_source_unavailable(
    database_url: str,
    demo_database_urls: dict[str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Acceptance F48: service tetap start, dan alasan unavailable menyebut masalah katalognya."""
    (tmp_path / "catalogs").mkdir()
    (tmp_path / "catalogs" / "shop.yaml").write_text(BROKEN_CATALOG_YAML, encoding="utf-8")
    registry_file = tmp_path / "datasources.yaml"
    registry_file.write_text(
        REGISTRY_YAML.replace(
            "    url_env: TEST_SHOP_URL\n",
            "    url_env: TEST_SHOP_URL\n    catalog: catalogs/shop.yaml\n",
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("TEST_SHOP_URL", demo_database_urls["shop"])
    monkeypatch.setenv("TEST_SENSORS_URL", demo_database_urls["sensors"])
    settings = ServerSettings(
        _env_file=None,
        use_fake_model=True,
        database_url=database_url,
        data_sources_file=registry_file,
    )
    app = create_app(settings, agents=[ChatbotAgent()], builtin_projects=[])

    async with app.router.lifespan_context(app):
        user = UserRecord(user_id="user-a", username="user-a", password_hash="", role="user")
        token = app.state.container.authenticator.issue_token(user).access_token
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://testserver",
            headers={"Authorization": f"Bearer {token}"},
        ) as client:
            response = await client.get("/datasources")

    listing = DataSourceList.model_validate(response.json())
    shop, sensors, _ = listing.data_sources
    assert (shop.available, sensors.available) == (False, True)
    assert shop.error == (
        "Invalid catalog catalogs/shop.yaml: column public.orders.no_such_column does not exist"
    )
