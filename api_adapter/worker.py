"""Execute Streamlit's workflows serially in a private process."""


def execute(mode, provider, model, text, other, language, high):
    import streamlit as st

    from src.classification import get_classifier
    from src.graph import workflow
    from src.segmentation import segment_into_clauses
    from src.utils.config import check_api_connection

    def classify(raw):
        clauses = segment_into_clauses(raw)
        predictions = (
            get_classifier().classify_batch([c["text"] for c in clauses])
            if clauses
            else []
        )
        return [
            {
                **c,
                **{k: p[k] for k in ("type", "risk_level", "risk_score", "confidence")},
            }
            for c, p in zip(clauses, predictions)
        ]

    st.session_state.selected_llm_provider = provider
    st.session_state.selected_llm_model = model
    try:
        if mode == "connect":
            return {"connected": check_api_connection()[0]}
        if mode == "research":
            return workflow.run_case_research(text)
        if mode == "compare":
            from src.chains.compare_chain import overall_comparison_summary
            from src.comparison import calculate_risk_delta, segment_and_align

            changes = segment_and_align(text, other)
            delta = calculate_risk_delta(classify(text), classify(other))
            return {
                "changes": changes,
                "risk_delta": delta,
                "summary": overall_comparison_summary(changes, delta),
            }
        if mode == "clauses":
            from src.chains.clause_chain import simplify_clauses_batch

            return {
                "clauses": simplify_clauses_batch(
                    [
                        c
                        for c in classify(text)
                        if not high or c["risk_level"] == "High"
                    ],
                    max_clauses=15,
                )
            }
        if mode == "ask":
            state = workflow.ingest_node({"input_data": text, "input_type": "text"})
            if state.get("error"):
                return state
            return {"answer": workflow.run_qa(other)}
        result = workflow.run_full_analysis(text, "text", output_language=language)
        if result.get("is_legal"):
            result["clauses"] = classify(result["raw_text"])
        return result
    finally:
        workflow.reset_retriever()
        st.session_state.clear()
