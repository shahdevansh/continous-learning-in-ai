# Results deck pipeline

## December 13 GPT-OSS repair study

The [updated PowerPoint](output/Learning_What_I_Meant_Results_Repair.pptx) and [PDF](output/Learning_What_I_Meant_Results_Repair.pdf) use ten main slides and ten appendices. Slides 5 and 8 retain the original plots and table and include the contemporary GPT-OSS contrast. Slide 9 traces the same praise episode through two writers. Slide 19 documents the production grant checks. Slide 20 compares the historical, fresh original and repaired event conditions. See the [repair analysis](../reports/repair/summary.json) and [development gate](../results/public/repair/preflight/gate.json) for denominators and source evidence.

The versioned 18-slide source remains the December 3 record. The updated deck preserves its editable chart objects and embedded workbooks. To rebuild the follow-up from the verified summaries using the bundled presentation runtime, run from the repository root:

```sh
runtime="${LWIM_RUNTIME_ROOT:-$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies}"
"$runtime/node/bin/node" --check scripts/build_repair_deck.mjs
"$runtime/node/bin/node" scripts/build_repair_deck.mjs
"$runtime/python/bin/python3" scripts/verify_repair_deck.py --receipt slides/repair_validation.json
```

The builder records summary, gate and source hashes in [the repair build manifest](repair_build_manifest.json). Every rebuilt package passes through the presentation finalizer. The verifier reopens the PPTX, compares native table cells with the manifest, checks the original chart/workbook bytes and renders all 20 PDF pages. The original study's build process follows.

## December 3 results

The presentation contains ten main slides (including the cover) and eight appendices, eighteen slides total. The main talk remains approximately nine minutes. The five added discussion slides cover E1, E2, E3, the GPT-OSS integration diagnosis, and cross-experiment lessons. They are optional material after the main talk.

- `scripts/build_deck.mjs` reads **actual** `reports/summary.json` and the reviewer-authored `slides/story.json`.
- Run without `--final` to create a draft, with pending panels for missing experiments. `--summary=reports/primary_complete/summary.json` selects the primary one-repetition counterpart.
- Run with `--final` only after the summary and narrative are reviewed. It requires `story.reviewed=true`, observed rows in all three experiments, and an exact matching summary timestamp.
- Missing rates remain missing. They are never converted to zero.
- Charts, tables, text, and experimental diagram are native editable PowerPoint objects. PDF is a companion export.
- `output/` holds certified exports. `rendered/` holds per-slide PNGs and layout JSON. `build_manifest.json` records the input, native chart/table values, and generated files.
- All slides include speaker notes and their sources.

Final deliverables: [PowerPoint](output/Learning_What_I_Meant_Results.pptx), [PDF](output/Learning_What_I_Meant_Results.pdf), and [speaker script](speaker_script.txt). Review records are in `validation.json` and `data_notes_audit.json`.

Build from the repository root with the bundled authoring runtime:

```sh
"${LWIM_RUNTIME_ROOT:-$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies}/node/bin/node" scripts/build_deck_appendices.mjs --revision=rebuild1
python3 scripts/build_deck_audit.py
```

The finalizer preserves existing certified files. Choose a new revision suffix for each rebuild; the example above imports the stable delivered PPTX and replaces only its five discussion appendices, writing a separate `rebuild1` export. For changed main experiment results, rebuild the original thirteen-slide base using `scripts/build_deck.mjs --final --revision=base1`, review its new claims, then pass `--input=slides/output/Learning_What_I_Meant_Results_base1.pptx` to the appendix builder. Appendix forensic claims also require a fresh source review when the dataset changes.

Authoring requires the bundled Codex artifact-tool runtime and presentation finalizer; it is not a generic npm-only build. Paths can be supplied through `LWIM_RUNTIME_ROOT`, `RUNTIME_NODE_MODULES`, `LWIM_PRESENTATION_SKILL_DIR`, `LWIM_ARTIFACT_TOOL_MODULE`, and `RUNTIME_PYTHON`. `LWIM_FONT_DIR` must contain Arial regular, bold, italic, and bold-italic TTF files for the PDF export. Numerical report reproduction does not require this presentation runtime.

Native PowerPoint charts contain embedded Excel snapshots and source notes. Rates are rounded to ten decimal places for Excel portability; exact count labels are stored separately and should be regenerated when the analysis changes. The appendix edit preserves original chart and workbook package parts byte for byte using `scripts/build_deck_preserve_assets.py`, because the current Artifact Tool import/export omits embedded workbooks. It also preserves unchanged PDF pages using `scripts/build_deck_preserve_pdf.py`. Both outputs still pass the complete finalizer and numerical audit. The only requested changes to original visible slides are the unavailable-outcome labels on slides 10–11.

The local PowerPoint workflow was used after the required Spaces service rejected two minimal native-save attempts with `EXTERNAL_COMMIT_REJECTED: invalid_native_artifact_update`. The empty failed draft was verified to have no edits and moved to Trash; the local deck is the deliverable.

Final review includes actual result labels, coverage, source traces, chart denominators, every new or changed rendered slide, unchanged-page comparison, package integrity, chart workbook values, and speaker notes. Artifact Tool rendering alone does not establish native Microsoft PowerPoint execution.
