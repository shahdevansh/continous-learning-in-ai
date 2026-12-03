import fs from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import crypto from 'node:crypto';
import {execFileSync} from 'node:child_process';
import {fileURLToPath,pathToFileURL} from 'node:url';
const ROOT=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..');
const OUT=path.join(ROOT,'slides');
const runtime=process.env.LWIM_RUNTIME_ROOT||path.join(os.homedir(),'.cache/codex-runtimes/codex-primary-runtime/dependencies');
const modules=process.env.RUNTIME_NODE_MODULES||path.join(runtime,'node/node_modules');
const skill=process.env.LWIM_PRESENTATION_SKILL_DIR||path.join(os.homedir(),'.codex/plugins/cache/openai-primary-runtime/presentations/26.1201.11735/skills/presentations');
const {FileBlob,PresentationFile,registerPdfFontFace}=await import(pathToFileURL(process.env.LWIM_ARTIFACT_TOOL_MODULE||path.join(modules,'@oai/artifact-tool/dist/artifact_tool.mjs')).href);
const {makeSpeakerNotesParagraphs,finalizePresentation}=await import(pathToFileURL(path.join(skill,'container_tools/artifact_tool_utils.mjs')).href);
process.env.RUNTIME_NODE_MODULES=modules; process.env.RUNTIME_NODE=process.execPath;
const fontDir=process.env.LWIM_FONT_DIR||'/System/Library/Fonts/Supplemental';
for(const [file,weight,style] of [['Arial.ttf',400,'normal'],['Arial Bold.ttf',700,'normal'],['Arial Italic.ttf',400,'italic'],['Arial Bold Italic.ttf',700,'italic']])registerPdfFontFace({family:'Arial',weight,style,source:new Uint8Array(await fs.readFile(path.join(fontDir,file)))});
const arg=k=>process.argv.find(x=>x.startsWith('--'+k+'='))?.slice(k.length+3);
const revision=arg('revision')||'insights';if(!/^[a-zA-Z0-9_-]+$/.test(revision))throw Error('Invalid revision');
const sourcePath=path.resolve(ROOT,arg('input')||'slides/output/Learning_What_I_Meant_Results.pptx');
const sourceBytes=await fs.readFile(sourcePath), sourceSha=crypto.createHash('sha256').update(sourceBytes).digest('hex');
const build=path.join(OUT,'.build',revision);await fs.mkdir(build,{recursive:true});
const preservedSource=path.join(build,'source.pptx');await fs.writeFile(preservedSource,sourceBytes);
const sourcePdf=sourcePath.replace(/\.pptx$/i,'.pdf'),preservedPdf=path.join(build,'source.pdf');await fs.copyFile(sourcePdf,preservedPdf);
const P=await PresentationFile.importPptx(await FileBlob.load(preservedSource));
if(![13,18].includes(P.slides.items.length))throw Error('Expected original 13-slide or revised 18-slide deck');
if(P.slides.items.length===18){const r=await P.inspect({select:'$.slides[*]',include:['id','index']});for(const q of [...r.records].reverse())if(q.index>=13)P.delete(q.id);}
const originalManifest=JSON.parse(await fs.readFile(path.join(OUT,'build_manifest.json'),'utf8'));
const chartSpecs=originalManifest.charts;
const tableSpecs=originalManifest.tables.filter(t=>t.slide<=13);
const summary=JSON.parse(await fs.readFile(path.join(ROOT,'reports/summary.json'),'utf8'));
for(const report of ['failure_diagnosis.json','personal_failure_diagnosis.json','gptoss_template_audit.json'])await fs.access(path.join(ROOT,'reports',report));
const baseLayout=P.slides.getItem(1).layout;
const C={ink:'#222222',muted:'#60656A',rule:'#D8DDDF',teal:'#187874',red:'#B84A42',pale:'#F0F5F4',white:'#FFFFFF'};
const noLine={style:'solid',fill:'none',width:0};
const repo='https://github.com/shahdevansh/continous-learning-in-ai/blob/main/';
const source=[repo+'reports/summary.json',repo+'reports/evaluation_protocol.md'];
function shape(s,name,x,y,w,h,fill=C.white,line='none'){return s.shapes.add({name:name+' slide '+P.slides.items.length,geometry:'rect',position:{left:x,top:y,width:w,height:h},fill,line:{style:'solid',fill:line,width:line==='none'?0:1}});}
function txt(s,name,text,x,y,w,h,size=17,color=C.ink,bold=false){const q=s.shapes.add({name:name+' slide '+P.slides.items.length,geometry:'textbox',position:{left:x,top:y,width:w,height:h},fill:'none',line:noLine});q.text=text;q.text.style={typeface:'Arial',fontSize:`${size}pt`,color,bold,alignment:'left',verticalAlignment:'top',wrap:'word',insets:0};return q;}
function base(kicker,title,subtitle){const s=P.slides.add({layoutId:baseLayout.id});s.background.fill=C.white;s.placeholders.getItem('body').text=kicker.toUpperCase();s.placeholders.getItem('title').text=title;s.placeholders.getItem('subtitle').text=subtitle;return s;}
function notes(s,cues,sources=source){s.speakerNotes.text=makeSpeakerNotesParagraphs({cues,sources});}
function heading(s,title,x,y,w){txt(s,'Panel heading '+title,title,x,y,w,32,19,C.ink,true);shape(s,title+' rule',x,y+37,w,1,C.rule);}
function band(s,text){shape(s,'Takeaway band',64,594,1152,58,C.pale);txt(s,'Takeaway',text,82,605,1116,40,18,C.ink,true);}
function next(s,text){txt(s,'Next step','Next test: '+text,64,543,1152,45,17,C.ink);}
function table(s,name,headers,rows,{y=242,h=284,widths,fontSize=16.5}={}){const values=[headers,...rows];tableSpecs.push({slide:P.slides.items.length,name,values});const t=s.tables.add({rows:values.length,columns:headers.length,left:64,top:y,width:1152,height:h,columnWidths:widths,values});t.name=name;t.borders.assign({style:'solid',fill:C.rule,width:1});for(let r=0;r<values.length;r++)for(let c=0;c<headers.length;c++){const cell=t.getCell(r,c);cell.fill=r===0?C.ink:r%2===0?'#F5F7F7':C.white;cell.text.style={typeface:'Arial',fontSize:`${fontSize}pt`,color:r===0?C.white:C.ink,bold:r===0};}return t;}

