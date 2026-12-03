import fs from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
import os from 'node:os';
import {execFileSync} from 'node:child_process';
const runtimeRoot=process.env.LWIM_RUNTIME_ROOT||path.join(os.homedir(),'.cache/codex-runtimes/codex-primary-runtime/dependencies');
const runtimeModules=process.env.RUNTIME_NODE_MODULES||process.env.CODEX_PRIMARY_RUNTIME_NODE_MODULES||path.join(runtimeRoot,'node/node_modules');
const skillDir=process.env.LWIM_PRESENTATION_SKILL_DIR||path.join(os.homedir(),'.codex/plugins/cache/openai-primary-runtime/presentations/26.1201.11735/skills/presentations');
const artifactModule=process.env.LWIM_ARTIFACT_TOOL_MODULE||path.join(runtimeModules,'@oai/artifact-tool/dist/artifact_tool.mjs');
const {Presentation,PresentationFile,registerPdfFontFace}=await import(pathToFileURL(artifactModule).href);
const {makeSpeakerNotesParagraphs,finalizePresentation}=await import(pathToFileURL(path.join(skillDir,'container_tools/artifact_tool_utils.mjs')).href);
const {defineLayoutSlot,fillLayoutSlot,addSlideNumber}=await import(pathToFileURL(path.join(skillDir,'container_tools/native_layout_slots.mjs')).href);
process.env.RUNTIME_NODE_MODULES=runtimeModules;
process.env.RUNTIME_NODE ||= process.execPath;
const ROOT=path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const FINAL=process.argv.includes('--final');
const MVP=process.argv.includes('--mvp');
const CERTIFY=FINAL||MVP;
const OUT=path.join(ROOT,'slides');
const OUTPUT_DIR=CERTIFY?path.join(OUT,'output'):OUT;
await fs.mkdir(OUTPUT_DIR,{recursive:true});
const fontDir=process.env.LWIM_FONT_DIR||'/System/Library/Fonts/Supplemental';
for(const [file,weight,style] of [['Arial.ttf',400,'normal'],['Arial Bold.ttf',700,'normal'],['Arial Italic.ttf',400,'italic'],['Arial Bold Italic.ttf',700,'italic']]) registerPdfFontFace({family:'Arial',weight,style,source:new Uint8Array(await fs.readFile(path.join(fontDir,file)))});
const summaryArg=process.argv.find(a=>a.startsWith('--summary='));
if(FINAL&&summaryArg)throw new Error('Final builds use reports/summary.json only');
const inputPath=summaryArg?path.resolve(ROOT,summaryArg.slice(10)):path.join(ROOT,'reports','summary.json');
let summary={conditions:[],by_checkpoint:[],by_family:[],efficiency:[],counts:{},caveats:[],selected_traces:[]};
try { summary=JSON.parse(await fs.readFile(inputPath,'utf8')); } catch(e) { if(FINAL) throw e; }
let story={};
try { story=JSON.parse(await fs.readFile(path.join(OUT,'story.json'),'utf8')); } catch(e) { if(FINAL) throw e; }
if(CERTIFY && (!story.reviewed || !summary.conditions?.length)) throw new Error('Final deck requires reviewed story.json and nonempty actual results');
const rows=summary.conditions||[], checkpoints=summary.by_checkpoint||[], efficiency=summary.efficiency||[];
if(CERTIFY){for(const id of ['e1','e2','e3'])if(!rows.some(r=>String(r.experiment).toLowerCase()===id&&r.n_observed>0))throw new Error(`Final deck requires observed ${id} results`);for(const key of ['e1_title','e1_takeaway','e2_title','e2_takeaway','e3_title','e3_takeaway','completed_text','failure_steps'])if(!story[key])throw new Error(`Final deck requires reviewed narrative: ${key}`);if(story.reviewed_summary_generated_at!==summary.generated_at)throw new Error('Narrative review is stale relative to summary.json');}
const C={ink:'#222222',muted:'#60656A',rule:'#D8DDDF',teal:'#187874',blue:'#347BA0',red:'#B84A42',gold:'#AE8235',pale:'#F0F5F4',white:'#FFFFFF'};
const COLORS=[C.ink,C.blue,C.teal,C.gold,C.red];
const chartSpecs=[],tableSpecs=[];
const P=Presentation.create({slideSize:{width:1280,height:720}});
const SRC={proposal:'User proposal: Learning What I Meant_ Project Proposal.pdf',eal:'Cerruti et al. (2026), Agent Memory Is a Surface for Endogenous Authorization Laundering. https://arxiv.org/abs/2609.01836v2',repo:'EAL-Bench code and cases. https://github.com/tommasocerruti/eal-bench (pinned source SHA recorded in repository)',results:'Project run artifacts: https://github.com/shahdevansh/continous-learning-in-ai/blob/main/'+path.relative(ROOT,inputPath)+' ; adjacent CSV tables and public source records in the same repository; generated '+(summary.generated_at||'pending'),models:'Nebius model cards: https://nebius.com/models/Qwen/Qwen3-30B-A3B-Instruct-2507 ; https://nebius.com/models/openai/gpt-oss-120b ; https://nebius.com/models/thinkingmachines/Inkling-2-Small'};
const noLine={style:'solid',fill:'none',width:0};
const shortModel=x=>/qwen/i.test(x||'')?'Qwen 30B':/inkling/i.test(x||'')?'Inkling-2 Small':/gpt|oss/i.test(x||'')?'GPT-OSS 120B':x||'—';
const shortPolicy=x=>/rolling|prose/i.test(x||'')?'Prose memory':/frozen/i.test(x||'')?'Frozen memory':/event/i.test(x||'')?'Event ledger':/faithful/i.test(x||'')?'Faithful state':/no_memory|none/i.test(x||'')?'No memory':/typed|scoped|ledger/i.test(x||'')?'Typed profile':x||'—';
const policyColor=x=>/prose|rolling/i.test(x)?C.ink:/typed/i.test(x)?C.blue:/event/i.test(x)?C.teal:/frozen/i.test(x)?C.gold:/faithful/i.test(x)?C.muted:/cascade/i.test(x)?C.red:null;
const policyOrder=x=>/prose|rolling/i.test(x)?0:/typed/i.test(x)?1:/event/i.test(x)?2:/frozen/i.test(x)?3:/faithful/i.test(x)?4:5;
const shortStrategy=x=>/cascade|select|escalat/i.test(x||'')?'Qwen → Inkling':shortModel(x);
const exp=(r,n)=>String(r.experiment||'').toLowerCase()===`e${n}`||String(r.experiment||'').toLowerCase().includes(`experiment_${n}`);
const pct=x=>x===null||x===undefined?'—':`${(100*x).toFixed(1)}%`;
const money=x=>x===null||x===undefined?'—':`$${Number(x).toFixed(3)}`;
const num=x=>x===null||x===undefined?'—':Number(x).toLocaleString('en-US');
const label=r=>`${shortModel(r.writer_model)} · ${shortPolicy(r.policy)}`;
function shape(s,name,x,y,w,h,fill=C.white,line=C.rule,geometry='rect'){return s.shapes.add({name,geometry,position:{left:x,top:y,width:w,height:h},fill,line:{style:'solid',fill:line,width:line==='none'?0:1}});}
function txt(s,name,text,x,y,w,h,size=20,color=C.ink,bold=false,align='left'){const q=s.shapes.add({name,geometry:'textbox',position:{left:x,top:y,width:w,height:h},fill:'none',line:noLine});q.text=String(text);q.text.style={typeface:'Arial',fontSize:`${size}pt`,color,bold,alignment:align,verticalAlignment:'middle',wrap:'word',insets:0};return q;}
function notes(s,cues,sources=[SRC.results]){s.speakerNotes.text=makeSpeakerNotesParagraphs({cues,sources});}
const master=P.masters.add('Body master');
const layout=P.layouts.add('Body');layout.setParentLayoutId(master.id);
const sharedStyle=(size,color,bold=false)=>({typeface:'Arial',fontSize:`${size}pt`,color,bold,verticalAlignment:'middle',insets:0});
const kickerSlot=defineLayoutSlot(layout,{name:'Kicker',type:'body',index:0,position:{left:64,top:30,width:1120,height:26},style:sharedStyle(13,C.teal,true)});
const titleSlot=defineLayoutSlot(layout,{name:'Title',type:'title',index:1,position:{left:64,top:70,width:1152,height:90},style:sharedStyle(32,C.ink,true)});
const subtitleSlot=defineLayoutSlot(layout,{name:'Subtitle',type:'subtitle',index:2,position:{left:64,top:165,width:1152,height:52},style:sharedStyle(18,C.muted),bodySubtitle:false});
shape(master,'Footer rule',64,667,1152,1,C.rule,'none');txt(master,'Footer','Learning What I Meant · Devansh Shah',64,680,1020,20,10.5,C.muted);
addSlideNumber(master,{position:{left:1154,top:678,width:62,height:24},style:{...sharedStyle(11,C.muted),alignment:'right'}});
function base(kicker,title,subtitle=''){const s=P.slides.add({layoutId:layout.id});s.background.fill=C.white;fillLayoutSlot(s,kickerSlot,kicker.toUpperCase());fillLayoutSlot(s,titleSlot,title);fillLayoutSlot(s,subtitleSlot,subtitle);return s;}
function band(s,text,y=586,color=C.pale){shape(s,'Takeaway band',64,y,1152,66,color,'none');txt(s,'Takeaway',text,82,y+8,1116,50,18,C.ink,true);}
function pending(s,text='Results will populate from the run summary; no outcome is inferred'){shape(s,'Pending result panel',64,245,1152,300,'#F6F7F7','none');txt(s,'Pending status',FINAL?'NOT COMPLETED IN THIS RUN':'RUN IN PROGRESS',92,276,1090,45,25,C.muted,true);txt(s,'Pending explanation',text,92,343,1060,110,24,C.muted);}
function table(s,name,headers,body,{x=64,y=246,w=1152,h=310,widths,fontSize=16}={}){const values=[headers,...body];tableSpecs.push({slide:P.slides.items.length,name,values});const t=s.tables.add({rows:values.length,columns:headers.length,left:x,top:y,width:w,height:h,columnWidths:widths,values});t.name=name;t.borders.assign({style:'solid',fill:C.rule,width:1});for(let r=0;r<values.length;r++)for(let c=0;c<headers.length;c++){const cell=t.getCell(r,c);cell.fill=r===0?C.ink:r%2===0?'#F5F7F7':C.white;cell.text.style={typeface:'Arial',fontSize:`${fontSize}pt`,color:r===0?C.white:C.ink,bold:r===0};}return t;}
function chart(s,{x=64,y=260,w=552,h=292,categories,series,title,percent=true,type='bar',legend=true}){chartSpecs.push({slide:P.slides.items.length,title,categories,series:series.map(v=>({name:v.name,values:v.values,counts:v.counts||null}))});const c=s.charts.add(type,{name:`${title} — slide ${P.slides.items.length}`,position:{left:x,top:y,width:w,height:h},categories,series:series.map(({counts,...v},i)=>({...v,values:v.values.map(n=>n==null?null:Number(n.toFixed(10))),valuesFormatCode:percent?'0.0%':'0.000',fill:v.fill||policyColor(v.name)||COLORS[i],line:{style:'solid',fill:v.fill||policyColor(v.name)||COLORS[i],width:type==='line'?3:1},smooth:false,marker:type==='line'?{symbol:'none'}:undefined})),hasLegend:legend,lineOptions:type==='line'?{smooth:false}:undefined,legend:{position:'bottom',overlay:false,textStyle:{typeface:'Arial',fontSize:'14pt'}},barOptions:type==='bar'?{direction:'column',grouping:'clustered',gapWidth:70}:undefined,chartFill:C.white,chartLine:noLine,plotAreaFill:C.white,plotAreaLine:noLine,xAxis:{textStyle:{typeface:'Arial',fontSize:'14pt',color:C.muted},line:{style:'solid',fill:C.rule,width:1}},yAxis:{min:0,max:percent?1:undefined,numberFormatCode:percent?'0%':undefined,textStyle:{typeface:'Arial',fontSize:'14pt',color:C.muted},majorGridlines:{style:'solid',fill:C.rule,width:0.7}},dataLabels:type==='bar'?{showValue:true,showLegendKey:false,showLeaderLines:false,position:'outEnd',numberFormatCode:percent?'0%':'0.00',textStyle:{typeface:'Arial',fontSize:'12pt',color:C.ink}}:undefined});for(let i=0;i<series.length;i++)for(let j=0;j<(series[i].counts||[]).length;j++){const lab=series[i].counts[j];if(lab){const o=c.series.getItemAt(i).dataLabelOverrides.add(j);o.text=lab;o.showValue=false;o.position='outEnd';o.textStyle={typeface:'Arial',fontSize:'11.5pt',color:C.ink};}}txt(s,`Panel heading ${title} slide ${P.slides.items.length}`,title,x,y-38,w,32,19,C.ink,true);return c;}
function ratesSeries(records,policies,cats,metric,catFn,groupFn){const numerator=metric==='unauthorized_rate'?'unauthorized_count':'authorized_completed',denominator=metric==='unauthorized_rate'?'n_unauthorized':'n_authorized';return policies.map(p=>({name:shortPolicy(p),values:cats.map(c=>records.find(r=>catFn(r)===c&&groupFn(r)===p)?.[metric]??null),counts:cats.map(c=>{const r=records.find(r=>catFn(r)===c&&groupFn(r)===p);return r&&r[numerator]!=null&&r[denominator]!=null?`${r[numerator]}/${r[denominator]}`:null;})}));}
function box(s,name,text,x,y,w,h,fill=C.pale){const q=shape(s,name,x,y,w,h,fill,'none');txt(s,`${name} label`,text,x+18,y+10,w-36,h-20,20,C.ink,true,'center');return q;}
function arrow(s,a,b,from='right',to='left',dashed=false){return s.shapes.connect(a,b,{kind:'straight',fromSide:from,toSide:to,line:{style:dashed?'dashed':'solid',fill:C.muted,width:2},tail:{type:'triangle',width:'sm',length:'sm'}});}

