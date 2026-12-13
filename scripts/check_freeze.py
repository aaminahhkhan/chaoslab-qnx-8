#!/usr/bin/env python3
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))
import freeze_check
sys.exit(freeze_check.main(sys.argv))
