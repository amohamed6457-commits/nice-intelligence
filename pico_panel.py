import pandas as pd

import pico_simulator as sim

CAVEAT = (
    "Assembled from what the agencies have demanded before, not a "
    "prediction of what they will demand. Validated by holding out 60 G-BA "
    "appraisals and predicting from the indication alone: the comparator "
    "G-BA actually set appeared in the top five 77% of the time "
    "(95% CI 65-86%). Half the misses were physician's-discretion "
    "comparators, which precedent cannot anticipate."
)

GAP_HELP = ("How often G-BA recorded no usable evidence in this category "
            "across the matched appraisals. A high figure is where "
            "real-world or PRO data is most often missing.")


def seed_from(results, query):
    drug = str((query or {}).get("drug") or "").strip()
    condition = str((query or {}).get("condition") or "").strip()
    if not drug and results is not None and len(results):
        for col in ("generic_name", "drug_name"):
            if col in results.columns:
                common = results[col].dropna().astype(str)
                if len(common):
                    drug = sim.molecule(common.iloc[0]) or ""
                    break
    if not condition and results is not None and len(results):
        if "indication" in results.columns:
            texts = results["indication"].dropna().astype(str)
            if len(texts):
                condition = texts.iloc[0][:140]
    return drug, condition


def _comparator_frame(rows, label):
    live = [r for r in rows if not r.get("self")]
    if not live:
        return None, 0
    frame = pd.DataFrame({
        label: [r["comparator"] for r in live],
        "Times": [r["n"] for r in live],
    })
    ignored = sum(r["n"] for r in rows if r.get("self"))
    return frame, ignored


def render(st, data, comparators, results=None, query=None, key="pico"):
    st.caption("What population, comparator and endpoints the three agencies "
               "have actually required in comparable cases.")

    drug_seed, condition_seed = seed_from(results, query)
    left, right = st.columns(2)
    drug = left.text_input("Molecule", value=drug_seed,
                           key=f"w_{key}_drug",
                           placeholder="e.g. pembrolizumab")
    condition = right.text_input("Indication", value=condition_seed,
                                 key=f"w_{key}_condition",
                                 placeholder="e.g. advanced renal cell carcinoma")

    if not (drug.strip() or condition.strip()):
        st.info("Enter a molecule or an indication. Your current search "
                "fills these in automatically when it can.")
        return

    try:
        report = sim.simulate(data, comparators, drug=drug.strip() or None,
                              indication=condition.strip() or None, top=8)
    except Exception as exc:
        st.warning(f"Could not build a PICO profile: {type(exc).__name__}")
        return

    counts = report["counts"]
    tiles = st.columns(4)
    tiles[0].metric("Mode", "Precedent" if report["mode"] == "precedent"
                    else "Analogue",
                    help="Precedent when this molecule has been appraised. "
                         "Analogue when it has not, matching on drug class "
                         "and indication text.")
    tiles[1].metric("G-BA subgroups", f"{counts['gba_subgroups']:,}")
    tiles[2].metric("NICE appraisals", f"{counts['nice_appraisals']:,}")
    tiles[3].metric("HAS appraisals", f"{counts['has_appraisals']:,}")
    if report.get("matched_on"):
        st.caption(f"Matched on {report['matched_on']}.")
    if report.get("has_matched_on"):
        st.caption(f"French appraisals reached by {report['has_matched_on']}.")

    if not any(counts.values()):
        st.info("No comparable appraisals found. Try a broader indication, "
                "or the molecule on its own.")
        st.caption(CAVEAT)
        return

    if report.get("population"):
        st.markdown("**P — populations G-BA has defined**")
        st.dataframe(
            pd.DataFrame({
                "Patient subgroup": [r["subgroup"] for r in report["population"]],
                "Times": [r["n"] for r in report["population"]],
            }),
            hide_index=True, width="stretch", height=200,
            column_config={"Patient subgroup":
                           st.column_config.TextColumn(width="large")})

    blocks = [("comparator_gba", "C — comparators G-BA demanded (zVT)",
               "Comparator"),
              ("comparator_has", "C — comparators named in HAS opinions",
               "Comparator"),
              ("comparator_nice", "C — comparators NICE recorded",
               "Comparator")]
    shown_any = False
    for field, title, label in blocks:
        rows = report.get(field)
        if not rows:
            continue
        frame, ignored = _comparator_frame(rows, label)
        if frame is None:
            continue
        shown_any = True
        st.markdown(f"**{title}**")
        st.dataframe(frame, hide_index=True, width="stretch",
                     column_config={label:
                                    st.column_config.TextColumn(width="large")})
        if ignored:
            st.caption(f"{ignored} dose or schedule arms of the molecule "
                       "itself were excluded.")
    if not shown_any:
        st.caption("No comparator was recorded for the matched appraisals.")

    if report.get("outcomes_gba"):
        st.markdown("**O — endpoint categories, and where the evidence ran out**")
        gaps = report["outcomes_gba"]
        st.dataframe(
            pd.DataFrame({
                "Category": [sim.CATEGORY_LABEL[c] for c in gaps],
                "No usable evidence": [
                    f"{v['no_usable']}/{v['rows']}" for v in gaps.values()],
                "Share": [v["share"] for v in gaps.values()],
            }),
            hide_index=True, width="stretch",
            column_config={"Share": st.column_config.ProgressColumn(
                "Share", min_value=0.0, max_value=1.0, format="%.0f%%",
                help=GAP_HELP)})

    verdicts = [("verdicts_gba", "G-BA added benefit"),
                ("verdicts_nice", "NICE decisions"),
                ("verdicts_has", "HAS ASMR")]
    live = [(f, t) for f, t in verdicts if report.get(f)]
    if live:
        st.markdown("**What happened in those appraisals**")
        for col, (field, title) in zip(st.columns(len(live)), live):
            col.caption(title)
            col.dataframe(
                pd.DataFrame({"Verdict": list(report[field].keys()),
                              "n": list(report[field].values())}),
                hide_index=True, width="stretch")

    st.caption(CAVEAT)
