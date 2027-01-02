import { textBatches, showText } from "./file-batches.js";
import { hitsList, pageLabel, pdfPreview, selectedPages, switchPDF } from "./documents.js";
import { desktop, desktopRequest, onDesktopClose } from "./desktop.js";
import {
  $,
  escape,
  icon,
  button,
  close,
  modal,
  home,
  catalog,
  library,
  libraryItems,
  preview,
  help,
  backupList,
  previewBackup,
} from "./ui.js";
import { lesson, progress, simulate, ask } from "./lesson.js";

import { installBooks } from "./books.js";
import * as teacher from "./teacher.js";
import { guidedPreview, settings, setup, question, meter, mapCorner, reviewPack, conversationPack, redact } from "./study.js";

import { planningUI, todayMinutes } from "./plan-actions.js";
import { studyClock } from "./study-clock.js";
import { roadmapView, confirmMap, quote, priceLine, analysisDetail } from "./roadmap.js";

let waiting;
let mapData, mapJob, alternateUsage;
let pendingSection;
const app = $("#app"),
  notice = $("#notice");
let originalFile,
  batches,
  dashboard,
  run,
  source,
  saving,
  timer,
  busy = false,
  page = 0,
  retry;
function alertUser(message, task) {
  retry = task;
  notice.innerHTML =
    escape(message) +
    (task ? button("again", "重试") : "") +
    button("dismiss", "关闭");
  notice.hidden = false;
  const dialog = $("dialog");
  (dialog.open ? dialog : document.body).append(notice);
}
$("dialog").addEventListener("close", () => {
  document.body.append(notice);
});
async function api(path, cmd, keepalive = false) {
  if (desktop) return desktopRequest(path, cmd);
  const response = await fetch(
    "/api/" + path,
    cmd
      ? {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-Classroom": "local",
          },
          body: JSON.stringify(cmd),
          keepalive,
        }
      : {},
  );
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(data.error || "输入无效，请检查长度与格式。");
    error.permanent = response.status < 500;
    throw error;
  }
  return data;
}
function command(action, fields = {}) {
  return { token: crypto.randomUUID(), action, ...fields };
}
installBooks(api, navigate, alertUser);

function modelButton(data) {
  const label = $(".mode");
  label.textContent = data.configured ? "DeepSeek 已接入" : "接入 DeepSeek";
  label.classList.toggle("connected", data.configured);
}

const clock = studyClock(
  fields => api("action", command("clock", fields), true),
  async () => {
    try {
      await flush();
      modal("今日时间已用完", "<p>进度已保存。你可以先休息，也可以继续当前任务。</p>" +
        button(run ? "pause" : "stopToday", "今天到这里", "primary") + button("moreTime", "继续本次学习", "outline"));
    } catch (err) { alertUser(err.message); }
  },
  () => alertUser("用时记录未保存，可在学习计划中手动修正。"),
);
const planning = planningUI({ app, api, navigate, command, execute, clock, alertUser });
let timedStep;
const reminderKey = "zhistep-reminder";
let reminder = Number(localStorage.getItem(reminderKey)) * 60;
function reminders() {
  modal("休息提醒", `<p>只计算前台学习时间。关闭、忽略或延后均不影响上课。</p>
    ${button("setReminder","番茄钟 · 25 分钟","row","","25")}
    ${button("setReminder","课堂休息 · 45 分钟","row","","45")}
    ${button("setReminder","关闭提醒","row","","0")}`);
}
function setReminder(value) {
  if (value !== "5") localStorage.setItem(reminderKey,value);
  reminder = Number(value) * 60;
  close();
}
setInterval(() => {
  if (!reminder || document.hidden || !run || run.paused || run.finished || busy || waiting || $("dialog").open) return;
  if (--reminder === 0)
    modal("休息一下？",button("setReminder","继续学习","primary","",localStorage.getItem(reminderKey))+
      button("setReminder","延后 5 分钟","","","5")+button("pause","暂停")+button("setReminder","关闭提醒","","","0"));
},1000);
// Store numeric offsets in the local learning database, separate from draft revisions.
let reader = null;
async function savePosition(active=reader) {
  if (!active || active.locked) return;
  clearTimeout(active.timer);
  const y = Math.max(0,Math.round(window.scrollY));
  if (active.y === y) return;
  const {choice,record} = active;
  const result = await api("action", command("position",{choice,target:record.id,
    revision:record.revision ?? -1, first:y}),true);
  if (result.saved) active.y = record.place = y;
}
function stopReading() {
  savePosition().catch(()=>{});
  reader = null;
}
function restorePosition(choice,record,resume=true) {
  if (reader) clearTimeout(reader.timer);
  const active = reader = {choice,record,locked:true};
  requestAnimationFrame(() => {
    if (reader !== active) return;
    const y = resume ? record.place : null;
    window.scrollTo(0,y ?? document.documentElement.scrollHeight);
    active.y = Math.round(window.scrollY);
    active.locked = false;
  });
}
window.addEventListener("scroll", () => {
  if (!reader || reader.locked) return;
  clearTimeout(reader.timer);
  reader.timer = setTimeout(()=>savePosition().catch(()=>{}),300);
}, {passive:true});
window.addEventListener("pagehide", () => savePosition().catch(()=>{}));
if ("scrollRestoration" in history) history.scrollRestoration = "manual";

