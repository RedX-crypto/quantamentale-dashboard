import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import os
import re
import requests

# Import yfinance per i dati storici
try:
    import yfinance as yf
except ImportError:
    yf = None

st.set_page_config(page_title="Quantamentale System", page_icon="📈", layout="wide")

st.markdown("""
<style>
[data-testid="stMetricDelta"] svg {
    display: none !important;
}
</style>
""", unsafe_allow_html=True)

DARK_GRID = "rgba(255, 255, 255, 0.10)"

def style_dark_chart(fig, title, y_title="", x_title="", height=460, showlegend=True, y_type="linear", y_range=None):
    yaxis_cfg = dict(type=y_type, showgrid=True, gridcolor=DARK_GRID)
    if y_range is not None:
        yaxis_cfg["range"] = y_range
    fig.update_layout(
        title=dict(text=title, font=dict(size=16)),
        yaxis_title=y_title,
        xaxis_title=x_title,
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        height=height,
        margin=dict(l=30, r=30, t=50, b=30),
        xaxis=dict(showgrid=True, gridcolor=DARK_GRID),
        yaxis=yaxis_cfg,
        showlegend=showlegend
    )
    return fig

# ------------------------------------------------------------------------------
# UTILITY PERCORSI & CARICAMENTO DATI
# ------------------------------------------------------------------------------
def find_excel_file(filename):
    script_dir = os.path.dirname(os.path.abspath(__file__)) if '__file__' in globals() else os.getcwd()
    user_home = os.path.expanduser("~")
    base_sys = os.path.join(user_home, "Desktop", "System")
    base_scripts = os.path.join(base_sys, "01_Script_RStudio_Python_Terminal")

    search_paths = [
        os.path.join(script_dir, filename),
        filename,
        os.path.join(base_scripts, "ETF_Quant_RStudio", filename),
        os.path.join(base_scripts, "Crypto_Quant_RStudio", filename),
        os.path.join(base_scripts, "Obbligazioni_RStudio", filename),
        os.path.join(base_scripts, "Semaforo_RStudio", "ETF", filename),
        os.path.join(base_scripts, "Semaforo_RStudio", "Crypto", filename),
        os.path.join(base_sys, "02_Dati", filename),
        os.path.join(user_home, filename),
        os.path.join(user_home, "Desktop", filename),
    ]
    for p in search_paths:
        if os.path.exists(p):
            return p

    if os.path.exists(base_sys):
        for root, _, files in os.walk(base_sys):
            if filename in files:
                return os.path.join(root, filename)
    return None

def strip_timezone(series):
    s = pd.to_datetime(series)
    if hasattr(s.dt, 'tz') and s.dt.tz is not None:
        return s.dt.tz_localize(None)
    return s

def clean_country_name(name):
    n = str(name).strip().lower()
    n = re.sub(r'[^a-z0-9]', '', n)
    aliases = {
        "uk": "regnounito", "unitedkingdom": "regnounito",
        "usa": "america", "unitedstates": "america", "us": "america",
        "southkorea": "coreadelsud", "korea": "coreadelsud", "corea": "coreadelsud",
        "southafrica": "sudafrica",
        "arabia": "arabiasaudita", "saudiarabia": "arabiasaudita",
        "france": "francia"
    }
    return aliases.get(n, n)

def compute_rsi_wilder(close_series, period=14):
    delta = close_series.diff()
    gain = delta.clip(lower=0).ewm(alpha=1.0 / period, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1.0 / period, adjust=False).mean()
    rs = gain / (loss + 1e-12)
    return 100.0 - (100.0 / (1.0 + rs))

def semaforo_badge(col_name):
    c = str(col_name).strip().upper()
    if c == "VERDE":
        return "🟢 VERDE"
    if c == "ARANCIONE":
        return "🟠 ARANCIONE"
    if c == "ROSSO":
        return "🔴 ROSSO"
    return f"⚪ {col_name}"

# Tutti i ticker fallback rigorosamente in EUR (allineati a ETF_Predictor.R v6.0)
fallback_tickers = {
    "Arabia": "IUSS.DE", "India": "NDIA.MI", "Germania": "MD4X.DE", "Taiwan": "FLXT.DE",
    "Spagna": "XESP.DE", "Francia": "IS3U.DE", "UK": "SXRW.DE", "Italia": "ITAMID.MI",
    "Canada": "CSCA.MI", "America": "CSSPX.MI", "Sud Africa": "SRSA.MI", "Messico": "D5BI.DE",
    "Giappone": "VJPA.MI", "Argentina": "ALAT.MI", "Brasile": "4BRZ.DE", "Cina": "ICGA.DE",
    "Corea": "KOR.MI", "Indonesia": "INDO.MI"
}

# Mappa Valuta di esposizione per Diagnostica FX (chiavi normalizzate via clean_country_name)
COUNTRY_CURRENCY_MAP = {
    "america": "USD", "giappone": "JPY", "regnounito": "GBP", "canada": "CAD",
    "germania": "EUR", "francia": "EUR", "italia": "EUR", "spagna": "EUR",
    "taiwan": "TWD", "coreadelsud": "KRW", "india": "INR", "cina": "CNY",
    "brasile": "BRL", "messico": "MXN", "sudafrica": "ZAR", "indonesia": "IDR",
    "arabiasaudita": "USD",  # SAR ancorato a USD
    "argentina": "USD"       # ALAT.MI proxy LatAm/ADR in USD
}

# Paniere Obbligazionario UCITS EUR (allineato a Indicatore_Bond_ML_Live.R)
BOND_PTF_MAP = {
    "Bond: IBGS (Euro 1-3Y)": "IBGS.MI",
    "Bond: IBGM (Euro 7-10Y)": "IBGM.MI",
    "Bond: IBGL (Euro 15-30Y)": "IBGL.MI",
    "Bond: IBCI (Euro Inflazione)": "IBCI.MI",
    "Bond: IHYG (Euro High Yield)": "IHYG.MI",
}
TICKER_TO_BOND_LABEL = {v: k for k, v in BOND_PTF_MAP.items()}

CASH_LABEL = "Cash: Liquidità su Conto (€)"

@st.cache_data(ttl=3600)
def load_etf_history(ticker):
    if yf is not None and ticker:
        try:
            df_yf = yf.Ticker(ticker).history(period="max")
            if not df_yf.empty:
                df_yf = df_yf.reset_index()
                date_col = [c for c in df_yf.columns if 'date' in c.lower() or 'data' in c.lower()][0]
                df_yf[date_col] = strip_timezone(df_yf[date_col]).dt.normalize()
                df_yf = df_yf.sort_values(by=date_col).drop_duplicates(subset=[date_col], keep="last")
                return df_yf[[date_col, 'Open', 'High', 'Low', 'Close']].rename(
                    columns={date_col: 'Date'}
                ).dropna()
        except Exception:
            pass
    return None

def to_monthly_closed_series(df_daily):
    if df_daily is None or df_daily.empty:
        return pd.Series(dtype=float)
    s = df_daily[['Date', 'Close']].dropna().copy()
    s['Date'] = pd.to_datetime(s['Date'])
    s = s.sort_values('Date')
    s['Mese'] = s['Date'].dt.strftime('%Y-%m')
    curr_m = pd.Timestamp.today().strftime('%Y-%m')
    s = s[s['Mese'] < curr_m]
    if s.empty:
        return pd.Series(dtype=float)
    return s.groupby('Mese')['Close'].last().sort_index()

@st.cache_data(ttl=3600)
def load_yahoo_fx_monthly(ticker):
    if yf is None or not ticker:
        return pd.Series(dtype=float)
    try:
        df_yf = yf.Ticker(ticker).history(period="3y")
        if df_yf.empty:
            return pd.Series(dtype=float)
        df_yf = df_yf.reset_index()
        date_col = [c for c in df_yf.columns if 'date' in c.lower() or 'data' in c.lower()][0]
        df_yf[date_col] = strip_timezone(df_yf[date_col]).dt.normalize()
        df_yf = df_yf.rename(columns={date_col: 'Date'})[['Date', 'Close']].dropna()
        df_yf = df_yf[df_yf['Close'] > 0]
        return to_monthly_closed_series(df_yf)
    except Exception:
        return pd.Series(dtype=float)

@st.cache_data(ttl=3600)
def compute_fx_diagnostics_live(etf_items):
    """
    Raggi X FX sugli ETF Paesi (ultimi 12 mesi chiusi):
    separa la performance in EUR in Borsa Locale pura + Effetto Cambio vs EUR.
    etf_items: tupla di (Paese, Ticker_YF, Allocazione, Score_Quant)
    """
    if yf is None or not etf_items:
        return pd.DataFrame(), "N/D"

    s_eurusd = load_yahoo_fx_monthly("EURUSD=X")
    if len(s_eurusd) < 13:
        return pd.DataFrame(), "N/D"

    fx_cache = {
        "EUR": pd.Series(1.0, index=s_eurusd.index),
        "USD": s_eurusd
    }

    def get_eur_fx_series(cc):
        if cc in fx_cache:
            return fx_cache[cc]
        s_out = pd.Series(dtype=float)
        if cc in ("JPY", "GBP", "CAD"):
            s_dir = load_yahoo_fx_monthly(f"EUR{cc}=X")
            if len(s_dir) >= 13:
                s_out = s_dir
        if len(s_out) < 13:
            s_usd_cc = load_yahoo_fx_monthly(f"{cc}=X")
            if len(s_usd_cc) >= 13:
                common = s_eurusd.index.intersection(s_usd_cc.index)
                if len(common) >= 13:
                    s_out = (s_eurusd.loc[common] * s_usd_cc.loc[common]).sort_index()
        if len(s_out) < 13:
            s_dir = load_yahoo_fx_monthly(f"EUR{cc}=X")
            if len(s_dir) >= 13:
                s_out = s_dir
        fx_cache[cc] = s_out
        return s_out

    rows = []
    last_fx_month = str(s_eurusd.index[-1])

    for paese, ticker, alloc_eur, score_q in etf_items:
        cc = COUNTRY_CURRENCY_MAP.get(clean_country_name(paese), "USD")
        df_h = load_etf_history(ticker)
        s_etf = to_monthly_closed_series(df_h)
        s_fx = get_eur_fx_series(cc)

        if len(s_etf) < 13 or len(s_fx) < 13:
            continue

        # Allinea su calendario mensile continuo con tolleranza 1 mese (es. NDIA.MI)
        all_m = sorted(set(s_etf.index).union(set(s_fx.index)))
        df_pair = pd.DataFrame({
            "P_eur": s_etf.reindex(all_m).ffill(limit=1),
            "FX": s_fx.reindex(all_m).ffill(limit=1)
        }).dropna()

        if len(df_pair) < 13:
            continue

        df_pair["FX_inv"] = 1.0 / df_pair["FX"]          # >0 se valuta estera si rafforza vs EUR
        df_pair["P_loc"] = df_pair["P_eur"] * df_pair["FX"]

        eur_12m = (df_pair["P_eur"].iloc[-1] / df_pair["P_eur"].iloc[-13] - 1.0) * 100.0
        loc_12m = (df_pair["P_loc"].iloc[-1] / df_pair["P_loc"].iloc[-13] - 1.0) * 100.0
        fx_12m = (df_pair["FX_inv"].iloc[-1] / df_pair["FX_inv"].iloc[-13] - 1.0) * 100.0
        fx_6m = (df_pair["FX_inv"].iloc[-1] / df_pair["FX_inv"].iloc[-7] - 1.0) * 100.0
        sm12_fx = float(df_pair["FX_inv"].tail(12).mean())
        fx_vs_sm12 = (df_pair["FX_inv"].iloc[-1] / sm12_fx - 1.0) * 100.0 if sm12_fx > 0 else 0.0

        fx_12m_r = round(float(fx_12m), 1)
        if cc == "EUR":
            camp_code, camp_lbl = "BASE_EUR", "💶 BASE EUR (0 FX)"
        elif fx_12m_r >= 2.0:
            camp_code, camp_lbl = "SPINTA", "🟢 SPINTA FX (+)"
        elif fx_12m_r <= -2.0:
            camp_code, camp_lbl = "FRENO", "🔴 FRENO FX (-)"
        else:
            camp_code, camp_lbl = "NEUTRO", "⚪ NEUTRO FX"
            
        rows.append({
            "Paese": paese,
            "Valuta": cc,
            "Attivo_v6": int(alloc_eur) > 0,
            "Score_Quant": float(score_q),
            "Loc_12M": round(float(loc_12m), 1),
            "FX_12M": round(float(fx_12m), 1),
            "EUR_12M": round(float(eur_12m), 1),
            "FX_6M": round(float(fx_6m), 1),
            "FX_vs_SMA12": round(float(fx_vs_sm12), 1),
            "Camp_Code": camp_code,
            "Campanello": camp_lbl
        })

    if not rows:
        return pd.DataFrame(), last_fx_month

    df_fx = pd.DataFrame(rows).sort_values(by="Score_Quant", ascending=False).reset_index(drop=True)
    return df_fx, last_fx_month

