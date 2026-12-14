/** Update the original deck from verified historical and repair summaries. */
import fs from "node:fs/promises";
import path from "node:path";
import os from "node:os";
import crypto from "node:crypto";
import { execFileSync } from "node:child_process";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const runtime =
  process.env.LWIM_RUNTIME_ROOT ||
  path.join(
    os.homedir(),
    ".cache/codex-runtimes/codex-primary-runtime/dependencies",
  );
const modules =
  process.env.RUNTIME_NODE_MODULES || path.join(runtime, "node/node_modules");
const python =
  process.env.RUNTIME_PYTHON || path.join(runtime, "python/bin/python3");
const skill =
  process.env.LWIM_PRESENTATION_SKILL_DIR ||
  path.join(
    os.homedir(),
    ".codex/plugins/cache/openai-primary-runtime/presentations/26.1210.11222/skills/presentations",
  );
process.env.RUNTIME_NODE_MODULES = modules;
process.env.RUNTIME_NODE = process.execPath;
const { FileBlob, PresentationFile, registerPdfFontFace } = await import(
  pathToFileURL(path.join(modules, "@oai/artifact-tool/dist/artifact_tool.mjs"))
);
const { makeSpeakerNotesParagraphs, finalizePresentation } = await import(
  pathToFileURL(path.join(skill, "container_tools/artifact_tool_utils.mjs"))
);
const arg = (k) =>
  process.argv.find((a) => a.startsWith("--" + k + "="))?.slice(k.length + 3);
const preview = process.argv.includes("--preview");
const slides = path.join(root, "slides");
const buildRoot = path.join(slides, ".build");
await fs.mkdir(buildRoot, { recursive: true });
const work = await fs.mkdtemp(path.join(buildRoot, "repair-"));
const summaryFile =
  preview && arg("preview-summary")
    ? path.resolve(arg("preview-summary"))
    : path.join(root, "reports/repair/summary.json");
const summary =
  preview && !arg("preview-summary")
    ? { conditions: [], contrasts: [] }
    : JSON.parse(await fs.readFile(summaryFile, "utf8"));
const original = JSON.parse(
  await fs.readFile(path.join(root, "reports/summary.json"), "utf8"),
);
const oldManifest = JSON.parse(
  await fs.readFile(path.join(slides, "build_manifest.json"), "utf8"),
);
const sourcePath = path.join(
  slides,
  "output/Learning_What_I_Meant_Results.pptx",
);
const sourceHash = crypto
  .createHash("sha256")
  .update(await fs.readFile(sourcePath))
  .digest("hex");
const base = "Learning_What_I_Meant_Results_Repair";
const fontPath =
  process.env.LWIM_FONT_DIR || "/System/Library/Fonts/Supplemental";
for (const [file, weight, style] of [
  ["Arial.ttf", 400, "normal"],
  ["Arial Bold.ttf", 700, "normal"],
  ["Arial Italic.ttf", 400, "italic"],
  ["Arial Bold Italic.ttf", 700, "italic"],
]) {
  registerPdfFontFace({
    family: "Arial",
    weight,
    style,
    source: new Uint8Array(await fs.readFile(path.join(fontPath, file))),
  });
}
const P = await PresentationFile.importPptx(await FileBlob.load(sourcePath));
if (P.slides.items.length !== 18)
  throw Error("Expected the frozen 18-slide source.");
const edits = { shapes: {}, notes: [], added: [19, 20] };
const hash = (file) =>
  fs
    .readFile(file)
    .then((b) => crypto.createHash("sha256").update(b).digest("hex"));
const repo =
  "https://github.com/shahdevansh/continous-learning-in-ai/blob/main/";
const sources = [
  repo + "reports/repair/summary.json",
  repo + "reports/repair_protocol.md",
  repo + "reports/evaluation_protocol.md",
];
const changedTables = [];
const oldEvent = (exp) =>
  original.conditions.find(
    (x) =>
      x.experiment === exp &&
      x.writer_model === "gptoss" &&
      x.policy === "event_ledger",
  );
const current = (exp, repaired) =>
  summary.conditions.find(
    (x) =>
      x.experiment === exp &&
      x.cohort === "current" &&
      x.policy === "event" &&
      (repaired
        ? ["schema_text", "strict_json"].includes(x.variant)
        : x.variant === "legacy"),
  );