function draw(resume=false) {
  const waitingForUnit = run.state === "awaitLesson";
  const exercise = run.reviewingStep || run.number;
  const next = run.finished || run.paused ? null : run.id + "/" + exercise + (waitingForUnit ? "/prepare" : "");
  if (timedStep !== next) {
    clock.stop();
    timedStep = next;
    if (next) clock.enter({target:run.id, last:waitingForUnit ? run.number : Math.max(0, exercise - 1)}, run.remaining);
  }
  app.innerHTML = run.provider === "deepseek" ? teacher.classroom(run,dashboard) : lesson(run);
  if (run.provider === "deepseek") {
    document.body.classList.toggle("large", localStorage.getItem("zhistep-size")==="large");
    restorePosition("run",run,resume);
  }
  $("#tools").innerHTML =
    run.finished || run.paused
      ? button("help", "使用帮助", "", "help")
      :
        button("progress", "记录", "", "list") +
        button("pause", "暂停", "outline", "pause");
}
function navigate(hash) {
  if (location.hash === "#" + hash) return route();
  app.inert = true;
  location.hash = hash;
}
async function route() {
  app.inert = true;
  stopReading();
  alternateUsage = null;
  const visit = ++page;
  pendingSection = null;
  if (mapJob) {
    await cancelMap();
    busy = false;
  }
  if (waiting) {
    const job = waiting;
    waiting = null;
    busy = false;
    await api("action", command("cancel", { target: job.target, revision: job.revision })).catch(() => {});
  }
  clearTimeout(timer);
  close();
  notice.hidden = true;
  const [name, id] = location.hash.slice(1).split("/");
  try {
    await clock.stop();
    timedStep = null;
    if (run) await flush();
    const identity = await api("home");
    if (visit !== page) return;
    modelButton(identity);
    if (name === "roadmap") {
      const data = await api("roadmap");
      if (visit !== page) return;
      run = null;
      mapData = dashboard = data;
      $("#tools").innerHTML = button("help","使用帮助","","help");

      const receipt = data.pendingUsage || (data.id && {id:data.id, current:data.usage.current});
      app.innerHTML = roadmapView(data) + (receipt ? mapCorner(receipt.id,receipt.current) : "");
      window.scrollTo(0,0);
      return;
    }
    if (name === "planner" || name === "focus") {
      run = null;
      $("#tools").innerHTML = button("help", "使用帮助", "", "help");

      await planning.show(name, id);
      window.scrollTo(0,0);
      return;
    }
    const isRun = name === "run" && id,
      isSource = name === "source" && id;
    const data = !isRun && !isSource ? identity : await api(
      isRun
        ? "run/" + encodeURIComponent(id)
        : isSource
          ? "source/" + encodeURIComponent(id)
          : "home",
    );
    if (visit !== page) return;
    $("#tools").innerHTML = button("help", "使用帮助", "", "help");

    run = null;
    if (isRun) {
      dashboard = identity;
      run = data;
      draw(true);
    } else if (isSource) {
      source = data;
      if (!dashboard || dashboard === mapData) dashboard = await api("home");
      if (visit !== page) return;

      $("#tools").innerHTML = button("help", "使用帮助", "", "help");
      app.innerHTML = preview(data);
      restorePosition("source",data);
    } else {
      batches = originalFile = null;
      dashboard = data;

      $("#tools").innerHTML = button("help", "使用帮助", "", "help");
      app.innerHTML = name === "library" ? library(data.sources) : home(data);
    }
    if (!isSource && (!isRun || run.provider !== "deepseek")) window.scrollTo(0, 0);
  } catch (e) {
    alertUser(
      e.permanent ? e.message : "暂时无法读取本机课堂，请确认服务正在运行。",
      route,
    );
  } finally {
    if (visit === page) {
      app.inert = false;
      app.focus({preventScroll:true});
    }
  }
}
function draftCommand() {
  const field = $("#draft") || $("#objection");
  if (!field || !run) return;
  const slot = teacher.draftSlot(run);
  if (field.value !== run[slot])
    return command(slot === "objectionDraft" ? "draft" : slot, {
      target: run.id,
      revision: run.revision,
      text: field.value,
    });
}
async function flush() {
  clearTimeout(timer);
  if (saving) await saving;
  const cmd = draftCommand();
  if (!cmd) return;
  const current = run, slot = teacher.draftSlot(current);
  saving = api("action", cmd, true)
    .then(() => {
      current.revision++;
      current[slot] = cmd.text;
      if ($("#save")) $("#save").textContent = "草稿已保存";
    })
    .finally(() => {
      saving = null;
    });
  await saving;
}
app.addEventListener("input", (e) => {
  if (e.target.id === "routeGoal" && $("#mapPrice"))
    $("#mapPrice").textContent = priceLine(mapData, e.target.value.trim());
  if (e.target.id === "material") originalFile = null;
  if (!["draft", "objection"].includes(e.target.id)) return;
  if ($("#save")) $("#save").textContent = "正在保存…";
  clearTimeout(timer);
  timer = setTimeout(
    () =>
      flush().catch((e) =>
        alertUser(
          e.permanent ? e.message : "保存失败，草稿仍在输入框中。",
          () => flush(),
        ),
      ),
    250,
  );
});
onDesktopClose(async () => {
  while (busy && !waiting && !mapJob) await new Promise((resolve) => setTimeout(resolve, 40));
  if (mapJob) await cancelMap();
  if (waiting) await interrupt("cancel");
  await clock.stop();
  await flush();
  await savePosition();
});
window.addEventListener("pagehide", () => {
  if ($("#apiKey")) $("#apiKey").value = "";
  if (waiting) api("action",command("cancel",{target:waiting.target,revision:waiting.revision}),true).catch(()=>{});
  if (mapJob) api("action",command("mapCancel",{target:mapJob.id}),true).catch(()=>{});
  const cmd = draftCommand();
  if (cmd && !saving && !busy) api("action", cmd, true).catch(() => {});
});
window.addEventListener("hashchange", route);
app.addEventListener("change", async (e) => {
  if (e.target.id !== "upload") return;
  const file = e.target.files[0];
  if (!file) return;
  const input = e.target;
  input.disabled = true;
  $("#fileProgress").textContent = "正在本机读取…";
  try {
    if (/\.pdf$/i.test(file.name)) {
      await pdfPreview(file, api, input);
    } else {
      const parts = await textBatches(file, input);
      if (!input.isConnected) return;
      originalFile = await showText(parts, 0);
      batches = parts;
    }
  } catch (error) {
    if (input.isConnected) alertUser(error.message || "读取失败，请改用粘贴正文。");
  } finally {
    input.value = "";
    input.disabled = false;
    if (input.isConnected) $("#fileProgress").textContent = "";
  }
});
async function interrupt(action) {
  const job = waiting;
  if (!job) return;
  waiting = null;
  ++page;
  busy = false;
  try {
    await api("action", command(action, { target: job.target, revision: job.revision }));
    if (action === "pause") navigate("home");
    else await route();
  } catch {
    await route();
    alertUser("课堂状态已变化，请核对记录。已发送的请求可能产生费用。");
  }
}
async function execute(cmd) {
  const visit = page;
  try {
    const remote = run?.provider === "deepseek" && cmd.target === run.id &&
      ["plan","beginGuided","teach","loadUnit","speak","assess","advance","extend","verify","recheck"].includes(cmd.action);
    if (remote && !run.authorized) return authorize();
    if (cmd.action === "pause") {
      await clock.stop();
      timedStep = null;
    }
    if (remote) {
      clock.suspend(true);
      waiting = cmd;
      close();
      alertUser("正在请求 DeepSeek，取消后仍可能计费。");
      const what = {plan:"老师正在备课",extend:"正在准备下一段",assess:"正在核对你的回答",verify:"正在独立复核",speak:"老师正在回答"}[cmd.action] || "正在准备讲解";
      notice.innerHTML = what + "…" + button("cancel", "取消本次") + button("pause", "暂停") + button("revoke", "撤回授权");
    }
    if (["pause","note","preference","revoke","grant"].includes(cmd.action)) await savePosition();
    const result = await api("action", cmd);
    if (waiting === cmd) waiting = null;
    if (visit !== page) return;
    notice.hidden = true;
    close();
    switch (cmd.action) {
      case "backup":
        return alertUser("已校验并保存至本机数据目录的 backups 文件夹。" + result.backup);
      case "focus":
      case "revisit":
      case "study":
      case "start":
        return navigate("run/" + result.id);
      case "importPDF":
      case "import":
        return navigate("source/" + result.id);
      case "range": {
        await route();
        // A hidden WebView may postpone painting. Release the action lock
        // immediately and scroll only if the same preview is still mounted.
        const span = document.getElementById("P" + cmd.first);
        requestAnimationFrame(() => {
          if (span?.isConnected && source?.id === cmd.target && !app.inert)
            span.scrollIntoView({ block: "center" });
        });
        return;
      }
      case "deleteSource":
        if (reader) clearTimeout(reader.timer);
        reader = null;
        return navigate("library");
      case "delete":
        // Refresh the home screen once. A late response must not reopen a dismissed dialog.
        return route();
      case "pause":
        return navigate("home");
    }
    const updated = await api("run/" + result.id);
    if (visit !== page) return;
    if (updated.finished && updated.provider === "deepseek") {
      const latest = await api("home");
      if (visit !== page) return;
      dashboard = latest;
    }
    run = updated;
    if (location.hash !== "#run/" + run.id) return navigate("run/" + run.id);
    draw(["note","preference","resume","revoke","grant"].includes(cmd.action));
    if (run.provider !== "deepseek" && ["next", "resume", "loadUnit", "parkUnit"].includes(cmd.action)) window.scrollTo(0, 0);
    if (cmd.action === "retry") $("#draft").focus();
    return updated;
  } catch (e) {
    if (visit !== page) return;
    if (waiting === cmd && run) {
      const updated = await api("run/"+run.id).catch(() => null);
      if (visit !== page) return;
      if (updated) {
        run = updated;
        draw();
      }
      const message = e.permanent ? e.message : "连接中断，已发送的请求可能计费。请核对课堂和用量。";
      if (updated?.followup && updated.revision === cmd.revision) {
        notice.hidden = true;
        updated.failure = message;
        draw();
        return;
      }
      return alertUser(message, updated && updated.revision === cmd.revision && cmd.action === "speak" ?
        () => interact("speak",cmd.text) : null);
    }
    alertUser(
      e.permanent ? e.message : "本地服务未响应。输入仍保留，可重试本次操作。",
      e.permanent ? null : () => execute(cmd),
    );
  } finally {
    if (waiting === cmd) waiting = null;
    if (visit === page && cmd.target === run?.id) clock.suspend(false);
  }
}
async function cancelMap() {
  const job = mapJob;
  mapJob = null;
  if (job) await api("action", command("mapCancel", {target:job.id})).catch(() => {});
}

