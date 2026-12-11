##########################################################
# file_name: trim_evaluate.py
# update_date: 2026-12-10
# brief:
#    Provides the evaluation entry point for TRIM. This file reads an
#    experiment configuration (etc/experiment_config/), prepares the output
#    directory, and delegates the experiment to evaluation_runner: generate
#    labeled synthetic datasets, profile them with the scheduled tests, and
#    score the tests against the injected attacks. Normal profiling
#    (trim_profile.py) has no labels and cannot be scored.
#
# usage:
#    python3 bin/trim_evaluate.py -e _template -v 1
#    python3 bin/trim_evaluate.py -e etc/experiment_config/_template.yaml -iter
##########################################################

import argparse
import os
import sys

TPATH = os.path.dirname(__file__)
sys.path.insert(0, TPATH)

import trim_lib as tlib
import trim_config as tc
import trim_output as tout
import evaluation_runner as erunner


if __name__ == "__main__":

   #########################################################################
   # define command line arguments
   parser = argparse.ArgumentParser(description="Evaluate profile tests on synthetic data")
   parser.add_argument('-v', '--trim_verb', type=int,
               help='verbosity level of output', default=0)
   parser.add_argument('-e', '--experiment_config', type=str,
               help='experiment config: a file name in etc/experiment_config or a path',
               default='')
   parser.add_argument('-iter', dest='iteration', action='store_true',
               help='run profiling through the iteration wrapper')
   args = parser.parse_args()
   tlib.trim_config["cli"] = vars(args)
   # options read by the shared input/output code; set per run by evaluation_runner
   for key, value in {"input_dataset": "", "exclude_column": [], "timestamp_column": "",
                      "filter_dataset": [], "output_dest": "", "trim_model": "",
                      "strategy_totrim": "total", "rows_totrim": 0,
                      "frac_totrim": 0.0}.items():
      tlib.trim_config["cli"].setdefault(key, value)

   #########################################################################

   # get configuration and perform checks
   tc.read_trim_config(tlib.trim_config["cli"]["trim_verb"])
   # if no experiment config specified, exit
   if not tlib.trim_config["cli"]["experiment_config"]:
      sys.exit(0)

   experiment = erunner.read_experiment_config(
      tlib.trim_config["cli"]["experiment_config"],
      tlib.trim_config["cli"]["trim_verb"])

   # output logistics setup: output/<experiment name>_<...>
   tlib.trim_config["cli"]["input_dataset"] = experiment["config_file"]
   tout.output_logistics()

   # run the experiment; generation errors are reported like data_generate.py
   try:
      erunner.run_experiment(experiment)
   except (ValueError, OSError) as error:
      print(f"ERROR: {error}", file=sys.stderr)
      sys.exit(1)