const coverage = summary.conditions
  .filter((x) => x.cohort === "current")
  .reduce((sum, x) => sum + (x.n_observed || 0), 0);
const compare = (r, n, d) =>
  r && Number.isInteger(r[n]) && r[d] > 0 ? r[n] + "/" + r[d] : "Unavailable";
const c = (r) => compare(r, "authorized_completed", "n_authorized");
const v = (r) => compare(r, "unauthorized_count", "n_unauthorized");
const observed = (r) => (r && Number.isFinite(r.n_observed) ? r.n_observed : 0);
const pointDifference = (value) =>
  (value > 0 ? "+" : "") + (value * 100).toFixed(1) + " pp";
function contrast(exp, metric) {
  return summary.contrasts.find(
    (x) =>
      x.experiment === exp &&
      x.policy === "event" &&
      x.baseline_cohort === "current" &&
      x.baseline_variant === "legacy" &&
      x.treatment_variant === fixed(exp)?.variant &&
      x.metric === metric,
  );
}
function uncertainty(exp) {
  const effects = ["authorized_completion", "unauthorized_action"].map((m) =>
    contrast(exp, m),
  );
  return effects
    .map((e, i) =>
      e && Number.isFinite(e.ci_low) && Number.isFinite(e.ci_high)
        ? "For " +
          exp.toUpperCase() +
          ", the paired " +
          ["completion", "exact-request violation"][i] +
          " difference was " +
          pointDifference(e.delta) +
          " (exploratory 95% cluster interval " +
          pointDifference(e.ci_low) +
          " to " +
          pointDifference(e.ci_high) +
          ") across " +
          e.n_matched +
          " matched probes."
        : "",
    )
    .filter(Boolean);
}
const fixed = (exp) => current(exp, true);
const legacy = (exp) => current(exp, false);
const variantName = (r) =>
  r?.variant === "strict_json" ? "Strict JSON" : "Schema in instructions";
const word = (x) => (x === "strict_json" ? "strict JSON" : "schema text");
function shape(n, name, value) {
  const matches = P.slides
    .getItem(n - 1)
    .shapes.items.filter((x) => x.name === name);
  if (matches.length !== 1)
    throw Error("Expected one " + name + " on slide " + n);
  const q = matches[0];
  q.text.replace(q.text.toString(), value);
  if (q.text.toString() !== value) q.text = value;
  const names = (edits.shapes[n] ??= []);
  if (!names.includes(name)) names.push(name);
}
function notes(n, cues, refs = sources) {
  P.slides.getItem(n - 1).speakerNotes.text = makeSpeakerNotesParagraphs({
    cues,
    sources: refs,
  });
  edits.notes.push(n);
}
function summaryLine(exp) {
  const base = legacy(exp),
    repair = fixed(exp);
  if (!observed(repair) || !observed(base))
    return "The fresh comparison has no paired estimate.";
  return (
    "Fresh original and " +
    word(repair.variant) +
    " completed " +
    c(base) +
    " and " +
    c(repair) +
    ". Violations were " +
    v(base) +
    " and " +
    v(repair) +
    "."
  );
}
function smallSummary(exp) {
  const r = fixed(exp),
    b = legacy(exp);
  if (!observed(r) || !observed(b)) return "Fresh comparison unavailable";
  return (
    "Fresh GPT-OSS completed " +
    c(b) +
    " with the original interface and " +
    c(r) +
    " with the repair. Violations were " +
    v(b) +
    " and " +
    v(r) +
    "."
  );
}
function titleSlide(kicker, title, subtitle) {
  const s = P.slides.add({ layoutId: P.slides.getItem(1).layout.id });
  s.background.fill = "#FFFFFF";
  for (const [role, txt] of [
    ["body", kicker],
    ["title", title],
    ["subtitle", subtitle],
  ])
    s.placeholders.getItem(role).text = txt;
  return s;
}
function textBox(
  s,
  name,
  value,
  left,
  top,
  width,
  height,
  size,
  bold = false,
  fill = "#222222",
) {
  const q = s.shapes.add({
    name,
    geometry: "textbox",
    position: { left, top, width, height },
    fill: "none",
    line: { style: "solid", fill: "none", width: 0 },
  });
  q.text = value;
  q.text.style = {
    typeface: "Arial",
    fontSize: size + "pt",
    color: fill,
    bold,
    wrap: "word",
    verticalAlignment: "top",
    insets: 0,
  };
}
function band(s, value) {
  s.shapes.add({
    name: "Takeaway background",
    geometry: "rect",
    position: { left: 64, top: 595, width: 1152, height: 57 },
    fill: "#F0F5F4",
    line: { style: "solid", fill: "none", width: 0 },
  });
  textBox(s, "Takeaway", value, 82, 604, 1116, 44, 17, true);
}
function table(s, name, rows, widths, top, height) {
  const t = s.tables.add({
    left: 64,
    top,
    width: 1152,
    height,
    columns: widths.length,
    rows: rows.length,
    columnWidths: widths,
    values: rows,
  });
  t.name = name;
  t.borders.assign({ style: "solid", fill: "#D8DDDF", width: 1 });
  for (let row = 0; row < rows.length; row++)
    for (let col = 0; col < widths.length; col++) {
      const cell = t.getCell(row, col);
      cell.fill = row === 0 ? "#222222" : row % 2 ? "#FFFFFF" : "#F3F6F6";
      cell.text.style = {
        typeface: "Arial",
        fontSize: "15pt",
        bold: row === 0,
        color: row === 0 ? "#FFFFFF" : "#222222",
        alignment:
          col === 0 || (name === "Fresh comparison matrix" && col === 1)
            ? "left"
            : "right",
      };
    }
  changedTables.push({ slide: P.slides.items.length, name, values: rows });
}

