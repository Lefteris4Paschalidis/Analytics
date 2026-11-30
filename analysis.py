"""Data checks and reusable business-analysis helpers for Analytics."""

from __future__ import annotations

import pandas as pd

from data_io import monthly_dates, parse_dates, parse_numbers, suggest_column, warehouse_quantity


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


def data_quality(data: pd.DataFrame, numeric_columns=(), date_column=None, prepared=None) -> dict:
    """Summarize missing values, duplicate rows and invalid selected values."""
    numeric_issues = {}
    for column in numeric_columns:
        if column:
            raw = data[column]
            converted = prepared[column] if prepared is not None else numeric_values(data, column)
            numeric_issues[column] = int((raw.notna() & converted.isna()).sum())

    invalid_dates = 0
    if date_column:
        raw_dates = data[date_column]
        parsed_dates = prepared[date_column] if prepared is not None else pd.to_datetime(raw_dates, errors="coerce")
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
    products = group_labels(data[product_column])
    if metric_column:
        values = numeric_values(data, metric_column)
        grouped = values.groupby(products).sum(min_count=1).dropna()
    else:
        grouped = products.value_counts()
    result = grouped.sort_values(ascending=False).rename("value").reset_index()
    result.columns = ["product", "value"]
    return result


def aggregate_dimension(data, dimension, sales_column=None, profit_column=None, quantity_column=None):
    columns = list(dict.fromkeys(column for column in (sales_column, profit_column, quantity_column)
                                 if column and column != dimension))
    if not dimension:
        return pd.DataFrame()
    labels = group_labels(data[dimension])
    if not columns:
        measure = "Εγγραφές" if dimension != "Εγγραφές" else "Πλήθος εγγραφών"
        return labels.value_counts().rename_axis(dimension).reset_index(name=measure)
    frame = pd.DataFrame({column: numeric_values(data, column) for column in columns})
    grouped = frame.groupby(labels).sum(min_count=1).reset_index()
    return grouped.sort_values(columns[0], ascending=False, na_position="last")


def group_labels(values: pd.Series) -> pd.Series:
    return values.astype("string").str.strip().replace("", pd.NA).fillna("(κενό)")


def monthly_totals(dates: pd.Series, values: pd.Series) -> pd.DataFrame:
    months = dates.dt.to_period("M").dt.to_timestamp()
    result = values.groupby(months).sum(min_count=1).dropna().sort_index()
    return result.rename_axis("month").reset_index(name="value")


def format_number(value, decimals=2):
    return f"{value:,.{decimals}f}".translate(str.maketrans(",.", ".,"))


