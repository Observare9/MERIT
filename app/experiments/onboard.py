"""Compatibility entry for the desktop qualification engine."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from model_profiles import *

if __name__ == '__main__':
    import runpy
    runpy.run_module("model_profiles",run_name="__main__")
