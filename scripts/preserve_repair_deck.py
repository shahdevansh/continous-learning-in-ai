"""Keep original native objects and insert authored text, notes and new appendices."""
import json
import posixpath
import sys
from copy import deepcopy
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from lxml import etree as E

P = 'http://schemas.openxmlformats.org/presentationml/2006/main'
A = 'http://schemas.openxmlformats.org/drawingml/2006/main'
R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
REL = 'http://schemas.openxmlformats.org/package/2006/relationships'
CT = 'http://schemas.openxmlformats.org/package/2006/content-types'
NS = {'p': P, 'a': A}

def parse(z, name):
    return E.fromstring(z[name])

def xml(root):
    return E.tostring(root, encoding='UTF-8', xml_declaration=True)

def load(path):
    with ZipFile(path) as archive:
        return {key: archive.read(key) for key in archive.namelist()}

def named_shape(tree, name):
    matches = tree.xpath('.//p:sp[p:nvSpPr/p:cNvPr/@name=$name]', namespaces=NS, name=name)
    if len(matches) != 1:
        raise ValueError(f'Expected exactly one shape {name!r}')
    return matches[0]

def pptx(original_path, draft_path, updates):
    saved, draft = load(original_path), load(draft_path)
    for index, names in updates['shapes'].items():
        filename = f'ppt/slides/slide{index}.xml'
        original_xml = parse(saved, filename)
        edited_xml = parse(draft, filename)
        for name in names:
            node = named_shape(original_xml, name)
            body = node.find(f'{{{P}}}txBody')
            edited = named_shape(edited_xml, name).find(f'{{{P}}}txBody')
            node.replace(body, deepcopy(edited))
        saved[filename] = xml(original_xml)
    for index in updates['notes']:
        filename = f'ppt/notesSlides/notesSlide{index}.xml'
        saved[filename] = draft[filename]
    presentation = parse(saved, 'ppt/presentation.xml')
    slide_list = presentation.find(f'{{{P}}}sldIdLst')
    pres_rels = parse(saved, 'ppt/_rels/presentation.xml.rels')
    content_types = parse(saved, '[Content_Types].xml')
    known_parts = {row.get('PartName') for row in content_types}
    for index in updates['added']:
        slide_part = f'ppt/slides/slide{index}.xml'
        note_part = f'ppt/notesSlides/notesSlide{index}.xml'
        for part in (slide_part, note_part):
            saved[part] = draft[part]
            directory, basename = posixpath.split(part)
            rels_name = f'{directory}/_rels/{basename}.rels'
            saved[rels_name] = draft[rels_name]
        rid = f'repairSlide{index}'
        E.SubElement(pres_rels, f'{{{REL}}}Relationship', Id=rid, Type=f'{R}/slide', Target='/'+slide_part)
        slide_id = max(int(x.get('id')) for x in slide_list) + 1
        E.SubElement(slide_list, f'{{{P}}}sldId', id=str(slide_id), attrib={f'{{{R}}}id': rid})
        for node in parse(draft,'[Content_Types].xml'):
            part_name = node.get('PartName')
            if part_name in ('/'+slide_part,'/'+note_part) and part_name not in known_parts:
                content_types.append(deepcopy(node))
                known_parts.add(part_name)
    saved['ppt/presentation.xml'] = xml(presentation)
    saved['ppt/_rels/presentation.xml.rels'] = xml(pres_rels)
    saved['[Content_Types].xml'] = xml(content_types)
    with ZipFile(draft_path, 'w', ZIP_DEFLATED) as archive:
        for key, data in saved.items():
            archive.writestr(key, data)

def pdf(original_path, draft_path, updates):
    from pypdf import PdfReader, PdfWriter
    original, draft = PdfReader(original_path), PdfReader(draft_path)
    out = PdfWriter()
    changed = set(map(int, updates['shapes'])) | set(updates['added'])
    for n, page in enumerate(draft.pages, start=1):
        out.add_page(page if n in changed else original.pages[n-1])
    out.add_metadata({'/Title': 'Learning What I Meant', '/Author': 'Devansh Shah'})
    with open(draft_path,'wb') as stream:
        out.write(stream)

if __name__ == '__main__':
    source, candidate, edits = map(Path,sys.argv[1:])
    if source.suffix != candidate.suffix or source.resolve() == candidate.resolve():
        raise ValueError('Matching filetypes and a separate candidate are required')
    {'.pptx': pptx, '.pdf': pdf}[source.suffix](source,candidate,json.loads(edits.read_text()))