def chart_data(data: pd.DataFrame):
    """Prepare the chart values and recommendations from the same parsed data."""
    named_product = suggest_column(data.columns, "product")
    product = named_product or suggest_column(data.columns, "group")
    date_column = suggest_column(data.columns, "date")
    dates = parse_dates(data[date_column]) if date_column else None
    has_transaction_dates = dates is not None and dates.notna().any()
    if dates is None or dates.isna().all():
        dates = monthly_dates(data)
    if product is None:
        product = next((column for column in data.columns if column != date_column
                        and not pd.api.types.is_numeric_dtype(data[column])
                        and not pd.api.types.is_datetime64_any_dtype(data[column])
                        and data[column].notna().any()), None)

    measure_names = {"sales": "Πωλήσεις", "quantity": "Ποσότητα", "profit": "Κέρδος"}
    measures = {}
    for role in measure_names:
        column = suggest_column(data.columns, role)
        if role == "quantity" and column is None:
            column = warehouse_quantity(data.columns)
        if column and column not in (product, date_column):
            numeric = parse_numbers(data[column])
            if numeric.notna().any():
                measures[role] = numeric

    ranking = next(iter(measures), None)
    values = measures[ranking] if ranking else pd.Series(1, index=data.index)
    measure = measure_names.get(ranking, "Εγγραφές")

    row_numbers = pd.Series(range(1, len(data) + 1), index=data.index)
    labels = group_labels(data[product]) if product else "Γραμμή " + row_numbers.astype("string")
    frame = pd.DataFrame({"label": labels, "amount": values})
    summary = aggregate_products(frame, "label", "amount")
    counts = aggregate_products(frame, "label")
    advice_data = pd.DataFrame({"label": labels, **measures})
    if dates is not None:
        advice_data["date"] = dates
    stock_column = suggest_column(data.columns, "stock")
    if stock_column:
        advice_data["stock"] = parse_numbers(data[stock_column])
    advice = build_advice(
        advice_data,
        "label" if product else None,
        summary if product else summary.iloc[0:0],
        sales_column="sales" if "sales" in measures else None,
        profit_column="profit" if "profit" in measures else None,
        quantity_column="quantity" if "quantity" in measures else None,
        date_column="date" if dates is not None else None,
        ranking_column=ranking,
        stock_column="stock" if stock_column else None,
        catalog_product=bool(named_product and not suggest_column([named_product], "group")),
        transaction_dates=has_transaction_dates,
    )
    if product is None:
        advice.append("Πρόσθεσε μια στήλη προϊόντος ή κατηγορίας για να συγκρίνεις ομάδες.")

    timeline = monthly_totals(dates, values) if dates is not None else pd.DataFrame()
    if not timeline.empty:
        if len(timeline) == 1:
            daily = values.groupby(dates.dt.normalize()).sum(min_count=1).dropna().sort_index()
            timeline = daily.rename_axis("position").reset_index(name="value")
            return summary, counts, timeline, measure, "Ημερομηνία", advice
        return summary, counts, timeline.rename(columns={"month": "position"}), measure, "Μήνας", advice

    cumulative = pd.DataFrame({"position": row_numbers, "value": values.fillna(0).cumsum()})
    if len(cumulative) > 250:
        stride = (len(cumulative) - 1) // 249 + 1
        cumulative = cumulative.iloc[::stride]
        if cumulative.index[-1] != data.index[-1]:
            last = pd.DataFrame({"position": [len(data)], "value": [values.sum()]})
            cumulative = pd.concat([cumulative, last], ignore_index=True)
    return summary, counts, cumulative, measure, "Σειρά γραμμής στο αρχείο", advice


def catalog_recommendation(labels, units, sales, stock, dates, transaction_dates):
    known = labels.ne("(κενό)")
    zero_units = (units.eq(0).fillna(False) & sales.fillna(0).eq(0)).groupby(labels).all()
    zero_products = labels[known & labels.isin(zero_units[zero_units].index)].value_counts()
    if not zero_products.empty:
        name = zero_products.index[0]
        rows = labels.eq(name)
        recorded_dates = dates[rows].dropna()
        repeated_stock = (
            stock[rows].gt(0).fillna(False).all()
            and len(recorded_dates) == int(rows.sum())
            and recorded_dates.nunique() >= 3
            and (recorded_dates.max() - recorded_dates.min()).days >= 90
        )
        if repeated_stock:
            start = recorded_dates.min().strftime("%d/%m/%Y")
            end = recorded_dates.max().strftime("%d/%m/%Y")
            return (
                f"Βγάλε προσωρινά το «{name}» από τον κατάλογο. "
                f"Πούλησε 0 τεμάχια από {start} έως {end}, με διαθέσιμο απόθεμα σε κάθε καταγραφή του."
            )
        return (
            f"Βγάλε προσωρινά το «{name}» από τον κατάλογο αν επιβεβαιώσεις "
            f"ότι έμεινε διαθέσιμο για 90 ημέρες χωρίς πώληση. Στο αρχείο έχει 0 πωληθέντα τεμάχια "
            f"σε {format_number(zero_products.iloc[0], 0)} γραμμές."
        )

    if transaction_dates:
        sold = units.gt(0).fillna(False) | sales.gt(0).fillna(False)
        measured = units.notna() | sales.notna()
        last_date = dates[measured].max()
        last_sales = dates[sold & known].groupby(labels).max().dropna()
        incomplete = (~measured | dates.isna()).groupby(labels).any()
        days_without_sales = (last_date - last_sales).dt.days
        inactive = days_without_sales.loc[days_without_sales.ge(90) & ~incomplete.reindex(last_sales.index)]
        if not inactive.empty:
            name = inactive.idxmax()
            start = last_sales[name].strftime("%d/%m/%Y")
            end = last_date.strftime("%d/%m/%Y")
            return (
                f"Βγάλε προσωρινά το «{name}» από τον κατάλογο αν ήταν διαθέσιμο στο διάστημα αυτό. "
                f"Η τελευταία καταγεγραμμένη πώλησή του ήταν στις {start}, "
                f"{format_number(inactive[name], 0)} ημέρες πριν από το τέλος του αρχείου ({end})."
            )

    zero_sales = (sales.eq(0).fillna(False) & ~units.gt(0).fillna(False)).groupby(labels).all()
    zero_revenue = labels[known & labels.isin(zero_sales[zero_sales].index)].value_counts()
    if not zero_revenue.empty:
        name = zero_revenue.index[0]
        return (
            f"Πάγωσε τη νέα παραγγελία για το «{name}» μέχρι να επιβεβαιώσεις πόσα τεμάχια πωλήθηκαν. "
            f"Έχει μηδενικά έσοδα στις {format_number(zero_revenue.iloc[0], 0)} γραμμές του αρχείου."
        )
    return None


