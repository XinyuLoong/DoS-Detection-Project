##########################################################
# file_name: evaluation_runner.py
# update_date: 2026-12-10
# brief:
#    Run a labeled synthetic-data experiment. For every dataset and seed of an
#    experiment configuration, this file generates the dataset with the
#    existing generation entry point, reads it with the normal TRIM input code,
#    runs the scheduled profile tests through profile_runner, and scores each
#    test's suspicious units against the injected attacks. Real data has no
#    labels, so scoring is only available here, never in normal profiling.
#
# functions:
#    read_experiment_config(config_file, verb): Read and validate an experiment configuration; exits when it is invalid.
#    save_experiment_configs(experiment): Copy the experiment, TRIM, and scheduled test configurations to the output directory.
#    generate_run_dataset(generation, seed, reference_file, run_dir): Generate one dataset with data_generate.py and return its CSV path and generation record.
#    prepare_run_dataset(csv_file, timestamp_column): Read one generated dataset like trim_profile.py and return the labeled and the unlabeled DataFrame.
#    profile_run(df, stage): Run the profile tests once, or through the iteration entry point with -iter.
#    get_attack_truth(original_data_df, manifest): Return the rows, window, and events of every injected attack.
#    event_key(values, event_columns): Return a comparable event pattern; two empty values count as equal.
#    match_suspicious_unit(unit, attack_truth, event_columns, min_coverage): Return the attacks one suspicious unit hits.
#    score_test_result(test_result, run_info, attack_truth, event_columns, min_coverage): Score one test result and return its run, attack, and unit rows.
#    summarize_runs(runs_df): Summarize runs by dataset and test over all seeds.
#    run_experiment(experiment): Run all datasets and seeds of an experiment and write the result tables.
##########################################################
import contextlib
import copy
import io
import json
import math
import os
import re
import shutil
import sys

import pandas as pd
import yaml


TPATH = os.path.dirname(__file__)
sys.path.insert(0, TPATH)
PROJECT_PATH = os.path.abspath(os.path.join(TPATH, ".."))
sys.path.insert(0, PROJECT_PATH)
sys.path.insert(0, os.path.join(PROJECT_PATH, "input"))

import trim_lib as tlib
import trim_config as tc
import trim_input as tinput
import profile_runner as prunner
import profile_report as preport
import profile_iteration as piteration
import data_generate as dgenerate
from lib.generators.common import LABEL_COLUMNS


EXPERIMENT_CONFIG_DIR = "experiment_config"
DATASET_ID_PATTERN = re.compile(r"^[A-Za-z0-9_]+$")


