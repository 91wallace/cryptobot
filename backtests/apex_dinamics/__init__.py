"""Compatibility shim for the archived Apex Dinamics research code.

The research package now lives in ``archived/apex_dinamics/backtests``. Legacy
scripts and tests still import ``backtests.apex_dinamics.<module>``; this
package extends its search path to the archived directory instead of
duplicating the code. New code should import from the archived path explicitly.
"""
from pathlib import Path

_ARCHIVED = Path(__file__).resolve().parents[2] / "archived" / "apex_dinamics" / "backtests"
if _ARCHIVED.is_dir() and str(_ARCHIVED) not in __path__:
    __path__.append(str(_ARCHIVED))
