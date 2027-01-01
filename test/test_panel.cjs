// Regression test for the mode-gated RouteReplay UI (strict DOM fixture).
const fs=require('fs'),vm=require('vm'),assert=require('assert'),path=require('path');
const root=path.resolve(__dirname,'..'),html=fs.readFileSync(path.join(root,'desktop/index.html'),'utf8');
const ids=[...html.matchAll(/id="([^"]+)"/g)].map(m=>m[1]),noop=()=>{},drawing=new Proxy({},{get:(o,k)=>o[k]||noop});
const names=['one','two'];
const liveProcess={id:1,kind:'command',label:'mumu-cli.exe main launch',pid:4321,stage:'checking',started_at:'2026-12-15T16:21:14+08:00',duration:30,status:'running',error:''};
const liveBatch={available:true,request_id:'e'.repeat(32),profiles:['one','two'],accepted:true,created:1000,rows:[
 {name:'one',dispatch_status:'started',phase:'failed',busy:false,message:'Command timed out',error:'mumu-cli timed out after 30 seconds',instance:'15',job:'a'.repeat(32),steps:{mumu:{status:'running',message:'等待 MuMu 主程序'}},processes:[liveProcess]},
 {name:'two',dispatch_status:'started',phase:'complete',busy:false,message:'已完成',error:'',instance:'16',job:'b'.repeat(32),steps:{},processes:[]}]};
