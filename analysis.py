"""Data checks and reusable business-analysis helpers for Analytics."""

from __future__ import annotations

import pandas as pd


def guess_column(columns, words, prefer=()):
    """Return a likely column name using its label, preferring more specific terms."""
    labels = [(column, str(column).strip().lower()) for column in columns]
    for phrase in prefer:
        match = next((column for column, label in labels if phrase in label), None)
        if match is not None:
            return match
    for word in words:
        match = next((column for column, label in labels if word in label), None)
        if match is not None:
            return match
    return None


def numeric_values(data: pd.DataFrame, column: str | None) -> pd.Series:
    if column is None:
        return pd.Series(index=data.index, dtype="float64")
    return pd.to_numeric(data[column], errors="coerce")


def data_quality(data: pd.DataFrame, numeric_columns=(), date_column=None) -> dict:
    """Summarize missing values, duplicate rows and invalid selected values."""
    numeric_issues = {}
    for column in numeric_columns:
        if column:
            raw = data[column]
            converted = pd.to_numeric(raw, errors="coerce")
            numeric_issues[column] = int((raw.notna() & converted.isna()).sum())

    invalid_dates = 0
    if date_column:
        raw_dates = data[date_column]
        parsed_dates = pd.to_datetime(raw_dates, errors="coerce")
        invalid_dates = int((raw_dates.notna() & parsed_dates.isna()).sum())

    missing_by_column = data.isna().sum()
    return {
        "rows": int(len(data)),
        "duplicate_rows": int(data.duplicated().sum()),
        "missing_cells": int(data.isna().sum().sum()),
        "missing_columns": {str(column): int(count) for column, count in missing_by_column.items() if count},
        "invalid_numeric": numeric_issues,
        "invalid_dates": invalid_dates,
    }


def aggregate_products(data, product_column, metric_column=None, metric_label="Εγγραφές"):
    if metric_column:
        values = numeric_values(data, metric_column)
        valid = data.assign(_metric=values)
        grouped = valid.groupby(product_column, dropna=False)["_metric"].sum()
    else:
        grouped = data[product_column].fillna("(κενό)").value_counts()
    result = grouped.sort_values(ascending=False).rename("value").reset_index()
    result.columns = ["product", "value"]
    return result


def aggregate_dimension(data, dimension, sales_column=None, profit_column=None, quantity_column=None):
    columns = [column for column in (sales_column, profit_column, quantity_column) if column]
    if not dimension or not columns:
        return pd.DataFrame()
    frame = data[[dimension]].copy()
    for column in columns:
        frame[column] = numeric_values(data, column)
    grouped = frame.groupby(dimension, dropna=False)[columns].sum(min_count=1).reset_index()
    return grouped.sort_values(columns[0], ascending=False, na_position="last")


def build_advice(data, product_column, product_summary, sales_column=None,
                 profit_column=None, quantity_column=None, date_column=None,
                 ranking_column=None):
    advice = []
    if not product_summary.empty:
        leader = product_summary.iloc[0]
        if ranking_column and ranking_column == sales_column:
            label = "πωλήσεις"
        elif ranking_column and ranking_column == profit_column:
            label = "κέρδος"
        elif ranking_column and ranking_column == quantity_column:
            label = "ποσότητα"
        else:
            label = "πλήθος εγγραφών"
        advice.append(
            f"Το προϊόν με τη μεγαλύτερη επίδοση βάσει {label} είναι το «{leader['product']}» "
            f"({leader['value']:,.2f}). Εξέτασε αν η διαθεσιμότητα και η προβολή του ανταποκρίνονται στη ζήτησή του."
        )

    if sales_column and profit_column:
        sales = numeric_values(data, sales_column).sum(min_count=1)
        profit = numeric_values(data, profit_column).sum(min_count=1)
        if pd.notna(sales) and sales != 0 and pd.notna(profit):
            margin = profit / sales * 100
            advice.append(f"Το συνολικό περιθώριο κέρδους στο επιλεγμένο σύνολο είναι {margin:.1f}%.")
        loss_by_product = data.assign(
            _profit=numeric_values(data, profit_column)
        ).groupby(product_column, dropna=False)["_profit"].sum().sort_values()
        loss_products = loss_by_product[loss_by_product < 0].head(3)
        if not loss_products.empty:
            names = ", ".join(str(name) for name in loss_products.index)
            advice.append(
                f"Υπάρχουν προϊόντα με συνολικό αρνητικό κέρδος: {names}. Έλεγξε τιμολόγηση, εκπτώσεις και κόστος πριν αποφασίσεις αλλαγές."
            )

    if len(product_summary) >= 2 and product_summary["value"].sum() != 0:
        share = product_summary.iloc[0]["value"] / product_summary["value"].sum() * 100
        advice.append(f"Το κορυφαίο προϊόν αντιστοιχεί περίπου στο {share:.1f}% της συνολικής επιλεγμένης μέτρησης.")

    if date_column:
        parsed = pd.to_datetime(data[date_column], errors="coerce").dropna()
        if not parsed.empty:
            advice.append(
                f"Τα δεδομένα καλύπτουν την περίοδο {parsed.min().strftime('%d/%m/%Y')} έως {parsed.max().strftime('%d/%m/%Y')}."
            )
    if not sales_column:
        advice.append("Δεν επιλέχθηκε στήλη πωλήσεων· η ανάλυση δεν αποτυπώνει έσοδα ή κερδοφορία.")
    return advice
