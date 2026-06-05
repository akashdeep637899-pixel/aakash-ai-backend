const form = document.querySelector("#chat-form");
const input = document.querySelector("#message-input");
const messages = document.querySelector("#messages");
const sendButton = document.querySelector("#send-button");
const clearButton = document.querySelector("#clear-button");
const modeSelect = document.querySelector("#mode-select");
const apiStatus = document.querySelector("#api-status");
const liveStatus = document.querySelector("#live-status");
const chatCount = document.querySelector("#chat-count");
const promptButtons = document.querySelectorAll(".prompt-chip");

let pendingBubble = null;

function addMessage(text, type) {
  const bubble = document.createElement("div");
  bubble.className = `message ${type}`;

  const meta = document.createElement("div");
  meta.className = "message-meta";
  meta.textContent = type === "user" ? "You" : type === "error" ? "Error" : "Aakash AI";
  bubble.appendChild(meta);

  const paragraph = document.createElement("p");
  paragraph.textContent = text;
  bubble.appendChild(paragraph);

  if (type === "ai") {
    const copyButton = document.createElement("button");
    copyButton.className = "copy-button";
    copyButton.type = "button";
    copyButton.textContent = "Copy";
    copyButton.addEventListener("click", async () => {
      await navigator.clipboard.writeText(text);
      copyButton.textContent = "Copied";
      setTimeout(() => {
        copyButton.textContent = "Copy";
      }, 1200);
    });
    bubble.appendChild(copyButton);
  }

  messages.appendChild(bubble);
  messages.scrollTop = messages.scrollHeight;
  return bubble;
}

function setBusy(isBusy) {
  sendButton.disabled = isBusy;
  input.disabled = isBusy;
  liveStatus.textContent = isBusy ? "Thinking" : "Ready";
  sendButton.textContent = isBusy ? "Wait" : "Send";
}

function showThinking() {
  pendingBubble = addMessage("Soch raha hoon...", "ai thinking");
}

function hideThinking() {
  if (pendingBubble) {
    pendingBubble.remove();
    pendingBubble = null;
  }
}

function updateCount(count) {
  chatCount.textContent = `${count} chat${count === 1 ? "" : "s"}`;
}

async function sendMessage(message) {
  const response = await fetch("/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message, mode: modeSelect.value }),
  });

  const data = await response.json();
  if (!response.ok) {
    throw new Error(data.error || "AI response did not arrive.");
  }
  return data;
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const message = input.value.trim();
  if (!message) return;

  addMessage(message, "user");
  input.value = "";
  input.focus();
  setBusy(true);
  showThinking();

  try {
    const data = await sendMessage(message);
    hideThinking();
    addMessage(data.answer, "ai");
    updateCount(data.historyCount || 0);
  } catch (error) {
    hideThinking();
    addMessage(error.message, "error");
  } finally {
    setBusy(false);
  }
});

input.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    form.requestSubmit();
  }
});

clearButton.addEventListener("click", async () => {
  await fetch("/api/reset", { method: "POST" });
  messages.innerHTML = "";
  addMessage("Chat cleared. Starting fresh.", "ai");
  updateCount(0);
  input.focus();
});

promptButtons.forEach((button) => {
  button.addEventListener("click", () => {
    input.value = button.dataset.prompt;
    input.focus();
  });
});

async function loadStatus() {
  try {
    const response = await fetch("/api/status");
    const data = await response.json();
    apiStatus.textContent = data.hasKey ? "API connected" : "API key missing";
    apiStatus.classList.toggle("warning", !data.hasKey);
    updateCount(data.historyCount || 0);
  } catch {
    apiStatus.textContent = "Server offline";
    apiStatus.classList.add("warning");
  }
}

loadStatus();

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  });
}
