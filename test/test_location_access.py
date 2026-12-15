"""Location grants must be checked after framework preparation and before START."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'desktop'))
from core import Workflow,OWN,SPORTS


class LocationAccessTests(unittest.TestCase):
    def workflow(self,folder,permissions=False,denied=False,repair=True):
        w=Workflow(folder,folder);states={p:{'granted':permissions,'denied':denied} for p in (OWN,SPORTS)};calls=[]
        def adb(*args,**kwargs):
            calls.append(args);text=''
            package=next((p for p in (OWN,SPORTS) if p in args),OWN)
            state=states[package]
            if args[:3]==('shell','pm','grant'):
                if repair:state['granted']=True
            elif args[:4]==('shell','cmd','appops','set'):
                if repair:state['denied']=False
            elif args[:3]==('shell','dumpsys','package'):
                text='\n'.join('android.permission.'+p+': granted='+str(state['granted']).lower()
                    for p in ['ACCESS_COARSE_LOCATION','ACCESS_FINE_LOCATION'])
            elif args[:4]==('shell','cmd','appops','get'):
                text='COARSE_LOCATION: '+('ignore' if state['denied'] else 'foreground')+'\nFINE_LOCATION: '+('ignore' if state['denied'] else 'foreground')
            elif args==('shell','cmd','location','is-location-enabled'):text='true\n'
            return subprocess.CompletedProcess(args,0,text,'')
        w.adb=adb
        return w,calls

    def test_missing_permissions_and_explicit_denials_are_repaired(self):
        with tempfile.TemporaryDirectory() as folder:
            w,calls=self.workflow(folder,denied=True)
            self.assertTrue(w.ensure_location_ready()['fine'])
            grants=[c for c in calls if c[:3]==('shell','pm','grant')]
            self.assertEqual(len(grants),4)
            self.assertEqual({c[3] for c in grants},{OWN,SPORTS})
            self.assertFalse(any('android:mock_location' in c or 'MOCK_LOCATION' in c for c in calls))

    def test_existing_grants_do_not_need_regranting(self):
        with tempfile.TemporaryDirectory() as folder:
            w,calls=self.workflow(folder,permissions=True)
            w.ensure_location_ready()
            self.assertFalse(any(c[:3]==('shell','pm','grant') for c in calls))

    def test_silent_grant_failure_is_rejected_before_start(self):
        with tempfile.TemporaryDirectory() as folder:
            w,calls=self.workflow(folder,repair=False)
            with self.assertRaisesRegex(RuntimeError,'核验失败'):w.ensure_location_ready()
            self.assertFalse(any('start' in c or 'START' in c for c in calls))

if __name__=='__main__':unittest.main()