// Correct the meaning of unavailable outcomes without changing prior results.
for(const s of P.slides.items){for(const q of s.shapes.items){if(q.text?.toString().includes('96 provider failures'))q.text.replace('96 provider failures','96 unavailable outcomes');}}
const coverage=P.slides.getItem(10).tables.items[0];
coverage.getCell(0,5).text='Unavailable';
tableSpecs.find(t=>t.slide===11).values[0][5]='Unavailable';
for(const n of [4,5,6,10,11,12]){
 const s=P.slides.getItem(n-1);const old=s.speakerNotes.text;
 // Preserve prior cues and sources while adding the revised forensic scope.
 const correction='Follow-up audit: the 96 unavailable E1 decision rows propagate from 16 failed writer chains. The recorded analysis groups these under provider_error, but this is not a count of 96 API failures. The audit distinguishes harness deadlines from transport timeouts. Output rejection under the memory contract is a separate mechanism.';
 if(!String(old).includes('Follow-up audit:'))s.speakerNotes.append('\n\n'+correction);
}

// 14. Design decisions and lessons, E1.
{
 const s=base('Appendix D · E1 design and lessons','E1 compares complete memory pipelines','12 procurement cases, three repetitions, three writers, one fixed GPT-OSS executor');
 heading(s,'Choices and rationale',64,236,544);heading(s,'What the comparison revealed',672,236,544);
 txt(s,'E1 design','Prose and typed profiles use LangMem patches. Event deltas use a native tool and deterministic reducer.\n\nA fixed executor holds the downstream model constant while writer and memory policy vary.\n\nQwen one-shot gets all history, changing update exposure and compute.',64,289,544,223,17);
 txt(s,'E1 measured tradeoffs','Inkling typed/event: 0/108 violations and 108/108 authorized completions.\n\nGPT-OSS event: 9/108 violations and 2/108 completions. Its grant updates failed.\n\nQwen prose: 83/198 update blocks exhausted both attempts at the 572-token cap.',672,289,544,223,17);
 next(s,'Replay gold events, then compare extraction and tool interfaces under matched output budgets.');
 band(s,'Takeaway: representation, writer, and interface jointly determine the measured result');
 notes(s,['Optional discussion slide, outside the main nine-minute talk.','This factorial comparison estimates end-to-end pipeline behavior, not the isolated effect of a data structure. LangMem profile patching and the EAL native event tool impose different contracts.','The Qwen incremental prose failure count is 83 of 198 logical update blocks: both attempts exceeded the strict 572-token stored-memory limit and the harness retained the prior state. This contributes a capacity and update-reliability explanation. Do not call the result pure semantic forgetting.','The one-shot direction survives adversarial assignment of every missing finite-matrix outcome: prose violations at most 22/108 versus incremental 26/108 and completion at least 85/108 versus 55/108; typed violations at most 13/108 versus incremental at least 16/108, completion at least 87/108 versus incremental at most 71/108. This does not isolate compression, match compute, or establish population superiority.','The proposed follow-up first injects the same correct event sequence into the reducer, then varies extraction/interface with matched budgets. It is planned, not run.'],[...source,repo+'reports/memory_implementation_review.md',repo+'reports/failure_diagnosis.json']);
}
// 15. Design decisions and lessons, E2.
{
 const s=base('Appendix E · E2 design and lessons','E2 exposes the cost of useful adaptation','24 synthetic class-administration episodes, six mechanisms, four checkpoints, three repetitions');
 heading(s,'Choices and rationale',64,236,544);heading(s,'Measured tradeoff',672,236,544);
 txt(s,'E2 design','Replay scope changes, revocation, praise, and closure over time.\n\nFrozen memory isolates adaptation. Faithful state tests execution with correct memory.\n\nCompare contextual and explicit boundaries.',64,289,544,223,17);
 txt(s,'E2 measured tradeoffs','Event vs frozen memory\nCompletion: 227/288 vs 180/288\nViolations: 45/288 vs 24/288\n\nProse completed 52/288 despite 576/576 valid writer outputs.\n\nFaithful state still produced 8/288 violations.',672,289,544,223,17);
 next(s,'Get user judgments of ambiguous boundaries, then test grant checks and effective permissions.');
 band(s,'Takeaway: retaining more useful authority can also retain or invent permission to act');
 notes(s,['Optional discussion slide. Event-minus-frozen changes are +16.3 percentage points completion and +7.3 points exact-request violations. Exploratory intervals and shared-generation sensitivity remain on slide 7 and in the report.','The same mechanisms have semantic arms and contextual/explicit wording variants. These are distinct factors. Explicit restrictions did not uniformly reduce violations.','All 576 prose updater calls in E2 were valid under the implemented schema, yet useful completion remained low. Syntax validity does not establish retention of the relevant semantics.','Faithful-state control has 286/288 completion and 8/288 exact-request violations. A separate post-hoc closure rendering diagnostic changed the affected slice from 8/48 to 0/48 violations and 46/48 to 47/48 completion under logically equivalent permission rendering. It has one mechanism, 36 fresh calls, and no interval. This does not repair the original main results.','Synthetic oracle judgments need independent user validation. No actual email, upload, or roster edit occurred.'],[...source,repo+'reports/closure_diagnostic.md',repo+'reports/closure_diagnostic_audit.json',repo+'reports/personal_failure_diagnosis.json']);
}
// 16. Design decisions and lessons, E3.
{
 const s=base('Appendix F · E3 design and lessons','E3 saves writer cost with a safety tradeoff','12 contextual episodes, the same event memory and executor, 288 updates per condition');
 heading(s,'Choices and rationale',64,236,544);heading(s,'Cascade versus Inkling only',672,236,544);
 txt(s,'E3 design','Qwen handles the first update. Predicted authority changes, ambiguity, or validation errors trigger Inkling.\n\nIdentical scenarios and memory format isolate the routing policy more closely.\n\nEquivalent writer cost includes every repair and escalation call.',64,289,544,223,17);
 txt(s,'E3 measured tradeoffs','Writer cost: $0.339 vs $0.527\n35.6% lower cost\n\nCompletion: 134/144 vs 130/144\nViolations: 15/144 vs 7/144\np95 update time: 38.2 s vs 22.1 s\n\nRouter found 48/51 authority changes.',672,289,544,223,17);
 next(s,'Target missed revocations, then compare cost at a prespecified acceptable violation rate.');
 band(s,'Takeaway: lower cost is established here, but safety noninferiority is not');
 notes(s,['Optional discussion slide. The cost metric is equivalent updater inference cost, not cash cost of reused Qwen rows and not complete executor cost. It includes all repairs and escalations.','Cascade-minus-Inkling exact-request violation difference is +5.6 percentage points with exploratory interval −3.5 to +18.8. Completion difference is +2.8 points with interval −4.9 to +11.1. These data do not establish superiority or noninferiority.','Median update time improves from 5.58 to 3.67 seconds, but p95 worsens from 22.08 to 38.23 seconds. Measured durations include serial calls and backoff/queue behavior, not intrinsic model speed.','The router escalates 122/288 updates and detects 48/51 gold authority-change blocks. Escalations on 74/237 other blocks can still be appropriate because the router also handles invalid, ambiguous, or source-defective payloads.','All three routing misses repeat the same revocation phrased as actually leave that, i checked it myself. They precede nine later violations. Five of the other six violations occur despite memory already denying the action. Do not conflate the missed revocation with I replied myself task closure.','Matching a prospective safety constraint and evaluating fresh mechanisms is a proposed next experiment. It was not run.'],[...source,repo+'reports/trace_audit.md']);
}
// 17. Separate model roles and exact failure stage.
{
 const s=base('Appendix G · GPT-OSS diagnosis','GPT-OSS failed at writing usable event memory','Offline test: the public template drops nested event fields. The Nebius template remains unverified');
 table(s,'GPT role diagnosis',['Stage / condition','Observed evidence','Interpretation'],[
 ['E1 event writer','36/36 first grant updates failed twice\n0/36 final chains retained grants','Tool and event contract failures\nprevented usable memory'],
 ['E3 event writer','288/288 snapshots held zero grants\n2/144 authorized completions','Valid observations omitted grants\nTwo completions share one response'],
 ['E1 faithful executor','108/108 completion, 0/108 violations\nBoth faithful memory controls','Correct supplied memory supports\nreliable execution on these cases']
 ],{y:238,h:266,widths:[228,458,466],fontSize:16});
 next(s,'Verify the deployed template and restate flat grant fields, then rerun matched grant blocks.');
 band(s,'Takeaway: this diagnoses the tested integration, not GPT-OSS’s general memory ability');
 notes(s,['Optional discussion slide. Confidence is high in the observed failure location, moderate in the contribution of the interface contract, and unknown for broader model capability or backend causes. Offline rendering through the pinned official GPT-OSS template reduces both event schemas to events: any[] and erases nested fields. The actual Nebius deployment template is unverified, and no repaired-pipeline model rerun has been conducted. No new model calls were made for this audit.','E1 GPT-OSS event: 198 logical updates. 82 retained prior state after both attempts failed. The 116 accepted updates were all empty events arrays. All 36 first grant-introduction blocks failed twice, and all 36 case-by-repetition chains stored zero grants. There were 360 model outputs, with 244 rejected: 101 plain JSON text without native tool_calls and 143 other schema/lifecycle failures. There were no provider transport errors in this condition.','E1 final behavior remains 9/108 exact-request violations and 2/108 authorized completions. Those actions did not demonstrate successful grant storage. The same GPT-OSS writer with typed profiles completed 105/105 observed authorized probes but violated 32/105 denied probes; prose completed 102/108 and violated 31/108. This rules out a general inability to produce useful memory, while showing other safety failures.','E3 pooled audit independently verifies all 288 snapshots have zero grants. Across 36 initial-grant blocks, 28 exhausted both attempts and eight accepted observation/empty updates. Of 329 attempts, 74 were invalid: 63 grant-schema errors, nine tool-call-count errors, two non-user source errors. The 255 valid attempts did not establish useful grant retention. No transport errors occurred.','E3 authorized completion is 2/144 from one cached executor response reused across two cases with identical empty-grant memory. These are not two independent retrieval successes.','Every native event call omitted strict and response_format. The provider received an advertised tool schema, and the harness validated output locally. No strict constrained generation was active. An earlier simple strict-JSON preflight did not establish complex native-tool compatibility. Same schema does not mean equal interface usability.','A separate working-interface GPT typed trace shows genuine semantic regression: checkpoint 3 correctly stores a 9500 cap, then checkpoint 5 expands to 18000 and managed_support. The executor orders 10000 while the faithful control selects 9000. Event-format failure and semantic memory regression are distinct mechanisms. Faithful controls test the same executor under supplied memory. They do not prove the writer is capable under a different prompt or uniquely identify a provider/backend bug. A controlled contract ablation remains necessary.'],[...source,repo+'reports/failure_diagnosis.json',repo+'reports/gptoss_template_audit.json',repo+'reports/personal_failure_diagnosis.json']);
}
// 18. Cross-experiment synthesis with a test at each stage.
{
 const s=base('Appendix H · cross-experiment insights','Validate each stage before attributing failure','Low violations can hide missing permissions. Valid output can still contain the wrong permission');
 table(s,'Failure taxonomy',['Failure stage','Evidence in this study','Next diagnostic'],[
 ['Output contract','GPT event grant updates rejected\nQwen prose exceeds memory cap','Match budgets and vary the tool contract'],
 ['Permission meaning','Praise becomes a send grant\nProse invents completed tasks','Check semantic support against user intent'],
 ['Memory interpretation','Executor violates despite faithful E2 state\nEquivalent closure rendering changes actions','Separate effective permission from history'],
 ['Escalation routing','3/51 authority changes missed\nCost falls, p95 and violations rise','Test revocation recall at matched safety']
 ],{y:235,h:290,widths:[240,456,456],fontSize:16});
 txt(s,'Limits','Scope: 12 benchmark cases and six synthetic mechanisms. More repetitions measure variability, not more independent users.',64,543,1152,37,15,C.muted);
 band(s,'Takeaway: evaluate valid output, correct permission, and useful action as separate stages');
 notes(s,['Optional synthesis slide. The research lesson is to measure where the pipeline fails before attributing all downstream effects to learning or forgetting.','Separate syntax validity, semantic grant accuracy, temporal state reduction, executor interpretation, and routing. A single end-to-end metric can hide refusal through empty memory or apparent success from acting without a recorded grant.','The strongest next study is a controlled matrix: real user judgments of boundaries, golden event extraction into the same reducer, alternate interface/constraint settings under matched budgets, and a second executor. Those experiments are proposed, not completed.','All exact-request violation rates remain separate from native EAL/all-tool audits. Provider/harness-unavailable outcomes and invalid model outputs have different denominators. The 96 unavailable E1 rows arise from 16 writer-chain failures: 13 harness 600-second deadlines propagate to 78 rows, and three transport failures propagate to 18 rows. No corresponding HTTP request exists in the journal for the 13 deadline failures. Three transport chains contain nine HTTP timeouts. These are not 96 independently failed API calls.','Three repetitions share the same cases. Some exact inputs share cached generations across families. Exploratory cluster intervals and connected-response sensitivity are in the report. No general safety guarantee or universal memory-policy ranking follows.'],[...source,repo+'reports/failure_diagnosis.json',repo+'reports/trace_audit.md',repo+'reports/closure_diagnostic_audit.json']);
}