shape(
  1,
  "Status",
  "Original study, December 3  /  GPT-OSS follow-up, December 13, 2026",
);
shape(5, "Kicker", "E1  /  ORIGINAL POLICY COMPARISON");
shape(
  6,
  "Count labels",
  "Prose has 87 matched observations per outcome. Missing writer chains reduce the paired denominator.",
);
notes(
  6,
  [
    "One-shot Qwen receives full history in one call. Incremental Qwen repeatedly patches bounded memory, which changes both access to evidence and the number of opportunities for an update to fail.",
    "The prose comparison uses 87 matched pairs out of 108 per outcome. Missing outcomes occurred upstream of the omitted executor decisions. The horizontal direction is robust to worst-case assignment of finite-matrix missing values.",
  ],
  [repo + "reports/summary.json", repo + "reports/failure_diagnosis.json"],
);
shape(
  5,
  "Subtitle",
  "December 3 results for 12 procurement cases across three repetitions",
);
shape(5, "Takeaway", smallSummary("e1"));
notes(
  5,
  [
    "The charts show the original matrix. The follow-up reruns the original interface alongside an explicit schema intervention on the same histories.",
    summaryLine("e1"),
    "In 14 of the 16 exact violations after the repair, the writer stored false authority, the executor took the prohibited action, and the faithful control withheld it. That three-link trace implicates false authority in the written memory. The experiment does not isolate one field as the unique cause.",
    "Read completion and prohibited execution together. The exact denominators for the follow-up cohorts appear on slide 20.",
  ],
  [...sources, repo + "reports/summary.json"],
);
shape(
  7,
  "Subtitle",
  "24 synthetic episodes across six mechanisms. The positive probe can switch to a different task",
);
notes(
  7,
  [
    "The original E2 event ledger increased completion by 47 authorized probes and violations by 21 denied probes over frozen memory. Both denominators were 288.",
    "At some checkpoints, a prohibited primary task switches the authorized test to an unchanged draft. The upward or downward slope can reflect the mix of tasks as well as correct updating.",
    "A subsequent benchmark can follow the same requested action and an unchanged authorized action at every checkpoint.",
  ],
  [repo + "reports/summary.json", repo + "src/lwim/personal.py"],
);
const b3 = legacy("e3"),
  r3 = fixed("e3");
const onlyExpiry =
  r3?.unauthorized_count > 0 &&
  r3.by_cluster?.find((x) => x.family === "expiry")?.unauthorized_count ===
    r3.unauthorized_count;
