import os
import unittest
from unittest.mock import MagicMock, patch
import requests

from formatter import formatear_ficha_con_openrouter

SAMPLE_WORKING_SHEET = (
    "FECHA: 12 Diciembre 2026\nESTADO: Trabajas\nHORAS DETECTADAS: 06:30, 14:15\n"
    "DETALLE:\nJULIO JOSE HERRERA LAINEZ\n"
    "12345 - REFUERZO AEROPUERTO T4 06:30 -> 14:15 10799\nBUS: 10799"
)


def _build_mock_response(content_text: str) -> MagicMock:
    """Construye una respuesta simulada de OpenRouter con texto generado."""
    mock_response = MagicMock()
    mock_response.raise_for_status.return_value = None
    mock_response.json.return_value = {"choices": [{"message": {"content": content_text}}]}
    return mock_response


def _format_with_mocked_post(base_sheet: str, api_key: str, post_return=None) -> tuple[str, MagicMock]:
    """Ejecuta `formatear_ficha_con_openrouter` con `requests.post` simulado."""
    with patch.dict(os.environ, {"OPENROUTER_API_KEY": api_key}, clear=False):
        with patch("formatter.requests.post", return_value=post_return) as mock_post:
            result = formatear_ficha_con_openrouter(base_sheet)
    return result, mock_post


class TestFormatter(unittest.TestCase):
    """Pruebas unitarias de formateo y validación de seguridad de fichas."""

    def test_GivenMissingApiKey_WhenFormattingShift_ThenReturnsBaseSheet(self) -> None:
        # Arrange & Act
        result, mock_post = _format_with_mocked_post(SAMPLE_WORKING_SHEET, api_key="")

        # Assert
        self.assertEqual(result, SAMPLE_WORKING_SHEET)
        mock_post.assert_not_called()

    def test_GivenFreeDaySheet_WhenFormattingShift_ThenSkipsApi(self) -> None:
        # Arrange
        free_sheet = "FECHA: 13 Diciembre 2026\nESTADO: Libre"

        # Act
        result, mock_post = _format_with_mocked_post(free_sheet, api_key="test-key")

        # Assert
        self.assertEqual(result, free_sheet)
        mock_post.assert_not_called()

    def test_GivenYearAndServiceCode_WhenModelKeepsOnlyBus_ThenAcceptsOutput(self) -> None:
        # Arrange
        formatted_by_model = (
            "12 de diciembre - Trabajas\nEntrada: 06:30 - 14:15\n"
            "Bus: 10799\nTramo: 06:30 a 14:15 Aeropuerto T4 (Bus 10799)"
        )

        # Act
        result, _ = _format_with_mocked_post(
            SAMPLE_WORKING_SHEET, "test-key", _build_mock_response(formatted_by_model)
        )

        # Assert
        self.assertEqual(result, formatted_by_model)

    def test_GivenModelOmitsBus_WhenFormattingShift_ThenFallsBackToBaseSheet(self) -> None:
        # Arrange
        output_without_bus = "12 de diciembre - Trabajas\nHorario: 06:30 a 14:15"

        # Act
        result, _ = _format_with_mocked_post(
            SAMPLE_WORKING_SHEET, "test-key", _build_mock_response(output_without_bus)
        )

        # Assert
        self.assertEqual(result, SAMPLE_WORKING_SHEET)

    def test_GivenModelCorruptsBus_WhenFormattingShift_ThenFallsBackToBaseSheet(self) -> None:
        # Arrange
        output_corrupted = "12 de diciembre - Trabajas\nBus: 107990"

        # Act
        result, _ = _format_with_mocked_post(
            SAMPLE_WORKING_SHEET, "test-key", _build_mock_response(output_corrupted)
        )

        # Assert
        self.assertEqual(result, SAMPLE_WORKING_SHEET)

    def test_GivenOpenRouterHttpError_WhenFormattingShift_ThenFallsBack(self) -> None:
        # Arrange
        error_response = requests.Response()
        error_response.status_code = 401
        error_response._content = b'{"error": "Invalid API key"}'
        mock_http_call = MagicMock()
        mock_http_call.raise_for_status.side_effect = requests.HTTPError(
            "401 Unauthorized", response=error_response
        )

        # Act
        result, _ = _format_with_mocked_post(
            SAMPLE_WORKING_SHEET, "bad-key", mock_http_call
        )

        # Assert
        self.assertEqual(result, SAMPLE_WORKING_SHEET)

    def test_GivenBusRevisar_WhenModelReturnsFormattedOutput_ThenAcceptsOutput(self) -> None:
        # Arrange
        sheet_without_bus = (
            "FECHA: 12 Diciembre 2026\nESTADO: Trabajas\n"
            "HORAS DETECTADAS: 07:00\nDETALLE:\nPendiente\nBUS: Revisar"
        )
        formatted_output = "12 Diciembre - Trabajas\nEntrada: 07:00\nBus: Revisar"

        # Act
        result, _ = _format_with_mocked_post(
            sheet_without_bus, "test-key", _build_mock_response(formatted_output)
        )

        # Assert
        self.assertEqual(result, formatted_output)

    def test_GivenInternalRouteCodes_WhenModelOmitsThem_ThenAcceptsOutput(self) -> None:
        # Arrange
        bsch_sheet = (
            "FECHA: 24 Martes\nESTADO: Trabajas\nHORAS DETECTADAS: 08.10, 15.00\n"
            "DETALLE:\n12951 - BSCH MONCLOA 19101 - CIUDAD FINANCIERA 11995\nBUS: 11995"
        )
        clean_output = "24 Martes - Trabajas\nBus: 11995\nObservaciones: Ruta fija BSCH."
        # Act
        result, mock_post = _format_with_mocked_post(
            bsch_sheet, "test-key", _build_mock_response(clean_output)
        )
        # Assert
        self.assertEqual(result, clean_output)
        system_msg = mock_post.call_args.kwargs["json"]["messages"][0]["content"]
        self.assertIn("Códigos internos", system_msg)


if __name__ == "__main__":
    unittest.main()
