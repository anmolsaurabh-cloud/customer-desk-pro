import { svgIcon, createEmptyVaultArt } from "/modules/icons.js";
import { attachSpotlightFX, showToast } from "/modules/toast.js";
import { downloadCr80Png, renderCr80Card } from "/modules/card3d.js";
import { renderCategoryChips } from "/modules/subcats.js";
import { closeContextMenu, renderVaultDocs, showSkeletons } from "/modules/vault_views.js";

const THEMES = ["frost-obsidian", "crystal-mist", "aurora-velvet", "emerald-glass"];
const $ = (id) => document.getElementById(id);

const state = {
  customer: null,
  docs: [],
  categories: ["ID Proof", "Education", "Finance", "General"],
  subCategories: {},
  ledger: null,
  recentActivity: [],
  activeCat: "ALL",
  activeSubCat: "ALL",
  viewMode: localStorage.getItem("cdp_view") || "grid",
  theme: localStorage.getItem("cdp_theme") || "frost-obsidian",
  selectedIds: new Set(),
  studioRot: 0,
  cardEl: null,
  draftCustomFields: [],
};

function applyTheme(name) {
  state.theme = THEMES.includes(name) ? name : "frost-obsidian";
  document.documentElement.setAttribute("data-theme", state.theme);
  localStorage.setItem("cdp_theme", state.theme);
}

function cycleTheme() {
  const idx = (THEMES.indexOf(state.theme) + 1) % THEMES.length;
  applyTheme(THEMES[idx]);
  showToast(`Theme: ${state.theme}`, "info");
}

function mountStaticIcons() {
  const setIcon = (id, name, size = 18) => {
    const el = $(id);
    if (!el) return;
    el.prepend(svgIcon(name, size));
  };
  const setBtnIcon = (id, name, size = 17) => {
    const el = $(id);
    if (!el) return;
    const text = el.textContent;
    el.textContent = "";
    el.appendChild(svgIcon(name, size));
    if (text && !el.classList.contains("btn-icon-sm")) {
      const s = document.createElement("span");
      s.textContent = text;
      el.appendChild(s);
    }
  };
  setIcon("heroBrandIcon", "shield", 26);
  setIcon("topBrandIcon", "shield", 20);
  setIcon("fiShield", "lock", 17);
  setIcon("fiCard", "card", 17);
  setIcon("fiGrid", "grid", 17);
  setIcon("fiStudio", "sliders", 17);
  setIcon("searchIconSlot", "search", 16);
  setBtnIcon("authThemeBtn", "palette", 16);
  setBtnIcon("toggleLoginPw", "eye", 16);
  setBtnIcon("themeBtn", "palette", 16);
  setBtnIcon("securityBtn", "shield", 16);
  setBtnIcon("refreshBtn", "refresh", 16);
  setBtnIcon("logoutBtn", "logout", 16);
  setBtnIcon("uploadTriggerBtn", "upload", 15);
  setBtnIcon("tabBtnVault", "folder", 15);
  setBtnIcon("tabBtnStudio", "sliders", 15);
  setBtnIcon("tabBtnCard", "card", 15);
  setBtnIcon("tabBtnBilling", "wallet", 15);
  setBtnIcon("viewGridBtn", "grid", 14);
  setBtnIcon("viewTileBtn", "tile", 14);
  setBtnIcon("viewListBtn", "list", 14);
  setBtnIcon("flipCardBtn", "flip", 15);
  setBtnIcon("dlCardPngBtn", "download", 15);
  setBtnIcon("editProfileBtn", "edit", 15);
  setBtnIcon("msCancelBtn", "close", 15);
}

async function api(method, url, body = null) {
  const opts = { method, credentials: "same-origin", headers: {} };
  if (body !== null) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const r = await fetch(url, opts);
  const data = await r.json().catch(() => ({}));
  if (!r.ok || data.ok === false) throw new Error(data.error || `HTTP ${r.status}`);
  return data;
}

function showModal(id, show = true) {
  const el = $(id);
  if (el) el.classList.toggle("hidden", !show);
}

