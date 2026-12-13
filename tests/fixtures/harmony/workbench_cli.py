"""Development CLI launcher using the actual Harmony product workspace paths."""
import os
from opendirector_local.harmony_paths import HarmonyApplicationPaths
import opendirector_connection.discovery as discovery
import opendirector_connection.control as control
import opendirector_cli.client as client
from opendirector_cli.console import main

paths=HarmonyApplicationPaths(os.environ['OPENDIRECTOR_TEST_FILES_DIR'],os.environ['OPENDIRECTOR_TEST_CACHE_DIR']).application_paths()
for module in [discovery,control,client]:module.application_paths=lambda:paths
raise SystemExit(main())
