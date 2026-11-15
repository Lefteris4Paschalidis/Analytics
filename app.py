from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

from analysis import aggregate_dimension, aggregate_products, build_advice, data_quality, guess_column, numeric_values
from pdf_report import make_pdf


st.set_page_config(
    page_title="Analytics",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown("""
<style>
    :root {font-family: "Segoe UI", "Inter", Arial, sans-serif;}
    html, body, [class*="css"], [data-testid="stAppViewContainer"] {
        font-family: "Segoe UI", "Inter", Arial, sans-serif; color: #203247;
    }
    .block-container {padding: 2.4rem 2.5rem 3.5rem; max-width: 1500px;}
    h1 {color: #15324b; font-weight: 750; letter-spacing: -0.035em;}
    h2, h3 {color: #183b56; font-weight: 680; letter-spacing: -0.018em;}
    p, label, [data-testid="stCaptionContainer"] {line-height: 1.55;}
    [data-testid="stMetric"] {
        background: linear-gradient(145deg, #ffffff, #f3f8fb);
        border: 1px solid #dfe9ef; border-radius: 14px;
        padding: 1.15rem 1.25rem; box-shadow: 0 3px 12px rgba(21, 50, 75, .055);
    }
    [data-testid="stMetricLabel"] {color: #587084; font-size: .92rem; font-weight: 600;}
    [data-testid="stMetricValue"] {color: #15324b; font-weight: 720;}
    [data-testid="stSidebar"] {background: #f5f8fb; border-right: 1px solid #e2eaf0;}
    div[data-testid="stFileUploader"] {
        background: #f8fbfd; padding: 1.1rem;
        border: 1px dashed #9db3c2; border-radius: 14px;
    }
    div.stButton > button, div.stDownloadButton > button {
        border-radius: 10px; font-weight: 650; min-height: 2.8rem;
    }
    hr {border-color: #e4ebf1;}
</style>
""", unsafe_allow_html=True)


def read_upload(uploaded_file) -> pd.DataFrame:
    suffix = Path(uploaded_file.name).suffix.lower()
    if suffix == ".csv":
        try:
            return pd.read_csv(uploaded_file, sep=None, engine="python", encoding="utf-8-sig")
        except UnicodeDecodeError:
            uploaded_file.seek(0)
            try:
                return pd.read_csv(uploaded_file, sep=None, engine="python", encoding="cp1253")
            except UnicodeDecodeError:
                uploaded_file.seek(0)
                return pd.read_csv(uploaded_file, sep=None, engine="python", encoding="latin-1")
    return pd.read_excel(uploaded_file)


def format_currency(value):
    if pd.isna(value):
        return "—"
    return f"{value:,.2f} €".replace(",", "X").replace(".", ",").replace("X", ".")


def choose_column(label, choices, default, key, optional=True):
    options = (["— Χωρίς επιλογή —"] if optional else []) + list(choices)
    if not options:
        st.info(f"Δεν εντοπίστηκαν διαθέσιμες στήλες για: {label.lower()}.")
        return None
    default_index = options.index(default) if default in options else 0
    value = st.selectbox(label, options, index=default_index, key=key)
    return None if optional and value == "— Χωρίς επιλογή —" else value


def render_quality(data, report):
    st.subheader("Έλεγχος ποιότητας δεδομένων")
    q1, q2, q3 = st.columns(3)
    q1.metric("Διπλότυπες γραμμές", f"{report['duplicate_rows']:,}")
    q2.metric("Κενά κελιά", f"{report['missing_cells']:,}")
    q3.metric("Γραμμές δεδομένων", f"{report['rows']:,}")

    issues = []
    if report["duplicate_rows"]:
        issues.append(f"Βρέθηκαν {report['duplicate_rows']:,} διπλότυπες γραμμές. Δεν αφαιρέθηκαν αυτόματα.")
    if report["missing_columns"]:
        columns = ", ".join(f"{name} ({count})" for name, count in report["missing_columns"].items())
        issues.append(f"Κενές τιμές ανά στήλη: {columns}.")
    invalid_numeric = {name: count for name, count in report["invalid_numeric"].items() if count}
    if invalid_numeric:
        issues.append("Μη αριθμητικές τιμές σε επιλεγμένα αριθμητικά πεδία: " +
                      ", ".join(f"{name} ({count})" for name, count in invalid_numeric.items()) + ".")
    if report["invalid_dates"]:
        issues.append(f"Βρέθηκαν {report['invalid_dates']:,} μη έγκυρες ημερομηνίες στην επιλεγμένη στήλη.")

    if issues:
        for issue in issues:
            st.warning(issue)
    else:
        st.success("Δεν εντοπίστηκαν κενές τιμές, διπλότυπες γραμμές ή μη έγκυρες επιλεγμένες τιμές.")
    st.caption("Ο έλεγχος επισημαίνει πιθανά ζητήματα· δεν τροποποιεί το αρχικό αρχείο.")


with st.sidebar:
    st.markdown("## Analytics")
    st.caption("Εργαλείο διερευνητικής ανάλυσης επιχειρηματικών δεδομένων")
    st.divider()
    st.markdown("**Υποστηριζόμενα αρχεία**")
    st.caption("CSV, XLSX και XLS")
    st.markdown("**Ιδιωτικότητα**")
    st.caption("Το αρχείο αναλύεται στη συνεδρία της εφαρμογής. Ο κώδικας δεν το αποθηκεύει σε βάση δεδομένων.")
    st.divider()
    st.caption("Οι προτάσεις είναι ενδεικτικές και δεν αντικαθιστούν την επιχειρηματική κρίση.")

st.title("Ανάλυση επιχειρηματικών δεδομένων")
st.markdown("Εξερεύνησε πωλήσεις, κέρδη, τάσεις και σημεία προς διερεύνηση.")
st.divider()

uploaded = st.file_uploader("Επιλογή αρχείου", type=["csv", "xlsx", "xls"])
if not uploaded:
    st.info("Ανέβασε αρχείο CSV ή Excel. Για να δοκιμάσεις την εφαρμογή, υπάρχει το `sample_data/db.csv` στον φάκελο του έργου.")
    st.stop()

try:
    raw_data = read_upload(uploaded)
except Exception as exc:
    st.error(f"Δεν ήταν δυνατή η ανάγνωση του αρχείου: {exc}")
    st.stop()

if raw_data.empty or len(raw_data.columns) == 0:
    st.error("Το αρχείο δεν περιέχει δεδομένα.")
    st.stop()

raw_data.columns = [str(column).strip() for column in raw_data.columns]
raw_data = raw_data.dropna(how="all").copy()
if raw_data.empty:
    st.error("Το αρχείο δεν περιέχει γραμμές με δεδομένα.")
    st.stop()

columns = list(raw_data.columns)
numeric_columns = [column for column in columns if pd.api.types.is_numeric_dtype(raw_data[column])]

st.subheader("1. Προεπισκόπηση δεδομένων")
st.dataframe(raw_data.head(10), use_container_width=True)
st.caption(f"{len(raw_data):,} γραμμές · {len(columns)} στήλες")

st.subheader("2. Αντιστοίχιση στηλών")
first, second, third = st.columns(3)
with first:
    product_column = choose_column(
        "Προϊόν", columns,
        guess_column(columns, ["product", "προϊόν", "προιον", "item", "είδος"],
                     prefer=("product name", "item name")),
        "product_column", optional=False,
    )
with second:
    sales_column = choose_column(
        "Πωλήσεις / έσοδα", numeric_columns,
        guess_column(numeric_columns, ["sales", "revenue", "πωλή", "έσοδ", "τζίρ", "amount", "σύνολο"]),
        "sales_column",
    )
with third:
    quantity_column = choose_column(
        "Ποσότητα", numeric_columns,
        guess_column(numeric_columns, ["quantity", "qty", "ποσότ", "τεμάχ", "units"]),
        "quantity_column",
    )

fourth, fifth = st.columns(2)
with fourth:
    profit_column = choose_column(
        "Κέρδος", numeric_columns,
        guess_column(numeric_columns, ["profit", "κέρδος", "κερδος"]),
        "profit_column",
    )
with fifth:
    date_column = choose_column(
        "Ημερομηνία", columns,
        guess_column(columns, ["date", "ημερομην", "ημερομηνία"], prefer=("order date", "transaction date")),
        "date_column",
    )

if product_column is None:
    st.warning("Επίλεξε τη στήλη προϊόντος για να συνεχίσεις.")
    st.stop()

quality = data_quality(raw_data, [sales_column, quantity_column, profit_column], date_column)
with st.expander("Προβολή ελέγχου ποιότητας", expanded=True):
    render_quality(raw_data, quality)

st.subheader("3. Φίλτρα ανάλυσης")
filtered = raw_data.copy()
filter_columns = [
    column for column in columns
    if column not in {product_column, date_column, sales_column, profit_column, quantity_column}
    and not pd.api.types.is_numeric_dtype(raw_data[column])
    and 1 < raw_data[column].nunique(dropna=True) <= 50
]
filter_cols = st.columns(3)
for index, column in enumerate(filter_columns[:3]):
    values = sorted(raw_data[column].dropna().astype(str).unique().tolist())
    with filter_cols[index]:
        selected = st.multiselect(f"Φίλτρο: {column}", values, key=f"filter_{index}")
    if selected:
        filtered = filtered[filtered[column].astype(str).isin(selected)]

if date_column:
    parsed_dates = pd.to_datetime(filtered[date_column], errors="coerce").dropna()
    if not parsed_dates.empty:
        min_date = parsed_dates.min().date()
        max_date = parsed_dates.max().date()
        date_range = st.date_input("Χρονική περίοδος", value=(min_date, max_date), min_value=min_date, max_value=max_date)
        if isinstance(date_range, tuple) and len(date_range) == 2:
            dates = pd.to_datetime(filtered[date_column], errors="coerce")
            filtered = filtered[dates.dt.date.between(date_range[0], date_range[1])]

if filtered.empty:
    st.warning("Τα φίλτρα δεν επέστρεψαν εγγραφές. Άλλαξε ή αφαίρεσε κάποια επιλογή.")
    st.stop()

comparison_candidates = [
    column for column in columns
    if column != product_column and not pd.api.types.is_numeric_dtype(raw_data[column])
    and 1 < raw_data[column].nunique(dropna=True) <= 50
]
comparison_default = guess_column(comparison_candidates, ["category", "κατηγορ", "region", "περιοχ", "segment"])
comparison_column = choose_column(
    "Σύγκριση ανά κατηγορία / περιοχή", comparison_candidates,
    comparison_default, "comparison_column",
)

st.subheader("4. Δείκτες και αποτελέσματα")
metric_options = [column for column in (sales_column, profit_column, quantity_column) if column]
if metric_options:
    metric_default = sales_column or profit_column or quantity_column
    display_metric = st.selectbox("Μέτρηση για κατάταξη προϊόντων", metric_options,
                                  index=metric_options.index(metric_default))
else:
    display_metric = None

product_summary = aggregate_products(filtered, product_column, display_metric)
sales = numeric_values(filtered, sales_column) if sales_column else pd.Series(dtype="float64")
profit = numeric_values(filtered, profit_column) if profit_column else pd.Series(dtype="float64")
quantity = numeric_values(filtered, quantity_column) if quantity_column else pd.Series(dtype="float64")

summary = {
    "Εγγραφές μετά τα φίλτρα": f"{len(filtered):,}",
    "Μοναδικά προϊόντα": f"{filtered[product_column].nunique(dropna=True):,}",
}
if sales_column:
    summary["Συνολικές πωλήσεις"] = format_currency(sales.sum(min_count=1))
    summary["Μέση πώληση ανά γραμμή"] = format_currency(sales.mean())
if quantity_column:
    summary["Συνολική ποσότητα"] = f"{quantity.sum(min_count=1):,.2f}"
if profit_column:
    total_profit = profit.sum(min_count=1)
    summary["Συνολικό κέρδος"] = format_currency(total_profit)
    total_sales = sales.sum(min_count=1) if sales_column else float("nan")
    if sales_column and pd.notna(total_sales) and total_sales != 0 and pd.notna(total_profit):
        summary["Περιθώριο κέρδους"] = f"{total_profit / sales.sum(min_count=1) * 100:.1f}%"

advice = build_advice(filtered, product_column, product_summary,
                      sales_column, profit_column, quantity_column, date_column,
                      ranking_column=display_metric)
comparison = aggregate_dimension(filtered, comparison_column,
                                 sales_column, profit_column, quantity_column)

cards = st.columns(min(4, len(summary)))
for index, (label, value) in enumerate(summary.items()):
    cards[index % len(cards)].metric(label, value)

left, right = st.columns([1.05, 1])
metric_label = display_metric or "Πλήθος εγγραφών"
with left:
    bar_fig = px.bar(product_summary.head(10).sort_values("value"), x="value", y="product", orientation="h",
                     title=f"Κορυφαία προϊόντα βάσει {metric_label}",
                     labels={"value": metric_label, "product": "Προϊόν"},
                     color_discrete_sequence=["#2385a5"])
    bar_fig.update_layout(height=500, font=dict(family="Segoe UI, Arial, sans-serif", size=13, color="#34495e"),
                          title_font=dict(size=19, color="#15324b"), paper_bgcolor="rgba(0,0,0,0)",
                          plot_bgcolor="rgba(0,0,0,0)", margin=dict(l=12, r=20, t=65, b=25),
                          yaxis=dict(title=None, tickfont=dict(size=12)), xaxis=dict(gridcolor="#e8eef2"))
    st.plotly_chart(bar_fig, use_container_width=True)
with right:
    pie_data = product_summary.head(8)
    pie_data = pie_data[pie_data["value"] >= 0]
    if not pie_data.empty and pie_data["value"].sum() > 0:
        pie_fig = px.pie(pie_data, names="product", values="value",
                         title="Μερίδιο κορυφαίων προϊόντων", hole=.30,
                         color_discrete_sequence=px.colors.qualitative.Set2)
        pie_fig.update_traces(textposition="inside", textinfo="label+percent",
                              insidetextorientation="radial", textfont=dict(size=13, color="#17324a"),
                              marker=dict(line=dict(color="#ffffff", width=3)))
        pie_fig.update_layout(height=570, font=dict(family="Segoe UI, Arial, sans-serif", size=13, color="#34495e"),
                              title_font=dict(size=19, color="#15324b"), paper_bgcolor="rgba(0,0,0,0)",
                              margin=dict(l=15, r=15, t=65, b=20),
                              legend=dict(orientation="h", yanchor="top", y=-0.04, xanchor="center", x=.5,
                                          font=dict(size=11)))
        st.plotly_chart(pie_fig, use_container_width=True)
    else:
        st.info("Δεν υπάρχουν θετικές τιμές για γράφημα μεριδίων.")

if not comparison.empty:
    st.markdown(f"#### Σύγκριση ανά {comparison_column}")
    comparison_metrics = [column for column in (sales_column, profit_column, quantity_column) if column in comparison.columns]
    if comparison_metrics:
        comparison_metric = st.selectbox("Μέτρηση σύγκρισης", comparison_metrics, key="comparison_metric")
        comparison_fig = px.bar(comparison.sort_values(comparison_metric), x=comparison_metric, y=comparison_column,
                                orientation="h", title=f"{comparison_metric} ανά {comparison_column}",
                                color_discrete_sequence=["#5a8f62"])
        comparison_fig.update_layout(height=max(390, 48 * len(comparison)),
                                     font=dict(family="Segoe UI, Arial, sans-serif", size=13, color="#34495e"),
                                     title_font=dict(size=19, color="#15324b"), paper_bgcolor="rgba(0,0,0,0)",
                                     plot_bgcolor="rgba(0,0,0,0)", margin=dict(l=12, r=20, t=65, b=25),
                                     yaxis=dict(title=None), xaxis=dict(gridcolor="#e8eef2"))
        st.plotly_chart(comparison_fig, use_container_width=True)
        st.dataframe(comparison, use_container_width=True, hide_index=True)
    else:
        comparison_metric = None
else:
    comparison_metric = None

if date_column and sales_column:
    trend = filtered[[date_column, sales_column]].copy()
    trend[date_column] = pd.to_datetime(trend[date_column], errors="coerce")
    trend[sales_column] = pd.to_numeric(trend[sales_column], errors="coerce")
    trend = trend.dropna().set_index(date_column).resample("MS")[sales_column].sum().reset_index()
    if len(trend) > 1:
        trend_fig = px.line(trend, x=date_column, y=sales_column, markers=True,
                            title="Πωλήσεις ανά μήνα", color_discrete_sequence=["#2385a5"])
        trend_fig.update_traces(line=dict(width=3), marker=dict(size=8))
        trend_fig.update_layout(height=410, font=dict(family="Segoe UI, Arial, sans-serif", size=13, color="#34495e"),
                                title_font=dict(size=19, color="#15324b"), paper_bgcolor="rgba(0,0,0,0)",
                                plot_bgcolor="rgba(0,0,0,0)", margin=dict(l=12, r=20, t=65, b=30),
                                yaxis=dict(gridcolor="#e8eef2"))
        st.plotly_chart(trend_fig, use_container_width=True)

st.subheader("5. Ευρήματα και προτάσεις")
for recommendation in advice:
    st.markdown(f"- {recommendation}")
st.caption("Οι προτάσεις είναι ενδείξεις για περαιτέρω διερεύνηση και δεν αντικαθιστούν την επιχειρηματική κρίση.")

pdf_bytes = make_pdf(filtered, product_column, sales_column, date_column, summary, advice,
                     product_summary, comparison, comparison_column, comparison_metric)
st.download_button(
    "Λήψη αναφοράς PDF",
    data=pdf_bytes,
    file_name=f"analytics_report_{datetime.now().strftime('%Y%m%d')}.pdf",
    mime="application/pdf",
    type="primary",
)