function setAuthMode(mode) {
  $("loginForm").classList.toggle("hidden", mode !== "login");
  $("registerForm").classList.toggle("hidden", mode !== "register");
  $("forgotForm").classList.toggle("hidden", mode !== "forgot");
  $("authTitle").textContent = mode === "login" ? "Sign In" : mode === "register" ? "Sign Up" : "Reset Password";
}

function syncSubCatSelect(catSelectId, subSelectId, selectedSub = "") {
  const cat = $(catSelectId).value;
  const sel = $(subSelectId);
  sel.textContent = "";
  const opt0 = document.createElement("option");
  opt0.value = "";
  opt0.textContent = "None";
  sel.appendChild(opt0);
  for (const s of state.subCategories[cat] || []) {
    const o = document.createElement("option");
    o.value = s;
    o.textContent = s;
    if (s === selectedSub) o.selected = true;
    sel.appendChild(o);
  }
}

function fillCategorySelect(selectId, selected = "General") {
  const sel = $(selectId);
  sel.textContent = "";
  const cats = state.categories.length ? state.categories : ["General"];
  for (const c of cats) {
    const o = document.createElement("option");
    o.value = c;
    o.textContent = c;
    if (c === selected) o.selected = true;
    sel.appendChild(o);
  }
}

function updateMultiSelectBar() {
  const dock = $("multiSelectDock");
  const n = state.selectedIds.size;
  dock.classList.toggle("hidden", n === 0);
  $("multiSelCount").textContent = `${n} selected`;
}

function getFilteredDocs() {
  const q = ($("docSearch").value || "").trim().toLowerCase();
  const sort = $("sortSelect").value;
  const list = state.docs.filter((d) => {
    if (state.activeCat !== "ALL" && (d.category || "General").toLowerCase() !== state.activeCat.toLowerCase()) return false;
    if (state.activeSubCat !== "ALL" && (d.sub_category || "").toLowerCase() !== state.activeSubCat.toLowerCase()) return false;
    if (!q) return true;
    return [d.title, d.category, d.sub_category, d.doc_uid].some((x) => String(x || "").toLowerCase().includes(q));
  });
  if (sort === "name") list.sort((a, b) => String(a.title || "").localeCompare(String(b.title || "")));
  else if (sort === "size") list.sort((a, b) => (b.size_bytes || 0) - (a.size_bytes || 0));
  return list;
}