def read_experiment_config(config_file, verb):
   """Read and validate an experiment configuration.

   config_file is a path, or a file name in etc/experiment_config/ (the
   .yaml extension may be left out). Relative paths inside the file are
   resolved from the project directory. Exits when the configuration is invalid.
   """

   config_dir = os.path.abspath(os.path.join(
      TPATH, tlib.trim_config["filesystem"]["conf_path"], EXPERIMENT_CONFIG_DIR))
   candidate_list = [config_file,
                     os.path.join(config_dir, config_file),
                     os.path.join(config_dir, config_file + ".yaml")]
   config_path = next((os.path.abspath(path) for path in candidate_list
                       if os.path.isfile(path)), None)
   if config_path is None:
      print(f"No experiment configuration {config_file}. Exiting", file=sys.stderr)
      sys.exit(1)

   def config_error(message):
      print(f"Experiment configuration '{config_path}': {message}", file=sys.stderr)
      sys.exit(1)

   def project_file(path, key):
      if not (isinstance(path, str) and path):
         config_error(f"{key} must be a file path.")
      path = os.path.abspath(os.path.join(PROJECT_PATH, path))
      if not os.path.isfile(path):
         config_error(f"{key}: no such file {path}.")
      return path

   config = tc.load_config(config_path, verb)
   if not isinstance(config, dict):
      config_error("must be a mapping.")
   unknown = set(config) - {"reference", "seeds", "hit_min_coverage", "datasets"}
   if unknown:
      config_error(f"unknown keys {sorted(unknown, key=str)}.")

   reference_file = project_file(config.get("reference"), "reference")

   seeds = config.get("seeds")
   if not (isinstance(seeds, list) and seeds and
           all(type(seed) is int and seed >= 0 for seed in seeds) and
           len(set(seeds)) == len(seeds)):
      config_error("seeds must be a non-empty list of distinct integers >= 0.")

   min_coverage = config.get("hit_min_coverage")
   if not (type(min_coverage) in (int, float) and 0 < min_coverage <= 1):
      config_error("hit_min_coverage must be a number > 0 and <= 1.")

   datasets = config.get("datasets")
   if not (isinstance(datasets, list) and datasets):
      config_error("datasets must be a non-empty list.")
   dataset_list = []
   for dataset in datasets:
      if not isinstance(dataset, dict):
         config_error("every dataset must be a mapping.")
      unknown = set(dataset) - {"id", "generation_config", "generation"}
      if unknown:
         config_error(f"unknown dataset keys {sorted(unknown, key=str)}.")
      dataset_id = dataset.get("id")
      if not (isinstance(dataset_id, str) and DATASET_ID_PATTERN.match(dataset_id)):
         config_error("every dataset id must use only letters, digits, and '_'.")
      if dataset_id in [item["id"] for item in dataset_list]:
         config_error(f"dataset id {dataset_id} is used twice.")
      if ("generation_config" in dataset) == ("generation" in dataset):
         config_error(f"dataset {dataset_id} needs exactly one of "
                      "generation_config and generation.")
      if "generation_config" in dataset:
         generation = tc.load_config(project_file(
            dataset["generation_config"], f"{dataset_id}.generation_config"), verb)
      else:
         generation = dataset["generation"]
      if not isinstance(generation, dict):
         config_error(f"dataset {dataset_id}: the generation config must be a mapping.")
      dataset_list.append({"id": dataset_id, "generation": generation})

   return {
      "config_file": config_path,
      "reference": reference_file,
      "seeds": seeds,
      "hit_min_coverage": min_coverage,
      "datasets": dataset_list
   }


def save_experiment_configs(experiment):
   """Copy the experiment, TRIM, and scheduled test configurations to configs/."""

   configs_dir = os.path.join(tlib.run_output_abs_path, "configs")
   os.makedirs(configs_dir, exist_ok=True)
   shutil.copyfile(experiment["config_file"], os.path.join(
      configs_dir, os.path.basename(experiment["config_file"])))
   shutil.copyfile(tc.default_config_file, os.path.join(
      configs_dir, os.path.basename(tc.default_config_file)))

   for level_config in prunner.get_profile_levels():
      for test_name in level_config["tests"]:
         shutil.copyfile(
            os.path.join(prunner.get_profile_test_base_path(), test_name,
                         "etc", "t_config.yaml"),
            os.path.join(configs_dir, f"{test_name}_t_config.yaml"))


def generate_run_dataset(generation, seed, reference_file, run_dir):
   """Generate one dataset with data_generate.py.

   The generation config, with its seed set, is saved as generation.yaml in
   run_dir, so data_generate.py can reproduce the dataset on its own.
   Returns the CSV path and the generation record (the sibling JSON file).
   """

   generation = copy.deepcopy(generation)
   generation["seed"] = seed
   os.makedirs(run_dir, exist_ok=True)
   config_file = os.path.join(run_dir, "generation.yaml")
   with open(config_file, "w", encoding="utf-8") as file:
      yaml.safe_dump(generation, file, sort_keys=False)

   csv_file = os.path.join(run_dir, "synthetic.csv")
   argv = ["-i", reference_file, "-o", csv_file, "--config", config_file]
   if tlib.trim_config["cli"]["trim_verb"] >= 2:
      dgenerate.main(argv)
   else:
      with contextlib.redirect_stdout(io.StringIO()):
         dgenerate.main(argv)

   with open(os.path.splitext(csv_file)[0] + ".json", encoding="utf-8") as file:
      manifest = json.load(file)

   return csv_file, manifest


def prepare_run_dataset(csv_file, timestamp_column):
   """Read one generated dataset through the normal TRIM input code.

   Returns original_data_df, which keeps the label columns for scoring, and
   initial_df, which drops them as trim_profile.py does with -x.
   """

   tlib.trim_config["cli"]["input_dataset"] = csv_file
   tlib.trim_config["cli"]["timestamp_column"] = timestamp_column
   tlib.trim_config["cli"]["exclude_column"] = list(LABEL_COLUMNS)
   original_data_df = tinput.read_input_dataset()

   initial_df = original_data_df.copy()
   initial_df.drop(columns=tlib.trim_config["cli"]["exclude_column"], inplace=True)

   return original_data_df, initial_df


