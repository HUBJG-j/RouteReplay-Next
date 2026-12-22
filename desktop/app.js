'use strict';
const $=id=>document.getElementById(id);
let token=location.hash.slice(1)||sessionStorage.getItem('routeToken')||'';sessionStorage.setItem('routeToken',token);
const params=new URLSearchParams(location.search);
const profile=params.get('profile')||'default';
const requestedMode=params.get('mode');
const mode=(requestedMode==='sim'||requestedMode==='debug')?requestedMode:null;
history.replaceState(null,'',location.pathname+location.search);
$('profileName').textContent=profile;
function urlForProfile(name,modeName){return '/?profile='+encodeURIComponent(name)+'&mode='+modeName;}
$('enterSim').onclick=()=>{location.href=urlForProfile(profile,'sim');};
$('enterDebug').onclick=()=>{location.href=urlForProfile(profile,'debug');};
$('openProfile').onclick=()=>{const name=$('profile').value.trim();if(!/^[A-Za-z0-9_-]{1,32}$/.test(name)){error(new Error('配置编号仅允许 1–32 位字母、数字、_ 或 -'));return;}location.href=urlForProfile(name,mode||'debug');};
let route=[],presets=[],center=[30.5122,114.4138],zoom=17,lastState=null;
let latestBusy=false,actionBusy=false,settingsRevision=0,settingsConflict=false;
let initialized=false,dirtyVersion=0,savedVersion=0,saveTimer=null,saveQueue=Promise.resolve(),listedProfiles='';
let batchBusy=false,batchPending=null,batchLiveId=null;
let profileEntries=[],anyProfileBusy=false,lastBound='',debugLocked=false,poll=null;
let calendarData=null,calendarMonth='',calendarSignature='',calendarSelected='';
const batchSelected=new Set(),batchInputs=new Map();
const valueFields=['km','pace','deviation','ramp','loop','direction','instance','mumu_home','sports_version','preset'];
const flagFields=['random_start','orientation','automatic','fast'];
const phaseNames={idle:'未开始',paused:'待继续',checking:'检测中',mumu:'检查安装',instance:'检查实例',apk:'检查应用',login:'等待登录',bridges:'连接中',simulation:'回放中',end:'结束确认',complete:'已完成',failed:'失败',cancelled:'已停止'};
function updateProfiles(names,entries=[]){
 names=names||[profile];const signature=JSON.stringify([names,entries]);if(signature===listedProfiles)return;listedProfiles=signature;
 const selected=$('savedProfiles').value;$('savedProfiles').replaceChildren();$('profileStates').replaceChildren();
 for(const name of names){
  const entry=entries.find(e=>e.name===name),label=name==='default'?'默认配置（default）':name;
  $('savedProfiles').add(new Option(label+(entry?' · '+(phaseNames[entry.phase]||entry.phase):''),name));
  if(entry){const row=document.createElement('li');row.textContent=label+' · '+(entry.instance?'实例 '+entry.instance:'尚未绑定实例')+' · '+(phaseNames[entry.phase]||entry.phase)+(entry.busy?'（运行中）':'');$('profileStates').append(row);}
 }
 $('savedProfiles').value=names.includes(selected)?selected:(names.includes(profile)?profile:names[0]);
 renderBatchChoices(names,entries);
 profileEntries=entries;anyProfileBusy=entries.some(e=>e.busy);updateModeSwitch();applyDebugLock();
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
function isAnyBusy(){return anyProfileBusy||!!lastState?.busy||actionBusy||latestBusy||batchBusy;}
function updateModeSwitch(){
 const btn=$('modeSwitch');if(!btn||!mode)return;
 if(mode==='sim'){
  const busy=isAnyBusy();
  btn.disabled=busy;
  btn.textContent=busy?'模拟运行中，禁止切换调试配置':'切换到调试配置模式';
  btn.title=busy?'请先停止模拟任务':'进入调试配置模式';
 }else{
  btn.disabled=false;
  btn.textContent='切换到启动模拟模式';
  btn.title='进入启动模拟模式';
 }
}
function applyDebugLock(){
 const locked=mode==='debug'&&isAnyBusy();
 if(locked===debugLocked)return;
 debugLocked=locked;
 const root=$('appShell');
 if(root&&root.querySelectorAll){
  root.querySelectorAll('[data-mode="debug"] input,[data-mode="debug"] select,[data-mode="debug"] textarea,[data-mode="debug"] button').forEach(el=>{el.disabled=locked;});
 }
 if(locked)$('saveStatus').textContent='模拟运行中，禁止调试配置';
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
 if(!mode){document.body.classList.add('gate');document.body.classList.remove('mode-sim','mode-debug');return;}
 document.body.classList.remove('gate');document.body.classList.toggle('mode-sim',mode==='sim');document.body.classList.toggle('mode-debug',mode==='debug');
 $('modeBadge').textContent=mode==='sim'?'启动模拟模式 · 参数只读':'调试配置模式 · 仅编辑参数';
}
$('modeSwitch').onclick=async()=>{
 if(!mode)return;
 if(mode==='sim'){
  if(isAnyBusy())return;
  location.href=urlForProfile(profile,'debug');
 }else{
  await saveSettingsNow().catch(()=>{});
  location.href=urlForProfile(profile,'sim');
 }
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
  const text=document.createElement('span');text.textContent='完整完成 1 次（结束确认成功）';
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
 if(mode!=='sim')return;
 const data=await api('calendar');
 const signature=JSON.stringify(data);
 if(signature===calendarSignature&&calendarData)return;
 calendarData=data;calendarSignature=signature;
 renderCalendar();
}
$('calPrev').onclick=()=>{if(!calendarData)return;const [year,month]=calendarMonth.split('-').map(Number),prev=month===1?[year-1,12]:[year,month-1];calendarMonth=prev[0]+'-'+String(prev[1]).padStart(2,'0');calendarSelected='';renderCalendar();};
$('calNext').onclick=()=>{if(!calendarData)return;const [year,month]=calendarMonth.split('-').map(Number),next=month===12?[year+1,1]:[year,month+1];calendarMonth=next[0]+'-'+String(next[1]).padStart(2,'0');calendarSelected='';renderCalendar();};
$('calToday').onclick=()=>{if(!calendarData)return;calendarMonth=(calendarData.today||localDateKey()).slice(0,7);calendarSelected='';renderCalendar();};
async function bootstrap(first=false){
 try{
  const data=await api('bootstrap');presets=data.presets;
  const previousInstance=$('instance').value,previousPreset=$('preset').value;
  $('preset').replaceChildren(new Option('自定义路线',''));presets.forEach((p,i)=>$('preset').add(new Option(p.name,String(i))));
  $('instance').replaceChildren(new Option('自动选择实例',''));
  if(data.devices&&data.devices.length){for(const d of data.devices)$('instance').add(new Option(d.index+' · '+d.name,String(d.index)));}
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
  refreshLive().catch(()=>{});refreshProcesses().catch(()=>{});refreshCalendar().catch(()=>{});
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
 poll=setInterval(async()=>{try{const fresh=await api('state');if(!actionBusy)state(fresh);if(++pollTicks%5===0)await refreshProfiles();await refreshLive().catch(()=>{});await refreshProcesses().catch(()=>{});await refreshCalendar().catch(()=>{});updateModeSwitch();}catch(e){error(e);}},2000);
}
