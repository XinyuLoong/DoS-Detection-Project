##########################################################
# file_name: profile_runner.py
# update_date: 2026-08-09
# brief:
#    Run the configured profiling workflow. This file builds the shared
#    profile context, reads and validates profile level configuration, executes
#    profile test modules level by level, and returns the profile report.
#
# functions:
#    create_profile_context(df, stage): Collect shared inputs for profile tests and returns a profile context dictionary.
#    get_profile_levels(): Read profile level configuration from trim_config and returns the level list.
#    get_profile_test_base_path(): Return the directory containing profile test modules.
#    load_profile_test(test_name): Load one profile test module by test name.
#    check_profile_levels(profile_levels): Validate profile level configuration and test dependencies; exits when either is invalid.
#    check_profile_levels_structure(profile_levels): Validate the level structure, load scheduled tests, and return their info by name.
#    list_profile_tests(): Return the names of all available profile tests (directories not starting with "_").
#    find_dependency_cycles(test_info_dict): Return dependency cycles among tests.
#    check_profile_dependencies(profile_levels, test_info_dict): Return (errors, warnings) for duplicates, missing, unscheduled, or late dependencies, cycles, and level mismatches.
#    print_profile_tests(): Print all available tests with their info, check the schedule, and return an exit code (-l option).
#    run_profile_tests(df, stage): Run configured profile tests by level, stores each test result in the profile report, return the completed report.
##########################################################
import importlib.util
import os
import sys


TPATH = os.path.dirname(__file__)
sys.path.insert(0, TPATH)

import trim_lib as tlib
import profile_report as preport


PROFILE_TEST_MODULE_FILE = "t_test.py"


def create_profile_context(df, stage):
   """Create the shared context passed to every profile test."""

   return {
      "df": df,
      "stage": stage,
      "event_column_list": tlib.event_column_list,
      "timestamp_column": tlib.trim_config["cli"]["timestamp_column"],
      "fake_timestamp": tlib.trim_config["cli"]["fake_timestamp"],
      "idx_column": tlib.trim_config["var"]["index_column"],
      "trim_config": tlib.trim_config,
      "run_output_abs_path": tlib.run_output_abs_path,
      "trim_verb": tlib.trim_config["cli"]["trim_verb"]
   }


def get_profile_levels():
   """Read profile levels from config, with profile_list as a legacy fallback."""

   profile_config = tlib.trim_config.get("profile", {})

   if "profile_levels" in profile_config:
      return profile_config["profile_levels"]

   return [{
      "level": "profile",
      "tests": profile_config.get("profile_list", [])
   }]


def get_profile_test_base_path():
   """Return the base directory containing profile test modules."""

   filesystem_config = tlib.trim_config.get("filesystem", {})
   profile_test_path = filesystem_config.get("profile_test_path", "../lib/tests")
   return os.path.abspath(os.path.join(TPATH, profile_test_path))


def get_profile_test_module_path(test_name):
   """Return the expected module path for one profile test."""

   if os.path.basename(test_name) != test_name:
      print(f"Invalid profile test name {test_name}. Exiting", file=sys.stderr)
      sys.exit(1)

   return os.path.join(get_profile_test_base_path(), test_name,
                       PROFILE_TEST_MODULE_FILE)


def load_profile_test(test_name):
   """Load one profile test module from lib/tests."""

   module_path = get_profile_test_module_path(test_name)
   if not os.path.isfile(module_path):
      print(f"No profile test module {module_path}. Exiting", file=sys.stderr)
      sys.exit(1)

   module_name = f"trim_profile_test_{test_name}"
   spec = importlib.util.spec_from_file_location(module_name, module_path)
   if spec is None or spec.loader is None:
      print(f"Cannot load profile test module {module_path}. Exiting",
            file=sys.stderr)
      sys.exit(1)

   test_module = importlib.util.module_from_spec(spec)
   spec.loader.exec_module(test_module)

   for api_name in ["get_info", "run"]:
      if not hasattr(test_module, api_name):
         print((f"Profile test {test_name} must define {api_name}(). "
                f"Exiting"), file=sys.stderr)
         sys.exit(1)
      if not callable(getattr(test_module, api_name)):
         print((f"Profile test {test_name} {api_name} must be callable. "
                f"Exiting"), file=sys.stderr)
         sys.exit(1)

   test_info = test_module.get_info()
   if not isinstance(test_info, dict):
      print(f"Profile test {test_name} get_info() must return a dict. Exiting",
            file=sys.stderr)
      sys.exit(1)
   if test_info.get("name") != test_name:
      print((f"Profile test module name mismatch: config uses {test_name}, "
             f"module reports {test_info.get('name')}. Exiting"), file=sys.stderr)
      sys.exit(1)

   return test_module


