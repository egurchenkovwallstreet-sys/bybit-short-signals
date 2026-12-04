/* NW Bybit — WebSocket snapshot + вкладка НВ */

let socket = null;
let wsBackoffMs = 800;
let wsReconnectTimer = null;
let wsPingTimer = null;
let wsOpen = false;

const state = { demo: false };

const tooltip = document.getElementById("tooltip");

document.querySelectorAll(".tab").forEach((button) => {
  button.addEventListener("click", () => showTab(button.dataset.tab));
});

function updateLinkState() {
  const el = document.getElementById("link-state");
  if (!el) return;
  if (!wsOpen) {
    el.textContent = "переподключение…";
    return;
  }
  el.textContent = state.demo ? "пример, Redis недоступен" : "живой поток";
}

function setDemo(demo) {
  state.demo = !!demo;
  const banner = document.getElementById("demo-banner");
  if (banner) banner.hidden = !demo;
  updateLinkState();
}

function showTab(name) {
  if (tooltip) tooltip.hidden = true;
  document.querySelectorAll(".tab").forEach((button) => {
    button.classList.toggle("active", button.dataset.tab === name);
  });
  const em6View = document.getElementById("view-em6-bybit");
  if (em6View) em6View.hidden = name !== "em6-bybit";
  if (name === "em6-bybit" && window.em6Bybit) {
    requestAnimationFrame(() => window.em6Bybit.onTab());
  }
}

function connectSocket() {
  if (socket && (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING)) {
    return;
  }
  if (wsReconnectTimer) {
    clearTimeout(wsReconnectTimer);
    wsReconnectTimer = null;
  }
  if (socket) {
    socket.onclose = null;
    socket.onerror = null;
    try {
      socket.close();
    } catch (_err) {
      /* ignore */
    }
  }
  if (wsPingTimer) {
    clearInterval(wsPingTimer);
    wsPingTimer = null;
  }

  socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  window.signalSocket = socket;

  socket.addEventListener("open", () => {
    wsBackoffMs = 800;
    wsOpen = true;
    window.em6WsLive = true;
    updateLinkState();
    wsPingTimer = setInterval(() => {
      if (socket && socket.readyState === WebSocket.OPEN) {
        socket.send(JSON.stringify({ type: "ping" }));
      }
    }, 25000);
  });

  socket.addEventListener("close", () => {
    wsOpen = false;
    window.em6WsLive = false;
    if (wsPingTimer) {
      clearInterval(wsPingTimer);
      wsPingTimer = null;
    }
    updateLinkState();
    wsReconnectTimer = setTimeout(connectSocket, wsBackoffMs);
    wsBackoffMs = Math.min(wsBackoffMs * 1.6, 12000);
  });

  socket.addEventListener("error", () => {
    wsOpen = false;
    updateLinkState();
  });

  socket.addEventListener("message", (event) => {
    const message = JSON.parse(event.data);
    if (message.type === "snapshot") {
      setDemo(message.demo);
      if (window.em6Bybit) {
        if (message.em6_bybit) {
          window.em6Bybit.onSnapshot(message.em6_bybit);
        } else {
          window.em6Bybit.onTab();
        }
      }
    } else if (message.type === "em6_bybit") {
      if (window.em6Bybit) window.em6Bybit.onSnapshot(message.data);
    }
  });
}

connectSocket();
showTab("em6-bybit");