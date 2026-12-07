// The app runs `tranibor-outpost personal enrol --json` and shows what it printed; the person approves in the
// browser, on the platform's own page. This window holds no secret: the codes and the fingerprint are public.
const form = document.getElementById("form");
const codes = document.getElementById("codes");
const message = document.getElementById("message");
const claude = document.getElementById("claude");
const invoke = window.__TAURI_INTERNALS__.invoke;
let timer = null;

async function look() {
  const view = await invoke("hosted_state");
  codes.hidden = view.phase !== "waiting" || !view.user_code;
  document.getElementById("user-code").textContent = view.user_code;
  document.getElementById("fingerprint").textContent = view.fingerprint;
  message.className = view.phase === "failed" ? "error" : "";
  message.textContent = view.phase === "running" ? "This computer is your runner." : view.message;
  claude.textContent = view.claude ? "Claude: " + view.claude : "";
  if (view.phase === "running" || view.phase === "failed") {
    clearInterval(timer);
    form.hidden = view.phase === "running";
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  message.className = "";
  message.textContent = "Contacting the platform...";
  try {
    await invoke("join_hosted", {
      url: document.getElementById("url").value,
      org: document.getElementById("org").value,
    });
    clearInterval(timer);
    timer = setInterval(look, 1000);
  } catch (refusal) {
    message.className = "error";
    message.textContent = String(refusal);
  }
});
