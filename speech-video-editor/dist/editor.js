"use strict";
const base = "http://127.0.0.1:8765";
const el = id => document.getElementById(id);
let token, selected, jobId, displayedState, busy = false;
const say = message => { el("status").textContent = message; };
const stamp = seconds => `${Math.floor(seconds / 60)}:${(seconds % 60).toFixed(2).padStart(5, "0")}`;

async function api(path, options = {}) {
  let response;
  try {
    response = await fetch(base + path, {
      ...options, targetAddressSpace: "loopback", cache: "no-store",
      headers: { Authorization: "Bearer " + token, ...options.headers }
    });
  } catch {
    throw new Error("无法连线。请确认 Windows 服务正在运行，并允许网站的本机存取权限。");
  }
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  return data;
}

async function task(button, action) {
  button.disabled = true;
  try { await action(); }
  catch (error) { say(error.message); }
  finally { button.disabled = false; }
}

el("connect").onclick = () => task(el("connect"), async () => {
  token = el("token").value.trim();
  const connection = await api("/status");
  el("output").textContent = "本机输出文件夹：" + connection.output;
  el("workspace").hidden = false;
  say("已连线。视频会在这台电脑处理。");
});

function select(file) {
  if (busy || !file) return;
  selected = file;
  el("selection").textContent = file.name;
  el("analyze").disabled = false;
}
el("file").onchange = event => select(event.target.files[0]);
el("drop").ondragover = event => { event.preventDefault(); el("drop").classList.add("active"); };
el("drop").ondragleave = () => el("drop").classList.remove("active");
el("drop").ondrop = event => {
  event.preventDefault();
  el("drop").classList.remove("active");
  select(event.dataTransfer.files[0]);
};

const audition = el("audition");
let stopAt = Infinity;
let manualCuts = [];
let reviewDuration = 0;
audition.addEventListener("timeupdate", () => {
  if (audition.currentTime >= stopAt) {
    audition.pause();
    stopAt = Infinity;
  }
});

function listenButton(start, end) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "secondary";
  button.textContent = "试听";
  button.onclick = async () => {
    try {
      stopAt = end + 0.25;
      audition.currentTime = Math.max(0, start - 0.25);
      await audition.play();
    } catch {
      say("无法播放试听音频，请确认本机服务仍在运行。");
    }
  };
  return button;
}

function showParaphrases(pairs) {
  const list = el("paraphrases");
  list.replaceChildren(...(pairs ?? []).map((pair, index) => {
    const group = document.createElement("fieldset");
    group.className = "review-item";
    const legend = document.createElement("legend");
    legend.textContent = "疑似重述";
    group.append(legend);
    for (const [key, name] of [["first", "第一段"], ["second", "第二段"]]) {
      const item = pair[key];
      const quote = document.createElement("p");
      quote.textContent = `${name} · ${stamp(item.start)}–${stamp(item.end)}：「${item.text}」`;
      group.append(quote, listenButton(item.start, item.end));
    }
    for (const [value, name] of [["both", "两段都保留"], ["first", "只保留第一段"], ["second", "只保留第二段"]]) {
      const choice = document.createElement("input");
      choice.type = "radio";
      choice.name = `paraphrase-${index}`;
      choice.dataset.pair = index;
      choice.value = value;
      choice.checked = value === "both";
      const label = document.createElement("label");
      label.append(choice, " ", name);
      group.append(label);
    }
    return group;
  }));
  if (!pairs?.length) list.textContent = pairs
    ? "未发现符合当前规则的同义重述。"
    : "需要新版 Windows 服务才能检测同义重述。";
}

function showReview(job) {
  const supportsReview = Array.isArray(job.advice);
  audition.hidden = !supportsReview;
  el("manual").hidden = !job.manualCuts;
  reviewDuration = job.duration;
  if (supportsReview) {
    audition.src = `${base}/jobs/${jobId}/review.m4a?key=${encodeURIComponent(job.key)}`;
  }
  el("cuts").replaceChildren(...job.cuts.map((entry, index) => {
    const cut = Array.isArray(entry) ? { start: entry[0], end: entry[1], kind: "低音量停顿" } : entry;
    const { start, end, kind, text, context, listen_end } = cut;
    const row = document.createElement("div");
    row.className = "review-item";
    const label = document.createElement("label");
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.value = index;
    label.append(checkbox, `${stamp(start)}–${stamp(end)} · ${kind}`);
    row.append(label);
    if (text) {
      const quote = document.createElement("p");
      quote.textContent = `建议移除：「${text}」；随后说的是：「${context}」`;
      row.append(quote);
    }
    if (supportsReview) row.append(listenButton(start, listen_end ?? end));
    return row;
  }));
  if (!job.cuts.length) el("cuts").textContent = "未发现可供确认的剪辑建议，可直接生成预览。";
  showParaphrases(job.paraphrases);
  el("advice").replaceChildren(...(job.advice ?? []).map(item => {
    const row = document.createElement("div");
    row.className = "review-item";
    const quote = document.createElement("p");
    quote.textContent = `${stamp(item.start)}–${stamp(item.end)} · 「${item.text}」`;
    const suggestion = document.createElement("p");
    suggestion.textContent = item.suggestion;
    row.append(quote, suggestion, listenButton(item.start, item.end));
    return row;
  }));
  if (!job.advice?.length) el("advice").textContent = supportsReview
    ? "未发现符合当前规则的措辞问题。"
    : "当前连接的是旧版 Windows 服务。请安装新版以启用重复检测、试听和措辞建议。";
  el("transcript").replaceChildren(...job.transcript.map(segment => {
    const item = document.createElement("li");
    item.textContent = `${stamp(segment.start)} ${segment.text}`;
    return item;
  }));
  el("review").hidden = false;
}