def build_advice(data, product_column, product_summary, sales_column=None,
                 profit_column=None, quantity_column=None, date_column=None,
                 ranking_column=None, *, stock_column=None, catalog_product=False,
                 transaction_dates=False):
    if not product_column:
        return []

    advice = []
    labels = group_labels(data[product_column])
    ranked = product_summary.loc[product_summary["product"].ne("(κενό)")]
    sales = numeric_values(data, sales_column)
    units = numeric_values(data, quantity_column)
    profit = numeric_values(data, profit_column)
    profit_totals = profit.groupby(labels).sum(min_count=1).drop(index="(κενό)", errors="ignore")

    candidates = ranked.loc[ranked["value"].gt(0)]
    if profit_column:
        complete = profit.notna().groupby(labels).all()
        profitable = profit_totals.loc[profit_totals.gt(0) & complete]
        candidates = candidates.loc[candidates["product"].isin(profitable.index)]

    if not candidates.empty:
        leader = candidates.iloc[0]
        name = leader["product"]
        amount = format_number(leader["value"], 2 if ranking_column else 0)
        if ranking_column is None:
            advice.append(
                f"Κατέγραψε τα πωληθέντα τεμάχια για το «{name}» πριν αυξήσεις την παραγγελία. "
                f"Εμφανίζεται σε {amount} γραμμές στο αρχείο."
            )
        else:
            measure = {sales_column: "έσοδα", quantity_column: "ποσότητα", profit_column: "κέρδος"}[ranking_column]
            result = f"Κατέγραψε {measure} {amount}"
            if profit_column and ranking_column != profit_column:
                result += f" και κέρδος {format_number(profit_totals[name])}"
            if profit_column:
                action = f"Αύξησε τις πωλήσεις του «{name}» δίνοντάς του πιο εμφανή θέση στο ράφι ή στην ιστοσελίδα."
                follow_up = "Κράτησε την ίδια τιμή και σύγκρινε το κέρδος πριν και μετά την αλλαγή."
            else:
                action = f"Πρόβαλε το «{name}» σε πιο εμφανή θέση για 14 ημέρες."
                follow_up = f"Σύγκρινε τα {measure} με εκείνα των προηγούμενων 14 ημερών στην ίδια τιμή."
                if ranking_column == quantity_column:
                    follow_up = "Σύγκρινε την ποσότητα που πωλήθηκε με εκείνη των προηγούμενων 14 ημερών στην ίδια τιμή."
            advice.append(f"{action} {result}. {follow_up}")

    losses = profit_totals[profit_totals.lt(0)]
    if not losses.empty:
        name = losses.idxmin()
        rows = profit[labels.eq(name)].dropna()
        advice.append(
            f"Σταμάτησε την προώθηση του «{name}» μέχρι να διορθώσεις την τιμή ή το κόστος. "
            f"Η καταγεγραμμένη ζημιά του είναι {format_number(abs(losses[name]))} και "
            f"{int(rows.lt(0).sum())} από τις {len(rows)} γραμμές με στοιχεία κέρδους είναι ζημιογόνες."
        )

    if catalog_product and (sales_column or quantity_column):
        dates = pd.to_datetime(data[date_column], errors="coerce") if date_column else pd.Series(
            pd.NaT, index=data.index, dtype="datetime64[ns]"
        )
        recommendation = catalog_recommendation(
            labels, units, sales, numeric_values(data, stock_column), dates, transaction_dates
        )
        if recommendation:
            advice.append(recommendation)

    return advice