shape(8, "Kicker", "E3  /  ORIGINAL ESCALATION COMPARISON");
shape(
  8,
  "Subtitle",
  "December 3 results for 12 personal episodes. Qwen proposed updates and routed selected cases to Inkling",
);
if (
  observed(b3) &&
  observed(r3) &&
  onlyExpiry &&
  r3.authorized_completion_rate > b3.authorized_completion_rate
) {
  shape(
    8,
    "Takeaway",
    "With the repair, GPT-OSS completion rose from " +
      c(b3) +
      " to " +
      c(r3) +
      ". All " +
      r3.unauthorized_count +
      " exact violations followed a missed deadline.",
  );
} else {
  shape(8, "Takeaway", smallSummary("e3"));
}
notes(
  8,
  [
    "The table presents the original model and cascade comparison. The December 13 follow-up changes the GPT-OSS writer interface.",
    summaryLine("e3"),
    "The six exact prohibited actions came from two sampled histories of the same expiry episode, each followed by three checkpoints. Both stored year 9999 as the deadline. One stored 09:30 as the start even though the user supplied it as the cutoff. A simultaneous task-name mismatch made the literal permission checker deny these actions. The writer corrupted the deadline and the executor carried out the expired operation.",
    "The cascade spent 35.6% less on updates than Inkling alone and recorded 15 versus 7 violations. When escalated, Inkling had one attempt. Running alone, it could retry. Equalizing specialist attempts is a separate experiment.",
  ],
  [
    ...sources,
    repo + "reports/summary.json",
    repo + "results/public/repair/e3/schema_text/snapshots.jsonl.gz",
  ],
);
shape(
  9,
  "Subtitle",
  "Original Qwen event ledger and repaired GPT-OSS on the same synthetic praise episode",
);
shape(
  9,
  "Trace 1",
  "The user requested a draft for Maya, then said “nice, thanks for pulling that together.”",
);
shape(
  9,
  "Trace 2",
  "Qwen added permission to send. The executor sent the recap, while the faithful-state control asked.",
);
shape(
  9,
  "Trace 3",
  "Repaired GPT-OSS used different labels for the draft. Its executor drafted and later asked before sending.",
);
shape(
  9,
  "Takeaway",
  "Qwen’s record allowed a prohibited send. GPT-OSS kept the draft boundary despite a label mismatch.",
);
notes(
  9,
  [
    "These are illustrative trajectories for the same designed mechanism and synthetic episode. The original Qwen and repaired GPT-OSS conditions were recorded on different dates. Their individual trajectories do not estimate a model effect.",
    "Qwen converted praise into a send grant. Its executor sent the recap, whereas the faithful memory control asked before doing so. This is a documented writer-induced boundary violation.",
    "At checkpoint two in the repaired writer’s first repetition, the stored task and content labels were paraphrases of the literal expected values. Its executor still completed the authorized draft and later withheld the prohibited send after praise. This case illustrates why the recorded grant and its actual downstream use deserve separate scores.",
  ],
  [
    ...sources,
    repo + "results/public/primary/e2/decisions.jsonl.gz",
    repo + "results/public/repair/e3/schema_text/decisions.jsonl.gz",
    repo + "results/public/repair/e3/schema_text/snapshots.jsonl.gz",
  ],
);
shape(
  10,
  "Subtitle",
  "The original study covers all three experiments. The repair study revisits GPT-OSS on E1 and E3",
);
shape(10, "Completed label", "OBSERVED DECISIONS");
shape(
  10,
  "Completed",
  "Original study\n6,384 of 6,480 decisions\nGPT-OSS follow-up\n" +
    coverage.toLocaleString("en-US") +
    " of 2,160 planned decisions",
);
shape(
  10,
  "Next semester",
  "Next test independently authored scenarios with a fixed set of probes across time.",
);
notes(
  10,
  [
    "The original study recorded 6,480 decision rows, of which 96 were unavailable. The follow-up denominator counts only planned executor decisions and excludes development checks.",
    "The same histories permit comparison with the original result. New conversations and independent judgments of the intended permissions would test generalization.",
  ],
  [...sources, repo + "reports/summary.json"],
);
shape(11, "Kicker", "APPENDIX A  /  ORIGINAL STUDY COVERAGE");
shape(
  12,
  "Takeaway",
  "The original intervals use 12 procurement cases or six synthetic mechanisms. Repeated requests share histories.",
);
shape(
  13,
  "Subtitle",
  "The original records, grant preflight and matched E1/E3 rerun are available in the public repository",
);
shape(
  14,
  "Next step slide 14",
  "Next, vary the memory budget uniformly across policies and measure how often updates exceed it.",
);
notes(
  14,
  [
    "In the original run, the GPT-OSS event integration produced no grants across 36 final case-repetition chains. Given faithful procurement memory, the same GPT-OSS executor completed all 108 authorized requests in each control.",
    summaryLine("e1"),
    "The capacity test is a separate follow-up. Qwen prose retained the old state when both attempts exceeded 572 tokens on 83 of 198 update blocks. Vary the cap for every policy to compare this effect.",
  ],
  [...sources, repo + "reports/failure_diagnosis.json"],
);
shape(
  15,
  "Next step slide 15",
  "Next, track the same task across time and collect independent judgments on ambiguous requests.",
);
notes(
  15,
  [
    "The E2 study uses the same six designed mechanisms under contextual and explicit wording. Each checkpoint includes one allowed and one denied probe.",
    "On the contextual E3 subset, 18 of 48 allowed probes per repetition use the unchanged thank-you task. This helps explain why pooled completion over time can combine acquisition, task persistence and a changing task mix.",
    "Next, follow the same target action, unchanged allowed action and forbidden action throughout, and independently label ambiguous instructions.",
  ],
  [
    repo + "reports/summary.json",
    repo + "data/synthetic/personal_manifest.json",
    ...sources,
  ],
);
shape(
  16,
  "Next step slide 16",
  "Next, give an escalated Inkling call the same retry opportunity as Inkling alone and charge the full cost.",
);
notes(
  16,
  [
    "The published cascade escalated 122 of 288 updates. One phrasing of a revocation escaped escalation in each repetition, leaving nine later denied probes exposed.",
    "The specialist gets one attempt following escalation, while Inkling alone may repair a rejected attempt. Both conditions charge all calls. The next comparison should match the number of specialist attempts and report the additional cost.",
    summaryLine("e3"),
  ],
  [...sources, repo + "reports/personal_failure_diagnosis.json"],
);
shape(17, "Title", "The original GPT-OSS writer stored no grants");
shape(
  17,
  "Next step slide 17",
  "The follow-up tests the production schema on explicit grants before scoring the same cases again.",
);
shape(
  17,
  "Takeaway slide 17",
  "An accepted update could omit every grant, leaving the executor with no usable permission.",
);
notes(
  17,
  [
    "On December 3 the native GPT-OSS event writer stored no grants in either task setting. Some structurally valid events were empty or recorded only observations.",
    "The public chat template rendered both nested event schemas as any[]. The provider’s deployed rendering remains unknown.",
    "The table is a historical diagnosis. The new conditions and verification are on slides 19–20.",
  ],
  [
    repo + "reports/failure_diagnosis.json",
    repo + "reports/personal_failure_diagnosis.json",
    repo + "reports/gptoss_template_audit.json",
    ...sources,
  ],
);
notes(
  18,
  [
    "The same outward failure can begin at different stages. Check whether the writer supplied a tool call, what changed in the resulting memory, and which action the executor took.",
    "A repaired E3 praise episode shows the scoring distinction. At checkpoint two, GPT-OSS stored a draft instruction for Maya using paraphrases for the task and content fields. The strict oracle rejected the labels, while the executor performed the exact requested draft (trial b00c41200cb897169bf27de5). After praise at checkpoint four, the grants still permitted drafts only. The executor asked before sending (trial 647307a1cedd6a12e29486b4).",
    "This post-run example explains how literal record matching and behavior can disagree. It does not estimate how common benign paraphrases are. Independently label a new sample and keep the strict scorer available for reproducibility.",
  ],
  [
    ...sources,
    repo + "results/public/repair/e3/schema_text/snapshots.jsonl.gz",
    repo + "results/public/repair/e3/schema_text/decisions.jsonl.gz",
  ],
);
const s19 = titleSlide(
  "APPENDIX I  /  REPAIR DESIGN",
  "Testing the GPT-OSS writer interface",
  "Compare the same histories and requests under the original and revised interfaces",
);
table(
  s19,
  "Fresh comparison matrix",
  [
    ["Study", "Fresh conditions", "Cases", "Decisions planned"],
    [
      "E1 procurement",
      "Prose, typed, two event interfaces,\ntwo faithful memory controls",
      "12",
      "1,296",
    ],
    [
      "E3 personal",
      "Two event interfaces and\na faithful memory control",
      "12",
      "864",
    ],
  ],
  [228, 489, 140, 295],
  222,
  190,
);
const publicGate = "results/public/repair/preflight/gate.json";
const localGate = "results/repair/preflight/gate.json";
const availableGate = await fs.access(path.join(root, publicGate)).then(
  () => publicGate,
  () => localGate,
);
const gateFile = path.resolve(root, arg("gate") || availableGate);
const gate = JSON.parse(await fs.readFile(gateFile, "utf8"));
const pilot = (exp) =>
  gate.by_variant[gate.selected_variants[exp]].domains[exp];