def check_profile_levels(profile_levels):
   """Validate the level configuration and test dependencies before running tests.

   Exits when the configuration is invalid, a scheduled test cannot be
   loaded, or check_profile_dependencies() reports an error.
   """

   test_info_dict = check_profile_levels_structure(profile_levels)
   errors, warnings = check_profile_dependencies(profile_levels, test_info_dict)
   for warning in warnings:
      tlib.vprint(tlib.trim_config["cli"]["trim_verb"], f"Warning: {warning}", 1)
   if errors:
      for error in errors:
         print(f"Profile dependency error: {error}", file=sys.stderr)
      print(f"Run with -l to list profile tests and dependencies. Exiting",
            file=sys.stderr)
      sys.exit(1)


def check_profile_levels_structure(profile_levels):
   """Validate the level structure, load every scheduled test, and return
   their get_info() results by test name. Exits on the first problem."""

   test_info_dict = {}
   if not isinstance(profile_levels, list):
      print(f"profile_levels must be a list. Exiting", file=sys.stderr)
      sys.exit(1)

   for level_config in profile_levels:
      if not isinstance(level_config, dict):
         print(f"Each profile level must be a dictionary. Exiting", file=sys.stderr)
         sys.exit(1)
      if "level" not in level_config:
         print(f"Each profile level must have a level. Exiting", file=sys.stderr)
         sys.exit(1)
      level_name = level_config["level"]
      if "tests" not in level_config:
         print(f"Profile level {level_name} must have tests. Exiting",
               file=sys.stderr)
         sys.exit(1)
      if not isinstance(level_config["tests"], list):
         print(f"Profile level {level_name} tests must be a list. Exiting",
               file=sys.stderr)
         sys.exit(1)

      for test_name in level_config["tests"]:
         test_info_dict[test_name] = load_profile_test(test_name).get_info()

   return test_info_dict


def list_profile_tests():
   """Return the names of all available test directories, sorted.

   Directories whose name starts with "_" or "." (such as _template) and
   directories without a test module are not tests.
   """

   base_path = get_profile_test_base_path()
   if not os.path.isdir(base_path):
      return []
   return sorted(
      name for name in os.listdir(base_path)
      if not name.startswith(("_", "."))
      and os.path.isfile(os.path.join(base_path, name, PROFILE_TEST_MODULE_FILE))
   )


def find_dependency_cycles(test_info_dict):
   """Return dependency cycles among the given tests, each as a list of names."""

   cycles = []
   state = {}   # test name -> "visiting" or "done"

   def visit(test_name, path):
      state[test_name] = "visiting"
      for dependency in test_info_dict[test_name].get("dependencies", []):
         if dependency not in test_info_dict:
            continue
         if state.get(dependency) == "visiting":
            cycles.append(path[path.index(dependency):] + [dependency])
         elif dependency not in state:
            visit(dependency, path + [dependency])
      state[test_name] = "done"

   for test_name in sorted(test_info_dict):
      if test_name not in state:
         visit(test_name, [test_name])
   return cycles


