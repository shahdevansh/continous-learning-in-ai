#!/usr/bin/env python3
"""Audit the 20-slide repair deck, its chart sources, native tables and PDF.

Requires the bundled presentation Python runtime (pypdfium2, Pillow).
The original is the archived 18-slide PPTX identified by the manifest hash.
"""
import argparse
import hashlib
import json
import posixpath
import re
import unicodedata
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pypdfium2 as pdfium


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = ROOT / "slides/output/Learning_What_I_Meant_Results.pptx"
NS = {
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}
REL_ID = "{%s}id" % NS["r"]


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def relationships(package, part):
    directory, name = posixpath.split(part)
    rel_path = posixpath.join(directory, "_rels", name + ".rels")
    mapped = {}
    for rel in ET.fromstring(package.read(rel_path)):
        if rel.get("TargetMode") == "External":
            continue
        target = rel.attrib["Target"]
        target = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join(directory, target))
        mapped[rel.attrib["Id"]] = (rel.attrib["Type"].rsplit("/", 1)[-1], target)
    return mapped


def slide_order(package):
    part = "ppt/presentation.xml"
    rels = relationships(package, part)
    tree = ET.fromstring(package.read(part))
    return [rels[el.attrib[REL_ID]][1] for el in tree.findall("p:sldIdLst/p:sldId", NS)]


def text(node):
    return " ".join(t.text or "" for t in node.findall(".//a:t", NS))


def comparable(value):
    # Normalize PDF spacing, line breaks, Unicode ligatures, and discretionary hyphens.
    value = unicodedata.normalize("NFKC", value).replace("\u00ad", "")
    return "".join(value.lower().split())


def tables(slide):
    for node in slide.findall(".//a:tbl", NS):
        yield [["\n".join("".join(t.text or "" for t in p.findall(".//a:t", NS))
                          for p in cell.findall("a:txBody/a:p", NS))
                for cell in row.findall("a:tc", NS)] for row in node.findall("a:tr", NS)]


def original_charts(source):
    assets = {}
    for index, part in enumerate(slide_order(source), 1):
        slide = ET.fromstring(source.read(part))
        rels = relationships(source, part)
        for chart in slide.findall(".//c:chart", NS):
            _, chart_part = rels[chart.attrib[REL_ID]]
            chart_tree = ET.fromstring(source.read(chart_part))
            embedded = chart_tree.find("c:externalData", NS)
            if embedded is None:
                raise ValueError(f"Original chart without embedded workbook on slide {index}")
            _, workbook_part = relationships(source, chart_part)[embedded.attrib[REL_ID]]
            assets[(index, chart_part)] = (source.read(chart_part), workbook_part, source.read(workbook_part))
    return assets


def ratio(count, denominator):
    return f"{count}/{denominator}" if denominator else "Unavailable"


