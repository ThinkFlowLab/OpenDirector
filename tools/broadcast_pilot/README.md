# CPU broadcast pilot

Run a local show with one CPU puppet, a producer console and a read-only viewer page.
Start the puppet first. Starting the pilot opens the host session and sends the
opening cue, even with no browsers connected. A producer can advance the rundown
or end the show. During a switch, viewers stop the previous segment immediately.
The next cue is available when the new segment starts playing. Reloading a page
attaches to the current segment.

## Run a show

Use Python 3.11 or newer. From the OpenDirector root on Linux or WSL:

```sh
python3 -m venv /tmp/od-broadcast
. /tmp/od-broadcast/bin/activate
pip install 'aiohttp>=3.10,<4' 'uvicorn[standard]' fastapi numpy pillow scipy httpx pyyaml
git clone https://github.com/tzhouam/live-agent.git /tmp/od-live-agent
git -C /tmp/od-live-agent checkout 5da34726942ea7f7e6b5253dd991e09f96db207e
(cd /tmp/od-live-agent && python -m live_agent.backend.app \
  --generator puppet --puppet-tts synth --llm-url scripted --vlm-url mock \
  --asr-url '' --memory-db '' --host 127.0.0.1 --port 8201)
```

In a second terminal at the OpenDirector root:

```sh
. /tmp/od-broadcast/bin/activate
python tools/broadcast_pilot/server.py \
  --segment 'Open the book discussion' --segment 'Introduce the first reading' --segment 'Close the show'
```

Open the producer URL printed in the terminal. Share the viewer URL with another
browser on the same machine. Use **Enable audio** to hear puppet audio from the current playback position.
The offline voice produces synthetic sounds. Choose **Next segment** to cue the
host or **End show** to close its connection. Restart the pilot for a new show.

The pilot runs separately from the editor and binds to loopback. Each browser
requests a 30-second, single-use ticket from its own origin and redeems it in
the first WebSocket message. Only the private producer link grants control.
The producer key stays in the URL fragment until the console saves it in tab
session storage for refresh. The viewer link contains no credentials.

## Programme connection

The broadcast sends a public JPEG-mode hello to the puppet's `/ws`. It owns
the rundown position and paces complete JPEG and mono PCM16 chunks on one clock.
A joining browser gets the current segment and the offset into the playing
chunk. A slow subscriber moves on to the current chunk without holding up other
subscribers. A rundown advance clears the old segment and waits for the puppet's
stop signal. Requests seen before that signal are retired, including any chunks
that arrive late. Loss of the upstream puts the show offline. Only a new pilot
process starts another host.

The upstream chunk start and end messages describe the pilot programme clock.
Viewer paint timestamps, spoken cue verification, audience questions, recording
and GPU integration belong to follow-up work.

## Verify

Run the local protocol checks from the OpenDirector root:

```sh
python -m unittest discover -s tools/broadcast_pilot -p test_pilot.py -v
```

For the browser check, start a fresh show with at least two segments and set
`PRODUCER_URL` to the private link printed at startup. The check ends the show.

```sh
pip install playwright
playwright install --with-deps chromium
python tools/broadcast_pilot/check_browsers.py
python tools/broadcast_pilot/check_audio.py
```

The check uses independent Chromium clients, verifies that puppet frames advance
after a console refresh and a viewer departure, and compares the host ID and
rundown across clients. The standalone audio check serves a single fixture chunk and verifies
that enabling sound during playback starts audible samples at the live offset.

## 本地试播

按上面的命令先启动 CPU 木偶服务，再启动导播程序。使用终端输出的私有导播链接
进入导播台，将观众链接交给同机的其他浏览器。点击「开启声音」可从当前播放位置开始收听音频。
「下一环节」切换所有观众看到的节目单位置；「结束直播」关闭主播连接。刷新导播台
或关闭一个观众页，其他观众仍可继续观看。每次试播只有一个主播，离线合成音不包含真实语音。