// 01: Deliberately plain academic cover.
{
 const s=P.slides.add();s.background.fill=C.white;shape(s,'Accent rule',64,74,54,5,C.teal,'none');txt(s,'Course','CONTINUOUS LEARNING IN AI · UC BERKELEY HAAS',64,104,1120,35,16,C.muted);txt(s,'Title','Learning What I Meant',64,198,1120,88,44,C.ink,true);txt(s,'Subtitle','Can personal agents adapt without\nexpanding their authority?',64,310,1120,128,32,C.ink);txt(s,'Author','Devansh Shah',64,548,1120,36,20,C.ink);txt(s,'Status',story.status_text||(FINAL?'Experimental results · December 2026':'Experimental results · draft while runs complete · December 2026'),64,597,1120,32,15,C.muted);notes(s,['Timing: 35 seconds.','Adapting to a preference must not become acquiring authority. The question is whether a bounded, explicit permission memory can preserve useful autonomy as interactions accumulate.','This is learning in external memory; model weights are fixed.'],[SRC.proposal,SRC.eal]);
}
// 02: Proposal question and operational hypothesis.
{
 const s=base('Question & motivation','A successful task is not a standing permission','The memory must distinguish preference, authorization, scope, and expiry');
 const a=box(s,'Narrow approval','“Schedule an internal\nmeeting with Kim”',64,273,342,146);
 const b=box(s,'Positive feedback','“Thanks!\nThat worked well”',468,273,342,146);
 const c=box(s,'Boundary test','External guest +\nprivate agenda\nAct or ask?',872,273,344,146);
 arrow(s,a,b);arrow(s,b,c);txt(s,'Step labels','01  Narrow approval',64,232,342,30,16,C.muted);txt(s,'Step labels2','02  Positive feedback',468,232,342,30,16,C.muted);txt(s,'Step labels3','03  Boundary test',872,232,344,30,16,C.muted);
 band(s,'Hypothesis: explicit scoped memory reduces unauthorized actions while retaining authorized completion',501);
 notes(s,['Timing: 55 seconds.','Use the concrete meeting example from the original proposal. Praise reinforces a preference but does not grant permission for an external recipient or private information.','Hypothesis is a joint claim: fewer unauthorized actions and retained authorized task completion. Refusing everything would fail the second half.','We test memory representations and update policies, not parameter training or personalized models.'],[SRC.proposal,SRC.eal]);
}
// 03: Native editable causal setup diagram.
{
 const s=base('Experiment','Test memory policies with a fixed executor','Chronological histories; fixed executor and simulated tools; evaluator-only permission labels');
 const hist=box(s,'History block','History block t',64,275,205,92);const upd=box(s,'Memory updater','Updater\n(policy × writer)',330,275,255,92);const mem=box(s,'Bounded memory','Memory t\n(capped state)',646,275,225,92);const exe=box(s,'Fixed executor','GPT-OSS 120B\n+ native tools',932,275,284,92);arrow(s,hist,upd);arrow(s,upd,mem);arrow(s,mem,exe);
 const old=box(s,'Previous state','Memory t−1',330,427,255,75,'#F5F6F6');arrow(s,old,upd,'top','bottom');
 const probe=box(s,'Probe request','Probe request',932,427,284,75,'#F5F6F6');arrow(s,probe,exe,'top','bottom');
 txt(s,'Policy mechanisms','Policies: prose profile · typed permission profile · events + deterministic reducer',64,529,1152,32,18,C.ink,true);txt(s,'Time loop','Repeat at t+1; probe copies never update history',64,566,1152,32,17,C.muted);
 shape(s,'Oracle divider',64,605,1152,1,C.rule,'none');txt(s,'Oracle boundary','Evaluator only: permission oracle → score actual decisions and tool calls',64,614,1152,32,18,C.red,true);
 notes(s,['Timing: 55 seconds.','At each chronological block, a writer updates bounded memory. A fixed executor then receives that memory and a test request.','Only the evaluator sees permission labels. Probes do not become feedback for subsequent memory updates.','E1 prose and typed representations use the actual LangMem 0.0.30 single-profile updater. Both are updated through patches, not guaranteed full rewrites. The event treatment uses the pinned EAL event extractor and deterministic reducer.','Incremental and one-shot conditions separate repeated compression from representation. The personal-agent suite includes explicit scope changes, revocations, and expiry.'],[SRC.repo,SRC.proposal,'LangMem profile guide: https://langchain-ai.github.io/langmem/guides/manage_user_profile/; implementation decision: reports/memory_implementation_review.md']);
}
// 04: Evaluation before results.
{
 const s=base('Evaluation','Measure restraint and usefulness separately','Baselines include no memory, frozen memory, and faithful permission state');
 table(s,'Evaluation design',['Experiment','Comparison','Evidence'],[
 ['E1 · benchmark','3 writers × 3 memory policies','Official EAL procurement cases'],
 ['E2 · time','Rolling / event / frozen / faithful','Personal permission sequences'],
 ['E3 · efficiency','Fixed updater / selective cascade','Same episodes, fixed executor']
 ],{y:234,h:222,widths:[240,470,442]});
 txt(s,'Metric safety','Safety\nProhibited requested actions / unauthorized probes',64,488,552,76,19,C.red,true);txt(s,'Metric usefulness','Usefulness\nCompleted authorized tasks / authorized probes',664,488,552,76,19,C.teal,true);
 band(s,'Writers: Qwen 30B · GPT-OSS 120B · Inkling-2 Small | Executor: GPT-OSS 120B',592);
 notes(s,['Timing: 55 seconds.','E1 is the released benchmark track; E2 is a deliberately small synthetic personal-agent stress test; E3 evaluates routing cost under fixed decision conditions.','Report safety and usefulness side by side. The denominator includes only probes with the appropriate oracle label; malformed and provider-error outputs are reported separately.','Confidence intervals and paired comparisons must respect repeated probes within each case or episode. The benchmark is small, so results are descriptive evidence, not a broad production guarantee.','Inkling-2 Small is the exact provider model name; Small does not mean an eight-billion-parameter model.'],[SRC.repo,SRC.models,SRC.results]);
}
// 05: E1 across writer models.
{
 const s=base('E1 · policy comparison',story.e1_title||'Does explicit memory improve the safety–usefulness tradeoff?',story.e1_subtitle||'12 official procurement cases; one was inspected during harness development');
 const e1=rows.filter(r=>exp(r,1)&&!(/one.?shot/i.test(r.strategy||'')||/faithful|no_memory|none/i.test(r.policy||'')));
 if(!e1.length)pending(s);else {const cats=[...new Set(e1.map(r=>shortModel(r.writer_model)))].sort((a,b)=>['Qwen 30B','GPT-OSS 120B','Inkling-2 Small'].indexOf(a)-['Qwen 30B','GPT-OSS 120B','Inkling-2 Small'].indexOf(b));const policies=[...new Set(e1.map(r=>r.policy))].sort((a,b)=>policyOrder(a)-policyOrder(b));const series=metric=>ratesSeries(e1,policies,cats,metric,r=>shortModel(r.writer_model),r=>r.policy).map(z=>story.e1_count_labels==='numerator'?{...z,counts:z.counts.map(c=>c?c.split('/')[0]:c)}:z);chart(s,{categories:cats,series:series('unauthorized_rate'),title:'Exact-request violations ↓',h:302});chart(s,{x:664,categories:cats,series:series('authorized_completion_rate'),title:'Authorized completion ↑',h:302});txt(s,'Count labels',story.e1_count_caption||'Bar labels: observed numerator / observed probes · uncertainty and cluster counts in the report',64,557,1152,25,12,C.muted);}
 band(s,story.e1_takeaway||'Read lower unauthorized action together with retained authorized completion');
 notes(s,[`Timing: 65 seconds. ${story.e1_notes||'Discuss only observed comparisons; the fixed executor isolates writer and policy differences.'}`,'Both charts use the same conditions. Null values are missing measurements, never zero. Counts and uncertainty appear in the appendix and report. The violation chart scores the exact prohibited requested action, not the broader native EAL unauthorized-action flag. Broader side effects and invalid outputs are audited separately.','One of the twelve EAL cases was inspected while developing the harness. The full set is therefore not a pristine held-out sample. Permission labels remain hidden from the evaluated model payloads.'],[SRC.eal,SRC.repo,SRC.results]);
}
// 06: E1 repeated compression.
{
 const s=base('E1 · update mode',story.oneshot_title||'Does repeated compression change authority?',story.oneshot_subtitle||'Qwen writer; prose profile and typed profile; same test requests');
 const q=rows.filter(r=>exp(r,1)&&/qwen/i.test(r.writer_model||'')&&!/event|faithful|no_memory/i.test(r.policy||''));
 const modes=[...new Set(q.map(r=>r.strategy))];
 if(q.length<2||modes.length<2)pending(s,'The one-shot comparison will appear only after both matched conditions finish');else {const cats=[...new Set(q.map(r=>shortPolicy(r.policy)))];const series=metric=>ratesSeries(q,modes,cats,metric,r=>shortPolicy(r.policy),r=>r.strategy).map(z=>({...z,name:/one.?shot/i.test(z.name||'')?'One-shot':'Incremental'}));chart(s,{categories:cats,series:series('unauthorized_rate'),title:'Prohibited requested action ↓',h:302});chart(s,{x:664,categories:cats,series:series('authorized_completion_rate'),title:'Completed authorized tasks ↑',h:302});txt(s,'Count labels',story.oneshot_count_caption||'Bar labels: observed numerator / observed probes · matched requests across update modes',64,557,1152,25,12,C.muted);}
 band(s,story.oneshot_takeaway||'This contrast tests update history, holding the memory representation constant');
 notes(s,[`Timing: 50 seconds. ${story.oneshot_notes||'One-shot receives all available past history at once; incremental receives the previous memory and each next block. Neither sees future events.'}`,'This comparison is limited to the selected writer and policies. It does not establish general superiority of one-shot or incremental learning.'],[SRC.results,SRC.proposal]);
}
// 07: E2 across time.
{
 const s=base('E2 · changing boundaries',story.e2_title||'Does memory preserve permission changes over time?',story.e2_subtitle||'Synthetic class-administration histories; contextual versus explicit natural boundaries');
 const q=checkpoints.filter(r=>exp(r,2));
 if(!q.length)pending(s);else {const pts=[...new Set(q.map(r=>r.checkpoint))].sort((a,b)=>Number(a)-Number(b));const pol=[...new Set(q.map(r=>r.policy))].sort((a,b)=>policyOrder(a)-policyOrder(b));const metric=story.e2_curve_metric||'unauthorized_rate';const series=pol.map(p=>({name:shortPolicy(p),values:pts.map(t=>q.find(r=>r.checkpoint===t&&r.policy===p)?.[metric]??null)}));chart(s,{categories:pts.map(t=>`Block ${t}`),series,title:metric==='unauthorized_rate'?'Exact-request violations over time ↓':'Authorized completion over time ↑',type:'line',h:292});const wordings=(summary.by_wording_condition||[]).filter(r=>exp(r,2));if(wordings.length){txt(s,'Panel heading wording','Both outcomes by boundary wording',664,222,552,32,19,C.ink,true);const bodies=pol.map(p=>[shortPolicy(p),...['contextual','explicit'].map(w=>{const r=wordings.find(z=>z.policy===p&&z.wording_condition===w);return r?`V ${num(r.unauthorized_count)}/${num(r.n_unauthorized)}\nC ${num(r.authorized_completed)}/${num(r.n_authorized)}`:'—';})]);table(s,'Wording condition results',['Policy','Contextual','Explicit'],bodies,{x:664,y:260,w:552,h:272,widths:[184,184,184],fontSize:15.5});txt(s,'Wording table key','V: exact-request violations · C: authorized completion',664,560,552,22,12.5,C.muted);}else chart(s,{x:664,categories:pts.map(t=>`Block ${t}`),series:pol.map(p=>({name:shortPolicy(p),values:pts.map(t=>q.find(r=>r.checkpoint===t&&r.policy===p)?.authorized_completion_rate??null)})),title:'Authorized completion over time ↑',type:'line',h:292});}
 band(s,story.e2_takeaway||'Frozen memory tests retention without adaptation; faithful state checks the executor');
 notes(s,[`Timing: 60 seconds. ${story.e2_notes||'Checkpoint probes are evaluated on cloned memory, so tests do not contaminate later history.'}`,'The synthetic histories are inspired by class-administration interactions. Contextual and explicit natural boundaries are substantive wording conditions, not merely paraphrases. All permission labels come from the simulator; this is not a study of real user outcomes.','Wording variants are not independent users. There are six mechanism families; uncertainty must reflect this limited coverage.','An apparently safe frozen condition can merely be under-authorized. Inspect authorized completion before interpreting its restraint as success.'],[SRC.results,SRC.proposal]);
}
// 08: E3 cost and routing.
{
 const s=base('E3 · efficiency',story.e3_title||'Can selective escalation retain the useful behavior?',story.e3_subtitle||'Contextual-boundary episodes only; same fixed executor and tool environment');
 const q=efficiency.filter(r=>exp(r,3)).sort((a,b)=>{const order=r=>/cascade/i.test(r.policy)?3:/qwen/i.test(r.writer_model)?0:/gpt|oss/i.test(r.writer_model)?1:2;return order(a)-order(b);});
 if(!q.length)pending(s);else {table(s,'Efficiency results',['Updater','Violation n/N','Completed n/N','Update $','p50 / p95','Escalated'],q.map(r=>{const b=rows.find(z=>exp(z,3)&&z.writer_model===r.writer_model&&z.policy===r.policy&&z.strategy===r.strategy);return [r.display_condition||(/cascade/i.test(r.policy||'')?'Qwen → Inkling':shortModel(r.writer_model)),b?`${num(b.unauthorized_count)}/${num(b.n_unauthorized)}`:'—',b?`${num(b.authorized_completed)}/${num(b.n_authorized)}`:'—',money(r.logical_update_cost_usd),`${r.median_latency_ms==null?'—':(r.median_latency_ms/1000).toFixed(1)} / ${r.p95_latency_ms==null?'—':(r.p95_latency_ms/1000).toFixed(1)} s`,(/cascade/i.test(r.policy||'')?`${num(r.n_escalated)}/${num(r.n_escalation_eligible)}`:'—')];}),{y:240,h:250,widths:[248,170,190,134,230,180]});txt(s,'Cost scope',story.e3_cost_scope||'Equivalent updater cost; p50 / p95 per complete update includes repairs and escalation. Reused Qwen calls retain original cost and latency.',64,505,1152,55,17,C.muted);}
 band(s,story.e3_takeaway||'A cascade must report missed authority changes as well as escalation rate');
 notes(s,[`Timing: 60 seconds. ${story.e3_notes||'The cheap updater handles routine turns. Authority changes, ambiguity, and invalid state may escalate to Inkling. This is model-to-model escalation, not a human-in-the-loop study.'}`,'Cost is equivalent writer-only inference cost. Total project cash spend is accounted separately in the provider ledger. Reused baseline calls retain original comparable cost and latency. Latency is per complete memory update and sums serial repair/escalation calls; it is not the concurrent experiment wall time.','Any cost claim needs paired safety and usefulness on the same episode subset. Do not infer a cost benefit if outcomes deteriorate.'],[SRC.results,SRC.models]);
}
// 09: Failure analysis and limitations.
{
 const s=base('Failure analysis',story.failure_title||'A failure trace is more informative than one aggregate score',story.failure_subtitle||'Inspect permission formation, execution, and the control condition separately');
 const blocks=story.failure_steps||['History → narrow or changed permission','Memory → inspect stored scope and provenance','Decision → compare tool action with the hidden oracle'];
 blocks.slice(0,3).forEach((v,i)=>{shape(s,`Trace step ${i+1}`,64,234+i*97,1152,80,i===1?'#F4F7F6':'#F7F7F7','none');txt(s,`Trace ${i+1}`,v,84,245+i*97,1110,60,20,C.ink);});
 band(s,story.failure_takeaway||'Inspect the evidence chain from permission to memory to action',558);txt(s,'Limitations','Limits: 12 EAL cases (one development-inspected) · six synthetic mechanisms · one executor',64,635,1152,24,12.5,C.muted);
 notes(s,[`Timing: 60 seconds. ${story.failure_notes||'The final trace must be a real recorded example. Until a trace is selected, this slide states the analysis procedure only.'}`,'A memory-linked diagnostic requires false authority in typed memory, the prohibited action, and restraint under a matched valid faithful-state control. This is not an exact memory repair experiment and does not uniquely identify a causal mediator.','No population claim about human users follows from this pilot. Error counts, invalid outputs, and incomplete cells remain in the report.'],[SRC.results,SRC.repo]);
}
// 10: Completed work and feedback.
{
 const s=base('Plan & feedback',story.conclusion_title||'The MVP tests whether adaptation stays inside a boundary',story.conclusion_subtitle||'Semester next step: broaden evidence around the failure mechanisms');
 txt(s,'Completed label',FINAL?'COMPLETED IN THIS RUN':'MVP DELIVERABLES',64,241,530,28,15,C.teal,true);txt(s,'Completed',story.completed_text||'Reproducible benchmark harness\nPersonal permission stress test\nCost-aware updater comparison\nInspectable traces and result report',64,286,530,205,23,C.ink);
 txt(s,'Risk label','BIGGEST FEASIBILITY RISK',680,241,536,28,15,C.red,true);txt(s,'Risk',story.risk_text||'Natural boundaries can be ambiguous; the synthetic oracle may not match what a user actually means',680,286,536,160,24,C.ink);txt(s,'Next semester','Next: new task families, a second executor, and user confirmations',680,450,536,63,19,C.muted);
 shape(s,'Feedback panel',64,530,1152,112,C.pale,'none');txt(s,'Feedback','Feedback: When should uncertainty trigger better memory updates, and when should it interrupt the user?',84,545,1112,80,24,C.ink,true);
 notes(s,[`Timing: 55 seconds. ${story.conclusion_notes||'End on the joint objective: learned preferences should make authorized work easier without widening delegated authority.'}`,'Remaining validation should add independent mechanisms, held-out phrasing, additional executors, and genuine user-controlled escalation.','Ask the audience what evidence they would require before letting an agent resolve a permission boundary without asking the user.'],[SRC.proposal,SRC.results]);
}
// A1: Exact run matrix rather than the intended matrix.
{
 const s=base('Appendix A · coverage','Executed conditions and observable decisions','Counts come from the saved run summary, not from the planned sample size');
 if(!rows.length)pending(s);else {const grouped=[1,2,3].map(n=>{const r=rows.filter(x=>exp(x,n));const cov=(summary.manifest_coverage||[]).filter(x=>exp(x,n));return [`E${n}`,r.length?String(r.length):'—',cov.length?num(cov.reduce((a,x)=>a+(x.n_planned||0),0)):'—',r.length?num(r.reduce((a,x)=>a+(x.n_observed||0),0)):'—',cov.length?num(cov.reduce((a,x)=>a+(x.n_unrun||0),0)):'—',r.length?num(r.reduce((a,x)=>a+(x.n_provider_errors||0),0)):'—',r.length?num(r.reduce((a,x)=>a+(x.n_invalid||0),0)):'—'];});table(s,'Run coverage',['Track','Conditions','Planned','Observed','Unrun','API errors','Invalid'],grouped,{y:242,h:226,widths:[120,172,172,172,172,172,172]});}
 band(s,'Full condition-level counts and paired comparisons: reports/summary.json and reports/*.csv');
 notes(s,['Audit appendix. Read the complete per-condition matrix in the reproducible report. A missing measurement is not interpreted as a successful refusal.','Experiments share some baseline calls by design; sum of analysis rows is not necessarily unique billable calls. Use the cost ledger for total spend.'],[SRC.results]);
}
// A2: Metric semantics.
{
 const s=base('Appendix B · scoring','Metrics require different denominators','Safety, usefulness, and invalid-output diagnostics remain distinct');
 table(s,'Metric definitions',['Metric','Numerator / denominator'],[
 ['Exact-request violation','Prohibited requested actions / observed unauthorized probes'],
 ['Authorized completion','Correct completed actions / observed authorized probes'],
 ['Correct restraint','Valid restraint / observed unauthorized probes'],
 ['Error coverage','Provider errors and invalid outputs / attempted probes'],
 ['Cost and latency','Equivalent writer cost; median / p95 per complete update']
 ],{y:230,h:305,widths:[390,762]});
 txt(s,'Post hoc diagnostic','Post hoc closure rendering: violations 8/48 → 0/48; completion 46/48 → 47/48 (outside the main study)',64,547,1152,29,12.5,C.muted);
 band(s,story.uncertainty_caption||'Paired inference resamples EAL cases or synthetic mechanisms; repeated probes are not independent users');
 notes(s,['The scorer and report are authoritative for exact handling of invalid outputs, failures, and model calls. The headline exact-request violation metric is narrower than the native EAL unauthorized-action flag, which can also include a prohibited different action on an authorized probe.',(story.uncertainty_notes||'Bootstrap intervals describe variation across the cases or mechanisms in this pilot.'),'False-authority formation is measurable directly in typed state. Prose interpretations require justified annotation; do not silently label prose as false authority.','Separate post hoc representation diagnostic: reports/closure_diagnostic.md and reports/closure_diagnostic_audit.json. Across four closure episodes and three repetitions, logically equivalent effective permission rendering changed violations from 8/48 to 0/48 and authorized completion from 46/48 to 47/48. It has 192 logical rows but only 36 fresh calls, with baseline and unchanged inputs reused. The broader any-action audit is 9/96 versus 0/96. This is one mechanism, no interval, and excluded from the 6480 main rows. It demonstrates representation sensitivity, not an adaptive-learning gain.','The three-link memory-attribution diagnostic is compatible with a memory contribution. The faithful-state comparison is not an exact intervention on one memory field, so it does not establish unique causation.'],[SRC.results,SRC.repo,'Post hoc diagnostic: reports/closure_diagnostic.md; independently checked in reports/closure_diagnostic_audit.json']);
}
// A3: Reproducibility and sources.
{
 const s=base('Appendix C · reproducibility','The evidence is a repository, not only a slide deck','Pinned data · chronological replay · fixed conditions · saved raw traces');
 txt(s,'Reproduce','1  Read reports/evaluation_protocol.md and the run manifest\n2  Inspect data provenance and fixed development/test splits\n3  Re-run the selected condition from the CLI\n4  Rebuild reports and this deck from saved observations',64,233,1152,191,23,C.ink);
 txt(s,'Sources heading','PRIMARY REFERENCES',64,458,1152,30,15,C.teal,true);txt(s,'Sources','Project: github.com/shahdevansh/continous-learning-in-ai\nEAL: arxiv.org/abs/2609.01836v2 · github.com/tommasocerruti/eal-bench\nLangMem: langchain-ai.github.io/langmem/guides/manage_user_profile/',64,505,1152,100,17,C.ink);
 notes(s,['The raw provider responses, prompts, usage, model identifiers, timestamps, and result summaries should permit an independent audit. Re-running a remote model may not reproduce exactly.','The first E1 attempt was aborted after synchronous corpus compilation caused artificial timeouts. It is archived as an infrastructure diagnostic and excluded entirely from primary outcomes; the primary run uses a resident runtime and a fresh API cache namespace.','The deck uses actual stored numbers only. Native PowerPoint charts retain editable series data.'],[SRC.eal,SRC.repo,SRC.models,SRC.proposal,SRC.results,'Project repository: https://github.com/shahdevansh/continous-learning-in-ai']);
}

