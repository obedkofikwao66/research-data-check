import pandas as pd
import streamlit as st
from checks import find_problems, describe, apply_decisions
from findings import build_ai_prompt
from sections import (
    overview_blocks,
    number_blocks,
    category_blocks,
    prepare_comparison,
    comparison_blocks,
    key_finding_lines,
    collect_text,
)
from word_export import build_docx

st.title("Research Data Check")
st.caption("Upload your responses, check the data, and get charts with plain explanations.")

uploaded = st.file_uploader("Upload your responses (CSV file)", type="csv")

if "decisions" not in st.session_state:
    st.session_state.decisions = []


def tidy(x):
    return int(x) if float(x).is_integer() else x


def guess_type(df, column):
    name = column.lower()
    if name in ("id", "no", "serial", "index") or name.endswith("_id"):
        return "Ignore"
    if column not in df.select_dtypes("number").columns:
        return "Category"
    if df[column].nunique() <= 2:
        return "Category"
    return "Number"


def safe(text):
    return str(text).replace("$", "\\$")


def render(blocks):
    for block in blocks:
        kind = block[0]
        if kind == "h1":
            st.subheader(safe(block[1]))
        elif kind == "h2":
            st.markdown("#### " + safe(block[1]))
        elif kind == "h3":
            st.markdown("**" + safe(block[1]) + "**")
        elif kind == "text":
            st.write(safe(block[1]))
        elif kind == "finding":
            st.info(safe(block[1]))
        elif kind == "bullet":
            st.markdown("- " + safe(block[1]))
        elif kind == "warning":
            st.warning(safe(block[1]))
        elif kind == "note":
            st.caption(safe(block[1]))
        elif kind == "table":
            st.markdown("**" + safe(block[1]) + "**")
            st.dataframe(block[2])
        elif kind == "image":
            if block[2]:
                st.markdown("**" + safe(block[1]) + "**")
                st.image(block[2])
        elif kind == "group":
            with st.expander(safe(block[1])):
                render(block[2])


if uploaded is None:
    st.info("Upload a CSV file to begin.")