@st.cache_data(ttl=3600)
def load_crypto_history(crypto_code, interval="1wk", currency="USD"):
    symbol = f"{crypto_code}-{currency}"
    if yf is not None:
        try:
            period_arg = "max" if interval == "1wk" else "5y"
            df_yf = yf.Ticker(symbol).history(period=period_arg, interval=interval)
            if not df_yf.empty:
                df_yf = df_yf.reset_index()
                date_col = [c for c in df_yf.columns if 'date' in c.lower() or 'data' in c.lower()][0]
                df_yf[date_col] = strip_timezone(df_yf[date_col]).dt.normalize()
                df_yf = df_yf.sort_values(by=date_col).drop_duplicates(subset=[date_col], keep="last")
                return df_yf[[date_col, 'Open', 'High', 'Low', 'Close']].rename(
                    columns={date_col: 'Date'}
                ).dropna()
        except Exception:
            pass
    return None

def filter_by_horizon(df, horizon):
    if df is None or df.empty:
        return df, 0.0, 0.0, 0.0
    df_c = df.copy()
    df_c['Date'] = pd.to_datetime(df_c['Date'])
    df_c = df_c.sort_values('Date')
    last_date = df_c['Date'].max()

    offset_map = {
        "1 Mese": pd.DateOffset(months=1),
        "3 Mesi": pd.DateOffset(months=3),
        "6 Mesi": pd.DateOffset(months=6),
        "1 Anno": pd.DateOffset(years=1),
        "3 Anni": pd.DateOffset(years=3),
        "5 Anni": pd.DateOffset(years=5),
    }
    start_target = last_date - offset_map[horizon] if horizon in offset_map else df_c['Date'].min()
    df_filtered = df_c[df_c['Date'] >= start_target].copy()
    if df_filtered.empty:
        df_filtered = df_c.tail(2).copy()

    p_start = float(df_filtered['Close'].iloc[0])
    p_end = float(df_filtered['Close'].iloc[-1])
    ret_pct = ((p_end - p_start) / p_start) * 100.0 if p_start > 0 else 0.0
    return df_filtered, p_start, p_end, ret_pct

@st.cache_data(ttl=1800)
def load_all_data():
    etf_file = find_excel_file("Archivio_ETF_Definitivo.xlsx")
    db_file = find_excel_file("DataBase.xlsx")
    records = []
    etf_meta = {
        "last_month": "N/D",
        "budget_totale": 1000,
        "max_etf": 3,
        "sma_len": 12,
        "isteresi_pct": 2,
        "keep_rank": 10,
        "cash_eur": 0
    }

    macro_data_dict = {}
    if db_file:
        try:
            xls_macro = pd.ExcelFile(db_file)
            macro_sheet = next(
                (s for s in xls_macro.sheet_names if "macro" in s.lower()),
                xls_macro.sheet_names[0]
            )
            df_macro = pd.read_excel(xls_macro, sheet_name=macro_sheet)
            voto_col = "Voto" if "Voto" in df_macro.columns else ("Grade" if "Grade" in df_macro.columns else None)
            req_cols = [c for c in [voto_col, "Country"] if c is not None]
            df_macro_valid = df_macro.dropna(subset=req_cols).copy()
            if 'Data' in df_macro_valid.columns:
                df_macro_valid['Data'] = pd.to_datetime(df_macro_valid['Data'], errors='coerce')
                df_macro_valid = df_macro_valid.sort_values('Data')
            df_latest = df_macro_valid.groupby('Country').last().reset_index()

            for _, row in df_latest.iterrows():
                p_key = clean_country_name(row['Country'])
                voto_v = float(row[voto_col]) if voto_col and pd.notna(row[voto_col]) else np.nan
                pil_num = pd.to_numeric(row.get('PIL', np.nan), errors='coerce')
                if pd.notna(pil_num):
                    pil_v = f"{pil_num * 100:+.2f}%" if abs(pil_num) < 1 else f"{pil_num:+.2f}%"
                else:
                    pil_v = "N/D"
                pmi_cols = [c for c in df_latest.columns if 'pmi' in str(c).lower()]
                pmi_num = pd.to_numeric(row[pmi_cols[0]], errors='coerce') if pmi_cols else np.nan
                pmi_v = round(float(pmi_num), 1) if pd.notna(pmi_num) and float(pmi_num) > 0 else "N/D"
                macro_data_dict[p_key] = {"Voto": voto_v, "PIL": pil_v, "PMI": pmi_v}
        except Exception:
            pass

    if etf_file:
        try:
            xls = pd.ExcelFile(etf_file)
            sheet_target = "Classifica_Strutturale" if "Classifica_Strutturale" in xls.sheet_names else xls.sheet_names[0]
            df_etf = pd.read_excel(etf_file, sheet_name=sheet_target)

            if "Riepilogo_Allocazione" in xls.sheet_names:
                df_rep = pd.read_excel(etf_file, sheet_name="Riepilogo_Allocazione")
                if not df_rep.empty:
                    r0 = df_rep.iloc[0]
                    etf_meta["last_month"] = str(r0.get("Mese_Chiuso", "N/D"))
                    etf_meta["budget_totale"] = int(round(float(r0.get("Budget_Totale_EUR", 1000))))
                    if pd.notna(r0.get("Max_ETF", np.nan)):
                        etf_meta["max_etf"] = int(round(float(r0.get("Max_ETF"))))
                    if pd.notna(r0.get("SMA_Len", np.nan)):
                        etf_meta["sma_len"] = int(round(float(r0.get("SMA_Len"))))
                    if pd.notna(r0.get("Isteresi_pct", np.nan)):
                        etf_meta["isteresi_pct"] = int(round(float(r0.get("Isteresi_pct"))))
                    if pd.notna(r0.get("Keep_Rank", np.nan)):
                        etf_meta["keep_rank"] = int(round(float(r0.get("Keep_Rank"))))
                    cash_raw = r0.get("Cash_Difensivo_EUR", r0.get("XEON_Difensivo_EUR", 0))
                    etf_meta["cash_eur"] = int(round(float(cash_raw))) if pd.notna(cash_raw) else 0
            elif "Storico_Prezzi_EUR" in xls.sheet_names:
                df_st = pd.read_excel(etf_file, sheet_name="Storico_Prezzi_EUR", nrows=1)
                if not df_st.empty and "Mese" in df_st.columns:
                    etf_meta["last_month"] = str(df_st["Mese"].iloc[0])

            for _, row in df_etf.dropna(subset=['Paese']).iterrows():
                paese = str(row['Paese']).strip()
                ticker = str(row.get('Ticker', fallback_tickers.get(paese, 'CSSPX.MI'))).strip()

                trend_ok = bool(row.get('Trend_OK', False))
                stato_azione = str(row.get('Stato_Azione', 'CONFERMATO (Trend OK)' if trend_ok else 'FUORI / CASH'))
                in_isteresi = (not trend_ok) and ("ISTERESI" in stato_azione.upper())
                trend_label = "🟢 UP" if trend_ok else ("🟡 ISTERESI" if in_isteresi else "🔴 DOWN")
                score_q = float(row.get('Score_Quant', 0.0)) if pd.notna(row.get('Score_Quant')) else 0.0

                dist_raw = row.get('Dist_SMA12_pct', row.get('Dist_SMA10_pct', 0.0))
                dist_sma12 = float(dist_raw) if pd.notna(dist_raw) else 0.0
                mom6_val = float(row.get('Mom_6M_pct', 0.0)) if pd.notna(row.get('Mom_6M_pct')) else 0.0
                mom12_val = float(row.get('Mom_12M_pct', 0.0)) if pd.notna(row.get('Mom_12M_pct')) else 0.0
                alloc_eur = int(round(float(row.get('Allocazione_EUR', 0)))) if pd.notna(row.get('Allocazione_EUR')) else 0

                p_key = clean_country_name(paese)
                voto_excel = row.get('Voto_Macro', np.nan)
                macro_info = macro_data_dict.get(p_key, {"Voto": voto_excel, "PIL": "N/D", "PMI": "N/D"})
                voto_macro_val = float(voto_excel) if pd.notna(voto_excel) else (float(macro_info["Voto"]) if pd.notna(macro_info["Voto"]) else np.nan)

                df_h = load_etf_history(ticker)
                rsi_val, mom1m_val, mom3m_val = 50.0, 0.0, 0.0
                if df_h is not None and len(df_h) >= 14:
                    close_s = df_h['Close']
                    rsi_val = round(float(compute_rsi_wilder(close_s, 14).iloc[-1]), 1)
                    if len(df_h) >= 21:
                        mom1m_val = round(((close_s.iloc[-1] - close_s.iloc[-21]) / close_s.iloc[-21]) * 100, 2)
                    if len(df_h) >= 63:
                        mom3m_val = round(((close_s.iloc[-1] - close_s.iloc[-63]) / close_s.iloc[-63]) * 100, 2)

                records.append({
                    "Paese": paese,
                    "Ticker_YF": ticker,
                    "Trend_OK": trend_ok,
                    "In_Ptf_O_UP": trend_ok or (alloc_eur > 0),
                    "Trend": trend_label,
                    "Stato_Azione": stato_azione,
                    "Allocazione": alloc_eur,
                    "Score_Quant": round(score_q, 1),
                    "Score_Label": f"{score_q:+.1f}%",
                    "Voto_Macro": round(voto_macro_val, 2) if pd.notna(voto_macro_val) else "N/D",
                    "Dist_SMA12": f"{dist_sma12:+.1f}%",
                    "Mom_6M": f"{mom6_val:+.1f}%",
                    "Mom_12M": f"{mom12_val:+.1f}%",
                    "PIL": macro_info["PIL"],
                    "PMI": macro_info["PMI"],
                    "RSI": rsi_val,
                    "Mom_1M_num": mom1m_val,
                    "Mom_1M": f"{mom1m_val:+.2f}%",
                    "Mom_3M": f"{mom3m_val:+.2f}%"
                })
        except Exception as e:
            st.error(f"Errore lettura Archivio_ETF_Definitivo.xlsx: {e}")

    if not records:
        return pd.DataFrame(), etf_meta

    df = pd.DataFrame(records).sort_values(by=["In_Ptf_O_UP", "Score_Quant"], ascending=[False, False]).reset_index(drop=True)
    df.index = df.index + 1

    n_att = int((df["Allocazione"] > 0).sum())
    if n_att >= etf_meta["max_etf"]:
        etf_meta["cash_eur"] = 0
    elif etf_meta["cash_eur"] == 0 and df["Allocazione"].sum() < etf_meta["budget_totale"]:
        etf_meta["cash_eur"] = max(0, etf_meta["budget_totale"] - int(df["Allocazione"].sum()))

    return df, etf_meta

@st.cache_data(ttl=1800)
def load_etf_semaforo_archive():
    fpath = find_excel_file("Semaforo_ETF_Paesi.xlsx")
    if not fpath:
        return None
    try:
        xls = pd.ExcelFile(fpath)
        df_paesi = pd.read_excel(fpath, sheet_name="Semaforo_Paesi")
        df_macro = pd.read_excel(fpath, sheet_name="Contesto_Macro") if "Contesto_Macro" in xls.sheet_names else pd.DataFrame()
        meta = {}
        if not df_macro.empty and {"Parametro", "Valore"}.issubset(df_macro.columns):
            meta = dict(zip(df_macro["Parametro"].astype(str), df_macro["Valore"].astype(str)))
        return {"paesi": df_paesi, "macro": meta}
    except Exception:
        return None

@st.cache_data(ttl=3600)
def get_global_fear_and_greed():
    try:
        r = requests.get("https://api.alternative.me/fng/", timeout=5)
        return int(r.json()['data'][0]['value'])
    except Exception:
        return 50

