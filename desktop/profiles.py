"""Independent local workflow profiles, with no stored account credentials."""
from pathlib import Path
import json
import math
import re
import threading
import time
from core import Workflow, ScoresWorkflow, atomic_json, validated

VALUE_FIELDS={'km','pace','deviation','ramp','loop','direction','instance','mumu_home','sports_version','preset'}
FLAG_FIELDS={'random_start','orientation','automatic','fast'}


class SettingsConflict(ValueError):
    pass


def saved_configuration(draft):
    """Convert this profile's saved form, never another window's edited values."""
    draft=validate_draft(draft)
    values,flags=draft['values'],draft['flags']
    required=VALUE_FIELDS-{'preset'}
    if not required <= values.keys() or not FLAG_FIELDS <= flags.keys():
        raise ValueError('已保存参数不完整，请打开此配置检查并保存')
    pace=re.fullmatch(r'(\d{1,2}):([0-5]\d)',values['pace'].strip())
    if not pace:
        raise ValueError('已保存配速格式无效，例如 6:00')
    if values['loop'] not in ('true','false') or values['direction'] not in ('0','1','2'):
        raise ValueError('已保存路线模式或方向无效')
    config={'points':draft['points'],'pace_seconds':int(pace[1])*60+int(pace[2]),
            'loop':values['loop']=='true','direction':int(values['direction']),
            'instance':values['instance'],'sports_version':values['sports_version'],
            'mumu_home':values['mumu_home'].strip(),**flags}
    for key in ('km','deviation','ramp'):
        if not values[key].strip():
            raise ValueError('已保存参数为空：'+key)
        try:config[key]=float(values[key])
        except ValueError:raise ValueError('已保存参数不是有效数字：'+key) from None
    return validated(config)


def validate_draft(draft):
    """Save editable UI state, including unfinished fields, without running it."""
    if not isinstance(draft,dict) or set(draft)!={'points','values','flags'}:
        raise ValueError('配置草稿格式无效')
    values,flags,points=draft['values'],draft['flags'],draft['points']
    if not isinstance(values,dict) or set(values)-VALUE_FIELDS:
        raise ValueError('配置字段无效')
    for name,value in values.items():
        if not isinstance(value,str) or len(value)>(2048 if name=='mumu_home' else 64):
            raise ValueError('配置字段内容无效：'+name)
    if not isinstance(flags,dict) or set(flags)-FLAG_FIELDS or any(type(v) is not bool for v in flags.values()):
        raise ValueError('配置开关无效')
    if not isinstance(points,list) or len(points)>2000:
        raise ValueError('路线点数超出范围')
    for point in points:
        if (not isinstance(point,list) or len(point)!=2 or
            any(type(v) not in (int,float) or not math.isfinite(v) for v in point) or
            abs(point[0])>85.05112878 or abs(point[1])>180):
            raise ValueError('路线点格式无效')
    return json.loads(json.dumps(draft,allow_nan=False))


