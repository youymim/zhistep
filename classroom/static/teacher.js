import { escape as e, button as b, icon, modal, nextLesson } from "./ui.js";
import { conversationEvents, corner, outline } from "./study.js";

function rich(value) {
  return String(value).split(/(```[^\n]*\n[\s\S]*?\n```)/g).map((text, i) => {
    if (!text) return "";
    if (!(i%2)) return `<p class="quoted">${e(text).replace(/`([^`\n]+)`/g,"<code>$1</code>")}</p>`;
    const lines = text.slice(text.indexOf("\n")+1,-4).split("\n");
    const code = lines.map(line => e(line).replace(/\b(def|class|return|int|if|else|for|while|in|print|cout|append|clear|let|const|var|function|import|\d+)\b/g,
      x => `<b class="${/^\d/.test(x) ? "number" : "verb"}">${x}</b>`)).join("\n");
    const block = `<div class="code"><small>静态阅读</small><pre><code>${code}</code></pre></div>`;
    return lines.length > 14 ? `<details><summary>展开 ${lines.length} 行代码</summary>${block}</details>` : block;
  }).join("");
}

function speech(text, student=false, desc="") {
  if (!text) return "";
  return `<article class="${student ? "student" : "teacher"}">
    <small>${student ? "我" : "知阶老师"}${desc ? " · "+e(desc) : ""}</small>${rich(text)}</article>`;
}

function lecture(r, before) {
  return r.talks.map((talk, i) => talk.before !== before ? "" : `<section class="exchange">
    <div class="line"><h2>${e(talk.title)}</h2>${b("talkSources","出处","link","book",i)}</div>
    ${speech(talk.text)}
    ${talk.events.filter(v=>v.kind!=="未判定草稿").map(v=>speech(v.text,v.kind==="插话")).join("")}
    </section>`).join("");
}

function transcript(r) {
  const canReview = !r.paused && !r.reading && !r.followup && !r.canDefer && r.state!=="awaitLesson";
  return r.transcript.map((part, i) => {
    const current = r.evidence[i], task = part.task;
    const title = i === r.transcript.length - 1 ? "h1" : "h2";
    return lecture(r,i)+`<section class="exchange" id="exercise-${i}"><div class="line">
      <${title}>${e(current.title)}</${title}>
      ${part.sources.length ? b("sources","出处","link","book",i) : ""}</div>
      ${speech(task.explanation)}<div class="question">${rich(task.exercise)}</div>
      ${conversationEvents(current.events).map(event => {
        if (event.verdict) return speech(event.text,true,event.kind)+speech(event.feedback,false,event.assisted?"受助作答":"反馈");
        if (["异议","追问","插话","异议说明","澄清补答"].includes(event.kind)) return speech(event.text,true);
        if (["未判定草稿","稍后再看","异议草稿"].includes(event.kind)) return "";
        return speech(event.text,false,event.kind==="老师" ? "" : event.kind);
      }).join("")}
      ${canReview && ["passed","feedback","open","shown"].includes(part.state) && current.events.some(v=>v.verdict)
        ? b("challenge","质疑判定","link","",i) : ""}
      ${part.state==="pending" ? `<div class="pending">原判已冻结，保留原答。
        ${part.deferred && canReview ? b("resumeReview","继续核对","link","",i) : ""}
        ${b("manualReview","人工核对","link","",i)}</div>` : ""}
      </section>`;
  }).join("");
}

export function learning(r, compact=false) {
  const {verified=[], to_verify=[], pending=[], summary=[]} = r.learning || {};
  if (!verified.length && !to_verify.length && !pending.length && !summary.length) return "";
  const evidence = (title, rows, detail) => !rows.length ? "" : `<section class="evidence-list"><h3>${title}</h3>${rows.slice(compact?-2:-10).reverse().map(item=>
    `<div><strong>${e(item.task)}</strong><p>${e(detail(item))}</p>${compact ? "" :
    b("jumpEvidence","查看第 "+item.step+" 次练习","link","",item.step-1)}</div>`).join("")}</section>`;
  return `<div class="learning">
    ${evidence("已独立做到",verified,item=>item.from_check ?
      "之前要核对的地方是“"+item.from_check+"”。这次在新情境中独立完成。" : item.feedback)}
    ${evidence("下次怎样验证",to_verify,item=>item.check)}
    ${evidence("暂挂核对",pending,()=>"原答与原判已保留，暂不作为掌握证据。")}
    ${!compact && summary.length ? `<details class="saved"><summary>老师参考的课堂摘要</summary>
      <p>按本课记录整理。较早的对话保留在课堂里，不会整段反复发送。</p>${summary.map(item=>
        `<p><b>${e(item.task)}</b> · ${e(item.kind)}<br>${e(item.text)}</p>`).join("")}</details>` : ""}
  </div>`;
}

// The last exercise can itself be deferred while an earlier one is being reviewed.
// Rendering, autosave and close must all address the same draft.
export function draftSlot(r) {
  if (r.reading) return "readDraft";
  if (r.reviewingStep) return "asideDraft";
  if (r.state === "pending") return "objectionDraft";
  return r.aside ? "asideDraft" : "draft";
}

export function classroom(r, dashboard) {
  const last = r.usage.calls.at(-1);
  const expected = {plan:["plan"],extend:["plan"],beginGuided:["lesson"],advance:["lesson"],
    assess:["grade"],verify:["grade","review"]};
  const problem = r.failure || (expected[r.followup]?.includes(last?.action) && last.reason && last.message);
  const first = !r.transcript.length;
  const pending = r.followup;
  let body = transcript(r) + lecture(r,r.transcript.length);
  let controls = "";
  if (r.finished) {
    const next = dashboard && nextLesson(dashboard);
    body += `<section class="closing"><h2>本课小结</h2>
      <p>${first && !r.talks.length ? "本节以背景知识为主，先不出题。" : "这次学到这里。可以回看刚才的对话，或查看记录与后续复习。"}</p>
      ${learning(r,true)}
      ${r.held.length ? "<p>资料待补 · "+e(r.held.join("、"))+"</p>" : ""}
      ${next ? `<div class="saved"><small>${e(next.source)}</small><strong>${e(next.title)}</strong>
        <p>${e(next.note)}</p>${b(next.action,next.label,"primary","arrow",next.value)}</div>` : ""}
      ${b("progress","查看记录","outline")}${b("calendar","查看学习计划")}${b("home","返回首页")}</section>`;
  } else if (r.paused) {
    controls = `<p>已暂停 · 进度保存在本机</p>${b("resume","恢复学习","primary")}`;
  } else if (!r.authorized) {
    controls = `<p>${r.reviewReady ? "变式复测，先独立尝试。" : "课堂已保存。联网前请先核对本课的发送范围。"}</p>${b("authorize","授权上课","primary")}`;
  } else if (r.state==="awaitLesson") {
    controls = `<strong>${e(r.title)}</strong><p>${e(r.issue?.need || "可以接着讲下一部分。")}</p>
      ${b("loadUnit",r.issue ? "重新备课" : "开始下一目标","primary")}
      ${r.issue ? b("pickSupport","重新选段")+b("parkUnit","暂存并继续") : ""}`;
  } else if (pending) {
    const phase = {plan:"这部分还没备好",beginGuided:problem ? "本节已备好，第一道题还没生成成功" : "本节已备好，可以开始上课",advance:"进度已保存，还需准备下一题",
      assess:"已收到你的回答，尚未判定",verify:"已冻结原判，等待复核",extend:"已保存进度，准备接着讲",finish:"已完成这部分"}[pending];
    const detail = problem ? e(problem).replace(phase+"。","") : "";
    controls = `<p role="status">${phase}。${detail}</p>
      ${pending === "assess" ? `<p class="quoted">${e(r.pendingAnswer)}</p>${b("discardAnswer","取回答案") }` : ""}
      ${b("proceed",problem ? "重试这一步" : "继续上课","primary","arrow")}
      ${r.canDefer ? b("defer","先放着") : ""}${problem ? b("diagnostics","复制脱敏诊断") : ""}`;
  } else {
    const slot = draftSlot(r), aside = slot === "asideDraft";
    const saved = r[slot];
    controls = `<div class="line"><label for="draft">${r.reading ? "可以继续听，也可以随时提问" :
      r.reviewingStep ? "正在核对第 "+e(r.reviewingStep)+" 次练习 · 当前草稿已保留" :
      aside ? "先插话 · 作答草稿已暂存" : r.canDefer ? "待核对 · 可以先放着" : "等你思考"}</label>
      <small id="save" role="status">草稿自动保存</small></div>
      <textarea id="draft" aria-label="课堂输入" maxlength="4000" rows="3"
       placeholder="回答、提问，或告诉老师想怎么学…">${e(saved || "")}</textarea>
      <div class="line"><div class="actions">
        ${r.reading ? b("continueTalk","继续","","arrow") : r.canDefer ? b("defer","先放着") : aside ? b("resumeTask","接着做","","back") : b("aside","插话","","chat")}
        ${r.reading ? b("tools","更多") : b("options","更多")}</div>
        <div class="actions"><small class="keys">Ctrl + Enter</small>${b("speak","发送","primary","arrow")}</div></div>`;
  }
  return `<div class="stream"><div class="line course-title"><small>${e(r.name)}</small>${b("tools","课堂笔记与设置","link","pen")}</div>
    <div id="thread">${body}</div>
    ${controls ? `<section class="composer">${controls}</section>` : ""}${corner(r)}</div>`;
}

export function tools(r) {
  modal("课堂笔记与设置", `${b("progress","学习证据与课堂摘要","row","list")}<label>记一笔<textarea id="note" rows="2" maxlength="4000"></textarea></label>
    ${b("note","保存笔记","outline")}
    ${r.notes.map(n=>`<p class="quoted">${e(n.text)}</p>`).join("")}
    <label>本课长期偏好<input id="preference" maxlength="100" placeholder="例如，以后尽量用 Java 举例" value="${e(r.preference)}"></label>
    ${b("preference","保存偏好","outline")}${b("forget","清除偏好")}
    ${r.guide && !r.route && !r.blind && !r.finished && !r.paused && r.authorized && !r.followup &&
       (r.reading || ["open","feedback"].includes(r.state)) && !r.canDefer ?
       b("chapterList","切换章节","row","book") : ""}
    ${outline(r)}
    <div class="actions">${b("reminders","休息提醒","","clock")}${b("zoom","调整字号")}
    ${r.authorized ? b("revoke","撤回本课授权","danger") : ""}</div>`);
}

export function options(r) {
  modal("更多", `${!r.canDefer && r.blind ? b("coach","转入讲解","row") : ""}
    ${!r.canDefer && !r.blind && r.state!=="pending" ? b("solution","看例解 · 标记受助","row","hint") : ""}
    ${!r.canDefer && r.state!=="pending" ? b("passTask","跳过这题","row","arrow") : ""}
    ${b("progress","学习记录与复核","row","list")}${b("tools","课堂笔记与设置","row","pen")}
    ${b("revoke","撤回本课授权","row danger")}`);
}
