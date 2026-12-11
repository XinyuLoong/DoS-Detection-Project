"""Background sampling preserves original rows, including timestamps."""

from .g_config import read_g_config


def get_info():
    return read_g_config()["info"]


def select_events(context, params):
    return {"events": context["available_events"].copy(), "metadata": {}}


def run(context, params, selected_events):
    reference_df = context["reference_df"]
    if not params["replace"] and params["n_rows"] > len(reference_df):
        raise ValueError(f"n_rows {params['n_rows']} exceeds the {len(reference_df)} "
                         "reference rows; sampling without replacement needs n_rows <= that")
    data = reference_df.sample(
        n=params["n_rows"], replace=params["replace"], random_state=context["rng"]
    ).reset_index(drop=True)
    sampling = "with_replacement" if params["replace"] else "without_replacement"
    return {"data": data, "metadata": {"sampling": sampling}, "warnings": []}