const liveDiagnostics={profile:'one',phase:'failed',busy:false,message:'Command timed out',error:'mumu-cli timed out after 30 seconds',steps:{mumu:{status:'running',message:'等待 MuMu 主程序'}},running:[liveProcess],recent:[{...liveProcess,status:'timeout',returncode:-9,error:'command timed out after 30 seconds'}],logs:{'relay.log':{size:14,tail:'relay started\n'}}};
const calendarFixture={today:'2026-12-22',profiles:['one','two'],days:{'2026-12-17':{count:2,profiles:{one:1,two:1},entries:[{profile:'one',ts:'2026-12-17T13:41:01+08:00',time:'13:41:01',mode:'emulator',status:'confirmed'},{profile:'two',ts:'2026-12-17T13:40:40+08:00',time:'13:40:40',mode:'emulator',status:'confirmed'}]},'2026-12-22':{count:3,profiles:{one:2,two:1},entries:[{profile:'one',ts:'2026-12-22T22:20:00+08:00',time:'22:20:00',mode:'protocol',status:'pending',sport_id:'s1',version:'1.2.1',sensor_ok:true},{profile:'one',ts:'2026-12-22T22:30:00+08:00',time:'22:30:00',mode:'emulator',status:'confirmed'},{profile:'two',ts:'2026-12-22T22:25:00+08:00',time:'22:25:00',mode:'emulator',status:'confirmed'}]}}};
function panel(opts={}){
 const search=opts.search!==undefined?opts.search:'?profile=one&mode=sim';
 const requests=[],opened=[],listeners={},windowListeners={};
 const fixture={saved:opts.saved||null,revision:0,batchRequests:[],copied:'',protocol:opts.protocol||{profile:'one',logged_in:true,expired:false,username:'U123',display_name:'测试',login:{status:'idle',message:'',challenge:null},job:{id:'',status:'idle',stage:'',message:'尚未开始协议上传',logs:[]},version:'1.2.1',version_profile:{version:'1.2.1',label:'1.2.1 学校新版',sensor_hz:20},summary:{km:2.1,pace:'4:10',points:12,loop:'成环',direction:'按选点顺序',random_start:true,sports_version:'1.2.1'},config_error:'',emulator_busy:false,batch:null}};
 fixture.protocol.batch_candidates=[{name:'one',eligible:true,logged_in:true,username:'U123',reason:''},{name:'two',eligible:false,logged_in:false,username:'',reason:'该配置尚未登录协议账号，请先在协议模式登录'}];
 fixture.scores={busy:false,phase:'idle',message:'选择实例后打开体育应用“锻炼记录”；不会开始运动',steps:{}};fixture.scoreStart=null;
 const makeEl=()=>{const el={value:'',checked:false,textContent:'',className:'',options:[],children:[],disabled:false,
  replaceChildren(...items){this.options=items;this.children=items;this.value=items[0]?.value||'';},
  add(option){if(!this.options.length)this.value=option.value;this.options.push(option);},
  append(...nodes){this.children.push(...nodes);},querySelectorAll:()=>[],getContext:()=>drawing,getBoundingClientRect:()=>({width:400,height:300}),setPointerCapture:noop};return el;};
 const elements=new Map(ids.map(id=>[id,makeEl()]));
 for(const id of ['loginModal','loginChallenge','loginCaptcha'])elements.get(id).hidden=true;
 for(const [id,value]of Object.entries({pace:'4:10',km:'2.1',deviation:'0',ramp:'0',loop:'true',direction:'0',sports_version:'1.2.1',instance:''}))elements.get(id).value=value;
 for(const id of ['random_start','automatic','fast'])elements.get(id).checked=true;
 const bodyClasses=new Set(['gate']);
 const body={classList:{add(...c){c.forEach(x=>bodyClasses.add(x));},remove(...c){c.forEach(x=>bodyClasses.delete(x));},toggle(c,f){if(f===undefined){if(bodyClasses.has(c))bodyClasses.delete(c);else bodyClasses.add(c);}else if(f)bodyClasses.add(c);else bodyClasses.delete(c);},contains(c){return bodyClasses.has(c);}}};
 const location={hash:'#token',pathname:'/',search,href:''};
 const context=vm.createContext({
  document:{body,getElementById:id=>{assert(elements.has(id),'Unknown DOM id '+id);return elements.get(id);},createElement:()=>makeEl(),createTextNode:x=>x,addEventListener:(name,fn)=>listeners[name]=fn},
  location,history:{replaceState:noop},sessionStorage:{getItem:()=>null,setItem:noop},
  window:{open:u=>opened.push(u),confirm:()=>true,addEventListener:(name,fn)=>windowListeners[name]=fn},navigator:{clipboard:{writeText:async text=>{fixture.copied=text;}}},devicePixelRatio:1,
  Image:class{},Option:class{constructor(text,value){this.text=text;this.value=value;}},URLSearchParams,console,crypto:require('crypto'),
  setInterval:()=>1,clearInterval:noop,setTimeout:()=>1,clearTimeout:noop,
  fetch:async(url,options)=>{
   requests.push({url,options});let data;
   if(url.startsWith('/api/batch-start?')){
    const bodyObj=JSON.parse(options.body);fixture.batchRequests.push(bodyObj);
    if(opts.batchMode==='network'){opts.batchMode='ok';throw new Error('fixture response lost');}
    if(opts.batchMode==='reject')return{ok:false,status:409,json:async()=>({accepted:false,error:'实例冲突',results:bodyObj.profiles.map(name=>({name,status:'invalid',message:'实例冲突'}))})};
    data={accepted:true,results:bodyObj.profiles.map(name=>({name,status:'started',message:'按各自保存参数发起启动'}))};
   }
   else if(url.startsWith('/api/settings?')){
    if(Number(options.headers['If-Match'])!==fixture.revision)return{ok:false,status:409,json:async()=>({error:'其他窗口已保存此配置'})};
    fixture.saved=JSON.parse(options.body);fixture.revision++;data={settings:{draft:fixture.saved,updated:1000,revision:fixture.revision},profiles:names};
   }
   else if(url.startsWith('/api/gate?'))data={version:'1.3.0',profiles:names,entries:[]};
   else if(url.startsWith('/api/profiles?'))data={profiles:names,entries:[],settings:{draft:fixture.saved,revision:fixture.revision}};
   else if(url.startsWith('/api/scores/status?'))data=fixture.scores;
   else if(url.startsWith('/api/scores/start?')){fixture.scoreStart=JSON.parse(options.body);fixture.scores={busy:true,phase:'view_instance',message:'正在加载兼容性补丁…',steps:{view_instance:{status:'running',message:'检查所选实例'}}};data=fixture.scores;}
   else if(url.startsWith('/api/scores/stop?')){fixture.scores={busy:false,phase:'cancelled',message:'已停止看成绩流程；未开始或修改运动',steps:{}};data=fixture.scores;}
   else if(url.startsWith('/api/calendar?'))data=calendarFixture;
   else if(url.startsWith('/api/protocol/status?'))data=fixture.protocol;
   else if(url.startsWith('/api/protocol/login/start?')){fixture.protocol.login={status:'running',message:'正在登录…',method:'password',qr:'',challenge:{id:1,kind:'captcha',image:'data:image/png;base64,AAAA',message:'请输入图形验证码'}};data=fixture.protocol;}
   else if(url.startsWith('/api/protocol/login/qr-start?')){fixture.protocol.login={status:'running',message:'请使用企业微信扫描二维码登录',challenge:null,method:'qr',qr:'https://pass.hust.edu.cn/cas/qyQrLogin?uuid=u&service=s'};data=fixture.protocol;}
   else if(url.startsWith('/api/protocol/version?')){const bodyObj=JSON.parse(options.body);fixture.protocol.version=bodyObj.version;fixture.protocol.version_profile={version:bodyObj.version,label:bodyObj.version+' 学校新版',sensor_hz:20};fixture.protocol.summary.sports_version=bodyObj.version;data=fixture.protocol;}
   else if(url.startsWith('/api/protocol/login/answer?')){fixture.protocol.login={status:'success',message:'登录成功，凭证已加密保存',challenge:null};fixture.protocol.logged_in=true;data=fixture.protocol;}
   else if(url.startsWith('/api/protocol/login/cancel?')){fixture.protocol.login={status:'cancelled',message:'登录已取消',challenge:null};data=fixture.protocol;}
   else if(url.startsWith('/api/protocol/logout?')){fixture.protocol.logged_in=false;fixture.protocol.username='';fixture.protocol.login={status:'idle',message:'已退出协议登录',challenge:null};data=fixture.protocol;}
   else if(url.startsWith('/api/protocol/check?'))data={ok:true,message:'ok',server_time:1,in_sport_time:true,logs:['[自检] ok']};
   else if(url.startsWith('/api/protocol/preview?'))data={ok:true,version:'1.2.1',distance_km:'2.1',duration:'00:08:30',points:509,avg_speed:'14.85',avg_pace:"04'03''",logs:['[生成] preview']};
   else if(url.startsWith('/api/protocol/start?')){fixture.protocol.job={id:'j1',status:'running',stage:'prepare',message:'正在检查账号与参数…',logs:['[服务器] test']};data=fixture.protocol;}
   else if(url.startsWith('/api/protocol/stop?')){fixture.protocol.job={id:'j1',status:'cancelled',stage:'prepare',message:'已取消',logs:[]};data=fixture.protocol;}
   else if(url.startsWith('/api/protocol/batch-start?')){const bodyObj=JSON.parse(options.body);fixture.protocol.batch={id:'b1',running:true,names:bodyObj.profiles,message:'批量协议任务正在运行',results:[]};data={batch:fixture.protocol.batch};}
   else if(['/api/resume?','/api/stop?'].some(prefix=>url.startsWith(prefix)))data={phase:'paused',busy:false,message:'Paused',steps:{},config:{km:3}};
   else if(url.startsWith('/api/batch-status?'))data=liveBatch;
   else if(url.startsWith('/api/processes?'))data={processes:[{profile:'one',...liveProcess}]};
   else if(url.startsWith('/api/diagnostics?'))data=liveDiagnostics;
   else data={presets:[{id:'west',name:'West',points:[[30.5145,114.4014],[30.5146,114.4014]]}],home:'F:\\Program Files\\Netease\\MuMu',devices:[{index:15,name:'MuMu安卓设备-15'},{index:16,name:'MuMu安卓设备-16'}],state:opts.state||{message:'Idle',phase:'idle',steps:{},busy:false,resolved_instance:'15'},profiles:names,entries:[],settings:{draft:fixture.saved,updated:fixture.saved?1000:null,revision:fixture.revision}};
   return{ok:true,json:async()=>data};
  }
 });
 vm.runInContext(fs.readFileSync(path.join(root,'desktop/app.js'),'utf8'),context);
 return{context,elements,requests,opened,listeners,fixture,bodyClasses,location};
}
async function main(){
 // Static requirements
 assert(!ids.includes('openSavedProfile')&&!ids.includes('openLatest')&&!ids.includes('checkLatest')&&!ids.includes('restoreLatest')&&!ids.includes('latestStatus')&&!ids.includes('bindingStatus'));
 assert(!html.includes('Android 12 实例')&&html.includes('Android实例'));
 assert(!html.includes('Android15')&&!html.includes('7号')&&!html.includes('检查7号'));
 assert(/<option value="1\.2\.1" selected>/.test(html));
 assert(/id="km"[^>]*value="2\.1"/.test(html));
 assert(/id="pace"[^>]*value="4:10"/.test(html));
 assert(html.includes('modeGate')&&html.includes('enterProtocol')&&html.includes('enterSim')&&html.includes('enterDebug')&&html.includes('enterScores')&&html.includes('modeSwitch'));
 assert(html.includes('id="protocolVersion"')&&html.includes('id="loginTabQr"')&&html.includes('id="loginQrRefresh"'));
 assert(!html.includes('line truncated'));
 assert(html.indexOf('id="modeGate"')<html.indexOf('id="calendarSection"')&&html.indexOf('id="calendarSection"')<html.indexOf('id="appShell"'));
 // Gate mode: choose existing profile or create a new one; default is gone
 const gate=panel({search:''});await new Promise(setImmediate);
 await vm.runInContext('loadGate()',gate.context);
 await vm.runInContext('refreshCalendar()',gate.context);
 assert(gate.bodyClasses.has('gate'));
 assert(gate.requests.some(r=>r.url.startsWith('/api/gate?'))&&gate.requests.some(r=>r.url.startsWith('/api/calendar?')));
 assert(gate.requests.every(r=>r.url.startsWith('/api/gate?')||r.url.startsWith('/api/calendar?')));
 assert.strictEqual(gate.elements.get('gateProfile').value,'one');
 assert.strictEqual(gate.elements.get('calTitle').textContent,'2026年12月');
 const gateSummary=JSON.stringify(gate.elements.get('calSummary'));
 assert(gateSummary.includes('本月完整完成')&&gateSummary.includes('次 · 今天'));
 const gateCells=gate.elements.get('calGrid').children;
 assert(gateCells.length>=28);
 const gateDay17=gateCells.find(c=>c.title&&c.title.startsWith('2026-12-17'));
 const gateDay22=gateCells.find(c=>c.title&&c.title.startsWith('2026-12-22'));
 assert(gateDay17&&gateDay17.title.includes('共 2 次'));
 assert(gateDay22&&gateDay22.title.includes('共 3 次'));
 gateDay22.onclick();
 assert.strictEqual(gate.elements.get('calDetail').hidden,false);
 assert(JSON.stringify(gate.elements.get('calDetail')).includes('协议 · 待审'));
 assert(JSON.stringify(gate.elements.get('calDetail')).includes('22:30:00'));
 gate.elements.get('calNext').onclick();assert.strictEqual(gate.elements.get('calTitle').textContent,'2027年1月');
 gate.elements.get('calPrev').onclick();assert.strictEqual(gate.elements.get('calTitle').textContent,'2026年12月');
 gate.elements.get('calToday').onclick();assert.strictEqual(gate.elements.get('calTitle').textContent,'2026年12月');
 gate.elements.get('enterProtocol').onclick();assert(gate.location.href.includes('/?profile=one&mode=protocol'));
 gate.elements.get('enterSim').onclick();assert(gate.location.href.includes('/?profile=one&mode=sim'));
 gate.elements.get('enterDebug').onclick();assert(gate.location.href.includes('mode=debug'));
 gate.elements.get('enterScores').onclick();assert(gate.location.href.includes('/?profile=one&mode=scores'));
 gate.location.href='';gate.elements.get('gateNewProfile').value='default';gate.elements.get('gateCreateProfile').onclick();
 assert.strictEqual(gate.location.href,'');assert(gate.elements.get('gateError').textContent.includes('default'));
 gate.elements.get('gateNewProfile').value='account3';gate.elements.get('gateCreateProfile').onclick();
 assert(gate.location.href.includes('/?profile=account3&mode=debug'));
 // Simulation mode
 const sim=panel({search:'?profile=one&mode=sim'});await new Promise(setImmediate);
 const{context,elements,requests}=sim;
 assert(sim.bodyClasses.has('mode-sim'));
 assert.strictEqual(elements.get('instance').value,'15');
 assert(elements.get('instance').options.some(o=>o.value==='15'&&o.text.includes('15')));
 assert.strictEqual(elements.get('scoresInstance').value,'15');
 assert.strictEqual(elements.get('sports_version').value,'1.2.1');
 assert(elements.get('simSummary').children.length>=6);
 assert(elements.get('simSummary').children.some(c=>JSON.stringify(c.children||[]).includes('Android实例')));
 assert(html.includes('calendarSection')&&html.includes('calGrid')&&html.includes('calDetail'));
 elements.get('savedProfiles').value='two';await elements.get('savedProfiles').onchange();
 assert(sim.location.href.includes('profile=two')&&sim.location.href.includes('mode=sim'));
 vm.runInContext("batchSelected.add('one');batchSelected.add('two');updateBatchControls()",context);
 const batchCount=sim.fixture.batchRequests.length;
 await Promise.all([elements.get('batchStart').onclick(),elements.get('batchStart').onclick()]);
 assert.strictEqual(sim.fixture.batchRequests.length,batchCount+1);
 assert.deepStrictEqual(sim.fixture.batchRequests.at(-1).profiles,['one','two']);
 vm.runInContext("updateProfiles(['one','two'],[{name:'one',phase:'idle',instance:'15'},{name:'two',phase:'idle',instance:'16'}])",context);
 assert(vm.runInContext("batchInputs.get('one').checked&&batchInputs.get('two').checked",context));
 optsBatchRejectTest(sim);
 await vm.runInContext('refreshLive()',context);
 const live=elements.get('batchLive').options;
 assert.strictEqual(live.length,2);
 const liveDetails=live[0].children[0];
 assert(liveDetails.children[0].textContent.includes('失败')&&liveDetails.children[0].textContent.includes('timed out'));
 assert(liveDetails.children[1].textContent.includes('PID 4321'));
 assert(live[0].className.includes('is-failed'));
 liveDetails.open=true;liveDetails.ontoggle();await new Promise(setImmediate);
 const liveLiRef=elements.get('batchLive').options[0];
 assert(liveDetails.children[1].textContent.includes('relay started'));
 liveBatch.rows[0].message='Command timed out again';
 await vm.runInContext('refreshLive()',context);await new Promise(setImmediate);
 assert.strictEqual(elements.get('batchLive').options[0],liveLiRef);
 assert.strictEqual(liveDetails.open,true);
 assert(liveDetails.children[1].textContent.includes('Command timed out again'));
 await vm.runInContext('refreshProcesses()',context);
 assert(elements.get('processList').textContent.includes('4321'));
 await elements.get('copyDiagnostics').onclick();
 assert(sim.fixture.copied.includes('RouteReplay 诊断信息')&&sim.fixture.copied.includes('relay started'));
 // Busy simulation blocks mode switch
 vm.runInContext("state({phase:'simulation',busy:true,message:'running',steps:{},config:{km:2.1},resolved_instance:'15'})",context);
 assert.strictEqual(elements.get('modeSwitch').disabled,true);
 assert(elements.get('modeSwitch').textContent.includes('不能回到主界面'));
 const beforeHref=sim.location.href;await elements.get('modeSwitch').onclick();
 assert.strictEqual(sim.location.href,beforeHref);
 vm.runInContext("state({phase:'idle',busy:false,message:'Idle',steps:{},config:null,resolved_instance:'15'})",context);
 assert.strictEqual(elements.get('modeSwitch').disabled,false);
 await elements.get('modeSwitch').onclick();
 assert(sim.location.href.includes('profile=one')&&!sim.location.href.includes('mode='));
 // Debug config mode
 const dbg=panel({search:'?profile=one&mode=debug',saved:{values:{km:'2.1',pace:'4:10',deviation:'0',ramp:'0',loop:'true',direction:'0',instance:'',mumu_home:'F:\\MuMu',sports_version:'1.2.1',preset:''},flags:{random_start:true,orientation:false,automatic:true,fast:true},points:[[30.51,114.4],[30.52,114.41]]}});
 await new Promise(setImmediate);
 assert(dbg.bodyClasses.has('mode-debug'));
 dbg.elements.get('km').value='4.8';dbg.elements.get('pace').value='7:23';dbg.elements.get('instance').value='16';dbg.elements.get('automatic').checked=true;
 dbg.listeners.input({target:{id:'pace'}});await vm.runInContext('saveSettingsNow()',dbg.context);
 assert.strictEqual(dbg.fixture.saved.values.km,'4.8');assert.strictEqual(dbg.fixture.saved.values.pace,'7:23');assert.strictEqual(dbg.fixture.saved.values.instance,'16');
 assert(!('token'in dbg.fixture.saved));
 dbg.elements.get('savedProfiles').value='two';await dbg.elements.get('savedProfiles').onchange();
 assert(dbg.location.href.includes('profile=two')&&dbg.location.href.includes('mode=debug'));
 vm.runInContext("restore({...config(),sports_version:undefined})",dbg.context);
 assert.strictEqual(dbg.elements.get('sports_version').value,'1.2.1');
 vm.runInContext("updateProfiles(['one','two'],[{name:'one',phase:'simulation',busy:true,instance:'15'},{name:'two',phase:'idle',instance:'16'}])",dbg.context);
 assert.strictEqual(vm.runInContext('debugLocked',dbg.context),true);
 const savedSnapshot=JSON.stringify(dbg.fixture.saved);
 dbg.elements.get('km').value='9';dbg.listeners.input({target:{id:'km'}});await vm.runInContext('saveSettingsNow()',dbg.context);
 assert.strictEqual(JSON.stringify(dbg.fixture.saved),savedSnapshot);
 assert.strictEqual(dbg.elements.get('modeSwitch').disabled,true);
 assert(dbg.elements.get('modeSwitch').textContent.includes('不能回到主界面'));
 const beforeDbg=dbg.location.href;await dbg.elements.get('modeSwitch').onclick();
 assert.strictEqual(dbg.location.href,beforeDbg);
 // Debug mode: conflict detection still works
 const dbg2=panel({search:'?profile=one&mode=debug',saved:{values:{km:'2.1',pace:'4:10',deviation:'0',ramp:'0',loop:'true',direction:'0',instance:'',mumu_home:'',sports_version:'1.2.1',preset:''},flags:{random_start:true,orientation:false,automatic:true,fast:true},points:[[30.51,114.4],[30.52,114.41]]}});
 await new Promise(setImmediate);
 dbg2.fixture.revision=5;dbg2.elements.get('km').value='9';dbg2.listeners.input({target:{id:'km'}});
 await assert.rejects(vm.runInContext('saveSettingsNow()',dbg2.context),/其他窗口/);
 await dbg2.elements.get('loadSettings').onclick();
 assert.strictEqual(dbg2.elements.get('km').value,'2.1');
 assert(!dbg2.requests.some(r=>r.url.startsWith('/api/latest-compat?')||r.url.startsWith('/api/start?')||r.url.startsWith('/api/new?')));
  // Protocol mode: login challenge, preview, upload confirmation, calendar marker
 const proto=panel({search:'?profile=one&mode=protocol'});await new Promise(setImmediate);
 assert(proto.bodyClasses.has('mode-protocol'));
 assert(proto.elements.get('protocolLoginStatus').textContent.includes('已登录')&&proto.elements.get('protocolSummary').children.length>=6);
 assert.strictEqual(proto.elements.get('protocolStart').disabled,false);
 await proto.elements.get('protocolLogin').onclick();
 assert.strictEqual(proto.elements.get('loginModal').hidden,false);
 assert.strictEqual(proto.elements.get('loginQrBox').hidden,false);
 await proto.elements.get('loginTabPassword').onclick();
 assert.strictEqual(proto.elements.get('loginCredentials').hidden,false);
 proto.elements.get('loginUsername').value='U123';proto.elements.get('loginPassword').value='secret';
 await proto.elements.get('loginModalSubmit').onclick();await new Promise(setImmediate);
 assert(proto.requests.some(r=>r.url.startsWith('/api/protocol/login/start?')));
 assert(proto.elements.get('loginChallenge').hidden===false&&proto.elements.get('loginCaptcha').src.includes('data:image/png'));
 proto.elements.get('loginChallengeInput').value='AB12';
 await proto.elements.get('loginModalSubmit').onclick();await new Promise(setImmediate);
 assert(proto.requests.some(r=>r.url.startsWith('/api/protocol/login/answer?')));
 assert.strictEqual(proto.elements.get('loginModal').hidden,true);
 vm.runInContext("protocolState.login={status:'cancelled',message:'登录已取消',challenge:null};renderProtocol()",proto.context);
 assert(proto.elements.get('protocolLoginStatus').textContent.includes('已登录'));
 await proto.elements.get('protocolPreview').onclick();
 assert(proto.elements.get('protocolResult').textContent.includes('预览生成成功'));
 assert(proto.requests.some(r=>r.url.startsWith('/api/protocol/preview?')));
 await proto.elements.get('protocolStart').onclick();
 assert(proto.requests.some(r=>r.url.startsWith('/api/protocol/start?')));
 assert(proto.elements.get('protocolStart').disabled,true);
 assert.strictEqual(proto.elements.get('modeSwitch').disabled,true);
 assert(proto.elements.get('modeSwitch').textContent.includes('不能回到主界面'));
 const proto2=panel({search:'?profile=one&mode=protocol',protocol:{profile:'one',logged_in:false,expired:false,username:'',display_name:'',login:{status:'idle',message:'',challenge:null},job:{id:'',status:'idle',stage:'',message:'尚未开始协议上传',logs:[]},version:'1.2.1',version_profile:{label:'1.2.1 学校新版',sensor_hz:20},summary:{km:2.1,pace:'4:10',points:12,loop:'成环',direction:'按选点顺序',random_start:true,sports_version:'1.2.1'},config_error:'目标里程不足',emulator_busy:false,batch:null}});await new Promise(setImmediate);
 assert.strictEqual(proto2.elements.get('protocolStart').disabled,true);assert(proto2.elements.get('protocolConfigWarning').textContent.includes('目标里程'));
 // Protocol version selector, QR login, batch eligibility and scores mode
 const protoVer=panel({search:'?profile=one&mode=protocol'});await new Promise(setImmediate);
 protoVer.elements.get('protocolVersion').value='1.1.0';await protoVer.elements.get('protocolVersion').onchange();await new Promise(setImmediate);
 assert(protoVer.requests.some(r=>r.url.startsWith('/api/protocol/version?')));
 assert.strictEqual(protoVer.elements.get('protocolVersion').value,'1.1.0');
 assert.strictEqual(protoVer.elements.get('sports_version').value,'1.1.0');
 const cancelPanel=panel({search:'?profile=one&mode=protocol'});await new Promise(setImmediate);
 const beforeCancel=cancelPanel.requests.filter(r=>r.url.startsWith('/api/protocol/version?')).length;
 vm.runInContext('window.confirm=()=>false',cancelPanel.context);
 cancelPanel.elements.get('protocolVersion').value='1.1.0';await cancelPanel.elements.get('protocolVersion').onchange();await new Promise(setImmediate);
 assert.strictEqual(cancelPanel.requests.filter(r=>r.url.startsWith('/api/protocol/version?')).length,beforeCancel);
 assert.strictEqual(cancelPanel.elements.get('protocolVersion').value,'1.2.1');
 assert.strictEqual(cancelPanel.fixture.protocol.version,'1.2.1');
 const qrPanel=panel({search:'?profile=one&mode=protocol'});await new Promise(setImmediate);
 await qrPanel.elements.get('protocolLogin').onclick();
 await qrPanel.elements.get('loginQrRefresh').onclick();await new Promise(setImmediate);
 await vm.runInContext('refreshProtocol()',qrPanel.context);
 assert(qrPanel.requests.some(r=>r.url.startsWith('/api/protocol/login/qr-start?')));
 assert.strictEqual(qrPanel.fixture.protocol.login.method,'qr');
 assert.strictEqual(qrPanel.elements.get('loginTabPassword').disabled,true);
 assert.strictEqual(qrPanel.elements.get('loginQrRefresh').disabled,true);
 assert(qrPanel.elements.get('loginQr').textContent.includes('二维码组件未加载'));
 await qrPanel.elements.get('loginModalCancel').onclick();
 assert.strictEqual(qrPanel.elements.get('loginModal').hidden,true);
 const batchPanel=panel({search:'?profile=one&mode=protocol'});await new Promise(setImmediate);
 await vm.runInContext('renderProtocolBatchChoices(listedProfileNames,profileEntries)',batchPanel.context);
 assert.strictEqual(batchPanel.elements.get('protocolBatchChoices').children.length,2);
 assert.strictEqual(vm.runInContext("protocolBatchInputs.get('two').disabled",batchPanel.context),true);
 await batchPanel.elements.get('protocolBatchSelectAll').onclick();
 assert(vm.runInContext("protocolBatchSelected.has('one')&&!protocolBatchSelected.has('two')",batchPanel.context));
 await batchPanel.elements.get('protocolBatchStart').onclick();await new Promise(setImmediate);
 assert(batchPanel.requests.some(r=>r.url.startsWith('/api/protocol/batch-start?')));
 assert.deepStrictEqual(JSON.parse(batchPanel.requests.find(r=>r.url.startsWith('/api/protocol/batch-start?')).options.body),{profiles:['one']});
 const score=panel({search:'?profile=one&mode=scores'});await new Promise(setImmediate);
 await vm.runInContext('refreshScores()',score.context);
 assert(score.bodyClasses.has('mode-scores'));
 assert.strictEqual(score.elements.get('scoresInstance').value,'15');
 assert.strictEqual(score.elements.get('scoresVersion').value,'1.2.1');
 assert.strictEqual(score.elements.get('scoresStart').disabled,false);
 await score.elements.get('scoresStart').onclick();await new Promise(setImmediate);
 await vm.runInContext('refreshScores()',score.context);
 assert(score.requests.some(r=>r.url.startsWith('/api/scores/start?')));
 assert.deepStrictEqual(score.fixture.scoreStart,{instance:'15',sports_version:'1.2.1'});
 assert.strictEqual(score.elements.get('scoresStop').disabled,false);
 assert.strictEqual(score.elements.get('modeSwitch').disabled,true);
 assert(score.elements.get('modeSwitch').textContent.includes('不能回到主界面'));
 await score.elements.get('scoresStop').onclick();await new Promise(setImmediate);
 await vm.runInContext('refreshScores()',score.context);
 assert(score.requests.some(r=>r.url.startsWith('/api/scores/stop?')));
 assert.strictEqual(score.elements.get('modeSwitch').disabled,false);
 console.log('Panel passed: gate/calendar, explicit profile, four-mode separation, scores flow, protocol version cancel/QR/batch eligibility, defaults, live monitor, copy, mode-switch guard and debug lock.');
}
function optsBatchRejectTest(sim){
 sim.fixture.batchMode='reject';
}
main().catch(error=>{console.error(error);process.exitCode=1;});
