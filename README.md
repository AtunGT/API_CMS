# cms-core-api

API de Gestión de Contenido y Orquestación Editorial, implementada según
`Especificacion_API_CMS_Core_v1.pdf`. Administra plantillas y documentos armados con bloques, y
coordina cuatro servicios vecinos: el agente experto de revisión, el servidor de previsualización, el
pipeline del sitio estático y el servicio analítico.

La API no tiene interfaz propia. Sus clientes son la Consola de Administración Web (todavía no
construida), el agente de revisión (endpoint 10) y cualquier herramienta HTTP como Swagger UI o
Postman.

## Requisitos

- Python 3.11 o superior (probado con 3.14)
- Windows, macOS o Linux

## Instalación

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

En macOS o Linux: `python3 -m venv .venv`, `.venv/bin/pip install -r requirements.txt` y `cp .env.example .env`.

## Ejecución

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

| Dirección | Contenido |
|---|---|
| http://localhost:8000/docs | Swagger UI para probar cada endpoint |
| http://localhost:8000/redoc | Contrato en formato de lectura |
| http://localhost:8000/openapi.json | Contrato OpenAPI 3.1 |
| http://localhost:8000/health | Estado del servicio |

La base de datos SQLite (`cms.db`) se crea sola al arrancar.

## Pruebas

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

71 pruebas cubren los 14 endpoints, los 8 invariantes (2 de plantilla y 6 de documento), la idempotencia, la autenticación, los
umbrales de los vecinos (202, 503 y 504) y el WebSocket. Cada prueba usa su propia base de datos.

Para regenerar `docs/openapi.json`:

```powershell
.\.venv\Scripts\python.exe scripts\export_openapi.py
```

## Estructura

```
app/
  api/              Capa de Aplicación: rutas, esquemas Pydantic, errores, idempotencia, WebSocket
  domain/           Capa de Negocio: entidades, reglas, invariantes y puertos (sin FastAPI ni SQLAlchemy)
  infrastructure/   Capa de Infraestructura: SQLAlchemy, repositorios y clientes de los vecinos
    neighbors/      Clientes HTTP reales y simuladores de los cuatro vecinos
  config.py         Variables de entorno
  factory.py        Une las tres capas y crea la aplicación
  main.py           Punto de entrada de Uvicorn
tests/              Pruebas con pytest
scripts/            Exportación del contrato OpenAPI
docs/openapi.json   Contrato exportado
```

## Endpoints

Todos bajo `/api/v1`. Los que dicen "sí" en la columna Idempotency-Key exigen esa cabecera.

| # | Método y ruta | Uso | Idempotency-Key |
|---|---|---|---|
| 1 | `POST /templates` | Crear plantilla | sí (24 h) |
| 2 | `GET /templates?target_type=&cursor=&limit=` | Listar plantillas por cursor | no |
| 3 | `PUT /templates/{template_id}` | Actualizar plantilla | no |
| 4 | `DELETE /templates/{template_id}?fallback_template_id=` | Eliminar y reasignar borradores | no |
| 5 | `POST /documents` | Crear documento en BORRADOR | sí (24 h) |
| 6 | `GET /documents/{document_id}` | Obtener documento | no |
| 7 | `PUT /documents/{document_id}` | Editar lienzo y metadatos | no |
| 8 | `WS /documents/{document_id}/live-preview` | Vista dividida en tiempo real | no |
| 9 | `POST /documents/{document_id}/submit-review` | Pedir auditoría al agente | sí (1 h) |
| 10 | `POST /documents/{document_id}/review-report` | Recibir el dictamen (callback) | sí (24 h) |
| 11 | `POST /documents/{document_id}/publish` | Publicar y avisar al pipeline | sí (24 h) |
| 12 | `POST /documents/{document_id}/archive` | Archivar | sí (24 h) |
| 13 | `DELETE /documents/{document_id}` | Eliminar borrador | no |
| 14 | `GET /documents/{document_id}/metrics?date_from=&date_to=` | Métricas en tiempo real | no |

### Idempotencia

- La misma clave con el mismo cuerpo devuelve la respuesta original con la cabecera `Idempotent-Replayed: true`.
- La misma clave con otro cuerpo responde 422 `IDEMPOTENCY_KEY_REUSED`.
- Sin la cabecera, la respuesta es 400 `IDEMPOTENCY_KEY_REQUIRED`.
- Las respuestas 5xx no se guardan: el cliente puede reintentar con la misma clave.

