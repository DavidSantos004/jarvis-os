# jarvis-os

Asistente personal con un modelo de lenguaje local. El LLM no ejecuta nada: propone una acción en JSON, un orquestador decide y un servicio de dispositivos la traduce a llamadas a Home Assistant. Pensado para correr en una Raspberry Pi 5 con modelos pequeños vía Ollama.

Proyecto personal en curso. Lo que hay hoy está probado de extremo a extremo con Ollama y PostgreSQL reales; lo que falta está marcado abajo.

## Cómo funciona

```
texto del usuario
      │
      ▼
 LLM Service ──► Ollama (qwen2.5:3b)
      │  prompt con hechos guardados + historial reciente
      │  respuesta obligatoria en JSON: tipo de acción, parámetros, nivel de riesgo
      ▼
 Orchestrator ──► decide si la acción se ejecuta
      │
      ▼
 Device Service ──► Home Assistant (/api/services/{domain}/{service})
      │
      ▼
 Memory ──► PostgreSQL (hechos clave-valor + bitácora de cada conversación)
```

Regla central: **el modelo propone, el orquestador decide**. Ningún módulo llama a un dispositivo sin pasar por `OrchestratorService.decide()`. Hoy esa decisión auto-aprueba todo; el campo `risk_level` y `requires_confirmation` ya viajan en cada acción para que el sistema de riesgo entre sin cambiar los contratos.

Ejemplo de lo que devuelve el modelo:

```json
{
  "source": "llm",
  "action_type": "device_control",
  "description": "Encender la luz de la sala",
  "parameters": { "device_id": "light.living_room", "state": "on" },
  "risk_level": "low",
  "requires_confirmation": false
}
```

Si el modelo responde algo que no es JSON válido o no cumple el esquema, la acción se descarta, se registra el error en la bitácora y la API responde `status: error`. Nunca se ejecuta texto libre.

## Estructura

Monolito modular en FastAPI. Cada módulo bajo `app/` tiene `domain/` (modelos Pydantic), `ports/` (interfaces) y `service.py` (lógica), de modo que la implementación real se cambia por una falsa sin tocar el servicio.

| Módulo | Qué hace |
|---|---|
| `orchestrator/` | `ProposedAction`, `OrchestratorDecision`, `decide()`, `POST /orchestrator/propose` |
| `llm_service/` | Prompt estructurado, cliente HTTP de Ollama, parseo y validación del JSON |
| `memory/` | Hechos y conversaciones en PostgreSQL (SQLAlchemy + Alembic) |
| `devices/` | Traduce la acción aprobada a una llamada REST de Home Assistant |
| `api/` | `POST /api/chat`: encadena LLM → Orchestrator → Devices → Memory |
| `automation/`, `auth/`, `notifications/`, `voice_interface/` | Solo interfaces; pendientes |

## Correrlo

Requiere Python 3.12 y Docker.

```bash
pip install -e ".[dev]"

# modo fakes (sin Postgres ni Ollama): sirve para probar la API
JARVIS_USE_FAKES=true uvicorn app.main:app --reload

# modo real
docker compose up -d db ollama
docker exec jarvis-ollama ollama pull qwen2.5:3b
alembic upgrade head
JARVIS_USE_FAKES=false \
  DATABASE_URL=postgresql+psycopg2://jarvis:jarvis@localhost:5432/jarvis_os \
  OLLAMA_BASE_URL=http://localhost:11434 \
  uvicorn app.main:app --reload
```

Probar:

```bash
curl -X POST localhost:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "enciende la luz de la sala"}'
```

Para que el Device Service llegue a Home Assistant hay que definir `HA_BASE_URL` y `HA_TOKEN`; sin token devuelve un resultado fallido y no intenta la llamada.

## Usar la API de Anthropic

El mismo puerto `LLMPort` sirve para Ollama y para la API de Anthropic; se elige con `JARVIS_LLM_PROVIDER` (`ollama` por defecto, `anthropic` para la API). Con Anthropic el modelo no responde JSON forzado por prompt: se le declara una herramienta `proponer_accion` cuyo esquema es el de `ProposedAction` y la propuesta llega como una llamada a esa herramienta (tool calling nativo). El resto del flujo no cambia: se valida con Pydantic, el orquestador decide y lo inválido se descarta.

```bash
export JARVIS_LLM_PROVIDER=anthropic
export ANTHROPIC_API_KEY=sk-ant-...        # nunca va al repo
export ANTHROPIC_MODEL=claude-sonnet-5-5   # opcional, es el default
JARVIS_USE_FAKES=false DATABASE_URL=postgresql+psycopg2://jarvis:jarvis@localhost:5432/jarvis_os \
  uvicorn app.main:app --reload
```

Si `JARVIS_LLM_PROVIDER=anthropic` y falta `ANTHROPIC_API_KEY`, el arranque falla con un error claro en vez de caerse en la primera petición.

## Pruebas

```bash
python -m pytest -q     # 38 pruebas, sin servicios externos
ruff check .
```

Las pruebas de memoria con base real se corren pasando `DATABASE_URL`. Hay una colección de Postman en `jarvis-os.postman_collection.json`.

## Estado

Hecho: orquestador, memoria, LLM Service con Ollama, Device Service con Home Assistant, API de chat, pipeline real verificado con qwen2.5:3b y Postgres 16.

Pendiente, en este orden: reglas de riesgo reales en `decide()` (confirmación para acciones `high`), interfaz de voz como skill de Alexa (Alexa es solo entrada y salida; el cerebro es este servicio), automatizaciones proactivas, autenticación.

Las decisiones de arquitectura y las reglas de trabajo con agentes de IA están en `AGENTS.md`.

David Santos · [davidsantos-eight.vercel.app](https://davidsantos-eight.vercel.app)