def load_crypto_archive(crypto_code):
    fname = "Archivio_BTC_Definitivo.xlsx" if crypto_code == "BTC" else "Archivio_ETH_Definitivo.xlsx"
    sheet = "BTC_Segnali_Puliti" if crypto_code == "BTC" else "ETH_Segnali_Puliti"
    fpath = find_excel_file(fname)
    if not fpath:
        return None

    try:
        df_c = pd.read_excel(fpath, sheet_name=sheet)
        if df_c.empty:
            return None
        df_c['Data'] = pd.to_datetime(df_c['Data'])
        df_c = df_c.sort_values('Data', ascending=False).reset_index(drop=True)

        curr = df_c.iloc[0]
        prev = df_c.iloc[1] if len(df_c) > 1 else curr

        w_curr = float(curr.get('W_Def', 0.0))
        w_prev = float(prev.get('W_Def', 0.0))
        delta_w = w_curr - w_prev

        if abs(delta_w) < 0.05:
            azione = "MANTIENI POSIZIONE ATTUALE"
        elif delta_w > 0:
            azione = f"AUMENTA ESPOSIZIONE (+{delta_w:.1f}%)"
        else:
            azione = f"RIDUCI ESPOSIZIONE ({delta_w:.1f}%)"

        regime = str(curr.get('Regime', 'RISK-OFF (CASH)'))
        is_up = w_curr > 0
        trend_label = "🟢 UP (BULL)" if "BULL" in regime.upper() else ("🟡 TRANSIZIONE" if is_up else "🔴 DOWN (RISK-OFF)")

        return {
            "data": curr['Data'].strftime('%Y-%m-%d'),
            "close": float(curr.get('Chiusura', 0.0)),
            "regime": regime,
            "trend_label": trend_label,
            "is_up": is_up,
            "alloc_pct": w_curr,
            "alloc_prev_pct": w_prev,
            "azione": azione,
            "sma10": float(curr.get('SMA_10', np.nan)),
            "sma20": float(curr.get('SMA_20', np.nan)),
            "sma30": float(curr.get('SMA_30', np.nan)),
            "vol_12w": float(curr.get('Ann_Vol_12W', np.nan)),
            "stress_macro": bool(curr.get('Stress_Macro', False)),
            "eth_btc": float(curr.get('ETH_BTC', np.nan)) if 'ETH_BTC' in curr else np.nan
        }
    except Exception:
        return None

@st.cache_data(ttl=1800)
def load_crypto_semaforo_archive():
    fpath = find_excel_file("Semaforo_Crypto_Ultimo.xlsx")
    if not fpath:
        return {}
    try:
        df_s = pd.read_excel(fpath, sheet_name="Semaforo_Ultimo")
        out = {}
        for _, row in df_s.iterrows():
            asset_raw = str(row.get("Asset", "")).upper()
            code = "BTC" if "BTC" in asset_raw else ("ETH" if "ETH" in asset_raw else asset_raw)
            out[code] = {
                "data": str(row.get("Data_Settimana", "N/D")),
                "semaforo": str(row.get("Semaforo", "N/D")).strip().upper(),
                "stato": str(row.get("Stato_Rischio", "N/D")),
                "voto": int(round(float(row.get("Voto_Finale", 0)))) if pd.notna(row.get("Voto_Finale")) else 0,
                "pt_v4": float(row.get("Pt_v4_1", 0.0)) if pd.notna(row.get("Pt_v4_1")) else 0.0,
                "pt_macro": float(row.get("Pt_Macro_Cred", 0.0)) if pd.notna(row.get("Pt_Macro_Cred")) else 0.0,
                "pt_tech": float(row.get("Pt_Tecnica", 0.0)) if pd.notna(row.get("Pt_Tecnica")) else 0.0,
                "pt_dxy": float(row.get("Pt_Dollaro", 0.0)) if pd.notna(row.get("Pt_Dollaro")) else 0.0,
                "quadrante": str(row.get("Quadrante_M", "N/D")),
                "hyg_iei_13w": float(row.get("HYG_IEI_13w", np.nan)) if pd.notna(row.get("HYG_IEI_13w")) else np.nan,
                "eur_usd": float(row.get("EUR_USD", np.nan)) if pd.notna(row.get("EUR_USD")) else np.nan,
            }
        return out
    except Exception:
        return {}

@st.cache_data(ttl=1800)
def load_bond_ml_archive():
    fpath = find_excel_file("Indicatore_Bond_ML_Live.xlsx")
    if not fpath:
        return None
    try:
        xls = pd.ExcelFile(fpath)
        verdetto = {}
        if "Verdetto_Finale" in xls.sheet_names:
            df_v = pd.read_excel(fpath, sheet_name="Verdetto_Finale")
            if {"Campo", "Valore"}.issubset(df_v.columns):
                verdetto = dict(zip(df_v["Campo"].astype(str), df_v["Valore"].astype(str)))

        df_sem = pd.read_excel(fpath, sheet_name="Semaforo_Bond_EUR") if "Semaforo_Bond_EUR" in xls.sheet_names else pd.DataFrame()
        df_hist = pd.read_excel(fpath, sheet_name="Cronologia_12M") if "Cronologia_12M" in xls.sheet_names else pd.DataFrame()
        macro_list = []
        if "Contesto_Macro_FRED" in xls.sheet_names:
            df_mac = pd.read_excel(fpath, sheet_name="Contesto_Macro_FRED")
            if "Indicatore" in df_mac.columns:
                macro_list = [str(x).strip() for x in df_mac["Indicatore"].dropna().tolist() if str(x).strip()]

        return {
            "verdetto": verdetto,
            "semaforo": df_sem,
            "cronologia": df_hist,
            "macro": macro_list
        }
    except Exception:
        return None

@st.cache_data(ttl=3600)
def get_crypto_confluence_auto(crypto_code, fng_val):
    symbol = "BTC-USD" if crypto_code == "BTC" else "ETH-USD"
    if yf is None:
        return None
    try:
        df = yf.Ticker(symbol).history(period="1y", interval="1wk")
        if df.empty:
            return None
        close = df['Close']
        current_price = float(close.iloc[-1])
        prev_week_close = float(close.iloc[-2]) if len(close) >= 2 else current_price
        diff_vs_prev_pct = ((current_price - prev_week_close) / prev_week_close) * 100.0 if prev_week_close > 0 else 0.0

        sma_20 = float(close.rolling(window=20).mean().iloc[-1])
        sma_30 = float(close.rolling(window=30).mean().iloc[-1])
        rsi_14 = float(compute_rsi_wilder(close, 14).iloc[-1])

        exp1 = close.ewm(span=12, adjust=False).mean()
        exp2 = close.ewm(span=26, adjust=False).mean()
        macd = exp1 - exp2
        macd_hist = float((macd - macd.ewm(span=9, adjust=False).mean()).iloc[-1])

        p1_score = int(current_price > sma_20 and current_price > sma_30) + int(macd_hist > 0) + int(50 <= rsi_14 <= 70)
        p2_score = min(3, int(30 <= fng_val <= 65) + int(fng_val < 78) + 1)
        try:
            dxy_df = yf.Ticker("DX-Y.NYB").history(period="3mo", interval="1wk")['Close']
            dxy_weak = 1 if dxy_df.iloc[-1] < dxy_df.iloc[-4] else 0
        except Exception:
            dxy_weak = 1
        p3_score = min(3, dxy_weak + 2)

        df_ind = pd.DataFrame({
            "Indicatore": ["Chiusura Sett. Prec.", "Var. vs Chiusura Prec.", "RSI (14 Wilder)", "MACD Hist", "SMA 20w (Live)", "SMA 30w (Live)"],
            "Valore Ufficiale": [
                f"${prev_week_close:,.2f}", f"{diff_vs_prev_pct:+.2f}%",
                f"{rsi_14:.2f}", f"{macd_hist:+.2f}", f"${sma_20:,.2f}", f"${sma_30:,.2f}"
            ]
        })
        df_ind.index = df_ind.index + 1

        return {
            "price": current_price, "p1": p1_score, "p2": p2_score, "p3": p3_score,
            "total": p1_score + p2_score + p3_score, "df_ind": df_ind
        }
    except Exception:
        return None

# ------------------------------------------------------------------------------
# CARICAMENTO DATI GLOBALI & SIDEBAR
# ------------------------------------------------------------------------------
df_all, etf_meta = load_all_data()
etf_last_month = etf_meta["last_month"]
btc_arch_global = load_crypto_archive("BTC")
eth_arch_global = load_crypto_archive("ETH")
etf_sem_global = load_etf_semaforo_archive()
crypto_sem_global = load_crypto_semaforo_archive()
bond_ml_global = load_bond_ml_archive()

st.sidebar.title("📌 Navigazione")
modulo = st.sidebar.radio(
    "Seleziona Modulo:",
    [
        "🏆 Rotazione ETF & Grafici Dettagliati",
        "🛡️ Obbligazioni M/L (Bond EUR)",
        "🔄 Correlazione ETF",
        "💼 Portafoglio / Paper Trading",
        "₿ Crypto (BTC & ETH)"
    ]
)

if st.sidebar.button("🔄 Aggiorna Dati da Excel"):
    st.cache_data.clear()
    st.rerun()

st.sidebar.markdown("---")
st.sidebar.caption("📅 **Stato Archivi Caricati**")
st.sidebar.caption(f"• ETF Dual Mom v6: **{etf_last_month}**" if not df_all.empty else "• ETF Paesi: ⚠️ Mancante")
if etf_sem_global and not etf_sem_global["paesi"].empty:
    m_etf_sem = etf_sem_global["macro"].get("Mese Chiusura ETF", "OK")
    st.sidebar.caption(f"• Semaforo ETF: **{m_etf_sem}**")
else:
    st.sidebar.caption("• Semaforo ETF: ⚠️ Mancante")
if bond_ml_global and bond_ml_global["verdetto"]:
    m_bond = bond_ml_global["verdetto"].get("Mese_Riferimento", "OK")
    st.sidebar.caption(f"• Bond M/L (UCITS): **{m_bond}**")
else:
    st.sidebar.caption("• Bond M/L (UCITS): ⚠️ Mancante")
st.sidebar.caption(f"• Bitcoin v4.1: **{btc_arch_global['data']}**" if btc_arch_global else "• Bitcoin: ⚠️ Mancante")
st.sidebar.caption(f"• Ethereum v4.1: **{eth_arch_global['data']}**" if eth_arch_global else "• Ethereum: ⚠️ Mancante")
if crypto_sem_global:
    d_c_sem = next(iter(crypto_sem_global.values())).get("data", "OK")
    st.sidebar.caption(f"• Semaforo Crypto: **{d_c_sem}**")
else:
    st.sidebar.caption("• Semaforo Crypto: ⚠️ Mancante")