def profile_run(df, stage):
   """Run the profile tests once, or through the iteration entry point with -iter."""

   if tlib.trim_config["cli"]["iteration"]:
      return piteration.run_iteration(df, stage,
                                      profile_once=prunner.run_profile_tests)
   return prunner.run_profile_tests(df, stage)


def get_attack_truth(original_data_df, manifest):
   """Return {attack_id: type, rows, start, end, events} for every injected attack.

   rows holds the index-column values of the attack's rows; events lists the
   event patterns the attack used (one for exact, several for distributed).
   """

   idx_column = tlib.trim_config["var"]["index_column"]
   event_groups = {(group["type"], group["event_group"]): group["events"]
                   for group in manifest["event_groups"]}
   attack_ids = original_data_df["attack_id"].astype(str)

   attack_truth = {}
   for attack in manifest["attacks"]:
      attack_truth[attack["id"]] = {
         "type": attack["type"],
         "rows": set(original_data_df.loc[attack_ids == attack["id"], idx_column]),
         "start": attack["metadata"].get("attack_start"),
         "end": attack["metadata"].get("attack_end_exclusive"),
         "events": event_groups[(attack["type"], attack["event_group"])]
      }

   return attack_truth


def event_key(values, event_columns):
   """Comparable event pattern; two empty values count as equal."""

   return tuple(None if pd.isna(values.get(col)) else values.get(col)
                for col in event_columns)


def match_suspicious_unit(unit, attack_truth, event_columns, min_coverage):
   """Return the attacks one suspicious unit hits.

   An event unit hits an attack when its values equal one of the attack's
   events. A time_window unit hits an attack when its index_list holds at
   least min_coverage of the attack's rows. Other unit types are not scored.

   return:
      {"scored": bool, "attack_rows": {attack_id: attack rows in the unit} for
       the attacks it hits, "touched_rows": attack rows in the unit for every
       attack, hit or not, "unit_rows": rows of a time_window unit, otherwise NaN}
   """

   if unit["unit_type"] == "event":
      key = event_key(unit["values"], event_columns)
      attack_rows = {
         attack_id: len(truth["rows"]) for attack_id, truth in attack_truth.items()
         if any(event_key(event, event_columns) == key for event in truth["events"])
      }
      return {"scored": True, "attack_rows": attack_rows,
              "touched_rows": sum(attack_rows.values()), "unit_rows": math.nan}

   if unit["unit_type"] == "time_window":
      unit_rows = set(unit["index_list"])
      attack_rows = {attack_id: len(unit_rows & truth["rows"])
                     for attack_id, truth in attack_truth.items()}
      touched_rows = sum(attack_rows.values())
      attack_rows = {attack_id: rows for attack_id, rows in attack_rows.items()
                     if rows and rows / len(attack_truth[attack_id]["rows"]) >=
                     min_coverage}
      return {"scored": True, "attack_rows": attack_rows,
              "touched_rows": touched_rows, "unit_rows": len(unit_rows)}

   return {"scored": False, "attack_rows": {}, "touched_rows": 0,
           "unit_rows": math.nan}


