import base64, json, tempfile, threading, unittest
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch, Mock
import cctv

class Tests(unittest.TestCase):
    def setUp(self):
        self.cam=dict(name="Example",id="12345678",ip="192.0.2.10",username="test",password="p@ss:/ word!")
    def test_blank_slots(self):
        self.assertEqual(len(cctv.fresh()["cameras"]),4)
        self.assertFalse(cctv.configured(cctv.blank(1)))
        self.assertEqual(cctv.layout(4),(2,2))
        self.assertEqual(cctv.layout(9),(3,3))
        self.assertEqual(cctv.layout(5),(3,2))
    def test_validate(self):
        self.assertEqual(cctv.validate(self.cam),self.cam)
        with self.assertRaises(ValueError):cctv.validate(dict(self.cam,ip="bad"))
        with self.assertRaises(ValueError):cctv.validate(dict(self.cam,id="bad"))
        with self.assertRaises(ValueError):cctv.validate(dict(self.cam,username=""))
    def test_command_and_uri(self):
        cmd=cctv.command("C:/V380Decoder.exe",self.cam,18554,18080)
        self.assertIn("--secure",cmd)
        self.assertIn("--enable-api",cmd)
        self.assertEqual(cmd[cmd.index("--rtsp-port")+1],"18554")
        self.assertEqual(cmd[cmd.index("--http-port")+1],"18080")
        self.assertEqual(cmd[cmd.index("--password")+1],self.cam["password"])
        self.assertEqual(cctv.stream_uri(self.cam,18554),"rtsp://test:p%40ss%3A%2F%20word%21@127.0.0.1:18554/live")
    def test_diagnostics_redaction(self):
        secret=self.cam["password"]
        self.assertNotIn(secret,cctv.sanitize_decoder_line("error password="+secret,self.cam))
        self.assertEqual(cctv.sanitize_decoder_line("rtsp://example:credential@host/live",self.cam),
                         "[Connection information omitted]")
        self.assertNotIn("12345",cctv.sanitize_decoder_line("[AUTH] success ticket=12345",self.cam))
        self.assertNotIn(self.cam["ip"],cctv.sanitize_decoder_line("Socket error "+self.cam["ip"],self.cam))
        self.assertIn("Connection reset",cctv.sanitize_decoder_line("Connection reset by peer",self.cam))
    def test_ports(self):
        ports=cctv.available_ports(8)
        self.assertEqual(len(set(ports)),8)
        self.assertTrue(all(1024<p<65536 for p in ports))
    def test_persist_config(self):
        def mockcrypt(data,decrypt=False):
            return data[::-1]
        with tempfile.TemporaryDirectory() as d, patch.object(cctv,"CONFIG",Path(d)/"settings.json"), patch.object(cctv,"BASE",Path(d)), patch.object(cctv,"crypt",side_effect=mockcrypt):
            data=cctv.fresh();data["cameras"][0]=self.cam
            cctv.save_config(data)
            raw=cctv.CONFIG.read_text()
            self.assertNotIn(self.cam["password"],raw)
            self.assertNotIn('"password":',raw)
            self.assertEqual(cctv.load_config(),data)
    def test_api_auth(self):
        received=[]
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                received.append((self.path,self.headers["Authorization"]))
                self.send_response(200);self.end_headers()
            def log_message(self,*args):pass
        server=HTTPServer(("127.0.0.1",0),Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            self.assertTrue(cctv.api_post(server.server_port,self.cam,"ptz/up"))
            self.assertEqual(received,[("/api/ptz/up","Basic "+base64.b64encode(b"test:p@ss:/ word!").decode())])
        finally:server.shutdown();server.server_close();thread.join()
    def test_selection_independent_from_single_view(self):
        app=cctv.App.__new__(cctv.App)
        app.runners=[Mock() for _ in range(4)]
        app.closing=False;app.applying=False;app.selected=0;app.single=False;app.control_seq=0
        app.feedback=Mock();app.update_selection=Mock();app.render=Mock();app.sync_audio=Mock()
        app.select(2)
        self.assertEqual(app.selected,2)
        self.assertFalse(app.single)
        app.render.assert_not_called()
        app.update_selection.assert_called_once()
        app.toggle_single()
        self.assertTrue(app.single)
        app.select(3)
        self.assertEqual(app.selected,3)
        self.assertTrue(app.single)
        app.toggle_single()
        self.assertFalse(app.single)
        app.select(99)
        self.assertEqual(app.selected,3)
    def test_control_failure_response(self):
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.send_response(200);self.end_headers()
                self.wfile.write(b'{"success":false,"error":"Camera rejected command"}')
            def log_message(self,*args):pass
        server=HTTPServer(("127.0.0.1",0),Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with self.assertRaisesRegex(RuntimeError,"Camera rejected"):
                cctv.api_post(server.server_port,self.cam,"light/on")
        finally:server.shutdown();server.server_close();thread.join()
    def test_background_cleanup_detaches_and_terminates_before_player(self):
        runner=cctv.CameraRunner.__new__(cctv.CameraRunner)
        runner.cleanup=None;runner.proc=Mock();runner.proc.poll.return_value=None
        runner.p=1;runner.media=2;runner.vlc=Mock();runner.log=Mock()
        events=[]
        proc=runner.proc;vlc=runner.vlc
        proc.terminate.side_effect=lambda:events.append("terminate")
        vlc.close_player.side_effect=lambda *args:events.append("player")
        runner.stop()
        self.assertIsNone(runner.proc);self.assertIsNone(runner.p)
        runner.cleanup.join(2)
        self.assertFalse(runner.stopping())
        self.assertEqual(events,["terminate","player"])
        vlc.close_player.assert_called_once_with(1,2)
if __name__=="__main__":unittest.main()
