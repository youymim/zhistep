// Measure visible study intervals separately from pauses, background tabs and model waits.
export function studyClock(send, onLimit, onError) {
  let waiting = false;
  let session, pending = Promise.resolve(), last = performance.now(), activity = last;
  function sample() {
    const now = performance.now(), ms = now - last;
    last = now;
    if (!session || session.sleep || waiting || ms > 30000 || now - activity > 180000) return;
    session.ms += ms;
    session.left -= ms;
    if (session.left <= 0 && !session.notified) {
      session.notified = true;
      session.sleep = true;
      const old = session;
      flush().then(() => {
        if (session === old) onLimit();
      });
    }
  }
  function flush() {
    const elapsed = Math.min(30000, Math.floor(session?.ms || 0));
    if (elapsed) {
      const fields = { ...session.fields, first: elapsed };
      session.ms -= elapsed;
      pending = pending.then(() => send(fields)).catch(onError);
    }
    return pending;
  }
  function enter(fields, seconds) {
    last = activity = performance.now();
    waiting = false;
    // Free study has no reminder. Resuming after today's reminder must also stay quiet.
    session = { fields, left: seconds > 0 ? seconds * 1000 : Infinity, ms: 0, sleep: document.hidden };
  }
  function stop() {
    sample();
    const sent = flush();
    session = null;
    return sent;
  }
  function suspend(value) {
    sample();
    waiting = value;
    if (session && !value) session.sleep = document.hidden;
    if (value) flush();
  }
  for (const event of ["pointerdown", "keydown", "scroll"])
    document.addEventListener(event, () => { activity = performance.now(); }, {passive:true});
  document.addEventListener("visibilitychange", () => {
    sample();
    if (session && !session.notified) session.sleep = document.hidden;
    if (document.hidden) flush();
  });
  window.addEventListener("pagehide", stop);
  setInterval(() => {
    sample();
    if (session?.ms >= 5000) flush();
  }, 500);
  return { enter, stop, suspend };
}