### Errores

Todos los errores tienen la misma forma:

```json
{"error": {"code": "SLUG_TAKEN", "message": "El slug ya está registrado", "details": {"slug": "hola"}}}
```

| Estado | Significado |
|---|---|
| 400 | Falta `Idempotency-Key` |
| 401 | `X-API-Key` ausente o inválida (solo si `API_KEY` tiene valor) |
| 404 | El recurso no existe |
| 409 | La operación choca con el estado actual |
| 422 | Datos fuera de contrato o regla de negocio incumplida |
| 503 | Un vecino no está disponible; el cambio se deshizo |
| 504 | El servicio analítico excedió su umbral |

## Protocolo del WebSocket (endpoint 8)

Dirección: `ws://localhost:8000/api/v1/documents/{document_id}/live-preview`. Si `API_KEY` tiene
valor, se envía en la cabecera `X-API-Key` o como `?api_key=` (los navegadores no permiten cabeceras
en WebSocket).

Mensajes del servidor:

| type | Cuándo |
|---|---|
| `session_opened` | Al conectar: `session_id`, `document_id`, `status` |
| `preview` | Al conectar y después de cada `delta`: `rendered_preview_payload` (html y block_count) |
| `heartbeat` | Cada `HEARTBEAT_SECONDS` (30 s por defecto) |
| `pong` | Respuesta a `ping` |
| `error` | `code`, `message`, `details`. El canal sigue abierto salvo en los cierres de abajo |

Mensajes del cliente:

```json
{"type": "delta", "session_id": "...", "delta_canvas_blocks": [...], "delta_metadata_values": {...}}
{"type": "ping"}
```

- Un bloque con `block_id` existente se actualiza con los campos enviados.
- Un bloque sin `block_id` se agrega al final.
- Un bloque con `"deleted": true` se elimina.
- En los metadatos, un valor `null` borra el campo.

El delta se aplica a una copia en memoria: nada se guarda. Para guardar se usa el endpoint 7.

Códigos de cierre: 4401 (API key), 4404 (documento inexistente), 4409 (documento archivado, o
publicado con una plantilla que no permite edición).

## Servicios vecinos

Cada vecino tiene un simulador incluido. Si su URL en `.env` está vacía, se usa el simulador; si
tiene valor, la API llama al servicio real con este contrato:

| Vecino | Llamada | Umbral |
|---|---|---|
| Agente de revisión | `POST {REVIEW_AGENT_URL}/review-jobs`. 200 con el dictamen, o 202 y luego el callback al endpoint 10 | 8 s |
| Previsualización | `POST {PREVIEW_SERVER_URL}/render`. 200 con la vista | 5 s |
| Pipeline estático | `POST {STATIC_PIPELINE_URL}/builds`. Cualquier 2xx | 8 s |
| Servicio analítico | `GET {ANALYTICS_URL}/metrics/{document_id}`. 200 con las métricas | 15 s |

Para ver las respuestas 202 y 504 con los simuladores, sube su retraso por encima del umbral. Por
ejemplo, `SIM_REVIEW_DELAY=10` hace que el endpoint 9 responda 202, y el dictamen llega por el
callback a los 10 s.

## Variables de entorno

Todas están en `.env.example` con su valor por defecto.

| Variable | Uso |
|---|---|
| `DATABASE_URL` | Conexión de SQLAlchemy (SQLite por defecto) |
| `API_KEY` | Si tiene valor, exige la cabecera `X-API-Key` |
| `PUBLIC_BASE_URL` | URL pública de la API, para el callback del agente |
| `CORS_ORIGINS` | Orígenes del navegador permitidos (la consola), separados por comas |
| `REVIEW_AGENT_URL`, `PREVIEW_SERVER_URL`, `STATIC_PIPELINE_URL`, `ANALYTICS_URL` | URL de cada vecino |
| `REVIEW_AGENT_TIMEOUT`, `STATIC_PIPELINE_TIMEOUT`, `PREVIEW_TIMEOUT`, `ANALYTICS_TIMEOUT` | Umbrales en segundos |
| `HEARTBEAT_SECONDS` | Intervalo del latido del WebSocket |
| `SIM_REVIEW_DELAY`, `SIM_PIPELINE_DELAY`, `SIM_PREVIEW_DELAY`, `SIM_ANALYTICS_DELAY` | Retraso de los simuladores |
