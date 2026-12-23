"""Repair of the alignment cells that the gap filler of MS-DIAL 5 left at 0 (docs/repair-gap-filled-zeros.md).

units.py    which finished units there are, from the campaign ledgers (opened read only)
engine.py   builds and starts csharp/, which decides every cell and writes the corrected tables
reports.py  makes QA and publication report again from the corrected tables, with MS-DIAL Interactive's own functions
"""

TOOL = "repair-gap-filled-zeros"
VERSION = "1.0.0"