class Profiles:
    def __init__(self, root, data_dir):
        self.root, self.data_dir = Path(root), Path(data_dir)
        self.lock = threading.RLock()
        self.batch_requests = None
        self.workflows = {}
        self.views = {}
        saved=self.data_dir/'profiles'
        if saved.exists():
            for folder in saved.iterdir():
                if (folder.is_dir() and folder.name.casefold() != 'default'
                        and re.fullmatch(r'[A-Za-z0-9_-]{1,32}',folder.name)):
                    self.get(folder.name)

    def get(self, name):
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,32}', name):
            raise ValueError('配置编号只允许 1–32 位字母、数字、下划线或连字符')
        if name.casefold() == 'default':
            raise ValueError('default 配置已移除；请新建自己的实例后再使用')
        with self.lock:
            # Windows directories are case-insensitive: never create two workflow
            # objects pointing at the same account folder through different casing.
            name=next((existing for existing in self.workflows if existing.casefold()==name.casefold()),name)
            if name not in self.workflows:
                self.workflows[name] = Workflow(self.root, self.data_dir/'profiles'/name)
            if name not in self.views:
                self.views[name] = ScoresWorkflow(self.root, self.data_dir/'profiles'/name)
            self._register(name)
            return self.workflows[name]

    def view(self, name):
        self.get(name)
        with self.lock:
            return self.views[name]

    def _register(self,name):
        path=self.workflows[name].data_dir/'settings.json'
        if not path.exists():
            atomic_json(path,{'schema':1,'draft':None,'updated':None})

    def names(self):
        with self.lock:
            return sorted(self.workflows, key=lambda n: (n.casefold(), n))

    def overview(self):
        with self.lock:
            entries=[]
            for name in self.names():
                state=self.workflows[name].snapshot()
                config=state.get('config') or {}
                entries.append({'name':name,'phase':state['phase'],'busy':state['busy'],
                                'message':state['message'],
                                'instance':config.get('instance') or state.get('resolved_instance',''),
                                'view_busy':bool(self.views[name].busy) if name in self.views else False})
            return entries

    def view_busy(self, name):
        return bool(self.view(name).busy)

    def settings(self,name):
        with self.lock:
            path=self.get(name).data_dir/'settings.json'
            try:
                record=json.loads(path.read_text('utf8'))
                if record.get('schema')!=1:raise ValueError('unknown schema')
                if record.get('draft') is not None:validate_draft(record['draft'])
                return record
            except (OSError,ValueError,TypeError,AttributeError):
                return {'schema':1,'draft':None,'updated':None,'error':'已保存配置无法读取；原文件保留，请核对后重新保存'}

    def save_settings(self,name,draft,expected_revision=None):
        draft=validate_draft(draft)
        with self.lock:
            workflow=self.get(name)
            revision=self.settings(name).get('revision',0)
            if expected_revision is not None and revision!=expected_revision:
                raise SettingsConflict('其他窗口已保存此配置；请先读取已保存配置，再继续编辑，避免覆盖')
            record={'schema':1,'draft':draft,'updated':time.time(),'revision':revision+1}
            atomic_json(workflow.data_dir/'settings.json',record)
            return record

    def set_sports_version(self, name, version):
        """Persist a validated sports-app version without touching other fields."""
        if version not in ('1.1.0', '1.2.1'):
            raise ValueError('不支持的体育应用版本')
        with self.lock:
            workflow=self.get(name)
            if workflow.busy or self.views[name].busy:
                raise ValueError('该配置的模拟器流程正在运行，不能切换体育应用版本')
            settings=self.settings(name)
            if settings.get('error') or settings.get('draft') is None:
                raise ValueError(settings.get('error') or '该配置尚未保存参数，请先到配置模式保存')
            draft=json.loads(json.dumps(settings['draft'], ensure_ascii=False))
            draft['values']['sports_version']=version
            saved_configuration(draft)
            revision=settings.get('revision',0)
            record={'schema':1,'draft':draft,'updated':time.time(),'revision':revision+1}
            atomic_json(workflow.data_dir/'settings.json',record)
            return record

    def can_quit(self):
        with self.lock:
            return all(not w.busy and not w.processes and not w.state.get('bridges_started') and w.state['phase'] in
                       ('idle', 'complete', 'cancelled', 'failed') for w in self.workflows.values()) and all(
                           not v.busy for v in self.views.values())

    @staticmethod
    def _instance_key(config,state):
        index=config.get('instance') or state.get('resolved_instance')
        if not index or not re.fullmatch(r'\d+',str(index)) or not 0<=int(index)<=10000:
            raise ValueError('批量启动前请先选择实例或保留已有绑定；不会自动新建实例')
        home=config.get('mumu_home') or state.get('resolved_home')
        return (str(Path(home).resolve()).casefold() if home else '',str(int(index)))

    @staticmethod
    def _same_instance(first,second):
        return first[1]==second[1] and (not first[0] or not second[0] or first[0]==second[0])

    def _batch_cache(self):
        if self.batch_requests is None:
            path=self.data_dir/'batch-start.json'
            try:
                cache=json.loads(path.read_text('utf8')) if path.exists() else {}
                if not isinstance(cache,dict) or any(not re.fullmatch(r'[a-f0-9]{32}',key) or
                        not isinstance(value,dict) or not isinstance(value.get('results'),list) or
                        not isinstance(value.get('profiles'),list) for key,value in cache.items()):
                    raise ValueError('invalid batch journal')
            except (OSError,ValueError,TypeError):
                raise ValueError('批量启动记录无法读取；为避免重复启动，未发送新任务') from None
            self.batch_requests=cache
        return self.batch_requests

    def _save_batch_cache(self):
        atomic_json(self.data_dir/'batch-start.json',self.batch_requests)

    def batch_start(self,names,request_id):
        """Validate the whole selection before dispatch; repeat IDs never restart."""
        if (not isinstance(names,list) or not 1<=len(names)<=32 or
                any(not isinstance(n,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,32}',n) for n in names) or
                len({n.casefold() for n in names})!=len(names)):
            raise ValueError('请选择 1–32 个不同的已有配置')
        if not isinstance(request_id,str) or not re.fullmatch(r'[a-f0-9]{32}',request_id):
            raise ValueError('批量启动请求编号无效')
        with self.lock:
            known={name.casefold():name for name in self.names()}
            if any(name.casefold() not in known for name in names):
                raise ValueError('配置不存在；请刷新列表，不会自动创建配置')
            names=[known[name.casefold()] for name in names]
            if any(self.views[name].busy for name in names):
                raise ValueError('所选配置中有看成绩流程正在运行；请等待完成后再批量启动')
            cache=self._batch_cache()
            if request_id in cache:
                record=cache[request_id]
                if record['profiles']!=names:
                    raise ValueError('同一请求编号不能用于不同的配置列表')
                reply=json.loads(json.dumps(record))
                for row in reply['results']:
                    if row['status']=='pending':
                        row.update(status='not_started',message='上次批量请求已中断，未自动补发；请检查后重新选择启动')
                return reply
            if len(cache)>=4096:
                raise ValueError('批量启动记录已满，请先备份并归档记录；未发送新任务')
            results=[];plans=[];occupied=[]
            for name,workflow in self.workflows.items():
                state=workflow.snapshot()
                if (state['busy'] or workflow.processes or state.get('bridges_started') or
                        (state.get('job') and state['phase'] not in ('idle','complete','cancelled','failed'))):
                    try:occupied.append((name,self._instance_key(state.get('config') or {},state)))
                    except ValueError:pass
            for name in names:
                workflow=self.workflows[name];state=workflow.snapshot()
                row={'name':name,'status':'pending','message':'检查通过，等待启动'};results.append(row)
                if state['busy']:
                    row.update(status='skipped_running',message='正在运行，已跳过，不会重复启动');continue
                try:
                    if workflow.processes or state.get('bridges_started'):
                        raise ValueError('上次桥接尚未清理，请先停止该配置')
                    if state['phase'] not in ('idle','complete','cancelled','failed'):
                        raise ValueError('已有未结束任务，请先单独处理，不会自动接管或重跑')
                    settings=self.settings(name)
                    if settings.get('error'):raise ValueError(settings['error'])
                    if settings.get('draft') is None:raise ValueError('没有已保存参数，请先打开此配置保存')
                    config=saved_configuration(settings['draft']);key=self._instance_key(config,state)
                    # Require an existing instance; retain an empty auto selector so
                    # Workflow still verifies the remembered VM creation identity.
                    if not config['mumu_home']:config['mumu_home']=state.get('resolved_home','')
                    plans.append((name,workflow,config,key,row))
                except ValueError as error:row.update(status='invalid',message=str(error))
            for name,workflow,config,key,row in plans:
                conflicts=[other for other,used in occupied if other!=name and self._same_instance(key,used)]
                conflicts += [other for other,_,_,used,_ in plans if other!=name and self._same_instance(key,used)]
                if conflicts:
                    row.update(status='invalid',message='实例 '+key[1]+' 与配置 '+', '.join(sorted(set(conflicts)))+' 冲突；请选择不同实例或取消勾选冲突配置')
            if any(row['status']=='invalid' for row in results):
                for row in results:
                    if row['status']=='pending':row.update(status='not_started',message='批量检查未通过，尚未启动任何新配置')
                return {'request_id':request_id,'profiles':names,'accepted':False,'results':results,
                        'error':'批量检查未通过，未启动任何新配置；请处理下方提示'}
            record={'request_id':request_id,'profiles':names,'accepted':True,'results':results,'created':time.time()}
            cache[request_id]=record;self._save_batch_cache()
            for name,workflow,config,key,row in plans:
                # Write intent before dispatch: a crash/response loss cannot resend it.
                row.update(status='dispatching',message='启动请求可能已发送；请查看该配置状态，不会重复发送')
                self._save_batch_cache()
                try:
                    workflow.start(config,new=True)
                    row.update(status='started',message='已按此配置保存的参数发起启动，实例 '+key[1])
                except Exception as error:row.update(status='failed',message='发起启动失败：'+str(error))
                self._save_batch_cache()
            return json.loads(json.dumps(record))

    def batch_status(self, request_id=None):
        """Merge the latest stored batch request with each profile's live state."""
        with self.lock:
            cache = self._batch_cache()
            if not cache:
                return {'available': False, 'request_id': None, 'rows': [], 'profiles': []}
            if request_id is None:
                request_id = max(cache, key=lambda key: (cache[key].get('created', 0), key))
            if request_id not in cache:
                raise ValueError('批量启动请求不存在')
            record = json.loads(json.dumps(cache[request_id]))
            rows = []
            for row in record.get('results', []):
                dispatch = row.get('status')
                entry = {'name': row.get('name'), 'dispatch_status': dispatch,
                         'dispatch_message': row.get('message', '')}
                workflow = None
                if dispatch in ('started', 'dispatching', 'pending'):
                    try:
                        workflow = self.get(row['name'])
                        state = workflow.snapshot()
                    except (ValueError, OSError):
                        state = {}
                    phase = state.get('phase')
                    steps = state.get('steps') or {}
                    error = state.get('error') or (state.get('message', '') if phase == 'failed' else '')
                    entry.update(phase=phase, busy=bool(state.get('busy')),
                                 message=state.get('message') or row.get('message', ''),
                                 error=error, job=state.get('job', ''), steps=steps,
                                 instance=((state.get('config') or {}).get('instance')
                                           or state.get('resolved_instance') or ''),
                                 processes=workflow.tracker.running() if workflow is not None else [])
                else:
                    entry.update(phase='', busy=False, message=row.get('message', ''),
                                 error=row.get('message', '') if dispatch in ('failed', 'invalid') else '',
                                 job='', steps={}, instance='', processes=[])
                rows.append(entry)
            return {'available': True, 'request_id': request_id, 'profiles': record.get('profiles', []),
                    'accepted': record.get('accepted'), 'created': record.get('created'),
                    'rows': rows, 'running': sum(1 for row in rows if row.get('busy'))}