# =============================================================================
# PAGINA 1: ROTAZIONE ETF & GRAFICI DETTAGLIATI (DUAL MOMENTUM LENTO v6.0 — V1)
# =============================================================================
if modulo == "🏆 Rotazione ETF & Grafici Dettagliati":
    st.title("🏆 Rotazione ETF — Dual Momentum Lento v6.0 (V1)")
    st.markdown("---")

    if df_all.empty:
        st.warning("⚠️ File `Archivio_ETF_Definitivo.xlsx` non trovato. Caricalo su GitHub o lancia `ETF_Predictor.R` v6.0.")
        st.stop()

    alloc_eq_tot = int(df_all["Allocazione"].sum())
    alloc_cash_tot = int(etf_meta["cash_eur"])
    n_attivi = int((df_all["Allocazione"] > 0).sum())
    max_etf = int(etf_meta["max_etf"])
    sma_len = int(etf_meta["sma_len"])
    isteresi_pct = int(etf_meta["isteresi_pct"])
    keep_rank = int(etf_meta["keep_rank"])
    slot_eur = int(round(etf_meta["budget_totale"] / max(1, max_etf)))

    k1, k2, k3 = st.columns(3)
    k1.metric("🌍 Azionario Paesi Attivo", f"{alloc_eq_tot} €", f"{n_attivi} ETF su {max_etf} slot ({slot_eur} €/slot)", delta_color="off")
    k2.metric("💶 Cash Difensivo su Conto", f"{alloc_cash_tot} €", "0 € commissioni (slot liberi)", delta_color="off")
    k3.metric("📅 Ultimo Mese Chiuso", etf_last_month, f"SMA{sma_len} (-{isteresi_pct}%) | Top 3 / Keep {keep_rank}", delta_color="off")

    # --- SEMAFORO QUANTAMENTALE PER PAESE (vs v6.0) ---
    st.markdown("---")
    st.subheader("🚦 Semaforo Quantamentale per Paese (0–100 vs v6.0)")
    if etf_sem_global and not etf_sem_global["paesi"].empty:
        df_sp = etf_sem_global["paesi"].copy()
        meta_sp = etf_sem_global["macro"]

        sem_upper = df_sp["Semaforo"].astype(str).str.strip().str.upper()
        n_v = int((sem_upper == "VERDE").sum())
        n_a = int((sem_upper == "ARANCIONE").sum())
        n_r = int((sem_upper == "ROSSO").sum())

        s1, s2, s3, s4 = st.columns(4)
        s1.metric("🟢 VERDE / 🟠 ARANCIONE / 🔴 ROSSO", f"{n_v} / {n_a} / {n_r}", f"Mese: {meta_sp.get('Mese Chiusura ETF', etf_last_month)}", delta_color="off")
        s2.metric("Quadrante Macro", meta_sp.get("Quadrante Macro", "N/D"), f"Macro: {meta_sp.get('Mese Chiusura Macro', 'N/D')}", delta_color="off")
        s3.metric("HYG/IEI 3M / DXY 3M", f"{meta_sp.get('HYG/IEI 3M (%)', 'N/D')}%", f"DXY: {meta_sp.get('DXY 3M (%)', 'N/D')}%", delta_color="off")
        s4.metric("Breadth > SMA12", f"{meta_sp.get('Breadth ETF > SMA12 (%)', 'N/D')}%", f"Slot v6.0: {meta_sp.get('Slot v6.0 Attivi', f'{n_attivi}/{max_etf}')}", delta_color="off")

        df_sp_plot = df_sp.copy()
        df_sp_plot["Voto_100"] = pd.to_numeric(df_sp_plot["Voto_100"], errors="coerce").fillna(0)
        df_sp_plot = df_sp_plot.sort_values("Voto_100", ascending=True)

        color_map = {"VERDE": "#16A34A", "ARANCIONE": "#D97706", "ROSSO": "#DC2626"}
        bar_colors = [color_map.get(str(x).strip().upper(), "#64748B") for x in df_sp_plot["Semaforo"]]
        bar_labels = [
            f"{'* ' if str(p).strip() == 'TOP 3 (ATTIVO)' else ''}{c}"
            for c, p in zip(df_sp_plot["Paese_ETF"], df_sp_plot["Predittore_v6"])
        ]

        fig_sem = go.Figure(go.Bar(
            x=df_sp_plot["Voto_100"].tolist(),
            y=bar_labels,
            orientation="h",
            marker_color=bar_colors,
            text=df_sp_plot["Voto_100"].astype(int).astype(str).tolist(),
            textposition="outside",
            hovertemplate="<b>%{y}</b><br>Voto: %{x}/100<extra></extra>"
        ))
        fig_sem.add_vline(x=45, line_dash="dash", line_color="#EF4444")
        fig_sem.add_vline(x=75, line_dash="dash", line_color="#22C55E")
        fig_sem.update_layout(
            title=dict(text=f"<b>Classifica Semaforo ETF per Paese ({meta_sp.get('Mese Chiusura ETF', etf_last_month)}) — * = TOP 3 v6.0</b>", font=dict(size=16)),
            xaxis_title="Voto Quantamentale (0–100)",
            yaxis_title="",
            template="plotly_dark",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            height=max(460, len(df_sp_plot) * 28),
            margin=dict(l=110, r=40, t=50, b=35),
            xaxis=dict(range=[0, 110], showgrid=True, gridcolor=DARK_GRID),
            yaxis=dict(type="category", categoryorder="array", categoryarray=bar_labels, showgrid=False),
            showlegend=False
        )
        st.plotly_chart(fig_sem, use_container_width=True)
    else:
        st.info("ℹ️ File `Semaforo_ETF_Paesi.xlsx` non trovato. Esegui `ETF_Semaforo_Mensile.R` e fai push su GitHub.")

    st.markdown("---")
    st.subheader("📊 Tabella Dual Momentum (6M–12M) & Voto Macro Informativo")
    solo_up = st.checkbox(f"Mostra solo ETF attivi o in Trend UP (🟢 P > SMA{sma_len})", value=False)
    df_tab_view = df_all[df_all["In_Ptf_O_UP"] == True] if solo_up else df_all

    st.dataframe(
        df_tab_view[["Paese", "Trend", "Stato_Azione", "Allocazione", "Score_Label", "Voto_Macro", "Dist_SMA12", "Mom_6M", "Mom_12M", "PIL", "PMI", "RSI", "Mom_1M"]].rename(
            columns={"Score_Label": "Mom_6_12M"}
        ),
        use_container_width=True
    )

    # --- CAMPANELLO FX: RAGGI X BORSA LOCALE vs EFFETTO CAMBIO (12M) ---
    st.markdown("---")
    st.subheader("💱 Campanello FX — Raggi X Cambio vs Borsa Locale (12M)")
    st.caption("Uso puramente diagnostico (non modifica gli ordini di ETF v6.0): separa il rendimento 12M in EUR in Borsa Locale pura + Effetto Cambio contro Euro.")

    etf_fx_items = tuple(
        (str(r["Paese"]), str(r["Ticker_YF"]), int(r["Allocazione"]), float(r["Score_Quant"]))
        for _, r in df_all.iterrows()
    )
    df_fx_diag, fx_last_m = compute_fx_diagnostics_live(etf_fx_items)

    if not df_fx_diag.empty:
        n_spinta = int((df_fx_diag["Camp_Code"] == "SPINTA").sum())
        n_freno = int((df_fx_diag["Camp_Code"] == "FRENO").sum())
        n_neutro_eur = int(df_fx_diag["Camp_Code"].isin(["NEUTRO", "BASE_EUR"]).sum())

        fx_k1, fx_k2, fx_k3 = st.columns(3)
        fx_k1.metric("🟢 Spinta FX (≥ +2% 12M)", f"{n_spinta} {'paese' if n_spinta == 1 else 'paesi'}", f"Valuta estera forte vs EUR ({fx_last_m})", delta_color="off")
        fx_k2.metric("⚪ Neutro / Base EUR", f"{n_neutro_eur} {'paese' if n_neutro_eur == 1 else 'paesi'}", "Impatto cambio tra -2% e +2%", delta_color="off")
        fx_k3.metric("🔴 Freno FX (≤ -2% 12M)", f"{n_freno} {'paese' if n_freno == 1 else 'paesi'}", "Valuta estera debole vs EUR", delta_color="off")

        att_fx = df_fx_diag[df_fx_diag["Attivo_v6"] == True]
        if not att_fx.empty:
            riep_att = "  |  ".join(
                f"**{r['Paese']} ({r['Valuta']})**: Borsa `{r['Loc_12M']:+.1f}%` + FX `{r['FX_12M']:+.1f}%` → {r['Campanello']}"
                for _, r in att_fx.iterrows()
            )
            st.info(f"🎯 **Raggi X sui tuoi ETF Attivi v6.0:** {riep_att}")

        col_fx1, col_fx2 = st.columns([1.05, 1.15])

        with col_fx1:
            df_ne = df_fx_diag.sort_values("FX_12M", ascending=True)
            if not df_ne.empty:
                fx_colors = [
                    "#16A34A" if v >= 2.0 else ("#DC2626" if v <= -2.0 else "#94A3B8")
                    for v in df_ne["FX_12M"]
                ]
                fx_labels = [
                    f"{'* ' if a else ''}{p} ({c})"
                    for p, c, a in zip(df_ne["Paese"], df_ne["Valuta"], df_ne["Attivo_v6"])
                ]
                x_min = min(-4.0, float(df_ne["FX_12M"].min()) - 3.0)
                x_max = max(4.0, float(df_ne["FX_12M"].max()) + 4.0)

                fig_fx_bar = go.Figure(go.Bar(
                    x=df_ne["FX_12M"].tolist(),
                    y=fx_labels,
                    orientation="h",
                    marker_color=fx_colors,
                    text=[f"{v:+.1f}%" for v in df_ne["FX_12M"]],
                    textposition="outside",
                    hovertemplate="<b>%{y}</b><br>Effetto Cambio 12M: %{x:+.1f}%<extra></extra>"
                ))
                fig_fx_bar.add_vline(x=0, line_color="#94A3B8", line_width=1.2)
                fig_fx_bar.add_vline(x=-2, line_dash="dot", line_color="#EF4444")
                fig_fx_bar.add_vline(x=2, line_dash="dot", line_color="#22C55E")
                fig_fx_bar.update_layout(
                    title=dict(text=f"<b>Campanello FX 12M — Non-EUR (* = Attivo v6.0)</b>", font=dict(size=15)),
                    xaxis_title="Effetto Cambio vs EUR (%)",
                    yaxis_title="",
                    template="plotly_dark",
                    paper_bgcolor="rgba(0,0,0,0)",
                    plot_bgcolor="rgba(0,0,0,0)",
                    height=max(410, len(df_ne) * 28),
                    margin=dict(l=125, r=45, t=45, b=35),
                    xaxis=dict(range=[x_min, x_max], showgrid=True, gridcolor=DARK_GRID),
                    yaxis=dict(type="category", categoryorder="array", categoryarray=fx_labels, showgrid=False),
                    showlegend=False
                )
                st.plotly_chart(fig_fx_bar, use_container_width=True)

        with col_fx2:
            top8_fx = df_fx_diag.head(8)
            x_lbl8 = [f"{'* ' if a else ''}{p}" for p, a in zip(top8_fx["Paese"], top8_fx["Attivo_v6"])]
            fig_rx = go.Figure()
            fig_rx.add_trace(go.Bar(
                x=x_lbl8, y=top8_fx["Loc_12M"], name="Borsa Locale Pura (12M)",
                marker_color="#3B82F6",
                hovertemplate="<b>%{x}</b><br>Borsa Locale 12M: %{y:+.1f}%<extra></extra>"
            ))
            fig_rx.add_trace(go.Bar(
                x=x_lbl8, y=top8_fx["FX_12M"], name="Effetto Cambio EUR (12M)",
                marker_color="#F59E0B",
                hovertemplate="<b>%{x}</b><br>Effetto Cambio 12M: %{y:+.1f}%<extra></extra>"
            ))
            fig_rx.add_hline(y=0, line_color="#94A3B8", line_width=1.1)
            fig_rx.update_layout(
                barmode="group",
                title=dict(text="<b>Raggi X Top 8 Momentum: Borsa Locale vs Cambio (12M)</b>", font=dict(size=15), y=0.97),
                yaxis_title="Rendimento 12M (%)",
                xaxis_title="",
                template="plotly_dark",
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
                height=max(410, len(df_ne) * 28 if not df_ne.empty else 410),
                margin=dict(l=40, r=20, t=75, b=50),
                xaxis=dict(showgrid=False),
                yaxis=dict(showgrid=True, gridcolor=DARK_GRID),
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0)
            )
            st.plotly_chart(fig_rx, use_container_width=True)

        solo_non_eur = st.checkbox("Mostra solo paesi esposti al cambio (non-EUR)", value=False)
        df_fx_show = df_fx_diag[df_fx_diag["Valuta"] != "EUR"] if solo_non_eur else df_fx_diag
        df_fx_tab = pd.DataFrame({
            "Paese": [f"{'* ' if a else ''}{p}" for p, a in zip(df_fx_show["Paese"], df_fx_show["Attivo_v6"])],
            "Valuta": df_fx_show["Valuta"],
            "Borsa Locale 12M": df_fx_show["Loc_12M"].map(lambda v: f"{v:+.1f}%"),
            "Effetto FX 12M": df_fx_show["FX_12M"].map(lambda v: f"{v:+.1f}%"),
            "Totale EUR 12M": df_fx_show["EUR_12M"].map(lambda v: f"{v:+.1f}%"),
            "FX 6M": df_fx_show["FX_6M"].map(lambda v: f"{v:+.1f}%"),
            "Valuta vs SMA12": df_fx_show["FX_vs_SMA12"].map(lambda v: f"{v:+.1f}%"),
            "Campanello FX": df_fx_show["Campanello"]
        })
        df_fx_tab.index = range(1, len(df_fx_tab) + 1)
        st.dataframe(df_fx_tab, use_container_width=True)
    else:
        st.info("ℹ️ Impossibile calcolare i Raggi X FX da Yahoo Finance in questo momento.")

    st.markdown("---")
    st.subheader("📌 Nuvolette di Sintesi")
    c1, c2, c3, c4 = st.columns(4)

    up_df = df_all[df_all["Trend_OK"] == True]
    best_up = up_df.iloc[0] if not up_df.empty else df_all.iloc[0]
    c1.metric("🟢 Migliore Trend UP", best_up["Paese"], f"Mom 6-12M: {best_up['Score_Label']}", delta_color="normal")

    down_df = df_all[df_all["Trend_OK"] == False].sort_values(by="Score_Quant", ascending=True)
    worst_down = down_df.iloc[0] if not down_df.empty else df_all.iloc[-1]
    c2.metric("🔴 Peggiore Trend DOWN", worst_down["Paese"], f"Mom 6-12M: {worst_down['Score_Label']}", delta_color="inverse")

    best_mom = df_all.sort_values(by="Mom_1M_num", ascending=False).iloc[0]
    c3.metric("🚀 Migliore del Mese (Prezzo)", best_mom["Paese"], best_mom["Mom_1M"], delta_color="normal")

    worst_mom = df_all.sort_values(by="Mom_1M_num", ascending=True).iloc[0]
    c4.metric("📉 Peggiore del Mese (Prezzo)", worst_mom["Paese"], worst_mom["Mom_1M"], delta_color="normal")

    st.markdown("---")
    st.subheader("📈 Grafico Storico Avanzato ETF Paese")

    col_sel1, col_sel2 = st.columns([2, 1.5])
    selected_country = col_sel1.selectbox("Seleziona ETF Paese:", df_all["Paese"].tolist())
    chart_type = col_sel2.radio("Tipo Grafico:", ["Linea", "Candele (Candlestick)"], horizontal=True)

    horizon_etf = st.radio(
        "Orizzonte Temporale:",
        ["1 Mese", "3 Mesi", "6 Mesi", "1 Anno", "3 Anni", "5 Anni", "Tutto (Max)"],
        index=3, horizontal=True
    )

    row_country = df_all[df_all["Paese"] == selected_country].iloc[0]
    df_chart = load_etf_history(row_country["Ticker_YF"])

    if df_chart is not None and not df_chart.empty:
        df_filt, p_start, p_end, ret_pct = filter_by_horizon(df_chart, horizon_etf)

        recent_closes = df_chart['Close'].tail(60)
        daily_rets = recent_closes.pct_change().dropna()
        vol_monthly = float(daily_rets.std() * np.sqrt(21)) if len(daily_rets) > 10 else 0.05

        stop_loss_price = p_end * (1.0 - max(0.03, vol_monthly * 1.2))
        take_profit_price = p_end * (1.0 + max(0.06, vol_monthly * 2.0))
        sl_dist_pct = ((p_end - stop_loss_price) / p_end) * 100.0 if p_end > 0 else 0.0
        tp_dist_pct = ((take_profit_price - p_end) / p_end) * 100.0 if p_end > 0 else 0.0

        m_col1, m_col2, m_col3 = st.columns(3)
        m_col1.metric(
            f"Performance ({horizon_etf})",
            f"{ret_pct:+.2f}%",
            f"Finale: €{p_end:,.2f}",
            delta_color="normal" if ret_pct >= 0 else "inverse"
        )
        m_col2.metric(
            "Dual Momentum & Macro",
            row_country["Trend"],
            f"Mom 6-12M: {row_country['Score_Label']} | Macro: {row_country['Voto_Macro']}",
            delta_color="normal" if row_country["Trend_OK"] else ("off" if "ISTERESI" in row_country["Trend"] else "inverse")
        )
        m_col3.metric(
            "Stato Azione / Allocazione",
            f"{row_country['Allocazione']} €",
            row_country["Stato_Azione"],
            delta_color="normal" if row_country["Allocazione"] > 0 else ("inverse" if "USCITA" in row_country["Stato_Azione"] else "off")
        )

        sl_col1, sl_col2 = st.columns(2)
        sl_col1.metric("🛑 Stop Loss del Mese (Consigliato)", f"€{stop_loss_price:,.2f}", f"-{sl_dist_pct:.2f}%", delta_color="normal")
        sl_col2.metric("🎯 Take Profit del Mese (Consigliato)", f"€{take_profit_price:,.2f}", f"+{tp_dist_pct:.2f}%", delta_color="normal")

        fig = go.Figure()
        if chart_type == "Candele (Candlestick)" and 'Open' in df_filt.columns:
            fig.add_trace(go.Candlestick(
                x=df_filt['Date'], open=df_filt['Open'], high=df_filt['High'], low=df_filt['Low'], close=df_filt['Close'],
                name=selected_country, increasing_line_color='#26a69a', decreasing_line_color='#ef5350'
            ))
        else:
            fig.add_trace(go.Scatter(
                x=df_filt['Date'], y=df_filt['Close'], mode='lines', name=selected_country,
                line=dict(color='#448AFF', width=2.5)
            ))

        fig.add_hline(y=stop_loss_price, line_dash="dash", line_color="#ef5350", line_width=2,
                      annotation_text=f"Stop Loss: €{stop_loss_price:,.2f}", annotation_position="bottom right")
        fig.add_hline(y=take_profit_price, line_dash="dash", line_color="#26a69a", line_width=2,
                      annotation_text=f"Take Profit: €{take_profit_price:,.2f}", annotation_position="top right")

        style_dark_chart(
            fig,
            title=f"<b>Grafico Prezzi {selected_country} ({row_country['Ticker_YF']}) con Livelli Operativi</b>",
            y_title="Prezzo (€)", x_title="Data", height=520, showlegend=False
        )
        st.plotly_chart(fig, use_container_width=True)
    else:
        st.warning("⚠️ Impossibile scaricare lo storico dati per l'ETF selezionato.")