async function planCourses() {
  const data = mapData, visit = page;
  const goal = $("#routeGoal").value.trim();
  const q = quote(data, goal);
  if (q.unchanged) return alertUser("资料和目标未变，已有路线可以直接使用。未发送请求。");
  if (!data.configured) return settings(data, "", "mapStart");
  close();
  if (q.total && !confirmMap(data, goal, q)) return;
  const job = await api("action", command("mapStart", {
    choice:data.fingerprint, text:goal, consent:true,
  }));
  if (visit !== page) return;
  mapJob = job;
  $("#mapMeter")?.remove();
  app.insertAdjacentHTML("beforeend",mapCorner(job.id,null));
  $("#routeGoal").readOnly = true;
  try {
    for (let i=0; i<q.total; i++) {
      notice.hidden = false;
      const phase = i < data.analysisBatches ?
        `全文分析 · 第 ${i+1} / ${data.analysisBatches} 批` :
        `求职规划 · 第 ${i-data.analysisBatches+q.completed+1} / ${data.planBatches} 批`;
      notice.innerHTML = phase + button("cancelMap","停止规划");
      const result = await api("action", command("mapBatch", {target:job.id, revision:i, consent:true}));
      if (visit !== page || mapJob !== job) return;
      if ($("#mapMeter")) $("#mapMeter").outerHTML = mapCorner(job.id,result.current);
    }
    mapJob = null;
    await route();
  } catch (err) {
    if (visit !== page || mapJob !== job) return;
    mapJob = null;
    await route();
    alertUser((err.permanent ? err.message : "暂时无法联网。") + " 已发送的请求可能计费。已保存的分析可继续使用。");
  }
}