function renderVault() {
  renderCategoryChips($("catBar"), $("subCatBar"), state, () => renderVault(), {
    onAddCategory: async () => {
      const name = prompt("New Category Name:");
      if (!name || !name.trim()) return;
      try {
        const res = await api("POST", "/api/me/categories", { name: name.trim() });
        state.categories = res.categories || state.categories;
        state.subCategories = res.sub_categories || state.subCategories;
        showToast("Category added", "ok");
        renderVault();
      } catch (e) { showToast(e.message, "err"); }
    },
    onDeleteCategory: async (cat) => {
      if (!confirm(`Delete category "${cat}"? Docs move to General.`)) return;
      try {
        const res = await api("POST", "/api/me/categories/delete", { name: cat });
        state.categories = res.categories || state.categories;
        state.subCategories = res.sub_categories || state.subCategories;
        if (state.activeCat === cat) { state.activeCat = "ALL"; state.activeSubCat = "ALL"; }
        showToast("Category deleted", "ok");
        await loadBootstrap(false);
      } catch (e) { showToast(e.message, "err"); }
    },
    onAddSubCategory: async (cat) => {
      const raw = prompt(`Add Sub-Categories under "${cat}" (comma-separated):`);
      if (!raw || !raw.trim()) return;
      const names = raw.split(",").map((s) => s.trim()).filter(Boolean);
      try {
        const res = await api("POST", "/api/me/subcategories", { category: cat, names });
        state.subCategories = res.sub_categories || state.subCategories;
        showToast("Sub-category added", "ok");
        renderVault();
      } catch (e) { showToast(e.message, "err"); }
    },
    onDeleteSubCategory: async (cat, sub) => {
      if (!confirm(`Delete sub-category "${sub}" from "${cat}"?`)) return;
      try {
        const res = await api("POST", "/api/me/subcategories/delete", { category: cat, name: sub });
        state.subCategories = res.sub_categories || state.subCategories;
        if (state.activeSubCat === sub) state.activeSubCat = "ALL";
        showToast("Sub-category deleted", "ok");
        await loadBootstrap(false);
      } catch (e) { showToast(e.message, "err"); }
    },
  });

  renderVaultDocs($("docGrid"), getFilteredDocs(), state, {
    onToggleSelect: (uid) => {
      if (state.selectedIds.has(uid)) state.selectedIds.delete(uid);
      else state.selectedIds.add(uid);
      updateMultiSelectBar();
      renderVault();
    },
    onPreview: async (doc) => {
      $("previewTitle").textContent = doc.title || doc.doc_uid;
      const body = $("previewBody");
      body.textContent = "Loading...";
      showModal("previewModal", true);
      const low = String(doc.ext || "").toLowerCase();
      if (low === ".pdf") {
        const f = document.createElement("iframe");
        f.src = `/api/documents/${encodeURIComponent(doc.doc_uid)}/file`;
        f.style.width = "100%";
        f.style.height = "68vh";
        f.style.border = "none";
        f.style.borderRadius = "12px";
        body.textContent = "";
        body.appendChild(f);
      } else if ([".png", ".jpg", ".jpeg", ".webp", ".bmp"].includes(low)) {
        const im = document.createElement("img");
        im.src = `/api/documents/${encodeURIComponent(doc.doc_uid)}/file`;
        body.textContent = "";
        body.appendChild(im);
      } else {
        const res = await fetch(`/api/documents/${encodeURIComponent(doc.doc_uid)}/file`, { credentials: "same-origin" });
        const pre = document.createElement("pre");
        pre.style.whiteSpace = "pre-wrap";
        pre.textContent = await res.text();
        body.textContent = "";
        body.appendChild(pre);
      }
    },
    onStudio: (doc) => {
      switchTab("studio");
      $("studioDocSelect").value = doc.doc_uid;
      loadStudioDoc(doc.doc_uid);
    },
    onEdit: (doc) => {
      $("edDocUid").value = doc.doc_uid;
      $("edTitle").value = doc.title || "";
      fillCategorySelect("edCategory", doc.category || "General");
      syncSubCatSelect("edCategory", "edSubCategory", doc.sub_category || "");
      $("edIssueDate").value = doc.issue_date || "";
      $("edExpiryDate").value = doc.expiry_date || "";
      showModal("editDocModal", true);
    },
    onDownload: (doc) => {
      const a = document.createElement("a");
      a.href = `/api/documents/${encodeURIComponent(doc.doc_uid)}/file?download=1`;
      a.download = doc.original_name || doc.doc_uid;
      a.click();
    },
    onDelete: async (doc) => {
      if (!confirm(`Delete "${doc.title}"?`)) return;
      try {
        await api("DELETE", `/api/documents/${encodeURIComponent(doc.doc_uid)}`);
        state.selectedIds.delete(doc.doc_uid);
        updateMultiSelectBar();
        showToast("Deleted", "ok");
        await loadBootstrap(false);
      } catch (e) { showToast(e.message, "err"); }
    },
  });
}

function renderProfileAndCard() {
  const c = state.customer || {};
  state.cardEl = renderCr80Card($("cr80Host"), c);
  const grid = $("profileKvGrid");
  grid.textContent = "";
  const core = [
    ["User ID (Locked)", c.user_id || "—", true],
    ["Name", c.full_name || "—", true],
    ["DOB", c.dob || "—", true],
    ["Mobile", c.phone || "—", true],
    ["Address", c.address || "—", true],
    ["Email", c.email || "—", false],
    ["Blood Group", c.blood_group || "O+", false],
  ];
  for (const [k, v, locked] of core) {
    const tile = document.createElement("div");
    tile.className = "kv-tile fx-tile";
    const kd = document.createElement("div");
    kd.className = "kv-k";
    kd.textContent = k;
    if (locked) kd.appendChild(svgIcon("lock", 12));
    const vd = document.createElement("div");
    vd.className = "kv-v";
    vd.textContent = v;
    tile.append(kd, vd);
    grid.appendChild(tile);
  }
  for (const cf of c.custom_fields || []) {
    const tile = document.createElement("div");
    tile.className = "kv-tile fx-tile";
    const kd = document.createElement("div");
    kd.className = "kv-k";
    kd.textContent = cf.key;
    const vd = document.createElement("div");
    vd.className = "kv-v";
    vd.textContent = cf.value || "—";
    tile.append(kd, vd);
    grid.appendChild(tile);
  }
}

