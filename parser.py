import re
import sys
import unicodedata
from pathlib import Path
import pdfplumber

NOMBRE_OBJETIVO = "JULIO JOSE HERRERA LAINEZ"

MARCADORES_SIGUIENTE_BLOQUE = [
    "TURNO",
    "CONDUCTOR",
    "SERVICIO",
    "OBSERVACIONES",
    "TOTAL",
    "RESUMEN",
]


def normalizar(texto: str) -> str:
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFD", texto)
        if unicodedata.category(c) != "Mn"
    )
    return re.sub(r"\s+", " ", sin_tildes).upper().strip()


def obtener_fecha(ruta_pdf: Path, texto_completo: str) -> str:
    nombre_limpio = normalizar(ruta_pdf.stem)
    m_archivo = re.search(
        r"\b(\d{1,2}\s+[A-Z]+(?:\s+\d{4})?|[A-Z]+(?:\s+\d{1,2})?)\b",
        nombre_limpio,
    )
    if m_archivo:
        return m_archivo.group(1).title()

    for linea in texto_completo.splitlines()[:15]:
        ln = normalizar(linea)
        if any(
            d in ln
            for d in [
                "LUNES", "MARTES", "MIERCOLES", "JUEVES",
                "VIERNES", "SABADO", "DOMINGO",
            ]
        ):
            return linea.strip()

    return "Fecha no detectada"


def _calcular_bottom_corte(pagina, y_nombre_top: float, y_nombre_bottom: float, palabras_nombre: set[str]) -> float:
    """
    Calcula hasta dónde bajar en la página para capturar de 1 a 6+ líneas
    de tu bloque sin invadir el siguiente bloque/conductor.
    """
    words = pagina.extract_words(keep_blank_chars=False)
    candidatos_y = []

    for w in words:
        w_top = w["top"]
        if w_top <= y_nombre_bottom + 4:
            continue

        txt_norm = normalizar(w["text"])
        if not txt_norm or txt_norm in palabras_nombre:
            continue

        # Si aparece otro nombre en mayúsculas o un marcador de siguiente bloque
        # claramente por debajo de la primera línea del bloque
        if w_top > y_nombre_bottom + 14 and any(
            txt_norm.startswith(m) for m in MARCADORES_SIGUIENTE_BLOQUE
        ):
            candidatos_y.append(w_top - 2)

    limite_seguro = min(pagina.height, y_nombre_bottom + 240)
    minimo_util = min(pagina.height, y_nombre_bottom + 80)

    if candidatos_y:
        siguiente_y = min(candidatos_y)
        return max(minimo_util, min(siguiente_y, limite_seguro))

    return limite_seguro


def extraer_ficha(ruta_pdf: Path) -> str:
    nombre_norm = normalizar(NOMBRE_OBJETIVO)
    partes_nombre = nombre_norm.split()
    palabras_nombre = set(partes_nombre)
    texto_total_paginas = []
    bloques_recortados = []

    with pdfplumber.open(ruta_pdf) as pdf:
        for pagina in pdf.pages:
            txt_pag = pagina.extract_text(layout=True) or ""
            texto_total_paginas.append(txt_pag)

            if nombre_norm not in normalizar(txt_pag):
                continue

            words = pagina.extract_words()
            apariciones = []

            for i in range(len(words) - len(partes_nombre) + 1):
                ventana = " ".join(
                    normalizar(words[i + j]["text"]) for j in range(len(partes_nombre))
                )
                if ventana == nombre_norm:
                    y_top = min(words[i + j]["top"] for j in range(len(partes_nombre)))
                    y_bottom = max(words[i + j]["bottom"] for j in range(len(partes_nombre)))
                    apariciones.append((y_top, y_bottom))

            for y_top_match, y_bottom_match in apariciones:
                top_corte = max(0, y_top_match - 4)
                bottom_corte = _calcular_bottom_corte(
                    pagina, y_top_match, y_bottom_match, palabras_nombre
                )

                recorte = pagina.crop((0, top_corte, pagina.width, bottom_corte))
                txt_recorte = recorte.extract_text(layout=True) or ""

                lineas_limpias = []
                for idx, l in enumerate(txt_recorte.splitlines()):
                    ln = normalizar(l)
                    if not ln:
                        continue

                    # Evita cortar en líneas de destino o notas válidas con 2+ palabras
                    if idx > 0 and nombre_norm not in ln:
                        if any(ln.startswith(m) for m in MARCADORES_SIGUIENTE_BLOQUE):
                            break
                        # Si aparece una línea en todo mayúsculas con 3+ palabras que parece
                        # cabecera de otra sección y no tiene horas, números de bus ni palabras clave de servicio
                        palabras_servicio = [
                            "REFUERZO", "DISCRECIONAL", "LINEA", "BILBAO",
                            "MADRID", "BURGOS", "FIJO", "EST.", "AERPTO",
                            "AEROPUERTO", "HOTEL", "COLEGIO", "TRANSFER", "T1", "T2", "T3", "T4",
                        ]
                        if (
                            l.strip().isupper()
                            and len(ln.split()) >= 4
                            and not re.search(r"\d", ln)
                            and not any(k in ln for k in palabras_servicio)
                        ):
                            break

                    lineas_limpias.append(l.strip())

                if lineas_limpias:
                    bloques_recortados.append("\n".join(lineas_limpias))

    texto_total = "\n".join(texto_total_paginas)
    fecha = obtener_fecha(ruta_pdf, texto_total)

    if not bloques_recortados:
        return f"FECHA: {fecha}\nESTADO: Libre"

    detalle = "\n".join(bloques_recortados)
    horas = list(dict.fromkeys(re.findall(r"\b\d{1,2}[:.]\d{2}\b", detalle)))

    buses = []
    posibles_vuelos_o_codigos = []
    for num in dict.fromkeys(re.findall(r"\b\d{4,5}\b", normalizar(detalle))):
        # Busca contexto alrededor del número en el detalle normalizado
        contexto_match = re.search(rf".{{0,25}}\b{re.escape(num)}\b.{{0,25}}", normalizar(detalle))
        ctx = contexto_match.group(0) if contexto_match else ""
        if any(k in ctx for k in ["VUELO", "FLT", "FLIGHT", "IBERIA", "RYANAIR", "VUELING", "AIR"]):
            posibles_vuelos_o_codigos.append(num)
        else:
            buses.append(num)

    salida = [
        f"FECHA: {fecha}",
        "ESTADO: Trabajas",
        f"HORAS DETECTADAS: {', '.join(horas) if horas else 'Revisar'}",
        f"DETALLE:\n{detalle}",
        f"BUS: {', '.join(buses) if buses else 'Revisar'}",
    ]
    if posibles_vuelos_o_codigos:
        salida.append(f"CODIGOS / POSIBLES VUELOS: {', '.join(posibles_vuelos_o_codigos)}")

    return "\n".join(salida)


def main() -> None:
    if len(sys.argv) < 2:
        print("Uso: python parser.py archivo1.pdf [archivo2.pdf ...]")
        sys.exit(1)

    for arg in sys.argv[1:]:
        ruta = Path(arg)
        if not ruta.exists():
            print(f"No existe: {ruta}\n---")
            continue
        print(extraer_ficha(ruta))
        print("-" * 40)


if __name__ == "__main__":
    main()