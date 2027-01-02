const el = id => document.getElementById(id);
const zh = navigator.language.toLowerCase().startsWith("zh");
document.documentElement.lang = zh ? "zh-CN" : "en-US";
const t = (en, cn) => zh ? cn : en;
const producer = location.pathname === "/producer";
const states = {
  connecting: t("Connecting", "连接中"), live: t("On air", "直播中"),
  offline: t("Host offline", "主播已离线"), ended: t("Show ended", "直播已结束"),
};
el("title").textContent = producer ? t("Producer console", "导播台") : t("Programme feed", "节目直播");
el("next").textContent = t("Next segment", "下一环节");
el("end").textContent = t("End show", "结束直播");
el("viewer").textContent = t("Open viewer", "打开观众页");
el("sound").textContent = t("Enable audio", "开启声音");
el("screen").setAttribute("aria-label", t("Live puppet", "实时木偶"));
el("controls").hidden = !producer;
el("status").textContent = states.connecting;

let audio, pendingAudio, source, animation, sequence = 0, incoming, socket, position;
function stopPlayback() {
  sequence++;
  pendingAudio = null;
  cancelAnimationFrame(animation);
  if (source) { source.stop(); source = null; }
}
el("sound").onclick = async () => {
  audio ??= new AudioContext();
  await audio.resume();
  startAudio();
  el("sound").hidden = true;
};

function startAudio() {
  if (audio?.state !== "running" || !pendingAudio) return;
  const {header, pcm, elapsed} = pendingAudio;
  pendingAudio = null;
  if (pcm.byteLength < 2) return;
  const samples = new Int16Array(pcm);
  const buffer = audio.createBuffer(1, samples.length, header.sample_rate);
  const channel = buffer.getChannelData(0);
  for (let i = 0; i < samples.length; i++) channel[i] = samples[i] / 32768;
  const offset = elapsed();
  const remaining = Math.min(header.duration, buffer.duration) - offset;
  if (remaining <= 0) return;
  source = audio.createBufferSource();
  source.buffer = buffer;
  source.connect(audio.destination);
  source.start(0, offset, remaining);
}

function play({header, frames, receivedAt}, pcm) {
  stopPlayback();
  const generation = sequence;
  const elapsed = () => header.offset + (performance.now() - receivedAt) / 1000;
  pendingAudio = {header, pcm, elapsed};
  startAudio();
  let last = -1;
  const paint = async () => {
    if (generation !== sequence || elapsed() >= header.duration) return;
    const index = Math.min(frames.length - 1, Math.floor(elapsed() * header.fps));
    if (index !== last) {
      last = index;
      const bitmap = await createImageBitmap(new Blob([frames[index]], {type: "image/jpeg"}));
      if (generation === sequence) {
        const canvas = el("screen");
        if (canvas.width !== bitmap.width || canvas.height !== bitmap.height) {
          canvas.width = bitmap.width;
          canvas.height = bitmap.height;
        }
        canvas.getContext("2d").drawImage(bitmap, 0, 0);
        canvas.dataset.frame = [header.request, header.chunk, index].join(".");
      }
      bitmap.close();
    }
    if (generation === sequence) animation = requestAnimationFrame(paint);
  };
  paint();
}

async function join() {
  const headers = {};
  if (producer) {
    if (location.hash) {
      sessionStorage.setItem("broadcastProducer", location.hash.slice(1));
      history.replaceState(null, "", location.pathname);
    }
    headers.Authorization = "Bearer " + (sessionStorage.getItem("broadcastProducer") || "");
  }
  const role = producer ? "producer" : "viewer";
  const response = await fetch("/tickets/" + role, {method:"POST", headers});
  if (!response.ok) throw Error("ticket");
  const {ticket} = await response.json();
  socket = new WebSocket(location.origin.replace(/^http/, "ws") + "/ws");
  socket.binaryType = "arraybuffer";
  socket.onopen = () => socket.send(ticket);
  socket.onmessage = ({data}) => {
    if (typeof data === "string") {
      const msg = JSON.parse(data);
      if (msg.type === "show") {
        if (position !== msg.position) {
          stopPlayback();
          incoming = null;
          const canvas = el("screen");
          canvas.getContext("2d").clearRect(0, 0, canvas.width, canvas.height);
          delete canvas.dataset.frame;
        }
        position = msg.position;
        el("status").textContent = states[msg.status];
        el("position").textContent = t("Rundown", "节目单") + " · " + (position+1) + " / " + msg.count;
        el("segment").textContent = msg.segment;
        el("host").textContent = msg.host || "";
        el("next").disabled = !msg.can_advance || msg.status !== "live" || position+1 >= msg.count;
        el("end").disabled = msg.status !== "live";
        if (!msg.has_media) stopPlayback();
      } else if (msg.type === "chunk") {
        incoming = {header:msg, frames:[], receivedAt:performance.now()};
      }
    } else if (incoming) {
      if (incoming.frames.length < incoming.header.n_frames) incoming.frames.push(data);
      else { play(incoming, data); incoming = null; }
    }
  };
  socket.onclose = () => {
    stopPlayback();
    el("next").disabled = el("end").disabled = true;
    el("status").textContent = t("Disconnected. Reload to rejoin.", "连接已断开，刷新可重新加入。");
  };
}
for (const type of ["next", "end"]) el(type).onclick = () => socket.send(JSON.stringify({type, position}));
join().catch(() => { el("status").textContent = t("Unable to join this show.", "无法加入直播。"); });
