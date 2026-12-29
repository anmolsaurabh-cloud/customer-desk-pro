import { svgIcon, createEmptyVaultArt } from "/modules/icons.js";
import { attachSpotlightFX, showToast } from "/modules/toast.js";
import { downloadCr80Png, renderCr80Card } from "/modules/card3d.js";
import { renderCategoryChips } from "/modules/subcats.js";
import { closeContextMenu, clearThumbCache, invalidateThumbCache, renderVaultDocs, showSkeletons } from "/modules/vault_views.js";

const THEMES = ["frost-obsidian", "crystal-mist", "aurora-velvet", "emerald-glass"];
const $ = (id) => document.getElementById(id);

const DEFAULT_CORE_ORDER = ["full_name", "father_name", "mother_name", "phone", "dob", "blood_group", "email", "address"];
const CORE_FIELD_META = {
  full_name: { label: "Full Name", type: "text", required: true, locked: true },
  father_name: { label: "Father's Name", type: "text", placeholder: "Father / guardian name" },
  mother_name: { label: "Mother's Name", type: "text", placeholder: "Mother name" },
  phone: { label: "Mobile", type: "text", locked: true },
  dob: { label: "Date of Birth", type: "date", locked: true },
  blood_group: { label: "Blood Group", type: "text", placeholder: "e.g. O+" },
  email: { label: "Email", type: "email" },
  address: { label: "Address", type: "text", locked: true },
};

