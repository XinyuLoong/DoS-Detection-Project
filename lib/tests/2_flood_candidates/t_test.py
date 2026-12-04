"""Combine level 1 evidence into flood candidates; see README.md."""

# ================= COMMON: Framework imports =================
import importlib.util
import os
import sys


# =============== OPTIONAL: Test-specific imports ==============
import math

import numpy as np
import pandas as pd
# ====================== END OPTIONAL =========================


# ================= COMMON: Module loading ====================
TEST_NAME = os.path.basename(os.path.dirname(__file__))
TPATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../bin"))
sys.path.insert(0, TPATH)

import trim_lib as tlib
import profile_report as preport


# Load this test's sibling config module without sharing another test's module.
config_path = os.path.join(os.path.dirname(__file__), "t_config.py")
config_spec = importlib.util.spec_from_file_location(f"{__name__}_config", config_path)
tc = importlib.util.module_from_spec(config_spec)
config_spec.loader.exec_module(tc)


def get_info():
   """Return the five metadata fields from this test's configuration."""
   return tc.read_t_config()["info"]


def event_key(values, event_column_list):
   """Hashable key of an event pattern; two empty values count as equal."""
   return tuple(None if pd.isna(values[col]) else values[col]
                for col in event_column_list)


def event_mask(df, values, event_column_list):
   """Rows of df matching an event pattern; an empty value matches empty fields."""
   mask = pd.Series(True, index=df.index)
   for col in event_column_list:
      value = values[col]
      mask &= df[col].isna() if pd.isna(value) else df[col] == value
   return mask


def merge_intervals(intervals):
   """Merge overlapping or touching [start, end) intervals."""
   merged = []
   for start, end in sorted(intervals):
      if merged and start <= merged[-1][1]:
         merged[-1][1] = max(merged[-1][1], end)
      else:
         merged.append([start, end])
   return merged


def intersect_intervals(first, second):
   """Intersection of two sorted lists of disjoint [start, end) intervals."""
   result = []
   i = j = 0
   while i < len(first) and j < len(second):
      start = max(first[i][0], second[j][0])
      end = min(first[i][1], second[j][1])
      if start < end:
         result.append([start, end])
      if first[i][1] < second[j][1]:
         i += 1
      else:
         j += 1
   return result


def matched_types(flood_types, evidence):
   """Names of the flood types whose evidence kinds are all present."""
   return [name for name, kinds in flood_types.items() if set(kinds) <= evidence]