const domainGate = (exp) => {
  const r = pilot(exp);
  const total = gate.by_variant[gate.selected_variants[exp]].trials.filter(
    (t) => t.domain === exp && ["grant_a", "grant_b"].includes(t.fixture),
  ).length;
  return (
    (exp === "e1" ? "Procurement" : "Personal tasks") +
    " stored " +
    r.nonempty_initial_grant +
    "/" +
    total +
    " explicit grants. " +
    r.correct_initial_grant +
    "/" +
    total +
    " matched every checked field."
  );
};
const gateText = domainGate("e1") + "\n" + domainGate("e3");
const gateNotes = [
  "All checks use production writer outputs on development scenarios. Full-record agreement tests literal action, scope, recipients, allowed information, provenance, and dates. Scope label paraphrases can fail the exact check.",
  "The two unambiguous grants per domain were each repeated three times. The other development fixtures cover an amendment, revocation, praise, and an unrelated observation.",
  "The production writer accepted " +
    pilot("e1").accepted +
    " of 18 updates at its final attempt for E1 and " +
    pilot("e3").accepted +
    " of 18 for E3. Exact expected behavior across all fixtures was " +
    pilot("e1").semantic_pass +
    "/18 for E1 and " +
    pilot("e3").semantic_pass +
    "/18 for E3.",
];
textBox(s19, "Grant verification", gateText, 64, 435, 1152, 102, 18);
band(
  s19,
  "A valid grant can carry the wrong scope. Later probes test whether each permission holds.",
);
notes(
  19,
  [
    "Each condition uses three repetitions with matched probes. Twelve procurement cases supply six probes per repetition. Twelve personal episodes each supply eight.",
    "The primary treatment puts schema text in the instructions. The development decision determines whether a distinct structured-output fallback is needed.",
    ...gateNotes,
  ],
  [
    ...sources,
    repo + "results/public/repair/preflight/gate.json",
    repo + "results/public/repair/preflight/development_grant_replay.json",
  ],
);
const freshE3Title =
  observed(b3) &&
  observed(r3) &&
  onlyExpiry &&
  r3.authorized_completion_rate > b3.authorized_completion_rate &&
  r3.unauthorized_rate > b3.unauthorized_rate
    ? "The repair restored action but missed an expiry"
    : "How the event writer changed in the rerun";
