'use strict';
const $=id=>document.getElementById(id);
let token=location.hash.slice(1)||sessionStorage.getItem('routeToken')||'';sessionStorage.setItem('routeToken',token);
const params=new URLSearchParams(location.search);
function validProfileName(name){return /^[A-Za-z0-9_-]{1,32}$/.test(name)&&name.toLowerCase()!=='default';}
const profileParam=params.get('profile')||'';
const profile=profileParam&&profileParam.toLowerCase()!=='default'?profileParam:'';
const requestedMode=params.get('mode');
const mode=(profile&&['sim','debug','protocol','scores'].includes(requestedMode))?requestedMode:null;
history.replaceState(null,'',location.pathname+location.search);
$('profileName').textContent=profile||'未选择';
function urlForProfile(name,modeName){return '/?profile='+encodeURIComponent(name)+'&mode='+modeName;}
function enterGateMode(modeName){const name=$('gateProfile').value;if(!name){$('gateError').textContent='请先选择已有实例，或新建实例后再进入模式';return;}$('gateError').textContent='';location.href=urlForProfile(name,modeName);}
$('enterProtocol').onclick=()=>enterGateMode('protocol');
$('enterSim').onclick=()=>enterGateMode('sim');
$('enterDebug').onclick=()=>enterGateMode('debug');
$('enterScores').onclick=()=>enterGateMode('scores');
$('gateProfile').onchange=()=>{$('gateError').textContent='';};
$('gateCreateProfile').onclick=()=>{const name=$('gateNewProfile').value.trim();if(!validProfileName(name)){$('gateError').textContent='配置编号仅允许 1–32 位字母、数字、_ 或 -，且不能使用 default';return;}$('gateError').textContent='';location.href=urlForProfile(name,'debug');};
$('openProfile').onclick=()=>{const name=$('profile').value.trim();if(!validProfileName(name)){error(new Error('配置编号仅允许 1–32 位字母、数字、_ 或 -，且不能使用 default'));return;}location.href=urlForProfile(name,mode||'debug');};
let route=[],presets=[],center=[30.5122,114.4138],zoom=17,lastState=null;
let latestBusy=false,actionBusy=false,settingsRevision=0,settingsConflict=false;
let initialized=false,dirtyVersion=0,savedVersion=0,saveTimer=null,saveQueue=Promise.resolve(),listedProfiles='';
let batchBusy=false,batchPending=null,batchLiveId=null;
let profileEntries=[],anyProfileBusy=false,lastBound='',debugLocked=false,poll=null;
let calendarData=null,calendarMonth='',calendarSignature='',calendarSelected='';
let protocolState=null,protocolActionBusy=false,protocolLoginModalOpen=false,protocolFeedback='';
const protocolBatchSelected=new Set(),protocolBatchInputs=new Map(),protocolBatchEligibility=new Map();
let protocolBatchCandidateSignature='',listedProfileNames=[];
let loginModalMode='qr',loginQrPayload='';
let scoresState=null,scoreActionBusy=false;
const batchSelected=new Set(),batchInputs=new Map();
const valueFields=['km','pace','deviation','ramp','loop','direction','instance','mumu_home','sports_version','preset'];
const flagFields=['random_start','orientation','automatic','fast'];
const phaseNames={idle:'未开始',paused:'待继续',checking:'检测中',mumu:'检查安装',instance:'检查实例',apk:'检查应用',login:'等待登录',bridges:'连接中',simulation:'回放中',end:'结束确认',complete:'已完成',failed:'失败',cancelled:'已停止'};
function updateProfiles(names,entries=[]){
 names=names||(profile?[profile]:[]);const signature=JSON.stringify([names,entries]);if(signature===listedProfiles)return;listedProfiles=signature;
 const selected=$('savedProfiles').value;$('savedProfiles').replaceChildren();$('profileStates').replaceChildren();
 for(const name of names){
  const entry=entries.find(e=>e.name===name),label=name;
  $('savedProfiles').add(new Option(label+(entry?' · '+(phaseNames[entry.phase]||entry.phase):''),name));
  if(entry){const row=document.createElement('li');row.textContent=label+' · '+(entry.instance?'实例 '+entry.instance:'尚未绑定实例')+' · '+(phaseNames[entry.phase]||entry.phase)+(entry.busy?'（运行中）':'');$('profileStates').append(row);}
 }
 listedProfileNames=names.slice();
 $('savedProfiles').value=names.includes(selected)?selected:(names.includes(profile)?profile:names[0]||'');
 renderBatchChoices(names,entries);renderProtocolBatchChoices(names,entries);
 profileEntries=entries;anyProfileBusy=entries.some(e=>e.busy||e.view_busy);updateModeSwitch();applyDebugLock();
}
function updateBatchControls(){
 $('batchStart').disabled=batchBusy||actionBusy||latestBusy||(!batchPending&&!batchSelected.size);
 $('batchStart').textContent=batchPending&&!batchBusy?'重试同一启动请求':'一键启动勾选配置';
 for(const id of ['batchSelectAll','batchClear'])$(id).disabled=batchBusy||!!batchPending;
 for(const input of batchInputs.values())input.disabled=batchBusy||!!batchPending;
}
function renderBatchChoices(names,entries){
 $('batchChoices').replaceChildren();batchInputs.clear();
 for(const name of [...batchSelected])if(!names.includes(name))batchSelected.delete(name);
 for(const name of names){
  const entry=entries.find(e=>e.name===name),row=document.createElement('label'),input=document.createElement('input');
  input.type='checkbox';input.checked=batchSelected.has(name);input.setAttribute?.('aria-label','批量启动 '+name);
  input.onchange=()=>{if(input.checked)batchSelected.add(name);else batchSelected.delete(name);updateBatchControls();};
  row.append(input,document.createTextNode(name+(entry?.instance?' · 实例 '+entry.instance:' · 未绑定')+(entry?.busy?'（运行中，将跳过）':'')));
  $('batchChoices').append(row);batchInputs.set(name,input);
 }
 updateBatchControls();
}
function showBatchResults(rows=[]){
 $('batchResults').replaceChildren();
 for(const row of rows){const item=document.createElement('li');item.textContent=row.name+'：'+row.message;$('batchResults').append(item);}
}
const stepTitles={mumu:'MuMu 安装',instance:'Android实例',apk:'两个 APK',login:'登录状态',bridges:'全程桥接',simulation:'路线回放',end:'结束确认',shutdown:'关闭所选实例'};
function phaseLabel(name){return phaseNames[name]||name||'';}
function processLine(entry){return `PID ${entry.pid??'—'} · ${entry.kind==='bridge'?'桥接':'命令'} · ${entry.label}${entry.stage?' · 阶段 '+phaseLabel(entry.stage):''}${entry.started_at?' · 开始 '+entry.started_at:''}${entry.duration!==null&&entry.duration!==undefined?' · 耗时 '+entry.duration+'s':''}${entry.error?' · '+String(entry.error).split('\n')[0]:''}`;}
function liveRowLines(row){
 const lines=[];
 if(row.message)lines.push('状态：'+row.message);
 if(row.error)lines.push('错误：'+row.error);
 if(row.dispatch_message&&row.dispatch_message!==row.message)lines.push('批量请求：'+(row.dispatch_status||'')+' — '+row.dispatch_message);
 const steps=row.steps||{};
 for(const [key,title]of Object.entries(stepTitles)){const step=steps[key];if(step)lines.push(' · '+title+'：'+step.status+' — '+step.message);}
 const processes=row.processes||[];
 lines.push('控制台启动中的进程：'+(processes.length?'':'无'));
 for(const entry of processes)lines.push('  '+processLine(entry));
 return lines.join('\n');
}
function diagnosticLines(data){
 const lines=[];
 lines.push('配置：'+(data.profile||'')+' · 阶段：'+phaseLabel(data.phase)+' · 运行中：'+(data.busy?'是':'否'));
 if(data.message)lines.push('状态：'+data.message);
 if(data.error)lines.push('错误：'+data.error);
 const steps=data.steps||{};
 lines.push('步骤：');
 for(const [key,title]of Object.entries(stepTitles)){const step=steps[key];if(step)lines.push('  '+title+'：'+step.status+' — '+step.message);}
 const running=data.running||[];
 lines.push('控制台启动中的进程：'+(running.length?'':'无'));
 for(const entry of running)lines.push('  '+processLine(entry));
 const recent=data.recent||[];
 lines.push('最近命令（'+recent.length+'）：');
 for(const entry of recent.slice(-25))lines.push('  ['+entry.status+'] '+entry.started_at+' '+(entry.kind==='bridge'?'桥接':'命令')+' '+entry.label+' | rc='+(entry.returncode??'—')+' | '+(entry.duration??'—')+'s'+(entry.error?' | '+String(entry.error).replace(/\s+/g,' ').slice(0,160):''));
 if(recent.length>25)lines.push('  …（仅显示最近 25 条，共 '+recent.length+' 条）');
 for(const [name,log]of Object.entries(data.logs||{})){lines.push('--- '+name+'（'+log.size+' 字节）---');lines.push(log.tail||'');}
 return lines.join('\n');
}
async function loadDiagnosticText(name,pre,prefix='',view=null){
 const seq=view?++view.seq:0,top=pre.scrollTop||0;
 try{
  const data=await api('diagnostics?profile='+encodeURIComponent(name));
  if(view&&seq!==view.seq)return;
  pre.textContent=(prefix?prefix+'\n':'')+diagnosticLines(data);
 }catch(e){
  if(view&&seq!==view.seq)return;
  pre.textContent=(prefix?prefix+'\n':'')+'诊断加载失败：'+e.message;
 }
 try{pre.scrollTop=top;}catch(_){}
}
const liveViews=new Map();let liveSignature='';
function renderBatchLive(result){
 const rows=result.rows||[],meta=$('batchMonitorMeta');
 if(!result.available||!rows.length){liveViews.clear();liveSignature='';$('batchLive').replaceChildren();meta.textContent='尚无批量启动记录；启动后这里会实时显示每个配置的步骤、进程与报错。';return;}
 const parts=[];
 if(result.created)parts.push('请求时间 '+new Date(result.created*1000).toLocaleTimeString());
 parts.push('配置 '+rows.length+' 个');
 parts.push('运行中 '+rows.filter(row=>row.busy).length);
 parts.push('失败 '+rows.filter(row=>row.dispatch_status==='failed'||row.phase==='failed'||row.dispatch_status==='invalid').length);
 meta.textContent=parts.join(' · ')+' · 点击配置行展开步骤与进程';
 const signature=JSON.stringify(rows.map(row=>[row.name,row.dispatch_status,row.phase,row.busy,row.message,row.error,row.dispatch_message,row.instance,row.steps,row.processes]));
 if(signature===liveSignature)return;liveSignature=signature;
 const items=[],seen=new Set();
 for(const row of rows){
  seen.add(row.name);let view=liveViews.get(row.name);
  if(!view){
   const li=document.createElement('li'),details=document.createElement('details'),summary=document.createElement('summary'),pre=document.createElement('pre');
   view={li,details,summary,pre,base:'',seq:0};
   details.append(summary,pre);li.append(details);
   details.ontoggle=()=>{if(details.open)loadDiagnosticText(row.name,view.pre,view.base,view);};
   liveViews.set(row.name,view);
  }
  const dispatch=row.dispatch_status||'',phase=row.phase||'';
  const errorText=row.error||((dispatch==='invalid'||dispatch==='failed')?row.dispatch_message:'')||'';
  const failed=!!errorText||phase==='failed'||dispatch==='invalid'||dispatch==='failed';
  const statusLabel=phase?phaseLabel(phase)+(row.busy?' · 运行中':''):(dispatch==='invalid'?'检查未通过':dispatch==='skipped_running'?'运行中，已跳过':dispatch==='failed'?'发起失败':dispatch==='started'?'已发起':dispatch==='not_started'?'未启动':dispatch);
  let head=row.name+' ｜ '+statusLabel;
  if(row.instance)head+=' ｜ 实例 '+row.instance;
  if(errorText)head+=' ｜ '+String(errorText).split('\n')[0].slice(0,140);
  view.summary.textContent=head;
  view.summary.className='live-summary'+(failed?' failed':'');
  view.li.className='live-item '+(failed?'is-failed':row.busy?'is-running':phase==='complete'?'is-complete':'');
  view.base='当前状态快照：\n'+liveRowLines(row);
  if(view.details.open){
   const top=view.pre.scrollTop||0;
   view.pre.textContent=view.base;
   try{view.pre.scrollTop=top;}catch(_){}
   loadDiagnosticText(row.name,view.pre,view.base,view);
  }else view.pre.textContent=view.base;
  items.push(view.li);
 }
 for(const name of [...liveViews.keys()])if(!seen.has(name))liveViews.delete(name);
 $('batchLive').replaceChildren(...items);
}
async function refreshLive(){
 if(mode!=='sim')return;
 const suffix=batchLiveId?'?request_id='+encodeURIComponent(batchLiveId):'';
 const result=await api('batch-status'+suffix);
 if(!batchLiveId&&result.available&&!result.created)return;
 renderBatchLive(result);
}
async function refreshProcesses(){
 if(mode!=='sim')return;
 const result=await api('processes'),processes=result.processes||[];
 $('processCount').textContent=processes.length?'（'+processes.length+'）':'（无）';
 $('processList').textContent=processes.length?processes.map(entry=>'配置 '+(entry.profile||'')+' · '+processLine(entry)).join('\n'):'当前没有控制台启动中的进程';
}
$('copyDiagnostics').onclick=async()=>{
 $('copyStatus').textContent='正在整理诊断信息…';
 try{
  const suffix=batchLiveId?'?request_id='+encodeURIComponent(batchLiveId):'';
  const status=await api('batch-status'+suffix),lines=['RouteReplay 诊断信息 '+new Date().toLocaleString()];
  const rows=status.available?(status.rows||[]):[];
  if(rows.length){
   lines.push('批量请求 '+(status.request_id||'')+(status.created?' · '+new Date(status.created*1000).toLocaleString():''));
   for(const row of rows){
    lines.push('\n=== 配置 '+row.name+' ===');lines.push(liveRowLines(row));
    try{const data=await api('diagnostics?profile='+encodeURIComponent(row.name));lines.push(diagnosticLines(data));}
    catch(e){lines.push('诊断获取失败：'+e.message);}
   }
   if(!rows.some(row=>row.name===profile)){
    lines.push('\n=== 当前配置 '+profile+' ===');
    try{lines.push(diagnosticLines(await api('diagnostics')));}catch(e){lines.push('诊断获取失败：'+e.message);}
   }
  }else{
   lines.push('\n=== 当前配置 '+profile+' ===');lines.push(diagnosticLines(await api('diagnostics')));
  }
  const text=lines.join('\n');
  if(navigator.clipboard&&navigator.clipboard.writeText){await navigator.clipboard.writeText(text);$('copyStatus').textContent='已复制 '+text.length+' 字符';}
  else throw new Error('当前浏览器不支持剪贴板接口');
 }catch(e){$('copyStatus').textContent='复制失败：'+e.message;}
};$('batchSelectAll').onclick=()=>{if(batchBusy||batchPending)return;for(const [name,input]of batchInputs){batchSelected.add(name);input.checked=true;}updateBatchControls();};
$('batchClear').onclick=()=>{if(batchBusy||batchPending)return;batchSelected.clear();for(const input of batchInputs.values())input.checked=false;updateBatchControls();};
$('batchStart').onclick=async()=>{
 if(batchBusy||actionBusy||latestBusy)return;
 const names=batchPending?.profiles||[...batchInputs.keys()].filter(name=>batchSelected.has(name));
 if(!names.length){error(new Error('请先勾选需要启动的配置'));return;}
 batchPending=batchPending||{profiles:names,request_id:crypto.randomUUID().replaceAll('-','')};
 batchBusy=true;updateBatchControls();if(lastState)state(lastState);
 $('batchStatus').textContent='正在检查各配置保存的参数与实例冲突…';
 try{
  const used=batchPending;const reply=await api('batch-start',used);showBatchResults(reply.results);
  batchLiveId=reply.request_id||used.request_id;batchPending=null;
  $('batchStatus').textContent='批量启动请求已处理；已发起不代表流程已就绪，请在下方实时监视查看各配置进度、进程与报错。';
  await Promise.all([refreshProfiles().catch(()=>{}),refreshLive().catch(()=>{}),refreshProcesses().catch(()=>{})]);
 }catch(e){
  if(e.payload?.results)showBatchResults(e.payload.results);
  if(e.payload?.accepted===false){batchPending=null;$('batchStatus').textContent='检查未通过，未启动任何新配置。';}
  else $('batchStatus').textContent='请求结果尚未确认；可重试同一请求，不会重复发送已记录的启动。';
  error(e);
 }finally{batchBusy=false;updateBatchControls();if(lastState)state(lastState);}
};
$('savedProfiles').onchange=async()=>{
 const selected=$('savedProfiles').value;if(!selected||selected===profile)return;
 if(mode==='debug'&&!debugLocked){try{await saveSettingsNow();}catch(e){}}
 location.href=urlForProfile(selected,mode||'sim');
};
async function refreshProfiles(){const result=await api('profiles');updateProfiles(result.profiles,result.entries);}
function draft(){const values=Object.fromEntries(valueFields.map(id=>[id,$(id).value]));values.preset=$('preset').value===''?'':(presets[Number($('preset').value)]?.id||'');return{points:route.map(p=>p.map(v=>Number(v.toFixed(8)))),values,flags:Object.fromEntries(flagFields.map(id=>[id,$(id).checked]))};}
function savedInstance(value){if(value&&![...$('instance').options].some(o=>o.value===value))$('instance').add(new Option(value+' · 当前未检测到',value));$('instance').value=value||'';}
function restoreDraft(saved){route=saved.points.map(p=>p.slice());for(const id of valueFields)if(id!=='preset'&&id!=='instance'&&Object.hasOwn(saved.values,id))$(id).value=saved.values[id];savedInstance(saved.values.instance||lastBound||'');for(const id of flagFields)if(Object.hasOwn(saved.flags,id))$(id).checked=saved.flags[id];const index=presets.findIndex(p=>p.id===saved.values.preset);$('preset').value=index<0?'':String(index);if(route.length)center=route[0].slice();changed();recommendation();}
function markDirty(){if(!initialized||debugLocked)return;dirtyVersion++;$('saveStatus').textContent='有修改，等待保存…';clearTimeout(saveTimer);saveTimer=setTimeout(()=>saveSettingsNow().catch(()=>{}),500);}
function saveSettingsNow(){
 clearTimeout(saveTimer);if(debugLocked)return saveQueue;if(!initialized||savedVersion>=dirtyVersion)return saveQueue;
 const version=dirtyVersion,payload=draft();
 const pending=saveQueue.catch(()=>{}).then(async()=>{
  if(settingsConflict)throw new Error('其他窗口已保存配置，请点击“读取已保存配置”后继续');
  if(version<=savedVersion)return;
  try{
   const result=await api('settings',payload,{'If-Match':String(settingsRevision)});
   settingsRevision=result.settings.revision??settingsRevision+1;savedVersion=Math.max(savedVersion,version);
   updateProfiles(result.profiles,result.entries);
   $('saveStatus').textContent=version===dirtyVersion?'已保存 · '+new Date(result.settings.updated*1000).toLocaleTimeString():'有修改，等待保存…';return result;
  }catch(e){if(e.status===409)settingsConflict=true;$('saveStatus').textContent='保存失败：'+e.message;throw e;}
 });saveQueue=pending;return pending;
}
$('loadSettings').onclick=async()=>{
 if(debugLocked){$('saveStatus').textContent='模拟运行中，禁止调试配置';return;}
 try{await saveQueue.catch(()=>{});const result=await api('profiles');if(!result.settings?.draft)throw new Error(result.settings?.error||'此配置还没有已保存参数');
  initialized=false;restoreDraft(result.settings.draft);savedInstance(result.settings.draft.values.instance||lastBound||'');initialized=true;settingsRevision=result.settings.revision||0;settingsConflict=false;dirtyVersion=savedVersion=0;
  clearTimeout(saveTimer);$('saveStatus').textContent='已读取最新保存参数';$('error').textContent='';updateProfiles(result.profiles,result.entries);renderSimSummary();
 }catch(e){error(e);}
};
window.addEventListener('beforeunload',e=>{if(dirtyVersion>savedVersion){e.preventDefault();e.returnValue='';}});
window.addEventListener('blur',()=>{if(initialized&&!settingsConflict)saveSettingsNow().catch(()=>{});});
document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='hidden'&&!settingsConflict)saveSettingsNow().catch(()=>{});});
$('saveSettings').onclick=()=>{markDirty();saveSettingsNow().catch(error);};
for(const event of ['input','change'])document.addEventListener(event,e=>{if(valueFields.includes(e.target.id)||flagFields.includes(e.target.id))markDirty();});
window.addEventListener('focus',()=>refreshProfiles().catch(error));

