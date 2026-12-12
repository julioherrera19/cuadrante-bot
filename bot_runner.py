import os
import tempfile
from pathlib import Path
import requests
from formatter import formatear_ficha_con_openrouter
from parser import extraer_ficha

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = str(os.environ["TELEGRAM_CHAT_ID"])
API_URL = f"https://api.telegram.org/bot{TOKEN}"


def enviar_telegram(texto: str) -> None:
    r = requests.post(
        f"{API_URL}/sendMessage",
        json={"chat_id": CHAT_ID, "text": texto},
        timeout=15,
    )
    r.raise_for_status()


def main() -> None:
    updates = requests.get(f"{API_URL}/getUpdates", timeout=15).json().get("result", [])
    if not updates:
        print("Sin mensajes nuevos.")
        return

    ultimo_id = updates[-1]["update_id"]

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        for upd in updates:
            msg = upd.get("message") or {}
            if str(msg.get("chat", {}).get("id")) != CHAT_ID:
                continue
            doc = msg.get("document")
            if not doc or not doc.get("file_name", "").lower().endswith(".pdf"):
                continue

            info = requests.get(
                f"{API_URL}/getFile", params={"file_id": doc["file_id"]}, timeout=15
            ).json()
            ruta_remota = info["result"]["file_path"]
            pdf_bytes = requests.get(
                f"https://api.telegram.org/file/bot{TOKEN}/{ruta_remota}", timeout=30
            ).content

            pdf_local = tmp_path / doc["file_name"]
            pdf_local.write_bytes(pdf_bytes)

            ficha_base = extraer_ficha(pdf_local)
            mensaje_final = formatear_ficha_con_openrouter(ficha_base)
            enviar_telegram(mensaje_final)

    requests.get(f"{API_URL}/getUpdates", params={"offset": ultimo_id + 1}, timeout=15)


if __name__ == "__main__":
    main()