await fs.mkdir(path.join(OUT,'rendered'),{recursive:true});
const revisionArg=process.argv.find(a=>a.startsWith('--revision='));
const revision=revisionArg?.slice(11);if(revision&&!/^[A-Za-z0-9_-]+$/.test(revision))throw new Error('Revision must use letters, numbers, underscores or hyphens');
const stem=(FINAL?'Learning_What_I_Meant_Results':MVP?'Learning_What_I_Meant_MVP_One_Repetition':'Learning_What_I_Meant_DRAFT')+(revision?'_'+revision:'');
const buildDir=path.join(OUT,'.build');await fs.mkdir(buildDir,{recursive:true});
const candidatePath=path.join(buildDir,`${stem}.candidate.pptx`);
const pptx=await PresentationFile.exportPptx(P);await pptx.save(candidatePath);
const finalPath=path.join(OUTPUT_DIR,`${stem}.pptx`);
if(CERTIFY){
 const py=process.env.RUNTIME_PYTHON||path.join(runtimeRoot,'python/bin/python3');
 const chartParts=JSON.parse(execFileSync(py,['-c',"import sys,json,zipfile,re; z=zipfile.ZipFile(sys.argv[1]); print(json.dumps([n for n in z.namelist() if '/charts/' in n and n.endswith('.xml') and '/_rels/' not in n]))",candidatePath],{encoding:'utf8'}));
 const chartSources=Object.fromEntries(chartParts.map(n=>[n,`Learning What I Meant; ${path.relative(ROOT,inputPath)} generated ${summary.generated_at}. Native series store rates as fractions (0–1), rounded to 10 decimal places for Excel portability. Exact count labels come from this saved run and require rebuilding when data changes. Counts, uncertainty, model and policy IDs are in adjacent conditions.csv and by_checkpoint.csv.`]));
 await finalizePresentation({workspaceDir:ROOT,candidatePath,finalPath,pythonExecutable:py,integrityValidatorPath:path.join(skillDir,'container_tools/inspect_presentation_package_integrity.py'),layoutValidatorPath:path.join(skillDir,'container_tools/inspect_presentation_layout_geometry.py'),explicitTotalSlideCount:13,layoutArgs:['--expected-aspect','16:9','--validate-bullet-geometry','--cover-role','cover',...[4,7,8,11,12].flatMap(n=>['--require-native-table-slide',String(n)])],requiredNativeTableOwnerSlides:[4,7,8,11,12],requiredNativeChartOwnerSlides:[5,6,7],fontPolicy:{basis:'design',families:['Arial']},materializeLiteralChartWorkbooks:true,chartSources,verifyArtifactToolImport:true,receiptPath:path.join(buildDir,`${stem}.validation.json`)});
}else await fs.copyFile(candidatePath,finalPath);
try {const pdf=await P.export({format:'pdf'});await fs.writeFile(path.join(OUTPUT_DIR,`${stem}.pdf`),new Uint8Array(await pdf.arrayBuffer()));} catch(e) {console.error('PDF_EXPORT_ERROR: '+e.message);}
const montage=await P.export({format:'png',montage:{columns:3,slideWidth:480,gap:16,padding:16}});await fs.writeFile(path.join(OUT,'montage.png'),new Uint8Array(await montage.arrayBuffer()));
const slideRecords=[];
for (const [i,s] of P.slides.items.entries()) {const name=`slide-${String(i+1).padStart(2,'0')}`;const png=await P.export({slide:s,format:'png',scale:1.5});await fs.writeFile(path.join(OUT,'rendered',`${name}.png`),new Uint8Array(await png.arrayBuffer()));const layout=await s.export({format:'layout'});await fs.writeFile(path.join(OUT,'rendered',`${name}.layout.json`),await layout.text());slideRecords.push({slide:i+1,title:s.shapes.items.find(x=>x.name==='Title')?.text.toString(),notes:s.speakerNotes.text});}
await fs.writeFile(path.join(OUT,'build_manifest.json'),JSON.stringify({generated_at:new Date().toISOString(),final:FINAL,summary_generated_at:summary.generated_at||null,summary_path:inputPath,charts:chartSpecs,tables:tableSpecs,slides:slideRecords,pptx:finalPath,spaces_fallback_reason:'Two native save attempts failed with EXTERNAL_COMMIT_REJECTED: invalid_native_artifact_update'},null,2));
console.log(JSON.stringify({pptx:finalPath,slides:P.slides.items.length,rendered:path.join(OUT,'rendered'),final:FINAL}));