function loadStudioDoc(uid) {
  if (!uid) return;
  state.studioRot = 0;
  $("studioRotVal").textContent = "0°";
  const doc = state.docs.find((d) => d.doc_uid === uid);
  const url = doc && String(doc.ext || "").toLowerCase() === ".pdf"
    ? `/api/documents/${encodeURIComponent(uid)}/preview-image?page=1`
    : `/api/documents/${encodeURIComponent(uid)}/file`;
  $("studioPreviewImg").src = url;
  $("studioPreviewImg").style.transform = "";
  $("studioEmptyMsg").classList.add("hidden");
}

function renderStudioSelect() {
  const sel = $("studioDocSelect");
  sel.textContent = "";
  const editable = state.docs.filter((d) => String(d.ext || "").toLowerCase() !== ".txt");
  for (const d of editable) {
    const o = document.createElement("option");
    o.value = d.doc_uid;
    o.textContent = `${d.title || d.doc_uid} (${String(d.ext || "").toUpperCase()})`;
    sel.appendChild(o);
  }
  if (editable.length) loadStudioDoc(editable[0].doc_uid);
  else {
    $("studioPreviewImg").removeAttribute("src");
    $("studioEmptyMsg").classList.remove("hidden");
  }
}

function renderBilling() {
  const l = state.ledger || {};
  $("ledBilled").textContent = `₹${Number(l.total_billed || 0).toFixed(0)}`;
  $("ledPaid").textContent = `₹${Number(l.total_paid || 0).toFixed(0)}`;
  $("ledDue").textContent = `₹${Number(l.total_due || 0).toFixed(0)}`;

  const tl = $("custTasksList");
  tl.textContent = "";
  const tasks = l.tasks || [];
  if (!tasks.length) tl.appendChild(createEmptyVaultArt("No tasks", ""));
  for (const t of tasks) {
    const card = document.createElement("div");
    card.className = "kv-tile fx-tile";
    card.style.display = "flex";
    card.style.justifyContent = "space-between";
    card.style.alignItems = "center";
    const info = document.createElement("div");
    const h = document.createElement("strong");
    h.textContent = t.title || "Task";
    const sub = document.createElement("div");
    sub.className = "muted";
    sub.textContent = `₹${Number(t.total_payable || t.amount || 0).toFixed(0)} · ${t.due_date || "—"}`;
    info.append(h, sub);
    const pill = document.createElement("span");
    pill.className = `pill ${t.status === "completed" ? "ok" : "warn"}`;
    pill.textContent = t.status === "completed" ? "Done" : "Pending";
    card.append(info, pill);
    tl.appendChild(card);
  }

  const pl = $("custPaysList");
  pl.textContent = "";
  const pays = l.payments || [];
  if (!pays.length) pl.appendChild(createEmptyVaultArt("No payments", ""));
  for (const py of pays) {
    const card = document.createElement("div");
    card.className = "kv-tile fx-tile";
    card.textContent = `₹${Number(py.amount || 0).toFixed(0)} · ${py.note || py.mode || "Payment"} · ${(py.paid_date || py.created_at || "").slice(0, 10)}`;
    pl.appendChild(card);
  }
}

function renderAudit() {
  const box = $("auditList");
  box.textContent = "";
  for (const a of state.recentActivity || []) {
    const row = document.createElement("div");
    row.className = "kv-tile";
    row.textContent = `${String(a.created_at || "").slice(0, 16)} · ${a.action} · ${a.detail || ""}`;
    box.appendChild(row);
  }
}

function switchTab(tabName) {
  ["vault", "studio", "card", "billing"].forEach((t) => {
    $(`tab-${t}`).classList.toggle("hidden", t !== tabName);
  });
  document.querySelectorAll(".nav-tab").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tabName);
  });
  closeContextMenu();
}

