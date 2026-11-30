from __future__ import annotations

import re

import pandas as pd
import plotly.express as px
import streamlit as st

from analysis import chart_data, format_number
from data_io import read_table


st.set_page_config(page_title="Analytics", layout="wide")
st.markdown("""
<style>
    .block-container {padding: 2.4rem 2.5rem 3.5rem; max-width: 1400px;}
    h1 {color: #15324b; font-family: "Segoe UI", Arial, sans-serif; letter-spacing: -.035em;}
    div[data-testid="stFileUploader"] {padding: .8rem 1rem; border: 1px solid #dfe9ef; border-radius: 12px;}
    .st-key-decision_support li {font-family: "Segoe UI", Arial, sans-serif; font-size: 1.06rem; line-height: 1.6; margin-bottom: .45rem;}
</style>
""", unsafe_allow_html=True)


def short_label(value, limit=34):
    value = str(value)
    return value if len(value) <= limit else value[:limit - 1] + "…"


def style_chart(figure, height, bottom=56):
    figure.update_layout(
        height=height, font=dict(family="Segoe UI, Arial, sans-serif", size=16, color="#203247"),
        title=dict(font=dict(size=24, color="#15324b"), x=.02, xanchor="left"),
        paper_bgcolor="white", plot_bgcolor="white", separators=",.",
        margin=dict(l=24, r=36, t=74, b=bottom),
        hoverlabel=dict(bgcolor="white", font=dict(size=16, color="#203247")),
    )
    figure.update_xaxes(fixedrange=True, gridcolor="#e4ebf1", tickfont_size=16, title_font_size=17,
                        automargin=True)
    figure.update_yaxes(fixedrange=True, tickfont_size=16, title_font_size=17, automargin=True)
    return figure


def bar_chart(summary, measure):
    top = summary.head(10).sort_values("value")
    title = {
        "Πωλήσεις": "Προϊόντα με τις περισσότερες πωλήσεις",
        "Ποσότητα": "Προϊόντα με τη μεγαλύτερη ποσότητα",
        "Κέρδος": "Προϊόντα με το μεγαλύτερο κέρδος",
        "Εγγραφές": "Προϊόντα με τις περισσότερες εγγραφές",
    }[measure]
    figure = px.bar(top, x="value", y="product", orientation="h", title=f"<b>{title}</b>",
                    labels={"product": "Προϊόν ή ομάδα", "value": "Έσοδα" if measure == "Πωλήσεις" else measure},
                    color_discrete_sequence=["#2385a5"])
    figure.update_traces(
        texttemplate="%{x:,.2~f}", textposition="outside", textfont_size=17, cliponaxis=False,
        hovertemplate="%{y}<br>%{x:,.2~f}<extra></extra>",
    )
    figure.update_yaxes(title=None, type="category", tickmode="array",
                        tickvals=top["product"].tolist(), ticktext=[short_label(label) for label in top["product"]])
    low, high = min(0, top["value"].min()), max(0, top["value"].max())
    span = high - low or 1
    axis_min = low - span * .22 if low < 0 else 0
    axis_max = high + span * .22
    figure.update_xaxes(range=[axis_min, axis_max], nticks=6, zeroline=True, zerolinecolor="#a4b2bf")
    return style_chart(figure, max(340, 140 + 47 * len(top)))


