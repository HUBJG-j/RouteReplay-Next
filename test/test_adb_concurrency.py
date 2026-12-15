from pathlib import Path
import importlib.util
import os
import socket
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parents[1]/'desktop'
sys.path.insert(0,str(HERE))
import core
ADB=Path(os.environ.get('ROUTE_TEST_ADB',''))

class GuardTests(unittest.TestCase):
    def setUp(self):core._ADB_PROTOCOLS.clear()
    def test_incompatible_server_is_not_replaced(self):
        core._ADB_PROTOCOLS[str(ADB.resolve())]=41
        with patch.object(core,'_adb_version',return_value=36),patch.object(core.subprocess,'run') as native:
            with self.assertRaisesRegex(RuntimeError,'36.*41'):core.ensure_workflow_adb(ADB)
            native.assert_not_called()
    def test_busy_non_adb_port_is_not_replaced(self):
        core._ADB_PROTOCOLS[str(ADB.resolve())]=41
        with patch.object(core,'_adb_version',side_effect=RuntimeError('occupied')),patch.object(core.subprocess,'run') as native:
            with self.assertRaisesRegex(RuntimeError,'occupied'):core.ensure_workflow_adb(ADB)
            native.assert_not_called()
    def test_failed_start_retains_stderr(self):
        core._ADB_PROTOCOLS[str(ADB.resolve())]=41
        with patch.object(core,'_adb_version',return_value=None),patch.object(core.subprocess,'run',return_value=subprocess.CompletedProcess([],7,'','START_FAILURE')) as native:
            with self.assertRaisesRegex(RuntimeError,'7.*START_FAILURE'):core.ensure_workflow_adb(ADB)
            self.assertEqual(native.call_count,1)
    def test_descendants_inherit_same_loopback_endpoint(self):
        with patch.dict(os.environ,{'ADB_SERVER_SOCKET':'tcp:elsewhere:9999','ANDROID_ADB_SERVER_PORT':'9999','ANDROID_ADB_SERVER_ADDRESS':'elsewhere'}):
            env=core.command_environment('powershell.exe')
            self.assertEqual(env['ADB_SERVER_SOCKET'],'tcp:5037')
            self.assertEqual(env['ANDROID_ADB_SERVER_PORT'],'5037')
            self.assertNotIn('ANDROID_ADB_SERVER_ADDRESS',env)
    def test_read_protocol_handles_fragmented_response(self):
        listener=socket.socket();listener.bind(('127.0.0.1',0));listener.listen()
        def serve():
            with listener:
                with listener.accept()[0] as connection:
                    self.assertEqual(connection.recv(16),b'000chost:version')
                    for byte in b'OKAY00040029':connection.sendall(bytes([byte]))
        thread=threading.Thread(target=serve);thread.start()
        with patch.object(core,'_ADB_PORT',listener.getsockname()[1]):self.assertEqual(core._adb_version(),41)
        thread.join(2);self.assertFalse(thread.is_alive())
    @unittest.skipUnless(os.environ.get('ROUTE_TEST_ADB'), 'Set ROUTE_TEST_ADB for native ADB integration')
    def test_cross_process_lock_and_real_cold_start(self):
        # Reserve an unused test endpoint; never kill/start or connect a VM on 5037.
        with socket.socket() as reserve:
            reserve.bind(('127.0.0.1',0));port=reserve.getsockname()[1]
        worker="import sys;sys.path[:0]=[sys.argv[1],sys.argv[2]];import core;core._ADB_PORT=int(sys.argv[3]);r=core.run([sys.argv[4],'devices']);print(r.stdout,end='')"
        args=[sys.executable,'-B','-c',worker,str(HERE),str(HERE),str(port),str(ADB)]
        processes=[]
        try:
            for _ in range(8):processes.append(subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf-8'))
            for child in processes:
                out,err=child.communicate(timeout=40)
                self.assertEqual(child.returncode,0,(out,err))
                self.assertIn('List of devices attached',out)
            with patch.object(core,'_ADB_PORT',port):
                env=core.command_environment('powershell.exe')
                # Actual PS -> native adb inheritance, not only a dictionary assertion.
                ps=subprocess.run(['powershell.exe','-NoProfile','-Command',"& '"+str(ADB)+"' devices; exit $LASTEXITCODE"],env=env,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=10)
                self.assertEqual(ps.returncode,0,ps.stderr)
                self.assertIn('List of devices attached',ps.stdout)
            print('REAL_COLD_START: 8/8 processes OK; PowerShell descendant OK; isolated port='+str(port))
        finally:
            for child in processes:
                if child.poll() is None:child.kill();child.wait()
                child.communicate()
            with patch.object(core,'_ADB_PORT',port):env=core.command_environment(ADB)
            stopped=subprocess.run([str(ADB),'-H','127.0.0.1','-P',str(port),'kill-server'],env=env,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=10)
            self.assertEqual(stopped.returncode,0,stopped.stderr)

if __name__=='__main__':unittest.main(verbosity=2)
