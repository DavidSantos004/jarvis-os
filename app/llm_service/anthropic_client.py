"""Adaptador de LLMPort sobre la API de Anthropic con tool calling nativo.

En vez de pedirle al modelo "responde solo con JSON" y confiar en que lo cumpla,
se le declara una herramienta `proponer_accion` cuyo input_schema es el esquema
de ProposedAction. El modelo devuelve un bloque `tool_use` con un `input` ya
estructurado, y ese `input` es la propuesta.

Para mantener el contrato de LLMPort (generate -> str), el input se devuelve
serializado como JSON: LLMService lo valida con Pydantic igual que hoy, así que
una propuesta inválida se descarta por el mismo camino que con Ollama.
"""

import json
import os

import anthropic

from app.orchestrator.domain.proposed_action import (
    ActionSource,
    ActionType,
    RiskLevel,
)

# Sonnet más reciente. Nota: en esta generación forzar la herramienta con
# tool_choice {"type": "tool"} devuelve 400, así que se usa "auto" con
# una sola llamada permitida y la instrucción explícita en el prompt.
DEFAULT_ANTHROPIC_MODEL = "claude-sonnet-5-5"
TOOL_NAME = "proponer_accion"

SYSTEM_INSTRUCTION = (
    "Responde SIEMPRE llamando a la herramienta proponer_accion, exactamente "
    "una vez. No escribas el JSON como texto ni añadas explicaciones fuera de "
    "la herramienta."
)

PROPONER_ACCION_TOOL = {
    "name": TOOL_NAME,
    "description": (
        "Propone UNA acción estructurada para que el orquestador de Jarvis "
        "decida si se ejecuta. Nunca ejecuta nada por sí misma. Úsala "
        "siempre: toda respuesta debe ser una llamada a esta herramienta."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "source": {
                "type": "string",
                "enum": [s.value for s in ActionSource],
                "description": "Origen de la propuesta; para el modelo es 'llm'.",
            },
            "action_type": {
                "type": "string",
                "enum": [t.value for t in ActionType],
            },
            "description": {
                "type": "string",
                "description": "Explicación breve de la acción propuesta.",
            },
            "parameters": {
                "type": "object",
                "description": (
                    "Parámetros de la acción, p. ej. "
                    '{"device_id": "light.living_room", "state": "on"}.'
                ),
            },
            "risk_level": {
                "type": "string",
                "enum": [r.value for r in RiskLevel],
            },
            "requires_confirmation": {"type": "boolean"},
        },
        "required": [
            "source",
            "action_type",
            "description",
            "parameters",
            "risk_level",
            "requires_confirmation",
        ],
        "additionalProperties": False,
    },
}


class AnthropicClient:
    """Implementa LLMPort hablando con la API de Anthropic."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        client: anthropic.Anthropic | None = None,
    ):
        self._model = model or os.getenv("ANTHROPIC_MODEL", DEFAULT_ANTHROPIC_MODEL)
        self._client = client or anthropic.Anthropic(api_key=api_key)

    def generate(self, prompt: str, model: str | None = None) -> str:
        response = self._client.messages.create(
            model=model or self._model,
            max_tokens=1024,
            system=SYSTEM_INSTRUCTION,
            tools=[PROPONER_ACCION_TOOL],
            tool_choice={"type": "auto", "disable_parallel_tool_use": True},
            messages=[{"role": "user", "content": prompt}],
        )

        for block in response.content:
            if block.type == "tool_use" and block.name == TOOL_NAME:
                return json.dumps(block.input, ensure_ascii=False)

        # Sin tool_use: devolvemos el texto para que LLMService lo descarte
        # (y lo registre) exactamente igual que una respuesta no-JSON de Ollama.
        return "".join(
            block.text for block in response.content if block.type == "text"
        )