else:
    if st.session_state.get("file_name") != uploaded.name:
        st.session_state.decisions = []
        st.session_state.file_name = uploaded.name

    df = pd.read_csv(uploaded)
    decisions = st.session_state.decisions
    numeric_dtype = df.select_dtypes("number").columns.tolist()

    plain_mode = st.toggle(
        "Use plain language (off for technical statistics wording)",
        value=True,
        key="plain_mode",
    )

    tab_check, tab_summary, tab_compare, tab_report = st.tabs(
        ["1. Check data", "2. Summary", "3. Compare", "4. Report"]
    )

    with tab_check:
        st.subheader("Column types")
        st.write("Check how each column should be treated, and change any that are wrong.")
        types = {}
        with st.expander("Show column types", expanded=True):
            for column in df.columns:
                if column in numeric_dtype:
                    options = ["Number", "Category", "Ignore"]
                else:
                    options = ["Category", "Ignore"]
                default = guess_type(df, column)
                types[column] = st.selectbox(column, options, index=options.index(default), key="type_" + column)

        number_columns = [c for c in df.columns if types[c] == "Number"]
        category_columns = [c for c in df.columns if types[c] == "Category"]
        checked = df[[c for c in df.columns if types[c] != "Ignore"]]

        st.subheader("Allowed ranges (optional)")
        st.write("For any number column, type the lowest and highest allowed value to check it.")
        rules = {}
        for column in number_columns:
            left, right = st.columns(2)
            low = left.number_input(f"{column}: lowest allowed", value=None, key="low_" + column)
            high = right.number_input(f"{column}: highest allowed", value=None, key="high_" + column)
            if low is not None and high is not None:
                rules[column] = (tidy(low), tidy(high))

        st.subheader("Groups for number columns (optional)")
        st.write("To group a number column, type the group width, such as 10 for 0-9, 10-19. Leave empty for automatic whole-number groups.")
        group_settings = {}
        for column in number_columns:
            left, right = st.columns(2)
            width = left.number_input(f"{column}: group width", value=None, min_value=0.0, key="width_" + column)
            start = right.number_input(f"{column}: first group starts at", value=None, key="start_" + column)
            if width:
                group_settings[column] = (width, start)

        problems = find_problems(checked, rules)
        decided = [(d["row"], d["column"]) for d in decisions]
        open_problems = [p for p in problems if (p["row"], p["column"]) not in decided]

        st.subheader("Problems to review")
        if not open_problems:
            st.success("All problems have been reviewed.")
        else:
            st.write(f"{len(open_problems)} problems open. Showing the first 20.")

        for p in open_problems[:20]:
            issue = describe(p, rules)
            key = f"{p['row']}_{p['column']}"
            with st.container(border=True):
                st.write(f"Row {p['row'] + 1}, {p['column']}: {issue}")
                bounds = rules.get(p["column"])
                min_v = float(bounds[0]) if bounds else None
                max_v = float(bounds[1]) if bounds else None
                if p["column"] in numeric_dtype:
                    value = st.number_input("Correct value", value=None, min_value=min_v, max_value=max_v, key="value_" + key)
                else:
                    value = st.text_input("Correct value", key="value_" + key) or None
                fix, exclude, keep = st.columns(3)
                if fix.button("Fix", key="fix_" + key):
                    if value is None:
                        st.error("Type the correct value first.")
                    else:
                        decisions.append({"row": p["row"], "column": p["column"], "issue": issue, "action": "fix", "value": value})
                        st.rerun()
                if exclude.button("Exclude", key="exclude_" + key):
                    decisions.append({"row": p["row"], "column": p["column"], "issue": issue, "action": "exclude"})
                    st.rerun()
                if keep.button("Keep", key="keep_" + key):
                    decisions.append({"row": p["row"], "column": p["column"], "issue": issue, "action": "keep"})
                    st.rerun()

        clean, log = apply_decisions(df, decisions)

        st.subheader("Cleaning log")
        if not log:
            st.write("No decisions yet.")
        for entry in log:
            st.write(entry)
        if decisions and st.button("Undo last decision"):
            decisions.pop()
            st.rerun()
        st.download_button("Download cleaning log", "\n".join(log), file_name="cleaning_log.txt")

    comparison, result = [], None
    with tab_compare:
        st.subheader("Compare two columns")
        st.write("Pick two columns to compare, for example age and gender.")
        options = number_columns + category_columns
        if len(options) < 2:
            st.info("You need at least two columns to compare.")
        else:
            first = st.selectbox("Column to analyse", options, key="cmp_first")
            split_options = [c for c in options if c != first]
            split = st.selectbox("Split by", split_options, key="cmp_split")
            data, problem = prepare_comparison(clean, first, split, number_columns, group_settings)
            if problem:
                st.warning(problem)
            else:
                comparison, result = comparison_blocks(clean, data, first, split, number_columns, plain=plain_mode)
                render(comparison)

    key_lines = key_finding_lines(
        clean, number_columns, category_columns, decisions, len(open_problems), result, plain=plain_mode
    )
    all_sections = {
        "Key findings": [("h1", "Key findings")] + [("bullet", line) for line in key_lines],
        "Data and cleaning": overview_blocks(len(clean), len(number_columns) + len(category_columns), decisions, len(open_problems), log),
        "Number columns": number_blocks(clean, number_columns, group_settings, plain=plain_mode),
        "Category columns": category_blocks(clean, category_columns, plain=plain_mode),
        "Comparison": comparison,
    }
    section_names = list(all_sections.keys())

    with tab_summary:
        st.subheader("Summary")
        st.write("Choose what you want to see. Open a column's box to see its table, chart and explanation.")
        screen_names = [name for name in section_names if name != "Comparison"]
        show = st.multiselect("What do you want to see?", screen_names, default=screen_names, key="show_sections")
        for name in show:
            if all_sections[name]:
                render(all_sections[name])
        if comparison:
            st.caption("Your comparison is in the tab 3. Compare.")

    with tab_report:
        st.subheader("Word report")
        st.write("Choose what goes into the report, then download it as an editable Word document.")
        include = st.multiselect("Sections to include", section_names, default=section_names, key="include_sections")
        topic = st.text_input("Research topic (optional)", key="topic")
        chosen = []
        for name in section_names:
            if name in include and all_sections[name]:
                chosen += all_sections[name]
        text_version = collect_text(chosen)
        reading_note = (
            "The findings are written from the numbers in the tables. Groups with fewer than 30 answers give uncertain results. "
            "A pattern in a sample does not show that one column causes another. Every change made to the data is listed in the cleaning log."
            if plain_mode
            else "The findings are written from the numbers in the tables. A p-value below 0.05 is the usual cut-off for statistical significance, and the effect size shows how large a pattern is. Groups with fewer than 30 answers give uncertain results. A pattern in a sample does not show that one column causes another. Every change made to the data is listed in the cleaning log."
        )
        chosen_with_note = chosen + [
            ("h1", "How to read this report"),
            ("text", reading_note),
        ]
        st.download_button(
            "Download Word report",
            build_docx("Research Data Report", topic, chosen_with_note),
            file_name="research_report.docx",
            mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        st.subheader("Findings as text")
        st.text_area("Copy these findings into your own document", text_version, height=300)
        st.subheader("Prepare for AI")
        st.write("Copy the text below into an AI chat to get findings and implications based only on your numbers.")
        st.code(build_ai_prompt(topic, text_version, log), language=None)