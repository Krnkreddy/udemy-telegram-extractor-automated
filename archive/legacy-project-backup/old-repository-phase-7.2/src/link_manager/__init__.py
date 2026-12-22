"""
link_manager alias package for udemy_link_manager.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Add src to sys.path
_root = Path(__file__).resolve().parent.parent
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

from udemy_link_manager import *
from udemy_link_manager.app import run_app