def check_profile_dependencies(profile_levels, test_info_dict):
   """Check that the schedule satisfies every declared test dependency.

   paras:
      profile_levels: validated level configuration (list of level dicts).
      test_info_dict: get_info() result of each scheduled test, by name; may
         also hold unscheduled tests, which are then checked for cycles.

   return:
      (errors, warnings), two lists of messages. Errors: a test scheduled
      twice, a dependency that is not an available test, a dependency not
      scheduled before the test that needs it, and dependency cycles.
      Warnings: a test scheduled at a level other than its info.level.
   """

   errors = []
   warnings = []
   available = set(list_profile_tests())
   position = {}
   for level_config in profile_levels:
      for test_name in level_config["tests"]:
         if test_name in position:
            errors.append(f"{test_name} is scheduled more than once.")
            continue
         position[test_name] = (len(position), level_config["level"])

   for test_name, (test_position, level_name) in position.items():
      info = test_info_dict[test_name]
      if info["level"] != level_name:
         warnings.append((f"{test_name} declares level {info['level']} "
                          f"but is scheduled at level {level_name}."))
      for dependency in info["dependencies"]:
         if dependency not in available:
            errors.append(f"{test_name} depends on {dependency}, which is not "
                          f"an available profile test.")
         elif dependency not in position:
            errors.append(f"{test_name} depends on {dependency}, which is not "
                          f"scheduled in profile_levels.")
         elif position[dependency][0] > test_position:
            errors.append(f"{test_name} depends on {dependency}, which is "
                          f"scheduled after it.")

   for cycle in find_dependency_cycles(test_info_dict):
      errors.append(f"Dependency cycle: {' -> '.join(cycle)}.")

   return errors, warnings


def print_profile_tests():
   """Print every available test and check the configured schedule.

   Does not read input data or run any test. Returns 0 when the schedule
   and all test configurations are consistent, otherwise 1.
   """

   errors = []
   test_info_dict = {}
   for test_name in list_profile_tests():
      # Test loaders and config readers exit on invalid modules or configs;
      # record that as an error so the remaining tests are still listed.
      try:
         test_info_dict[test_name] = load_profile_test(test_name).get_info()
      except SystemExit:
         errors.append(f"{test_name} cannot be loaded (see the message above).")

   profile_levels = get_profile_levels()
   levels_valid = True
   try:
      check_profile_levels_structure(profile_levels)
   except SystemExit:
      levels_valid = False
      errors.append("profile_levels is invalid or names an unloadable test "
                    "(see the message above).")

   scheduled_level = {}
   if levels_valid:
      for level_config in profile_levels:
         for test_name in level_config["tests"]:
            scheduled_level.setdefault(test_name, level_config["level"])

   print(f"Profile tests in {get_profile_test_base_path()}:")
   for test_name, info in test_info_dict.items():
      dependencies = ", ".join(info["dependencies"]) or "-"
      print(f"  {test_name}")
      print(f"     level: {info['level']}   scheduled: "
            f"{scheduled_level.get(test_name, '-')}   "
            f"supports_iteration: {info['supports_iteration']}")
      print(f"     dependencies: {dependencies}")
      print(f"     description: {info['description']}")

   print(f"Scheduled profile_levels:")
   if levels_valid:
      for level_config in profile_levels:
         print(f"  {level_config['level']}: {', '.join(level_config['tests'])}")
      schedule_errors, warnings = check_profile_dependencies(
         profile_levels, test_info_dict)
      errors.extend(schedule_errors)
      for warning in warnings:
         print(f"Warning: {warning}")

   if errors:
      print(f"Dependency check: {len(errors)} error(s)")
      for error in errors:
         print(f"  {error}")
      return 1
   print(f"Dependency check: OK")
   return 0


def run_profile_tests(df, stage):
   """Run configured profile tests level by level and return a profile report."""

   profile_context = create_profile_context(df, stage)
   profile_report = preport.new_profile_report(stage)
   profile_levels = get_profile_levels()
   check_profile_levels(profile_levels)

   tlib.vprint(tlib.trim_config["cli"]["trim_verb"], f"Defined profiling levels:", 1)
   tlib.vprint(tlib.trim_config["cli"]["trim_verb"], profile_levels, 1)

   for level_config in profile_levels:
      level_name = level_config["level"]
      test_name_list = level_config["tests"]
      profile_report["levels"][level_name] = []

      tlib.vprint(tlib.trim_config["cli"]["trim_verb"],
                  f"== create_profile: running level {level_name}", 1)

      for test_name in test_name_list:
         tlib.vprint(tlib.trim_config["cli"]["trim_verb"],
                     f"== create_profile: running {test_name}", 1)
         test_module = load_profile_test(test_name)
         test_result = test_module.run(profile_context, profile_report, level_name)
         preport.add_test_result(profile_report, test_result)

   return profile_report