async function loadBootstrap(withSkeleton = true) {
  if (withSkeleton) showSkeletons($("docGrid"), state.viewMode);
  const res = await api("GET", "/api/customer/bootstrap");
  state.customer = res.customer;
  state.docs = res.documents || [];
  state.categories = res.categories || state.categories;
  state.subCategories = res.sub_categories || {};
  state.ledger = res.ledger || null;
  state.recentActivity = res.recent_activity || [];

  $("topName").textContent = state.customer.full_name || "Member";
  $("topUid").textContent = state.customer.user_id || "";
  const mb = (Number(res.total_bytes || 0) / (1024 * 1024)).toFixed(2);
  $("topStats").textContent = `${res.doc_count || 0} files · ${mb} MB · AES-256-GCM`;

  renderVault();
  renderProfileAndCard();
  renderStudioSelect();
  renderBilling();
  renderAudit();
}

function renderCustomFieldsEditor() {
  const host = $("customFieldsEditor");
  host.textContent = "";
  state.draftCustomFields.forEach((cf, idx) => {
    const row = document.createElement("div");
    row.className = "cf-row";
    const ki = document.createElement("input");
    ki.placeholder = "Label (e.g. PAN)";
    ki.value = cf.key || "";
    ki.addEventListener("input", () => { state.draftCustomFields[idx].key = ki.value; });
    const vi = document.createElement("input");
    vi.placeholder = "Value";
    vi.value = cf.value || "";
    vi.addEventListener("input", () => { state.draftCustomFields[idx].value = vi.value; });
    const del = document.createElement("button");
    del.type = "button";
    del.className = "btn btn-danger btn-icon-sm";
    del.appendChild(svgIcon("trash", 14));
    del.addEventListener("click", () => {
      state.draftCustomFields.splice(idx, 1);
      renderCustomFieldsEditor();
    });
    row.append(ki, vi, del);
    host.appendChild(row);
  });
}

