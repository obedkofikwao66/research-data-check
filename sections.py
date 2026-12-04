import math

import pandas as pd

from charts import bar_png, grouped_bar_png, pie_png, pyramid_png
from findings import (
    describe_categories,
    describe_cleaning,
    describe_cross,
    describe_distribution,
    describe_group_stats,
    describe_number,
    describe_pyramid,
    describe_test,
    num,
    pct,
)
from stat_tests import run_test, show_p


def make_groups(values, width, start):
    if start is None:
        start = (values.min() // width) * width
    count = int((values.max() - start) // width) + 1
    if count < 1:
        return None
    edges = [start + i * width for i in range(count + 1)]
    whole = all(float(e).is_integer() for e in edges) and bool((values % 1 == 0).all())
    labels = []
    for i in range(count):
        low_edge = edges[i]
        high_edge = edges[i + 1]
        if whole:
            last = int(high_edge) - 1
            if last == int(low_edge):
                labels.append(str(int(low_edge)))
            else:
                labels.append(f"{int(low_edge)}-{last}")
        else:
            labels.append(f"{low_edge:g} to under {high_edge:g}")
    return pd.cut(values, bins=edges, right=False, labels=labels)


def auto_width(values):
    spread = values.max() - values.min()
    raw = spread / 8 if spread > 0 else 1
    magnitude = 10 ** math.floor(math.log10(raw))
    whole = bool((values % 1 == 0).all())
    for step in (1, 2, 2.5, 5, 10):
        width = step * magnitude
        if width >= raw and (not whole or float(width).is_integer()):
            break
    return width


def labelled(clean, column, number_columns, group_settings):
    if column not in number_columns:
        return clean[column]
    values = clean[column].dropna()
    if len(values) == 0:
        return None
    width, start = group_settings.get(column, (auto_width(values), None))
    return make_groups(values, width, start)


def overview_blocks(rows, columns_used, decisions, open_count, log):
    blocks = [
        ("h1", "Data and cleaning"),
        ("finding", describe_cleaning(rows, columns_used, decisions, open_count)),
        ("h2", "Cleaning log"),
    ]
    if log:
        for entry in log:
            blocks.append(("text", entry))
    else:
        blocks.append(("text", "No changes were made to the data."))
    return blocks


def number_blocks(clean, number_columns, group_settings, plain=True):
    if not number_columns:
        return []
    numbers = clean[number_columns]
    summary = pd.DataFrame({
        "answered": numbers.count(),
        "missing": numbers.isna().sum(),
        "mean": numbers.mean().round(2),
        "median": numbers.median().round(2),
        "std dev": numbers.std().round(2),
        "min": numbers.min(),
        "max": numbers.max(),
    })
    shown = summary.rename(columns={
        "mean": "average",
        "median": "middle value",
        "std dev": "spread (std dev)",
        "min": "smallest",
        "max": "largest",
    })
    shown.index.name = "column"
    blocks = [
        ("h1", "Number columns"),
        ("table", "Number columns at a glance: answers, average, middle value, spread, smallest and largest", shown),
    ]
    for column in number_columns:
        inner = [("finding", describe_number(column, len(clean), summary.loc[column], plain=plain))]
        values = clean[column].dropna()
        if len(values) > 0:
            width, start = group_settings.get(column, (auto_width(values), None))
            groups = make_groups(values, width, start)
            if groups is None:
                inner.append(("warning", f"The first group for {column} starts above every value. Lower the start."))
            else:
                outside = int(groups.isna().sum())
                if outside:
                    inner.append(("warning", f"{outside} values fall below the first group and are not shown."))
                counts = groups.value_counts(sort=False)
                counts.index = counts.index.astype(str)
                percent = (counts / counts.sum() * 100).round(1)
                dist = pd.DataFrame({"respondents": counts, "% of respondents": percent})
                dist.index.name = "group"
                inner.append(("table", f"How many respondents fall in each {column} group", dist))
                inner.append((
                    "image",
                    f"Chart: respondents in each {column} group",
                    bar_png(list(counts.index), list(counts.values), f"Respondents in each {column} group"),
                ))
                inner.append(("finding", describe_distribution(column, counts, plain=plain)))
        blocks.append(("group", f"{column}: groups, chart and what it means", inner))
    return blocks


def category_blocks(clean, category_columns, plain=True):
    blocks = []
    for column in category_columns:
        counts = clean[column].value_counts()
        if len(counts) == 0:
            continue
        answered = int(clean[column].count())
        inner = []
        if len(counts) > 10:
            inner.append(("note", f"Showing the 10 most common of {len(counts)} different answers."))
            counts = counts.head(10)
        percent = (counts / answered * 100).round(1)
        table = pd.DataFrame({"respondents": counts, "% of respondents": percent})
        table.index = table.index.astype(str)
        table.index.name = column
        inner.append(("table", f"How many respondents gave each answer for {column}", table))
        labels = list(table.index)
        values = list(counts.values)
        if len(counts) == 2:
            png = pie_png(labels, values, f"Answers for {column}")
        else:
            png = bar_png(labels, values, f"Answers for {column}")
        inner.append(("image", f"Chart: answers for {column}", png))
        inner.append(("finding", describe_categories(column, counts, answered, plain=plain)))
        blocks.append(("group", f"{column}: answers, chart and what it means", inner))
    if blocks:
        blocks.insert(0, ("h1", "Category columns"))
    return blocks


def prepare_comparison(clean, first, split, number_columns, group_settings):
    a = labelled(clean, first, number_columns, group_settings)
    b = labelled(clean, split, number_columns, group_settings)
    if a is None or b is None:
        return None, "One of the chosen columns has no answers, or its groups start above every value."
    data = pd.DataFrame({"a": a, "b": b}).dropna()
    for name, column in (("a", first), ("b", split)):
        if column not in number_columns:
            top = data[name].value_counts().head(10).index
            data = data[data[name].isin(top)]
    if data.empty:
        return None, "No rows have answers for both columns."
    return data, None


def comparison_blocks(clean, data, first, split, number_columns, plain=True):
    table = pd.crosstab(data["a"], data["b"])
    if isinstance(data["a"].dtype, pd.CategoricalDtype):
        table = table.reindex(list(data["a"].cat.categories), fill_value=0)
    if isinstance(data["b"].dtype, pd.CategoricalDtype):
        table = table.reindex(columns=list(data["b"].cat.categories), fill_value=0)
    table.index = table.index.astype(str)
    table.columns = table.columns.astype(str)
    table.index.name = first
    table.columns.name = split
    totals = table.sum(axis=1).replace(0, float("nan"))
    percent = table.div(totals, axis=0).mul(100).round(1).fillna(0)
    blocks = [
        ("h1", f"Comparison: {first} by {split}"),
        ("table", f"Number of respondents in each {first} group, by {split}", table),
        ("table", f"Share of each {first} group by {split} (each row adds up to 100 percent)", percent),
        ("finding", describe_cross(first, split, table, plain=plain)),
    ]
    if first in number_columns and len(table.columns) == 2:
        blocks.append((
            "image",
            f"Chart: {first} by {split} (population pyramid)",
            pyramid_png(table, f"Pyramid of {first} by {split}"),
        ))
        blocks.append(("finding", describe_pyramid(first, table, plain=plain)))
    else:
        blocks.append(("image", f"Chart: {first} by {split}", grouped_bar_png(table, f"{first} by {split}")))
    if first in number_columns:
        outcome, grouping_name, grouping = first, split, data["b"]
    elif split in number_columns:
        outcome, grouping_name, grouping = split, first, data["a"]
    else:
        outcome = None
    if outcome is not None:
        stats = clean.loc[data.index].groupby(grouping, observed=True)[outcome].agg(["count", "mean", "median", "std"]).round(2)
        stats.index = stats.index.astype(str)
        stats.index.name = grouping_name
        shown = stats.rename(columns={
            "count": "respondents",
            "mean": "average",
            "median": "middle value",
            "std": "spread (std dev)",
        })
        blocks.append(("table", f"Average {outcome} in each {grouping_name} group", shown))
        blocks.append(("finding", describe_group_stats(outcome, grouping_name, stats, plain=plain)))
    result = run_test(clean, data, first, split, number_columns)
    blocks.append(("h2", "Statistical test" if not plain else "Pattern check"))
    if result is None:
        blocks.append(("text", "There is not enough data or variation in these groups to run a test."))
    else:
        if not plain:
            blocks.append(("note", result["text"]))
        blocks.append(("finding", describe_test(result, plain=plain)))
        for note in result["notes"]:
            blocks.append(("warning", note))
        if plain:
            blocks.append((
                "note",
                "This check looks at whether a pattern in your sample is likely beyond chance. "
                "A pattern in a sample does not show that one column causes another.",
            ))
        else:
            blocks.append((
                "note",
                "The p-value is the chance of seeing a pattern at least this strong if there were no real difference. "
                "Below 0.05 is the usual cut-off for significance. A significant result shows a pattern in this sample. "
                "It does not show that one column causes the other.",
            ))
    return blocks, result


def key_finding_lines(clean, number_columns, category_columns, decisions, open_count, result, plain=True):
    lines = []
    text = f"The file has {len(clean)} respondents."
    if decisions or open_count:
        text += f" {len(decisions)} data problems were reviewed"
        text += f" and {open_count} are still open." if open_count else "."
    lines.append(text)
    for column in number_columns[:4]:
        values = clean[column].dropna()
        if len(values):
            lines.append(
                f"{column}: the average is {num(values.mean())}, "
                f"with answers from {num(values.min())} to {num(values.max())} ({len(values)} answered)."
            )
    for column in category_columns[:4]:
        counts = clean[column].value_counts()
        answered = int(clean[column].count())
        if len(counts) == 0 or answered == 0:
            continue
        if len(counts) == 2:
            lines.append(
                f"{column}: {counts.index[0]} {pct(counts.iloc[0], answered)} percent "
                f"and {counts.index[1]} {pct(counts.iloc[1], answered)} percent."
            )
        else:
            lines.append(f"{column}: the most common answer is {counts.index[0]} ({pct(counts.iloc[0], answered)} percent).")
    extra = max(len(number_columns) - 4, 0) + max(len(category_columns) - 4, 0)
    if extra:
        lines.append(f"{extra} more columns are summarised in the other sections.")
    if result:
        first, split = result["first"], result["split"]
        kind = result["kind"]
        if plain:
            what = {
                "ttest": "the average difference between the groups",
                "anova": "the average difference across the groups",
                "correlation": "the link between the two columns",
                "chisquare": "the link between the two columns",
            }[kind]
            if result["p"] < 0.05:
                lines.append(f"Comparison of {first} by {split}: {what} is probably real in this sample, not just chance.")
            else:
                lines.append(f"Comparison of {first} by {split}: no clear difference or link is shown in this sample.")
        else:
            what = {
                "ttest": "the difference between the groups",
                "anova": "the difference between the groups",
                "correlation": "the relationship",
                "chisquare": "the association",
            }[kind]
            verdict = "is statistically significant" if result["p"] < 0.05 else "is not statistically significant"
            lines.append(f"Comparison of {first} by {split}: {what} {verdict} ({show_p(result['p'])}).")
    return lines


def collect_text(blocks):
    lines = []

    def walk(items):
        for block in items:
            kind = block[0]
            if kind in ("h1", "h2", "h3"):
                lines.append("")
                lines.append(block[1])
            elif kind == "group":
                lines.append("")
                lines.append(block[1])
                walk(block[2])
            elif kind in ("finding", "bullet", "warning", "text", "note"):
                lines.append(block[1])

    walk(blocks)
    return "\n".join(lines).strip()