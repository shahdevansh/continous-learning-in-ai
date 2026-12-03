#!/usr/bin/env python3
"""Check the PPTX numbers and speaker notes against the build's source manifest."""
import json
import math
import posixpath
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
SLIDES = ROOT / 'slides'
NS = {'c': 'http://schemas.openxmlformats.org/drawingml/2006/chart',
      'a': 'http://schemas.openxmlformats.org/drawingml/2006/main',
      'p': 'http://schemas.openxmlformats.org/presentationml/2006/main',
      'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}
manifest = json.loads((SLIDES / 'build_manifest.json').read_text())
findings = []
expected = manifest['charts']
seen = []
seen_tables = []

def text(node):
    return ''.join(node.itertext()) if node is not None else ''

pptx_path = Path(manifest['pptx'])
if not pptx_path.is_absolute():
    pptx_path = ROOT / pptx_path
with ZipFile(pptx_path) as z:
    for i in range(1, len(manifest['slides']) + 1):
        slide_path = f'ppt/slides/slide{i}.xml'
        slide = ET.fromstring(z.read(slide_path))
        for table in slide.findall('.//a:tbl', NS):
            values = []
            for row in table.findall('a:tr', NS):
                values.append(['\n'.join(''.join(t.text or '' for t in p.findall('.//a:t', NS))
                                          for p in cell.findall('a:txBody/a:p', NS))
                               for cell in row.findall('a:tc', NS)])
            seen_tables.append({'slide': i, 'values': values})
        relpath = f'ppt/slides/_rels/slide{i}.xml.rels'
        rels = {e.attrib['Id']: e.attrib['Target'] for e in ET.fromstring(z.read(relpath))}
        for frame in slide.findall('.//c:chart', NS):
            target = rels[frame.attrib['{' + NS['r'] + '}id']]
            cp = target.lstrip('/') if target.startswith('/') else posixpath.normpath(posixpath.join('ppt/slides', target))
            root = ET.fromstring(z.read(cp))
            series = []
            for ser in root.findall('.//c:ser', NS):
                vals = ser.find('c:val', NS)
                if vals is None:
                    vals = ser.find('c:yVal', NS)
                points = {int(p.attrib['idx']): float(p.findtext('c:v', namespaces=NS))
                          for p in vals.findall('.//c:pt', NS)}
                count_el = vals.find('.//c:ptCount', NS)
                count = int(count_el.attrib['val']) if count_el is not None else len(points)
                values = [points.get(j) for j in range(count)]
                series.append(values)
            seen.append({'slide': i, 'series': series})
        notes_path = f'ppt/notesSlides/notesSlide{i}.xml'
        if notes_path not in z.namelist():
            findings.append(f'Slide {i}: no speaker notes part')
        else:
            notes = ' '.join(t.text or '' for t in ET.fromstring(z.read(notes_path)).findall('.//a:t', NS))
            if 'Notes' not in notes or 'Sources' not in notes:
                findings.append(f'Slide {i}: Notes/Sources heading missing')
            if '[object Object]' in notes:
                findings.append(f'Slide {i}: malformed notes')
    if len(seen) != len(expected):
        findings.append(f'Chart count {len(seen)} differs from source manifest {len(expected)}')
    for idx, (actual, source) in enumerate(zip(seen, expected), 1):
        if actual['slide'] != source['slide']:
            findings.append(f'Chart {idx}: wrong slide')
        ev = [s['values'] for s in source['series']]
        if len(ev) != len(actual['series']):
            findings.append(f'Chart {idx}: series count mismatch')
        for si, (a, e) in enumerate(zip(actual['series'], ev), 1):
            if len(a) != len(e):
                findings.append(f'Chart {idx}, series {si}: point count mismatch')
            for j, (av, ex) in enumerate(zip(a, e)):
                ok = av is None and ex is None or av is not None and ex is not None and math.isclose(av, ex, rel_tol=1e-10, abs_tol=1e-10)
                if not ok:
                    findings.append(f'Chart {idx}, series {si}, point {j}: {av} != {ex}')
    expected_tables = manifest.get('tables', [])
    if expected_tables:
        if len(seen_tables) != len(expected_tables):
            findings.append('Native table count differs from build inputs')
        for actual, source in zip(seen_tables, expected_tables):
            if actual['slide'] != source['slide'] or actual['values'] != source['values']:
                findings.append(f"Table on slide {source['slide']} differs from source values")

result = {'status': 'pass' if not findings else 'fail', 'slides': len(manifest['slides']),
          'charts': len(seen), 'chart_source_values_verified': sum(len(s['values']) for c in expected for s in c['series']),
          'speaker_notes_checked': len(manifest['slides']), 'findings': findings,
          'native_tables_checked': len(expected_tables),
          'table_cells_verified': sum(len(row) for t in expected_tables for row in t['values']),
          'claim_boundary': 'Checks stored chart values against build inputs and notes presence; visual and source interpretation review are separate.'}
(SLIDES / 'data_notes_audit.json').write_text(json.dumps(result, indent=2))
print(json.dumps(result, indent=2))
raise SystemExit(0 if not findings else 1)
