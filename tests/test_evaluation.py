"""Behavioral tests for scoring, experiment configs, and the evaluation CLI."""

import contextlib
import io
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import pandas as pd
import yaml


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bin"))
import trim_lib as tlib
import trim_config as tc
import evaluation_runner as erunner


EVENT_COLUMNS = ["scope", "source", "field", "value", "signature"]
MIN_COVERAGE = 0.5


def event(source, value="v"):
    return {"scope": "hosts", "source": source, "field": "login",
            "value": value, "signature": "sig"}


def truth():
    return {
        "attack_1": {"type": "exact", "rows": {10, 11, 12, 13}, "start": 100,
                     "end": 160, "events": [event("a")]},
        "attack_2": {"type": "distributed", "rows": {20, 21}, "start": 500,
                     "end": 560, "events": [event("b"), event("c", None)]},
    }


def event_unit(values):
    return {"unit_type": "event", "values": values}


def window_unit(index_list, start=0, end=60):
    return {"unit_type": "time_window", "start": start, "end": end,
            "index_list": index_list}


def test_result(units, status="completed"):
    return {"test": "t", "level": "l1", "status": status, "suspicious_units": units}


def load_trim_config():
    with contextlib.redirect_stdout(io.StringIO()):
        tc.read_trim_config(0)


class MatchTests(unittest.TestCase):
    def test_event_unit_matches_exact_and_distributed_events(self):
        match = erunner.match_suspicious_unit(event_unit(event("a")), truth(), EVENT_COLUMNS,
                                              MIN_COVERAGE)
        self.assertEqual(match["attack_rows"], {"attack_1": 4})
        match = erunner.match_suspicious_unit(event_unit(event("b")), truth(), EVENT_COLUMNS,
                                              MIN_COVERAGE)
        self.assertEqual(list(match["attack_rows"]), ["attack_2"])

    def test_empty_values_count_as_equal(self):
        unit = event_unit(event("c", float("nan")))
        match = erunner.match_suspicious_unit(unit, truth(), EVENT_COLUMNS, MIN_COVERAGE)
        self.assertEqual(list(match["attack_rows"]), ["attack_2"])

    def test_window_unit_needs_min_coverage(self):
        # attack_1 has 4 rows: 1 row is 25%, 2 rows are 50%, 3 rows are 75%.
        for index_list, attack_rows, touched_rows in [
            ([1, 2, 13], {}, 1),
            ([1, 12, 13], {"attack_1": 2}, 2),
            ([11, 12, 13], {"attack_1": 3}, 3),
            ([1, 2], {}, 0),
        ]:
            with self.subTest(index_list=index_list):
                match = erunner.match_suspicious_unit(
                    window_unit(index_list), truth(), EVENT_COLUMNS, MIN_COVERAGE)
                self.assertEqual(match["attack_rows"], attack_rows)
                self.assertEqual(match["touched_rows"], touched_rows)
                self.assertEqual(match["unit_rows"], len(index_list))

    def test_other_unit_types_are_not_scored(self):
        match = erunner.match_suspicious_unit({"unit_type": "column"}, truth(), EVENT_COLUMNS,
                                              MIN_COVERAGE)
        self.assertFalse(match["scored"])


