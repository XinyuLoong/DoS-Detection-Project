import importlib.util
import os
import sys

import pandas as pd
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
   """Return metadata for the event uniqueness profile test."""

   return tc.read_t_config()["info"]


def run(profile_context, profile_report, level_name):
   """Profile event occurrence counts and find high-repeat event patterns."""
   test_name = get_info()["name"]
   df = profile_context["df"]
   stage = profile_context["stage"]
   event_column_list = profile_context["event_column_list"]
   output_dir = profile_context["run_output_abs_path"]
   verb = profile_context["trim_verb"]
   config = tc.read_t_config(
      profile_context.get("parameter_overrides", {}).get(test_name))
   params = config["params"]

   test_result = preport.new_test_result(test_name, level_name, stage)
   tlib.vprint(verb, f"{stage} {test_name}:", 1)

   # dropna=False: an empty field is part of the event pattern, as in the time tests.
   repetition_counts = df.groupby(event_column_list, dropna=False).size()
   repetition_counts_max = max(repetition_counts.tolist())
   outlier_score = 0.0
   small_cluster = []
   small_centroid = 0.0
   large_centroid = 0.0

   if repetition_counts_max > 1:
      outlier_score, small_cluster, small_centroid, large_centroid, labels = \
                  tlib.clustering_outlier_score(repetition_counts.tolist())

   preport.add_metric(test_result, "anomaly_score", outlier_score)
   preport.add_metric(test_result, "max_occurrences", repetition_counts_max)
   preport.add_metric(test_result, "unique_event_count", len(repetition_counts))
   preport.add_feature(test_result, "clustering", {
      "method": "kmeans_2",
      "outlier_cluster": small_cluster,
      "outlier_centroid": small_centroid,
      "baseline_centroid": large_centroid
   })

   # All counts equal: the analysis is complete and there is no outlier.
   if len(small_cluster) == 0:
      tlib.vprint(verb, f"{stage} {test_name}: No clustering found", 1)
      tlib.vprint(verb, f"{stage} {test_name}: outlier_score = 0.0", 1)
      preport.add_warning(test_result,
                          "All occurrence counts are equal; no outlier cluster.")

   event_uniqueness_df = pd.DataFrame({
        'Events': repetition_counts.value_counts().values,
        'Occurrences': repetition_counts.value_counts().index,
   }).sort_values(by='Occurrences')

   # Only a minority of events repeating more than the rest is a flood signal.
   is_anomalous = (outlier_score > params["eu_anom_cutoff_score"] and
                   small_centroid > large_centroid)
   event_counts_df = repetition_counts.reset_index(name="Occurrences")
   suspicious_event_df = event_counts_df[
      event_counts_df["Occurrences"].isin(small_cluster)
   ]
   if is_anomalous:
      for _, row in suspicious_event_df.iterrows():
         values = {col: row[col] for col in event_column_list}
         preport.add_suspicious_unit(
            test_result,
            "event",
            suspicion_measure={
               "metric": "occurrences",
               "value": float(row["Occurrences"])
            },
            values=values,
            occurrences=int(row["Occurrences"])
         )

   plt.scatter(event_uniqueness_df['Occurrences'], event_uniqueness_df['Events'],
               color='black', marker='o', alpha=0.5)
   plt.xlabel("occurrences")
   plt.ylabel(f"{stage} events")
   plt.xscale('log')
   plt.yscale('log')
   if is_anomalous:
      plt.title((f"{test_name} anomaly score = {outlier_score:.1f}, "
                 f"{len(small_cluster)} events, "
                 f"{small_centroid:.0f} avg occurrences"), fontsize=10)
   else:
      plt.title(f"{test_name} anomaly score = {outlier_score:.1f}", fontsize=10)

   plot_path = f"{output_dir}/profile_{test_name}_{stage}.png"
   csv_path = f"{output_dir}/profile_{test_name}_{stage}.csv"
   plt.savefig(plot_path, dpi=300, bbox_inches='tight')

   if verb > 1:
      plt.show()
   plt.close()

   tlib.r_df_to_csv(event_uniqueness_df, csv_path)

   preport.add_table(test_result, "event_uniqueness_df", event_uniqueness_df)
   preport.add_table(test_result, "suspicious_event_df", suspicious_event_df)
   preport.add_artifact(test_result, "plot", test_name, plot_path)
   preport.add_artifact(test_result, "csv", test_name, csv_path)

   tlib.vprint(verb, f"{event_uniqueness_df}", 3)
   return test_result
