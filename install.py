#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Install netsuite-team-collab and its skill packs on this machine.

  git clone https://github.com/owh-hwo/netsuite-team-collab.git
  python3 netsuite-team-collab/install.py            (Windows: python)

Same options as skills/netsuite-team-collab/install.py (--dry-run, --packs, --deps, ...).
"""
import runpy
import sys
from pathlib import Path

target = Path(__file__).resolve().parent / "skills" / "netsuite-team-collab" / "install.py"
sys.argv[0] = str(target)
runpy.run_path(str(target), run_name="__main__")