async function followRoute() {
  const visit = page;
  const data = location.hash === "#roadmap" ? mapData : dashboard.roadmap;
  const step = data.next, row = data.recommended || data.rows[0];
  if (step.kind === "resume") {
    const item = await api("run/" + step.runId);
    if (visit !== page) return;
    return item.paused ? execute(command("resume", { target:item.id, revision:item.revision }))
      : navigate("run/" + item.id);
  }
  if (!dashboard.configured) return settings(dashboard, "", "routeNext");

  const context = {routeChapter:step.chapter, routeVersion:data.id, pace:step.pace};
  if (step.kind === "review")
    return execute(command("revisit", {...context, target:step.runId, first:step.unit,
      choice:step.point}));
  const request = {...context, target:row.sourceId, first:step.start, last:row.last};
  const section = await api("action", command("previewLesson", request));
  if (visit !== page) return;
  pendingSection = request;
  return guidedPreview(section, dashboard.prices);
}

async function authorize() {
  dashboard = await api("home");
  if (!dashboard.configured) return settings(dashboard,"","authorize");
  return guidedPreview(run,dashboard.prices);
}

async function interact(action, text="", fields={}) {
  const visit = page;
  const id = run.id;
  await flush();
  if (visit !== page || run?.id !== id) return;
  let current = run;
  // Only drive a short, user-initiated sequence. Never poll or advance on render.
  for (let sections=0; action && current && current === run && visit === page;) {
    if (action === "extend" && ++sections > 3) break;
    current = await execute(command(action, { target:id, revision:current.revision, text, ...fields }));
    text = "";
    fields = {};
    if (!current || !current.authorized || current.paused || current.finished) break;
    if (!["chooseChapter","challenge","continueTalk","grant","plan","beginGuided","speak","assess","advance","extend","verify","solution","skip","defer","loadUnit","parkUnit","resolveReview"].includes(action)) break;
    action = current.followup;
  }
}

async function setClassTime(minutes) {
  if (minutes > 1440) return alertUser("请输入 0 到 1440 之间的分钟数。");
  const visit = page, field = $("#draft");
  const state = await api("home");
  if (page !== visit) return;
  await api("action", command("today",{revision:state.planRevision,text:JSON.stringify({minutes})}));
  if (page !== visit) return;
  field.value = "";
  await flush();
  if (page !== visit) return;
  await clock.stop();
  const latest = await api("run/"+run.id);
  if (page !== visit) return;
  run = latest;
  timedStep = null;
  draw(true);
  alertUser(`今天按 ${minutes} 分钟推荐。可以随时继续上课，原题和进度都保留。`);
}

