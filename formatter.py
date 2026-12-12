import os
import re
import requests

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MODEL = "openai/gpt-4o-mini"

SYSTEM_PROMPT = """Eres un asistente que formatea fichas de turno de conductor de autobús en español para leer rápido en el móvil.

REGLAS OBLIGATORIAS:
1. Usa ÚNICAMENTE la información de la ficha proporcionada. No inventes datos ni asumas cosas que no estén respaldadas por el texto.
2. NUNCA alteres, redondees ni cambies dígitos de horas, fechas, números de autobús ni códigos que aparezcan en la ficha (por ejemplo, si el bus es 10799, debe seguir siendo 10799).
3. Devuelve un mensaje claro, breve y escaneable con:
   - Fecha y estado (Trabajas / Libre).
   - Hora de entrada / franjas horarias.
   - Número(s) de autobús.
   - Resumen corto de cada tramo/servicio (origen, destino, hora y bus).
   - Una línea de "Observaciones" SOLO si hay algo útil que destacar del texto (p. ej. refuerzo de línea, aeropuerto/T4, ruta fija/empresa, o si hay varios tramos en el día). Si se deduce algo, indícalo con cautela ("Parece...", "Posible...").
4. Responde en texto plano limpio (sin bloques de código)."""


def _extraer_numeros_relevantes(texto: str) -> set[str]:
    horas = set(re.findall(r"\b\d{1,2}[:.]\d{2}\b", texto))
    codigos_4_5 = set(re.findall(r"\b\d{4,5}\b", texto))
    return horas | codigos_4_5


def formatear_ficha_con_openrouter(ficha_base: str) -> str:
    """
    Intenta dar un formato limpio y legible usando OpenRouter.
    Si no hay API key, hay error de red o se pierde algún número clave
    de la ficha original, devuelve `ficha_base` sin tocar.
    """
    api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not api_key or "ESTADO: Libre" in ficha_base:
        return ficha_base

    modelo = os.getenv("OPENROUTER_MODEL", "").strip() or DEFAULT_MODEL

    payload = {
        "model": modelo,
        "temperature": 0.1,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": ficha_base},
        ],
    }

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    try:
        resp = requests.post(OPENROUTER_URL, json=payload, headers=headers, timeout=20)
        resp.raise_for_status()
        data = resp.json()
        contenido = (
            data.get("choices", [{}])[0]
            .get("message", {})
            .get("content", "")
            .strip()
        )
        if not contenido:
            return ficha_base

        # Verifica que no desaparezca ningún número de 4-5 dígitos (buses/códigos)
        # presente en la ficha base.
        codigos_base = set(re.findall(r"\b\d{4,5}\b", ficha_base))
        codigos_salida = set(re.findall(r"\b\d{4,5}\b", contenido))
        if not codigos_base.issubset(codigos_salida):
            return ficha_base

        return contenido
    except Exception:
        return ficha_base