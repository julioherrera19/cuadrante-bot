import os
import tempfile
from pathlib import Path
import requests

from formatter import formatear_ficha_con_openrouter
from parser import extraer_ficha

MAX_TELEGRAM_LENGTH = 4000


def _build_api_url(bot_token: str) -> str:
    """Construye la URL base de la API de Telegram Bot."""
    return f"https://api.telegram.org/bot{bot_token}"


def _load_telegram_config() -> tuple[str, str, str]:
    """Lee las credenciales de Telegram desde variables de entorno."""
    bot_token = os.environ["TELEGRAM_BOT_TOKEN"].strip()
    chat_id = str(os.environ["TELEGRAM_CHAT_ID"]).strip()
    return bot_token, _build_api_url(bot_token), chat_id


def _split_telegram_message(
    message_text: str, max_length: int = MAX_TELEGRAM_LENGTH
) -> list[str]:
    """Divide mensajes largos en bloques válidos para el límite de Telegram."""
    if len(message_text) <= max_length:
        return [message_text]

    chunks: list[str] = []
    remaining_text = message_text
    while len(remaining_text) > max_length:
        split_index = remaining_text.rfind("\n", 0, max_length)
        if split_index <= 0:
            split_index = max_length
        chunks.append(remaining_text[:split_index].rstrip())
        remaining_text = remaining_text[split_index:].lstrip("\n")

    if remaining_text:
        chunks.append(remaining_text)
    return chunks


def enviar_telegram(
    texto: str,
    api_url: str | None = None,
    chat_id: str | None = None,
) -> None:
    """
    Envía un mensaje de texto al chat configurado en Telegram, troceándolo
    si supera el límite máximo permitido por la API.

    Args:
        texto (str): Contenido a enviar.
        api_url (str | None): URL base del bot; si se omite se lee del entorno.
        chat_id (str | None): ID del chat destino; si se omite se lee del entorno.
    """
    if not texto:
        return

    resolved_url = api_url or _build_api_url(os.environ["TELEGRAM_BOT_TOKEN"].strip())
    resolved_chat_id = chat_id or str(os.environ["TELEGRAM_CHAT_ID"]).strip()

    for chunk in _split_telegram_message(texto):
        send_response = requests.post(
            f"{resolved_url}/sendMessage",
            json={"chat_id": resolved_chat_id, "text": chunk},
            timeout=15,
        )
        send_response.raise_for_status()


def _download_pdf_from_telegram(
    api_url: str, bot_token: str, file_id: str, target_path: Path
) -> None:
    """Descarga un documento PDF desde los servidores de Telegram."""
    file_info_response = requests.get(
        f"{api_url}/getFile", params={"file_id": file_id}, timeout=15
    )
    file_info_response.raise_for_status()
    remote_file_path = file_info_response.json()["result"]["file_path"]

    download_response = requests.get(
        f"https://api.telegram.org/file/bot{bot_token}/{remote_file_path}",
        timeout=30,
    )
    download_response.raise_for_status()
    target_path.write_bytes(download_response.content)


def _process_single_update(
    update: dict, tmp_path: Path, api_url: str, bot_token: str, chat_id: str
) -> None:
    """Procesa una actualización de Telegram aislando fallos por PDF."""
    telegram_message = update.get("message") or {}
    if str(telegram_message.get("chat", {}).get("id")) != chat_id:
        return

    pdf_document = telegram_message.get("document")
    file_name = (pdf_document or {}).get("file_name", "")
    if not pdf_document or not file_name.lower().endswith(".pdf"):
        return

    pdf_local_path = tmp_path / Path(file_name).name
    try:
        _download_pdf_from_telegram(
            api_url, bot_token, pdf_document["file_id"], pdf_local_path
        )
        base_shift_sheet = extraer_ficha(pdf_local_path)
        formatted_message = formatear_ficha_con_openrouter(base_shift_sheet)
        enviar_telegram(formatted_message, api_url=api_url, chat_id=chat_id)
    except Exception as processing_error:
        print(
            f"[bot_runner] Error procesando '{file_name}': "
            f"{type(processing_error).__name__}: {processing_error}"
        )


def main() -> None:
    """Consulta mensajes pendientes en Telegram, procesa PDFs y confirma offset."""
    bot_token, api_url, chat_id = _load_telegram_config()

    updates_response = requests.get(f"{api_url}/getUpdates", timeout=15)
    updates_response.raise_for_status()
    pending_updates = updates_response.json().get("result", [])
    if not pending_updates:
        print("Sin mensajes nuevos.")
        return

    last_update_id = pending_updates[-1]["update_id"]

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        for update in pending_updates:
            _process_single_update(update, tmp_path, api_url, bot_token, chat_id)

    ack_response = requests.get(
        f"{api_url}/getUpdates",
        params={"offset": last_update_id + 1},
        timeout=15,
    )
    ack_response.raise_for_status()


if __name__ == "__main__":
    main()