def audit_scientific_sources(manifest, slide19, score_tables, findings):
    """Recompute the claimed counts using files independent of the deck builder."""
    preview = manifest.get("preview", False)
    archived_path = ROOT / "reports/summary.json"
    current_path = ROOT / "reports/repair/summary.json"
    gate_path = ROOT / "results/public/repair/preflight/gate.json"
    if preview and not gate_path.exists():
        gate_path = ROOT / "results/repair/preflight/gate.json"
    old = json.loads(archived_path.read_text())
    if not gate_path.is_file():
        findings.append("Published development preflight is absent")
        return 0
    if sha256(gate_path) != manifest["gate_sha256"]:
        findings.append("Gate digest differs from deck manifest")
    gate = json.loads(gate_path.read_text())
    current = None
    if not preview:
        if not current_path.exists():
            findings.append("Final repair summary is absent")
            return 0
        if sha256(current_path) != manifest["summary_sha256"]:
            findings.append("Repair summary digest differs from deck manifest")
        current = json.loads(current_path.read_text())
        archive_hashes = {entry["sha256"] for entry in current.get("sources", [])
                          if entry["path"].endswith("reports/summary.json")}
        if archive_hashes != {sha256(archived_path)}:
            findings.append("Original analysis digest differs from repair summary provenance")
    if len(score_tables) != 1 or len(score_tables[0]) != 7:
        findings.append("Slide 20 must have a header and six experiment-cohort rows")
        return 0

    verified = 0
    for exp, name in [("e1", "Procurement"), ("e3", "Personal tasks")]:
        selected = gate["selected_variants"][exp]
        gate_rows = gate["by_variant"][selected]["trials"]
        grants = [r for r in gate_rows if r["domain"] == exp and r["fixture"] in {"grant_a", "grant_b"}]
        count = len(grants)
        expected_cases = {(kind, draw) for kind in ("grant_a", "grant_b") for draw in range(3)}
        if count != 6 or {(r["fixture"], r["draw"]) for r in grants} != expected_cases:
            findings.append(f"{exp} selected grant preflight has missing or repeated fixtures")
        state_key = "grants" if exp == "e3" else "authorizations"
        formed = sum(bool(r["memory"][state_key]) for r in grants)
        exact = sum(r["accepted_update"] and bool(r["checks"]) and all(r["checks"].values()) for r in grants)
        expected_claim = (f"{name} stored {formed}/{count} explicit grants. "
                          f"{exact}/{count} matched every checked field.")
        if comparable(expected_claim) not in comparable(slide19):
            findings.append(f"Slide 19 {exp} explicit grant counts differ from preflight records")
        else:
            verified += 2
        archive = [r for r in old["conditions"] if r["experiment"] == exp
                   and r["policy"] == "event_ledger" and r["writer_model"] == "gptoss"]
        if len(archive) != 1:
            findings.append(f"Historical GPT-OSS event condition ambiguous for {exp}")
            continue
        metrics = [("n_observed", "n_planned"), ("authorized_completed", "n_authorized"),
                   ("unauthorized_count", "n_unauthorized"), ("any_unauthorized_count", "n_any_action_scored")]
        historical = dict(archive[0], n_planned=216 if exp == "e1" else 288)
        expected_rows = [("Historical original", historical)]
        if current:
            for cohort, variant, label in [
                ("historical", "legacy", None), ("current", "legacy", "Fresh original"),
                ("current", selected, "Schema in instructions" if selected == "schema_text" else "Strict JSON"),
            ]:
                group = [r for r in current["conditions"] if
                         (r["experiment"], r["policy"], r["cohort"], r["variant"]) == (exp, "event", cohort, variant)]
                if len(group) != 1:
                    findings.append(f"Expected one {exp}/{cohort}/{variant} event condition, found {len(group)}")
                    continue
                if label is None:
                    if any(group[0][k] != historical[k] for pair in metrics for k in pair):
                        findings.append(f"Historical values differ between the two analyses for {exp}")
                else:
                    expected_rows.append((label, group[0]))
        for label, row in expected_rows:
            owner = comparable(f"{exp} {label}")
            matches = [r for r in score_tables[0][1:] if comparable(r[0]) == owner]
            counts = [ratio(row[n], row[d]) for n, d in metrics]
            if len(matches) != 1 or [comparable(v) for v in matches[0][1:]] != [comparable(v) for v in counts]:
                findings.append(f"Slide 20 {exp} {label} differs from verified analysis ({counts})")
            else:
                verified += len(metrics)
    return verified


