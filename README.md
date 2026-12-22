# V380 CCTV Wall

An independent fullscreen Windows CCTV viewer for existing V380 cameras that work with [V380 Decoder](https://github.com/PyanSofyan/V380Decoder). It runs the decoder locally; your Windows PC stays powered on, but you can use it normally while the dashboard is hidden.

## Requirements

- Windows 10/11, 64-bit.
- [64-bit Python 3.10+](https://www.python.org/downloads/windows/) with Tcl/Tk and the Python launcher. No pip packages required.
- [VLC 3.x, 64-bit](https://www.videolan.org/vlc/) installed (the desktop app supplies libVLC).
- Extracted [V380Decoder Windows x64 release](https://github.com/PyanSofyan/V380Decoder/releases/latest) supporting the `--enable-api`, `--secure`, `--rtsp-port` and `--http-port` flags. The decoder executable is **not** bundled.
- Cameras with working V380 native LAN streams on TCP port 8800. Every camera needs its own device ID, local IPv4 address, device username and device password. Credentials for the online app are not the same.

## Installation (no administrator access needed)

1. Close any existing manually launched decoder and VLC stream.
2. Download this repository as a ZIP and extract it.
3. Double-click **Install.cmd**. The app is copied to a stable location under your Windows user profile and launched.
4. In Camera settings, browse to the already-extracted V380Decoder.exe. Leave VLC folder empty if VLC is installed in its usual location.
5. Enter the individual device credentials and local IP of each of the four cameras. Leave any unused slot's Device ID and IP empty. Click **Save and apply**.
6. Keep **Start automatically at Windows sign-in** checked. Future sign-ins automatically start the wall and configured decoders. It does not set up auto-login or bypass the Windows lock screen.
7. To disable startup, uncheck that option in Settings or run Remove-Startup.cmd.

Assign DHCP reservations in your router for the cameras if possible, so they retain their local IP addresses.

## Everyday use

- **1, 2, 3, 4** (on-screen buttons): select a camera and enlarge it to occupy the entire video area. The controls stay at the side.
- **All cameras**: restore the grid. Click a tile's title to select it without leaving the grid.
- **Arrow D-pad**: send PTZ commands to the selected camera. Only PTZ-capable cameras move.
- **Light On/Off/Auto**: request light mode on the selected camera. Support depends on camera firmware.
- **Audio**: listen to the selected camera or mute it. The other cameras stay muted. Hiding the dashboard mutes all streams, and showing it restores the audio selection. This is playback only, not two-way talk or siren.
- **Ctrl+Alt+C**: global hotkey to hide the entire dashboard and return to regular Windows; press again to restore fullscreen. Decoders and stream sessions remain running. If another program has already registered the hotkey, the Windows mode button minimizes the dashboard to the taskbar instead.
- **Escape** or **Windows mode** also hides the wall.
- **Camera settings → Add**: add more camera slots (max 32 UI slots, not a hardware performance guarantee). Remove affects the local configuration only.
- **Exit**: stop all managed decoder processes and close the app.

Each decoder receives its own dynamically allocated RTSP/API port. The dashboard retries crashed processes, playback errors and detected frame stalls. During initial setup, try one camera before filling all four slots.

## Troubleshooting: connecting, live, then decoder exited/retry

Select the affected camera, click **Diagnostics**, wait for the next failure, then click **Copy diagnostics**. Review the output and share the error lines (not private credentials). This shows the decoder's exit code and recent error messages. The retry delay increases for repeated short-lived connections, up to 30 seconds.

Check that the camera's IP and ID are unique and current. Try viewing this camera alone; temporarily close other apps viewing that same camera. If the native decoder also exits when run manually with identical credentials, the issue may be in the camera/network or decoder rather than this viewer.

## Privacy and security

Camera passwords are encrypted in %LOCALAPPDATA%\V380CCTV\settings.json using Windows DPAPI with the current user's key. Never commit that file, decoder logs, device IDs, camera IPs, footage, or private screenshots to GitHub. The decoder accepts credentials on its command line; local users with the necessary process-inspection permissions may still see them. Its console window is hidden. Recent decoder messages are retained in memory with credentials, connection URLs and login tickets filtered; review diagnostics before sharing. No raw decoder log is written to disk.

The dashboard connects to the decoder using loopback and enables decoder authentication. The decoder itself may listen on network interfaces, depending on its version. Do not forward its ports on your router; do not allow unsolicited inbound access in Windows Firewall. Only use the software with cameras you own or are authorized to access.

## Implementation and validation

Python/Tkinter supplies the UI and local settings. VLC 3.x is loaded directly via ctypes for embedded rendering, so no pip dependencies are necessary. V380 Decoder handles the proprietary camera protocol and provides RTSP/PTZ/light functionality. See its documentation for camera compatibility.

Run portable unit tests from the source folder with `python -m unittest -v test_cctv.py`. These cover configuration, decoder CLI construction, unique ports, authenticated control calls and layout calculations. Actual video playback, Windows startup, hotkey registration, and camera PTZ/light behavior require testing on the target Windows PC and camera firmware. This release does not include recording, talk-back, or remote access.