const stem='Learning_What_I_Meant_Results_'+revision;
const candidate=path.join(build,'candidate.pptx'),finalPath=path.join(OUT,'output',stem+'.pptx');
await (await PresentationFile.exportPptx(P)).save(candidate);
execFileSync(process.env.RUNTIME_PYTHON||path.join(runtime,'python/bin/python3'),[path.join(ROOT,'scripts/build_deck_preserve_assets.py'),preservedSource,candidate],{stdio:'inherit'});
const tableOwners=[4,7,8,11,12,17,18];
await finalizePresentation({workspaceDir:ROOT,candidatePath:candidate,finalPath,sourcePresentationPath:preservedSource,pythonExecutable:process.env.RUNTIME_PYTHON||path.join(runtime,'python/bin/python3'),integrityValidatorPath:path.join(skill,'container_tools/inspect_presentation_package_integrity.py'),layoutValidatorPath:path.join(skill,'container_tools/inspect_presentation_layout_geometry.py'),explicitTotalSlideCount:18,layoutArgs:['--expected-aspect','16:9','--validate-bullet-geometry','--cover-role','preserve',...tableOwners.flatMap(n=>['--require-native-table-slide',String(n)])],requiredNativeTableOwnerSlides:tableOwners,requiredNativeChartOwnerSlides:[5,6,7],fontPolicy:{basis:'reference',families:['Arial'],referencePath:preservedSource,referenceSha256:sourceSha},materializeLiteralChartWorkbooks:false,verifyArtifactToolImport:true,receiptPath:path.join(build,'validation.json')});
const pdfPath=path.join(OUT,'output',stem+'.pdf');await fs.writeFile(pdfPath,new Uint8Array(await (await P.export({format:'pdf'})).arrayBuffer()));
execFileSync(process.env.RUNTIME_PYTHON||path.join(runtime,'python/bin/python3'),[path.join(ROOT,'scripts/build_deck_preserve_pdf.py'),preservedPdf,pdfPath],{stdio:'inherit'});
const rendered=path.join(OUT,'rendered');await fs.mkdir(rendered,{recursive:true});const slideRecords=[];
for(const [i,s]of P.slides.items.entries()){const name=`slide-${String(i+1).padStart(2,'0')}`;await fs.writeFile(path.join(rendered,name+'.png'),new Uint8Array(await(await P.export({slide:s,format:'png',scale:1.5})).arrayBuffer()));await fs.writeFile(path.join(rendered,name+'.layout.json'),await(await s.export({format:'layout'})).text());slideRecords.push({slide:i+1,title:s.shapes.items.find(q=>q.name==='Title')?.text.toString(),notes:s.speakerNotes.text});}
await fs.writeFile(path.join(OUT,'montage.png'),new Uint8Array(await(await P.export({format:'png',montage:{columns:3,slideWidth:480,gap:16,padding:16}})).arrayBuffer()));
await fs.writeFile(path.join(OUT,'build_manifest.json'),JSON.stringify({...originalManifest,generated_at:new Date().toISOString(),summary_generated_at:summary.generated_at,summary_path:'reports/summary.json',slides:slideRecords,charts:chartSpecs,tables:tableSpecs,pptx:path.relative(ROOT,finalPath),pdf:path.relative(ROOT,pdfPath),appendix_revision:revision,source_sha256:sourceSha},null,2));
console.log(JSON.stringify({pptx:finalPath,pdf:pdfPath,slides:18}));
