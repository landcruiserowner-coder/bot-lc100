import json
import os
import re
from pathlib import Path

import requests
import streamlit as st

DATA_FILE = Path(__file__).parent / "lc100_fsm_limpio.jsonl"
DEFAULT_MODEL = "gemini-3.5-flash-lite"
CANDIDATE_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
    "gemini-2.5-flash",
]

ENGINE_ALIASES = {
    "hz": ["1hz", "hz"],
    "1hz": ["1hz", "hz"],
    "1hdt": ["1hd-t", "1hdt"],
    "1hd-t": ["1hd-t", "1hdt"],
    "1hdfte": ["1hd-fte", "1hdfte"],
    "1hd-fte": ["1hd-fte", "1hdfte"],
    "1fzfe": ["1fz-fe", "1fzfe"],
    "1fz-fe": ["1fz-fe", "1fzfe"],
    "2uzfe": ["2uz-fe", "2uzfe"],
    "2uz-fe": ["2uz-fe", "2uzfe"],
}

st.set_page_config(
    page_title="LC100 FSM Assistant & Diagnóstico IA",
    page_icon="🚙",
    layout="wide",
)


@st.cache_data(show_spinner="Cargando base limpia del LC100...")
def load_records(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
                texto = rec.get("texto", "")
                subtema = rec.get("subtema", "")
                corte = rec.get("corte_fecha", "base")
                mercado = rec.get("mercado_serie", "General")
                search_blob = f"{subtema} {corte} {mercado} {texto}".lower()
                rec["_search_blob"] = search_blob
                rec["_tokens"] = set(re.findall(r"[a-z0-9\-]+", search_blob))
                rows.append(rec)
            except json.JSONDecodeError:
                continue
    return rows


def expand_term(term: str) -> list[str]:
    t = term.lower().strip()
    compact = t.replace("-", "")
    if t in ENGINE_ALIASES:
        return ENGINE_ALIASES[t]
    if compact in ENGINE_ALIASES:
        return ENGINE_ALIASES[compact]
    return [t]


def score_records(records: list[dict], query: str, motor_filter: str, top_k: int = 6) -> list[dict]:
    q = query.strip().lower()
    raw_terms = [t for t in re.findall(r"[a-z0-9\-]+", q) if len(t) > 1]
    expanded_terms: list[str] = []
    for t in raw_terms:
        expanded_terms.extend(expand_term(t))

    motor_variants = [] if motor_filter == "Todos" else expand_term(motor_filter)

    scored = []
    for rec in records:
        blob = rec["_search_blob"]
        if motor_variants and not any(mv in blob for mv in motor_variants):
            continue

        score = 0
        if q and q in blob:
            score += 15
        for mv in motor_variants:
            if mv in blob:
                score += 6
        if q and q in rec.get("subtema", "").lower():
            score += 10

        for t in expanded_terms:
            if t in rec["_tokens"]:
                score += 3
            elif t in blob:
                score += 1

        if score > 0:
            scored.append((score, rec))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [rec for _, rec in scored[:top_k]]


def ask_gemini_diagnosis(
    api_key: str,
    model_name: str,
    user_context: dict,
    matched_records: list[dict],
) -> str:
    sources_text = []
    for idx, r in enumerate(matched_records, start=1):
        cuerpo = r.get("texto", "")[:3500]
        sources_text.append(
            f"[Fuente {idx}] ID: {r.get('id')} | Subtema: {r.get('subtema')} | "
            f"Corte: {r.get('corte_fecha')} | Mercado/Serie: {r.get('mercado_serie')} | "
            f"URL: {r.get('url_origen')}\n{cuerpo}"
        )

    prompt = f"""Eres un asistente técnico especializado en Toyota Land Cruiser Serie 100 (LC100).
Tu tarea es dar una "Opinión de Diagnóstico Técnico" interpretando los datos proporcionados por el usuario,
APOYÁNDOTE ESTRICTAMENTE en los registros extraídos del manual que se adjuntan abajo.

Reglas:
1. Prioriza la información de las fuentes adjuntas y cita siempre el [Fuente #], corte de fecha y URL cuando menciones un dato o procedimiento.
2. Si un dato no aparece en las fuentes adjuntas, dilo claramente y no inventes torques, valores ni códigos.
3. Estructura tu respuesta en español con estos apartados:
  - **Lectura del caso del usuario** (resumen técnico de lo reportado).
  - **Lo que respaldan los registros del LC100** (hipótesis/causas/procedimientos hallados en las fuentes con citas).
  - **Pruebas o revisiones sugeridas en orden** (prácticas y seguras).
  - **Datos que faltan para afinar** (ej. corte de fecha/año, motor, transmisión, AHC, DTC exactos).

DATOS DEL USUARIO:
- Motor / Sistema: {user_context.get("motor", "No especificado")}
- Año / Corte aproximado: {user_context.get("anio_corte", "No especificado")}
- Códigos DTC / Síntomas: {user_context.get("sintomas", "")}
- Qué ya se revisó o cambió: {user_context.get("revisado", "No especificado")}

REGISTROS DEL MANUAL RECUPERADOS:
{chr(10).join(sources_text) if sources_text else "No se encontraron registros coincidentes."}
"""

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.25},
    }

    models_to_try = [model_name] + [m for m in CANDIDATE_MODELS if m != model_name]
    last_err = None

    for m in models_to_try:
        endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent"
        resp = requests.post(
            endpoint,
            params={"key": api_key.strip()},
            json=payload,
            timeout=60,
        )
        if resp.status_code == 404:
            last_err = requests.HTTPError(f"404 Not Found para modelo '{m}'", response=resp)
            continue
        resp.raise_for_status()
        data = resp.json()
        candidates = data.get("candidates", [])
        if not candidates:
            return "No se recibió respuesta del modelo."
        parts = candidates[0].get("content", {}).get("parts", [])
        return "\n".join(p.get("text", "") for p in parts if p.get("text")).strip()

    if last_err:
        raise last_err
    raise RuntimeError("No se pudo conectar con ningún modelo de Gemini.")