class ScoreTests(unittest.TestCase):
    def test_counts_coverage_and_purity(self):
        units = [event_unit(event("a")), event_unit(event("z")),
                 window_unit([10, 11, 1, 2]), window_unit([12, 3]),
                 {"unit_type": "column"}]
        run_row, attack_rows, unit_rows = erunner.score_test_result(
            test_result(units), {"Dataset": "d", "Seed": 1}, truth(), EVENT_COLUMNS,
            MIN_COVERAGE)
        self.assertEqual((run_row["Attacks"], run_row["DetectedAttacks"]), (2, 1))
        self.assertEqual(run_row["DetectionPower"], 0.5)
        self.assertEqual((run_row["Units"], run_row["TrueUnits"], run_row["FalseUnits"]),
                         (3, 2, 1))
        attack_1 = attack_rows[0]
        self.assertTrue(attack_1["Detected"])
        self.assertEqual(attack_1["DetectedBy"], "event;time_window")
        self.assertEqual((attack_1["Coverage"], attack_1["Purity"]), (0.5, 0.5))
        self.assertFalse(attack_rows[1]["Detected"])
        self.assertEqual([row["Result"] for row in unit_rows],
                         ["true", "false", "true", "partial", "unscored"])
        self.assertEqual(unit_rows[3]["AttackRows"], 1)

    def test_partial_window_is_neither_detection_nor_false_unit(self):
        run_row, attack_rows, unit_rows = erunner.score_test_result(
            test_result([window_unit([12, 3])]), {"Dataset": "d", "Seed": 1}, truth(),
            EVENT_COLUMNS, MIN_COVERAGE)
        self.assertEqual((run_row["DetectedAttacks"], run_row["Units"],
                          run_row["FalseUnits"]), (0, 0, 0))
        self.assertTrue(math.isnan(run_row["UnitPrecision"]))
        self.assertFalse(attack_rows[0]["Detected"])
        self.assertTrue(math.isnan(attack_rows[0]["Coverage"]))
        self.assertEqual(unit_rows[0]["Result"], "partial")

    def test_skipped_test_is_not_a_negative_result(self):
        run_row, attack_rows, _ = erunner.score_test_result(
            test_result([], "skipped"), {"Dataset": "d", "Seed": 1}, truth(), EVENT_COLUMNS,
            MIN_COVERAGE)
        self.assertTrue(math.isnan(run_row["DetectionPower"]))
        self.assertTrue(math.isnan(run_row["FalseUnits"]))
        self.assertIsNone(attack_rows[0]["Detected"])

    def test_background_only_run_has_no_detection_power(self):
        run_row, attack_rows, _ = erunner.score_test_result(
            test_result([event_unit(event("z"))]), {"Dataset": "d", "Seed": 1}, {}, EVENT_COLUMNS,
            MIN_COVERAGE)
        self.assertTrue(math.isnan(run_row["DetectionPower"]))
        self.assertEqual(run_row["FalseUnits"], 1)
        self.assertEqual(attack_rows, [])

    def test_summary_pools_seeds_and_ignores_skipped_runs(self):
        runs_df = pd.DataFrame([
            {"Dataset": "d", "Test": "t", "Status": "completed", "Attacks": 1,
             "DetectedAttacks": 1, "FalseUnits": 0, "UnitPrecision": 1.0},
            {"Dataset": "d", "Test": "t", "Status": "completed", "Attacks": 1,
             "DetectedAttacks": 0, "FalseUnits": 2, "UnitPrecision": 0.0},
            {"Dataset": "d", "Test": "t", "Status": "skipped", "Attacks": 1,
             "DetectedAttacks": math.nan, "FalseUnits": math.nan, "UnitPrecision": math.nan},
        ])
        row = erunner.summarize_runs(runs_df).iloc[0]
        self.assertEqual((row["Runs"], row["CompletedRuns"]), (3, 2))
        self.assertEqual((row["DetectedAttacks"], row["TotalAttacks"]), (1, 2))
        self.assertEqual(row["DetectionPower"], 0.5)
        self.assertEqual((row["FalseAlarmRuns"], row["FalseAlarmRate"]), (1, 0.5))
        self.assertEqual(row["MeanFalseUnits"], 1.0)