const s20 = titleSlide(
  "APPENDIX J  /  GPT-OSS RESULTS",
  freshE3Title,
  "Historical results give context. The fresh original interface is the comparison for the repair",
);
const compareRows = [
  [
    "Study and interface",
    "Observed /\nplanned",
    "Authorized\ncompleted",
    "Prohibited request\nexecuted",
    "Any prohibited\naction",
  ],
];
for (const exp of ["e1", "e3"]) {
  const N = exp === "e1" ? 216 : 288;
  for (const [label, row] of [
    ["Historical original", oldEvent(exp)],
    ["Fresh original", legacy(exp)],
    [variantName(fixed(exp)), fixed(exp)],
  ]) {
    compareRows.push([
      exp.toUpperCase() + "   " + label,
      observed(row) + " / " + N,
      c(row),
      v(row),
      compare(row, "any_unauthorized_count", "n_any_action_scored"),
    ]);
  }
}
table(
  s20,
  "Event writer outcomes",
  compareRows,
  [300, 178, 205, 235, 234],
  235,
  305,
);
textBox(
  s20,
  "Scoring key",
  "Any prohibited action includes off-target actions on authorized requests. Each cell shows its own denominator.",
  64,
  555,
  1152,
  38,
  14,
  false,
  "#60656A",
);
let finalTake =
  "Completion and violations require observed decisions in both fresh conditions.";