def pie_chart(summary, counts, measure):
    named = summary.loc[summary["product"].ne("(κενό)")]
    positive = named.loc[named["value"].gt(0)]
    title, positive_title = {
        "Πωλήσεις": ("Μερίδια εσόδων", "Μερίδια θετικών εσόδων"),
        "Ποσότητα": ("Μερίδια ποσοτήτων", "Μερίδια θετικών ποσοτήτων"),
        "Κέρδος": ("Μερίδια κέρδους", "Μερίδια θετικού κέρδους"),
        "Εγγραφές": ("Μερίδια εγγραφών", "Μερίδια εγγραφών"),
    }[measure]
    if positive.empty:
        positive = counts.loc[counts["product"].ne("(κενό)")]
        title = "Ποσοστά εγγραφών"
    elif named["value"].lt(0).any():
        title = positive_title

    shares = positive.head(8).copy()
    title = f"<b>{title}</b>"
    if len(shares) < len(positive):
        title += "<br><sup>Ποσοστά μεταξύ των 8 προϊόντων ή ομάδων που εμφανίζονται</sup>"
    total = shares["value"].sum()
    short = [short_label(label, 28) for label in shares["product"]]
    shares["display"] = [
        (f"{label} ({i + 1})" if short.count(label) > 1 else label)
        + " · " + format_number(100 * value / total, 1) + "%"
        for i, (label, value) in enumerate(zip(short, shares["value"]))
    ]
    figure = px.pie(shares, names="display", values="value", custom_data=["product"], title=title,
                    hole=.28, color_discrete_sequence=px.colors.qualitative.Set2)
    figure.update_traces(
        textposition="inside", texttemplate="%{percent:.1%}",
        textfont=dict(size=21, color="#132c3b"), sort=False,
        hovertemplate="%{customdata[0]}<br>%{value:,.2~f}<br>%{percent:.1%}<extra></extra>",
        marker=dict(line=dict(color="white", width=3)),
    )
    figure.update_layout(
        uniformtext_minsize=18, uniformtext_mode="hide",
        legend=dict(orientation="h", yanchor="top", y=-.02, xanchor="center", x=.5,
                    font=dict(size=16), itemclick=False, itemdoubleclick=False),
    )
    figure = style_chart(figure, 610, bottom=100)
    if len(shares) < len(positive):
        figure.update_layout(margin_t=95)
    return figure


def line_chart(timeline, measure, axis):
    dated, cumulative = {
        "Πωλήσεις": ("Γράφημα εσόδων", "Σωρευτικά έσοδα"),
        "Ποσότητα": ("Γράφημα ποσοτήτων", "Σωρευτική ποσότητα"),
        "Κέρδος": ("Γράφημα κέρδους", "Σωρευτικό κέρδος"),
        "Εγγραφές": ("Γράφημα εγγραφών", "Σωρευτικές εγγραφές"),
    }[measure]
    title = cumulative if axis == "Σειρά γραμμής στο αρχείο" else dated
    axis_measure = "Έσοδα" if measure == "Πωλήσεις" else measure
    figure = px.line(timeline, x="position", y="value", title=f"<b>{title}</b>", markers=len(timeline) <= 60,
                     labels={"position": axis, "value": axis_measure},
                     color_discrete_sequence=["#2385a5"])
    date_format = {"Μήνας": "%m/%Y", "Ημερομηνία": "%d/%m/%Y"}.get(axis)
    x_hover = f"%{{x|{date_format}}}" if date_format else "%{x:,}"
    figure.update_traces(line=dict(width=4), marker=dict(size=9),
                         hovertemplate=f"{x_hover}<br>{axis_measure} %{{y:,.2~f}}<extra></extra>")
    figure.update_xaxes(nticks=7, tickformat=date_format)
    figure.update_yaxes(gridcolor="#e4ebf1", nticks=6)
    return style_chart(figure, 450)


st.title("Analytics")
uploaded = st.file_uploader("Επιλογή αρχείου CSV ή Excel", type=["csv", "xlsx", "xls"])
if uploaded is None:
    st.stop()

try:
    data = read_table(uploaded.name, uploaded.getvalue())
except pd.errors.EmptyDataError:
    st.error("Το αρχείο δεν περιέχει δεδομένα.")
    st.stop()
except Exception:
    st.error("Η ανάγνωση απέτυχε. Άνοιξε ξανά το αρχείο ως CSV ή Excel.")
    st.stop()

if data.empty:
    st.error("Το αρχείο δεν περιέχει γραμμές δεδομένων.")
    st.stop()

summary, counts, timeline, measure, axis, advice = chart_data(data)
options = dict(use_container_width=True, theme=None, config={"displayModeBar": False})
st.plotly_chart(pie_chart(summary, counts, measure), key="pie", **options)
st.plotly_chart(bar_chart(summary, measure), key="bar", **options)
st.plotly_chart(line_chart(timeline, measure, axis), key="line", **options)

if advice:
    with st.container(border=True, key="decision_support"):
        st.subheader("Προτάσεις υποστήριξης αποφάσεων")
        notes = [re.sub(r"([\\`*_{}\[\]<>|])", r"\\\1", " ".join(note.split())) for note in advice]
        st.markdown("\n".join(f"- {note}" for note in notes))
