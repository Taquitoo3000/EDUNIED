import pandas as pd
import plotly.express as px
import streamlit as st
import pydeck as pdk
from plotly.colors import sample_colorscale

from functions import geo
from functions import limpieza as L

def render():
    
    CACHE = "data/coordenadas_comunidades.csv"
    MORADO_OSCURO = "#7E00D4"
    MORADO_MEDIO = "#8055AB"
    MORADO_CLARO = "#e9c7ff"
    GRIS_TEXTO = "#4a4a4a"
    ROJO="#bd132a"

    ESCALA_MORADA = ["#ff85ff", "#ff39f5", "#ea00ff", "#D400FF", "#B700FF", "#9900ff"]
    ESCALA_ACTITUDES = ["#fd0000","#fd8f00","#d7da47","#72d16f","#4d4fb4"]

    # ------------------------------------------------------------------ datos
    @st.cache_data(show_spinner="Leyendo y limpiando el Excel…")
    def cargar(fuente, _marca):
        return L.cargar(fuente)


    with st.sidebar:
        subido = st.file_uploader("Otro Excel (mismo formato)", type="xlsx")
        if subido is not None:
            base, calidad = cargar(subido, subido.name)
        else:
            st.info("Sube el Excel")
            st.stop()
        #base, calidad = cargar(str(EXCEL), EXCEL.stat().st_mtime)

        cache = geo.cargar_cache(CACHE)
        df = geo.asignar(base, cache)

        st.subheader("Filtros")
        sel_mun = st.multiselect("Municipio", sorted(df["municipio"].dropna().unique()))
        sel_zona = st.multiselect("Zona", sorted(df["zona"].dropna().unique()))
        sel_sexo = st.multiselect("Sexo", sorted(df["sexo"].dropna().unique()))
        sel_edad = st.multiselect("Edad", L.ORD["edad"])
        sel_cap = st.multiselect("Capacitador/a", sorted(df["capacitador"].dropna().unique()))
        fmin, fmax = df["fecha"].min().date(), df["fecha"].max().date()
        rango = st.date_input("Fechas", (fmin, fmax), min_value=fmin, max_value=fmax)

        st.subheader("Geocodificación")
        n_geo = df.loc[df["nivel_geo"] == "comunidad", "comunidad_id"].nunique()
        n_tot = df.loc[df["comunidad_valida"], "comunidad_id"].nunique()
        st.caption(f"Comunidades con coordenadas: **{n_geo} / {n_tot}**")
        if st.button("📍 Geocodificar comunidades (OpenStreetMap)", help="Tarda ~1 s por comunidad y requiere internet."):
            barra = st.progress(0.0, text="Buscando…")
            ok, nf, err = geo.geocodificar(
                base, CACHE, progreso=lambda i, n, c: barra.progress(i / max(n, 1), text=f"{i}/{n} · {c}"))
            st.success(f"Encontradas: {ok} · sin resultado: {nf} · errores de red: {err}")
            st.rerun()

    m = pd.Series(True, index=df.index)
    for col, sel in [("municipio", sel_mun), ("zona", sel_zona), ("sexo", sel_sexo), ("edad", sel_edad),
                    ("capacitador", sel_cap)]:
        if sel:
            m &= df[col].isin(sel)
    if isinstance(rango, tuple) and len(rango) == 2:
        m &= df["fecha"].between(pd.Timestamp(rango[0]), pd.Timestamp(rango[1]))
    f = df[m].copy()
    if f.empty:
        st.warning("Ningún registro cumple los filtros.")
        st.stop()


    # ------------------------------------------------------------------ helpers
    def pct(serie):
        s = serie.dropna().astype(float)
        return 100 * s.mean() if len(s) else float("nan")


    def mostrar(fig, **kw):
        fig.update_layout(margin=dict(l=10, r=10, t=50, b=10), legend_title_text="")
        st.plotly_chart(fig, width="stretch", **kw)


    def conteo(d, col, titulo, orden=None, horizontal=False, color=MORADO_OSCURO):
        t = d[col].astype("object").fillna("Sin dato").value_counts().rename_axis(col).reset_index(name="n")
        if orden:
            t[col] = pd.Categorical(t[col], categories=orden + ["Sin dato"], ordered=True)
            t = t.sort_values(col)
        t["%"] = (100 * t["n"] / t["n"].sum()).round(1)
        x, y = ("n", col) if horizontal else (col, "n")
        fig = px.bar(t, x=x, y=y, text="%", title=titulo, orientation="h" if horizontal else "v",
                    color_discrete_sequence=[color], hover_data={"%": True})
        fig.update_traces(texttemplate="%{text}%", textposition="outside", cliponaxis=False)
        fig.update_layout(xaxis_title=None, yaxis_title=None)
        if horizontal:
            fig.update_yaxes(autorange="reversed")
        mostrar(fig)


    def pct_bloque(d, bloque, titulo, color=MORADO_OSCURO):
        t = pd.DataFrame({"opción": list(bloque.values()),
                        "%": [pct(d[c]) for c in bloque], "n": [d[c].notna().sum() for c in bloque]})
        t = t.sort_values("%")
        fig = px.bar(t, x="%", y="opción", orientation="h", text="%", title=titulo,
                    color_discrete_sequence=[color], hover_data={"n": True})
        fig.update_traces(texttemplate="%{text:.0f}%", textposition="outside", cliponaxis=False)
        fig.update_layout(xaxis_range=[0, 110], yaxis_title=None, xaxis_title="% de quienes contestaron")
        mostrar(fig)


    def apilado(d, fila, col, orden_col, titulo, colores=None):
        t = pd.crosstab(d[fila], d[col], normalize="index").mul(100).round(1)
        t = t.reindex(columns=orden_col)
        fig = px.bar(t, barmode="stack", orientation="h", title=titulo, color_discrete_sequence=colores,
                    labels={"value": "%", fila: ""})
        fig.update_layout(xaxis_title="%", yaxis_title=None)
        mostrar(fig)

    def mapa_3d(agg, nombre, etiqueta, metrica, nivel, estilo):
        """Columnas 3D: altura = nº de encuestas, color = métrica elegida."""
        a = agg.copy()
        a["nombre"] = a[nombre]
        if metrica == "n":
            val = a["n"].astype(float)
            a["valor_txt"] = a["n"].astype(int).astype(str)
        else:
            val = a[etiqueta].astype(float)
            a["valor_txt"] = val.map(lambda v: "s/d" if pd.isna(v) else f"{v:.0f}%")
        lo, hi = val.min(), val.max()
        t = ((val - lo) / (hi - lo)).fillna(0) if hi > lo else val * 0 + 0.5
        cols = sample_colorscale("YlOrRd", t.clip(0, 1).tolist())
        a["color"] = [[int(float(x)) for x in c[4:-1].split(",")] + [220] for c in cols]
        escala = (30000 if nivel == "Municipio" else 9000) / max(a["n"].max(), 1)
        capa = pdk.Layer(
            "ColumnLayer", a, get_position=["lon_p", "lat_p"], get_elevation="n", elevation_scale=escala,
            radius=5500 if nivel == "Municipio" else 1800, get_fill_color="color", extruded=True,
            pickable=True, auto_highlight=True)
        vista = pdk.ViewState(latitude=geo.CENTRO_GTO["lat"], longitude=geo.CENTRO_GTO["lon"],
                            zoom=7.6, pitch=55, bearing=-15)
        tip = {"html": "<b>{nombre}</b><br/>Encuestas: {n}<br/>" + (etiqueta + ": {valor_txt}" if metrica != "n" else ""),
            "style": {"backgroundColor": "#222", "color": "white"}}
        st.pydeck_chart(pdk.Deck(layers=[capa], initial_view_state=vista, tooltip=tip, map_style=estilo), height=620)
        st.markdown(
            f"<div style='display:flex;align-items:center;gap:8px;font-size:13px'>{etiqueta}: {lo:.0f}"
            "<div style='width:160px;height:10px;background:linear-gradient(90deg,#ffffcc,#fd8d3c,#800026)'></div>"
            f"{hi:.0f}</div>", unsafe_allow_html=True)


    # ------------------------------------------------------------------ encabezado y KPIs
    st.title("Comunidades rurales de Guanajuato 2026")
    st.caption(f"{len(f)} encuestas de {len(df)} · {f['municipio'].nunique()} municipios · "
            f"{f.loc[f['comunidad_valida'], 'comunidad_id'].nunique()} comunidades")

    k = st.columns(6)
    k[0].metric("Encuestas", len(f))
    k[1].metric("Mujeres", f"{pct(f['sexo'].map({'Mujer': 1.0, 'Hombre': 0.0})):.0f}%")
    k[2].metric("Conoce bien los DDHH", f"{pct(f['m_conoce_bien']):.0f}%")
    k[3].metric("Conoce la PRODHEG", f"{pct(f['m_conoce_prodheg']):.0f}%")
    k[4].metric("Sabe a dónde acudir", f"{pct(f['m_sabe_acudir']):.0f}%")
    k[5].metric("Vulneración (12 m)", f"{pct(f['m_vulnerado']):.0f}%",
                help=f"Sobre {f['m_vulnerado'].notna().sum()} personas que contestaron P4.")

    tabs = st.tabs(["🗺️ Mapa", "👥 Perfil", "📘 Conocimiento", "⚠️ Vulneración y temas", "💬 Actitudes",
                    "🎓 Capacitación", "🧹 Datos y calidad"])

    # ------------------------------------------------------------------ MAPA
    METRICAS = {
        "Número de encuestas": "n",
        "% conoce bien los DDHH": "m_conoce_bien",
        "% nunca ha escuchado de DDHH": "m_nunca_escucho",
        "% conoce la PRODHEG": "m_conoce_prodheg",
        "% sabe a dónde acudir": "m_sabe_acudir",
        "% reporta vulneración (12 m)": "m_vulnerado",
        "% percibe discriminación": "m_percibe_discriminacion",
        "% cree que las autoridades respetan derechos": "m_autoridades_respetan",
    }
    with tabs[0]:
        c0, c1, c2, c3 = st.columns([1, 1, 2, 1])
        vista3d = c0.radio("Vista", ["2D", "3D"], horizontal=True)
        nivel = c1.radio("Nivel", ["Municipio", "Comunidad"], horizontal=True)
        etiqueta = c2.selectbox("Colorear por", list(METRICAS))
        estilo = c3.selectbox("Mapa base", ["light", "dark", "road"] if vista3d == "3D"
                            else ["light", "dark", "open-street-map", "satellite-streets"])
        metrica = METRICAS[etiqueta]

        d = f if nivel == "Municipio" else f[f["nivel_geo"] == "comunidad"]
        if nivel == "Municipio":
            claves, nombre = ["municipio", "lat_muni", "lon_muni"], "municipio"
            d = d.rename(columns={"lat_muni": "lat_p", "lon_muni": "lon_p"})
            claves = ["municipio", "lat_p", "lon_p"]
        else:
            d = d.rename(columns={"lat": "lat_p", "lon": "lon_p"})
            claves = ["comunidad_id", "municipio", "lat_p", "lon_p"]
            nombre = "comunidad_id"

        if nivel == "Comunidad" and d.empty:
            st.info("Aún no hay comunidades con coordenadas propias. Pulsa **📍 Geocodificar comunidades** en la barra "
                    "lateral (o corre `python geocodificar.py`). Mientras tanto usa el nivel Municipio.")
        else:
            g = d.groupby(claves, observed=True)
            agg = g.size().rename("n").reset_index()
            if metrica != "n":
                agg[etiqueta] = g[metrica].apply(lambda s: pct(s)).values
                agg["n con dato"] = g[metrica].apply(lambda s: s.notna().sum()).values
            color = "n" if metrica == "n" else etiqueta
            hover = {"n": True, "lat_p": False, "lon_p": False}
            if metrica != "n":
                hover.update({etiqueta: ":.0f", "n con dato": True})
            if vista3d == "3D":
                mapa_3d(agg, nombre, etiqueta, metrica, nivel, estilo)
            else:
                fig = px.scatter_map(
                    agg, lat="lat_p", lon="lon_p", size="n", color=color, hover_name=nombre, hover_data=hover,
                    color_continuous_scale="Plotly3_r" if metrica != "m_autoridades_respetan" else "Plotly3_r",
                    size_max=32, zoom=7.2, center=geo.CENTRO_GTO, map_style=estilo, height=620)
                fig.update_layout(margin=dict(l=0, r=0, t=0, b=0))
                st.plotly_chart(fig, width="stretch")
            st.caption("Tamaño = número de encuestas. Con 1–3 encuestas por punto los porcentajes son **muy ruidosos**: "
                    "léelos como pistas, no como diferencias estadísticas.")
            if nivel == "Municipio":
                st.caption("Los municipios se ubican en su cabecera (coordenadas aproximadas).")
            else:
                sin = f.loc[f["comunidad_valida"] & (f["nivel_geo"] != "comunidad"), "comunidad_id"].dropna().unique()
                if len(sin):
                    with st.expander(f"{len(sin)} comunidades sin coordenadas propias (no aparecen)"):
                        st.write(", ".join(sorted(sin)))
            st.dataframe(agg.drop(columns=["lat_p", "lon_p"]).sort_values("n", ascending=False),
                        width="stretch", hide_index=True)

    # ------------------------------------------------------------------ PERFIL
    with tabs[1]:
        a, b = st.columns(2)
        with a:
            conteo(f, "edad", "Edad", L.ORD["edad"])
            conteo(f, "escolaridad", "Escolaridad", L.ORD["escolaridad"])
            conteo(f, "zona", "Zona", sorted(f["zona"].dropna().unique().tolist()))
        with b:
            conteo(f, "sexo", "Sexo", color=MORADO_MEDIO)
            conteo(f, "ocupacion", "Ocupación", horizontal=True, color=MORADO_MEDIO)
            conteo(f, "capacitador", "Encuestas por capacitador/a", horizontal=True, color=GRIS_TEXTO)
        t = f.groupby("mes").size().reset_index(name="encuestas")
        mostrar(px.bar(t, x="mes", y="encuestas", title="Encuestas por mes", color_discrete_sequence=[MORADO_OSCURO]))
        top = f["municipio"].value_counts().head(15).rename_axis("municipio").reset_index(name="n")
        fig = px.bar(top, x="n", y="municipio", orientation="h", title="Municipios con más encuestas",
                    color_discrete_sequence=[MORADO_OSCURO])
        fig.update_yaxes(autorange="reversed")
        mostrar(fig)

    # ------------------------------------------------------------------ CONOCIMIENTO
    with tabs[2]:
        a, b = st.columns(2)
        with a:
            conteo(f, "p1_escucho_ddhh", "P1 · ¿Has escuchado hablar de los Derechos Humanos?",
                L.ORD["p1_escucho_ddhh"], horizontal=True)
        with b:
            conteo(f, "p2_conoce_institucion", "P2 · ¿Conoces la institución que los defiende (PRODHEG)?",
                L.ORD["p2_conoce_institucion"], horizontal=True, color=MORADO_CLARO)
        pct_bloque(f, L.P3, "P3 · Derechos que cree tener (% que marcó cada uno)")
        a, b = st.columns(2)
        with a:
            apilado(f.dropna(subset=["escolaridad", "p1_escucho_ddhh"]), "escolaridad", "p1_escucho_ddhh",
                    L.ORD["p1_escucho_ddhh"], "P1 según escolaridad (%)", [ROJO, "#E8C27A", MORADO_MEDIO])
        with b:
            apilado(f.dropna(subset=["edad", "p2_conoce_institucion"]), "edad", "p2_conoce_institucion",
                    L.ORD["p2_conoce_institucion"], "P2 según edad (%)", [ROJO, "#E8C27A", MORADO_MEDIO])

    # ------------------------------------------------------------------ VULNERACIÓN
    with tabs[3]:
        a, b = st.columns(2)
        with a:
            v = f["p4_vulnerado"].map({True: "Sí", False: "No"}).fillna("Sin dato")
            t = v.value_counts().rename_axis("resp").reset_index(name="n")
            mostrar(px.pie(t, names="resp", values="n", hole=0.5, title="P4 · ¿Se vulneró alguno de tus derechos (12 m)?",
                        color="resp", color_discrete_map={"Sí": ROJO, "No": MORADO_OSCURO, "Sin dato": GRIS_TEXTO}))
        with b:
            conteo(f.dropna(subset=["p5_area_vulneracion"]), "p5_area_vulneracion",
                "P5 · Área donde ocurrió (solo quienes dijeron Sí)", horizontal=True, color=ROJO)
        conteo(f, "p6_sabe_donde_acudir", "P6 · ¿Sabes a dónde acudir si violan tus derechos?",
            L.ORD["p6_sabe_donde_acudir"], horizontal=True, color=MORADO_MEDIO)
        pct_bloque(f, L.P7, "P7 · Temas de mayor preocupación en la comunidad", color=ROJO)
        st.caption("Nota: las 24 encuestas sin folio no traen P4; por eso P4 se calcula sobre quienes sí contestaron.")

    # ------------------------------------------------------------------ ACTITUDES
    with tabs[4]:
        filas = []
        for c, etq in L.P8.items():
            vc = f[c].value_counts(normalize=True).reindex(L.ORD["likert"]).fillna(0) * 100
            filas += [{"afirmación": etq, "respuesta": r, "%": vc[r]} for r in L.ORD["likert"]]
        t = pd.DataFrame(filas)
        fig = px.bar(t, x="%", y="afirmación", color="respuesta", orientation="h", barmode="stack",
                    category_orders={"respuesta": L.ORD["likert"]}, color_discrete_sequence=ESCALA_ACTITUDES,
                    title="Acuerdo con afirmaciones sobre la comunidad (%)", height=480)
        fig.update_layout(yaxis_title=None, xaxis_title="%", legend=dict(orientation="h", y=-0.15))
        mostrar(fig)
        st.caption("La afirmación de discriminación está redactada en negativo: más acuerdo = peor percepción.")

        col = st.selectbox("Promedio (1 = muy en desacuerdo … 5 = muy de acuerdo) por:", ["sexo", "edad", "escolaridad", "zona"])
        prom = (f.melt(id_vars=col, value_vars=[c + "_n" for c in L.P8], var_name="item", value_name="valor")
                .dropna().assign(item=lambda x: x["item"].str.replace("_n", "").map(L.P8))
                .groupby([col, "item"], observed=True)["valor"].mean().reset_index())
        mostrar(px.bar(prom, x="valor", y="item", color=col, barmode="group", orientation="h",
                    title=f"Puntaje medio por {col}", range_x=[1, 5], height=520))

    # ------------------------------------------------------------------ CAPACITACIÓN
    with tabs[5]:
        a, b = st.columns(2)
        with a:
            conteo(f, "p9_interes_capacitacion", "P9 · ¿Te interesa recibir capacitación?", horizontal=True, color=MORADO_MEDIO)
        with b:
            conteo(f, "p10_modalidad", "P10 · ¿Cómo prefieres recibirla?", horizontal=True)
        st.subheader("P11 · Comentarios abiertos")
        com = f.dropna(subset=["p11_comentario"])[["municipio", "comunidad", "sexo", "edad", "p11_comentario"]]
        st.caption(f"{len(com)} comentarios con contenido (se omiten vacíos, '…' y 'No').")
        st.dataframe(com.rename(columns={"p11_comentario": "comentario"}), width="stretch", hide_index=True)

    # ------------------------------------------------------------------ DATOS
    with tabs[6]:
        st.subheader("Problemas detectados y cómo se trataron")
        st.dataframe(calidad, width="stretch", hide_index=True)
        st.subheader("Datos limpios (con los filtros aplicados)")
        mostrar_cols = [c for c in f.columns if not c.startswith("m_") and not c.endswith("_n")]
        st.dataframe(f[mostrar_cols], width="stretch", hide_index=True)
        d1, d2, d3 = st.columns(3)
        d1.download_button("⬇️ Encuestas limpias (CSV)", f.to_csv(index=False).encode("utf-8-sig"),
                        "encuestas_limpio.csv", "text/csv")
        d2.download_button("⬇️ P3 derechos (largo)", L.a_largo(f, L.P3, "derecho").to_csv(index=False).encode("utf-8-sig"),
                        "p3_derechos_largo.csv", "text/csv")
        d3.download_button("⬇️ P7 temas (largo)", L.a_largo(f, L.P7, "tema").to_csv(index=False).encode("utf-8-sig"),
                        "p7_temas_largo.csv", "text/csv")