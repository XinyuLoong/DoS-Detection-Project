import importlib.util
import os
import sys

import pandas as pd
import seaborn as sns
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
   """Return metadata for the time distribution profile test."""

   return tc.read_t_config()["info"]


def run(profile_context, profile_report, level_name):
   """Profile timestamp density and find suspicious time windows."""
   test_name = get_info()["name"]
   df = profile_context["df"]
   stage = profile_context["stage"]
   output_dir = profile_context["run_output_abs_path"]
   verb = profile_context["trim_verb"]
   config = tc.read_t_config(
      profile_context.get("parameter_overrides", {}).get(test_name))
   params = config["params"]
   event_column_list = profile_context["event_column_list"]
   timestamp_column = profile_context["timestamp_column"]

   test_result = preport.new_test_result(test_name, level_name, stage)

   if profile_context["fake_timestamp"]:
      tlib.vprint(verb, f"{stage} {test_name}: No timestamp column defined. No test", 1)
      test_result["status"] = "skipped"
      preport.add_warning(test_result, "No real timestamp column defined.")
      return test_result

   tlib.vprint(verb, f"{stage} {test_name}: Timestamp column: {timestamp_column}", 1)

   min_val = df[timestamp_column].min()
   max_val = df[timestamp_column].max()
   outlier_score = 0.0
   small_cluster = []
   small_centroid = 0.0
   large_centroid = 0.0

   if min_val == max_val:
      tlib.vprint(verb, f"{stage} {test_name}: All timestamps are equal. No test", 1)
      test_result["status"] = "skipped"
      preport.add_warning(test_result, "All timestamps are equal.")
      return test_result

   timebin, bin_edges, bin_counts = tlib.make_time_bins(
      df[timestamp_column], params["time_bin"])
   bin_start_time_list = bin_edges[:-1]
   time_dist_df = pd.DataFrame({
      "BinStart": bin_start_time_list,
      "Rows": bin_counts
   })

   preport.add_feature(test_result, "time_bin", timebin)
   preport.add_feature(test_result, "bin_counts", list(bin_counts))
   preport.add_feature(test_result, "bin_edges", list(bin_edges))

   if len(bin_counts) < 3:
      tlib.vprint(verb,
          f"{stage} {test_name}: Not enough data for time distribution anomaly analysis.", 1)
      tlib.vprint(verb, f"{stage} {test_name}: outlier_score = 0.0", 1)
      test_result["status"] = "skipped"
      preport.add_warning(test_result, "Not enough time bins for anomaly analysis.")
      return test_result

   outlier_score, small_cluster, small_centroid, large_centroid, labels = \
                         tlib.clustering_outlier_score(bin_counts.tolist())
   preport.add_metric(test_result, "anomaly_score", outlier_score)
   preport.add_feature(test_result, "clustering", {
      "method": "kmeans_2",
      "outlier_cluster": small_cluster,
      "outlier_centroid": small_centroid,
      "baseline_centroid": large_centroid
   })

   # All bin counts equal: the analysis is complete and there is no outlier.
   if len(small_cluster) == 0:
      tlib.vprint(verb, f"{stage} {test_name}: No clustering found", 1)
      tlib.vprint(verb, f"{stage} {test_name}: outlier_score = 0.0", 1)
      preport.add_warning(test_result, "All bin counts are equal; no outlier cluster.")

   # Only a minority of bins busier than the rest is a flood signal.
   is_anomalous = (outlier_score > params["td_anom_cutoff_score"] and
                   small_centroid > large_centroid)
   flood_time_limits = []
   flood_time_dates = []
   window_rows = []
   if is_anomalous:
      flood_time_limits = tlib.outlier_time_windows(
         bin_start_time_list, labels, timebin)
      flood_time_dates = tlib.epoch_to_datetime(flood_time_limits)
      tlib.vprint(verb, f"{stage} {test_name}: Flood time limits:", 1)
      tlib.vprint(verb, f"{list(flood_time_limits)}", 1)
      tlib.vprint(verb, f"{stage} {test_name}: Flood time limit dates:", 1)
      tlib.vprint(verb, f"{flood_time_dates}", 1)

      for i in range(0, len(flood_time_limits), 2):
         if i + 1 >= len(flood_time_limits):
            break
         start_time = flood_time_limits[i]
         end_time = flood_time_limits[i + 1]
         window_df = df[
            (df[timestamp_column] >= start_time) &
            (df[timestamp_column] < end_time)
         ]
         index_list = window_df[profile_context["idx_column"]].tolist()
         event_counts = window_df.groupby(event_column_list, dropna=False).size()
         top_event = event_counts.idxmax()
         if not isinstance(top_event, tuple):
            top_event = (top_event,)
         preport.add_suspicious_unit(
            test_result,
            "time_window",
            suspicion_measure={
               "metric": "event_count",
               "value": len(index_list)
            },
            start=start_time,
            end=end_time,
            index_list=index_list,
            top_event=dict(zip(event_column_list, top_event)),
            top_event_count=int(event_counts.max())
         )
         window_rows.append({
            "Start": start_time,
            "End": end_time,
            "Rows": len(index_list)
         })
   suspicious_window_df = pd.DataFrame(window_rows,
                                       columns=["Start", "End", "Rows"])

   sns.kdeplot(df[timestamp_column].apply(tlib.epoch_to_datetime).iloc[1:-1],
               bw_adjust=0.5, color="black", linestyle="-", linewidth=2)

   plt.xlabel("timestamp")
   plt.ylabel(f"{stage} density")
   plt.yscale('log')
   plt.xticks(fontsize=6)
   if is_anomalous:
      plt.title((f"Time anomaly score = {outlier_score:.1f}, "
                 f"avg {small_centroid:.0f} hourly flood events "
                 f"for {len(small_cluster)} hrs"), fontsize=10)
      for pos in flood_time_dates:
         plt.axvline(x=pos, linestyle="dotted", color="black", alpha=0.7)
   else:
      plt.title(f"Time anomaly score = {outlier_score:.1f}", fontsize=10)

   plot_path = f"{output_dir}/profile_{test_name}_{stage}.png"
   csv_path = f"{output_dir}/profile_{test_name}_{stage}.csv"
   plt.savefig(plot_path, dpi=300, bbox_inches='tight')

   if verb > 1:
      plt.show()
   plt.close()

   tlib.r_df_to_csv(time_dist_df, csv_path)

   preport.add_table(test_result, "time_dist_df", time_dist_df)
   preport.add_table(test_result, "suspicious_window_df", suspicious_window_df)
   preport.add_artifact(test_result, "plot", test_name, plot_path)
   preport.add_artifact(test_result, "csv", test_name, csv_path)

   tlib.vprint(verb, f"{time_dist_df}", 3)
   return test_result
