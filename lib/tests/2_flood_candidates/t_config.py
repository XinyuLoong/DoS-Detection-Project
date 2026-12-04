"""Read this test's YAML and validate its metadata and parameters."""

# ================= COMMON: Configuration loading =============
import math
import os
import sys

import yaml


TPATH = os.path.dirname(os.path.abspath(__file__))
default_config_file = os.path.join(TPATH, "etc", "t_config.yaml")

# Kinds of level 1 evidence: event kinds first, then time-window kinds.
EVENT_EVIDENCE_KINDS = ("count", "rate")
WINDOW_EVIDENCE_KINDS = ("volume", "repetition")
EVIDENCE_KINDS = EVENT_EVIDENCE_KINDS + WINDOW_EVIDENCE_KINDS


def load_config(filepath):
   """Load configuration from a YAML file."""
   try:
      with open(filepath, "r", encoding="utf-8") as file:
         return yaml.safe_load(file)
   except (OSError, yaml.YAMLError) as error:
      print(f"Error reading configuration file '{filepath}': {error}",
            file=sys.stderr)
      sys.exit(1)


def read_t_config(parameter_overrides=None):
   """Read YAML defaults, merge runtime overrides, and validate the result."""
   config = load_config(default_config_file)

   # ================= COMMON: Metadata validation ============
   if not isinstance(config, dict) or not isinstance(config.get("info"), dict):
      print(f"Configuration '{default_config_file}' must contain an info mapping.",
            file=sys.stderr)
      sys.exit(1)

   info = config["info"]
   for field, field_type in [
      ("name", str),
      ("level", str),
      ("description", str),
      ("dependencies", list),
      ("supports_iteration", bool)
   ]:
      if not isinstance(info.get(field), field_type):
         print((f"Configuration '{default_config_file}': info.{field} "
                f"must be a {field_type.__name__}."), file=sys.stderr)
         sys.exit(1)

   if not all(isinstance(name, str) for name in info["dependencies"]):
      print(f"Configuration '{default_config_file}': dependencies must be strings.",
            file=sys.stderr)
      sys.exit(1)

   if info["name"] != os.path.basename(TPATH):
      print(f"Profile test name mismatch in configuration '{default_config_file}'.",
            file=sys.stderr)
      sys.exit(1)

   # ================= COMMON: Parameters mapping =============
   params = config.get("params")
   if not isinstance(params, dict):
      print(f"Configuration '{default_config_file}' must contain a params mapping.",
            file=sys.stderr)
      sys.exit(1)

   if parameter_overrides is not None:
      if not isinstance(parameter_overrides, dict):
         raise ValueError("Parameter overrides must be a mapping")
      unknown = set(parameter_overrides) - set(params)
      if unknown:
         raise ValueError(f"Unknown parameters for {info['name']}: {unknown}")
      params.update(parameter_overrides)

   # ================= Parameter validation ===================
   def config_error(message):
      print(f"Configuration '{default_config_file}': {message}", file=sys.stderr)
      sys.exit(1)

   evidence_tests = params.get("evidence_tests")
   if not (isinstance(evidence_tests, dict) and
           set(evidence_tests) == set(EVIDENCE_KINDS)):
      config_error("params.evidence_tests must map exactly "
                   f"{', '.join(EVIDENCE_KINDS)} to test names.")
   for kind, test_name in evidence_tests.items():
      if not (isinstance(test_name, str) and test_name):
         config_error(f"params.evidence_tests.{kind} must be a test name.")
      if test_name not in info["dependencies"]:
         config_error((f"params.evidence_tests.{kind} '{test_name}' "
                       "must be listed in info.dependencies."))

   value = params.get("link_min_enrichment")
   if not (type(value) in (int, float) and value > 0 and
           (type(value) is int or math.isfinite(value))):
      config_error("params.link_min_enrichment must be a finite positive number.")

   flood_types = params.get("flood_types")
   if not (isinstance(flood_types, dict) and flood_types):
      config_error("params.flood_types must be a non-empty mapping.")
   for type_name, kinds in flood_types.items():
      if not (isinstance(type_name, str) and type_name):
         config_error("params.flood_types names must be non-empty strings.")
      if not (isinstance(kinds, list) and kinds and
              all(kind in EVIDENCE_KINDS for kind in kinds) and
              len(set(kinds)) == len(kinds)):
         config_error((f"params.flood_types.{type_name} must be a non-empty list of "
                       f"distinct evidence kinds from: {', '.join(EVIDENCE_KINDS)}."))
   # ====================== END ===============================

   return config
