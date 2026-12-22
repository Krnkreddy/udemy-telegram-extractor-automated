"""
conftest.py — pytest configuration
=====================================

Ensures that the ``src/`` directory is on Python's import path
so that ``from udemy_scraper import ...`` works in tests.
"""

import sys
from pathlib import Path

# Add the src/ directory to the FRONT of the Python path so that
# the udemy_scraper PACKAGE (src/udemy_scraper/) is found before
# any legacy udemy_scraper.py file in Resourses/.
src_dir = str(Path(__file__).parent / "src")
if src_dir in sys.path:
    sys.path.remove(src_dir)
sys.path.insert(0, src_dir)

# Remove Resourses/ from sys.path if present to avoid the old
# udemy_scraper.py shadowing the new package.
resourses_dir = str(Path(__file__).parent / "Resourses")
if resourses_dir in sys.path:
    sys.path.remove(resourses_dir)
