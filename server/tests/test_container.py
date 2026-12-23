import pytest
from agent_api.container import (
    DefaultAgentNotRegisteredError,
    build_blueprint,
    build_container,
)
from agent_api.core.settings import ServerSettings

from agent_service.agents.chatbot import ChatbotAgent


async def test_container_is_built_without_a_web_app(settings: ServerSettings) -> None:
    blueprint = build_blueprint(settings, agents=[ChatbotAgent()], builtin_projects=[])

    async with build_container(blueprint) as container:
        assert container.agent_registry.is_available("chatbot")
        assert container.default_agent_id == "chatbot"
        assert container.settings is settings


def test_blueprint_rejects_an_unknown_default_agent(settings: ServerSettings) -> None:
    with pytest.raises(DefaultAgentNotRegisteredError, match="missing"):
        build_blueprint(settings, agents=[ChatbotAgent()], default_agent_id="missing")