const state = {
  customer: null,
  docs: [],
  categories: ["ID Proof", "Education", "Finance", "General"],
  subCategories: {},
  folderLocks: [],
  lockedDocCounts: {},
  ownerUnlockedAll: false,
  unlockedTokens: new Map(), // in-memory only; auto-relocks when folder closes
  ledger: null,
  recentActivity: [],
  activeCat: "ALL",
  activeSubCat: "ALL",
  previewDoc: null,
  previewPage: 1,
  viewMode: localStorage.getItem("cdp_view") || "grid",
  theme: localStorage.getItem("cdp_theme") || "frost-obsidian",
  selectedIds: new Set(),
  studioRot: 0,
  cardEl: null,
  draftCustomFields: [],
  draftProfileOrder: [...DEFAULT_CORE_ORDER],
  draftProfileValues: {},
  ringHideTimer: null,
  topRingCtrl: null,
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

function folderTokensHeader() {
  if (!state.unlockedTokens || state.unlockedTokens.size === 0) return {};
  return { "X-Folder-Tokens": Array.from(state.unlockedTokens.values()).join(",") };
}

function docUrlWithAuth(doc, basePath) {
  const sep = basePath.includes("?") ? "&" : "?";
  let u = `${basePath}${sep}v=${encodeURIComponent(doc.version_num || 1)}`;
  const toks = Array.from(state.unlockedTokens.values()).filter(Boolean);
  if (toks.length) u += `&ftok=${encodeURIComponent(toks.join(","))}`;
  return u;
}

function isScopeLocked(stype, skey) {
  const tl = String(stype || "").toLowerCase();
  const kl = String(skey || "").toLowerCase();
  const fl = state.folderLocks;
  if (Array.isArray(fl)) {
    return fl.some(
      (r) => String(r.scope_type || "").toLowerCase() === tl && String(r.scope_key || "").toLowerCase() === kl
    );
  }
  if (fl && typeof fl === "object") {
    if (tl === "category") {
      return (fl.categories || []).some((c) => String(c).toLowerCase() === kl);
    }
    if (tl === "subcategory" && kl.includes("|")) {
      const [cName, sName] = kl.split("|", 2);
      const subMap = fl.sub_categories || {};
      for (const [k, vals] of Object.entries(subMap)) {
        if (String(k).toLowerCase() === cName) {
          return (vals || []).some((s) => String(s).toLowerCase() === sName);
        }
      }
    }
  }
  return false;
}

function isFolderAccessible(cat, sub = "") {
  if (state.ownerUnlockedAll) return true;
  if (cat && cat !== "ALL" && isScopeLocked("category", cat)) {
    if (!state.unlockedTokens.has(`category:${cat.toLowerCase()}`)) return false;
  }
  if (cat && cat !== "ALL" && sub && sub !== "ALL") {
    const sk = `${cat}|${sub}`.toLowerCase();
    if (isScopeLocked("subcategory", sk) && !state.unlockedTokens.has(`subcategory:${sk}`)) return false;
  }
  return true;
}

function updateRelockBtn() {
  const btn = $("relockFoldersBtn");
  if (!btn) return;
  const vis = !state.ownerUnlockedAll && state.unlockedTokens.size > 0;
  btn.classList.toggle("hidden", !vis);
}

async function relockClosedFolders(nextCat = "ALL", nextSub = "ALL", clearAll = false) {
  const nc = String(nextCat || "ALL").trim().toLowerCase();
  const ns = String(nextSub || "ALL").trim().toLowerCase();
  const removedTokens = [];
  for (const [k, tok] of Array.from(state.unlockedTokens.entries())) {
    let keep = false;
    if (!clearAll) {
      if (k.startsWith("category:") && nc !== "all" && k === `category:${nc}`) keep = true;
      if (k.startsWith("subcategory:") && nc !== "all" && ns !== "all" && k === `subcategory:${nc}|${ns}`) keep = true;
    }
    if (!keep) {
      state.unlockedTokens.delete(k);
      removedTokens.push(tok);
    }
  }
  updateRelockBtn();
  if (removedTokens.length) {
    clearThumbCache();
    await api("POST", "/api/me/folders/relock", { tokens: removedTokens }).catch(() => {});
    await loadBootstrap(false).catch(() => {});
  }
}

let _pwPromptResolve = null;
function promptFolderPasswordModal({ title, desc, onSubmit }) {
  return new Promise((resolve) => {
    _pwPromptResolve = resolve;
    $("fuTitle").textContent = title || "Protected Folder";
    $("fuDesc").textContent = desc || "Enter the folder password.";
    $("fuPassword").value = "";
    $("fuErr").classList.add("hidden");
    $("folderUnlockModal").dataset.mode = "custom";
    $("folderUnlockModal")._onSubmit = onSubmit;
    showModal("folderUnlockModal", true);
    setTimeout(() => $("fuPassword").focus(), 40);
  });
}

async function promptUnlockFolder(scopeType, scopeKey, label) {
  if (state.ownerUnlockedAll || !isScopeLocked(scopeType, scopeKey)) return true;
  const mapKey = `${scopeType.toLowerCase()}:${scopeKey.toLowerCase()}`;
  if (state.unlockedTokens.has(mapKey)) return true;
  return await promptFolderPasswordModal({
    title: `Unlock ${label}`,
    desc: `Folder "${label}" is password-protected.`,
    onSubmit: async (pw) => {
      const res = await api("POST", "/api/me/folders/unlock", {
        scope_type: scopeType,
        scope_key: scopeKey,
        password: pw,
      });
      state.unlockedTokens.set(mapKey, res.folder_token);
      updateRelockBtn();
      return true;
    },
  });
}

function openFolderLockModal(preCat = "", preSub = "") {
  fillCategorySelect("flCatSelect", preCat || (state.activeCat === "ALL" ? (state.categories[0] || "General") : state.activeCat));
  $("flScopeType").value = preSub ? "subcategory" : "category";
  const syncModalFields = () => {
    const stype = $("flScopeType").value;
    const cat = $("flCatSelect").value;
    const subs = (state.subCategories && state.subCategories[cat]) || [];
    $("flSubWrap").classList.toggle("hidden", stype !== "subcategory");
    const subSel = $("flSubSelect");
    subSel.textContent = "";
    for (const s of subs) {
      const o = document.createElement("option");
      o.value = s;
      o.textContent = s;
      if (preSub && s.toLowerCase() === preSub.toLowerCase()) o.selected = true;
      subSel.appendChild(o);
    }
    const sub = subSel.value || "";
    const skey = stype === "subcategory" ? `${cat}|${sub}` : cat;
    const locked = stype === "subcategory" ? (Boolean(sub) && isScopeLocked("subcategory", skey)) : isScopeLocked("category", skey);
    $("flStatus").textContent = stype === "subcategory" && !sub
      ? "No sub-categories yet"
      : locked ? "🔒 Password-Protected Folder" : "🔓 Unprotected Folder";
    const actSel = $("flActionSelect");
    actSel.textContent = "";
    const opts = locked
      ? [["change", "Change Folder Password"], ["remove", "Remove Folder Password"]]
      : [["set", "Set Folder Password"]];
    for (const [val, lbl] of opts) {
      const o = document.createElement("option");
      o.value = val;
      o.textContent = lbl;
      actSel.appendChild(o);
    }
    const syncPwRows = () => {
      const act = actSel.value;
      const needsCur = (act === "change" || act === "remove") && !state.ownerUnlockedAll;
      const needsNew = act === "set" || act === "change";
      $("flCurPwWrap").classList.toggle("hidden", !needsCur);
      $("flNewPwWrap").classList.toggle("hidden", !needsNew);
    };
    actSel.onchange = syncPwRows;
    syncPwRows();
  };
  $("flScopeType").onchange = syncModalFields;
  $("flCatSelect").onchange = syncModalFields;
  $("flSubSelect").onchange = syncModalFields;
  $("flCurPw").value = "";
  $("flNewPw").value = "";
  $("flConfirmPw").value = "";
  syncModalFields();
  showModal("folderLockModal", true);
}

async function api(method, url, body = null) {
  const opts = { method, credentials: "same-origin", headers: { ...folderTokensHeader() } };
  if (body !== null) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const r = await fetch(url, opts);
  const data = await r.json().catch(() => ({}));
  if (!r.ok || data.ok === false) throw new Error(data.error || `HTTP ${r.status}`);
  return data;
}

function createCircularRingCtrl(size = 34, initialPct = 0) {
  const ns = "http://www.w3.org/2000/svg";
  const r = 14;
  const circ = 2 * Math.PI * r;
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 36 36");
  svg.setAttribute("width", String(size));
  svg.setAttribute("height", String(size));
  svg.classList.add("ring-svg");

  const bg = document.createElementNS(ns, "circle");
  bg.setAttribute("cx", "18");
  bg.setAttribute("cy", "18");
  bg.setAttribute("r", String(r));
  bg.setAttribute("stroke-width", "3.2");
  bg.classList.add("ring-bg");

  const fg = document.createElementNS(ns, "circle");
  fg.setAttribute("cx", "18");
  fg.setAttribute("cy", "18");
  fg.setAttribute("r", String(r));
  fg.setAttribute("stroke-width", "3.2");
  fg.setAttribute("transform", "rotate(-90 18 18)");
  fg.style.strokeDasharray = String(circ);
  fg.classList.add("ring-fg");

  const txt = document.createElementNS(ns, "text");
  txt.setAttribute("x", "18");
  txt.setAttribute("y", "18");
  txt.classList.add("ring-txt");

  svg.append(bg, fg, txt);

  const setPct = (pct) => {
    const p = Math.max(0, Math.min(100, Math.round(Number(pct) || 0)));
    fg.style.strokeDashoffset = String(circ * (1 - p / 100));
    fg.classList.toggle("done", p >= 100);
    txt.textContent = `${p}%`;
  };
  setPct(initialPct);
  return { el: svg, setPct };
}

function setTopTransferRing(pct, caption = "") {
  const dock = $("transferRingDock");
  if (!dock) return;
  if (state.ringHideTimer) {
    clearTimeout(state.ringHideTimer);
    state.ringHideTimer = null;
  }
  if (!state.topRingCtrl) {
    state.topRingCtrl = createCircularRingCtrl(30, 0);
    const lbl = document.createElement("span");
    lbl.id = "topRingCaption";
    dock.append(state.topRingCtrl.el, lbl);
  }
  const p = Math.max(0, Math.min(100, Math.round(Number(pct) || 0)));
  state.topRingCtrl.setPct(p);
  const capEl = $("topRingCaption");
  if (capEl) capEl.textContent = caption || `${p}%`;
  dock.classList.remove("hidden");
  if (p >= 100) {
    state.ringHideTimer = setTimeout(() => dock.classList.add("hidden"), 2200);
  }
}

function hideTopTransferRingNow() {
  const dock = $("transferRingDock");
  if (state.ringHideTimer) clearTimeout(state.ringHideTimer);
  if (dock) dock.classList.add("hidden");
}

function apiUploadWithProgress(url, bodyObj, onPct) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", url, true);
    xhr.withCredentials = true;
    xhr.setRequestHeader("Content-Type", "application/json");
    const extra = folderTokensHeader();
    for (const [hk, hv] of Object.entries(extra)) {
      xhr.setRequestHeader(hk, hv);
    }
    xhr.upload.onprogress = (ev) => {
      if (ev.lengthComputable && ev.total > 0 && typeof onPct === "function") {
        onPct(Math.round((ev.loaded * 100) / ev.total));
      }
    };
    xhr.onload = () => {
      let data = {};
      try { data = JSON.parse(xhr.responseText || "{}"); } catch {}
      if (xhr.status < 200 || xhr.status >= 300 || data.ok === false) {
        reject(new Error(data.error || `HTTP ${xhr.status}`));
        return;
      }
      if (typeof onPct === "function") onPct(100);
      resolve(data);
    };
    xhr.onerror = () => reject(new Error("Network error while uploading"));
    xhr.send(JSON.stringify(bodyObj));
  });
}