# =============================================================================
# PAGINA 2: OBBLIGAZIONI MEDIO/LUNGO TERMINE (MODELLO LENTO + IHYG — UCITS EUR)
# =============================================================================
elif modulo == "🛡️ Obbligazioni M/L (Bond EUR)":
    st.title("🛡️ Obbligazioni Medio/Lungo Termine — Modello Lento + IHYG (UCITS EUR)")
    st.caption("Controllo mensile lento: Mom 6M–12M | SMA12 (isteresi -1,5%) | Ingresso +0,5% | Margine switch +2,0%")
    st.markdown("---")

    if not bond_ml_global or bond_ml_global["semaforo"].empty:
        st.warning("⚠️ File `Indicatore_Bond_ML_Live.xlsx` non trovato. Lancia `Indicatore_Bond_ML_Live.R` in `Obbligazioni_RStudio` e aggiorna la dashboard.")
        st.stop()

    verd = bond_ml_global["verdetto"]
    df_b_sem = bond_ml_global["semaforo"].copy()
    df_b_hist = bond_ml_global["cronologia"].copy()
    macro_b = bond_ml_global["macro"]

    mese_ref = verd.get("Mese_Riferimento", "N/D")
    ultimo_px = verd.get("Ultimo_Prezzo", "N/D")
    sol_core = verd.get("Soluzione_Core_2ETF", "N/D")
    sol_sempl = verd.get("Soluzione_Semplice_1ETF", "N/D")
    azione_b = verd.get("Azione_Mese", "N/D")
    mesi_stab = verd.get("Mesi_Posizione_Stabile", "N/D")
    var_lbl = verd.get("Semaforo_V_A_R", "N/D")

    b1, b2, b3, b4 = st.columns(4)
    b1.metric("🎯 Soluzione Core (2 ETF 50/50)", sol_core, f"Stabile da {mesi_stab} mesi", delta_color="off")
    b2.metric("⚡ Soluzione Semplice (1 ETF)", sol_sempl, "Singolo ETF dominante", delta_color="off")
    b3.metric("🚦 Salute Bond (V / A / R)", var_lbl, "Soglie: <45 Rosso | >=70 Verde", delta_color="off")
    b4.metric("📅 Mese Chiuso", mese_ref, f"Ultimo prezzo: {ultimo_px}", delta_color="off")

    if "CAMBIO" in azione_b.upper() and "NESSUN CAMBIO" not in azione_b.upper():
        st.warning(f"🔔 **Azione Mensile:** {azione_b}")
    else:
        st.info(f"✅ **Azione Mensile:** {azione_b}")

    st.markdown("---")
    st.subheader("🚦 Classifica Adeguatezza Medio/Lungo Termine (0–100)")

    df_b_sem["Voto_100_num"] = pd.to_numeric(df_b_sem["Voto_100"], errors="coerce").fillna(0)
    df_b_sem["Peso_Top2_num"] = pd.to_numeric(df_b_sem["Peso_Top2"], errors="coerce").fillna(0)
    df_b_plot = df_b_sem.sort_values("Voto_100_num", ascending=True)

    color_map_b = {"VERDE": "#16A34A", "ARANCIONE": "#D97706", "ROSSO": "#DC2626"}
    bar_colors_b = [color_map_b.get(str(x).strip().upper(), "#64748B") for x in df_b_plot["Semaforo"]]
    bar_labels_b = [
        f"{'* ' if w > 0 else ''}{str(tk).replace('.MI', '')} — {str(nm)}"
        for tk, nm, w in zip(df_b_plot["Ticker"], df_b_plot["Strumento"], df_b_plot["Peso_Top2_num"])
    ]

    fig_b_sem = go.Figure(go.Bar(
        x=df_b_plot["Voto_100_num"].tolist(),
        y=bar_labels_b,
        orientation="h",
        marker_color=bar_colors_b,
        text=df_b_plot["Voto_100_num"].astype(int).astype(str).tolist(),
        textposition="outside",
        hovertemplate="<b>%{y}</b><br>Indice Adeguatezza: %{x}/100<extra></extra>"
    ))
    fig_b_sem.add_vline(x=45, line_dash="dash", line_color="#EF4444")
    fig_b_sem.add_vline(x=70, line_dash="dash", line_color="#22C55E")
    fig_b_sem.update_layout(
        title=dict(text=f"<b>Semaforo Strumenti Bond UCITS EUR ({mese_ref}) — * = Selezionato Core</b>", font=dict(size=16)),
        xaxis_title="Indice Adeguatezza Medio/Lungo (0–100)",
        yaxis_title="",
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        height=340,
        margin=dict(l=210, r=45, t=50, b=35),
        xaxis=dict(range=[0, 110], showgrid=True, gridcolor=DARK_GRID),
        yaxis=dict(type="category", categoryorder="array", categoryarray=bar_labels_b, showgrid=False),
        showlegend=False
    )
    st.plotly_chart(fig_b_sem, use_container_width=True)

    df_b_view = df_b_sem.sort_values(["Voto_100_num", "Peso_Top2_num"], ascending=[False, False]).copy()
    df_b_view["Semaforo"] = df_b_view["Semaforo"].apply(semaforo_badge)

    def fmt_pct_col(s):
        return pd.to_numeric(s, errors="coerce").map(lambda v: f"{v:+.2f}%" if pd.notna(v) else "N/D")

    df_b_table = pd.DataFrame({
        "Ticker": df_b_view["Ticker"],
        "Strumento": df_b_view["Strumento"],
        "Voto": df_b_view["Voto_100_num"].astype(int),
        "Semaforo": df_b_view["Semaforo"],
        "Dist. SMA12": fmt_pct_col(df_b_view["Dist_SMA12"]),
        "Mom 6M": fmt_pct_col(df_b_view["Mom_6M_pct"]),
        "Mom 12M": fmt_pct_col(df_b_view["Mom_12M_pct"]),
        "Score 6–12M": fmt_pct_col(df_b_view["Score_6_12M"]),
        "Vol 12M": pd.to_numeric(df_b_view["Vol_12M_pct"], errors="coerce").map(lambda v: f"{v:.1f}%" if pd.notna(v) else "N/D"),
        "Peso Core (2 ETF)": df_b_view["Peso_Top2_num"].astype(int).map(lambda v: f"{v}%"),
        "Peso Sempl. (1 ETF)": pd.to_numeric(df_b_view["Peso_Top1"], errors="coerce").fillna(0).astype(int).map(lambda v: f"{v}%"),
        "Stato": df_b_view["Stato"]
    })
    df_b_table.index = range(1, len(df_b_table) + 1)
    st.dataframe(df_b_table, use_container_width=True)

    st.markdown("---")
    st.subheader("📈 Andamento Comparativo Paniere Bond UCITS EUR (Base 100)")
    horizon_bond = st.radio(
        "Orizzonte Grafico Bond:",
        ["6 Mesi", "1 Anno", "3 Anni", "5 Anni", "Tutto (Max)"],
        index=2, horizontal=True
    )

    bond_colors = {
        "IBGS.MI": "#94A3B8",
        "IBGM.MI": "#3B82F6",
        "IBGL.MI": "#EF4444",
        "IBCI.MI": "#10B981",
        "IHYG.MI": "#F59E0B"
    }
    attivi_bond_set = set(df_b_sem.loc[df_b_sem["Peso_Top2_num"] > 0, "Ticker"].astype(str).tolist())

    fig_b_tr = go.Figure()
    plotted_any = False
    for _, row_b in df_b_view.iterrows():
        tk_b = str(row_b["Ticker"]).strip()
        nm_b = str(row_b["Strumento"]).split("(")[0].strip()
        df_hb = load_etf_history(tk_b)
        if df_hb is not None and not df_hb.empty:
            df_hb_f, p0_b, _, ret_b = filter_by_horizon(df_hb, horizon_bond)
            if p0_b > 0:
                norm_s = (df_hb_f["Close"] / p0_b) * 100.0
                is_active_b = tk_b in attivi_bond_set
                fig_b_tr.add_trace(go.Scatter(
                    x=df_hb_f["Date"],
                    y=norm_s,
                    mode="lines",
                    name=f"{'* ' if is_active_b else ''}{tk_b.replace('.MI', '')} — {nm_b} ({ret_b:+.1f}%)",
                    line=dict(
                        color=bond_colors.get(tk_b, "#E2E8F0"),
                        width=3.2 if is_active_b else 1.8
                    )
                ))
                plotted_any = True

    if plotted_any:
        fig_b_tr.add_hline(y=100.0, line_dash="dot", line_color="#888888")
        style_dark_chart(
            fig_b_tr,
            title=f"<b>Confronto Total Return ETF Obbligazionari EUR (Base 100 — {horizon_bond}) | * = Attivo</b>",
            y_title="Base 100 (EUR)", x_title="Data", height=440, showlegend=True
        )
        st.plotly_chart(fig_b_tr, use_container_width=True)
    else:
        st.info("ℹ️ Impossibile scaricare i prezzi storici da Yahoo Finance per il grafico comparativo.")

    st.markdown("---")
    col_mac_b, col_hist_b = st.columns([1.1, 1.3])

    with col_mac_b:
        st.subheader("🌍 Contesto Macro-Tassi (FRED)")
        if macro_b:
            for ln in macro_b:
                clean_ln = ln.lstrip("•").strip()
                st.markdown(f"- {clean_ln}")
        else:
            st.caption("Nessun dato macro-tassi FRED trovato nell'archivio.")

    with col_hist_b:
        st.subheader("🗓️ Cronologia Segnali (Ultimi 12 Mesi)")
        if not df_b_hist.empty:
            df_h_show = df_b_hist.sort_values("Mese", ascending=False).reset_index(drop=True)
            df_h_show.index = df_h_show.index + 1
            st.dataframe(
                df_h_show.rename(columns={
                    "Segnale_Top2": "Core (2 ETF 50/50)",
                    "Segnale_Top1": "Semplice (1 ETF)"
                }),
                use_container_width=True
            )
        else:
            st.caption("Cronologia 12 mesi non disponibile.")