function wireEvents() {
  $("authThemeBtn").addEventListener("click", cycleTheme);
  $("themeBtn").addEventListener("click", cycleTheme);
  $("toggleLoginPw").addEventListener("click", () => {
    const inp = $("loginPassword");
    inp.type = inp.type === "password" ? "text" : "password";
  });

  $("toggleForgotBtn").addEventListener("click", () => {
    const inForgot = !$("forgotForm").classList.contains("hidden");
    setAuthMode(inForgot ? "login" : "forgot");
  });
  $("toggleRegBtn").addEventListener("click", () => {
    const inReg = !$("registerForm").classList.contains("hidden");
    setAuthMode(inReg ? "login" : "register");
  });

  $("loginForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("POST", "/api/auth/login", { user_id: $("loginUserId").value.trim(), password: $("loginPassword").value });
      $("authSection").classList.add("hidden");
      $("appSection").classList.remove("hidden");
      await loadBootstrap(true);
      showToast("Vault unlocked", "ok");
    } catch (err) { showToast(err.message, "err"); }
  });

  $("registerForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("POST", "/api/auth/register", {
        user_id: $("regUserId").value.trim(),
        full_name: $("regFullName").value.trim(),
        phone: $("regPhone").value.trim(),
        password: $("regPassword").value,
      });
      $("authSection").classList.add("hidden");
      $("appSection").classList.remove("hidden");
      await loadBootstrap(true);
      showToast("Account created", "ok");
    } catch (err) { showToast(err.message, "err"); }
  });

  $("forgotForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const r = await api("POST", "/api/auth/forgot", {
        user_id: $("forgotUserId").value.trim(),
        phone: $("forgotPhone").value.trim(),
        email: $("forgotEmail").value.trim(),
        new_password: $("forgotNewPw").value,
      });
      showToast(r.message || "Password reset!", "ok");
      setAuthMode("login");
    } catch (err) { showToast(err.message, "err"); }
  });

  document.querySelectorAll(".nav-tab").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));
  document.querySelectorAll("[data-close]").forEach((b) => b.addEventListener("click", () => showModal(b.dataset.close, false)));

  document.querySelectorAll("#viewSwitcher .seg-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.view === state.viewMode);
    b.addEventListener("click", () => {
      state.viewMode = b.dataset.view;
      localStorage.setItem("cdp_view", state.viewMode);
      document.querySelectorAll("#viewSwitcher .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
      renderVault();
    });
  });

  $("docSearch").addEventListener("input", () => renderVault());
  $("sortSelect").addEventListener("change", () => renderVault());
  $("refreshBtn").addEventListener("click", () => loadBootstrap(true).catch((e) => showToast(e.message, "err")));
  $("securityBtn").addEventListener("click", () => showModal("securityModal", true));
  $("logoutBtn").addEventListener("click", async () => {
    await api("POST", "/api/auth/logout", {}).catch(() => {});
    state.customer = null;
    $("appSection").classList.add("hidden");
    $("authSection").classList.remove("hidden");
  });

  $("uploadTriggerBtn").addEventListener("click", () => {
    fillCategorySelect("upCategory", state.activeCat === "ALL" ? "General" : state.activeCat);
    syncSubCatSelect("upCategory", "upSubCategory", "");
    showModal("uploadModal", true);
  });
  $("upCategory").addEventListener("change", () => syncSubCatSelect("upCategory", "upSubCategory"));
  $("edCategory").addEventListener("change", () => syncSubCatSelect("edCategory", "edSubCategory"));

  $("uploadForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = $("upFile").files && $("upFile").files[0];
    if (!f) return;
    const b64 = await new Promise((res, rej) => {
      const rd = new FileReader();
      rd.onload = () => res(String(rd.result || ""));
      rd.onerror = rej;
      rd.readAsDataURL(f);
    });
    try {
      await api("POST", "/api/documents/upload", {
        title: $("upTitle").value.trim(),
        category: $("upCategory").value,
        sub_category: $("upSubCategory").value,
        filename: f.name,
        content_base64: b64,
      });
      showModal("uploadModal", false);
      $("uploadForm").reset();
      showToast("Encrypted & saved", "ok");
      await loadBootstrap(false);
    } catch (err) { showToast(err.message, "err"); }
  });

  $("editDocForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("PUT", `/api/documents/${encodeURIComponent($("edDocUid").value)}`, {
        title: $("edTitle").value.trim(),
        category: $("edCategory").value,
        sub_category: $("edSubCategory").value,
        issue_date: $("edIssueDate").value,
        expiry_date: $("edExpiryDate").value,
      });
      showModal("editDocModal", false);
      showToast("Updated", "ok");
      await loadBootstrap(false);
    } catch (err) { showToast(err.message, "err"); }
  });

  // Multi-select batch actions
  $("msCancelBtn").addEventListener("click", () => { state.selectedIds.clear(); updateMultiSelectBar(); renderVault(); });
  $("msSelectAllBtn").addEventListener("click", () => {
    getFilteredDocs().forEach((d) => state.selectedIds.add(d.doc_uid));
    updateMultiSelectBar();
    renderVault();
  });
  $("msMoveBtn").addEventListener("click", async () => {
    const target = prompt(`Move ${state.selectedIds.size} files to category:`, state.categories[0] || "General");
    if (!target || !target.trim()) return;
    try {
      for (const uid of state.selectedIds) {
        await api("PUT", `/api/documents/${encodeURIComponent(uid)}`, { category: target.trim() });
      }
      state.selectedIds.clear();
      updateMultiSelectBar();
      showToast("Moved", "ok");
      await loadBootstrap(false);
    } catch (e) { showToast(e.message, "err"); }
  });
  $("msDownloadBtn").addEventListener("click", () => {
    for (const uid of state.selectedIds) {
      const a = document.createElement("a");
      a.href = `/api/documents/${encodeURIComponent(uid)}/file?download=1`;
      a.download = uid;
      a.click();
    }
  });
  $("msDeleteBtn").addEventListener("click", async () => {
    if (!confirm(`Delete ${state.selectedIds.size} selected documents?`)) return;
    try {
      for (const uid of state.selectedIds) {
        await api("DELETE", `/api/documents/${encodeURIComponent(uid)}`);
      }
      state.selectedIds.clear();
      updateMultiSelectBar();
      showToast("Deleted selected", "ok");
      await loadBootstrap(false);
    } catch (e) { showToast(e.message, "err"); }
  });

  // Studio
  $("studioDocSelect").addEventListener("change", () => loadStudioDoc($("studioDocSelect").value));
  $("studioRotateBtn").addEventListener("click", () => {
    state.studioRot = (state.studioRot + 90) % 360;
    $("studioRotVal").textContent = `${state.studioRot}°`;
    $("studioPreviewImg").style.transform = `rotate(${state.studioRot}deg)`;
  });
  $("studioApplyBtn").addEventListener("click", async () => {
    const uid = $("studioDocSelect").value;
    if (!uid) return;
    try {
      await api("POST", `/api/documents/${encodeURIComponent(uid)}/process`, {
        rotate_deg: state.studioRot,
        filter_mode: $("studioFilter").value,
        output_format: $("studioFormat").value,
        target_kb: Number($("studioTargetKb").value || 0),
      });
      showToast("New version saved", "ok");
      await loadBootstrap(false);
    } catch (e) { showToast(e.message, "err"); }
  });

  // Identity Card & Profile
  $("flipCardBtn").addEventListener("click", () => state.cardEl && state.cardEl.classList.toggle("flipped"));
  $("dlCardPngBtn").addEventListener("click", () => state.customer && downloadCr80Png(state.customer));
  $("photoUploadInput").addEventListener("change", async () => {
    const f = $("photoUploadInput").files && $("photoUploadInput").files[0];
    if (!f) return;
    const b64 = await new Promise((res) => { const r = new FileReader(); r.onload = () => res(r.result); r.readAsDataURL(f); });
    try {
      await api("POST", "/api/me/photo", { photo_base64: b64 });
      showToast("Photo updated", "ok");
      await loadBootstrap(false);
    } catch (e) { showToast(e.message, "err"); }
  });

  $("editProfileBtn").addEventListener("click", () => {
    const c = state.customer || {};
    $("pfUserId").value = c.user_id || "";
    $("pfName").value = c.full_name || "";
    $("pfPhone").value = c.phone || "";
    $("pfDob").value = c.dob || "";
    $("pfBlood").value = c.blood_group || "";
    $("pfEmail").value = c.email || "";
    $("pfAddress").value = c.address || "";
    state.draftCustomFields = (c.custom_fields || []).map((x) => ({ key: x.key || "", value: x.value || "" }));
    renderCustomFieldsEditor();
    showModal("profileModal", true);
  });
  $("addCustomFieldBtn").addEventListener("click", () => {
    state.draftCustomFields.push({ key: "", value: "" });
    renderCustomFieldsEditor();
  });
  $("profileForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("PUT", "/api/me/profile", {
        full_name: $("pfName").value.trim(),
        phone: $("pfPhone").value.trim(),
        dob: $("pfDob").value,
        blood_group: $("pfBlood").value.trim(),
        email: $("pfEmail").value.trim(),
        address: $("pfAddress").value.trim(),
        custom_fields: state.draftCustomFields.filter((x) => x.key && x.key.trim()),
      });
      showModal("profileModal", false);
      showToast("Profile updated", "ok");
      await loadBootstrap(false);
    } catch (err) { showToast(err.message, "err"); }
  });

  $("pwForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await api("POST", "/api/me/password", {
        current_password: $("curPw").value,
        new_password: $("newPw").value,
      });
      $("pwForm").reset();
      showModal("securityModal", false);
      showToast(res.message || "Password updated", "ok");
    } catch (err) { showToast(err.message, "err"); }
  });
}

(async function init() {
  applyTheme(state.theme);
  attachSpotlightFX(document);
  mountStaticIcons();
  wireEvents();
  try {
    const cfg = await api("GET", "/api/auth/config");
    if (cfg.public_register_enabled) $("toggleRegBtn").classList.remove("hidden");
    const bits = cfg.encryption && cfg.encryption.key_bits ? cfg.encryption.key_bits : 256;
    $("heroCryptoBadge").textContent = `AES-${bits}-GCM · Zero-Trust Vault`;
  } catch {}
  try {
    await loadBootstrap(true);
    $("authSection").classList.add("hidden");
    $("appSection").classList.remove("hidden");
  } catch {}
})();