def score_test_result(test_result, run_info, attack_truth, event_columns,
                      min_coverage):
   """Score one test result against the injected attacks.

   paras:
      test_result: Test result dictionary from the profile report.
      run_info: {"Dataset": dataset id, "Seed": seed} copied into every row.
      attack_truth: Output of get_attack_truth().
      event_columns: Event columns of the generation record.
      min_coverage: Share of an attack's rows a time_window unit must hold to hit it.

   return:
      (run_row, attack_row_list, unit_row_list). A test that is not completed
      gets empty counts and no detection, never a negative result. A unit that
      holds attack rows but hits no attack is "partial": it is listed in the
      unit rows but counted neither as a true nor as a false unit.
   """

   completed = test_result["status"] == "completed"
   unit_list = test_result["suspicious_units"] if completed else []

   unit_row_list = []
   hits = {attack_id: [] for attack_id in attack_truth}
   for unit in unit_list:
      match = match_suspicious_unit(unit, attack_truth, event_columns, min_coverage)
      if not match["scored"]:
         result = "unscored"
      elif match["attack_rows"]:
         result = "true"
      else:
         result = "partial" if match["touched_rows"] else "false"
      for attack_id in match["attack_rows"]:
         hits[attack_id].append((unit, match))
      values = unit.get("values", {}) if unit["unit_type"] == "event" else {}
      unit_row_list.append({
         **run_info,
         "Test": test_result["test"],
         "UnitType": unit["unit_type"],
         "Result": result,
         "MatchedAttacks": ";".join(match["attack_rows"]),
         "Start": unit.get("start", math.nan),
         "End": unit.get("end", math.nan),
         "UnitRows": match["unit_rows"],
         "AttackRows": match["touched_rows"] if unit["unit_type"] ==
                       "time_window" else math.nan,
         **{col: values.get(col, math.nan) for col in event_columns}
      })

   attack_row_list = []
   for attack_id, truth in attack_truth.items():
      window_rows = set()
      for unit, match in hits[attack_id]:
         if unit["unit_type"] == "time_window":
            window_rows |= set(unit["index_list"])
      covered_rows = len(window_rows & truth["rows"])
      attack_row_list.append({
         **run_info,
         "Test": test_result["test"],
         "AttackId": attack_id,
         "AttackType": truth["type"],
         "AttackRows": len(truth["rows"]),
         "Start": truth["start"],
         "End": truth["end"],
         "Detected": bool(hits[attack_id]) if completed else None,
         "DetectingUnits": len(hits[attack_id]) if completed else math.nan,
         "DetectedBy": ";".join(sorted({unit["unit_type"]
                                        for unit, match in hits[attack_id]})),
         "Coverage": covered_rows / len(truth["rows"])
                     if window_rows and truth["rows"] else math.nan,
         "Purity": covered_rows / len(window_rows) if window_rows else math.nan
      })

   scored = [row for row in unit_row_list if row["Result"] in ["true", "false"]]
   true_units = sum(row["Result"] == "true" for row in scored)
   detected = sum(bool(unit_hits) for unit_hits in hits.values())
   run_row = {
      **run_info,
      "Test": test_result["test"],
      "Level": test_result["level"],
      "Status": test_result["status"],
      "Attacks": len(attack_truth),
      "DetectedAttacks": detected if completed else math.nan,
      "DetectionPower": detected / len(attack_truth)
                        if completed and attack_truth else math.nan,
      "Units": len(scored) if completed else math.nan,
      "TrueUnits": true_units if completed else math.nan,
      "FalseUnits": len(scored) - true_units if completed else math.nan,
      "UnitPrecision": true_units / len(scored) if completed and scored else math.nan
   }

   return run_row, attack_row_list, unit_row_list


def summarize_runs(runs_df):
   """Summarize runs by dataset and test over all seeds.

   Only completed runs are counted. DetectionPower pools the attacks of all
   completed runs; FalseAlarmRate is the share of completed runs with at least
   one false unit.
   """

   summary_row_list = []
   for (dataset_id, test_name), group in runs_df.groupby(["Dataset", "Test"],
                                                         sort=False):
      completed = group[group["Status"] == "completed"]
      total_attacks = completed["Attacks"].sum()
      false_alarm_runs = int((completed["FalseUnits"] > 0).sum())
      summary_row_list.append({
         "Dataset": dataset_id,
         "Test": test_name,
         "Runs": len(group),
         "CompletedRuns": len(completed),
         "DetectedAttacks": completed["DetectedAttacks"].sum(),
         "TotalAttacks": total_attacks,
         "DetectionPower": completed["DetectedAttacks"].sum() / total_attacks
                           if total_attacks else math.nan,
         "FalseAlarmRuns": false_alarm_runs,
         "FalseAlarmRate": false_alarm_runs / len(completed)
                           if len(completed) else math.nan,
         "MeanFalseUnits": completed["FalseUnits"].mean(),
         "MeanUnitPrecision": completed["UnitPrecision"].mean()
      })

   return pd.DataFrame(summary_row_list)


