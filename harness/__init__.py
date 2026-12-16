"""vaultone-harness."""
import os

HARNESS_DIR = os.path.dirname(os.path.realpath(__file__))
REPO_DIR = os.path.dirname(HARNESS_DIR)
DEFAULTS_DIR = os.path.join(HARNESS_DIR, "_defaults")
if not os.path.isdir(DEFAULTS_DIR):
    DEFAULTS_DIR = REPO_DIR
__version__ = "0.1.0"
