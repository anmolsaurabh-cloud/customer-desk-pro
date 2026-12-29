import { createEmptyVaultArt, docTypeArt, svgIcon } from "/modules/icons.js";

const _thumbCache = new Map();
let _activeMenu = null;

export function invalidateThumbCache(uid) {
  const prefix = `${uid}:`;
  for (const k of _thumbCache.keys()) {
    if (k.startsWith(prefix)) {
      URL.revokeObjectURL(_thumbCache.get(k));
      _thumbCache.delete(k);
    }
  }
}

export function clearThumbCache() {
  for (const u of _thumbCache.values()) URL.revokeObjectURL(u);
  _thumbCache.clear();
}

export function closeContextMenu() {
  if (_activeMenu) {
    _activeMenu.remove();
    _activeMenu = null;
  }
}

document.addEventListener("click", (e) => {
  if (_activeMenu && !_activeMenu.contains(e.target)) closeContextMenu();
});

export function showSkeletons(container, viewMode) {
  container.textContent = "";
  container.className = viewMode === "list" ? "docs-list" : viewMode === "tile" ? "docs-tile" : "docs-grid";
  const count = viewMode === "list" ? 5 : 6;
  for (let i = 0; i < count; i++) {
    const sk = document.createElement("div");
    sk.className = "skeleton-card";
    if (viewMode === "list") sk.style.height = "62px";
    else if (viewMode === "tile") sk.style.height = "102px";
    container.appendChild(sk);
  }
}

function loadThumbnailInto(doc, imgEl, state) {
  const uid = doc.doc_uid;
  const ver = doc.version_num || 1;
  const tkey = `${uid}:${ver}`;
  const cached = _thumbCache.get(tkey);
  if (cached) {
    imgEl.src = cached;
    imgEl.classList.remove("hidden");
    return;
  }
  const low = String(doc.ext || "").toLowerCase();
  const baseUrl = low === ".pdf"
    ? `/api/documents/${encodeURIComponent(uid)}/preview-image?page=1&v=${encodeURIComponent(ver)}`
    : [".png", ".jpg", ".jpeg", ".webp", ".bmp"].includes(low)
      ? `/api/documents/${encodeURIComponent(uid)}/file?v=${encodeURIComponent(ver)}`
      : "";
  if (!baseUrl) return;
  const hdrs = {};
  if (state && state.unlockedTokens && state.unlockedTokens.size > 0) {
    hdrs["X-Folder-Tokens"] = Array.from(state.unlockedTokens.values()).join(",");
  }
  fetch(baseUrl, { credentials: "same-origin", headers: hdrs })
    .then((r) => (r.ok ? r.blob() : null))
    .then((blob) => {
      if (!blob || blob.size > 4 * 1024 * 1024) return;
      const objUrl = URL.createObjectURL(blob);
      _thumbCache.set(tkey, objUrl);
      imgEl.src = objUrl;
      imgEl.classList.remove("hidden");
    })
    .catch(() => {});
}

function openDocMenu(anchorBtn, doc, handlers) {
  closeContextMenu();
  const menu = document.createElement("div");
  menu.className = "ctx-menu";
  const actions = [
    { icon: "eye", label: "Preview", fn: () => handlers.onPreview(doc) },
    ...(String(doc.ext || "").toLowerCase() !== ".txt" ? [{ icon: "sliders", label: "Edit in Studio", fn: () => handlers.onStudio(doc) }] : []),
    { icon: "edit", label: "Rename / Move", fn: () => handlers.onEdit(doc) },
    { icon: "download", label: "Download", fn: () => handlers.onDownload(doc) },
    { icon: "trash", label: "Delete", danger: true, fn: () => handlers.onDelete(doc) },
  ];
  for (const act of actions) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = `ctx-item${act.danger ? " danger" : ""}`;
    b.appendChild(svgIcon(act.icon, 15));
    const span = document.createElement("span");
    span.textContent = act.label;
    b.appendChild(span);
    b.addEventListener("click", (ev) => {
      ev.stopPropagation();
      closeContextMenu();
      act.fn();
    });
    menu.appendChild(b);
  }
  document.body.appendChild(menu);
  const r = anchorBtn.getBoundingClientRect();
  const mr = menu.getBoundingClientRect();
  menu.style.top = `${Math.min(window.innerHeight - mr.height - 12, r.bottom + 6)}px`;
  menu.style.left = `${Math.max(12, Math.min(window.innerWidth - mr.width - 12, r.right - mr.width))}px`;
  _activeMenu = menu;
}

