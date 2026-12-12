import os
import re
import requests

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MODEL = "openai/gpt-4o-mini"
BUS_CODE_PATTERN = re.compile(r"(?<!\d)\d{4,5}(?!\d)")
BUS_LINE_PATTERN = re.compile(r"^BUS:\s*(.+)$", re.MULTILINE)

SYSTEM_PROMPT = """Eres un asistente que formatea fichas de turno de conductor de autobús en español para leer rápido en el móvil.

REGLAS OBLIGATORIAS:
1. Usa ÚNICAMENTE la información de la ficha proporcionada. No inventes datos ni asumas cosas que no estén respaldadas por el texto.
2. NUNCA alteres dígitos de horas, fechas ni del número de autobús indicado en la línea `BUS:` (si `BUS:` es 11995, debe mantenerse 11995).
3. Códigos internos de turno/ruta (MUY IMPORTANTE): En el detalle aparecen códigos de 4-5 cifras junto a rutas o empresas (ej. 12951, 19101, 19114, 5558 en BSCH/Santander, BBVA, Lilly, etc.). Son códigos internos de tráfico/empresa, NO son autobuses. NO los pongas como "(Bus ...)" ni los repitas en el resumen. El único autobús real es el indicado en `BUS:`.
4. Devuelve un mensaje claro, breve y escaneable usando estos iconos al inicio de cada bloque:
   - 📅 Fecha y estado (Trabajas / Libre).
   - 🕒 Hora de entrada / franjas horarias.
   - 🚌 Número(s) de autobús (solo el de `BUS:`).
   - 📍 Resumen corto de cada tramo/servicio (hora, origen/destino y bus real si aplica).
   - 📝 Una línea de "Observaciones" breve según el tipo de servicio:
     * BSCH/Santander, BBVA, Lilly, Ria -> Ruta fija de trabajadores / empresa (NO la llames refuerzo de línea).
     * Madrid-Bilbao/Gijón/Oviedo/Logroño con punto de salida/estación, `VAC`, `NEXCON` o `REFUERZO` -> Línea regular (o refuerzo de línea).
     * Colegios, hoteles, transfers o viajes puntuales (ej. Madrid - Colegio Matter Salvatore Logroño) o `DISCRECIONAL` -> Servicio discrecional (NO es línea).
     * Si no está explícito, indícalo con cautela ("Posible...").
5. Responde en texto plano limpio (sin bloques de código ni Markdown)."""


def _extract_numeric_codes(text: str) -> set[str]:
    """Extrae códigos numéricos de 4 o 5 dígitos sin absorber dígitos adyacentes."""
    return set(BUS_CODE_PATTERN.findall(text))


def _extract_expected_bus_codes(base_sheet: str) -> set[str]:
    """Obtiene los números de autobús declarados en la línea BUS de la ficha base."""
    bus_line_match = BUS_LINE_PATTERN.search(base_sheet)
    if not bus_line_match:
        return set()
    return _extract_numeric_codes(bus_line_match.group(1))


def _extract_openrouter_content(openrouter_response: dict) -> str:
    """Extrae y limpia el texto generado de la respuesta JSON de OpenRouter."""
    choices = openrouter_response.get("choices") or []
    if not choices:
        return ""
    message = choices[0].get("message") or {}
    return (message.get("content") or "").strip()


def _request_openrouter_formatting(
    base_sheet: str, api_key: str, model_name: str
) -> str:
    """Ejecuta la llamada HTTP a OpenRouter y devuelve el texto formateado."""
    payload = {
        "model": model_name,
        "temperature": 0.1,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": base_sheet},
        ],
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "X-Title": "cuadrante-bot",
    }

    http_response = requests.post(
        OPENROUTER_URL, json=payload, headers=headers, timeout=20
    )
    http_response.raise_for_status()
    openrouter_response = http_response.json()
    return _extract_openrouter_content(openrouter_response)


def formatear_ficha_con_openrouter(ficha_base: str) -> str:
    """
    Formatea una ficha de turno usando la API de OpenRouter para lectura rápida.

    Args:
        ficha_base (str): Texto estructurado extraído del PDF del cuadrante.

    Returns:
        str: Ficha formateada por OpenRouter, o `ficha_base` intacta si falta
        la API key, el día es libre, ocurre un error o faltan buses obligatorios.
    """
    if not ficha_base or "ESTADO: Libre" in ficha_base:
        return ficha_base

    api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not api_key:
        print("[formatter] OPENROUTER_API_KEY vacía o no definida; usando ficha_base.")
        return ficha_base

    model_name = os.getenv("OPENROUTER_MODEL", "").strip() or DEFAULT_MODEL
    expected_bus_codes = _extract_expected_bus_codes(ficha_base)

    try:
        formatted_shift_text = _request_openrouter_formatting(
            ficha_base, api_key, model_name
        )
    except requests.HTTPError as http_error:
        error_response = http_error.response
        status_code = error_response.status_code if error_response is not None else "?"
        body_preview = (
            error_response.text[:200] if error_response is not None else str(http_error)
        )
        print(
            f"[formatter] Error HTTP {status_code} de OpenRouter ({model_name}): "
            f"{body_preview}"
        )
        return ficha_base
    except requests.RequestException as network_error:
        print(f"[formatter] Error de red con OpenRouter: {network_error}")
        return ficha_base
    except Exception as unexpected_error:
        print(
            f"[formatter] Error inesperado ({type(unexpected_error).__name__}): "
            f"{unexpected_error}"
        )
        return ficha_base

    if not formatted_shift_text:
        print("[formatter] OpenRouter devolvió respuesta vacía; usando ficha_base.")
        return ficha_base

    output_bus_codes = _extract_numeric_codes(formatted_shift_text)
    missing_bus_codes = expected_bus_codes - output_bus_codes
    if missing_bus_codes:
        print(
            f"[formatter] Faltan buses obligatorios {sorted(missing_bus_codes)} "
            "en la respuesta; usando ficha_base."
        )
        return ficha_base

    return formatted_shift_text