for (const edge of ["start", "end"]) {
  el("take-" + edge).onclick = () => {
    el("manual-" + edge).value = audition.currentTime.toFixed(2);
  };
}

function showManualCuts() {
  el("manual-list").replaceChildren(...manualCuts.map(([start, end], index) => {
    const row = document.createElement("div");
    row.className = "review-item row";
    const time = document.createElement("span");
    time.textContent = `${stamp(start)}–${stamp(end)}`;
    const remove = document.createElement("button");
    remove.className = "secondary";
    remove.textContent = "撤销";
    remove.onclick = () => { manualCuts.splice(index, 1); showManualCuts(); };
    row.append(time, listenButton(start, end), remove);
    return row;
  }));
}

el("add-manual").onclick = () => {
  const start = el("manual-start").valueAsNumber;
  const end = el("manual-end").valueAsNumber;
  if (!(start >= 0 && end > start && end <= reviewDuration)) {
    say("请输入有效的起止时间，终点不能超过原视频时长。");
    return;
  }
  if (manualCuts.length >= 100) {
    say("最多添加 100 项手动剪辑。");
    return;
  }
  manualCuts.push([start, end]);
  showManualCuts();
  say("已添加手动剪辑区间。生成预览前可继续试听或撤销。");
};

async function poll() {
  for (;;) {
    const job = await api("/jobs/" + jobId);
    if (job.state === "error") throw new Error(job.error);
    if (job.state === "review") {
      showReview(job);
      say("分析完成，请选择要移除的片段。");
      return;
    }
    if (job.state === "preview_ready" || job.state === "complete") {
      if (el("watch").hidden) {
        el("player").src = `${base}/jobs/${jobId}/preview.mp4?key=${encodeURIComponent(job.key)}`;
        el("watch").hidden = false;
      }
      displayedState = job.state;
      el("final").hidden = job.state === "complete";
      el("saved").textContent = job.state === "complete" ? job.folder + "\\final.mp4" : "";
      say(job.state === "complete" ? "正式版已存到本机。" : "预览已完成。请播放确认。");
      return;
    }
    await new Promise(resolve => setTimeout(resolve, 1200));
  }
}

el("analyze").onclick = () => task(el("analyze"), async () => {
  if (!selected || busy) return;
  if (selected.size > 4 * 1024 ** 3) throw new Error("视频大小上限为 4 GiB。");
  busy = true;
  el("review").hidden = true;
  audition.pause();
  audition.removeAttribute("src");
  audition.load();
  stopAt = Infinity;
  manualCuts = [];
  showManualCuts();
  el("manual-start").value = "";
  el("manual-end").value = "";
  el("watch").hidden = true;
  el("player").removeAttribute("src");
  el("player").load();
  displayedState = "";
  try {
    say("正在传送至本机服务并转写…");
    jobId = (await api("/jobs", {
      method: "POST", body: selected, headers: { "Content-Type": "application/octet-stream" }
    })).id;
    await poll();
  } finally { busy = false; }
});

const post = (action, body) => api(`/jobs/${jobId}/${action}`, {
  method: "POST", body: JSON.stringify(body), headers: { "Content-Type": "application/json" }
});
async function render(action, body, message) {
  if (busy) return;
  busy = true;
  el("analyze").disabled = true;
  try {
    await post(action, body);
    if (action === "preview") {
      audition.pause();
      el("review").hidden = true;
    }
    say(message);
    await poll();
  } finally {
    busy = false;
    el("analyze").disabled = false;
  }
}
el("preview").onclick = () => task(el("preview"), async () => {
  const cuts = [...el("cuts").querySelectorAll("input:checked")].map(input => Number(input.value));
  const choices = [...el("paraphrases").querySelectorAll("input:checked")]
    .filter(input => input.value !== "both")
    .map(input => [input.dataset.pair, input.value]);
  await render("preview", { cuts, manual: manualCuts, paraphrases: Object.fromEntries(choices) }, "正在产生预览…");
});
el("final").onclick = () => task(el("final"), async () => {
  if (displayedState === "preview_ready") await render("final", { approved: true }, "正在输出正式版…");
});
el("folder").onclick = () => task(el("folder"), () => post("folder", {}));
