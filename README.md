# iPad Display

Use an iPad as an extended monitor for a Windows 11 laptop from **Mobile Safari only**: no native iOS app, no Mac, no Xcode.

The Windows host captures a virtual display, encodes it with Intel QuickSync H.264, and streams it over a binary WebSocket. Safari decodes it with WebCodecs onto a canvas. Touch input is sent back and injected as mouse events.

```
Virtual display (IDD) -> ddagrab (DXGI) -> h264_qsv -> WebSocket -> Safari VideoDecoder -> <canvas>
                                                                     touch events -> SendInput-style mouse
```

## Important: transport

`usbmuxd` / `iproxy` only forward ports from the PC **to** the iOS device, and Safari cannot listen on a socket, so a pure-USB tunnel into a Safari client is not possible. This project therefore runs over any local IP link between the iPad and the PC, for example the **Windows Mobile Hotspot with no internet**.

WebCodecs (`VideoDecoder`) and Wake Lock require a **secure context**, so the page must be served over **trusted HTTPS** (or from `localhost`).

## Requirements

- Windows 11 PC with Intel QuickSync (a CPU fallback is included)
- Python 3.9+ and `pip install -r requirements.txt`
- FFmpeg (a recent build with the `ddagrab` filter and `h264_qsv`) on your `PATH`
- A virtual display driver, e.g. [Virtual-Display-Driver](https://github.com/VirtualDrivers/Virtual-Display-Driver), with a custom mode matching your iPad (e.g. 2360x1640 @ 60 Hz)
- An iPad with Safari (WebCodecs requires iPadOS 16.4+)
- [mkcert](https://github.com/FiloSottile/mkcert) for a locally trusted certificate

## Setup

1. **Virtual display:** install the driver, add the mode, then `Win + P` -> **Extend**. Note the display's left/top position in Display Settings.
2. **Network:** turn on Windows Mobile Hotspot and join it from the iPad. The PC is usually `192.168.137.1`.
3. **Certificate:**
   ```
   mkcert -install
   mkcert -cert-file cert.pem -key-file key.pem 192.168.137.1
   ```
   Install the mkcert root CA (`mkcert -CAROOT`) on the iPad as a profile, then enable it under *Settings -> General -> About -> Certificate Trust Settings*.
4. **Run the host:**
   ```
   python host.py --output 1 --mon-x 1920 --mon-y 0 --width 2360 --height 1640 --cert cert.pem --key key.pem
   ```
5. On the iPad open `https://192.168.137.1:8080`, tap **Add to Home Screen** for fullscreen, then tap **Start**.

## Options

| Flag | Default | Description |
|---|---|---|
| `--output` | `1` | DXGI output index of the virtual display (try 0, 1, 2) |
| `--mon-x`, `--mon-y` | `0` | Virtual display's top-left position on the Windows desktop (for touch mapping) |
| `--width`, `--height` | `2360x1640` | Virtual display resolution |
| `--fps` | `60` | Capture frame rate |
| `--bitrate` | `25` | Video bitrate in Mbps |
| `--port` | `8080` | Server port |
| `--cert`, `--key` | none | HTTPS certificate and key |
| `--sw` | off | Use libx264 (zerolatency) instead of QuickSync |

## Touch controls

- One finger: move / click / drag
- Two fingers: scroll

## Troubleshooting

- **Black screen / ffmpeg exits:** try other `--output` values, or run with `--sw` to rule out QSV issues.
- **"WebCodecs needs a secure context":** the page isn't on trusted HTTPS; recheck the certificate trust step.
- **Blurry text:** make sure the virtual display runs at the iPad's native resolution and the stream width/height match.
- **Latency creeping up:** lower `--bitrate`; the host already drops frames and resyncs on the next keyframe when the client falls behind.

## Notes

Not tested on every hardware combination. Safari's handling of Annex B H.264 in WebCodecs is the most likely compatibility issue; if the decoder errors, the stream needs to be converted to AVCC with a `description`.

## License

MIT (add a `LICENSE` file).
