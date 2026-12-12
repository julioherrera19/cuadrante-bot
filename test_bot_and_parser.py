import os
import unittest
from unittest.mock import MagicMock, patch

import bot_runner
import parser


def _mock_json_response(payload: dict) -> MagicMock:
    """Construye una respuesta HTTP simulada con carga JSON."""
    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = payload
    return mock_resp


class TestBotRunnerAndParser(unittest.TestCase):
    """Pruebas unitarias de resiliencia de Telegram y detección de cabeceras."""

    def test_GivenLongMessage_WhenSendingTelegram_ThenSplitsUnder4000Chars(self) -> None:
        # Arrange
        long_text = ("Linea de tramo de servicio 10799\n" * 160).strip()

        # Act
        with patch("bot_runner.requests.post", return_value=_mock_json_response({})) as mock_post:
            bot_runner.enviar_telegram(long_text, api_url="https://t.test", chat_id="99")

        # Assert
        self.assertGreaterEqual(mock_post.call_count, 2)
        sent_chunks = [c.kwargs["json"]["text"] for c in mock_post.call_args_list]
        self.assertTrue(all(len(chunk) <= 4000 for chunk in sent_chunks))

    def test_GivenCorruptPdfUpdate_WhenRunningMain_ThenStillAcknowledgesOffset(self) -> None:
        # Arrange
        updates_payload = {
            "result": [
                {
                    "update_id": 501,
                    "message": {
                        "chat": {"id": 123},
                        "document": {"file_id": "f1", "file_name": "malo.pdf"},
                    },
                }
            ]
        }
        file_info_payload = {"result": {"file_path": "docs/malo.pdf"}}
        download_resp = MagicMock()
        download_resp.raise_for_status.return_value = None
        download_resp.content = b"not-a-pdf"
        env_vars = {"TELEGRAM_BOT_TOKEN": "tok", "TELEGRAM_CHAT_ID": "123"}

        # Act
        with patch.dict(os.environ, env_vars, clear=False):
            with patch(
                "bot_runner.requests.get",
                side_effect=[
                    _mock_json_response(updates_payload),
                    _mock_json_response(file_info_payload),
                    download_resp,
                    _mock_json_response({"ok": True}),
                ],
            ) as mock_get:
                with patch("bot_runner.extraer_ficha", side_effect=ValueError("PDF roto")):
                    bot_runner.main()

        # Assert
        last_get_call = mock_get.call_args_list[-1]
        self.assertEqual(last_get_call.kwargs["params"], {"offset": 502})

    def test_GivenRouteKeywordsInLine_WhenCheckingHeader_ThenReturnsFalse(self) -> None:
        # Arrange
        target_name = "JULIO JOSE HERRERA LAINEZ"
        service_lines = [
            "SANTANDER CIUDAD FINANCIERA",
            "OVIEDO GIJON LOGRONO",
            "MATTER SALVATORE LOGRONO",
        ]

        # Act & Assert
        for line in service_lines:
            with self.subTest(line=line):
                self.assertFalse(parser._parece_cabecera_otro_conductor(line, target_name))

    def test_GivenAnotherDriverName_WhenCheckingHeader_ThenReturnsTrue(self) -> None:
        # Arrange
        target_name = "JULIO JOSE HERRERA LAINEZ"

        # Act
        is_other_driver = parser._parece_cabecera_otro_conductor(
            "CARLOS PEREZ GOMEZ", target_name
        )

        # Assert
        self.assertTrue(is_other_driver)


if __name__ == "__main__":
    unittest.main()