class ExperimentConfigTests(unittest.TestCase):
    def setUp(self):
        load_trim_config()
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "experiment.yaml"

    def tearDown(self):
        self.directory.cleanup()

    def read(self, config):
        self.path.write_text(yaml.safe_dump(config), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            return erunner.read_experiment_config(str(self.path), 0)

    def valid(self):
        return {
            "reference": "input/history_scram-0f.csv",
            "seeds": [1, 2],
            "hit_min_coverage": 0.5,
            "datasets": [
                {"id": "normal", "generation_config":
                    "etc/generation_config/generation_normal.yaml"},
                {"id": "inline", "generation": {"background": {"type": "normal"}}},
            ],
        }

    def test_valid_config_loads_both_dataset_sources(self):
        experiment = self.read(self.valid())
        self.assertEqual(experiment["reference"],
                         str(ROOT / "input" / "history_scram-0f.csv"))
        self.assertEqual(experiment["hit_min_coverage"], 0.5)
        self.assertEqual([item["id"] for item in experiment["datasets"]], ["normal", "inline"])
        self.assertIn("background", experiment["datasets"][0]["generation"])

    def test_template_and_name_lookup(self):
        with contextlib.redirect_stdout(io.StringIO()):
            experiment = erunner.read_experiment_config("_template", 0)
        self.assertTrue(experiment["config_file"].endswith("_template.yaml"))

    def test_invalid_configs_exit(self):
        cases = []
        for change in [
            {"extra": 1},
            {"reference": "input/missing.csv"},
            {"seeds": []}, {"seeds": [1, 1]}, {"seeds": [-1]}, {"seeds": [True]},
            {"hit_min_coverage": 0}, {"hit_min_coverage": 1.5},
            {"hit_min_coverage": True}, {"hit_min_coverage": "0.5"},
            {"datasets": []},
        ]:
            cases.append({**self.valid(), **change})
        missing = self.valid()
        del missing["hit_min_coverage"]
        cases.append(missing)
        for dataset in [
            {"id": "bad id", "generation": {}},
            {"id": "both", "generation": {}, "generation_config":
                "etc/generation_config/generation_normal.yaml"},
            {"id": "none"},
            {"id": "x", "generation": {}, "other": 1},
        ]:
            cases.append({**self.valid(), "datasets": [dataset]})
        duplicate = self.valid()
        duplicate["datasets"][1]["id"] = "normal"
        cases.append(duplicate)
        for config in cases:
            with self.subTest(config=config):
                with contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit):
                        self.read(config)


class CliTests(unittest.TestCase):
    def test_small_experiment_end_to_end(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        name = f"evaluation_unittest_{Path(directory.name).name}"
        config = {
            "reference": "input/history_scram-0f.csv",
            "seeds": [1],
            "hit_min_coverage": 0.5,
            "datasets": [{"id": "exact", "generation": {
                "background": {"type": "normal", "params": {"n_rows": 2000}},
                "attacks": [{"id": "attack_1", "type": "exact", "event_group": "a",
                             "params": {"n_rows": 300, "duration": 60,
                                        "attack_start": None}}],
            }}],
        }
        path = Path(directory.name) / f"{name}.yaml"
        path.write_text(yaml.safe_dump(config), encoding="utf-8")
        for options in ([], ["-iter"]):
            with self.subTest(options=options):
                result = subprocess.run(
                    [sys.executable, str(ROOT / "bin" / "trim_evaluate.py"),
                     "-e", str(path), *options],
                    capture_output=True, text=True, cwd=directory.name)
                output_dirs = list((ROOT / "output").glob(f"{name}_*"))
                for output_dir in output_dirs:
                    self.addCleanup(shutil.rmtree, output_dir, True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(len(output_dirs), 1)
                output_dir = output_dirs[0]
                for table in ["runs.csv", "attacks.csv", "units.csv", "summary.csv"]:
                    self.assertTrue((output_dir / table).is_file(), table)
                run_dir = output_dir / "exact" / "seed_1"
                for file in ["generation.yaml", "synthetic.csv", "synthetic.json"]:
                    self.assertTrue((run_dir / file).is_file(), file)
                self.assertTrue((output_dir / "configs" / f"{name}.yaml").is_file())
                runs = pd.read_csv(output_dir / "runs.csv")
                self.assertEqual(set(runs["Attacks"]), {1})
                attacks = pd.read_csv(output_dir / "attacks.csv")
                self.assertEqual(set(attacks["AttackRows"]), {300})
                shutil.rmtree(output_dir)


if __name__ == "__main__":
    unittest.main()
