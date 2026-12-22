import base64, json, tempfile, threading, unittest
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch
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
if __name__=="__main__":unittest.main()