# =============================================================================
# PAGINA 3: CORRELAZIONE ETF
# =============================================================================
elif modulo == "🔄 Correlazione ETF":
    st.title("🔄 Correlazione & Diversificazione ETF")
    st.markdown("---")

    if df_all.empty:
        st.warning("⚠️ File `Archivio_ETF_Definitivo.xlsx` non trovato.")
        st.stop()

    st.subheader("⚖️ Confronto Diretto & Finestra Mobile (Rolling Correlation)")
    col1, col2, col_win = st.columns([2, 2, 1.5])
    paesi_disponibili = df_all["Paese"].tolist()
    country1 = col1.selectbox("Seleziona Primo Paese:", paesi_disponibili, index=0)
    country2 = col2.selectbox("Seleziona Secondo Paese:", paesi_disponibili, index=1 if len(paesi_disponibili) > 1 else 0)

    finestre_giorni = {"30 Giorni": 30, "3 Mesi (63g)": 63, "6 Mesi (126g)": 126, "1 Anno (252g)": 252, "Tutto lo Storico": None}
    scelta_finestra = col_win.selectbox("Finestra Analisi / Rolling:", list(finestre_giorni.keys()), index=1)
    win_days = finestre_giorni[scelta_finestra]
    soglia_over = st.slider("Soglia Alert Over-Concentrazione:", min_value=0.60, max_value=0.95, value=0.85, step=0.05)

    row1 = df_all[df_all["Paese"] == country1].iloc[0]
    row2 = df_all[df_all["Paese"] == country2].iloc[0]
    df_h1 = load_etf_history(row1["Ticker_YF"])
    df_h2 = load_etf_history(row2["Ticker_YF"])

    corr_val, corr_3m_check, df_merged, rolling_series = 0.0, None, None, None
    if df_h1 is not None and df_h2 is not None and not df_h1.empty and not df_h2.empty:
        df_merged = pd.merge(
            df_h1[['Date', 'Close']], df_h2[['Date', 'Close']], on='Date',
            suffixes=(f'_{country1}', f'_{country2}')
        ).sort_values('Date').dropna()

        if len(df_merged) > 15:
            rets_df = pd.DataFrame({
                'Date': df_merged['Date'],
                'r1': df_merged[f'Close_{country1}'].pct_change(),
                'r2': df_merged[f'Close_{country2}'].pct_change()
            }).dropna()
            if len(rets_df) >= 63:
                corr_3m_check = float(rets_df['r1'].tail(63).corr(rets_df['r2'].tail(63)))
            sub_rets = rets_df.tail(win_days) if (win_days is not None and len(rets_df) >= win_days) else rets_df
            corr_val = float(sub_rets['r1'].corr(sub_rets['r2']))
            roll_win = win_days if win_days is not None else min(63, max(15, len(rets_df) // 4))
            if len(rets_df) > roll_win:
                rolling_series = pd.DataFrame({
                    'Date': rets_df['Date'],
                    'Rolling_Corr': rets_df['r1'].rolling(window=roll_win).corr(rets_df['r2'])
                }).dropna()

    val_check = corr_3m_check if corr_3m_check is not None else corr_val
    if country1 != country2 and val_check is not None and val_check > soglia_over:
        st.warning(f"⚠️ **Attenzione: stai duplicando il rischio.** Correlazione tra **{country1}** e **{country2}**: **{val_check:.2f}** (soglia {soglia_over:.2f}).")

    st.subheader("📊 Indice di Correlazione")
    corr_label = "Forte Correlazione Positiva 🔴" if corr_val > 0.7 else ("Moderata Correlazione Positiva 🟡" if corr_val > 0.3 else ("Decorrelati 🟢" if corr_val > -0.3 else "Correlazione Inversa 🔵"))
    st.metric(f"Correlazione ({country1} vs {country2}) — {scelta_finestra}", f"{corr_val:.2f}", corr_label, delta_color="off")

    if rolling_series is not None and not rolling_series.empty:
        fig_roll = go.Figure()
        fig_roll.add_trace(go.Scatter(x=rolling_series['Date'], y=rolling_series['Rolling_Corr'], mode='lines', line=dict(color='#CE93D8', width=2)))
        fig_roll.add_hline(y=soglia_over, line_dash="dash", line_color="#ef5350", annotation_text=f"Soglia {soglia_over:.2f}")
        fig_roll.add_hline(y=0, line_dash="dot", line_color="#888888")
        style_dark_chart(fig_roll, f"<b>Rolling Correlation nel Tempo: {country1} vs {country2}</b>",
                         y_title="Correlazione", height=340, showlegend=False, y_range=[-1.05, 1.05])
        st.plotly_chart(fig_roll, use_container_width=True)

    st.markdown("---")
    st.subheader("📋 Confronto Diretto Metriche")
    df_comp = pd.DataFrame([row1, row2])[["Paese", "Trend", "Stato_Azione", "Score_Label", "Voto_Macro", "Dist_SMA12", "Mom_6M", "Mom_12M", "PIL", "PMI", "RSI"]].rename(
        columns={"Score_Label": "Mom_6_12M"}
    )
    df_comp.index = range(1, len(df_comp) + 1)
    st.dataframe(df_comp, use_container_width=True)

    st.markdown("---")
    st.subheader("📈 Grafico Comparativo dei Prezzi (Base 100)")
    if df_merged is not None and not df_merged.empty:
        df_plot_base = df_merged.tail(win_days).copy() if (win_days is not None and len(df_merged) >= win_days) else df_merged.copy()
        p1_col, p2_col = f'Close_{country1}', f'Close_{country2}'
        df_plot_base['Norm1'] = (df_plot_base[p1_col] / df_plot_base[p1_col].iloc[0]) * 100
        df_plot_base['Norm2'] = (df_plot_base[p2_col] / df_plot_base[p2_col].iloc[0]) * 100
        fig_corr = go.Figure()
        fig_corr.add_trace(go.Scatter(x=df_plot_base['Date'], y=df_plot_base['Norm1'], mode='lines', name=f"{country1} ({row1['Ticker_YF']})", line=dict(color='#448AFF', width=2.2)))
        fig_corr.add_trace(go.Scatter(x=df_plot_base['Date'], y=df_plot_base['Norm2'], mode='lines', name=f"{country2} ({row2['Ticker_YF']})", line=dict(color='#FFA726', width=2.2)))
        style_dark_chart(fig_corr, f"<b>Andamento Comparativo (Base 100): {country1} vs {country2}</b>",
                         y_title="Base 100", x_title="Data", height=460, showlegend=True)
        st.plotly_chart(fig_corr, use_container_width=True)

    st.markdown("---")
    st.subheader("🗺️ Matrice di Correlazione Dinamica (Heatmap Paniere)")
    default_basket = [p for p in ["Taiwan", "Corea", "Canada", "Giappone", "Spagna", "America"] if p in paesi_disponibili][:6]
    selected_basket = st.multiselect("Paniere Asset (max 10):", options=paesi_disponibili, default=default_basket, max_selections=10)
    if len(selected_basket) >= 2:
        returns_dict = {}
        for p in selected_basket:
            h_df = load_etf_history(df_all[df_all["Paese"] == p].iloc[0]["Ticker_YF"])
            if h_df is not None and not h_df.empty:
                s_c = h_df.sort_values('Date').set_index('Date')['Close'].pct_change()
                returns_dict[p] = s_c.tail(win_days) if win_days is not None else s_c
        if len(returns_dict) >= 2:
            corr_matrix = pd.DataFrame(returns_dict).dropna(how='all').corr()
            fig_heat = go.Figure(data=go.Heatmap(
                z=corr_matrix.values, x=corr_matrix.columns, y=corr_matrix.index, zmin=-1, zmax=1,
                colorscale=[[0.0, "#c62828"], [0.5, "#263238"], [1.0, "#2e7d32"]],
                text=np.round(corr_matrix.values, 2), texttemplate="%{text}"
            ))
            fig_heat.update_layout(
                title=f"<b>Heatmap Correlazioni ({scelta_finestra})</b>",
                template="plotly_dark", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", height=520
            )
            st.plotly_chart(fig_heat, use_container_width=True)

# =============================================================================
# PAGINA 4: PORTAFOGLIO / PAPER TRADING AVANZATO (ETF + BOND EUR + CASH + CRYPTO)
# =============================================================================
elif modulo == "💼 Portafoglio / Paper Trading":
    st.title("💼 Portafoglio Simulato & Paper Trading")
    st.markdown("---")

    if df_all.empty:
        st.warning("⚠️ File `Archivio_ETF_Definitivo.xlsx` non trovato.")
        st.stop()

    c_top1, c_top2 = st.columns([1.5, 2.5])
    capitale_totale = c_top1.number_input("Capitale Simulato (€):", min_value=100, max_value=1000000, value=int(etf_meta["budget_totale"]), step=100)
    orizzonte_ptf = c_top2.radio("Finestra Storica di Calendario:", ["3 Mesi", "6 Mesi", "1 Anno", "3 Anni"], index=2, horizontal=True)
    offset_ptf_map = {
        "3 Mesi": pd.DateOffset(months=3),
        "6 Mesi": pd.DateOffset(months=6),
        "1 Anno": pd.DateOffset(years=1),
        "3 Anni": pd.DateOffset(years=3)
    }
    offset_ptf = offset_ptf_map[orizzonte_ptf]

    bond_info_lookup = {}
    if bond_ml_global and not bond_ml_global["semaforo"].empty:
        for _, r_b in bond_ml_global["semaforo"].iterrows():
            tk_b = str(r_b.get("Ticker", "")).strip()
            bond_info_lookup[tk_b] = {
                "semaforo": str(r_b.get("Semaforo", "N/D")).strip().upper(),
                "voto": int(round(float(r_b.get("Voto_100", 0)))) if pd.notna(r_b.get("Voto_100")) else 0,
                "peso_top2": int(round(float(r_b.get("Peso_Top2", 0)))) if pd.notna(r_b.get("Peso_Top2")) else 0,
                "stato": str(r_b.get("Stato", "N/D"))
            }

    st.markdown("---")
    col_hdr, col_btn1, col_btn2 = st.columns([1.8, 1.1, 1.2])
    col_hdr.subheader("🧩 1. Selezione Asset & Allocazione Pesi (%)")

    paesi_list = df_all["Paese"].tolist()
    opzioni_asset = (
        [f"ETF: {p}" for p in paesi_list]
        + list(BOND_PTF_MAP.keys())
        + [CASH_LABEL, "Crypto: BTC", "Crypto: ETH"]
    )

    if "ptf_asset_scelti" not in st.session_state:
        attivi_init = df_all[df_all["Allocazione"] > 0]["Paese"].tolist()
        if len(attivi_init) >= 2:
            st.session_state["ptf_asset_scelti"] = [f"ETF: {p}" for p in attivi_init[:3]]
        else:
            st.session_state["ptf_asset_scelti"] = [f"ETF: {p}" for p in ["Taiwan", "Corea", "Spagna"] if p in paesi_list] + ["Bond: IBGS (Euro 1-3Y)"]

    if col_btn1.button("⚡ Modello ETF v6.0", use_container_width=True):
        attivi_paesi = df_all[df_all["Allocazione"] > 0]["Paese"].tolist()
        max_slots = max(1, int(etf_meta["max_etf"]))
        n_att = len(attivi_paesi)
        scelti_mod = [f"ETF: {p}" for p in attivi_paesi]
        pesi_mod = {}

        if n_att >= max_slots and n_att > 0:
            base_w = 100 // n_att
            rem = 100 - base_w * n_att
            for idx_p, p_nm in enumerate(attivi_paesi):
                pesi_mod[f"ETF: {p_nm}"] = base_w + (1 if idx_p < rem else 0)
        elif n_att > 0:
            w_slot = int(round(100.0 / max_slots))
            for p_nm in attivi_paesi:
                pesi_mod[f"ETF: {p_nm}"] = w_slot
            rem_cash = 100 - sum(pesi_mod.values())
            if rem_cash > 0:
                scelti_mod.append(CASH_LABEL)
                pesi_mod[CASH_LABEL] = rem_cash

        if len(scelti_mod) >= 2:
            st.session_state["ptf_asset_scelti"] = scelti_mod
            for k_m, v_m in pesi_mod.items():
                st.session_state[f"peso_{k_m}"] = v_m
            st.rerun()
        else:
            st.info("Meno di 2 asset attivi nel modello questo mese (portafoglio quasi interamente in Cash).")

    if col_btn2.button("🛡️ 60/40 Modello (ETF + Bond)", use_container_width=True):
        attivi_paesi = df_all[df_all["Allocazione"] > 0]["Paese"].tolist()
        max_slots = max(1, int(etf_meta["max_etf"]))
        n_att = len(attivi_paesi)
        pesi_mod = {}

        if n_att >= max_slots and n_att > 0:
            base_eq = 60 // n_att
            rem_eq = 60 - base_eq * n_att
            for idx_p, p_nm in enumerate(attivi_paesi):
                pesi_mod[f"ETF: {p_nm}"] = base_eq + (1 if idx_p < rem_eq else 0)
        elif n_att > 0:
            w_slot_eq = int(round(60.0 / max_slots))
            for p_nm in attivi_paesi:
                pesi_mod[f"ETF: {p_nm}"] = w_slot_eq
            rem_cash_eq = 60 - sum(pesi_mod.values())
            if rem_cash_eq > 0:
                pesi_mod[CASH_LABEL] = rem_cash_eq
        else:
            pesi_mod[CASH_LABEL] = 60

        attivi_bond = [
            (TICKER_TO_BOND_LABEL[tk], info["peso_top2"])
            for tk, info in bond_info_lookup.items()
            if info["peso_top2"] > 0 and tk in TICKER_TO_BOND_LABEL
        ]
        if not attivi_bond:
            attivi_bond = [("Bond: IBGS (Euro 1-3Y)", 100)]

        tot_b_w = sum(w for _, w in attivi_bond)
        b_assigned = 0
        for idx_b, (b_lbl, b_w) in enumerate(attivi_bond):
            if idx_b == len(attivi_bond) - 1:
                pesi_mod[b_lbl] = max(1, 40 - b_assigned)
            else:
                val_b = int(round(40.0 * (b_w / tot_b_w)))
                pesi_mod[b_lbl] = val_b
                b_assigned += val_b

        diff_tot = 100 - sum(pesi_mod.values())
        if diff_tot != 0:
            k_top = max(pesi_mod.keys(), key=lambda k: pesi_mod[k])
            pesi_mod[k_top] = max(1, pesi_mod[k_top] + diff_tot)

        st.session_state["ptf_asset_scelti"] = list(pesi_mod.keys())
        for k_m, v_m in pesi_mod.items():
            st.session_state[f"peso_{k_m}"] = v_m
        st.rerun()

    asset_scelti = st.multiselect("Scegli gli asset da inserire in portafoglio:", options=opzioni_asset, key="ptf_asset_scelti")

    if len(asset_scelti) < 2:
        st.info("Seleziona almeno 2 asset per calcolare correlazione e metriche di portafoglio.")
    else:
        peso_iniziale = int(100 // len(asset_scelti))
        resto = 100 - (peso_iniziale * len(asset_scelti))
        for idx, asset_label in enumerate(asset_scelti):
            k_state = f"peso_{asset_label}"
            if k_state not in st.session_state:
                st.session_state[k_state] = peso_iniziale + (resto if idx == 0 else 0)

        pesi_dict = {}
        cols_w = st.columns(min(5, len(asset_scelti)))
        for idx, asset_label in enumerate(asset_scelti):
            pesi_dict[asset_label] = cols_w[idx % len(cols_w)].number_input(f"{asset_label} (%)", min_value=0, max_value=100, step=1, key=f"peso_{asset_label}")

        somma_pesi = sum(pesi_dict.values())
        if somma_pesi != 100:
            st.error(f"⚠️ La somma attuale dei pesi è **{somma_pesi}%** (deve essere **100%**).")
            if st.button("⚖️ Normalizza al 100%"):
                if somma_pesi > 0:
                    arr = {k: int(round((v / somma_pesi) * 100.0)) for k, v in pesi_dict.items()}
                    diff_100 = 100 - sum(arr.values())
                    if diff_100 != 0:
                        k_max = max(arr.keys(), key=lambda k: arr[k])
                        arr[k_max] = max(0, arr[k_max] + diff_100)
                    for k, val_n in arr.items():
                        st.session_state[f"peso_{k}"] = val_n
                st.rerun()
        else:
            prices_map, dettagli_righe = {}, []
            quota_etf_eq, quota_bond, quota_crypto, quota_cash = 0.0, 0.0, 0.0, 0.0
            quota_trend_up = 0.0
            asset_contro_trend = []
            etf_assets_active = []
            has_cash_active = False

            for asset_label, w_pct in pesi_dict.items():
                w = w_pct / 100.0
                if w == 0:
                    continue

                if asset_label == CASH_LABEL:
                    has_cash_active = True
                    quota_cash += w_pct
                    ticker_curr = "EUR-CASH"
                    trend_curr = "🛡️ DIFENSIVO"
                    is_up_curr = True
                    alloc_mod = f"{etf_meta['cash_eur']} € (Cash su Conto, 0 € fee)"

                elif asset_label in BOND_PTF_MAP:
                    quota_bond += w_pct
                    ticker_curr = BOND_PTF_MAP[asset_label]
                    b_info = bond_info_lookup.get(ticker_curr)
                    if b_info:
                        trend_curr = f"{semaforo_badge(b_info['semaforo'])} ({b_info['voto']}/100)"
                        is_up_curr = (b_info["peso_top2"] > 0) or (b_info["semaforo"] == "VERDE")
                        alloc_mod = f"{b_info['peso_top2']}% Core ({b_info['stato']})"
                    else:
                        trend_curr = "🛡️ BOND EUR"
                        is_up_curr = True
                        alloc_mod = "Archivio Bond M/L mancante"

                    hist_df = load_etf_history(ticker_curr)
                    if hist_df is not None and not hist_df.empty:
                        prices_map[asset_label] = hist_df.sort_values("Date").set_index("Date")["Close"]
                        etf_assets_active.append(asset_label)

                elif asset_label.startswith("ETF: "):
                    quota_etf_eq += w_pct
                    paese_nome = asset_label.replace("ETF: ", "")
                    r_row = df_all[df_all["Paese"] == paese_nome].iloc[0]
                    ticker_curr = r_row["Ticker_YF"]
                    trend_curr = r_row["Trend"]
                    is_up_curr = bool(r_row["In_Ptf_O_UP"])
                    alloc_mod = f"{r_row['Allocazione']} € ({r_row['Stato_Azione']})"

                    hist_df = load_etf_history(ticker_curr)
                    if hist_df is not None and not hist_df.empty:
                        prices_map[asset_label] = hist_df.sort_values("Date").set_index("Date")["Close"]
                        etf_assets_active.append(asset_label)
                else:
                    crypto_code = asset_label.replace("Crypto: ", "")
                    quota_crypto += w_pct
                    ticker_curr = f"{crypto_code}-EUR"
                    c_arch = btc_arch_global if crypto_code == "BTC" else eth_arch_global
                    if c_arch:
                        trend_curr = c_arch["trend_label"]
                        is_up_curr = c_arch["is_up"]
                        alloc_mod = f"{c_arch['alloc_pct']:.0f}% ({c_arch['regime']})"
                    else:
                        trend_curr, is_up_curr, alloc_mod = "⚠️ N/D", False, "Archivio mancante"

                    df_c_d = load_crypto_history(crypto_code, interval="1d", currency="EUR")
                    if df_c_d is None or df_c_d.empty:
                        df_c_d = load_crypto_history(crypto_code, interval="1d", currency="USD")
                        ticker_curr = f"{crypto_code}-USD"
                    if df_c_d is not None and not df_c_d.empty:
                        prices_map[asset_label] = df_c_d.sort_values("Date").set_index("Date")["Close"]

                if is_up_curr:
                    quota_trend_up += w_pct
                else:
                    asset_contro_trend.append(f"{asset_label} ({trend_curr})")

                dettagli_righe.append({
                    "Asset": asset_label, "Ticker": ticker_curr, "Peso": f"{w_pct}%",
                    "Importo (€)": round(capitale_totale * w, 2),
                    "Trend Modello": trend_curr, "Indicazione Modello": alloc_mod
                })

            corr_media_ptf, vol_annua_ptf = 0.0, 0.0
            df_rets_ptf = pd.DataFrame()
            market_assets = [k for k in prices_map.keys() if pesi_dict[k] > 0]
            ann_factor = 252.0 if len(etf_assets_active) > 0 else 365.0

            if len(market_assets) >= 1 and (len(market_assets) + int(has_cash_active)) >= 2:
                df_prices_union = pd.DataFrame({k: prices_map[k] for k in market_assets}).sort_index().ffill()
                if len(etf_assets_active) > 0:
                    etf_common_dates = pd.DataFrame({k: prices_map[k] for k in etf_assets_active}).dropna().index
                    df_prices_aligned = df_prices_union.loc[df_prices_union.index.isin(etf_common_dates)].dropna()
                else:
                    df_prices_aligned = df_prices_union.dropna()

                if has_cash_active and not df_prices_aligned.empty:
                    df_prices_aligned[CASH_LABEL] = 1.0

                valid_assets = list(df_prices_aligned.columns)

                if len(df_prices_aligned) > 15:
                    end_dt = df_prices_aligned.index.max()
                    start_dt = end_dt - offset_ptf
                    df_rets_full = df_prices_aligned.pct_change().dropna()
                    df_rets_ptf = df_rets_full[df_rets_full.index >= start_dt]

                if len(df_rets_ptf) > 15:
                    w_vec = np.array([pesi_dict[k] / 100.0 for k in valid_assets])
                    w_vec = w_vec / w_vec.sum()
                    corr_mat_ptf = df_rets_ptf.corr()
                    vol_annua_ptf = float(np.sqrt(np.dot(w_vec.T, np.dot((df_rets_ptf.cov() * ann_factor).values, w_vec)))) * 100.0
                    num_c = sum(w_vec[i] * w_vec[j] * corr_mat_ptf.iloc[i, j] for i in range(len(valid_assets)) for j in range(i + 1, len(valid_assets)) if pd.notna(corr_mat_ptf.iloc[i, j]))
                    den_c = sum(w_vec[i] * w_vec[j] for i in range(len(valid_assets)) for j in range(i + 1, len(valid_assets)) if pd.notna(corr_mat_ptf.iloc[i, j]))
                    corr_media_ptf = float(num_c / den_c) if den_c > 0 else 0.0
            else:
                valid_assets = []

            profilo_rischio = "🔴 Aggressivo" if (vol_annua_ptf >= 28 or quota_crypto >= 35) else ("🟠 Dinamico" if (vol_annua_ptf >= 18 or quota_crypto >= 15) else ("🟡 Bilanciato" if vol_annua_ptf >= 11 else "🟢 Conservativo"))

            st.markdown("---")
            st.subheader("📊 2. Metriche Sintetiche di Portafoglio")
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Correlazione Complessiva", f"{corr_media_ptf:.2f}", "Ben diversificato" if corr_media_ptf < 0.45 else "Moderata/Alta", delta_color="off")
            m2.metric("Quota Allineata / Difensiva", f"{quota_trend_up:.0f}%", "Allineato al trend" if quota_trend_up >= 70 else "Quota in DOWN/ROSSO presente", delta_color="off")
            m3.metric("Profilo di Rischio", profilo_rischio, f"Volatilità annua: {vol_annua_ptf:.1f}%", delta_color="off")
            m4.metric("Ripartizione Asset", f"Eq {quota_etf_eq:.0f}% | Bond {quota_bond:.0f}%", f"Crypto {quota_crypto:.0f}% | Cash {quota_cash:.0f}%", delta_color="off")

            if asset_contro_trend:
                st.warning(f"⚠️ **Asset contro-trend nel portafoglio:** {', '.join(asset_contro_trend)}. I modelli strutturali indicano cautela / parcheggio su questi strumenti.")

            st.markdown("---")
            st.subheader("📋 3. Riepilogo Allocazione & Grafici")
            col_tab, col_pie = st.columns([1.6, 1])
            df_dettagli = pd.DataFrame(dettagli_righe)
            df_dettagli.index = range(1, len(df_dettagli) + 1)
            col_tab.dataframe(df_dettagli, use_container_width=True)

            fig_pie = go.Figure(data=[go.Pie(labels=df_dettagli["Asset"], values=[pesi_dict[a] for a in df_dettagli["Asset"]], hole=0.45, textinfo="label+percent")])
            fig_pie.update_layout(
                title="<b>Ripartizione Portafoglio</b>",
                template="plotly_dark", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                height=340, margin=dict(l=10, r=10, t=40, b=10), showlegend=False
            )
            col_pie.plotly_chart(fig_pie, use_container_width=True)

            if len(valid_assets) >= 2 and len(df_rets_ptf) > 15:
                ptf_daily_ret = df_rets_ptf.dot(w_vec)
                ptf_eq_raw = (1.0 + ptf_daily_ret).cumprod()
                ptf_equity = (ptf_eq_raw / float(ptf_eq_raw.iloc[0])) * 100.0
                val_finale = float(ptf_equity.iloc[-1])
                perf_pct = val_finale - 100.0
                capitale_finale = capitale_totale * (val_finale / 100.0)
                max_dd_pct = float(((ptf_equity / ptf_equity.cummax()) - 1.0).min()) * 100.0
                ret_std = float(ptf_daily_ret.std())
                sharpe_ratio = ((float(ptf_daily_ret.mean()) * ann_factor) / (ret_std * np.sqrt(ann_factor))) if ret_std > 0 else 0.0

                st.markdown("---")
                st.subheader(f"📈 4. Performance Storica Simulata in EUR ({orizzonte_ptf}: {ptf_equity.index[0].strftime('%Y-%m-%d')} → {ptf_equity.index[-1].strftime('%Y-%m-%d')})")
                p1, p2, p3, p4 = st.columns(4)
                p1.metric(f"Profitto / Perdita ({orizzonte_ptf})", f"{perf_pct:+.2f}%", f"{capitale_finale - capitale_totale:+,.2f} €", delta_color="normal")
                p2.metric("Controvalore Finale", f"{capitale_finale:,.2f} €", f"Iniziale: {capitale_totale:,.0f} €", delta_color="off")
                p3.metric("Max Drawdown", f"{max_dd_pct:.2f}%", "Picco-Fondo nel periodo", delta_color="off")
                p4.metric("Sharpe Ratio", f"{sharpe_ratio:.2f}", "Rendimento / Rischio", delta_color="off")

                fig_eq = go.Figure()
                fig_eq.add_trace(go.Scatter(x=ptf_equity.index, y=ptf_equity.values, mode="lines", name="Portafoglio Simulato (EUR)", line=dict(color="#26a69a" if perf_pct >= 0 else "#ef5350", width=2.5)))
                spy_hist = load_etf_history("CSSPX.MI")
                if spy_hist is not None and not spy_hist.empty:
                    spy_al = spy_hist.sort_values("Date").set_index("Date")["Close"].reindex(ptf_equity.index).ffill().bfill()
                    if len(spy_al) > 1 and float(spy_al.iloc[0]) > 0:
                        fig_eq.add_trace(go.Scatter(x=spy_al.index, y=(spy_al / float(spy_al.iloc[0])) * 100.0, mode="lines", name="Benchmark S&P 500 EUR", line=dict(color="#B0BEC5", width=2, dash="dash")))
                fig_eq.add_hline(y=100.0, line_dash="dot", line_color="#888888")
                style_dark_chart(fig_eq, f"<b>Andamento Storico Simulato vs Benchmark S&P 500 EUR (Base 100 — {orizzonte_ptf})</b>",
                                 y_title="Base 100", x_title="Data", height=400, showlegend=True)
                st.plotly_chart(fig_eq, use_container_width=True)

# =============================================================================
# PAGINA 5: CRYPTO (BTC & ETH — REGIME v4.1 + SEMAFORO + TRIPLA CONFLUENZA)
# =============================================================================
elif modulo == "₿ Crypto (BTC & ETH)":
    st.title("₿ Quantamentale Crypto — Regime Strutturale v4.1 & Confluenza")
    st.markdown("---")

    global_fng = get_global_fear_and_greed()
    col_btc, col_eth = st.columns(2)

    for col_box, code, title, arch in [
        (col_btc, "BTC", "### 🟡 Bitcoin (BTC)", btc_arch_global),
        (col_eth, "ETH", "### 🔷 Ethereum (ETH)", eth_arch_global)
    ]:
        with col_box:
            st.markdown(title)
            conf = get_crypto_confluence_auto(code, global_fng)
            sem = crypto_sem_global.get(code)
            price_live = conf["price"] if conf else (arch["close"] if arch else 0.0)

            if sem:
                badge = semaforo_badge(sem["semaforo"])
                box_msg = (
                    f"**Semaforo {code}: {badge} — {sem['voto']}/100** ({sem['stato']})  \n"
                    f"Pilastri: v4.1 `{sem['pt_v4']:.0f}/50` • Macro `{sem['pt_macro']:.0f}/25` • "
                    f"Tecnica `{sem['pt_tech']:.0f}/15` • DXY/VIX `{sem['pt_dxy']:.0f}/10` *(chiusura {sem['data']})*"
                )
                if sem["semaforo"] == "VERDE":
                    st.success(box_msg)
                elif sem["semaforo"] == "ARANCIONE":
                    st.warning(box_msg)
                else:
                    st.error(box_msg)
            else:
                st.caption(f"ℹ️ Semaforo {code} non trovato (`Semaforo_Crypto_Ultimo.xlsx`).")

            if arch:
                st.metric(
                    f"Prezzo Attuale {code}",
                    f"${price_live:,.2f}",
                    f"Trend v4.1: {arch['trend_label']} | Target: {arch['alloc_pct']:.0f}%",
                    delta_color="off"
                )
                if arch["is_up"]:
                    st.success(f"🟢 **REGIME: {arch['regime']} — ALLOCAZIONE TARGET: {arch['alloc_pct']:.0f}%**\n\nAzione settimanale: **{arch['azione']}** *(agg. {arch['data']})*")
                else:
                    st.warning(f"🔴 **REGIME: {arch['regime']} — ALLOCAZIONE TARGET: 0% (100% CASH)**\n\nAzione settimanale: **{arch['azione']}** *(agg. {arch['data']})*")
                st.caption(f"Livelli chiusura domenica (R): SMA 20w = **${arch['sma20']:,.2f}** | SMA 30w = **${arch['sma30']:,.2f}** | Vol 12w = **{arch['vol_12w']:.1f}%**")
            else:
                st.warning(f"⚠️ File `Archivio_{code}_Definitivo.xlsx` non trovato. Caricalo su GitHub.")

            if conf:
                st.write("---")
                st.subheader(f"📊 Tripla Confluenza {code}: **{conf['total']} / 9 Punti**")
                st.progress(conf['total'] / 9)
                st.write(f"• Pilastro 1 (Tecnico & Momentum): **{conf['p1']}/3** | • Pilastro 2 (Sentiment): **{conf['p2']}/3** | • Pilastro 3 (Macro DXY): **{conf['p3']}/3**")
                st.dataframe(conf['df_ind'], use_container_width=True)

    st.markdown("---")
    st.subheader("📈 Grafico Settimanale Avanzato Crypto")
    col_c1, col_c2, col_c3 = st.columns([2, 1, 1])
    selected_crypto = col_c1.selectbox("Seleziona Crypto:", ["Bitcoin (BTC)", "Ethereum (ETH)"])
    chart_type_crypto = col_c2.radio("Tipo Grafico Crypto:", ["Linea", "Candele (Candlestick)"], horizontal=True)
    is_log_crypto = col_c3.checkbox("Scala Logaritmica Crypto", value=True)
    horizon_crypto = st.radio("Orizzonte Temporale Crypto:", ["1 Mese", "3 Mesi", "6 Mesi", "1 Anno", "3 Anni", "5 Anni", "Tutto (Max)"], index=6, horizontal=True)

    code_crypto = "BTC" if "BTC" in selected_crypto else "ETH"
    df_crypto_chart = load_crypto_history(code_crypto, interval="1wk", currency="USD")
    curr_arch = btc_arch_global if code_crypto == "BTC" else eth_arch_global

    if df_crypto_chart is not None and not df_crypto_chart.empty:
        df_c_filt, p_c_start, p_c_end, ret_c_pct = filter_by_horizon(df_crypto_chart, horizon_crypto)
        c_m1, c_m2, c_m3 = st.columns(3)
        c_m1.metric(
            f"Performance ({horizon_crypto})",
            f"{ret_c_pct:+.2f}%",
            f"Chiusura: ${p_c_end:,.2f}",
            delta_color="normal" if ret_c_pct >= 0 else "inverse"
        )
        c_m2.metric(
            "Regime & Allocazione v4.1",
            curr_arch["trend_label"] if curr_arch else "N/D",
            f"Target: {curr_arch['alloc_pct']:.0f}%" if curr_arch else "",
            delta_color=("normal" if curr_arch["is_up"] else "inverse") if curr_arch else "off"
        )
        c_m3.metric("Crypto Fear & Greed Index", f"{global_fng} / 100")

        fig_c = go.Figure()
        if chart_type_crypto == "Candele (Candlestick)" and 'Open' in df_c_filt.columns:
            fig_c.add_trace(go.Candlestick(x=df_c_filt['Date'], open=df_c_filt['Open'], high=df_c_filt['High'], low=df_c_filt['Low'], close=df_c_filt['Close'],
                                           name=selected_crypto, increasing_line_color='#26a69a', decreasing_line_color='#ef5350'))
        else:
            fig_c.add_trace(go.Scatter(x=df_c_filt['Date'], y=df_c_filt['Close'], mode='lines', name=selected_crypto,
                                       line=dict(color='#F7931A' if code_crypto == "BTC" else '#7986CB', width=2.5)))

        if curr_arch and pd.notna(curr_arch["sma20"]):
            fig_c.add_hline(y=curr_arch["sma20"], line_dash="dash", line_color="#448AFF", annotation_text=f"SMA 20w: ${curr_arch['sma20']:,.0f}")
        if curr_arch and pd.notna(curr_arch["sma30"]):
            fig_c.add_hline(y=curr_arch["sma30"], line_dash="dot", line_color="#CE93D8", annotation_text=f"SMA 30w: ${curr_arch['sma30']:,.0f}")

        style_dark_chart(
            fig_c,
            title=f"<b>Grafico Settimanale {selected_crypto} con Livelli SMA 20w / 30w</b>",
            y_title="Prezzo ($)", x_title="Data", height=500, showlegend=False,
            y_type="log" if is_log_crypto else "linear"
        )
        st.plotly_chart(fig_c, use_container_width=True)
