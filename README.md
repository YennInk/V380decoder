# V380 CCTV Wall

An independent fullscreen Windows CCTV viewer for existing V380 cameras that work with [V380 Decoder](https://github.com/PyanSofyan/V380Decoder). It runs the decoder locally; your Windows PC stays powered on, but you can use it normally while the dashboard is hidden.

## Requirements

- Windows 10/11, 64-bit.
- [64-bit Python 3.10+](https://www.python.org/downloads/windows/) with Tcl/Tk and the Python launcher. No pip packages required.
- [VLC 3.x, 64-bit](https://www.videolan.org/vlc/) installed (the desktop app supplies libVLC).
- Extracted [V380Decoder Windows x64 release](https://github.com/PyanSofyan/V380Decoder/releases/latest) supporting the `--enable-api`, `--secure`, `--rtsp-port` and `--http-port` flags. The decoder executable is **not** bundled.
- Cameras with working V380 native LAN streams on TCP port 8800. Every camera needs its own device ID, local IPv4 address, device username and device password. Credentials for the online app are not the same.

## Installation and updates (no administrator access needed)

1. Close any existing manually launched decoder and VLC stream.
2. Download this repository as a ZIP and extract it.
3. Double-click **Install.cmd**. It closes any installed v1.0.x or newer dashboard, copies the new files, then opens the new version. No reboot or camera setup is needed when upgrading. Check the version in the header (v1.2.1).
4. In Camera settings, browse to the already-extracted V380Decoder.exe. Leave VLC folder empty if VLC is installed in its usual location.
5. Enter the individual device credentials and local IP of each of the four cameras. Leave any unused slot's Device ID and IP empty. Click **Save and apply**.
6. Keep **Start automatically at Windows sign-in** checked. Future sign-ins automatically start the wall and configured decoders. It does not set up auto-login or bypass the Windows lock screen.
7. To disable startup, uncheck that option in Settings or run Remove-Startup.cmd.

Assign DHCP reservations in your router for the cameras if possible, so they retain their local IP addresses.

## Everyday use

- **1–9** (keyboard or numbered on-screen buttons for 1–8): select the corresponding camera for controls and audio without leaving the grid. The selected number and camera title are highlighted. Click a tile's title to select it too; a dropdown supports more than eight camera slots.
- **F11 / Single camera**: toggle between the grid and an enlarged view of the selected camera. Controls remain visible. Double-click a tile's title to enter single view.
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

Select the affected camera, click **Diagnostics**, wait for the next failure, then click **Copy diagnostics**. Review the output and share the error lines (not private credentials). This shows the decoder's exit code and recent error messages. Disconnected (decoder 0) means the decoder process ended normally, not necessarily that the camera connection was healthy. The status alone does not identify the cause. The retry delay increases for repeated short-lived connections, up to 30 seconds.

For controls, the button flashes and the sidebar reports whether the decoder accepted the request, failed with an HTTP error, or did not respond. Acceptance is not confirmation of physical movement; compatibility depends on the camera and decoder. If controls do not work, copy Diagnostics after pressing an affected button.

If the diagnostics show successful authentication and a stream login, followed by "VLC playback unavailable", the issue is playback rather than credentials. Version 1.2.1 waits for the stream and retries the video client before restarting the decoder. If a freshly compiled upstream decoder still fails to play, select the previously working v1.0.3 executable in Settings; the new upstream main branch includes streaming changes in addition to siren support.

Check that the camera's IP and ID are unique and current. Try viewing this camera alone; temporarily close other apps viewing that same camera. If the native decoder also exits when run manually with identical credentials, the issue may be in the camera/network or decoder rather than this viewer.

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

The dashboard connects to the decoder using loopback and enables decoder authentication. The decoder itself may listen on network interfaces, depending on its version. Do not forward its ports on your router; do not allow unsolicited inbound access in Windows Firewall. Only use the software with cameras you own or are authorized to access.

## Implementation and validation

Python/Tkinter supplies the UI and local settings. VLC 3.x is loaded directly via ctypes for embedded rendering, so no pip dependencies are necessary. V380 Decoder handles the proprietary camera protocol and provides RTSP/PTZ/light functionality. See its documentation for camera compatibility.

Run portable unit tests from the source folder with `python -m unittest -v test_cctv.py`. These cover configuration, decoder CLI construction, unique ports, authenticated control calls, API error responses, siren request ordering, session targeting, selected-camera volume, background teardown, independent selection/fullscreen behavior and layout calculations. Actual video playback, Windows startup, hotkey registration, and camera PTZ/light behavior require testing on the target Windows PC and camera firmware. This release does not include recording, talk-back, or remote access.
