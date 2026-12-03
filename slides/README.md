# Results deck pipeline

The presentation contains ten main slides (including the cover) and three appendices. Speaker cues total approximately 9 minutes 10 seconds before questions.

- `scripts/build_deck.mjs` reads **actual** `reports/summary.json` and the reviewer-authored `slides/story.json`.
- Run without `--final` to create a draft, with pending panels for missing experiments. `--summary=reports/primary_complete/summary.json` selects the primary one-repetition counterpart.
- Run with `--final` only after the summary and narrative are reviewed. It requires `story.reviewed=true`, observed rows in all three experiments, and an exact matching summary timestamp.
- Missing rates remain missing. They are never converted to zero.
- Charts, tables, text, and experimental diagram are native editable PowerPoint objects. PDF is a companion export.
- `output/` holds certified exports. `rendered/` holds per-slide PNGs and layout JSON. `build_manifest.json` records the input, native chart/table values, and generated files.
- All slides include speaker notes and their sources.

Final deliverables: [PowerPoint](output/Learning_What_I_Meant_Results.pptx), [PDF](output/Learning_What_I_Meant_Results.pdf), and [speaker script](speaker_script.txt). The final exported deck passed all thirteen-page PDF review, native PowerPoint checks, embedded Excel data inspection, and the numerical audit in `validation.json`.

Build from the repository root with the bundled authoring runtime:

```sh
"${LWIM_RUNTIME_ROOT:-$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies}/node/bin/node" scripts/build_deck.mjs --final --revision=rebuild1
python3 scripts/build_deck_audit.py
```

The finalizer preserves existing certified files. Choose a new revision suffix for each rebuild; the example above writes a separate `rebuild1` export.

Authoring requires the bundled Codex artifact-tool runtime and presentation finalizer; it is not a generic npm-only build. Paths can be supplied through `LWIM_RUNTIME_ROOT`, `RUNTIME_NODE_MODULES`, `LWIM_PRESENTATION_SKILL_DIR`, `LWIM_ARTIFACT_TOOL_MODULE`, and `RUNTIME_PYTHON`. `LWIM_FONT_DIR` must contain Arial regular, bold, italic, and bold-italic TTF files for the PDF export. Numerical report reproduction does not require this presentation runtime.

Native PowerPoint charts contain embedded Excel snapshots and source notes. Rates are rounded to ten decimal places for Excel portability; exact count labels are stored separately and should be regenerated when the analysis changes.

The local PowerPoint workflow was used after the required Spaces service rejected two minimal native-save attempts with `EXTERNAL_COMMIT_REJECTED: invalid_native_artifact_update`. The empty failed draft was verified to have no edits and moved to Trash; the local deck is the deliverable.

Final review must include the real result labels, coverage, source trace, chart denominators, all thirteen rendered slides, package integrity, layout, chart workbook values, and speaker notes. Artifact-tool rendering alone does not establish native Microsoft PowerPoint execution.