async function fetchBlobWithProgress(url, fetchOpts = {}, fallbackBytes = 0, onPct = null) {
  const r = await fetch(url, { credentials: "same-origin", ...fetchOpts });
  if (!r.ok) {
    const err = await r.json().catch(() => ({}));
    throw new Error(err.error || `HTTP ${r.status}`);
  }
  const cl = Number(r.headers.get("Content-Length") || 0) || Number(fallbackBytes || 0);
  if (!r.body || typeof r.body.getReader !== "function") {
    const b = await r.blob();
    if (typeof onPct === "function") onPct(100);
    return b;
  }
  const reader = r.body.getReader();
  const chunks = [];
  let loaded = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    if (value) {
      chunks.push(value);
      loaded += value.byteLength;
      if (typeof onPct === "function") {
        const pct = cl > 0 ? Math.min(99, Math.round((loaded * 100) / cl)) : Math.min(95, Math.round(loaded / 4096));
        onPct(pct);
      }
    }
  }
  if (typeof onPct === "function") onPct(100);
  return new Blob(chunks);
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
    const dcat = d.category || "General";
    const dsub = d.sub_category || "";
    if (!isFolderAccessible(dcat, dsub)) return false;
    if (state.activeCat !== "ALL" && dcat.toLowerCase() !== state.activeCat.toLowerCase()) return false;
    if (state.activeSubCat !== "ALL" && dsub.toLowerCase() !== state.activeSubCat.toLowerCase()) return false;
    if (!q) return true;
    return [d.title, d.category, d.sub_category, d.doc_uid].some((x) => String(x || "").toLowerCase().includes(q));
  });
  if (sort === "name") list.sort((a, b) => String(a.title || "").localeCompare(String(b.title || "")));
  else if (sort === "size") list.sort((a, b) => (b.size_bytes || 0) - (a.size_bytes || 0));
  return list;
}

