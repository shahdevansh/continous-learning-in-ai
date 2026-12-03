#!/usr/bin/env python3
"""Retain original 13-slide package assets after the authoring runtime round trip.

The runtime currently omits embedded chart workbooks during import/export. Copy
the original native chart and workbook bytes instead of replacing their data.
Also retain the original slide/master/layout parts for an exact template match.
The only old visible changes are the explicitly requested missingness labels.
"""
import re
import sys
from pathlib import Path
from xml.etree import ElementTree as E
from zipfile import ZipFile, ZIP_DEFLATED

source, candidate = map(Path, sys.argv[1:3])
with ZipFile(source) as z:
    old = {n: z.read(n) for n in z.namelist()}
with ZipFile(candidate) as z:
    new = {n: z.read(n) for n in z.namelist()}

def preserve(name):
    if name.startswith(('ppt/slides/charts/', 'ppt/slideMasters/', 'ppt/slideLayouts/',
                        'ppt/theme/', 'ppt/notesMasters/', 'ppt/embeddings/')):
        return True
    m = re.fullmatch(r'ppt/(?:slides/(?:_rels/)?slide|notesSlides/(?:_rels/)?notesSlide)(\d+)\.xml(?:\.rels)?', name)
    return bool(m and int(m.group(1)) <= 13)

for name, data in old.items():
    if preserve(name):
        if name in ['ppt/slides/slide10.xml', 'ppt/slides/slide11.xml'] or name.startswith('ppt/notesSlides/notesSlide'):
            text = data.decode('utf-8-sig')
            text = (text.replace('96 provider failures', '96 unavailable outcomes')
                        .replace('API errors', 'Unavailable')
                        .replace('provider-failed rows', 'unavailable rows')
                        .replace('Provider failures affect', 'Unavailable outcomes affect')
                        .replace('excluded for provider failure', 'excluded for unavailable outcomes'))
            data = text.encode('utf-8')
        new[name] = data

ns = 'http://schemas.openxmlformats.org/package/2006/content-types'
E.register_namespace('', ns)
ct = E.fromstring(new['[Content_Types].xml'])
keys = {(n.tag, n.get('PartName') or n.get('Extension')) for n in ct}
for n in E.fromstring(old['[Content_Types].xml']):
    key = n.tag, n.get('PartName') or n.get('Extension')
    if key not in keys:
        ct.append(n)
        keys.add(key)
new['[Content_Types].xml'] = E.tostring(ct, encoding='utf-8', xml_declaration=True)
with ZipFile(candidate, 'w', ZIP_DEFLATED) as z:
    for name, data in new.items():
        z.writestr(name, data)
print('Preserved original slide assets, native charts, and embedded Excel workbooks')