def run(profile_context, profile_report, level_name):
   """Combine level 1 suspicious units into event and time-window flood candidates."""

   # ================= COMMON: Setup ==========================
   test_name = get_info()["name"]
   config = tc.read_t_config(
      profile_context.get("parameter_overrides", {}).get(test_name))
   params = config["params"]
   df = profile_context["df"]
   stage = profile_context["stage"]
   verb = profile_context["trim_verb"]

   test_result = preport.new_test_result(test_name, level_name, stage)
   tlib.vprint(verb, f"{stage} {test_name}:", 1)

   # ================ Required inputs =========================
   event_column_list = profile_context["event_column_list"]
   timestamp_column = profile_context["timestamp_column"]
   idx_column = profile_context["idx_column"]
   output_dir = profile_context["run_output_abs_path"]
   evidence_tests = params["evidence_tests"]
   flood_types = params["flood_types"]
   event_types = {name: kinds for name, kinds in flood_types.items()
                  if set(kinds) & set(tc.EVENT_EVIDENCE_KINDS)}
   window_types = {name: kinds for name, kinds in flood_types.items()
                   if name not in event_types}

   # ============== Previous results ==========================
   # Evidence from a level 1 test that is missing or not completed is absent,
   # never a negative result.
   available = {}
   for kind in tc.EVIDENCE_KINDS:
      l1_name = evidence_tests[kind]
      l1_result = preport.get_test_result(profile_report, l1_name)
      if l1_result is None or l1_result["status"] != "completed":
         status = "missing" if l1_result is None else l1_result["status"]
         preport.add_warning(test_result,
                             f"No {kind} evidence: {l1_name} is {status}.")
         continue
      unit_type = "event" if kind in tc.EVENT_EVIDENCE_KINDS else "time_window"
      available[kind] = [unit for unit in l1_result["suspicious_units"]
                         if unit["unit_type"] == unit_type]

   if not available:
      test_result["status"] = "skipped"
      preport.add_warning(test_result, "No level 1 evidence is available.")
      return test_result

   # ================= Computation ============================
   # Event evidence: the same event pattern flagged by the count and rate tests.
   events = {}
   for kind in tc.EVENT_EVIDENCE_KINDS:
      for unit in available.get(kind, []):
         key = event_key(unit["values"], event_column_list)
         event = events.setdefault(key, {"values": unit["values"],
                                         "evidence": set(), "windows": []})
         event["evidence"].add(kind)

   # Time-window evidence, with each window's rows as a set.
   windows = []
   for kind in tc.WINDOW_EVIDENCE_KINDS:
      for unit in available.get(kind, []):
         windows.append({"kind": kind, "start": unit["start"], "end": unit["end"],
                         "rows": set(unit["index_list"])})

   # Link each event to the windows where it is enriched.
   total_rows = len(df)
   for event in events.values():
      event_rows = set(df.loc[event_mask(df, event["values"], event_column_list),
                              idx_column])
      event["occurrences"] = len(event_rows)
      if not event_rows:
         continue
      global_share = len(event_rows) / total_rows
      for window in windows:
         inside = len(event_rows & window["rows"])
         if inside == 0:
            continue
         enrichment = (inside / len(window["rows"])) / global_share
         if enrichment >= params["link_min_enrichment"]:
            event["evidence"].add(window["kind"])
            event["windows"].append({
               "kind": window["kind"],
               "start": window["start"],
               "end": window["end"],
               "event_rows": inside,
               "window_rows": len(window["rows"]),
               "enrichment": float(enrichment)
            })

   event_candidates = []
   for event in events.values():
      types = matched_types(event_types, event["evidence"])
      if types:
         event["flood_types"] = types
         event_candidates.append(event)

   # Window candidates: for each window-only type, the time where all its
   # kinds of window evidence hold. The two window tests must use the same bins.
   window_candidates = {}
   bins_aligned = True
   if window_types and all(kind in available for kind in tc.WINDOW_EVIDENCE_KINDS):
      bin_features = [
         (preport.get_feature(profile_report, evidence_tests[kind], "time_bin"),
          preport.get_feature(profile_report, evidence_tests[kind], "bin_edges"))
         for kind in tc.WINDOW_EVIDENCE_KINDS
      ]
      if bin_features[0] != bin_features[1]:
         bins_aligned = False
         preport.add_warning(test_result, (
            "Time bins of " + " and ".join(evidence_tests[kind] for kind in
            tc.WINDOW_EVIDENCE_KINDS) + " differ; no time-window candidates."))

   last_edge = None
   for kind in tc.WINDOW_EVIDENCE_KINDS:
      if kind in available and last_edge is None:
         bin_edges = preport.get_feature(profile_report, evidence_tests[kind], "bin_edges")
         if bin_edges:
            last_edge = bin_edges[-1]

   if bins_aligned:
      kind_intervals = {
         kind: merge_intervals([(w["start"], w["end"]) for w in windows
                                if w["kind"] == kind])
         for kind in tc.WINDOW_EVIDENCE_KINDS
      }
      for name, kinds in window_types.items():
         intervals = kind_intervals[kinds[0]]
         for kind in kinds[1:]:
            intervals = intersect_intervals(intervals, kind_intervals[kind])
         for start, end in intervals:
            candidate = window_candidates.setdefault((start, end), {
               "start": start, "end": end, "flood_types": []})
            candidate["flood_types"].append(name)

   for candidate in window_candidates.values():
      candidate["evidence"] = {
         kind for kind in tc.WINDOW_EVIDENCE_KINDS
         if any(start <= candidate["start"] and candidate["end"] <= end
                for start, end in kind_intervals[kind])
      }
      mask = tlib.rows_in_window(df[timestamp_column], candidate["start"],
                                 candidate["end"], last_edge)
      candidate["index_list"] = df.loc[mask, idx_column].tolist()
      # Event candidates linked to an evidence window that overlaps this window.
      candidate["linked_events"] = [
         event["values"] for event in event_candidates
         if any(w["start"] < candidate["end"] and candidate["start"] < w["end"]
                for w in event["windows"])
      ]
   window_candidates = sorted(window_candidates.values(), key=lambda c: c["start"])

   # ================= Record results =========================
   def ordered(evidence):
      return [kind for kind in tc.EVIDENCE_KINDS if kind in evidence]

   candidate_rows = []
   for event in event_candidates:
      evidence = ordered(event["evidence"])
      preport.add_suspicious_unit(
         test_result,
         "event",
         suspicion_measure={"metric": "evidence_count", "value": len(evidence)},
         values=event["values"],
         occurrences=event["occurrences"],
         flood_types=event["flood_types"],
         evidence=evidence,
         windows=event["windows"]
      )
      enrichments = [w["enrichment"] for w in event["windows"]]
      candidate_rows.append({
         "UnitType": "event",
         "FloodTypes": ";".join(event["flood_types"]),
         "Evidence": ";".join(evidence),
         "EvidenceCount": len(evidence),
         "Rows": event["occurrences"],
         "Start": min((w["start"] for w in event["windows"]), default=math.nan),
         "End": max((w["end"] for w in event["windows"]), default=math.nan),
         "MaxEnrichment": max(enrichments, default=math.nan),
         **{col: event["values"][col] for col in event_column_list}
      })

   for candidate in window_candidates:
      evidence = ordered(candidate["evidence"])
      preport.add_suspicious_unit(
         test_result,
         "time_window",
         suspicion_measure={"metric": "evidence_count", "value": len(evidence)},
         start=candidate["start"],
         end=candidate["end"],
         index_list=candidate["index_list"],
         flood_types=candidate["flood_types"],
         evidence=evidence,
         linked_events=candidate["linked_events"]
      )
      candidate_rows.append({
         "UnitType": "time_window",
         "FloodTypes": ";".join(candidate["flood_types"]),
         "Evidence": ";".join(evidence),
         "EvidenceCount": len(evidence),
         "Rows": len(candidate["index_list"]),
         "Start": candidate["start"],
         "End": candidate["end"],
         "MaxEnrichment": math.nan,
         **{col: np.nan for col in event_column_list}
      })

   flood_candidate_df = pd.DataFrame(candidate_rows, columns=[
      "UnitType", "FloodTypes", "Evidence", "EvidenceCount", "Rows",
      "Start", "End", "MaxEnrichment"] + event_column_list)

   type_counts = {name: 0 for name in flood_types}
   for row in candidate_rows:
      for name in row["FloodTypes"].split(";"):
         type_counts[name] += 1

   preport.add_metric(test_result, "candidate_count", len(candidate_rows))
   preport.add_metric(test_result, "event_candidate_count", len(event_candidates))
   preport.add_metric(test_result, "window_candidate_count", len(window_candidates))
   preport.add_feature(test_result, "flood_type_counts", type_counts)
   preport.add_table(test_result, "flood_candidate_df", flood_candidate_df)

   tlib.vprint(verb, f"{stage} {test_name}: {len(candidate_rows)} candidates, "
                     f"{type_counts}", 1)
   tlib.vprint(verb, f"{flood_candidate_df}", 3)

   # ================ Files ===================================
   csv_path = os.path.join(output_dir, f"profile_{test_name}_{stage}.csv")
   tlib.r_df_to_csv(flood_candidate_df, csv_path)
   preport.add_artifact(test_result, "csv", test_name, csv_path)

   # ================= COMMON: Return =========================
   return test_result