function renderVault() {
  renderCategoryChips($("catBar"), $("subCatBar"), state, async (nextCat, nextSub) => {
    state.activeCat = nextCat;
    state.activeSubCat = nextSub;
    await relockClosedFolders(nextCat, nextSub, false);
    if (nextCat !== "ALL" && isScopeLocked("category", nextCat) && !isFolderAccessible(nextCat, "")) {
      const ok = await promptUnlockFolder("category", nextCat, nextCat);
      if (ok) await loadBootstrap(false);
    } else if (nextCat !== "ALL" && nextSub !== "ALL") {
      const sk = `${nextCat}|${nextSub}`;
      if (isScopeLocked("subcategory", sk) && !isFolderAccessible(nextCat, nextSub)) {
        const ok = await promptUnlockFolder("subcategory", sk, `${nextCat} / ${nextSub}`);
        if (ok) await loadBootstrap(false);
      }
    }
    renderVault();
  }, {
    onLockFolder: (cat, sub) => openFolderLockModal(cat, sub),
    onAddCategory: async () => {
      const name = prompt("New Category Name:");
      if (!name || !name.trim()) return;
      const wantLock = confirm(`Protect "${name.trim()}" with a folder password?`);
      let fpw = "";
      if (wantLock) {
        fpw = await promptFolderPasswordModal({
          title: `Set Password for "${name.trim()}"`,
          desc: "Minimum 4 characters.",
          onSubmit: async (pw) => {
            if (pw.length < 4) throw new Error("Folder password must be at least 4 characters.");
            return pw;
          },
        });
        if (!fpw) return;
      }
      try {
        const payload = { name: name.trim() };
        if (fpw) payload.folder_password = fpw;
        const res = await api("POST", "/api/me/categories", payload);
        state.categories = res.categories || state.categories;
        state.subCategories = res.sub_categories || state.subCategories;
        if (res.folder_locks) state.folderLocks = res.folder_locks;
        showToast("Category added", "ok");
        renderVault();
      } catch (e) { showToast(e.message, "err"); }
    },
    onDeleteCategory: async (cat) => {
      let fpw = "";
      if (isScopeLocked("category", cat) && !state.ownerUnlockedAll) {
        fpw = await promptFolderPasswordModal({
          title: `Delete Protected Folder "${cat}"`,
          desc: `Enter folder password to delete "${cat}" (docs move to General).`,
          onSubmit: async (pw) => pw,
        });
        if (!fpw) return;
      } else if (!confirm(`Delete category "${cat}"? Docs move to General.`)) {
        return;
      }
      try {
        const payload = { name: cat };
        if (fpw) payload.folder_password = fpw;
        const res = await api("POST", "/api/me/categories/delete", payload);
        state.categories = res.categories || state.categories;
        state.subCategories = res.sub_categories || state.subCategories;
        if (res.folder_locks) state.folderLocks = res.folder_locks;
        state.unlockedTokens.delete(`category:${cat.toLowerCase()}`);
        updateRelockBtn();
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
        if (res.folder_locks) state.folderLocks = res.folder_locks;
        showToast("Sub-category added", "ok");
        renderVault();
      } catch (e) { showToast(e.message, "err"); }
    },
    onDeleteSubCategory: async (cat, sub) => {
      const sk = `${cat}|${sub}`;
      let fpw = "";
      if (isScopeLocked("subcategory", sk) && !state.ownerUnlockedAll) {
        fpw = await promptFolderPasswordModal({
          title: `Delete "${cat} / ${sub}"`,
          desc: "Enter folder password to delete this protected sub-category.",
          onSubmit: async (pw) => pw,
        });
        if (!fpw) return;
      } else if (!confirm(`Delete sub-category "${sub}" from "${cat}"?`)) {
        return;
      }
      try {
        const payload = { category: cat, name: sub };
        if (fpw) payload.folder_password = fpw;
        const res = await api("POST", "/api/me/subcategories/delete", payload);
        state.subCategories = res.sub_categories || state.subCategories;
        if (res.folder_locks) state.folderLocks = res.folder_locks;
        state.unlockedTokens.delete(`subcategory:${sk.toLowerCase()}`);
        updateRelockBtn();
        if (state.activeSubCat === sub) state.activeSubCat = "ALL";
        showToast("Sub-category deleted", "ok");
        await loadBootstrap(false);
      } catch (e) { showToast(e.message, "err"); }
    },
  });

  renderVaultDocs($("docGrid"), getFilteredDocs(), state, {
    onRenderLockedBanner: (container) => {
      if (state.activeCat === "ALL" || isFolderAccessible(state.activeCat, state.activeSubCat)) return false;
      const scopeLabel = state.activeSubCat !== "ALL" ? `${state.activeCat} / ${state.activeSubCat}` : state.activeCat;
      const wrap = createEmptyVaultArt(`🔒 ${scopeLabel} is Protected`, "Enter folder password to access protected files.");
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn btn-primary btn-sm";
      btn.textContent = "Unlock Folder";
      btn.addEventListener("click", async () => {
        let ok = true;
        if (isScopeLocked("category", state.activeCat) && !isFolderAccessible(state.activeCat, "")) {
          ok = await promptUnlockFolder("category", state.activeCat, state.activeCat);
        }
        if (ok && state.activeSubCat !== "ALL") {
          const sk = `${state.activeCat}|${state.activeSubCat}`;
          if (isScopeLocked("subcategory", sk) && !isFolderAccessible(state.activeCat, state.activeSubCat)) {
            ok = await promptUnlockFolder("subcategory", sk, scopeLabel);
          }
        }
        if (ok) {
          await loadBootstrap(false);
          renderVault();
        }
      });
      wrap.appendChild(btn);
      container.appendChild(wrap);
      return true;
    },
    onToggleSelect: (uid) => {
      if (state.selectedIds.has(uid)) state.selectedIds.delete(uid);
      else state.selectedIds.add(uid);
      updateMultiSelectBar();
      renderVault();
    },
    onPreview: async (doc, page = 1) => {
      state.previewDoc = doc;
      state.previewPage = Math.max(1, Number(page || 1));
      $("previewTitle").textContent = doc.title || doc.doc_uid;
      const body = $("previewBody");
      body.textContent = "Loading...";
      const low = String(doc.ext || "").toLowerCase();
      $("previewPager").classList.toggle("hidden", low !== ".pdf");
      $("pdfPageLbl").textContent = `Page ${state.previewPage}`;
      $("prevPdfPageBtn").disabled = state.previewPage <= 1;
      showModal("previewModal", true);
      if (low === ".pdf") {
        const im = document.createElement("img");
        im.src = docUrlWithAuth(doc, `/api/documents/${encodeURIComponent(doc.doc_uid)}/preview-image?page=${state.previewPage}`);
        body.textContent = "";
        body.appendChild(im);
      } else if ([".png", ".jpg", ".jpeg", ".webp", ".bmp"].includes(low)) {
        const im = document.createElement("img");
        im.src = docUrlWithAuth(doc, `/api/documents/${encodeURIComponent(doc.doc_uid)}/file`);
        body.textContent = "";
        body.appendChild(im);
      } else {
        const res = await fetch(docUrlWithAuth(doc, `/api/documents/${encodeURIComponent(doc.doc_uid)}/file`), {
          credentials: "same-origin",
          headers: folderTokensHeader(),
        });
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
    onDownload: async (doc) => {
      try {
        setTopTransferRing(0, "Downloading");
        const url = docUrlWithAuth(doc, `/api/documents/${encodeURIComponent(doc.doc_uid)}/file?download=1`);
        const blob = await fetchBlobWithProgress(
          url,
          { headers: { ...folderTokensHeader() } },
          Number(doc.size_bytes || 0),
          (p) => setTopTransferRing(p, `${doc.title || "File"}`)
        );
        const objUrl = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = objUrl;
        a.download = doc.original_name || `${doc.doc_uid}${doc.ext || ""}`;
        a.click();
        setTimeout(() => URL.revokeObjectURL(objUrl), 5000);
      } catch (e) {
        hideTopTransferRingNow();
        showToast(e.message, "err");
      }
    },
    onDelete: async (doc) => {
      if (!confirm(`Delete "${doc.title}"?`)) return;
      try {
        await api("DELETE", `/api/documents/${encodeURIComponent(doc.doc_uid)}`);
        invalidateThumbCache(doc.doc_uid);
        state.selectedIds.delete(doc.doc_uid);
        updateMultiSelectBar();
        showToast("Deleted", "ok");
        await loadBootstrap(false);
      } catch (e) { showToast(e.message, "err"); }
    },
  });
}

function extractRelation(cust, kind) {
  const direct = String(kind === "father" ? (cust.father_name || "") : (cust.mother_name || "")).trim();
  if (direct) return direct;
  for (const cf of cust.custom_fields || []) {
    const k = String(cf?.key || "").trim().toLowerCase();
    const v = String(cf?.value || "").trim();
    if (!v) continue;
    if (kind === "father" && (k.includes("father") || k.includes("s/o") || k.includes("d/o"))) return v;
    if (kind === "mother" && k.includes("mother")) return v;
  }
  return "";
}

function renderProfileAndCard() {
  const c = state.customer || {};
  state.cardEl = renderCr80Card($("cr80Host"), c);
  const grid = $("profileKvGrid");
  grid.textContent = "";
  const father = extractRelation(c, "father");
  const mother = extractRelation(c, "mother");

  const coreMap = {
    user_id: ["User ID (Locked)", c.user_id || "—", true],
    full_name: ["Name", c.full_name || "—", true],
    father_name: ["Father's Name", father || "—", false],
    mother_name: ["Mother's Name", mother || "—", false],
    phone: ["Mobile", c.phone || "—", true],
    dob: ["DOB", c.dob || "—", true],
    email: ["Email", c.email || "—", false],
    address: ["Address", c.address || "—", true],
    blood_group: ["Blood Group", c.blood_group || "O+", false],
  };
  const defOrder = ["user_id", ...DEFAULT_CORE_ORDER];
  const savedOrd = Array.isArray(c.profile_order) ? c.profile_order : [];
  const finalOrd = [...savedOrd.filter((k) => k in coreMap), ...defOrder.filter((k) => !savedOrd.includes(k))];

  for (const fk of finalOrd) {
    const [k, v, locked] = coreMap[fk];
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
  const basePath = doc && String(doc.ext || "").toLowerCase() === ".pdf"
    ? `/api/documents/${encodeURIComponent(uid)}/preview-image?page=1`
    : `/api/documents/${encodeURIComponent(uid)}/file`;
  $("studioPreviewImg").src = doc ? docUrlWithAuth(doc, basePath) : `${basePath}?t=${Date.now()}`;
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
  state.folderLocks = res.folder_locks || [];
  state.lockedDocCounts = res.locked_doc_counts || {};
  state.ownerUnlockedAll = Boolean(res.owner_unlocked_all);
  state.ledger = res.ledger || null;
  state.recentActivity = res.recent_activity || [];
  updateRelockBtn();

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

function renderCoreProfileOrderEditor() {
  const host = $("coreProfileOrderEditor");
  if (!host) return;
  host.textContent = "";
  const keys = [...state.draftProfileOrder];
  keys.forEach((keyName, idx) => {
    const meta = CORE_FIELD_META[keyName];
    if (!meta) return;
    const row = document.createElement("div");
    row.className = "order-row";

    const lbl = document.createElement("label");
    lbl.textContent = meta.label;

    const inp = document.createElement("input");
    inp.type = meta.type || "text";
    if (meta.required) inp.required = true;
    if (meta.placeholder) inp.placeholder = meta.placeholder;
    inp.value = state.draftProfileValues[keyName] || "";
    inp.addEventListener("input", () => { state.draftProfileValues[keyName] = inp.value; });

    const up = document.createElement("button");
    up.type = "button";
    up.className = "btn btn-sm btn-icon-sm";
    up.textContent = "▲";
    up.title = "Move Up";
    up.disabled = idx === 0;
    up.addEventListener("click", () => {
      if (idx <= 0) return;
      const arr = state.draftProfileOrder;
      [arr[idx - 1], arr[idx]] = [arr[idx], arr[idx - 1]];
      renderCoreProfileOrderEditor();
    });

    const dn = document.createElement("button");
    dn.type = "button";
    dn.className = "btn btn-sm btn-icon-sm";
    dn.textContent = "▼";
    dn.title = "Move Down";
    dn.disabled = idx === keys.length - 1;
    dn.addEventListener("click", () => {
      if (idx >= keys.length - 1) return;
      const arr = state.draftProfileOrder;
      [arr[idx + 1], arr[idx]] = [arr[idx], arr[idx + 1]];
      renderCoreProfileOrderEditor();
    });

    row.append(lbl, inp, up, dn);
    host.appendChild(row);
  });
}

function renderCustomFieldsEditor() {
  const host = $("customFieldsEditor");
  host.textContent = "";
  state.draftCustomFields.forEach((cf, idx) => {
    const row = document.createElement("div");
    row.className = "cf-row";
    const ki = document.createElement("input");
    ki.placeholder = "Label (e.g. PAN / Aadhaar)";
    ki.value = cf.key || "";
    ki.addEventListener("input", () => { state.draftCustomFields[idx].key = ki.value; });
    const vi = document.createElement("input");
    vi.placeholder = "Value";
    vi.value = cf.value || "";
    vi.addEventListener("input", () => { state.draftCustomFields[idx].value = vi.value; });

    const up = document.createElement("button");
    up.type = "button";
    up.className = "btn btn-sm btn-icon-sm";
    up.textContent = "▲";
    up.disabled = idx === 0;
    up.addEventListener("click", () => {
      if (idx <= 0) return;
      const arr = state.draftCustomFields;
      [arr[idx - 1], arr[idx]] = [arr[idx], arr[idx - 1]];
      renderCustomFieldsEditor();
    });

    const dn = document.createElement("button");
    dn.type = "button";
    dn.className = "btn btn-sm btn-icon-sm";
    dn.textContent = "▼";
    dn.disabled = idx === state.draftCustomFields.length - 1;
    dn.addEventListener("click", () => {
      if (idx >= state.draftCustomFields.length - 1) return;
      const arr = state.draftCustomFields;
      [arr[idx + 1], arr[idx]] = [arr[idx], arr[idx + 1]];
      renderCustomFieldsEditor();
    });

    const del = document.createElement("button");
    del.type = "button";
    del.className = "btn btn-danger btn-icon-sm";
    del.appendChild(svgIcon("trash", 14));
    del.addEventListener("click", () => {
      state.draftCustomFields.splice(idx, 1);
      renderCustomFieldsEditor();
    });
    row.append(ki, vi, up, dn, del);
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
  $("folderLockBtn").addEventListener("click", () => openFolderLockModal());
  $("relockFoldersBtn").addEventListener("click", async () => {
    state.activeCat = "ALL";
    state.activeSubCat = "ALL";
    await relockClosedFolders("ALL", "ALL", true);
    showToast("Protected folders locked", "info");
  });
  $("logoutBtn").addEventListener("click", async () => {
    await relockClosedFolders("ALL", "ALL", true).catch(() => {});
    clearThumbCache();
    await api("POST", "/api/auth/logout", {}).catch(() => {});
    state.customer = null;
    $("appSection").classList.add("hidden");
    $("authSection").classList.remove("hidden");
  });

  $("prevPdfPageBtn").addEventListener("click", () => {
    if (!state.previewDoc || state.previewPage <= 1) return;
    state.previewPage -= 1;
    $("pdfPageLbl").textContent = `Page ${state.previewPage}`;
    $("prevPdfPageBtn").disabled = state.previewPage <= 1;
    const im = $("previewBody").querySelector("img");
    if (im) im.src = docUrlWithAuth(state.previewDoc, `/api/documents/${encodeURIComponent(state.previewDoc.doc_uid)}/preview-image?page=${state.previewPage}`);
  });
  $("nextPdfPageBtn").addEventListener("click", () => {
    if (!state.previewDoc) return;
    state.previewPage += 1;
    $("pdfPageLbl").textContent = `Page ${state.previewPage}`;
    $("prevPdfPageBtn").disabled = false;
    const im = $("previewBody").querySelector("img");
    if (im) im.src = docUrlWithAuth(state.previewDoc, `/api/documents/${encodeURIComponent(state.previewDoc.doc_uid)}/preview-image?page=${state.previewPage}`);
  });

  $("fuCancelBtn").addEventListener("click", () => {
    showModal("folderUnlockModal", false);
    if (_pwPromptResolve) { const r = _pwPromptResolve; _pwPromptResolve = null; r(false); }
  });
  $("folderUnlockForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    $("fuErr").classList.add("hidden");
    const pw = $("fuPassword").value;
    try {
      const fn = $("folderUnlockModal")._onSubmit;
      const result = fn ? await fn(pw) : pw;
      showModal("folderUnlockModal", false);
      if (_pwPromptResolve) { const r = _pwPromptResolve; _pwPromptResolve = null; r(result); }
    } catch (err) {
      $("fuErr").textContent = err.message;
      $("fuErr").classList.remove("hidden");
    }
  });
  $("folderLockForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const stype = $("flScopeType").value;
    const cat = $("flCatSelect").value;
    const sub = $("flSubSelect").value || "";
    const skey = stype === "subcategory" ? `${cat}|${sub}` : cat;
    const act = $("flActionSelect").value;
    if ((act === "set" || act === "change")) {
      if ($("flNewPw").value.length < 4) { showToast("Folder password min 4 chars", "err"); return; }
      if ($("flNewPw").value !== $("flConfirmPw").value) { showToast("Passwords do not match", "err"); return; }
    }
    try {
      const res = await api("POST", "/api/me/folders/lock", {
        scope_type: stype,
        scope_key: skey,
        action: act,
        current_password: $("flCurPw").value,
        new_password: $("flNewPw").value,
      });
      if (res.folder_locks) state.folderLocks = res.folder_locks;
      state.unlockedTokens.delete(`${stype}:${skey.toLowerCase()}`);
      updateRelockBtn();
      showModal("folderLockModal", false);
      showToast(res.message || "Folder lock updated", "ok");
      await loadBootstrap(false);
    } catch (err) { showToast(err.message, "err"); }
  });

  $("uploadTriggerBtn").addEventListener("click", () => {
    fillCategorySelect("upCategory", state.activeCat === "ALL" ? "General" : state.activeCat);
    syncSubCatSelect("upCategory", "upSubCategory", "");
    $("upFileSummary").textContent = "Select one or multiple files to encrypt & upload.";
    showModal("uploadModal", true);
  });
  $("upFile").addEventListener("change", () => {
    const fl = Array.from($("upFile").files || []);
    $("upFileSummary").textContent = fl.length
      ? `${fl.length} file(s) selected: ${fl.slice(0, 3).map((x) => x.name).join(", ")}${fl.length > 3 ? ` (+${fl.length - 3} more)` : ""}`
      : "Select one or multiple files to encrypt & upload.";
  });
  $("upCategory").addEventListener("change", () => syncSubCatSelect("upCategory", "upSubCategory"));
  $("edCategory").addEventListener("change", () => syncSubCatSelect("edCategory", "edSubCategory"));

  $("uploadForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const files = Array.from($("upFile").files || []);
    if (!files.length) return;
    const cat = $("upCategory").value || "General";
    const sub = $("upSubCategory").value || "";
    if (!isFolderAccessible(cat, "")) {
      const ok = await promptUnlockFolder("category", cat, cat);
      if (!ok) return;
    }
    if (sub && isScopeLocked("subcategory", `${cat}|${sub}`) && !isFolderAccessible(cat, sub)) {
      const ok = await promptUnlockFolder("subcategory", `${cat}|${sub}`, `${cat} / ${sub}`);
      if (!ok) return;
    }
    const prefix = $("upTitle").value.trim();
    const btn = $("upSubmitBtn");
    const progHost = $("upFileProgressList");
    const ringCtrls = [];
    if (progHost) {
      progHost.textContent = "";
      for (const f of files) {
        const rEl = document.createElement("div");
        rEl.className = "up-file-row";
        const nmEl = document.createElement("span");
        nmEl.style.overflow = "hidden";
        nmEl.style.textOverflow = "ellipsis";
        nmEl.style.whiteSpace = "nowrap";
        nmEl.textContent = f.name;
        const rc = createCircularRingCtrl(32, 0);
        rEl.append(nmEl, rc.el);
        progHost.appendChild(rEl);
        ringCtrls.push(rc);
      }
    }
    btn.disabled = true;
    let okN = 0;
    try {
      setTopTransferRing(0, `Uploading ${files.length}`);
      for (let i = 0; i < files.length; i++) {
        const f = files[i];
        btn.textContent = `Uploading ${i + 1} / ${files.length}...`;
        const b64 = await new Promise((res, rej) => {
          const rd = new FileReader();
          rd.onload = () => res(String(rd.result || ""));
          rd.onerror = rej;
          rd.readAsDataURL(f);
        });
        const stem = f.name.replace(/\.[^.]+$/, "") || f.name;
        const title = files.length === 1 ? (prefix || stem) : (prefix ? `${prefix} — ${stem}` : stem);
        await apiUploadWithProgress(
          "/api/documents/upload",
          {
            title,
            category: cat,
            sub_category: sub,
            filename: f.name,
            content_base64: b64,
          },
          (pct) => {
            if (ringCtrls[i]) ringCtrls[i].setPct(pct);
            const overall = Math.round(((i + pct / 100) * 100) / Math.max(1, files.length));
            setTopTransferRing(overall, `Up ${i + 1}/${files.length}`);
          }
        );
        if (ringCtrls[i]) ringCtrls[i].setPct(100);
        okN += 1;
      }
      setTopTransferRing(100, "Uploaded");
      showModal("uploadModal", false);
      $("uploadForm").reset();
      if (progHost) progHost.textContent = "";
      showToast(`Encrypted & uploaded ${okN} file(s)`, "ok");
      await loadBootstrap(false);
    } catch (err) {
      hideTopTransferRingNow();
      showToast(err.message, "err");
      if (okN > 0) await loadBootstrap(false).catch(() => {});
    } finally {
      btn.disabled = false;
      btn.textContent = "Encrypt & Upload";
    }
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
  $("msDownloadBtn").addEventListener("click", async () => {
    const uids = Array.from(state.selectedIds);
    if (!uids.length) return;
    if (uids.length === 1) {
      const doc = state.docs.find((d) => d.doc_uid === uids[0]) || { doc_uid: uids[0] };
      try {
        setTopTransferRing(0, "Downloading");
        const url = docUrlWithAuth(doc, `/api/documents/${encodeURIComponent(uids[0])}/file?download=1`);
        const blob = await fetchBlobWithProgress(
          url,
          { headers: { ...folderTokensHeader() } },
          Number(doc.size_bytes || 0),
          (p) => setTopTransferRing(p, doc.title || "File")
        );
        const objUrl = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = objUrl;
        a.download = doc.original_name || `${uids[0]}${doc.ext || ""}`;
        a.click();
        setTimeout(() => URL.revokeObjectURL(objUrl), 5000);
      } catch (e) {
        hideTopTransferRingNow();
        showToast(e.message, "err");
      }
      return;
    }
    try {
      const sumBytes = uids.reduce((acc, u) => {
        const d = state.docs.find((x) => x.doc_uid === u);
        return acc + Number(d?.size_bytes || 0);
      }, 0);
      setTopTransferRing(0, `ZIP (${uids.length})`);
      const blob = await fetchBlobWithProgress(
        "/api/documents/download-zip",
        {
          method: "POST",
          headers: { "Content-Type": "application/json", ...folderTokensHeader() },
          body: JSON.stringify({ doc_uids: uids }),
        },
        sumBytes,
        (p) => setTopTransferRing(p, `ZIP (${uids.length})`)
      );
      const objUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = objUrl;
      a.download = "documents.zip";
      a.click();
      setTimeout(() => URL.revokeObjectURL(objUrl), 5000);
      showToast(`Downloaded ${uids.length} files (ZIP)`, "ok");
    } catch (e) {
      hideTopTransferRingNow();
      showToast(e.message, "err");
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
    const btn = $("studioApplyBtn");
    const infoEl = $("studioResultInfo");
    const fMode = $("studioFilter").value;
    const filterMap = {
      none: {},
      enhance: { brightness: 1.08, contrast: 1.16, saturation: 1.12, sharpness: 1.25 },
      bw: { grayscale: true, contrast: 1.25, sharpness: 1.15 },
      scan: { grayscale: true, contrast: 1.45, brightness: 1.08, sharpness: 1.35 },
    };
    const tone = filterMap[fMode] || {};
    const fmt = String($("studioFormat").value || "JPEG").toLowerCase();
    const targetKbVal = Number($("studioTargetKb").value || 0);
    const saveMode = $("studioSaveMode") ? $("studioSaveMode").value : "new_version";
    btn.disabled = true;
    btn.textContent = "Compressing & Saving...";
    if (infoEl) infoEl.textContent = "";
    try {
      const res = await api("POST", `/api/documents/${encodeURIComponent(uid)}/process`, {
        rotate_deg: state.studioRot,
        ops: state.studioRot ? [{ op: "rotate", deg: state.studioRot }] : [],
        format: fmt === "jpeg" ? "jpg" : fmt,
        target_kb: targetKbVal > 0 ? targetKbVal : null,
        save_mode: saveMode,
        ...tone,
      });
      invalidateThumbCache(uid);
      if (res.document?.doc_uid) invalidateThumbCache(res.document.doc_uid);
      const outKb = res.output_kb || (res.document?.size_bytes ? (Number(res.document.size_bytes) / 1024).toFixed(1) : null);
      const kbMsg = outKb ? `Final size: ${outKb} KB` : "Saved cleanly";
      if (infoEl) infoEl.textContent = kbMsg;
      showToast(`Document saved · ${kbMsg}`, "ok");
      await loadBootstrap(false);
    } catch (e) {
      if (infoEl) infoEl.textContent = e.message;
      showToast(e.message, "err");
    } finally {
      btn.disabled = false;
      btn.textContent = "Save Document";
    }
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
    state.draftProfileValues = {
      full_name: c.full_name || "",
      father_name: extractRelation(c, "father"),
      mother_name: extractRelation(c, "mother"),
      phone: c.phone || "",
      dob: c.dob || "",
      blood_group: c.blood_group || "",
      email: c.email || "",
      address: c.address || "",
    };
    const savedOrd = Array.isArray(c.profile_order) ? c.profile_order : [];
    state.draftProfileOrder = [
      ...savedOrd.filter((k) => k in CORE_FIELD_META),
      ...DEFAULT_CORE_ORDER.filter((k) => !savedOrd.includes(k)),
    ];
    state.draftCustomFields = (c.custom_fields || []).map((x) => ({ key: x.key || "", value: x.value || "" }));
    renderCoreProfileOrderEditor();
    renderCustomFieldsEditor();
    showModal("profileModal", true);
  });
  $("addCustomFieldBtn").addEventListener("click", () => {
    state.draftCustomFields.push({ key: "", value: "" });
    renderCustomFieldsEditor();
  });
  $("profileForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const v = state.draftProfileValues || {};
    try {
      await api("PUT", "/api/me/profile", {
        full_name: String(v.full_name || "").trim(),
        father_name: String(v.father_name || "").trim(),
        mother_name: String(v.mother_name || "").trim(),
        phone: String(v.phone || "").trim(),
        dob: String(v.dob || "").trim(),
        blood_group: String(v.blood_group || "").trim(),
        email: String(v.email || "").trim(),
        address: String(v.address || "").trim(),
        profile_order: [...state.draftProfileOrder],
        custom_fields: state.draftCustomFields.filter((x) => x.key && x.key.trim()),
      });
      showModal("profileModal", false);
      showToast("Profile & display order saved", "ok");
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
