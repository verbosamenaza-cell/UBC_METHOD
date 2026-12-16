"""Versión dorada de la app UBC. Guarda este archivo junto a tu app, renombrada a app_ubc.py.

Ejecutar:
    streamlit run app_dorado.py --theme.base dark --theme.primaryColor "#FFD72E"

Usa los mismos datos, cálculos y PDF de app_ubc.py; solo cambia la presentación.
"""
import sys
import types
from pathlib import Path

CSS = """
<style>
.stApp { background:#141416; }
header[data-testid="stHeader"] { background:transparent; }
.block-container { max-width:1080px; }
[data-testid="stSidebar"] { background:#1A1A1D; border-right:1px solid #2E2E32; }
[data-testid="stSidebar"] h3 { border-bottom:2px solid #FFD72E; font-size:1.05rem; }
[data-testid="stSelectbox"] div[data-baseweb="select"] > div,
[data-testid="stSelectbox"] [role="group"],
[data-testid="stNumberInputContainer"] {
  background:#232327 !important; border:1px solid #48484F !important; border-radius:12px !important; }
[data-testid="stSelectbox"] div[data-baseweb="select"] > div:hover,
[data-testid="stSelectbox"] div[data-baseweb="select"] > div:focus-within,
[data-testid="stSelectbox"] [role="group"]:focus-within { border-color:#FFD72E !important; }
[data-testid="stSelectbox"] svg { color:#FFD72E; fill:#FFD72E; }
/* Lista desplegada en dorado */
[data-baseweb="popover"] ul, [role="listbox"] {
  background:#232115 !important; border:1px solid #FFD72E; border-radius:12px; }
[role="listbox"] [role="option"]:hover { background:#4A3F12 !important; }
[role="listbox"] [role="option"][aria-selected="true"] { background:#FFD72E !important; }
[role="listbox"] [role="option"][aria-selected="true"] * {
  color:#141416 !important; background:transparent !important; font-weight:700; }
[data-testid="stAlertContainer"] {
  background:linear-gradient(90deg,#FFF08A,#FFD72E 55%,#E5B50B); border-radius:16px; }
[data-testid="stAlertContainer"] p { color:#141416; font-size:1.5rem; }
[data-testid="stDownloadButton"] button { background:#FFD72E; border:0; border-radius:14px; }
[data-testid="stDownloadButton"] button p { color:#141416; font-weight:700; }
</style>
"""

origen = Path(__file__).with_name("app_ubc.py")
if not origen.exists():
    raise SystemExit("Falta app_ubc.py (tu app UBC) en la misma carpeta.")
codigo = origen.read_text(encoding="utf-8").replace("\r\n", "\n")


def cambiar(viejo, nuevo):
    global codigo
    if viejo not in codigo:
        raise SystemExit(f"app_ubc.py no coincide con la versión esperada: {viejo[:60]}")
    codigo = codigo.replace(viejo, nuevo, 1)


# Colores dorados en los gráficos
cambiar('C_MEJOR, C_VIABLE, C_DESCARTADO = "#1B7F4C", "#5B7C99", "#C0392B"',
        'C_MEJOR, C_VIABLE, C_DESCARTADO = "#FFD72E", "#8A8A92", "#E0554A"')
cambiar('{"Geometría": "#34495E", "RMR": "#2E86C1", "RSS": "#F39C12"}',
        '{"Geometría": "#8A8A92", "RMR": "#B8920A", "RSS": "#FFD72E"}')

# Menos texto
cambiar('''st.caption("Puntaje total = Geometría y leyes + RMR + RSS (mineral, caja techo y caja piso). "
           "Un valor de -49 en cualquier tabla descarta el método.")''',
        "st.markdown(CSS, unsafe_allow_html=True)")
cambiar('''st.caption("Cifras del libro de explotación subterránea (OCR de un escaneo): "
                   "verifícalas antes de usarlas en un estudio.")''',
        'st.caption("Cifras leídas de un escaneo: verifícalas.")')
cambiar('''                for campo, etiqueta in ETIQUETAS:
                    st.markdown(f"**{etiqueta}.** {getattr(c, campo)}")
                st.caption(f"Fuente: {c.fuente}")''',
        '''                with st.expander("Ver detalles"):
                    for campo, etiqueta in ETIQUETAS:
                        st.markdown(f"**{etiqueta}.** {getattr(c, campo)}")
                    st.caption(f"Fuente: {c.fuente}")''')

# Gráficos oscuros solo en pantalla (el PDF sigue en blanco)
cambiar('st.pyplot(grafico_totales(resultados), width="stretch")',
        '''with plt.rc_context(OSCURO):
        st.pyplot(grafico_totales(resultados), width="stretch")''')
cambiar('''    fig_apilado = grafico_apilado(resultados)
    if fig_apilado is not None:
        with st.expander("Ver aporte por componente"):
            st.pyplot(fig_apilado, width="stretch")''',
        '''    with plt.rc_context(OSCURO):
        fig_apilado = grafico_apilado(resultados)
        if fig_apilado is not None:
            with st.expander("Ver aporte por componente"):
                st.pyplot(fig_apilado, width="stretch")''')

modulo = types.ModuleType("app_ubc_dorada")
modulo.__dict__.update(CSS=CSS, __file__=str(origen), OSCURO={
    "figure.facecolor": "#1C1C1F", "axes.facecolor": "#1C1C1F", "savefig.facecolor": "#1C1C1F",
    "text.color": "#F4F4F5", "axes.labelcolor": "#C4C4CA", "axes.edgecolor": "#48484F",
    "xtick.color": "#C4C4CA", "ytick.color": "#C4C4CA"})
sys.modules[modulo.__name__] = modulo
exec(compile(codigo, str(origen), "exec"), modulo.__dict__)
