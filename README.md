# V380 CCTV Wall

An independent fullscreen Windows CCTV viewer for existing V380 cameras that work with [V380 Decoder](https://github.com/PyanSofyan/V380Decoder). It runs the decoder locally; your Windows PC stays powered on, but you can use it normally while the dashboard is hidden.

## Requirements

- Windows 10/11, 64-bit.
- [64-bit Python 3.10+](https://www.python.org/downloads/windows/) with Tcl/Tk and the Python launcher. No pip packages required.
- [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/) (optional, only for the browser tile). The installer downloads the official SDK loader and runtime if needed. Chrome and .NET are not required.
- [VLC 3.x, 64-bit](https://www.videolan.org/vlc/) installed (the desktop app supplies libVLC).
- Extracted [V380Decoder Windows x64 release](https://github.com/PyanSofyan/V380Decoder/releases/latest) supporting the `--enable-api`, `--secure`, `--rtsp-port` and `--http-port` flags. The decoder executable is **not** bundled.
- V380 cameras with supported native LAN streaming on TCP port 8800 or compatible V380 cloud relay streaming. Every camera needs its own Device ID, device username and device password. LAN cameras share a user-supplied list of local IPv4 addresses. Credentials for the online app are not the same.

## Installation and updates (no administrator access needed)

1. Close any existing manually launched decoder and VLC stream.
2. Download this repository as a ZIP and extract it.
3. Double-click **Install.cmd**. It closes any installed v1.0.x or newer dashboard, copies the new files, then opens the new version. No reboot or camera setup is needed when upgrading. Check the version in the header (v1.7.2). The first browser setup needs internet access; if it fails, camera viewing still works. Run **Install-Browser.cmd** to retry the browser setup.
4. In Camera settings, browse to the already-extracted V380Decoder.exe. Leave VLC folder empty if VLC is installed in its usual location.
5. For each camera select **LAN** (same local network) or **Cloud** (remote via internet). Enter its device ID, username and password. Enter the LAN cameras' addresses once in **Shared LAN IP pool**, separated by commas. Old per-camera IP settings are migrated into this list. Leave an unused slot's Device ID and password empty. Click **Save and apply**.
6. Keep **Start automatically at Windows sign-in** checked. Future sign-ins automatically start the wall and configured decoders. It does not set up auto-login or bypass the Windows lock screen.
7. To disable startup, uncheck that option in Settings or run Remove-Startup.cmd.

DHCP reservations are optional but can still prevent a camera from receiving an entirely new address outside your list.

## Local and remote cameras

Starting with v1.3.0, connection mode is configured per camera. Existing saved cameras automatically remain in LAN mode, and your saved credentials are preserved.

- **LAN:** the PC must be able to reach the camera's private IPv4 address. Usually this means the same router or local network, whether wired or wireless.
- **Cloud:** select Cloud in Camera settings. Enter the Device ID, device username and device password; the shared LAN IP pool is ignored. The decoder uses its documented `--source cloud` mode to discover the V380 relay. Both the camera and PC need internet access, even if they are in different buildings. No incoming port forwarding is needed. No IP is included in the cloud command.

You can mix both modes in the same grid. Cloud tiles are marked "Cloud" and get longer connection timeouts. Cloud depends on V380's relay availability, camera firmware and network conditions; latency and data use may be higher than LAN. A camera working in the official V380 app does not guarantee that the independent decoder can stream it remotely. Cloud is opt-in per camera; the dashboard never automatically switches a failing LAN camera to the cloud. Only add cameras you own or have permission to monitor.

## Shared LAN IP pool (v1.5.0)

Enter the full IPv4 addresses of your own LAN cameras in the single **Shared LAN IP pool** field in Camera settings, separated by commas or spaces. Every LAN camera still has its own unique Device ID, username and password; you no longer assign an IP to each camera. Duplicates in the shared list are ignored.

On upgrade, previously configured LAN camera addresses populate this field automatically. The dashboard prefers the last matching address during the current session, tries other supplied addresses if the connection fails, and avoids probing addresses that another camera is currently using. It relies on the decoder's device-ID authentication and does not scan your subnet or try other credentials. A failed attempt on one address does not immediately put the whole camera offline. After trying the available pool, a failed round counts toward the retry policy (2 seconds, 5 seconds, then every 15 minutes). A hung unauthenticated LAN connection is also timed out. **Retry selected camera** starts another round immediately when the camera is not connected.

If DHCP assigns an address that is not in the pool, add that address to the list and save. For example, three cameras can share the list `192.0.2.10, 192.0.2.11, 192.0.2.12` (documentation-only addresses). Only include addresses of cameras you own or have permission to monitor. Cloud cameras do not participate in LAN matching.

## Dual-lens cameras

For a dual-screen V380 camera, select **Video layout → Dual lenses (stacked)** in its Camera settings. The normal **Both** view displays the entire stream; **Top** and **Bottom** in the sidebar crop a vertically combined stream to its respective half. F enlarges the selected view. Diagnostics reports the decoded resolution when available. This works only when the decoder returns a vertically combined image; a camera that sends independent lens channels may expose just one lens through the upstream decoder, which provides a single RTSP /live stream. Hardware support must be verified with the actual device. The 4G camera must be powered, have working mobile data and be accessible over the V380 relay for Cloud mode.

Passwords remain protected by Windows DPAPI on disk. The **Show password** checkbox in Camera settings reveals the current camera password temporarily; it resets when switching to another camera.

## Adjustable views and embedded browser (v1.7.0+)

- **Total view** sets the visible slot count. Choose 4 to show four tiles, then 5 to add another. Selecting an out-of-view camera brings it into the grid without restarting streams. Manual counts are remembered.
- **Open browser** launches an embedded Chromium-based WebView2, starting at YouTube. There is no external Chrome window to drag away, and no tab strip or Chrome title bar. The compact toolbar has back, forward, reload, an address/search field, Go, page zoom −/+, fullscreen and close.
- The browser takes an unused/offline slot, or increases the grid by one. It is numbered like a camera. For example, if opened in the fourth slot, **4** selects the browser and the former camera 4 becomes **5**. Subsequent camera numbers shift until the browser is closed. The browser stays pinned while selecting other cameras, and has a wider column with five or more tiles. Manual view counts include the browser.
- Select the browser number and press **F** or click the top-bar **Full screen [F]** button (v1.7.2); alternatively, click its own F button to enlarge it. The top bar remains visible in browser fullscreen and its button changes to **Back to grid [F]**. Click it, press F again while the wall has focus, or click Grid in the browser toolbar to restore the layout. While typing in the address bar or interacting with the page, use the toolbar button rather than intercepting normal webpage keyboard input.
- **F9** hides the entire wall. Restoring it reapplies native browser visibility and bounds without navigating away from the page. Audio may continue while hidden. The browser is also hidden during Settings/Diagnostics or single-camera view.
- WebView2 uses its own persistent local profile at `%LOCALAPPDATA%\V380CCTV\browser-profile`; the previous Chrome profile is not imported or deleted. You may need to sign into websites again. YouTube and Shorts use the embedded Chromium engine directly, but playback and website sign-in must be tested on the actual Windows PC.
- No extra Python packages, .NET SDK or installed Chrome are needed. If browser setup fails, the camera wall still runs; retry **Install-Browser.cmd** when internet is available.

## Everyday use

- **1–9** (keyboard or numbered on-screen buttons for 1–8): select the corresponding numbered tile (camera or browser) for controls and audio without leaving the grid (an out-of-view camera replaces a camera tile, not the pinned browser). The selected number and camera title are highlighted. Click a tile's title to select it too; a dropdown supports more than eight camera slots.
- **F / Full screen [F]**: toggle between the grid and an enlarged view of the selected tile, camera or browser. Camera controls remain visible for a camera; the top-bar fullscreen toggle remains visible for either tile. Double-click a tile's title to enter single view.
- **Arrow D-pad**: send PTZ commands to the selected camera. Only PTZ-capable cameras move.
- **Spotlight On/Off/Auto**: request the physical light setting on the selected camera. An HTTP success response only means the decoder accepted the request, and does not prove the hardware changed. Support depends on camera firmware.
- **Night vision Color/B&W/Auto**: request the image mode separately. These are not equivalent to spotlight controls, but may help on some cameras.
- **Siren Sound 5s / Stop**: send a five-second alarm request or stop it on the selected camera. Requires a siren-capable decoder build and compatible firmware. Older decoder builds report HTTP 404/405; the dashboard displays the reason instead of pretending the siren sounded.
- **Live audio**: listen to the selected camera or mute it, with a 0–100% playback volume slider. The slider controls PC playback, not the physical camera speaker or siren volume. The other cameras stay muted. Hiding the dashboard mutes all streams, and showing it restores the audio selection. This is playback only, not two-way talk or siren.
- **F9**: global hotkey to minimize CCTV and return to Windows; press again to restore fullscreen. Decoders keep running. The taskbar is also available to restore CCTV if F9 is unavailable.
- **Escape** or **Windows [F9]** also minimizes the wall. The sidebar lists the keyboard shortcuts.
- **Camera settings → Add**: add more camera slots (max 32 UI slots, not a hardware performance guarantee). Remove affects the local configuration only.
- **Exit app** in the header or **Alt+F4** while the wall is active: fully stop the dashboard and its managed decoders. Run **Stop.cmd** to close the installed app from Windows even if it is minimized or unresponsive. It preserves camera settings and startup preferences. To stop automatic startup, use Remove-Startup.cmd separately.

Each decoder receives its own dynamically allocated RTSP/API port. Cameras start in a staggered sequence, and playback waits for the decoder to begin receiving camera data (with a fallback for older decoder logs). If VLC fails, the dashboard first retries only the player up to three times, preserving the decoder session and its controls. Teardown runs in background threads so retries do not block the UI. The dashboard retries crashed processes, playback errors and detected frame stalls. During initial setup, try one camera before filling all four slots.

## Troubleshooting: connecting, live, then decoder exited/retry

Select the affected camera, click **Diagnostics**, wait for the next failure, then click **Copy diagnostics**. Review the output and share the error lines (not private credentials). This shows the decoder's exit code and recent error messages. Disconnected (decoder 0) means the decoder process ended normally, not necessarily that the camera connection was healthy. The status alone does not identify the cause. The dashboard now shows Offline (or a login-related message) with the next check countdown rather than a raw decoder exit code. The first two failed connection rounds are followed by 2- and 5-second retries; after the third failed round, checks occur every 15 minutes until a connection becomes stable. A LAN round checks the available shared IP pool, while a Cloud round makes one relay connection attempt. Select the camera and click **Retry selected camera** to try immediately (for example, after charging it). The raw exit code remains in Diagnostics.

For controls, the button flashes and the sidebar reports whether the decoder accepted the request, failed with an HTTP error, or did not respond. Acceptance is not confirmation of physical movement; compatibility depends on the camera and decoder. If controls do not work, copy Diagnostics after pressing an affected button.

If the diagnostics show successful authentication and a stream login, followed by "VLC playback unavailable", the issue is playback rather than credentials. Version 1.2.1 waits for the stream and retries the video client before restarting the decoder. If a freshly compiled upstream decoder still fails to play, select the previously working v1.0.3 executable in Settings; the new upstream main branch includes streaming changes in addition to siren support.

Check that each Device ID is correct and unique. For LAN, check that the shared IP pool contains the camera's current local IP. For Cloud, confirm the remote camera is online and reachable in the V380 mobile app. Failure to find or connect to the relay may indicate an upstream cloud compatibility or service issue, and not necessarily incorrect credentials. Try viewing this camera alone; temporarily close other apps viewing that same camera. If the native decoder also exits when run manually with identical credentials, the issue may be in the camera/network or decoder rather than this viewer.

## Spotlight and siren compatibility

If spotlight requests say "sent; verify on camera" but nothing changes, try the separate Night vision buttons and check the original V380 mobile app. The upstream HTTP light endpoint can report success without verifying that the physical light changed; this is not a dashboard authentication error.

The upstream decoder's v1.0.3 packaged release does **not** include the siren endpoint. Its newer main-branch source includes it, with testing documented on firmware device version 32 over cloud relay; LAN and device version 31 are not verified. Keep your working decoder executable until you have a compatible newer build. Do not switch to cloud mode just to try a siren.

For advanced users who want to test the newer upstream source locally, install Git and the .NET 10 SDK, then build into a **separate** folder:

```powershell
git clone https://github.com/PyanSofyan/V380Decoder.git V380Decoder-siren
cd V380Decoder-siren
dotnet publish -c Release -r win-x64 --self-contained true -p:PublishSingleFile=true -p:PublishTrimmed=true -o ./publish/win-x64
```

Select the new executable in Camera settings, without deleting the working one. If streaming or controls fail, select your old executable again. Compilation and actual camera compatibility are not guaranteed by this dashboard. See the [upstream README](https://github.com/PyanSofyan/V380Decoder#web-ui--rest-api) for current capabilities.

## Privacy and security

Camera passwords are encrypted in %LOCALAPPDATA%\V380CCTV\settings.json using Windows DPAPI with the current user's key. Never commit that file, decoder logs, device IDs, camera IPs, footage, or private screenshots to GitHub. The decoder accepts credentials on its command line; local users with the necessary process-inspection permissions may still see them. Its console window is hidden. Recent decoder messages are retained in memory with credentials, connection URLs and login tickets filtered; review diagnostics before sharing. No raw decoder log is written to disk.

For Cloud cameras, the decoder contacts V380-operated relay infrastructure; camera stream and connection information may pass through that service. The dashboard connects to the decoder using loopback and enables decoder authentication. The decoder itself may listen on network interfaces, depending on its version. Do not forward its ports on your router; do not allow unsolicited inbound access in Windows Firewall. Only use the software with cameras you own or are authorized to access.

## Implementation and validation

Python/Tkinter supplies the UI and local settings. VLC 3.x is loaded directly via ctypes for embedded rendering, so no pip dependencies are necessary. V380 Decoder handles the proprietary camera protocol and provides RTSP/PTZ/light functionality. See its documentation for camera compatibility.

Run portable unit tests from the source folder with `python -m unittest -v test_cctv.py`. These cover configuration migration, mixed LAN/cloud validation and duplicate Device ID checks, shared IP pool migration, swapped IPs, claim coordination, pool retry rounds, LAN/cloud decoder CLI construction, connection timeouts, unique ports, authenticated control calls, API error responses, siren request ordering, session targeting, selected-camera volume, background teardown, independent selection/fullscreen behavior, adjustable slot counts, numbered/pinned browser views, address validation and mocked native browser visibility, resize and shutdown, staged F9 restoration, offline retry policy, and dual-lens crop calculations. Actual video playback, Windows WebView2 embedding and YouTube/Shorts playback, Windows startup, hotkey registration, and camera PTZ/light behavior require testing on the target Windows PC and camera firmware. This release does not include recording, talk-back, or remote access to the dashboard itself. Cloud mode is incoming remote-camera viewing only.
