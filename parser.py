import re
import sys
import unicodedata
from pathlib import Path
import pdfplumber

NOMBRE_OBJETIVO = "JULIO JOSE HERRERA LAINEZ"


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


def extraer_ficha(ruta_pdf: Path) -> str:
    nombre_norm = normalizar(NOMBRE_OBJETIVO)
    partes_nombre = nombre_norm.split()
    texto_total_paginas = []
    bloques_recortados = []

    with pdfplumber.open(ruta_pdf) as pdf:
        for pagina in pdf.pages:
            txt_pag = pagina.extract_text(layout=True) or ""
            texto_total_paginas.append(txt_pag)

            if nombre_norm not in normalizar(txt_pag):
                continue

            words = pagina.extract_words()
            y_tops = []
            y_bottoms = []
            for i in range(len(words) - len(partes_nombre) + 1):
                ventana = " ".join(
                    normalizar(words[i + j]["text"]) for j in range(len(partes_nombre))
                )
                if ventana == nombre_norm:
                    for j in range(len(partes_nombre)):
                        y_tops.append(words[i + j]["top"])
                        y_bottoms.append(words[i + j]["bottom"])

            if y_tops:
                top_corte = max(0, min(y_tops) - 2)
                bottom_corte = min(pagina.height, max(y_bottoms) + 36)
                recorte = pagina.crop((0, top_corte, pagina.width, bottom_corte))
                txt_recorte = recorte.extract_text(layout=True) or ""

                lineas_limpias = []
                for l in txt_recorte.splitlines():
                    ln = normalizar(l)
                    if not ln:
                        continue
                    if (
                        nombre_norm not in ln
                        and not re.search(r"\d", ln)
                        and len(ln.split()) >= 2
                        and not any(
                            k in ln
                            for k in [
                                "REFUERZO", "DISCRECIONAL", "LINEA", "BILBAO",
                                "MADRID", "BURGOS", "FIJO", "EST.",
                            ]
                        )
                    ):
                        break
                    lineas_limpias.append(l.strip())

                bloques_recortados.append("\n".join(lineas_limpias))

    texto_total = "\n".join(texto_total_paginas)
    fecha = obtener_fecha(ruta_pdf, texto_total)

    if not bloques_recortados:
        return f"FECHA: {fecha}\nESTADO: Libre"

    detalle = "\n".join(bloques_recortados)
    horas = list(dict.fromkeys(re.findall(r"\b\d{1,2}[:.]\d{2}\b", detalle)))
    buses = list(dict.fromkeys(re.findall(r"\b\d{4,5}\b", normalizar(detalle))))

    return (
        f"FECHA: {fecha}\n"
        f"ESTADO: Trabajas\n"
        f"HORAS DETECTADAS: {', '.join(horas) if horas else 'Revisar'}\n"
        f"DETALLE:\n{detalle}\n"
        f"BUS: {', '.join(buses) if buses else 'Revisar'}"
    )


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