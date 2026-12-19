import json
import os
import re
from collections import Counter

INPUT_FILE = "lc100_fsm.jsonl"
OUTPUT_FILE = "lc100_fsm_limpio.jsonl"

# Frases/líneas típicas de menú o encabezado repetido en el sitio
NOISE_EXACT = {
    "HOME | LC100 Factory Service Manual",
    "☰",
    "OVERSEAS CUSTOMER SERVICE TECHNICAL DIVISION",
    "LAND CRUISER STATION WAGON",
    "HOME",
    "New Car Features",
    "INTRODUCTION",
    "EXTERIOR APPEARANCE",
    "MODEL CODE",
    "MODEL LINE-UP",
    "NEW MODEL OUTLINE",
    "DEVELOPMENT OBJECTIVE",
    "DESIGN",
    "Exterior",
    "Interior",
    "MAIN EQUIPMENT",
    "NEW EQUIPMENT",
    "MAIN MECHANISMS",
    "Engine",
    "Engine Immobiliser",
    "Suspension",
    "Independent Front Suspention",
    "SAFETY FEATURES",
    "SRS Airbag",
    "Head Impact Protection Structure",
}


def main():
    records = []
    with open(INPUT_FILE, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(json.loads(line))

    # Detectar líneas que se repiten en más del 35% de los documentos (menús/navegación)
    line_doc_freq = Counter()
    parsed_lines = []
    for rec in records:
        raw_lines = [
            re.sub(r"\s+", " ", ln).strip()
            for ln in rec.get("texto", "").splitlines()
        ]
        cleaned_lines = [ln for ln in raw_lines if ln]
        parsed_lines.append(cleaned_lines)
        for ln in set(cleaned_lines):
            # Solo contar líneas cortas o repetidas como menú (evita borrar líneas técnicas largas)
            if len(ln) <= 90:
                line_doc_freq[ln] += 1

    threshold = max(3, int(len(records) * 0.35))
    repeated_menu_lines = {
        ln for ln, freq in line_doc_freq.items() if freq >= threshold
    }

    kept = 0
    with open(OUTPUT_FILE, "w", encoding="utf-8") as out:
        for rec, lines in zip(records, parsed_lines):
            filtered = []
            for ln in lines:
                if ln in NOISE_EXACT or ln in repeated_menu_lines:
                    continue
                # Quitar líneas de 1 sola letra (índice alfabético de menú)
                if len(ln) == 1 and ln.isalpha():
                    continue
                filtered.append(ln)

            clean_body = "\n".join(filtered).strip()
            if len(clean_body) < 30:
                continue

            kept += 1
            new_rec = {
                "id": rec.get("id", f"lc100_{kept:05d}"),
                "vehiculo": rec.get("vehiculo", "LC100"),
                "subtema": rec.get("subtema", "Sin titulo"),
                "corte_fecha": rec.get("corte_fecha", "base"),
                "mercado_serie": rec.get("mercado_serie", "General"),
                "url_origen": rec.get("url_origen", ""),
                "texto": (
                    f"Título: {rec.get('subtema', 'Sin titulo')}\n"
                    f"Corte: {rec.get('corte_fecha', 'base')}\n"
                    f"Mercado/Serie: {rec.get('mercado_serie', 'General')}\n"
                    f"URL: {rec.get('url_origen', '')}\n\n"
                    f"{clean_body}"
                ),
            }
            out.write(json.dumps(new_rec, ensure_ascii=False) + "\n")

    orig_mb = os.path.getsize(INPUT_FILE) / (1024 * 1024)
    clean_mb = os.path.getsize(OUTPUT_FILE) / (1024 * 1024)
    print(f"Registros originales: {len(records)} ({orig_mb:.1f} MB)")
    print(f"Registros limpios:    {kept} ({clean_mb:.1f} MB)")
    print(f"Líneas de menú detectadas y eliminadas: {len(repeated_menu_lines)}")


if __name__ == "__main__":
    main()