// The token goes to one command of the app, which writes it to the runner's standard input.
// It is kept in the field and nowhere else: not in storage, not in a URL, not in the console.
const form = document.getElementById("form");
const field = document.getElementById("token");
const message = document.getElementById("message");
const invoke = window.__TAURI_INTERNALS__.invoke;

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  message.className = "";
  message.textContent = "Connecting...";
  const token = field.value;
  field.value = "";
  try {
    await invoke("submit_claude_token", { token });
    await invoke("close_window");
  } catch (refusal) {
    message.className = "error";
    message.textContent = String(refusal);
  }
});