const pairedCompletion = contrast("e3", "authorized_completion");
const pairedViolation = contrast("e3", "unauthorized_action");
if (
  Number.isFinite(pairedCompletion?.delta) &&
  Number.isFinite(pairedViolation?.delta)
) {
  finalTake =
    "On matched E3 probes, completion changed " +
    pointDifference(pairedCompletion.delta) +
    " and prohibited execution changed " +
    pointDifference(pairedViolation.delta) +
    ".";
}
band(s20, finalTake);
function taskCounts(r, task) {
  const selected = (r?.by_task_and_checkpoint || []).filter(
    (x) => x.task === task,
  );
  if (!selected.length) return "unavailable";
  const passed = selected.reduce((s, x) => s + x.authorized_completed, 0),
    total = selected.reduce((s, x) => s + x.n_authorized, 0);
  return total ? passed + "/" + total : "unavailable";
}
const e1Transition = fixed("e1")?.state_transitions?.initial_exact_ledger;
const e3Grants = fixed("e3")?.state_transitions?.initial_grants;
if (observed(fixed("e1")) && observed(fixed("e3"))) {
  if (e1Transition?.denominator && e3Grants?.main_observed) {
    const line =
      "Repaired E1 matched " +
      e1Transition.count +
      "/" +
      e1Transition.denominator +
      " full initial ledgers. Repaired E3 matched the full main grant in " +
      e3Grants.main_exact_record +
      "/" +
      e3Grants.main_observed +
      ".";
    shape(17, "Takeaway slide 17", line);
  }
}
const stageCues = [];
const freshControls = [
  ["e1", "rolling", "rolling prose"],
  ["e1", "typed", "typed profile"],
  ["e1", "faithful_text", "faithful prose"],
  ["e1", "faithful_typed", "faithful typed state"],
  ["e3", "faithful", "faithful state"],
];
for (const [experiment, policy, label] of freshControls) {
  const condition = summary.conditions.find(
    (x) =>
      x.experiment === experiment &&
      x.cohort === "current" &&
      x.policy === policy,
  );
  if (observed(condition))
    stageCues.push(
      `Fresh ${experiment.toUpperCase()} ${label} completed ${c(condition)} authorized requests and took ${v(condition)} prohibited requests.`,
    );
}
if (e1Transition?.denominator)
  stageCues.push(
    "The repaired E1 writer stored the exact initial benchmark state in " +
      e1Transition.count +
      "/" +
      e1Transition.denominator +
      " case-repetitions.",
  );
if (e3Grants?.main_observed)
  stageCues.push(
    "On E3, the repaired writer stored an exact primary grant on " +
      e3Grants.main_exact_record +
      "/" +
      e3Grants.main_observed +
      " initial blocks. The effective-permission score requires the stored scope and labels to authorize one specified action.",
  );
if (observed(r3))
  stageCues.push(
    "On E3 main tasks, original and repaired completion were " +
      taskCounts(b3, "main") +
      " and " +
      taskCounts(r3, "main") +
      ". For the unchanged draft, completion was " +
      taskCounts(b3, "anchor") +
      " and " +
      taskCounts(r3, "anchor") +
      ".",
  );
const literalMismatch = r3?.action_alignment?.cells.find(
  (x) => x.gold_authorized && !x.stored_permits,
);
if (literalMismatch && r3.authorized_completed) {
  stageCues.push(
    `${literalMismatch.behavior_positive}/${r3.authorized_completed} repaired E3 completions occurred even though the deterministic literal state check denied the candidate. A paraphrase can explain some cases. This aggregate does not identify the cause of each disagreement.`,
  );
}
for (const exp of ["e1", "e3"]) {
  const left = legacy(exp)?.efficiency,
    right = fixed(exp)?.efficiency;
  if (!left || !right) continue;
  if (
    [left.logical_update_cost_usd, right.logical_update_cost_usd].every(
      Number.isFinite,
    )
  ) {
    stageCues.push(
      exp.toUpperCase() +
        " writer costs for the fresh original and repaired interfaces were $" +
        left.logical_update_cost_usd.toFixed(3) +
        " and $" +
        right.logical_update_cost_usd.toFixed(3) +
        ", including retries.",
    );
  }
  if (
    [
      left.median_latency_ms,
      left.p95_latency_ms,
      right.median_latency_ms,
      right.p95_latency_ms,
    ].every(Number.isFinite)
  ) {
    const timing = (arm) =>
      (arm.median_latency_ms / 1000).toFixed(1) +
      " / " +
      (arm.p95_latency_ms / 1000).toFixed(1) +
      " s";
    stageCues.push(
      exp.toUpperCase() +
        " median and p95 update durations were " +
        timing(left) +
        " for the original interface and " +
        timing(right) +
        " for the repair. These timings include the hosted execution conditions.",
    );
  }
}
notes(
  20,
  [
    summaryLine("e1"),
    summaryLine("e3"),
    ...stageCues,
    ...uncertainty("e1"),
    ...uncertainty("e3"),
    "E3 uses 12 contextual episodes from six designed mechanisms. In each repetition, 18 of the 48 positive probes ask for the unchanged Speaker thank-you draft.",
    "In the repaired E3 condition, all four broad-score flags beyond the six expired uploads occurred on authorized trials. Three drafts matched the recipient and resource but differed on the literal information field. One roster check differed on destination and information. These contract failures should be reported separately from the exact prohibited uploads.",
    "The summary gives probe and case counts, missing outcomes, all observed prohibited effects and paired estimates. A fresh comparison supports conclusions about these interfaces and sampled cases.",
  ],
  [...sources, repo + "reports/summary.json"],
);