def render_api_key_guide(compact: bool = False):
    st.link_button(
        "🔑 1. Ir a Google AI Studio a crear mi clave gratis",
        "https://aistudio.google.com/app/apikey",
        use_container_width=True,
    )
    if compact:
        st.caption(
            "2. Inicia sesión con tu cuenta de Google y toca **Create API key**. "
            "3. Cópiala y pégala en la caja de **Gemini API Key** de la barra lateral izquierda."
        )
    else:
        st.caption(
            "2. Entra con tu cuenta de Google y toca **Create API key**. "
            "3. Cópiala y pégala arriba en **Gemini API Key**."
        )


def main():
    st.title("🚙 LC100 FSM Assistant & Diagnóstico IA")
    st.caption(
        "Herramienta gratuita de consulta técnica y apoyo al diagnóstico para Toyota Land Cruiser 100 "
        "basada en registros extraídos de lc100e.github.io."
    )

    records = load_records(DATA_FILE)
    if not records:
        st.error(f"No se encontró `{DATA_FILE.name}`. Ejecuta primero `limpiar_lc100.py`.")
        return

    with st.sidebar:
        st.header("Filtros y configuración")
        st.metric("Registros disponibles", f"{len(records):,}")
        motor_filter = st.selectbox(
            "Filtro rápido de motor / sistema",
            [
                "Todos",
                "1HZ",
                "1HD-T",
                "1HD-FTE",
                "1FZ-FE",
                "2UZ-FE",
                "A750F",
                "A442F",
                "AHC",
                "ABS",
                "TORQUE",
            ],
        )
        api_key = st.text_input(
            "Gemini API Key (para Opinión de IA)",
            value=os.environ.get("GEMINI_API_KEY", ""),
            type="password",
            help="Puedes obtener una clave gratuita en Google AI Studio para activar la sección de Opinión de IA.",
        )
        render_api_key_guide(compact=False)
        selected_model = st.selectbox(
            "Modelo de IA",
            CANDIDATE_MODELS,
            index=0,
        )
        st.divider()
        st.info(
            "Uso gratuito para la comunidad LC100. Verifica siempre el corte de fecha (`corte_fecha`) "
            "de tu unidad antes de aplicar especificaciones."
        )

    tab1, tab2 = st.tabs(["🩺 Opinión de IA (Diagnóstico)", "🔎 Buscar en Registros"])

    with tab1:
        st.subheader("Diagnóstico interpretado con base en los registros")
        st.write(
            "Describe lo que le pasa a tu LC100. El sistema buscará registros relevantes del manual "
            "y redactará una opinión técnica interpretando tu caso con base en ellos."
        )
        col1, col2 = st.columns(2)
        with col1:
            motor = st.text_input("Motor / Subsistema", placeholder="Ej. 1HZ, 1HD-T, 1HD-FTE, 2UZ-FE, AHC")
        with col2:
            anio_corte = st.text_input("Año o corte de fecha (si lo sabes)", placeholder="Ej. 2003, 2002.8-, 2005")

        sintomas = st.text_area(
            "Síntomas, ruidos, fallas o códigos DTC *",
            height=110,
            placeholder="Ej. Pérdida de potencia en subida, código P0300, o la suspensión AHC no sube parejo...",
        )
        revisado = st.text_area(
            "¿Qué ya revisaste, mediste o cambiaste?",
            height=80,
            placeholder="Ej. Bujías nuevas, escáner sin otros códigos, presión de neumáticos revisada...",
        )

        if st.button("Generar Opinión de Diagnóstico", type="primary"):
            if not sintomas.strip():
                st.warning("Escribe al menos los síntomas o códigos DTC para analizar el caso.")
            else:
                query_diag = f"{motor} {anio_corte} {sintomas} {revisado}".strip()
                matches = score_records(records, query_diag, motor_filter, top_k=6)

                if not api_key.strip():
                    st.warning(
                        "Ingresa tu **Gemini API Key** en la barra lateral para generar la Opinión de IA. "
                        "Debajo te muestro los registros del manual encontrados para tu caso:"
                    )
                    render_api_key_guide(compact=True)
                else:
                    with st.spinner("Analizando registros y redactando opinión técnica..."):
                        try:
                            opinion = ask_gemini_diagnosis(
                                api_key=api_key,
                                model_name=selected_model,
                                user_context={
                                    "motor": motor,
                                    "anio_corte": anio_corte,
                                    "sintomas": sintomas,
                                    "revisado": revisado,
                                },
                                matched_records=matches,
                            )
                            st.markdown("### Opinión de Diagnóstico con IA")
                            st.markdown(opinion)
                        except Exception as e:
                            st.error(f"Error al consultar Gemini: {e}")

                st.markdown("### Registros del manual usados como base")
                if not matches:
                    st.info("No hubo coincidencias directas; intenta con términos más generales (ej. `DTC`, `ignition`, `AHC`, `brake`).")
                for m in matches:
                    with st.expander(f"[{m.get('id')}] {m.get('subtema')} — Corte: {m.get('corte_fecha')}"):
                        st.write(f"**Mercado/Serie:** {m.get('mercado_serie')} | **URL:** {m.get('url_origen')}")
                        st.text(m.get("texto", "")[:2500])

    with tab2:
        st.subheader("Consulta directa en los 4,854 registros")
        search_q = st.text_input(
            "Palabra clave, torque, código o pieza",
            placeholder="Ej. cylinder head torque, P0171, front wheel bearing, A750F",
        )
        if search_q.strip():
            results = score_records(records, search_q, motor_filter, top_k=10)
            st.write(f"Mostrando **{len(results)}** resultados principales:")
            for r in results:
                with st.expander(f"[{r.get('id')}] {r.get('subtema')} — Corte: {r.get('corte_fecha')}"):
                    st.write(f"**Mercado/Serie:** {r.get('mercado_serie')} | **URL:** {r.get('url_origen')}")
                    st.text(r.get("texto", "")[:3000])


if __name__ == "__main__":
    main()