export function renderVaultDocs(container, docs, state, handlers) {
  container.textContent = "";
  const mode = state.viewMode || "grid";
  container.className = mode === "list" ? "docs-list" : mode === "tile" ? "docs-tile" : "docs-grid";
  if (state.selectedIds.size > 0) container.classList.add("multi-active");

  if (!docs.length) {
    container.className = "";
    if (handlers.onRenderLockedBanner && handlers.onRenderLockedBanner(container)) return;
    container.appendChild(createEmptyVaultArt("No documents yet", "Tap Upload or switch filters"));
    return;
  }

  for (const doc of docs) {
    const uid = doc.doc_uid;
    const isSel = state.selectedIds.has(uid);
    const card = document.createElement("div");
    card.className = `doc-card fx-tile ${mode === "list" ? "doc-card-list" : mode === "tile" ? "doc-card-tile" : "doc-card-grid"}${isSel ? " selected" : ""}`;

    // Long-press 450ms enters multi-select
    let lpTimer = null;
    let longPressed = false;
    card.addEventListener("pointerdown", (ev) => {
      if (ev.target && ev.target.closest && ev.target.closest(".doc-more-btn, .doc-select-dot")) return;
      longPressed = false;
      lpTimer = setTimeout(() => {
        longPressed = true;
        handlers.onToggleSelect(uid);
      }, 450);
    });
    const cancelLp = () => {
      if (lpTimer) {
        clearTimeout(lpTimer);
        lpTimer = null;
      }
    };
    card.addEventListener("pointerup", cancelLp);
    card.addEventListener("pointerleave", cancelLp);
    card.addEventListener("pointercancel", cancelLp);

    card.addEventListener("click", (ev) => {
      if (longPressed) {
        longPressed = false;
        return;
      }
      if (ev.target && ev.target.closest && ev.target.closest(".doc-more-btn")) return;
      if (state.selectedIds.size > 0) handlers.onToggleSelect(uid);
      else handlers.onPreview(doc);
    });

    const dotBtn = document.createElement("button");
    dotBtn.type = "button";
    dotBtn.className = "doc-select-dot";
    dotBtn.title = "Select";
    dotBtn.appendChild(svgIcon("check", 13));
    dotBtn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      handlers.onToggleSelect(uid);
    });

    const moreBtn = document.createElement("button");
    moreBtn.type = "button";
    moreBtn.className = "doc-more-btn";
    moreBtn.title = "Actions";
    moreBtn.appendChild(svgIcon("moreVert", 17));
    moreBtn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      openDocMenu(moreBtn, doc, handlers);
    });

    const kb = Math.max(1, Math.round((doc.size_bytes || 0) / 1024));
    const subParts = [String(doc.ext || "").replace(".", "").toUpperCase() || "FILE", `${kb} KB`, doc.category || "General"];
    if (doc.sub_category) subParts.push(doc.sub_category);

    const body = document.createElement("div");
    body.className = "doc-body";
    const t = document.createElement("h4");
    t.className = "doc-title";
    t.textContent = doc.title || uid;
    const m = document.createElement("div");
    m.className = "doc-meta";
    m.textContent = subParts.join(" · ");
    body.append(t, m);

    if (mode === "grid") {
      const thumbBox = document.createElement("div");
      thumbBox.className = "doc-thumb-box";
      const ph = docTypeArt(doc.ext);
      ph.style.color = "var(--accent)";
      const img = document.createElement("img");
      img.alt = doc.title || "preview";
      img.className = "hidden";
      img.onload = () => ph.classList.add("hidden");
      thumbBox.append(ph, img, dotBtn);
      loadThumbnailInto(doc, img, state);

      const foot = document.createElement("div");
      foot.style.display = "flex";
      foot.style.alignItems = "center";
      foot.style.gap = "6px";
      foot.append(body, moreBtn);
      card.append(thumbBox, foot);
    } else if (mode === "tile") {
      const thumbBox = document.createElement("div");
      thumbBox.className = "doc-thumb-tile";
      const ph = docTypeArt(doc.ext);
      ph.style.color = "var(--accent)";
      const img = document.createElement("img");
      img.alt = doc.title || "preview";
      img.className = "hidden";
      img.onload = () => ph.classList.add("hidden");
      thumbBox.append(ph, img, dotBtn);
      loadThumbnailInto(doc, img, state);
      card.append(thumbBox, body, moreBtn);
    } else {
      const emblem = document.createElement("div");
      emblem.className = "doc-emblem";
      emblem.appendChild(state.selectedIds.has(uid) ? svgIcon("check", 18) : docTypeArt(doc.ext));
      const emSvg = emblem.querySelector("svg");
      if (emSvg) {
        emSvg.setAttribute("width", "20");
        emSvg.setAttribute("height", "20");
      }
      emblem.addEventListener("click", (ev) => {
        ev.stopPropagation();
        handlers.onToggleSelect(uid);
      });
      card.append(emblem, body, moreBtn);
    }

    container.appendChild(card);
  }
}
