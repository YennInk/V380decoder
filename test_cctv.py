import base64, json, queue, tempfile, threading, unittest
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch, Mock
import cctv
import embedded_browser as eb

class Tests(unittest.TestCase):
    def setUp(self):
        self.cam=dict(name="Example",id="12345678",ip="192.0.2.10",username="test",password="p@ss:/ word!",lens_layout="single")
    def test_blank_slots(self):
        self.assertEqual(len(cctv.fresh()["cameras"]),4)
        self.assertFalse(cctv.configured(cctv.blank(1)))
        self.assertEqual(cctv.layout(4),(2,2))
        self.assertEqual(cctv.layout(9),(3,3))
        self.assertEqual(cctv.layout(5),(3,2))
    def test_validate(self):
        self.assertEqual(cctv.validate(self.cam),dict(self.cam,source="lan"))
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
            data["lan_ips"]=[self.cam["ip"]]
            cctv.save_config(data)
            raw=cctv.CONFIG.read_text()
            self.assertNotIn(self.cam["password"],raw)
            self.assertNotIn('"password":',raw)
            expected=dict(data,cameras=[dict(self.cam,source="lan"),*data["cameras"][1:]])
            self.assertEqual(cctv.load_config(),expected)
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
        for r in app.runners:r.enabled=True;r.state="Live"
        app.grid_view=cctv.ViewGrid(4,4);app.browser_full=False;app.browser_focus=False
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
    def test_siren_and_light_endpoints(self):
        received=[]
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                received.append(self.path)
                self.send_response(200);self.end_headers()
            def log_message(self,*args):pass
        server=HTTPServer(("127.0.0.1",0),Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            for action in (cctv.SIREN_ON,cctv.SIREN_OFF,"light/on","image/color","image/bw"):
                self.assertTrue(cctv.api_post(server.server_port,self.cam,action))
            self.assertEqual(received,["/api/siren/on?seconds=5","/api/siren/off","/api/light/on","/api/image/color","/api/image/bw"])
            self.assertIn("no siren API",cctv.control_error(cctv.SIREN_ON,404))
            self.assertIn("stream unavailable",cctv.control_error(cctv.SIREN_OFF,503))
        finally:server.shutdown();server.server_close();thread.join()
    def test_volume_routes_only_to_selected_camera(self):
        app=cctv.App.__new__(cctv.App)
        app.runners=[Mock() for _ in range(3)]
        app.selected=1;app.audio=True;app.hidden=False;app.volume=42;app.audio_btn=Mock()
        app.sync_audio()
        app.runners[0].set_audio.assert_called_once_with(False,42)
        app.runners[1].set_audio.assert_called_once_with(True,42)
        app.runners[2].set_audio.assert_called_once_with(False,42)
        app.hidden=True;app.sync_audio()
        app.runners[1].set_audio.assert_called_with(False,42)
        self.assertEqual(cctv.bounded_volume(200),100)
        self.assertEqual(cctv.bounded_volume(-10),0)
    def test_volume_passed_to_vlc(self):
        r=cctv.CameraRunner.__new__(cctv.CameraRunner)
        r.p=123;r.vlc=Mock()
        r.set_audio(True,37)
        r.vlc.lib.libvlc_audio_set_volume.assert_called_once_with(123,37)
        r.vlc.lib.libvlc_audio_set_mute.assert_called_once_with(123,0)
        r.set_audio(False,37)
        r.vlc.lib.libvlc_audio_set_mute.assert_called_with(123,1)
    def control_runner(self):
        r=cctv.CameraRunner.__new__(cctv.CameraRunner)
        r.cam=self.cam;r.index=0;r.proc=Mock();r.proc.poll.return_value=None
        r.http=18555;r.state="Live";r.owner=Mock()
        r.owner.closing=False;r.owner.applying=False;r.owner.generation=1;r.owner.events=queue.Queue()
        r.control_queue=queue.Queue(maxsize=3);r.control_worker=None;r.control_closed=False;r.log=Mock()
        return r
    def test_siren_stop_order_and_priority(self):
        r=self.control_runner();calls=[];started=threading.Event();release=threading.Event()
        def post(port,cam,action):
            calls.append(action)
            if action==cctv.SIREN_ON:
                started.set()
                if not release.wait(2):raise RuntimeError("test timeout")
            return True
        with patch.object(cctv,"api_post",side_effect=post):
            try:
                self.assertTrue(r.enqueue_control(cctv.SIREN_ON,1,1))
                self.assertTrue(started.wait(2))
                self.assertTrue(r.enqueue_control("light/on",1,2))
                self.assertTrue(r.enqueue_control(cctv.SIREN_OFF,1,3))
                release.set()
                r.owner.events.get(timeout=2);r.owner.events.get(timeout=2)
                self.assertEqual(calls,[cctv.SIREN_ON,cctv.SIREN_OFF])
            finally:
                release.set();r.close_controls();r.control_worker.join(2)
    def test_stale_control_does_not_target_reconnected_decoder(self):
        r=self.control_runner()
        oldproc=r.proc;r.proc=Mock()
        r.control_queue.put(("light/on",1,1,oldproc,r.http))
        r.control_queue.put(None)
        with patch.object(cctv,"api_post") as post:r._run_controls()
        post.assert_not_called()
        self.assertIn("connection changed",r.owner.events.get_nowait()[1][3])
    def test_playback_waits_for_decoder_stream(self):
        r=cctv.CameraRunner.__new__(cctv.CameraRunner)
        r.decoder_started=100;r.stream_ready_at=0;r.cam=self.cam
        self.assertFalse(r.playback_ready(109))
        self.assertTrue(r.playback_ready(115))  # compatibility fallback for older logs
        r.stream_ready_at=107
        self.assertFalse(r.playback_ready(108))
        self.assertTrue(r.playback_ready(109))
    def test_playback_retry_preserves_decoder_session(self):
        r=cctv.CameraRunner.__new__(cctv.CameraRunner)
        r.proc=Mock();r.p=123;r.media=456;r.vlc=Mock();r.playback_failures=0
        r.cleanup=None;r.player_cleanup=None;r.log=Mock();r.status=Mock();r.retry=Mock()
        old=r.proc
        r.retry_player("VLC failure",100)
        r.player_cleanup.join(2)
        self.assertIs(r.proc,old)
        self.assertIsNone(r.p)
        self.assertEqual(r.next_playback,102)
        r.vlc.close_player.assert_called_once_with(123,456)
        r.proc.terminate.assert_not_called();r.retry.assert_not_called()
        self.assertFalse(r.stopping())
        for n in range(3):r.retry_player("VLC failure",200+n)
        r.retry.assert_called_once()
    def test_camera_controls_can_work_while_video_retries(self):
        r=self.control_runner();r.state="Video retry 2s (decoder kept)";r.stream_ready_at=101
        with patch.object(cctv,"api_post",return_value=True) as post:
            try:
                r.enqueue_control(cctv.SIREN_ON,1,1)
                result=r.owner.events.get(timeout=2)
                self.assertTrue(result[1][-1])
                post.assert_called_once_with(r.http,self.cam,cctv.SIREN_ON)
            finally:
                r.close_controls();r.control_worker.join(2)
    def test_cloud_uses_credentials_without_ip(self):
        remote=dict(self.cam,source="cloud",ip="")
        self.assertTrue(cctv.configured(remote))
        self.assertEqual(cctv.validate(remote),remote)
        cmd=cctv.command("C:/V380Decoder.exe",remote,18554,18080)
        self.assertEqual(cmd[cmd.index("--source")+1],"cloud")
        self.assertNotIn("--ip",cmd);self.assertNotIn("--port",cmd)
        self.assertIn("--secure",cmd);self.assertIn("--enable-api",cmd)
        for field in ("--id","--username","--password"):
            self.assertEqual(cmd[cmd.index(field)+1],remote[field[2:]])
        self.assertEqual(cctv.stream_uri(remote,18554),cctv.stream_uri(self.cam,18554))
    def test_lan_default_and_validation(self):
        old=self.cam
        self.assertEqual(cctv.connection_source(old),"lan")
        self.assertTrue(cctv.configured(old))
        cmd=cctv.command("decoder",old,18554,18080)
        self.assertEqual(cmd[cmd.index("--source")+1],"lan")
        self.assertEqual(cmd[cmd.index("--ip")+1],old["ip"])
        with self.assertRaises(ValueError):cctv.validate(dict(old,ip=""))
        with self.assertRaises(ValueError):cctv.validate(dict(old,source="other"))
        with self.assertRaises(ValueError):cctv.validate(dict(old,source="cloud",password=""))
        with self.assertRaises(ValueError):cctv.validate(dict(old,source="cloud",id=""))
        self.assertFalse(cctv.configured(dict(cctv.blank(4),source="cloud")))
    def test_mixed_modes_can_share_remembered_ip_but_not_device_id(self):
        lan=dict(self.cam,source="lan")
        cloud=dict(self.cam,id="87654321",source="cloud")
        second_cloud=dict(self.cam,id="88654321",ip="",source="cloud")
        self.assertEqual(cctv.validate_cameras([lan,cloud,second_cloud]),[lan,cloud,second_cloud])
        with self.assertRaisesRegex(ValueError,"Device ID"):
            cctv.validate_cameras([lan,dict(cloud,id=lan["id"])])
        # Old preferences may collide; the pool claims addresses dynamically.
        self.assertEqual(len(cctv.validate_cameras([lan,dict(cloud,source="lan")])),2)
        self.assertNotIn("--ip",cctv.command("decoder",cloud,1,2))
    def test_cloud_config_roundtrip_and_legacy_defaults(self):
        def mockcrypt(data,decrypt=False):return data[::-1]
        with tempfile.TemporaryDirectory() as d, patch.object(cctv,"CONFIG",Path(d)/"settings.json"), patch.object(cctv,"BASE",Path(d)), patch.object(cctv,"crypt",side_effect=mockcrypt):
            data=cctv.fresh()
            data["cameras"][0]=dict(self.cam,source="cloud",ip="",lens_layout="dual_stacked")
            data["cameras"][1]=dict(self.cam,id="87654321")
            del data["cameras"][1]["lens_layout"]
            del data["lan_ips"]  # upgrade from v1.4 and older
            cctv.save_config(data)
            raw=cctv.CONFIG.read_text()
            self.assertNotIn(self.cam["password"],raw)
            loaded=cctv.load_config()
            self.assertEqual(loaded["cameras"][0],data["cameras"][0])
            self.assertEqual(loaded["cameras"][1],dict(data["cameras"][1],source="lan",lens_layout="single"))
            self.assertEqual(loaded["cameras"][2]["source"],"lan")
            self.assertEqual(loaded["lan_ips"],[self.cam["ip"]])
    def test_cloud_connection_waits_longer(self):
        r=cctv.CameraRunner.__new__(cctv.CameraRunner)
        r.cam=dict(self.cam,source="cloud");r.decoder_started=100;r.stream_ready_at=0
        self.assertFalse(r.playback_ready(115))
        self.assertTrue(r.playback_ready(140))
        r.stream_ready_at=120
        self.assertFalse(r.playback_ready(121))
        self.assertTrue(r.playback_ready(122))
        self.assertGreater(cctv.connection_waits(r.cam)[1],cctv.connection_waits(self.cam)[1])
    def test_retry_policy(self):
        self.assertEqual([cctv.retry_delay(i) for i in range(1,6)],[2,5,900,900,900])
        self.assertEqual(cctv.retry_countdown(900),"15m 00s")
        r=cctv.CameraRunner.__new__(cctv.CameraRunner)
        r.failures=0;r.stop=Mock();r.log=Mock();r.status=Mock();r.label=Mock();r.placeholder=Mock()
        with patch.object(cctv.time,"monotonic",return_value=100):
            for delay in (2,5,900,900):
                r.retry("Camera unavailable")
                self.assertEqual(r.next_attempt,100+delay)
                r.status.assert_called_with("Offline")
            r.enabled=True;r.owner=Mock();r.owner.ready=True;r.proc=None
            self.assertTrue(r.request_retry(100))
            self.assertEqual(r.failures,0)
            self.assertEqual(r.next_attempt,100)
    def test_exit_code_diagnostic_not_tile(self):
        r=cctv.CameraRunner.__new__(cctv.CameraRunner)
        r.enabled=True;r.owner=Mock();r.stopping=Mock(return_value=False)
        r.proc=Mock();r.proc.poll.return_value=0;r.proc.returncode=0
        r.log=Mock();r.retry=Mock();r.auth_error=""
        r.tick(0)
        r.log.assert_called_with("Decoder process ended (exit code 0).")
        r.retry.assert_called_once_with("Camera unavailable")
    def test_lens_geometry(self):
        self.assertEqual(cctv.crop_geometry("top",1920,2160),b"1920x1080+0+0")
        self.assertEqual(cctv.crop_geometry("bottom",1920,2160),b"1920x1080+0+1080")
        self.assertIsNone(cctv.crop_geometry("both",1920,2160))
        with self.assertRaises(ValueError):cctv.crop_geometry("top",1920,1080)
        with self.assertRaises(ValueError):cctv.validate(dict(self.cam,lens_layout="invalid"))
        self.assertEqual(cctv.validate(dict(self.cam,lens_layout="dual_stacked"))["lens_layout"],"dual_stacked")
    def test_lens_applies_crop_and_restores_full_stream(self):
        r=cctv.CameraRunner.__new__(cctv.CameraRunner)
        r.cam=dict(self.cam,lens_layout="dual_stacked");r.p=123;r.vlc=Mock()
        r.vlc.has_crop_support=True;r.raw_size=(1920,2160)
        r.lens_view="bottom";r.applied_lens=None;r.log=Mock()
        self.assertEqual(r.apply_lens_view(),"")
        r.vlc.lib.libvlc_video_set_crop_geometry.assert_called_with(123,b"1920x1080+0+1080")
        r.lens_view="both";self.assertEqual(r.apply_lens_view(),"")
        r.vlc.lib.libvlc_video_set_crop_geometry.assert_called_with(123,None)
        r.raw_size=(1920,1080);r.lens_view="top"
        self.assertIn("non-stacked",r.apply_lens_view())
        self.assertEqual(r.lens_view,"both")
    def test_f9_restore_single_press_and_stale_callback(self):
        app=cctv.App.__new__(cctv.App)
        app.root=Mock();app.root.state.return_value="normal"
        app.hidden=False;app.closing=False;app.dialog=None;app.window_generation=0;app.minimizing=False
        app.sync_audio=Mock();app.browser_dock=Mock()
        app.toggle()
        self.assertTrue(app.hidden)
        app.browser_dock.hide.assert_called_once()
        app.root.iconify.assert_called_once()
        app.root.state.return_value="iconic"
        app.toggle()
        self.assertFalse(app.hidden)
        app.root.deiconify.assert_called_once()
        app.root.state.assert_called_with("normal")
        restore=app.root.after.call_args.args[1]
        app.root.state.return_value="normal"
        restore()
        app.root.attributes.assert_any_call("-fullscreen",True)
        release=app.root.after.call_args.args[1];release()
        app.root.attributes.assert_called_with("-topmost",False)
        app.toggle()
        app.root.attributes.reset_mock()
        restore()  # A pending callback must not restore a newly minimized wall.
        app.root.attributes.assert_not_called()
    def test_pool_validation_and_migration(self):
        a,b="192.0.2.11","192.0.2.12"
        self.assertEqual(cctv.parse_lan_ips(f"{a}, {b}\n{a}"),[a,b])
        for bad in ("192.0.2.0/24","192.0.2.11-12","not-an-ip","127.0.0.1","224.0.0.1"):
            with self.assertRaises(ValueError):cctv.parse_lan_ips(bad)
        cam=dict(self.cam,ip="")
        self.assertTrue(cctv.configured(cam,[a,b]))
        self.assertEqual(cctv.validate_cameras([cam],[a,b])[0]["ip"],"")
        with self.assertRaisesRegex(ValueError,"shared LAN IP pool"):
            cctv.validate_cameras([cam],[])
        self.assertEqual(cctv.validate_cameras([self.cam],[a,b])[0]["ip"],"")
        self.assertTrue(cctv.configured(dict(cam,source="cloud"),[]))
        self.assertEqual(cctv.legacy_lan_ips([self.cam,dict(self.cam,ip=b,source="cloud")]),[self.cam["ip"]])
        self.assertNotIn(b,cctv.sanitize_decoder_line("Connecting "+b,self.cam,[a,b]))
    def pool_runner(self,pool,cam,index):
        r=cctv.CameraRunner.__new__(cctv.CameraRunner)
        r.pool=pool;r.cam=cam;r.index=index;r.enabled=True;r.owner=Mock()
        r.owner.ready=True;r.owner.data={"decoder":"decoder.exe"};r.owner.lan_pool=pool
        r.proc=r.p=r.media=None;r.active_ip="";r.last_good_ip=cam.get("ip","")
        r.tried_ips=set();r.ip_confirmed=False;r.auth_ok=False;r.auth_error=""
        r.round_reason="";r.offline_reason="";r.failures=0;r.next_attempt=0
        r.stopping=Mock(return_value=False);r.log=Mock();r.status=Mock()
        r.show_retry_countdown=Mock()
        def stop():r.proc=r.p=r.media=None
        r.stop=Mock(side_effect=stop)
        return r
    def test_swapped_lan_ips_reconnect_without_changing_camera_ids(self):
        a,b="192.0.2.11","192.0.2.12"
        pool=cctv.LanPool([a,b])
        r1=self.pool_runner(pool,dict(self.cam,ip=a),0)
        r2=self.pool_runner(pool,dict(self.cam,ip=b,id="87654321"),1)
        def popen(*args,**kwargs):
            proc=Mock();proc.poll.return_value=None;proc.returncode=0;return proc
        with patch.object(cctv.subprocess,"Popen",side_effect=popen) as start, patch.object(cctv.subprocess,"CREATE_NO_WINDOW",0,create=True), patch.object(cctv.threading,"Thread"),patch.object(cctv.time,"monotonic",return_value=101):
            r1.tick(100);r2.tick(100)
            self.assertEqual([r1.active_ip,r2.active_ip],[a,b])
            for r in (r1,r2):
                r.proc.poll.return_value=0;r.auth_error="Check device login";r.tick(101)
                self.assertEqual(r.failures,0)  # individual IP failures aren't counted
                r.status.assert_called_with("Trying next LAN IP")
            r1.tick(102)  # b still has r2's lease until its teardown is done
            self.assertEqual(start.call_count,2)
            r2.tick(102);r1.tick(103)
            self.assertEqual([r1.active_ip,r2.active_ip],[b,a])
            cmds=[call.args[0] for call in start.call_args_list]
            self.assertEqual([(cmd[cmd.index("--id")+1],cmd[cmd.index("--ip")+1]) for cmd in cmds],
                             [(r1.cam["id"],a),(r2.cam["id"],b),(r2.cam["id"],a),(r1.cam["id"],b)])
            r1.auth_ok=r2.auth_ok=True
            r1.tick(104);r2.tick(104)
            self.assertTrue(r1.ip_confirmed);self.assertTrue(r2.ip_confirmed)
            self.assertEqual([r1.last_good_ip,r2.last_good_ip],[b,a])
            other=self.pool_runner(pool,dict(self.cam,ip=a,id="99999999"),2)
            self.assertEqual(pool.claim(other),("",False))  # skip live matches
            self.assertEqual(r1.cam["ip"],a)  # saved settings not accidentally modified
    def test_pool_checks_all_candidates_then_backs_off(self):
        a,b,c="192.0.2.11","192.0.2.12","192.0.2.13"
        pool=cctv.LanPool([a,b,c]);r=self.pool_runner(pool,dict(self.cam,ip=a),0)
        with patch.object(cctv.time,"monotonic",return_value=100):
            for n,delay in enumerate((2,5,900,900),1):
                for ip in (a,b,c):
                    r.active_ip,waiting=pool.claim(r)
                    self.assertEqual(r.active_ip,ip);self.assertFalse(waiting)
                    r.tried_ips.add(ip)
                    r.retry("Check device login")
                    pool.release(r)
                    if ip!=c:self.assertEqual(r.failures,min(n-1,3))
                self.assertEqual(r.failures,min(n,3))
                self.assertEqual(r.next_attempt,100+delay)
                self.assertEqual(r.tried_ips,set())
                r.status.assert_called_with("Offline (LAN pool)")
        self.assertTrue(r.request_retry(101))
        self.assertEqual(r.failures,0);self.assertEqual(r.next_attempt,101)
    def test_hung_lan_probe_rotates(self):
        pool=cctv.LanPool(["192.0.2.11","192.0.2.12"])
        r=self.pool_runner(pool,dict(self.cam,ip="192.0.2.11"),0)
        r.active_ip,_=pool.claim(r);r.tried_ips.add(r.active_ip)
        r.proc=Mock();r.proc.poll.return_value=None;r.stream_ready_at=0;r.decoder_started=0
        with patch.object(cctv.time,"monotonic",return_value=31):r.tick(31)
        r.stop.assert_called_once();self.assertEqual(r.failures,0)
        r.status.assert_called_with("Trying next LAN IP")
    def test_grid_view_count_and_hidden_selection(self):
        g=cctv.ViewGrid(5,4)
        self.assertEqual(g.slots,[0,1,2,3])
        self.assertTrue(g.select(4))
        self.assertEqual(g.slots,[0,1,2,4])
        self.assertFalse(g.select(1))
        g.resize(5)
        self.assertEqual(g.slots,[0,1,2,3,4])
    def test_browser_replaces_offline_or_empty_pins_and_restores(self):
        B=cctv.BROWSER_TILE
        g=cctv.ViewGrid(5,4);g.open_browser({1})
        self.assertEqual(g.slots,[0,B,2,3])
        g.select(4);self.assertEqual(g.slots,[0,B,2,4])
        g.select(1);self.assertEqual(g.slots,[0,B,2,1])
        g.close_browser();self.assertEqual(g.slots,[0,3,2,1])
        g=cctv.ViewGrid(2,4);g.open_browser()
        self.assertEqual(g.slots,[0,1,B,None])
        g.close_browser();self.assertEqual(g.slots,[0,1,None,None])
    def test_browser_expands_full_grid_then_user_can_resize(self):
        B=cctv.BROWSER_TILE
        g=cctv.ViewGrid(5,4);g.open_browser()
        self.assertEqual(g.slots,[0,1,2,B,3])
        self.assertTrue(g.auto_added)
        g.select(4)
        self.assertEqual(g.slots,[0,1,2,B,4])
        g.close_browser();self.assertEqual(g.slots,[0,1,2,4])
        g.open_browser();g.resize(4)
        self.assertEqual(g.slots,[0,1,2,B])
        g.select(4);self.assertEqual(g.slots,[0,1,4,B])
        g.resize(1);self.assertEqual(g.slots,[B])
        g.select(4);self.assertEqual(g.slots,[B,4])
    def test_browser_dominant_layout_no_overlap(self):
        B=cctv.BROWSER_TILE
        for count in range(1,34):
            slots=list(range(count-1))+[B]
            cols,rows,cells=cctv.grid_cells(slots)
            used=set()
            self.assertEqual(len(cells),count)
            for i,r,c,rs,cs in cells:
                self.assertLessEqual(r+rs,len(rows));self.assertLessEqual(c+cs,len(cols))
                for y in range(r,r+rs):
                    for x in range(c,c+cs):
                        self.assertNotIn((y,x),used);used.add((y,x))
            if count>=5:self.assertEqual(cols[0]*2,sum(cols))
    def test_browser_address_and_search(self):
        self.assertEqual(eb.browser_url(""),eb.HOME)
        self.assertEqual(eb.browser_url("youtube.com/shorts/test"),"https://youtube.com/shorts/test")
        self.assertEqual(eb.browser_url("http://192.0.2.10:8000"),"http://192.0.2.10:8000")
        self.assertEqual(eb.browser_url("search video"),"https://www.google.com/search?q=search+video")
        for url in ("file:///C:/test","javascript:alert(1)","chrome://settings","data:text/html,test"):
            with self.assertRaises(ValueError):eb.browser_url(url)
    def test_browser_number_shifts_camera_and_restores(self):
        app=cctv.App.__new__(cctv.App);app.grid_view=cctv.ViewGrid(5,4)
        app.select=Mock();app.focus_browser=Mock()
        app.grid_view.open_browser()
        self.assertEqual(app.numbered_items(),[0,1,2,cctv.BROWSER_TILE,3,4])
        app.select_number(3);app.focus_browser.assert_called_once()
        app.select_number(4);app.select.assert_called_once_with(3)
        app.grid_view.close_browser();self.assertEqual(app.numbered_items(),list(range(5)))
        app.select_number(3);app.select.assert_called_with(3)
    def test_browser_fullscreen_key_dispatch(self):
        app=cctv.App.__new__(cctv.App)
        app.grid_view=cctv.ViewGrid(4,4);app.browser_full=False;app.browser_focus=False
        app.toggle_single=Mock();app.toggle_browser_full=Mock()
        app.fullscreen_key();app.toggle_single.assert_called_once()
        app.grid_view.open_browser();app.browser_focus=True
        app.fullscreen_key();app.toggle_browser_full.assert_called_once()
    def test_header_fullscreen_button_remains_available_for_browser(self):
        app=cctv.App.__new__(cctv.App)
        app.root=Mock();app.volume=65
        app.runners=[Mock() for _ in range(4)]
        for i,r in enumerate(app.runners):
            r.enabled=True;r.state="Live";r.cam={"name":f"Camera {i+1}"}
        app.grid_view=cctv.ViewGrid(4,4);app.grid_view.open_browser()
        app.closing=False;app.applying=False;app.selected=2;app.single=False;app.control_seq=0
        app.browser_focus=False;app.browser_full=False
        app.empty_tiles=[];app.browser_dock=Mock();app.num=[];app.more=None
        app.update_lens_buttons=Mock();app.sync_audio=Mock()
        def fake_button(parent,**options):
            button=Mock(master=parent)
            button.invoke.side_effect=options["command"]
            return button
        # Exercise the real build, selection and render callbacks without a display.
        with patch.object(cctv,"tk") as tk,patch.object(cctv,"ttk"):
            tk.Button.side_effect=fake_button
            tk.Frame.side_effect=lambda parent,**options:Mock(master=parent)
            app.build()
            header=tk.Frame.call_args_list[0].args[0]
            # The fullscreen button shares the header with Open browser, not sidebar.
            self.assertIs(header,app.root)
            self.assertIs(app.grid_btn.master,app.browser_btn.master)
            self.assertIs(app.grid_btn.master.master,app.root)
            self.assertIsNot(app.grid_btn.master,app.side)
            app.select_number(3) # browser is 4, previously selected camera is 3
            app.grid_btn.invoke()
            self.assertTrue(app.browser_full);self.assertFalse(app.single)
            self.assertEqual(app.selected,2)
            app.side.pack_forget.assert_called_once()
            app.grid_btn.configure.assert_called_with(text="Back to grid  [F]",bg=cctv.ACCENT)
            app.grid_btn.pack_forget.assert_not_called()
            app.grid_btn.master.pack_forget.assert_not_called()
            app.side.winfo_manager.return_value=""
            app.grid_btn.invoke()
            self.assertFalse(app.browser_full);self.assertTrue(app.browser_focus)
            app.grid_btn.configure.assert_called_with(text="Full screen  [F]",bg="#303a46")
            app.side.pack.assert_called_with(side="right",fill="y",padx=(4,0),before=app.area)
            app.select_number(4) # former camera 4 is now number 5
            app.grid_btn.invoke()
            self.assertTrue(app.single);self.assertFalse(app.browser_full)
            self.assertEqual(app.selected,3)
            app.grid_btn.invoke()
            self.assertFalse(app.single);self.assertFalse(app.browser_full)
    def test_camera_key_preserves_browser_slot(self):
        app=cctv.App.__new__(cctv.App)
        app.runners=[Mock() for _ in range(5)]
        for r in app.runners:r.enabled=True;r.state="Live"
        app.grid_view=cctv.ViewGrid(5,4);app.grid_view.open_browser({3})
        app.closing=False;app.applying=False;app.selected=0;app.single=False;app.control_seq=0
        app.browser_full=False;app.browser_focus=True
        app.feedback=Mock();app.update_selection=Mock();app.render=Mock();app.sync_audio=Mock()
        app.select(4)
        self.assertEqual(app.grid_view.slots,[0,1,4,cctv.BROWSER_TILE])
        self.assertEqual(app.selected,4);self.assertFalse(app.browser_focus)
        app.render.assert_called_once()
    def test_auto_added_browser_absorbs_newly_offline_slot(self):
        B=cctv.BROWSER_TILE
        g=cctv.ViewGrid(4,4);g.open_browser()
        self.assertEqual(g.slots,[0,1,2,B,3])
        self.assertTrue(g.absorb_unused({1}))
        self.assertEqual(g.slots,[0,B,2,3])
        g.close_browser();self.assertEqual(g.slots,[0,1,2,3])
        g.open_browser();g.resize(5)
        self.assertFalse(g.absorb_unused({1})) # explicit size remains
    def test_embedded_browser_native_bounds_and_restore(self):
        d=eb.EmbeddedBrowser(Path("example"));d.active=True;d.controller=123
        root=Mock();host=Mock();host.winfo_ismapped.return_value=True
        host.winfo_rootx.return_value=20;host.winfo_rooty.return_value=50
        host.winfo_width.return_value=640;host.winfo_height.return_value=360
        with patch.object(eb,"call",return_value=0) as native:
            self.assertEqual(d.sync(root,host,True),"visible")
            bounds=next(c.args[3] for c in native.call_args_list if c.args[1]==eb.CTRL_BOUNDS)
            self.assertEqual((bounds.left,bounds.top,bounds.right,bounds.bottom),(0,0,640,360))
            self.assertEqual(d.sync(root,host,False),"hidden")
            native.assert_called_with(123,eb.CTRL_VISIBLE,(eb.BOOL,),0)
            d.invalidate();native.reset_mock()
            self.assertEqual(d.sync(root,host,True),"visible")
            native.assert_called_with(123,eb.CTRL_VISIBLE,(eb.BOOL,),1)
            self.assertTrue(any(c.args[1]==eb.CTRL_NOTIFY_PARENT for c in native.call_args_list))
    def test_embedded_browser_closes_only_owned_controller(self):
        d=eb.EmbeddedBrowser(Path("example"));d.active=True
        d.controller=123;d.webview=456;d.environment=789
        d.tokens=[(eb.WEB_REMOVE_SOURCE,42)]
        with patch.object(eb,"call",return_value=0) as native:
            d.close()
            native.assert_any_call(456,eb.WEB_REMOVE_SOURCE,(eb.TOKEN,),42)
            native.assert_any_call(123,eb.CTRL_CLOSE)
            for pointer in (123,456,789):native.assert_any_call(pointer,2,result=eb.U32)
        self.assertFalse(d.active);self.assertIsNone(d.controller)
    def test_view_preference_does_not_touch_camera_settings(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d);config=base/"settings.json";config.write_text("preserve me")
            with patch.object(cctv,"BASE",base),patch.object(cctv,"VIEW_CONFIG",base/"view.json"),patch.object(cctv,"CONFIG",config):
                self.assertEqual(cctv.load_view_preference(4),4)
                cctv.save_view_preference(5)
                self.assertEqual(cctv.load_view_preference(),5)
                self.assertEqual(config.read_text(),"preserve me")
if __name__=="__main__":unittest.main()
