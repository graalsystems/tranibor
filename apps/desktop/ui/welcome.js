const form = document.getElementById("form");
const message = document.getElementById("message");
const invoke = window.__TAURI_INTERNALS__.invoke;

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  message.className = "";
  message.textContent = "Setting up. This can take a few minutes the first time.";
  try {
    await invoke("submit_owner_email", { email: document.getElementById("email").value });
    await invoke("close_window");
  } catch (refusal) {
    message.className = "error";
    message.textContent = String(refusal);
  }
});