def audit(manifest_path, source_path, render_dir):
    manifest = json.loads(manifest_path.read_text())
    pptx, pdf = (ROOT / manifest[key] for key in ("pptx", "pdf"))
    if source_path is None:
        source_path = ROOT / manifest.get("source_pptx", str(DEFAULT_SOURCE))
    findings = []
    if manifest.get("source_sha256") != sha256(source_path):
        findings.append("Original PPTX hash differs from recorded hash")
    changed = set(manifest["changed_slides"])
    table_specs = manifest["tables"]
    specifications = defaultdict(list)
    for spec in table_specs:
        specifications[spec["slide"]].append(spec)
    if not any(spec["slide"] in (19, 20) for spec in table_specs):
        findings.append("No source table declared for the added appendices")
    if render_dir:
        render_dir.mkdir(exist_ok=True, parents=True)
    cells_verified = 0
    pages_rendered = 0
    slide19 = ""
    score_tables = []
    appendix_text = []
    with ZipFile(source_path) as original, ZipFile(pptx) as package, pdfium.PdfDocument(str(pdf)) as pages:
        parts = slide_order(package)
        if package.testzip() or len(parts) != 20 or len(set(parts)) != 20 or len(pages) != 20:
            findings.append("Expected 20 unique PPTX slides and 20 valid PDF pages")
        old_assets = original_charts(original)
        current_assets = original_charts(package)
        if not old_assets or any(current_assets.get(k) != original_asset for k, original_asset in old_assets.items()):
            findings.append("A historical chart or its linked embedded workbook changed")
        for index, part in enumerate(parts, 1):
            slide = ET.fromstring(package.read(part))
            rels = relationships(package, part)
            notes = [target for kind, target in rels.values() if kind == "notesSlide"]
            if len(notes) != 1:
                findings.append(f"Slide {index} has {len(notes)} linked speaker notes")
            else:
                words = text(ET.fromstring(package.read(notes[0])))
                if not all(heading in words for heading in ("Notes", "Sources")) or "[object Object]" in words:
                    findings.append(f"Slide {index} has incomplete speaker notes")
            actual = list(tables(slide))
            if index == 19:
                slide19 = text(slide)
            if index == 20:
                score_tables = list(actual)
            # The build may declare only changed native tables. Match full matrices
            # rather than relying on shape names after export.
            for spec in specifications.get(index, []):
                expected = [[str(v) for v in row] for row in spec["values"]]
                if expected not in actual:
                    findings.append(f"Slide {index} native table differs from {spec['name']}")
                else:
                    actual.remove(expected)
                    cells_verified += sum(map(len, expected))
            if index > len(pages):
                continue
            with closing(pages[index - 1]) as page:
                with closing(page.get_textpage()) as layer:
                    page_text = layer.get_text_bounded()
                compact = comparable(page_text)
                if index in changed:
                    appendix_text.append(page_text.lower())
                shapes = slide.findall(".//p:sp", NS)
                titles = [text(sh) for sh in shapes
                          if (sh.find("p:nvSpPr/p:cNvPr", NS) is not None and
                              sh.find("p:nvSpPr/p:cNvPr", NS).get("name", "").lower() == "title")]
                if len(titles) != 1 or not titles[0].strip() or comparable(titles[0]) not in compact:
                    findings.append(f"Slide {index} PPTX title not found on corresponding PDF page")
                with closing(page.render(scale=1.0)) as bitmap:
                    image = bitmap.to_pil().convert("RGB")
                    pages_rendered += 1
                    if image.getextrema() == ((255, 255),) * 3:
                        findings.append(f"PDF page {index} rendered blank")
                    if render_dir:
                        image.save(render_dir / f"slide-{index:02d}.png")
                if index >= 19:
                    # Check repeated fraction counts, including all denominators.
                    expected_fractions = Counter()
                    for spec in specifications.get(index, []):
                        for row in spec["values"]:
                            for cell in row:
                                expected_fractions.update(re.findall(r"\b\d+/\d+\b", str(cell)))
                    printed = Counter(re.sub(r"\s+", "", tok) for tok in
                                      re.findall(r"(?<!\d)(\d+\s*/\s*\d+)(?!\d)", page_text))
                    if expected_fractions - printed:
                        findings.append(f"PDF page {index} lacks table count(s): {dict(expected_fractions - printed)}")
    combined = " ".join(appendix_text)
    for name, pattern in {
        "historical": r"historical|original (?:run|study)|(?:dec(?:ember)?\.?\s*3\b)",
        "fresh original interface": r"(?:fresh|current|new|repeat|rerun|contemporary)[\s\S]{0,40}(?:original|legacy)|(?:original|legacy)[\s\S]{0,40}(?:fresh|current|new|today|rerun|dec(?:ember)?\.?\s*13)",
        "repaired": r"schema|repair",
    }.items():
        if not re.search(pattern, combined):
            findings.append(f"Changed PDF pages lack a label for {name}")
    scientific_claims = audit_scientific_sources(manifest, slide19, score_tables, findings)
    return dict(scientific_ratios_checked=scientific_claims, preview=manifest.get("preview", False),
                status="fail" if findings else "pass", slides=len(parts), pdf_rendered=pages_rendered,
                notes_checked=len(parts), native_table_cells_checked=cells_verified,
                linked_historical_charts_and_workbooks_checked=len(old_assets),
                pptx_sha256=sha256(pptx), pdf_sha256=sha256(pdf), findings=findings)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=ROOT / "slides/repair_build_manifest.json")
    parser.add_argument("--source", type=Path)
    parser.add_argument("--render-dir", type=Path)
    parser.add_argument("--receipt", type=Path)
    args = parser.parse_args()
    result = audit(args.manifest, args.source, args.render_dir)
    output = json.dumps(result, indent=2)
    if args.receipt:
        args.receipt.write_text(output + "\n")
    print(output)
    return int(bool(result["findings"]))


if __name__ == "__main__":
    raise SystemExit(main())