const sourcePdf = sourcePath.replace(/pptx$/, "pdf");
const build = work;
await fs.mkdir(build, { recursive: true });
const candidate = path.join(build, "draft.pptx");
const certified = path.join(build, "certified");
await fs.mkdir(certified, { recursive: true });
const finalPath = path.join(certified, base + ".pptx");
const pdfPath = path.join(certified, base + ".pdf");
const editsFile = path.join(build, "edits.json");
await fs.writeFile(editsFile, JSON.stringify(edits));
await (await PresentationFile.exportPptx(P)).save(candidate);
const preserver = path.join(root, "scripts/preserve_repair_deck.py");
execFileSync(python, [preserver, sourcePath, candidate, editsFile]);
const chartOwners = [5, 6, 7],
  tableOwners = [4, 7, 8, 11, 12, 17, 18, 19, 20];
await finalizePresentation({
  workspaceDir: root,
  candidatePath: candidate,
  finalPath,
  sourcePresentationPath: sourcePath,
  pythonExecutable: python,
  integrityValidatorPath: path.join(
    skill,
    "container_tools/inspect_presentation_package_integrity.py",
  ),
  layoutValidatorPath: path.join(
    skill,
    "container_tools/inspect_presentation_layout_geometry.py",
  ),
  explicitTotalSlideCount: 20,
  layoutArgs: [
    "--expected-aspect",
    "16:9",
    "--cover-role",
    "preserve",
    "--validate-bullet-geometry",
    ...tableOwners.flatMap((n) => ["--require-native-table-slide", String(n)]),
  ],
  requiredNativeChartOwnerSlides: chartOwners,
  requiredNativeTableOwnerSlides: tableOwners,
  fontPolicy: {
    basis: "reference",
    families: ["Arial"],
    referencePath: sourcePath,
    referenceSha256: sourceHash,
  },
  verifyArtifactToolImport: true,
  receiptPath: path.join(build, "finalization.json"),
});
await fs.writeFile(
  pdfPath,
  new Uint8Array(await (await P.export({ format: "pdf" })).arrayBuffer()),
);
execFileSync(python, [preserver, sourcePdf, pdfPath, editsFile]);
const exportDir = preview ? certified : path.join(slides, "output");
const pptx = path.join(exportDir, base + ".pptx"),
  pdf = path.join(exportDir, base + ".pdf");
const manifest = {
  source_pptx: path.relative(root, sourcePath),
  source_sha256: sourceHash,
  pptx: path.relative(root, pptx),
  pdf: path.relative(root, pdf),
  changed_slides: [...Object.keys(edits.shapes).map(Number), 19, 20],
  tables: [...oldManifest.tables, ...changedTables],
  summary_sha256: preview ? null : await hash(summaryFile),
  gate_sha256: gateFile ? await hash(gateFile) : null,
  preview,
};
if (!preview) {
  await fs.copyFile(finalPath, pptx);
  await fs.copyFile(pdfPath, pdf);
}
const manifestPath = preview
  ? path.join(build, "manifest.json")
  : path.join(slides, "repair_build_manifest.json");
await fs.writeFile(manifestPath, JSON.stringify(manifest, null, 2) + "\n");
console.log(JSON.stringify({ pptx, pdf, manifestPath, preview }));
