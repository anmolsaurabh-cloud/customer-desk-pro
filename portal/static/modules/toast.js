import { svgIcon } from "/modules/icons.js";

let stackEl = null;

function ensureStack() {
  if (!stackEl) {
    stackEl = document.getElementById("toastStack");
    if (!stackEl) {
      stackEl = document.createElement("div");
      stackEl.id = "toastStack";
      stackEl.className = "toast-stack";
      document.body.appendChild(stackEl);
    }
  }
  return stackEl;
}

export function showToast(msg, kind = "info") {
  const stack = ensureStack();
  const pill = document.createElement("div");
  pill.className = "toast-pill";
  const iconName = kind === "ok" ? "check" : kind === "err" ? "alert" : "sparkles";
  const ic = svgIcon(iconName, 17);
  ic.style.color = kind === "ok" ? "var(--success)" : kind === "err" ? "var(--danger)" : "var(--accent)";
  const txt = document.createElement("span");
  txt.textContent = String(msg || "");
  pill.append(ic, txt);
  stack.appendChild(pill);
  setTimeout(() => {
    pill.style.opacity = "0";
    pill.style.transform = "translateY(8px)";
    pill.style.transition = "all 0.2s ease";
    setTimeout(() => pill.remove(), 220);
  }, 3200);
}

export function attachSpotlightFX(root = document) {
  root.addEventListener("pointermove", (ev) => {
    const tile = ev.target && ev.target.closest ? ev.target.closest(".fx-tile") : null;
    if (!tile) return;
    const r = tile.getBoundingClientRect();
    tile.style.setProperty("--mx", `${ev.clientX - r.left}px`);
    tile.style.setProperty("--my", `${ev.clientY - r.top}px`);
  });
}
