import importlib.util
import os
import sys

import numpy as np
import matplotlib.pyplot as plt


TPATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../bin"))
sys.path.insert(0, TPATH)

import trim_lib as tlib
import profile_report as preport


# Load the sibling config module by path to keep different tests isolated.
config_path = os.path.join(os.path.dirname(__file__), "t_config.py")
config_spec = importlib.util.spec_from_file_location(f"{__name__}_config", config_path)
tc = importlib.util.module_from_spec(config_spec)
config_spec.loader.exec_module(tc)


def get_info():
   """Return metadata for the inter-arrival profile test."""

   return tc.read_t_config()["info"]


def run(profile_context, profile_report, level_name):
   """Profile inter-arrival gaps of each event pattern and find high-rate events.

   For every event pattern with at least ia_min_occurrences rows, the
   timestamps are sorted and the median gap between consecutive occurrences
   is taken. The rate 1 / max(median gap, ia_gap_floor) of all analyzed
   events is scored with tlib.clustering_outlier_score(). When the score is
   above ia_anom_cutoff_score and the outlier cluster has the higher rate,
   its events are reported as suspicious.
   """
   test_name = get_info()["name"]
   df = profile_context["df"]
   stage = profile_context["stage"]
   event_column_list = profile_context["event_column_list"]
   output_dir = profile_context["run_output_abs_path"]
   verb = profile_context["trim_verb"]
   config = tc.read_t_config(
      profile_context.get("parameter_overrides", {}).get(test_name))
   params = config["params"]
   timestamp_column = profile_context["timestamp_column"]

   test_result = preport.new_test_result(test_name, level_name, stage)

   if profile_context["fake_timestamp"]:
      tlib.vprint(verb, f"{stage} {test_name}: No timestamp column defined. No test", 1)
      test_result["status"] = "skipped"
      preport.add_warning(test_result, "No real timestamp column defined.")
      return test_result

   tlib.vprint(verb, f"{stage} {test_name}: Timestamp column: {timestamp_column}", 1)

   event_df = df[event_column_list + [timestamp_column]].sort_values(
      event_column_list + [timestamp_column])
   # dropna=False: an empty field is part of the event pattern, as in the time tests.
   gaps = event_df.groupby(event_column_list, dropna=False)[timestamp_column].diff()
   inter_arrival_df = (event_df
      .assign(Gap=gaps)
      .groupby(event_column_list, dropna=False)
      .agg(Occurrences=(timestamp_column, "size"), MedianGap=("Gap", "median"))
      .reset_index()
   )
   inter_arrival_df = inter_arrival_df[
      inter_arrival_df["Occurrences"] >= params["ia_min_occurrences"]
   ].copy()
   inter_arrival_df["Rate"] = 1.0 / np.maximum(inter_arrival_df["MedianGap"],
                                               params["ia_gap_floor"])
   inter_arrival_df = inter_arrival_df.sort_values(by="Rate", ascending=False)
   outlier_score = 0.0
   small_cluster = []
   small_centroid = 0.0
   large_centroid = 0.0

   preport.add_metric(test_result, "analyzed_event_count", len(inter_arrival_df))

   if len(inter_arrival_df) < 3:
      tlib.vprint(verb,
          f"{stage} {test_name}: Not enough repeated events for inter-arrival analysis.", 1)
      tlib.vprint(verb, f"{stage} {test_name}: outlier_score = 0.0", 1)
      test_result["status"] = "skipped"
      preport.add_warning(test_result,
                          "Not enough repeated events for inter-arrival analysis.")
      return test_result

   outlier_score, small_cluster, small_centroid, large_centroid, labels = \
               tlib.clustering_outlier_score(inter_arrival_df["Rate"].tolist())
   preport.add_metric(test_result, "anomaly_score", outlier_score)
   preport.add_metric(test_result, "min_median_gap",
                      float(inter_arrival_df["MedianGap"].min()))
   preport.add_feature(test_result, "clustering", {
      "method": "kmeans_2",
      "outlier_cluster": small_cluster,
      "outlier_centroid": small_centroid,
      "baseline_centroid": large_centroid
   })

   # All rates equal: the analysis is complete and there is no outlier.
   if len(small_cluster) == 0:
      tlib.vprint(verb, f"{stage} {test_name}: No clustering found", 1)
      tlib.vprint(verb, f"{stage} {test_name}: outlier_score = 0.0", 1)
      preport.add_warning(test_result, "All rates are equal; no outlier cluster.")

   # Only a minority of events repeating faster than the rest is a flood signal.
   is_anomalous = (outlier_score > params["ia_anom_cutoff_score"] and
                   small_centroid > large_centroid)
   suspicious_event_df = inter_arrival_df[
      inter_arrival_df["Rate"].isin(small_cluster)
   ]
   if is_anomalous:
      for _, row in suspicious_event_df.iterrows():
         values = {col: row[col] for col in event_column_list}
         preport.add_suspicious_unit(
            test_result,
            "event",
            suspicion_measure={
               "metric": "median_gap",
               "value": float(row["MedianGap"])
            },
            values=values,
            occurrences=int(row["Occurrences"])
         )

   plt.scatter(inter_arrival_df["Occurrences"],
               np.maximum(inter_arrival_df["MedianGap"], params["ia_gap_floor"]),
               color="black", marker="o", alpha=0.5)
   plt.xlabel("occurrences")
   plt.ylabel(f"{stage} median inter-arrival gap")
   plt.xscale("log")
   plt.yscale("log")
   if is_anomalous:
      plt.title((f"{test_name} anomaly score = {outlier_score:.1f}, "
                 f"{len(suspicious_event_df)} events, "
                 f"{small_centroid:.3g} avg rate"), fontsize=10)
   else:
      plt.title(f"{test_name} anomaly score = {outlier_score:.1f}", fontsize=10)

   plot_path = f"{output_dir}/profile_{test_name}_{stage}.png"
   csv_path = f"{output_dir}/profile_{test_name}_{stage}.csv"
   plt.savefig(plot_path, dpi=300, bbox_inches="tight")

   if verb > 1:
      plt.show()
   plt.close()

   tlib.r_df_to_csv(inter_arrival_df, csv_path)

   preport.add_table(test_result, "inter_arrival_df", inter_arrival_df)
   preport.add_table(test_result, "suspicious_event_df", suspicious_event_df)
   preport.add_artifact(test_result, "plot", test_name, plot_path)
   preport.add_artifact(test_result, "csv", test_name, csv_path)

   tlib.vprint(verb, f"{inter_arrival_df}", 3)
   return test_result