def run_experiment(experiment):
   """Run all datasets and seeds of an experiment and write the result tables.

   tlib.run_output_abs_path must be the experiment output directory. Each run
   writes its dataset and test outputs to <dataset id>/seed_<seed>/ below it;
   runs.csv, attacks.csv, units.csv, and summary.csv are written to the
   experiment output directory.
   """

   verb = tlib.trim_config["cli"]["trim_verb"]
   experiment_output_path = tlib.run_output_abs_path
   prunner.check_profile_levels(prunner.get_profile_levels())
   save_experiment_configs(experiment)

   run_row_list = []
   attack_row_list = []
   unit_row_list = []
   for dataset in experiment["datasets"]:
      for seed in experiment["seeds"]:
         tlib.vprint(verb, f"================ Evaluation run: {dataset['id']} "
                           f"seed {seed}", 1)
         run_dir = os.path.join(experiment_output_path, dataset["id"], f"seed_{seed}")
         csv_file, manifest = generate_run_dataset(
            dataset["generation"], seed, experiment["reference"], run_dir)
         original_data_df, initial_df = prepare_run_dataset(
            csv_file, manifest["timestamp_column"])
         attack_truth = get_attack_truth(original_data_df, manifest)

         tlib.run_output_abs_path = run_dir
         profile_report = profile_run(initial_df, "initial")
         tlib.run_output_abs_path = experiment_output_path

         run_info = {"Dataset": dataset["id"], "Seed": seed}
         for test_name_list in profile_report["levels"].values():
            for test_name in test_name_list:
               run_row, attack_rows, unit_rows = score_test_result(
                  preport.get_test_result(profile_report, test_name),
                  run_info, attack_truth, manifest["event_columns"],
                  experiment["hit_min_coverage"])
               run_row_list.append(run_row)
               attack_row_list.extend(attack_rows)
               unit_row_list.extend(unit_rows)
               tlib.vprint(verb, (f"{test_name}: {run_row['Status']}, detected "
                                  f"{run_row['DetectedAttacks']}/{run_row['Attacks']}"
                                  f" attacks, {run_row['FalseUnits']} false units"), 1)

   runs_df = pd.DataFrame(run_row_list)
   attacks_df = pd.DataFrame(attack_row_list, columns=[
      "Dataset", "Seed", "Test", "AttackId", "AttackType", "AttackRows", "Start",
      "End", "Detected", "DetectingUnits", "DetectedBy", "Coverage", "Purity"])
   unit_columns = ["Dataset", "Seed", "Test", "UnitType", "Result", "MatchedAttacks",
                   "Start", "End", "UnitRows", "AttackRows"]
   unit_columns += list(dict.fromkeys(col for row in unit_row_list for col in row
                                      if col not in unit_columns))
   units_df = pd.DataFrame(unit_row_list, columns=unit_columns)
   summary_df = summarize_runs(runs_df)

   # Counts and timestamps stay integers when a skipped run or another unit
   # type leaves them empty.
   for table_df, column_list in [
      (runs_df, ["DetectedAttacks", "Units", "TrueUnits", "FalseUnits"]),
      (attacks_df, ["Start", "End", "DetectingUnits"]),
      (units_df, ["Start", "End", "UnitRows", "AttackRows"]),
      (summary_df, ["DetectedAttacks", "TotalAttacks"])
   ]:
      for col in column_list:
         values = pd.to_numeric(table_df[col], errors="coerce")
         if values.notna().equals(table_df[col].notna()) and \
               (values.dropna() % 1 == 0).all():
            table_df[col] = values.astype("Int64")

   tlib.r_df_to_csv(runs_df, os.path.join(experiment_output_path, "runs.csv"))
   tlib.r_df_to_csv(attacks_df, os.path.join(experiment_output_path, "attacks.csv"))
   tlib.r_df_to_csv(units_df, os.path.join(experiment_output_path, "units.csv"))
   tlib.r_df_to_csv(summary_df, os.path.join(experiment_output_path, "summary.csv"))

   tlib.vprint(verb, f"================ Evaluation summary:", 1)
   tlib.vprint(verb, summary_df.to_string(index=False), 1)
   tlib.vprint(verb, f"Results: {experiment_output_path}", 1)

   return summary_df
