import json
from types import SimpleNamespace

import pytest

from app.api import dependencies
from app.llm_service.anthropic_client import (
    PROPONER_ACCION_TOOL,
    TOOL_NAME,
    AnthropicClient,
)
from app.llm_service.client import OllamaClient
from app.llm_service.domain.models import LLMContext
from app.llm_service.service import LLMService

VALID_INPUT = {
    "source": "llm",
    "action_type": "device_control",
    "description": "Encender la luz de la sala",
    "parameters": {"device_id": "light.living_room", "state": "on"},
    "risk_level": "low",
    "requires_confirmation": False,
}


def _tool_use(input_data, name=TOOL_NAME):
    return SimpleNamespace(type="tool_use", name=name, input=input_data, id="tu_1")


def _text(text):
    return SimpleNamespace(type="text", text=text)


class FakeMessages:
    def __init__(self, content):
        self._content = content
        self.last_kwargs = None

    def create(self, **kwargs):
        self.last_kwargs = kwargs
        return SimpleNamespace(content=self._content, stop_reason="tool_use")


def _fake_sdk_client(content):
    return SimpleNamespace(messages=FakeMessages(content))


class TestAnthropicClient:
    def setup_method(self):
        self.context = LLMContext(user_input="enciende la luz de la sala")

    def test_tool_use_valido_produce_proposed_action(self):
        sdk = _fake_sdk_client([_tool_use(VALID_INPUT)])
        service = LLMService(AnthropicClient(client=sdk, model="claude-sonnet-5-5"))

        result = service.propose(self.context)

        assert result.error is None
        assert result.parsed_action is not None
        assert result.parsed_action.action_type.value == "device_control"
        assert result.parsed_action.parameters["device_id"] == "light.living_room"
        assert json.loads(result.raw_text) == VALID_INPUT

    def test_declara_la_herramienta_y_el_modelo(self):
        sdk = _fake_sdk_client([_tool_use(VALID_INPUT)])
        client = AnthropicClient(client=sdk, model="claude-sonnet-5-5")

        client.generate("hola")

        kwargs = sdk.messages.last_kwargs
        assert kwargs["model"] == "claude-sonnet-5-5"
        assert kwargs["tools"] == [PROPONER_ACCION_TOOL]
        assert kwargs["tools"][0]["input_schema"]["type"] == "object"
        assert kwargs["tool_choice"]["disable_parallel_tool_use"] is True
        assert kwargs["messages"][0]["content"] == "hola"

    def test_sin_tool_use_se_descarta(self):
        sdk = _fake_sdk_client([_text("No puedo ayudarte con eso.")])
        service = LLMService(AnthropicClient(client=sdk))

        result = service.propose(self.context)

        assert result.parsed_action is None
        assert result.error is not None
        assert result.raw_text == "No puedo ayudarte con eso."

    def test_input_invalido_se_descarta(self):
        bad = {**VALID_INPUT, "action_type": "launch_rockets"}
        sdk = _fake_sdk_client([_tool_use(bad)])
        service = LLMService(AnthropicClient(client=sdk))

        result = service.propose(self.context)

        assert result.parsed_action is None
        assert result.error is not None

    def test_error_de_api_se_reporta_como_fallo(self):
        class Failing:
            def create(self, **kwargs):
                raise RuntimeError("api caída")

        sdk = SimpleNamespace(messages=Failing())
        service = LLMService(AnthropicClient(client=sdk))

        result = service.propose(self.context)

        assert result.parsed_action is None
        assert "LLM call failed" in result.error


class TestProviderSelection:
    def test_default_es_ollama(self, monkeypatch):
        monkeypatch.delenv("JARVIS_LLM_PROVIDER", raising=False)
        assert isinstance(dependencies.build_llm_client(), OllamaClient)

    def test_anthropic_con_api_key(self, monkeypatch):
        monkeypatch.setenv("JARVIS_LLM_PROVIDER", "anthropic")
        monkeypatch.setenv("ANTHROPIC_API_KEY", "clave-de-prueba")
        monkeypatch.setenv("ANTHROPIC_MODEL", "claude-sonnet-5-5")
        assert isinstance(dependencies.build_llm_client(), AnthropicClient)

    def test_anthropic_sin_api_key_falla_claro(self, monkeypatch):
        monkeypatch.setenv("JARVIS_LLM_PROVIDER", "anthropic")
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
            dependencies.build_llm_client()

    def test_provider_desconocido_falla(self, monkeypatch):
        monkeypatch.setenv("JARVIS_LLM_PROVIDER", "gpt")
        with pytest.raises(RuntimeError, match="desconocido"):
            dependencies.build_llm_client()