async function act(action, value) {
  if (Object.hasOwn(planning.actions, action))
    return planning.actions[action](value, dashboard, source);
  const go = (type, fields) => execute(command(type, fields));
  const open = (id) => {
    const item = dashboard.runs.find((r) => r.id === id);
    if (item.paused)
      return go("resume", { target: id, revision: item.revision });
    return navigate("run/" + id);
  };
  switch (action) {
    case "again":
      return retry();
    case "dismiss":
      return;
    case "close":
      return close();
    case "chooseFile":
      return navigate("library");
    case "home":
    case "roadmap":
    case "library":
      return navigate(action);
    case "mapStart":
      return planCourses();
    case "analysisDetail": {
      const visit = page;
      const chapter = mapData.catalog.find(c => c.id === value);
      const material = await api("source/" + encodeURIComponent(chapter.sourceId));
      if (visit === page) analysisDetail(chapter, material);
      return;
    }
    case "routeNext":
      return followRoute();
    case "help": {
      const state = await api("home");
      return help({...state.build, configured:state.configured},["","#home"].includes(location.hash));
    }
    case "backups":
      return backupList((await api("action",command("backups"))).items);
    case "previewBackup":
      return previewBackup(value, await api("action",command("previewBackup",{choice:value})));
    case "restoreBackup": {
      if (run || !["","#home"].includes(location.hash) || !$("dialog").open) return;
      const result = await api("action",command("restoreBackup",{target:value,consent:true}));
      await route();
      return alertUser("学习记录已恢复。恢复前的副本已保存至本机备份目录，文件名为 "+result.backup);
    }
    case "examples":
      return catalog(dashboard);
    case "start":
      return go("start", { choice: value });
    case "open":
      return open(value);
    case "remove": {
      const item = dashboard.runs.find((r) => r.id === value);
      if (confirm("永久删除本轮课堂、作答、草稿和复核记录？"))
        return go("delete", { target: value, revision: item.revision });
      return;
    }
    case "backup":
      if (confirm("将所有课堂和资料复制到本机备份目录？删除原记录不会同时删除备份。")) return go("backup");
      return;
    case "settings":
      Object.assign(dashboard ||= {},await api("home"));
      return settings(dashboard);
    case "connectModel":
    case "disconnectModel":
    case "probe": {
      const field = $("#apiKey"), status = $("#modelResult"), visit = page;
      const remember = !!$("#rememberKey")?.checked;
      const clearing = ["saved", "locked"].includes(dashboard.model.mode);
      const connecting = action === "connectModel";
      if (connecting && !field.reportValidity()) return;
      const prompt = action === "disconnectModel"
        ? "断开 DeepSeek？" + (clearing ? "会清除此账户已保存的密钥。" : "") +
          (dashboard.model.environment ? "系统环境变量不受影响，重启后会恢复使用。" : "") +
          "已发出的请求仍可能计费。"
        : "用密钥向 api.deepseek.com 查询模型列表？不发送学习数据。" +
          (connecting && clearing && !remember ? "成功后将清除旧密钥，仅本次运行使用新密钥。" : "");
      if (!confirm(prompt)) return;
      const request = connecting ? {action:"connect", key:field.value.trim(), remember, consent:true}
        : action === "probe" ? command("probe", {consent:true}) : {action:"disconnect"};
      field.value = "";
      field.readOnly = true;
      status.textContent = action === "disconnectModel" ? "正在断开…" : "正在测试连接…";
      try {
        const result = await api(action === "probe" ? "action" : "model", request);
        if (action !== "probe") {
          Object.assign(dashboard, result);
          modelButton(result);
          if (!location.hash || location.hash === "#home") app.innerHTML = home(dashboard);
        }
        if (visit === page && $("dialog").open)
          settings(dashboard, action === "disconnectModel" ? "已断开。" : "模型列表可用。真实生成将在上课时验证。", field.dataset.after);
      } catch (error) {
        status.textContent = error.permanent ? error.message : "本机服务未响应，请刷新后核对接入状态。";
      } finally {
        field.readOnly = false;
      }
      return;
    }
    case "pasteStudy": {
      const result = await api("action",command("import", {text:originalFile ?? $("#material").value,choice:$("#filename").value}));
      value = result.id;
    }
    // fall through
    case "bookStudy": {
      source = await api("source/"+value);
      history.pushState(null, "", "#source/"+value);
      await route();
      return act("autoStudy");
    }
    case "resumeSection":
      return navigate("run/" + source.bookmark.resume);
    case "fromBookmark":
    case "autoStudy":
    case "continueSection": {
      const visit = page;
      const next = action === "fromBookmark" ? source.bookmark :
        action === "continueSection" && dashboard.continuation;
      const request = next
        ? {target:next.sourceId, first:next.guide.last + 1, last:next.guide.end, continueBook:Boolean(next.appended)}
        : {target:source.id, first:$("#first").valueAsNumber, last:$("#last").valueAsNumber};
      const state = await api("home");
      if (visit !== page) return;
      dashboard = state;
      if (!state.configured) return settings(dashboard, "", action);

      const section = await api("action", command("previewLesson", request));
      if (visit !== page) return;
      pendingSection = {...request, bookStart:Boolean(section.bookStart)};
      return guidedPreview(section, state.prices);
    }
    case "startSection": {
      if (!pendingSection) return;
      const visit = page;
      const {id} = await api("action", command("study", {
        ...pendingSection, consent:true, choice:"deepseek", guided:true, diagnose:Boolean($("#firstTry")?.checked),
      }));
      if (visit !== page) return;
      history.pushState(null, "", "#run/" + id);
      await route();
      if (run?.id !== id || run.revision !== 0 || page !== visit + 1) return;
      return interact("plan");
    }
    case "authorize":
      return authorize();
    case "grant":
      return interact("grant","",{consent:true});
    case "proceed":
      return interact(run.followup);
    case "speak": {
      const minutes = todayMinutes($("#draft").value,true);
      if (minutes !== null) return setClassTime(minutes);
      if (!$("#draft").value.trim()) return alertUser("请先写下想说的话。");
      return interact("speak",$("#draft").value);
    }
    case "aside":
    case "resumeTask":
    case "discardAnswer":
    case "defer":
    case "revoke":
      return interact(action);
    case "passTask":
      return interact("skip");
    case "solution":
    case "loadUnit":
    case "parkUnit":
      if (run.provider === "deepseek") return interact(action);
      break;
    case "chapterList": {
      await flush();
      const current = run;
      const list = await api("action",command("chapters",{target:run.id,revision:run.revision}));
      if (current !== run || !$("dialog").open) return;
      const content = list.chapters.map(({number,title})=>button("chooseChapter",title+" · P"+number,"row","book",number)).join("");
      return modal("切换章节", content ? `<p>只列出本课已授权的章节。切换会将当前练习留在记录中，未提交草稿不计分。</p>${content}` :
        "<p>本课范围内没有其他可跳转的标题。可回到资料库另选范围。</p>");
    }
    case "chooseChapter":
      return interact("chooseChapter","",{first:Number(value)});
    case "tools":
      return teacher.tools(run);
    case "options":
      return teacher.options(run);
    case "preference":
    case "forget":
      return interact("preference",action==="forget" ? "" : $("#preference").value);
    case "note":
      return interact("note",$("#note").value);
    case "continueTalk":
      return interact(action);
    case "challenge":
      return modal("核对这次判定", `<p>原答与原判会保留。老师会独立重评，再对照你的异议核查。</p>
        <label>哪里需要核对？<textarea id="appealReason" rows="3" maxlength="4000"></textarea></label>
        ${button("challengeNow","冻结判定并复核","primary","",value)}`);
    case "challengeNow":
      return interact("challenge",$("#appealReason").value || "请重新核对我的原答。",{first:Number(value)});
    case "resumeReview":
      return interact("resumeReview","",{first:Number(value)});
    case "manualReview":
      return modal("人工核对", "<p>请先对照原答和出处核实。保留原判不改变受助记录，撤销则不再采用这次判定。</p>"+
        button("retainPast","确认保留","outline","",value)+button("voidPast","撤销坏题","danger","",value));
    case "retainPast":
    case "voidPast":
      return interact("resolveReview","",{first:Number(value),choice:action==="retainPast"?"retain":"void"});
    case "lastMeter":
    case "mapMeter": {
      const visit = page;
      const receipt = await api("action", command("usage", value ? {target:value} : {}));
      if (visit !== page) return;
      alternateUsage = receipt;
      return modal("用量与诊断",meter(receipt,value ? "本次分析与规划" : "最近一次课堂或分析"));
    }
    case "meter":
      alternateUsage = null;
      return modal("用量与诊断",meter(run.usage));
    case "diagnostics": {
      const fields = ["version","commit","channel","action","model","prompt","retry","ms","status","http","finish","phase","length","sources","path","reason","sent"];
      const build = dashboard.build || (await api("home")).build;
      const diagnostic = {build,protocol:run?.protocol || build.protocol,
        calls:(alternateUsage || run.usage).calls.slice(-8).map(c=>Object.fromEntries(fields.map(k=>[k,c[k]])))};
      const text = JSON.stringify(diagnostic,null,2);
      try { await navigator.clipboard.writeText(text); alertUser("已复制脱敏诊断。"); }
      catch { modal("复制脱敏诊断",`<textarea readonly rows="10">${escape(text)}</textarea>`); }
      return;
    }
    case "zoom":
      localStorage.setItem("zhistep-size",document.body.classList.toggle("large") ? "large" : "");
      return close();
    case "reminders":
      return reminders();
    case "setReminder":
      return setReminder(value);
    case "setup":
      return setup(source, dashboard.configured, dashboard.prices);
    case "offline":
    {
      return go("study", {
        target: source.id, choice: action,
        first: Number($("#first").value), last: Number($("#last").value),
      });
    }
    case "up":
    case "down": {
      const unit = document.querySelector('.unit[data-index="' + value + '"]');
      if (action === "up" && unit.previousElementSibling?.matches(".unit"))
        unit.previousElementSibling.before(unit);
      if (action === "down" && unit.nextElementSibling?.matches(".unit"))
        unit.nextElementSibling.after(unit);
      return;
    }
    case "pickSupport": {
      const current = run;
      const doc = await api("source/" + run.sourceId);
      if (current !== run) return;
      const chars = Array.from(doc.original);
      const bounds = run.sources.map(s => s.number);
      const field = (id, n) => `<input id="${id}" type="number" min="1" max="${doc.spans.length}" value="${n}">`;
      modal("重新选择这个目标的资料", `<p>同一版本内选 1–6 段，最多 12000 字。这里只更新本题选段，已出题目和原答不变。</p>
        <div class="actions"><label>起始段${field("supportFirst",Math.min(...bounds))}</label>
        <label>结束段${field("supportLast",Math.max(...bounds))}</label></div>
        <div id="supportPreview" class="quoted"></div>${button("supplement","保存本题选段","primary")}`);
      const show = () => {
        const start = $("#supportFirst").valueAsNumber, end = $("#supportLast").valueAsNumber;
        $("#supportPreview").textContent = start >= 1 && end <= doc.spans.length && start <= end && end-start<6
          ? doc.spans.slice(start-1,end).map(s => "P"+s.number+"　"+chars.slice(s.start,s.end).join("")).join("\n\n")
          : "请选取有效的 1–6 段。";
      };
      $("#supportFirst").oninput = $("#supportLast").oninput = show;
      show();
      return;
    }
    case "supplement":
      return go("supplement",{target:run.id,revision:run.revision,first:$("#supportFirst").valueAsNumber,
        last:$("#supportLast").valueAsNumber});
    case "beginReview":
      return go("teach", { target:run.id, revision:run.revision, order:[0], goals:[run.units[0].goal] });
    case "diagnoseUnit":
    case "direct":
    case "teach": {
      const units = [...document.querySelectorAll(".unit")];
      const first = units.findIndex(u => u.dataset.index === value) + 1;
      if (action === "direct" && !$("#objective").value.trim()) return alertUser("请先写下具体问题。");
      return go("teach", { diagnose: action === "diagnoseUnit", target: run.id, revision: run.revision,
        text: action === "direct" ? $("#objective").value : "",
        first: action === "direct" ? 1 : first,
        order: units.map(u => Number(u.dataset.index)),
        goals: units.map(u => u.querySelector("input").value),
      });
    }
    case "revisit":
      return question(run, run.evidence.at(-1).events[Number(value)].text);
    case "question":
    case "later":
      await flush();
      return go(action, { target: run.id, revision: run.revision,
        text: $("#question").value || (action === "question" && run.provider === "offline" ? "换个例子" : "") });
    case "fillExample": {
      const field = $("#material");
      const example = value === "stamps" ? "每集满 8 枚印章可兑换一张书签。" : "stock = 24\nstock -= 7\nstock += 2\nprint(stock)";
      if (field.value.length + example.length + 2 > field.maxLength) return alertUser("资料过长，请分段导入。");
      const original = originalFile ?? field.value;
      originalFile = original ? original + "\n\n" + example : example;
      field.value = originalFile;
      field.focus();
      return;
    }
    case "import":
      return go("import", {
        text: originalFile ?? $("#material").value,
        choice: $("#filename").value,
      });
    case "prevPDF":
    case "nextPDF":
    case "rangePDF":
    case "saveMorePDF":
    case "prevText":
    case "nextText":
    case "switchText":
    case "saveMoreText": {
      const pdf = action.endsWith("PDF");
      let saved = "";
      try {
        if (action.startsWith("saveMore")) {
          const choice = $(pdf ? "#pdfName" : "#filename").value;
          const fields = pdf ? {pages:selectedPages()} : {text:originalFile ?? $("#material").value};
          if (pdf && !fields.pages.length) return alertUser("请勾选至少一页有正文的资料。");
          await api("action", command(pdf ? "importPDF" : "import", {choice, ...fields}));
          saved = "已保存 " + (choice || "未命名资料") + "。";
          const data = await api("home");
          if (!$("#libraryItems")) return;
          $("#libraryItems").innerHTML = libraryItems(data.sources);
        }
        if (pdf) return await switchPDF(action, saved);
        if (action === "switchText" && !$("#batchIndex").reportValidity()) return;
        if (!saved && (originalFile !== batches.text || $("#filename").value !== batches.name)
            && !confirm("换批将放弃未保存的编辑，继续吗？")) return;
        const index = action === "switchText" ? $("#batchIndex").valueAsNumber - 1
          : batches.index + (action === "prevText" ? -1 : 1);
        originalFile = await showText(batches, index, saved);
      } catch (error) {
        alertUser(saved + error.message);
      }
      return;
    }
    case "savePDF": {
      const pages = selectedPages();
      if (!pages.length) return alertUser("请勾选至少一页有正文的资料。");
      return go("importPDF",{choice:$("#pdfName").value, pages});
    }
    case "find": {
      const output = $("#hits");
      const result = await api("action",command("search",{target:source.id,text:$("#query").value,
        first:Number($("#first").value), last:Number($("#last").value)}));
      output.innerHTML = hitsList(result.hits);
      return;
    }
    case "locate": {
      document.querySelector(".located")?.classList.remove("located");
      const item = document.getElementById("P"+value);
      item.classList.add("located");
      item.scrollIntoView({block:"center"});
      return;
    }
    case "onlySpan":
    case "nearby": {
      const margin = action === "nearby" ? 1 : 0;
      return go("range",{target:source.id, first:Math.max(1,Number(value)-margin),
        last:Math.min(source.spans.length,Number(value)+margin)});
    }
    case "source":
      return navigate("source/" + value);
    case "range":
      return go("range", {
        target: source.id,
        first: Number($("#first").value),
        last: Number($("#last").value),
      });
    case "deleteSource":
      if (confirm("永久删除这一版资料和所有关联课堂、草稿、作答与用量记录？"))
        return go("deleteSource", { target: value });
      return;
    case "reviewPack":
      return reviewPack(run, value==="" ? undefined : Number(value));
    case "conversationPack":
      return conversationPack(run);
    case "jumpEvidence":
      close();
      document.getElementById("exercise-"+value)?.scrollIntoView({block:"center"});
      return;
    case "packPreview": {
      const fields = [...document.querySelectorAll(".pack input:checked")];
      if (!fields.length) return alertUser("请先勾选至少一项。");
      const selected = Object.fromEntries(fields.map(f => [f.value, redact(f.closest(".pack").querySelector("textarea").value)]));
      const text = JSON.stringify(selected, null, 2);
      return modal("复核包预览", `<p>仅下载下方内容。请核对遮盖结果，文件由你保管。</p>
        <pre class="summary">${escape(text)}</pre>` + button("download", "下载到本机", "primary", "file", "review"));
    }
    case "exportPreview": {
      const summary = {
        课程: run.provider ? "资料课" : run.name,
        进度: run.number + "/" + run.total,
        记录: run.evidence.map((e, i) => ({ 练习: run.provider ? i + 1 : e.title, 状态: e.tags })),
      };
      const text = JSON.stringify(summary, null, 2);
      modal(
        "脱敏预览",
        `<p>仅导出内置课名、练习标题和状态。不会包含原答、草稿、异议、资料或标识符。</p><pre class="summary">${escape(text)}</pre>` +
          button("download", "下载到本机", "primary", "file"),
      );
      return;
    }
    case "download": {
      const a = document.createElement("a");
      const url = URL.createObjectURL(
        new Blob([$("#panel .summary").textContent], {
          type: "application/json",
        }),
      );
      a.href = url;
      a.download = value === "review" ? "zhistep-review.json" : "zhistep-summary.json";
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      close();
      return;
    }
    case "progress":
      return modal("学习记录", (run.learning ? teacher.learning(run) +
        button("conversationPack","导出课堂片段","outline","file") : "") + progress(run));
    case "talkSources":
    case "sources":
      return modal(
        "定位原文",
        `<p>${run.provider ? "选段快照" : "自拟示例"} · ${escape((action==="talkSources" ? run.talks?.[value] : run.transcript?.[value])?.version || run.version || run.name)}</p>` +
          ((action==="talkSources" ? run.talks?.[value] : run.transcript?.[value])?.sources || run.sources)
            .map(
              (s) =>
                `<div class="snippet selected"><b>${escape(s.id)}${pageLabel(s)}${s.version ? ` · v${s.version} [${s.start}, ${s.end})` : ""}</b><p class="quoted">${escape(s.text)}</p></div>`,
            )
            .join(""),
      );
    case "simulateMenu":
      return simulate(run);
    case "ask":
      return run.provider ? question(run) : ask();
    case "review":
      return modal(
        "本地人工复核",
        `<p>请先核对原答和材料。确认原判只恢复原有记录，核实撤销会取消本题的判定并保留历史。证据不足时请保持冻结。</p>` +
          button("retain", "确认原判", "row") +
          button("void", "核实撤销", "row danger") +
          button("close", "继续待澄清", "row"),
      );
    case "reveal":
      if (!confirm("查看答案会结束本题，之后只能查看例解或换题。确定查看？"))
        return;
      action = "solution";
      break;
    case "skip":
      if (!confirm("将本题移入待复习，不计错？")) return;
      break;
    case "recheck":
      if ($("#objection").value.trim()) return alertUser("请先保存异议说明，或清空这段未提交的草稿。");
      break;
    case "hint":
      if (run.hintLevel >= 2) {
        close();
        alertUser("已经看过两级提示，可以换个例子或查看答案。");
        return;
      }
      break;
  }
  await flush();
  const text =
    action === "submit"
      ? $("#draft").value
      : ["object", "clarify"].includes(action)
        ? $("#objection").value
        : "";
  return go(action === "simulate" ? "submit" : action, {
    target: run.id,
    revision: run.revision,
    text,
    choice: value || "",
  });
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-do]");
  if (mapJob && b?.dataset.do === "cancelMap") {
    const visit = page;
    await cancelMap();
    busy = false;
    if (visit === page) {
      await route();
      alertUser("已停止后续规划。已发送的请求可能计费，已完成的批次会保留。");
    }
    return;
  }
  if (waiting && ["pause", "cancel", "revoke"].includes(b?.dataset.do)) return interrupt(b.dataset.do);
  if (mapJob && ["mapMeter","close","diagnostics"].includes(b?.dataset.do))
    return act(b.dataset.do,b.dataset.value).catch(()=>alertUser("暂时无法读取用量。"));
  if (!b || busy) return;
  if (b.dataset.do !== "diagnostics") alternateUsage = null;
  busy = true;
  notice.hidden = true;
  const field = $("#draft") || $("#objection");
  if (field) field.readOnly = true;
  b.disabled = true;
  try {
    await act(b.dataset.do, b.dataset.value);
  } catch (err) {
    alertUser(err.permanent ? err.message : "暂时无法保存，请重试。", () =>
      act(b.dataset.do, b.dataset.value),
    );
  } finally {
    busy = false;
    b.disabled = false;
    if (field) field.readOnly = false;
  }
});
document.addEventListener("keydown", (e) => {
  if (e.target.id === "draft" && !e.target.readOnly && e.key === "Tab" && !e.shiftKey && !e.ctrlKey) {
    const field = e.target;
    e.preventDefault();
    field.setRangeText("    ",field.selectionStart,field.selectionEnd,"end");
    field.dispatchEvent(new Event("input",{bubbles:true}));
    return;
  }
  if (
    e.key === "Enter" &&
    (e.ctrlKey || e.metaKey) &&
    e.target.id === "draft" &&
    !e.isComposing
  ) {
    e.preventDefault();
    $(run?.provider==="deepseek" ? '[data-do="speak"]' : '[data-do="submit"]')?.click();
  }
});
route();