const canvas=$('map'),ctx=canvas.getContext('2d'),tiles=new Map();
async function api(path,data,extraHeaders={}){
 const full=path.includes('profile=')?path:path+(path.includes('?')?'&':'?')+'profile='+encodeURIComponent(profile);
 const response=await fetch('/api/'+full,{method:data===undefined?'GET':'POST',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json',...extraHeaders},body:data===undefined?undefined:JSON.stringify(data)});
 const result=await response.json();if(!response.ok){const failure=new Error(result.error||result.message||'请求失败');failure.status=response.status;failure.payload=result;throw failure;}return result;
}
function error(e){$('error').textContent=e.message||String(e);}
function protocolBusy(){return protocolActionBusy||!!(protocolState&&((protocolState.job||{}).status==='running'||(protocolState.batch||{}).running||(protocolState.login||{}).status==='running'));}
function scoresBusy(){return scoreActionBusy||!!(scoresState&&scoresState.busy);}
function isAnyBusy(){return anyProfileBusy||!!lastState?.busy||actionBusy||latestBusy||batchBusy||protocolBusy()||scoresBusy();}
function updateModeSwitch(){
 const btn=$('modeSwitch');if(!btn||!mode)return;
 const busy=isAnyBusy();
 btn.disabled=busy;
 btn.textContent=busy?(scoresBusy()?'看成绩中，不能回到主界面':'回放中，不能回到主界面'):'回到主界面';
 btn.title=busy?'请先停止当前任务再返回主界面':'返回主界面选择模式';
}
function applyDebugLock(){
 const locked=mode==='debug'&&isAnyBusy();
 if(locked===debugLocked)return;
 debugLocked=locked;
 const root=$('appShell');
 if(root&&root.querySelectorAll){
  root.querySelectorAll('[data-mode="debug"] input,[data-mode="debug"] select,[data-mode="debug"] textarea,[data-mode="debug"] button').forEach(el=>{el.disabled=locked;});
 }
 if(locked)$('saveStatus').textContent='运行中，禁止调试配置';
}
function currentInstanceText(){
 const sel=$('instance');if(!sel)return '';
 const opt=[...sel.options].find(o=>o.value===sel.value);
 return opt?opt.textContent:(sel.value||'自动选择实例');
}
function renderSimSummary(){
 const el=$('simSummary');if(!el)return;
 const directionSel=$('direction');
 const directionText=[...directionSel.options].find(o=>o.value===directionSel.value)?.textContent||'';
 const flags=[];if($('random_start').checked)flags.push('随机起点');if($('automatic').checked)flags.push('自动开始/结束');if($('fast').checked)flags.push('快速一键');if($('orientation').checked)flags.push('姿态同步');
 const items=[['当前配置',profile],['目标公里数',($('km').value||'-')+' km'],['配速',($('pace').value||'-')+' / km'],['路线',route.length+' 个点 · '+($('loop').value==='true'?'成环':'来回')],['方向',directionText],['体育应用',($('sports_version').value||'-')],['Android实例',currentInstanceText()],['附加选项',flags.length?flags.join('、'):'无']];
 el.replaceChildren(...items.map(([k,v])=>{const d=document.createElement('div');d.className='summary-item';const label=document.createElement('span');label.textContent=k;const strong=document.createElement('strong');strong.textContent=v;d.append(label,strong);return d;}));
}
function setBodyMode(){
 if(!mode){document.body.classList.add('gate');document.body.classList.remove('mode-sim','mode-debug','mode-protocol','mode-scores');return;}
 document.body.classList.remove('gate');document.body.classList.toggle('mode-protocol',mode==='protocol');document.body.classList.toggle('mode-sim',mode==='sim');document.body.classList.toggle('mode-debug',mode==='debug');document.body.classList.toggle('mode-scores',mode==='scores');
 $('modeBadge').textContent=mode==='protocol'?'协议模式 · 纯协议直接提交':mode==='sim'?'模拟器回放 · 参数只读':mode==='scores'?'看成绩模式 · 只加载兼容补丁':'配置模式 · 仅编辑参数';
}
$('modeSwitch').onclick=async()=>{
 if(!mode||isAnyBusy())return;
 if(mode==='debug')await saveSettingsNow().catch(()=>{});
 location.href='/?profile='+encodeURIComponent(profile);
};
function paceSeconds(){const m=/^(\d{1,2}):([0-5]\d)$/.exec($('pace').value.trim());if(!m)throw new Error('配速格式例如 6:00');return Number(m[1])*60+Number(m[2]);}
function recommendation(){try{const seconds=paceSeconds();if(seconds<36||seconds>3600)throw new Error('配速范围 0:36–60:00');const mean=3600/seconds,f=Math.min(.05,Math.max(0,1-mean/100)),format=x=>{const v=Math.round(x);return Math.floor(v/60)+':'+String(v%60).padStart(2,'0');};$('recommend').textContent=`配速区间 ${format(seconds*(1-f))}–${format(seconds*(1+f))} / km（自动生成）`;}catch(e){$('recommend').textContent=e.message;}}

function config(){const result={points:route.map(p=>p.map(v=>Number(v.toFixed(8)))),pace_seconds:paceSeconds(),loop:$('loop').value==='true',direction:Number($('direction').value),instance:$('instance').value,sports_version:$('sports_version').value,mumu_home:$('mumu_home').value.trim()};for(const id of ['km','deviation','ramp'])result[id]=Number($(id).value);for(const id of ['random_start','orientation','automatic','fast'])result[id]=$(id).checked;return result;}
function restore(c){if(!c)return;$('sports_version').value=c.sports_version||'1.2.1';route=c.points;for(const id of ['km','deviation','ramp','mumu_home'])$(id).value=c[id]??'';for(const id of ['random_start','orientation','automatic','fast'])$(id).checked=!!c[id];$('loop').value=String(c.loop);$('direction').value=c.direction;savedInstance(c.instance||lastBound||'');$('pace').value=Math.floor(c.pace_seconds/60)+':'+String(c.pace_seconds%60).padStart(2,'0');if(route.length)center=route[0].slice();changed();recommendation();}
function state(s){
 lastState=s;const blocked=s.busy||actionBusy||latestBusy||batchBusy,terminal=['complete','failed','cancelled'].includes(s.phase),existing=!!s.config&&!terminal;
 updateBatchControls();
 $('status').textContent=s.message;$('start').disabled=blocked||terminal;$('start').textContent=existing?'继续原任务（原参数）':'一键开始';
 $('new').disabled=blocked||!['complete','failed','cancelled','idle'].includes(s.phase);$('stop').disabled=actionBusy||latestBusy||(!s.busy&&s.phase==='idle');$('quit').disabled=blocked;
 $('restoreJob').disabled=!s.config;const bound=s.resolved_instance||s.config?.instance||'';
 if(bound&&bound!==lastBound){lastBound=bound;if(initialized&&!settingsConflict&&dirtyVersion<=savedVersion)savedInstance(bound);}
 $('steps').replaceChildren();
 for(const [key,title]of Object.entries(stepTitles)){const step=s.steps[key]||{status:'pending',message:'尚未检测'},li=document.createElement('li'),tag=document.createElement('span');tag.className=step.status;tag.textContent=({pending:'待检测',running:'进行中',waiting:'等待处理',done:'已确认',skipped:'已跳过',failed:'失败'})[step.status]||step.status;li.append(tag,document.createTextNode(title+' · '+step.message));$('steps').append(li);}
 if(s.phase==='failed')$('error').textContent=s.message;
 updateModeSwitch();applyDebugLock();renderSimSummary();
}
$('restoreJob').onclick=()=>{if(!lastState?.config)return;restore(lastState.config);$('preset').value='';markDirty();};
function localDateKey(dateValue){const d=dateValue||new Date();return d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0');}
function calendarStat(value,label,extra){const el=document.createElement('span');el.className='cal-stat'+(extra?' '+extra:'');const strong=document.createElement('strong');strong.textContent=String(value);el.append(strong,document.createTextNode(' '+label));return el;}
function renderCalendarDetail(){
 const box=$('calDetail');if(!box||!calendarData)return;
 if(!calendarSelected){box.hidden=true;box.replaceChildren();return;}
 const bucket=(calendarData.days||{})[calendarSelected];
 const parts=calendarSelected.split('-').map(Number),dayDate=new Date(parts[0],parts[1]-1,parts[2]);
 const week=['周日','周一','周二','周三','周四','周五','周六'][dayDate.getDay()];
 const heading=document.createElement('h3');heading.textContent=calendarSelected+' · '+week+' · 共 '+((bucket&&bucket.count)||0)+' 次完整完成';
 box.hidden=false;box.replaceChildren(heading);
 if(!bucket||!(bucket.entries||[]).length){const empty=document.createElement('div');empty.className='cal-empty';empty.textContent='这一天没有完整完成的记录。';box.append(empty);return;}
 for(const entry of bucket.entries){
  const row=document.createElement('div');row.className='cal-entry';
  const time=document.createElement('time');time.textContent=entry.time||String(entry.ts||'').slice(11,19);
  const chip=document.createElement('span');chip.className='cal-chip';chip.textContent=entry.profile;
  const text=document.createElement('span');text.textContent=entry.mode==='protocol'?'协议 · 待审（提交成功计 1 次）':'模拟器 · 已确认结束（计 1 次）';
  row.append(time,chip,text);box.append(row);
 }
}
function renderCalendar(){
 if(!calendarData)return;
 const days=calendarData.days||{},profiles=calendarData.profiles||[];
 const today=calendarData.today||localDateKey();
 if(!calendarMonth)calendarMonth=today.slice(0,7);
 const [year,month]=calendarMonth.split('-').map(Number);
 const monthPrefix=String(year)+'-'+String(month).padStart(2,'0');
 let monthTotal=0;const monthBy={};
 for(const [day,bucket] of Object.entries(days)){
  if(!day.startsWith(monthPrefix+'-'))continue;
  monthTotal+=bucket.count||0;
  for(const [name,count] of Object.entries(bucket.profiles||{}))monthBy[name]=(monthBy[name]||0)+count;
 }
 $('calTitle').textContent=year+'年'+month+'月';
 const summary=[calendarStat(monthTotal,'次 · 本月完整完成','total'),calendarStat((days[today]&&days[today].count)||0,'次 · 今天')];
 for(const name of profiles)summary.push(calendarStat(monthBy[name]||0,'次 · '+name));
 $('calSummary').replaceChildren(...summary);
 const lead=(new Date(year,month-1,1).getDay()+6)%7,totalDays=new Date(year,month,0).getDate();
 const cells=[];
 for(let i=0;i<lead;i++){const blank=document.createElement('div');blank.className='cal-day blank';cells.push(blank);}
 for(let d=1;d<=totalDays;d++){
  const date=monthPrefix+'-'+String(d).padStart(2,'0'),bucket=days[date];
  const button=document.createElement('button');button.type='button';
  button.className='cal-day'+(bucket?' has':'')+(date===today?' today':'')+(date===calendarSelected?' selected':'');
  const num=document.createElement('span');num.className='cal-num';num.textContent=String(d);button.append(num);
  if(bucket){
   const total=document.createElement('span');total.className='cal-count';total.textContent=String(bucket.count);button.append(total);
   const chips=document.createElement('span');chips.className='cal-chips';
   for(const [name,count] of Object.entries(bucket.profiles||{})){
    const chip=document.createElement('span');chip.className='cal-chip';chip.textContent=name+(count>1?' ×'+count:'');chip.title=name+'：'+count+' 次';
    chips.append(chip);
   }
   button.append(chips);
   button.title=date+' · 共 '+bucket.count+' 次：'+Object.entries(bucket.profiles||{}).map(([name,count])=>name+' '+count+' 次').join('，');
  }else button.title=date+' · 无完整完成记录';
  button.onclick=()=>{calendarSelected=date;renderCalendar();};
  cells.push(button);
 }
 $('calGrid').replaceChildren(...cells);
 renderCalendarDetail();
}
async function refreshCalendar(){
 if(mode)return;
 const data=await api('calendar');
 const signature=JSON.stringify(data);
 if(signature===calendarSignature&&calendarData)return;
 calendarData=data;calendarSignature=signature;
 renderCalendar();
}
$('calPrev').onclick=()=>{if(!calendarData)return;const [year,month]=calendarMonth.split('-').map(Number),prev=month===1?[year-1,12]:[year,month-1];calendarMonth=prev[0]+'-'+String(prev[1]).padStart(2,'0');calendarSelected='';renderCalendar();};
$('calNext').onclick=()=>{if(!calendarData)return;const [year,month]=calendarMonth.split('-').map(Number),next=month===12?[year+1,1]:[year,month+1];calendarMonth=next[0]+'-'+String(next[1]).padStart(2,'0');calendarSelected='';renderCalendar();};
$('calToday').onclick=()=>{if(!calendarData)return;calendarMonth=(calendarData.today||localDateKey()).slice(0,7);calendarSelected='';renderCalendar();};
function protocolBusyForUi(){return protocolActionBusy||!!(protocolState&&((protocolState.job||{}).status==='running'||(protocolState.batch||{}).running||(protocolState.login||{}).status==='running'));}
function updateProtocolBatchControls(){
 const btn=$('protocolBatchStart');if(!btn)return;
 const allEligible=protocolBatchSelected.size>0&&[...protocolBatchSelected].every(name=>protocolBatchEligibility.get(name)===true);
 btn.disabled=protocolActionBusy||protocolLoginModalOpen||!allEligible||!!(protocolState?.batch?.running);
 let anyEligible=false;for(const eligible of protocolBatchEligibility.values())if(eligible){anyEligible=true;break;}
 for(const id of ['protocolBatchSelectAll','protocolBatchClear']){const el=$(id);if(el)el.disabled=protocolActionBusy||protocolLoginModalOpen||(id==='protocolBatchSelectAll'?!anyEligible:!protocolBatchSelected.size);}
 for(const [name,input] of protocolBatchInputs)input.disabled=protocolActionBusy||protocolLoginModalOpen||protocolBatchEligibility.get(name)!==true;
}
function renderProtocolBatchChoices(names,entries){
 const box=$('protocolBatchChoices');if(!box)return;
 box.replaceChildren();protocolBatchInputs.clear();protocolBatchEligibility.clear();
 for(const name of [...protocolBatchSelected])if(!names.includes(name))protocolBatchSelected.delete(name);
 const candidates=new Map((protocolState?.batch_candidates||[]).map(row=>[row.name,row]));
 for(const name of names){
  const entry=(entries||[]).find(e=>e.name===name),candidate=candidates.get(name),eligible=!!(candidate&&candidate.eligible);
  protocolBatchEligibility.set(name,eligible);if(!eligible)protocolBatchSelected.delete(name);
  const row=document.createElement('label'),input=document.createElement('input');
  const stateText=!candidate?'正在读取登录状态':eligible?('已登录且有效'+(candidate.username?' · '+candidate.username:'')):('不可用：'+(candidate.reason||'未登录或登录已过期'));
  input.type='checkbox';input.checked=protocolBatchSelected.has(name);input.setAttribute?.('aria-label','协议批量 '+name);
  input.onchange=()=>{if(input.checked&&protocolBatchEligibility.get(name)===true)protocolBatchSelected.add(name);else protocolBatchSelected.delete(name);updateProtocolBatchControls();};
  row.title=stateText;row.append(input,document.createTextNode(name+(entry?.instance?' · 实例 '+entry.instance:'')+' · '+stateText));
  box.append(row);protocolBatchInputs.set(name,input);
 }
 updateProtocolBatchControls();
}
function renderProtocolSummary(){
 const el=$('protocolSummary');if(!el)return;
 const s=protocolState?.summary,parts=[];
 if(s){parts.push(['当前配置',profile],['目标公里数',(s.km??'-')+' km'],['配速',(s.pace||'-')+' / km'],['路线',s.points+' 个点 · '+s.loop],['方向',s.direction],['体育应用',s.sports_version||'-'],['随机起点',s.random_start?'是':'否']);}
 else parts.push(['当前配置',profile],['参数','尚未保存或无法读取']);
 el.replaceChildren(...parts.map(([k,v])=>{const d=document.createElement('div');d.className='summary-item';const label=document.createElement('span');label.textContent=k;const strong=document.createElement('strong');strong.textContent=v;d.append(label,strong);return d;}));
}
function renderLoginModal(){
 const modal=$('loginModal');if(!modal||modal.hidden)return;
 const login=protocolState?.login||{},challenge=login.challenge;
 if(challenge)loginModalMode='password';
 const qrMode=loginModalMode==='qr'&&!challenge,running=login.status==='running';
 $('loginTabs').hidden=!!challenge;
 $('loginTabQr').className='login-tab'+(qrMode?' active':'');$('loginTabPassword').className='login-tab'+(!qrMode?' active':'');
 $('loginTabQr').disabled=protocolActionBusy||(running&&login.method!=='qr')||!!challenge;
 $('loginTabPassword').disabled=protocolActionBusy||(running&&login.method==='qr')||!!challenge;
 const cred=$('loginCredentials'),chal=$('loginChallenge');
 if(challenge){
  cred.hidden=true;chal.hidden=false;$('loginQrBox').hidden=true;$('loginQrRefresh').hidden=true;$('loginModalSubmit').hidden=false;
  $('loginChallengeMessage').textContent=challenge.message||(challenge.kind==='captcha'?'请输入图形验证码':'请输入动态验证码');
  if(challenge.kind==='captcha'){$('loginCaptcha').src=challenge.image||'';$('loginCaptcha').hidden=false;}else $('loginCaptcha').hidden=true;
  $('loginModalSubmit').textContent='提交验证码';$('loginModalSubmit').disabled=protocolActionBusy;$('loginModalMessage').textContent='';
  return;
 }
 chal.hidden=true;$('loginCaptcha').hidden=true;
 if(qrMode){
  const qrRunning=running&&login.method==='qr',payload=qrRunning?(login.qr||''):'';
  cred.hidden=true;$('loginQrBox').hidden=false;$('loginModalSubmit').hidden=true;$('loginQrRefresh').hidden=false;
  $('loginQrRefresh').disabled=protocolActionBusy||qrRunning;$('loginQrRefresh').textContent=qrRunning?'二维码已生成':(login.status==='failed'?'重新获取二维码':'获取二维码');
  if(payload&&payload!==loginQrPayload){
   loginQrPayload=payload;const holder=$('loginQr');holder.replaceChildren();
   if(typeof QRCode==='function')new QRCode(holder,{text:payload,width:194,height:194,correctLevel:QRCode.CorrectLevel.L});
   else holder.textContent='二维码组件未加载，请刷新页面后重试';
  }else if(!payload){
   if(loginQrPayload!==''){loginQrPayload='';$('loginQr').replaceChildren();}
   $('loginQr').textContent=qrRunning?'正在生成二维码…':'点击“获取二维码”后使用企业微信扫描登录';
  }
  $('loginQrTip').textContent=qrRunning?'请使用企业微信扫描二维码登录':'企业微信扫码登录（学校统一身份认证）';
  $('loginModalMessage').textContent=login.status==='failed'?('登录失败：'+(login.message||'')):qrRunning?(payload?'二维码有效，请用企业微信扫描并确认登录':'正在生成二维码…'):'';
  return;
 }
 cred.hidden=false;$('loginQrBox').hidden=true;$('loginQrRefresh').hidden=true;$('loginModalSubmit').hidden=false;
 $('loginModalSubmit').textContent='开始登录';$('loginModalSubmit').disabled=protocolActionBusy||running;
 $('loginModalMessage').textContent=login.status==='failed'?('登录失败：'+(login.message||'')):running?(login.message||'正在登录…'):'';
}
function openLoginModal(){
 const modal=$('loginModal');if(!modal)return;
 protocolLoginModalOpen=true;modal.hidden=false;
 loginModalMode=protocolState?.login?.challenge?'password':'qr';loginQrPayload='';$('loginQr').replaceChildren();
 $('loginUsername').value=protocolState?.username||$('loginUsername').value||'';$('loginPassword').value='';$('loginChallengeInput').value='';$('loginModalMessage').textContent='';
 renderLoginModal();updateProtocolBatchControls();
}
function closeLoginModal(){
 const modal=$('loginModal');if(!modal)return;
 protocolLoginModalOpen=false;modal.hidden=true;$('loginPassword').value='';$('loginChallengeInput').value='';$('loginModalMessage').textContent='';
 loginModalMode='qr';loginQrPayload='';$('loginQr').replaceChildren();$('loginQr').textContent='';
 updateProtocolBatchControls();
}
function renderProtocol(){
 const data=protocolState;if(!data||mode!=='protocol')return;
 const login=data.login||{},job=data.job||{},batch=data.batch||null;
 let loginText='尚未登录';
 if(data.logged_in)loginText='已登录：'+(data.username||'')+(data.display_name?'（'+data.display_name+'）':'');
 else if(data.expired)loginText='登录已过期，请重新登录';
 if(login.status==='running')loginText=login.challenge?('等待输入'+(login.challenge.kind==='captcha'?'图形验证码':'动态验证码')):(login.message||'正在登录…');
 else if(!data.logged_in&&login.status==='failed')loginText='登录失败：'+(login.message||'');
 else if(!data.logged_in&&login.status==='cancelled')loginText='登录已取消';
 $('protocolLoginStatus').textContent=loginText;
 const vp=data.version_profile;$('protocolVersionBadge').textContent=vp?('体育应用 '+vp.label+' · '+vp.sensor_hz+' Hz'):'体育应用版本未配置';
 renderProtocolSummary();
 $('protocolConfigWarning').textContent=data.config_error||'';
 const jobRunning=job.status==='running',loginRunning=login.status==='running',batchRunning=!!(batch&&batch.running);
 const versionSelect=$('protocolVersion');
 if(versionSelect){versionSelect.value=data.version||$('sports_version').value||'1.2.1';versionSelect.disabled=protocolActionBusy||jobRunning||loginRunning||batchRunning||!!data.emulator_busy||!data.version;}
 $('protocolLogin').disabled=jobRunning||protocolActionBusy||loginRunning;
 $('protocolLogout').disabled=!data.logged_in||jobRunning||protocolActionBusy||loginRunning;
 $('protocolCheck').disabled=jobRunning||protocolActionBusy||!data.logged_in||!!data.config_error;
 $('protocolPreview').disabled=jobRunning||protocolActionBusy||!!data.config_error;
 $('protocolStart').disabled=jobRunning||protocolActionBusy||loginRunning||!!data.config_error||!data.logged_in||!!data.emulator_busy||batchRunning;
 $('protocolStop').disabled=!jobRunning||protocolActionBusy;
 $('protocolSensorRetry').disabled=protocolActionBusy||!(job.status==='complete'&&job.sensor_ok===false);
 $('protocolQuit').disabled=protocolActionBusy||jobRunning||loginRunning||batchRunning;
 $('protocolResult').textContent=protocolFeedback||job.message||'';
 $('protocolJobLogs').textContent=(job.logs&&job.logs.length?job.logs.join('\n'):(job.message||'尚未开始协议任务'));
 if(batch){
  $('protocolBatchStatus').textContent=(batch.message||'')+(batch.names?' · 配置：'+batch.names.join('、'):'');
  const list=$('protocolBatchResults');list.replaceChildren();
  for(const row of (batch.results||[])){const li=document.createElement('li');li.textContent=row.name+'：'+(row.status||'')+' · '+(row.message||'');list.append(li);}
 }else{$('protocolBatchStatus').textContent='';$('protocolBatchResults').replaceChildren();}
 const signature=JSON.stringify(data.batch_candidates||[]);
 if(signature!==protocolBatchCandidateSignature){protocolBatchCandidateSignature=signature;renderProtocolBatchChoices(listedProfileNames,profileEntries);}
 updateProtocolBatchControls();
 if(login.challenge){if($('loginModal').hidden)openLoginModal();renderLoginModal();}
 else if(protocolLoginModalOpen){if(login.status==='success'){closeLoginModal();}else renderLoginModal();}
}
async function refreshProtocol(){
 if(mode!=='protocol')return;
 const data=await api('protocol/status');protocolState=data;renderProtocol();updateModeSwitch();
}
async function protocolAction(path,payload,confirmText){
 if(protocolActionBusy)return false;
 if(confirmText&&!window.confirm(confirmText))return false;
 protocolActionBusy=true;if(protocolState)renderProtocol();
 try{
  const result=await api(path,payload||{});
  if(['protocol/start','protocol/stop','protocol/sensor-retry','protocol/logout','protocol/login/cancel','protocol/login/start','protocol/login/answer','protocol/login/qr-start','protocol/version'].includes(path)){protocolState=result;if(path==='protocol/start')protocolFeedback='';if(path==='protocol/logout')closeLoginModal();if(path==='protocol/version'&&protocolState.version)$('sports_version').value=protocolState.version;}
  else if(path==='protocol/batch-start'){if(protocolState)protocolState.batch=result.batch;else protocolState=result;}
  else if(path==='protocol/check'){protocolFeedback='自检：'+(result.ok?'通过':'未通过')+' · '+(result.message||'')+(result.logs&&result.logs.length?'\n'+result.logs.join('\n'):'');}
  else if(path==='protocol/preview'){protocolFeedback='预览生成成功（未上传）：'+result.distance_km+' km · '+result.duration+' · '+result.avg_pace+' /km · '+result.points+' 个点';}
  $('error').textContent='';
 }catch(e){error(e);protocolFeedback='操作失败：'+e.message;}
 finally{protocolActionBusy=false;await refreshProtocol().catch(()=>{});if(protocolState)renderProtocol();}
 return true;
}
function protocolConfirmText(){
 const s=protocolState?.summary||{},who=protocolState?.username||'';
 return '确认使用账号 '+(who||'')+' 向学校体育系统提交 1 次记录？\n目标 '+((s.km??'-'))+' km，配速 '+(s.pace||'-')+' /km，体育应用 '+(s.sports_version||'-')+'。\n提交成功会计入完成日历（待审）1 次，提交请求不会自动重试。';
}
$('protocolLogin').onclick=openLoginModal;
$('protocolLogout').onclick=()=>protocolAction('protocol/logout',{},'退出后将清除本机加密保存的协议会话，确定继续？');
$('protocolCheck').onclick=()=>protocolAction('protocol/check',{});
$('protocolPreview').onclick=()=>protocolAction('protocol/preview',{});
$('protocolStart').onclick=()=>protocolAction('protocol/start',{},protocolConfirmText());
$('protocolStop').onclick=()=>protocolAction('protocol/stop',{});
$('protocolSensorRetry').onclick=()=>protocolAction('protocol/sensor-retry',{});
$('protocolQuit').onclick=async()=>{if(protocolBusyForUi())return;try{await api('quit',{});$('protocolResult').textContent='电脑控制程序已退出，可以关闭页面';clearInterval(poll);}catch(e){error(e);}};
$('protocolBatchSelectAll').onclick=()=>{for(const [name,input] of protocolBatchInputs){if(protocolBatchEligibility.get(name)===true){protocolBatchSelected.add(name);input.checked=true;}}updateProtocolBatchControls();};
$('protocolBatchClear').onclick=()=>{protocolBatchSelected.clear();for(const input of protocolBatchInputs.values())input.checked=false;updateProtocolBatchControls();};
$('protocolBatchStart').onclick=async()=>{
 if(protocolActionBusy)return;
 const names=[...protocolBatchInputs.keys()].filter(name=>protocolBatchSelected.has(name));
 if(!names.length){error(new Error('请先勾选要批量协议提交的配置'));return;}
 const invalid=names.filter(name=>protocolBatchEligibility.get(name)!==true);
 if(invalid.length){error(new Error('以下配置未登录或登录态无效，未提交任何任务：'+invalid.join('、')));return;}
 if(!window.confirm('确认按顺序向学校体育系统提交这些配置？\n'+names.join('、')+'\n每个配置成功会各自计入完成日历（待审）1 次，不会自动重试。'))return;
 protocolActionBusy=true;renderProtocol();
 try{const result=await api('protocol/batch-start',{profiles:names});if(protocolState)protocolState.batch=result.batch;else protocolState=result;$('error').textContent='';}
 catch(e){error(e);}finally{protocolActionBusy=false;await refreshProtocol().catch(()=>{});}
};
$('loginModalSubmit').onclick=async()=>{
 if(protocolActionBusy)return;
 const challenge=protocolState?.login?.challenge;
 if(!challenge&&loginModalMode==='qr')return;
 if(challenge){
  const value=$('loginChallengeInput').value.trim();if(!value){$('loginModalMessage').textContent='请输入验证码';return;}
  await protocolAction('protocol/login/answer',{id:challenge.id,value});
 }else{
  const username=$('loginUsername').value.trim(),password=$('loginPassword').value;
  if(!username||!password){$('loginModalMessage').textContent='请输入学号和密码';return;}
  const ok=await protocolAction('protocol/login/start',{username,password});
  if(ok)$('loginPassword').value='';
 }
};
$('loginModalCancel').onclick=async()=>{
 const running=protocolState?.login?.status==='running';
 closeLoginModal();
 if(running)await protocolAction('protocol/login/cancel',{}).catch(()=>{});
};
$('loginTabQr').onclick=()=>{if($('loginTabQr').disabled)return;loginModalMode='qr';renderLoginModal();};
$('loginTabPassword').onclick=()=>{if($('loginTabPassword').disabled)return;loginModalMode='password';renderLoginModal();};
$('loginQrRefresh').onclick=async()=>{if(protocolActionBusy||protocolState?.login?.status==='running')return;await protocolAction('protocol/login/qr-start',{});};
$('protocolVersion').onchange=async()=>{const select=$('protocolVersion'),version=select.value,previous=protocolState?.version||$('sports_version').value||'1.2.1';if(protocolActionBusy||!protocolState){select.value=previous;renderProtocol();return;}if(!window.confirm('切换体育应用版本为 '+version+'？\n当前登录凭证保留，之后的上传将按所选版本执行。')){select.value=previous;renderProtocol();return;}await protocolAction('protocol/version',{version});};

const scoresStepTitles={view_instance:'Android实例',view_compat:'兼容性补丁',view_app:'打开体育应用',view_records:'进入锻炼记录'};
function renderScores(){
 const state=scoresState||{};
 $('scoresStatus').textContent=state.message||'尚未开始看成绩流程';
 $('scoresSteps').replaceChildren();
 for(const [key,title] of Object.entries(scoresStepTitles)){
  const step=(state.steps||{})[key]||{status:'pending',message:'尚未执行'};
  const li=document.createElement('li'),tag=document.createElement('span');
  tag.className=step.status;tag.textContent=({pending:'待执行',running:'进行中',waiting:'等待处理',done:'已确认',skipped:'已跳过',failed:'失败'})[step.status]||step.status;
  li.append(tag,document.createTextNode(title+' · '+step.message));$('scoresSteps').append(li);
 }
 const busy=!!state.busy;
 $('scoresStart').disabled=busy||scoreActionBusy||protocolBusy()||!!lastState?.busy||!$('scoresInstance').value;
 $('scoresStop').disabled=!busy||scoreActionBusy;
 $('scoresRefresh').disabled=busy||scoreActionBusy;
 $('scoresInstance').disabled=busy||scoreActionBusy;$('scoresVersion').disabled=busy||scoreActionBusy;
}
async function refreshScores(){
 if(mode!=='scores')return;
 const data=await api('scores/status');scoresState=data;renderScores();updateModeSwitch();
}
async function loadGate(){
 try{
  const data=await api('gate'),names=data.profiles||[],select=$('gateProfile');
  select.replaceChildren(new Option('请选择已有实例',''));for(const name of names)select.add(new Option(name,name));
  if(profile&&names.includes(profile))select.value=profile;else if(names.length)select.value=names[0];
  $('gateProfileHint').textContent=names.length?'default 已移除；请选择已有实例，或先新建自己的独立实例。':'暂无实例。请先新建自己的独立实例并保存配置后再选择模式。';
 }catch(e){$('gateError').textContent=e.message||String(e);}
}
$('scoresInstance').onchange=renderScores;$('scoresVersion').onchange=renderScores;
$('scoresStart').onclick=async()=>{
 if(scoresBusy()||protocolBusy()||lastState?.busy)return;
 const instance=$('scoresInstance').value,sports_version=$('scoresVersion').value;
 if(!instance){error(new Error('请先选择要查看的 Android 实例'));return;}
 if(!window.confirm('确认在实例 '+instance+' 只加载兼容性补丁并进入体育应用“锻炼记录”？\n不会开始运动、不会加载定位中继或路线回放。'))return;
 scoreActionBusy=true;renderScores();updateModeSwitch();
 try{$('error').textContent='';scoresState=await api('scores/start',{instance,sports_version});}
 catch(e){error(e);}
 finally{scoreActionBusy=false;await refreshScores().catch(()=>{});renderScores();updateModeSwitch();}
};
$('scoresStop').onclick=async()=>{
 if(!scoresBusy())return;scoreActionBusy=true;renderScores();updateModeSwitch();
 try{scoresState=await api('scores/stop',{});}catch(e){error(e);}
 finally{scoreActionBusy=false;await refreshScores().catch(()=>{});renderScores();updateModeSwitch();}
};
$('scoresRefresh').onclick=async()=>{if(scoresBusy())return;try{await bootstrap(false);await refreshScores();}catch(e){error(e);}};

async function bootstrap(first=false){
 try{
  const data=await api('bootstrap');presets=data.presets;
  const previousInstance=$('instance').value,previousPreset=$('preset').value,previousScoreInstance=$('scoresInstance').value;
  $('preset').replaceChildren(new Option('自定义路线',''));presets.forEach((p,i)=>$('preset').add(new Option(p.name,String(i))));
  $('instance').replaceChildren(new Option('自动选择实例',''));
  if(data.devices&&data.devices.length){for(const d of data.devices)$('instance').add(new Option(d.index+' · '+d.name,String(d.index)));}
  $('scoresInstance').replaceChildren(new Option('请选择实例',''));
  if(data.devices&&data.devices.length){for(const d of data.devices)$('scoresInstance').add(new Option(d.index+' · '+d.name,String(d.index)));}
  const scorePreferred=data.settings?.draft?.values?.instance||data.state?.resolved_instance||data.state?.config?.instance||'';
  const scoreValues=[...$('scoresInstance').options].map(o=>o.value).filter(Boolean);
  if(previousScoreInstance&&scoreValues.includes(previousScoreInstance))$('scoresInstance').value=previousScoreInstance;
  else if(scorePreferred&&scoreValues.includes(scorePreferred))$('scoresInstance').value=scorePreferred;
  else if(scoreValues.length)$('scoresInstance').value=scoreValues[0];
  if(first)$('scoresVersion').value=data.settings?.draft?.values?.sports_version||'1.2.1';
  updateProfiles(data.profiles,data.entries);
  if(first){
   settingsRevision=data.settings?.revision||0;$('mumu_home').value=data.home||'';
   if(data.settings?.draft)restoreDraft(data.settings.draft);
   else if(data.state.config)restore(data.state.config);
   else if(presets.length){$('preset').value='0';route=presets[0].points.map(p=>p.slice());center=route[0].slice();changed();}
   const draftInstance=data.settings?.draft?.values?.instance||'';
   const preferred=draftInstance||data.state.resolved_instance||data.state.config?.instance||'';
   savedInstance(preferred);lastBound=preferred;
   initialized=true;
   if(data.settings?.draft)$('saveStatus').textContent=data.settings.updated?'已恢复保存的配置':'配置已恢复';
   else if(!data.settings?.error)markDirty();
   if(data.settings?.error)$('saveStatus').textContent=data.settings.error;
  }else{
   savedInstance(previousInstance||lastBound);$('preset').value=previousPreset;
  }
  state(data.state);
  renderSimSummary();
  if(data.environment_error)error(new Error('模拟器检测失败：'+data.environment_error));
  if(mode==='protocol')refreshProtocol().catch(()=>{});
  else if(mode==='scores')refreshScores().catch(()=>{});
  else refreshLive().catch(()=>{});
 if(mode!=='protocol'&&mode!=='scores')refreshProcesses().catch(()=>{});
 if(mode!=='scores')refreshCalendar().catch(()=>{});
 }catch(e){error(e);}
}

async function command(path,payload){
 if(actionBusy||latestBusy||(batchBusy&&path!=='stop'))return;actionBusy=true;if(lastState)state(lastState);
 try{$('error').textContent='';if(path!=='stop')await saveSettingsNow();state(await api(path,typeof payload==='function'?payload():payload));}
 catch(e){error(e);}finally{actionBusy=false;if(lastState)state(lastState);}
}
$('start').onclick=()=>command(lastState?.config?'resume':'start',lastState?.config?{}:config);
$('new').onclick=()=>command('new',config);
$('stop').onclick=()=>command('stop',{});
$('quit').onclick=async()=>{if(actionBusy||latestBusy||batchBusy)return;try{await saveSettingsNow();await api('quit',{});$('status').textContent='电脑控制程序已退出，可以关闭页面';clearInterval(poll);}catch(e){error(e);}};
$('refresh').onclick=()=>bootstrap(false);$('pace').oninput=()=>recommendation();
$('usePreset').onclick=()=>{const p=presets[Number($('preset').value)];if(!p||$('preset').value==='')return;route=p.points.map(p=>p.slice());center=route[0].slice();$('loop').value='true';changed();};
$('undo').onclick=()=>{route.pop();changed();};$('clear').onclick=()=>{route=[];changed();};
$('applyPoints').onclick=()=>{try{const value=JSON.parse($('points').value);if(!validPoints(value))throw new Error('点位格式为 [[纬度,经度],…]');route=value;if(route.length)center=route[0].slice();changed();}catch(e){error(e);}};
$('gpx').onchange=async()=>{try{const file=$('gpx').files[0];if(!file)return;const doc=new DOMParser().parseFromString(await file.text(),'application/xml');if(doc.querySelector('parsererror'))throw new Error('GPX 格式无效');let nodes=[...doc.querySelectorAll('trkpt')];if(!nodes.length)nodes=[...doc.querySelectorAll('rtept')];const p=nodes.map(n=>[n.getAttribute('lat'),n.getAttribute('lon')].map(v=>v===null||v.trim()===''?NaN:Number(v)));if(!validPoints(p)||p.length<2)throw new Error('GPX 需要 2–2000 个点');route=p;center=p[0].slice();changed();}catch(e){error(e);}};
function validPoints(value){return Array.isArray(value)&&value.length<=2000&&value.every(p=>Array.isArray(p)&&p.length===2&&p.every(Number.isFinite)&&Math.abs(p[0])<=85.05112878&&Math.abs(p[1])<=180);}
function project(p){const n=256*2**zoom,lat=Math.max(-85.0511,Math.min(85.0511,p[0]))*Math.PI/180;return[(p[1]+180)/360*n,(1-Math.asinh(Math.tan(lat))/Math.PI)/2*n];}
function unproject(p){const n=256*2**zoom;return[Math.atan(Math.sinh(Math.PI*(1-2*p[1]/n)))*180/Math.PI,p[0]/n*360-180];}
function dimensions(){const r=canvas.getBoundingClientRect();return[r.width,r.height];}
function draw(){const [w,h]=dimensions(),dpr=devicePixelRatio||1;if(canvas.width!==Math.round(w*dpr)||canvas.height!==Math.round(h*dpr)){canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr);}ctx.setTransform(dpr,0,0,dpr,0,0);ctx.fillStyle='#e9eef2';ctx.fillRect(0,0,w,h);const c=project(center),left=c[0]-w/2,top=c[1]-h/2,n=2**zoom;for(let tx=Math.floor(left/256);tx<=Math.floor((left+w)/256);tx++)for(let ty=Math.floor(top/256);ty<=Math.floor((top+h)/256);ty++){if(ty<0||ty>=n)continue;const x=((tx%n)+n)%n,key=`${zoom}/${x}/${ty}`;let img=tiles.get(key);if(!img){img=new Image();img.referrerPolicy='strict-origin-when-cross-origin';img.onload=draw;img.src='https://tile.openstreetmap.org/'+key+'.png';tiles.set(key,img);if(tiles.size>160)tiles.delete(tiles.keys().next().value);}if(img.complete&&img.naturalWidth)ctx.drawImage(img,tx*256-left,ty*256-top,256,256);}ctx.strokeStyle='#175eb6';ctx.lineWidth=3;ctx.beginPath();route.forEach((p,i)=>{const xy=project(p),x=xy[0]-left,y=xy[1]-top;i?ctx.lineTo(x,y):ctx.moveTo(x,y);});if($('loop').value==='true'&&route.length>2)ctx.closePath();ctx.stroke();route.forEach((p,i)=>{const xy=project(p);ctx.fillStyle=i?'#175eb6':'#d94a43';ctx.beginPath();ctx.arc(xy[0]-left,xy[1]-top,i?3:6,0,Math.PI*2);ctx.fill();});}
function changed(){$('pointCount').textContent=route.length+' 个点 · 地图 WGS84';$('points').value=JSON.stringify(route);draw();markDirty();}
let drag=null;canvas.onpointerdown=e=>{canvas.setPointerCapture(e.pointerId);drag={x:e.clientX,y:e.clientY,c:project(center),moved:false};};canvas.onpointermove=e=>{if(!drag)return;const dx=e.clientX-drag.x,dy=e.clientY-drag.y;if(Math.hypot(dx,dy)>5)drag.moved=true;if(drag.moved){center=unproject([drag.c[0]-dx,drag.c[1]-dy]);draw();}};canvas.onpointerup=e=>{if(!drag)return;if(!drag.moved){const rect=canvas.getBoundingClientRect(),[w,h]=dimensions(),c=project(center);route.push(unproject([c[0]+e.clientX-rect.left-w/2,c[1]+e.clientY-rect.top-h/2]));changed();}drag=null;};canvas.onpointercancel=()=>{drag=null;};canvas.onwheel=e=>{e.preventDefault();zoom=Math.max(2,Math.min(20,zoom+(e.deltaY<0?1:-1)));draw();};$('zoomIn').onclick=()=>{zoom=Math.min(20,zoom+1);draw();};$('zoomOut').onclick=()=>{zoom=Math.max(2,zoom-1);draw();};$('loop').onchange=draw;
$('locate').onclick=()=>navigator.geolocation.getCurrentPosition(p=>{center=[p.coords.latitude,p.coords.longitude];zoom=17;draw();},()=>error(new Error('未取得电脑位置，可手动拖动地图或载入默认跑道')),{enableHighAccuracy:true,timeout:12000});
window.addEventListener('resize',draw);recommendation();setBodyMode();
if(mode){
 updateModeSwitch();bootstrap(true);let pollTicks=0;
 poll=setInterval(async()=>{try{if(mode==='protocol'){await refreshProtocol();if(++pollTicks%5===0)await refreshProfiles();}else if(mode==='scores'){await refreshScores();if(++pollTicks%5===0)await refreshProfiles();}else{const fresh=await api('state');if(!actionBusy)state(fresh);if(++pollTicks%5===0)await refreshProfiles();await refreshLive().catch(()=>{});await refreshProcesses().catch(()=>{});}if(mode!=='scores')await refreshCalendar().catch(()=>{});updateModeSwitch();}catch(e){error(e);}},2000);
}else{loadGate();refreshCalendar().catch(()=>{});}
