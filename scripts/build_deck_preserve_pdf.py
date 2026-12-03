#!/usr/bin/env python3
"""Retain untouched source PDF pages alongside the newly exported additions."""
import sys
from pathlib import Path
from pypdf import PdfReader, PdfWriter

source, current = map(Path, sys.argv[1:3])
old, new = PdfReader(source), PdfReader(current)
if len(old.pages) not in [13,18] or len(new.pages) != 18:
    raise ValueError('Unexpected source or output page count')
out = PdfWriter()
for i, page in enumerate(new.pages):
    out.add_page(old.pages[i] if i < 13 and i not in [9,10] else page)
out.add_metadata({'/Title':'Learning What I Meant','/Author':'Devansh Shah'})
with current.open('wb') as f:
    out.write(f)
print('Preserved unchanged PDF pages; updated 10–11 and appended 14–18')
