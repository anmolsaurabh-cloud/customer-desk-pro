(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);

  const state = {
    customer: null,
    docs: [],
    categories: ["ID Proof", "Education", "Finance", "General"],
    subCategories: {},
    selectedCategory: "ALL",
    selectedSubCategory: "ALL",
    selectedFile: null,
    flipped: false,
    ledger: null,
    draftCustomFields: [],
  };

  function formatBytes(bytes) {
    if (!bytes) return "0 KB";
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  function initials(name) {
    const parts = (name || "CD").trim().split(/\s+/);
    return parts.slice(0, 2).map((p) => p[0]?.toUpperCase() || "").join("") || "CD";
  }

  function renderQrPattern(seedText) {
    const box = $("card-qr");
    box.innerHTML = "";
    let hash = 2166136261;
    for (let i = 0; i < seedText.length; i++) {
      hash ^= seedText.charCodeAt(i);
      hash = Math.imul(hash, 16777619);
    }
    for (let i = 0; i < 49; i++) {
      const bit = document.createElement("i");
      const r = Math.floor(i / 7);
      const c = i % 7;
      const isCorner = (r < 2 && c < 2) || (r < 2 && c > 4) || (r > 4 && c < 2);
      const v = (hash >>> (i % 24)) ^ (i * 7);
      if (isCorner || (v & 1)) bit.className = "on";
      box.appendChild(bit);
    }
  }

  async function api(url, opts = {}) {
    const res = await fetch(url, {
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
      ...opts,
    });
    const data = await res.json().catch(() => ({ ok: false, error: "Unexpected response" }));
    if (!res.ok || data.ok === false) {
      throw new Error(data.error || `HTTP ${res.status}`);
    }
    return data;
  }

  function showLogin() {
    $("login-view").classList.remove("hidden");
    $("portal-view").classList.add("hidden");
  }

  function showPortal() {
    $("login-view").classList.add("hidden");
    $("portal-view").classList.remove("hidden");
  }

  function getSubCatsFor(catName) {
    const map = state.subCategories || {};
    if (map[catName]) return map[catName];
    const match = Object.keys(map).find((k) => k.toLowerCase() === String(catName || "").toLowerCase());
    return match ? map[match] : [];
  }

  function syncSubCategorySelect(selectId, catName, currentVal = "") {
    const sel = $(selectId);
    if (!sel) return;
    const subs = getSubCatsFor(catName);
    sel.innerHTML = "";
    const defOpt = document.createElement("option");
    defOpt.value = "";
    defOpt.textContent = subs.length ? "Sub-Category (optional)" : "No sub-categories yet";
    sel.appendChild(defOpt);
    for (const s of subs) {
      const opt = document.createElement("option");
      opt.value = s;
      opt.textContent = s;
      sel.appendChild(opt);
    }
    if (currentVal && !subs.includes(currentVal)) {
      const curOpt = document.createElement("option");
      curOpt.value = currentVal;
      curOpt.textContent = currentVal;
      sel.appendChild(curOpt);
    }
    sel.value = currentVal || "";
  }

  function syncCategorySelects() {
    const list = state.categories?.length ? state.categories : ["ID Proof", "Education", "Finance", "General"];
    for (const id of ["doc-category", "de-category"]) {
      const sel = $(id);
      if (!sel) continue;
      const prev = sel.value;
      sel.innerHTML = "";
      for (const c of list) {
        const opt = document.createElement("option");
        opt.value = c;
        opt.textContent = c;
        sel.appendChild(opt);
      }
      if (prev && list.includes(prev)) sel.value = prev;
      else if (id === "doc-category" && list.includes("General")) sel.value = "General";
    }
    const filter = $("cat-filter");
    if (filter) {
      filter.innerHTML = `<option value="ALL">All Categories</option>`;
      for (const c of list) {
        const opt = document.createElement("option");
        opt.value = c;
        opt.textContent = c;
        filter.appendChild(opt);
      }
      filter.value = list.includes(state.selectedCategory) ? state.selectedCategory : "ALL";
    }
    syncSubCategorySelect("doc-subcategory", $("doc-category")?.value || "General");
    renderCategoryBar();
  }

  function renderCategoryBar() {
    const bar = $("cust-cat-bar");
    if (!bar) return;
    bar.innerHTML = "";
    const counts = {};
    for (const d of state.docs) {
      const c = d.category || "General";
      counts[c] = (counts[c] || 0) + 1;
    }

    const mkPill = (label, catKey, deletable = false) => {
      const pill = document.createElement("div");
      pill.className = `cat-pill${state.selectedCategory === catKey ? " active" : ""}`;
      const txt = document.createElement("span");
      txt.textContent = label;
      pill.appendChild(txt);
      pill.addEventListener("click", (ev) => {
        if (ev.target.classList.contains("del-x")) return;
        state.selectedCategory = catKey;
        state.selectedSubCategory = "ALL";
        if ($("cat-filter")) $("cat-filter").value = catKey;
        renderCategoryBar();
        renderDocuments();
      });
      if (deletable) {
        const del = document.createElement("button");
        del.type = "button";
        del.className = "del-x";
        del.title = `Delete category "${catKey}"`;
        del.textContent = "×";
        del.addEventListener("click", async (ev) => {
          ev.stopPropagation();
          const n = counts[catKey] || 0;
          const msg = n > 0
            ? `Delete category "${catKey}"? Its ${n} document(s) will move safely to "General".`
            : `Delete category "${catKey}"?`;
          if (!confirm(msg)) return;
          try {
            const res = await api("/api/me/categories/delete", {
              method: "POST",
              body: JSON.stringify({ name: catKey }),
            });
            state.categories = res.categories || state.categories;
            if (res.sub_categories) state.subCategories = res.sub_categories;
            if (state.selectedCategory === catKey) state.selectedCategory = "ALL";
            await loadPortalData();
          } catch (err) {
            alert(err.message);
          }
        });
        pill.appendChild(del);
      }
      return pill;
    };

    bar.appendChild(mkPill(`All (${state.docs.length})`, "ALL", false));
    for (const c of state.categories) {
      const isDefaultGeneral = c.toLowerCase() === "general";
      bar.appendChild(mkPill(`${c} (${counts[c] || 0})`, c, !isDefaultGeneral));
    }

    // Sub-category bar (defined by ADMIN-2 inside the active category)
    const subBar = $("cust-subcat-bar");
    if (subBar) {
      const subs = state.selectedCategory !== "ALL" ? getSubCatsFor(state.selectedCategory) : [];
      if (!subs.length) {
        subBar.classList.add("hidden");
        subBar.innerHTML = "";
      } else {
        subBar.classList.remove("hidden");
        subBar.innerHTML = "";
        const lbl = document.createElement("span");
        lbl.className = "muted";
        lbl.style.fontSize = "0.75rem";
        lbl.textContent = `${state.selectedCategory} Sub-Categories:`;
        subBar.appendChild(lbl);

        const mkSub = (label, key) => {
          const b = document.createElement("button");
          b.type = "button";
          b.className = `cat-pill${state.selectedSubCategory === key ? " active" : ""}`;
          b.style.padding = "4px 10px";
          b.style.fontSize = "0.74rem";
          b.textContent = label;
          b.addEventListener("click", () => {
            state.selectedSubCategory = key;
            renderCategoryBar();
            renderDocuments();
          });
          return b;
        };
        subBar.appendChild(mkSub("All", "ALL"));
        for (const s of subs) subBar.appendChild(mkSub(s, s));
      }
    }
  }

  function renderProfile(cust, docCount, ledger) {
    $("topbar-user").textContent = `${cust.full_name} • ${cust.user_id}`;
    $("card-name").textContent = cust.full_name;
    $("card-uid").textContent = cust.user_id;
    $("card-uid-back").textContent = cust.user_id;
    $("card-phone").textContent = cust.phone || "No mobile added";
    $("card-email").textContent = cust.email || "—";
    $("card-dob").textContent = cust.dob || "—";
    $("card-address").textContent = cust.address || "—";
    $("card-blood").textContent = cust.blood_group || "—";
    $("card-tier").textContent = cust.tier || "VERIFIED MEMBER";
    $("card-since").textContent = (cust.created_at || "2026").slice(0, 4);

    const avatarBox = $("card-initials");
    avatarBox.innerHTML = "";
    if (cust.photo_base64 && cust.photo_base64.startsWith("data:image/")) {
      const img = document.createElement("img");
      img.src = cust.photo_base64;
      img.alt = "Photo";
      img.style.cssText = "width:100%;height:100%;object-fit:cover;border-radius:14px";
      avatarBox.appendChild(img);
    } else {
      avatarBox.textContent = initials(cust.full_name);
    }

    $("kpi-docs").textContent = String(docCount);
    $("kpi-due").textContent = `₹${Number(ledger?.total_due || 0).toFixed(0)}`;
    renderQrPattern(`${cust.user_id}|${cust.full_name}`);

    // Profile KV list (strictly safe textContent — zero XSS)
    const kvList = $("profile-kv-list");
    if (kvList) {
      kvList.innerHTML = "";
      const coreRows = [
        ["Username (Locked)", cust.user_id],
        ["Name (Constant)", cust.full_name || "—"],
        ["Mobile (Constant)", cust.phone || "—"],
        ["DOB (Constant)", cust.dob || "—"],
        ["Address (Constant)", cust.address || "—"],
        ["Email", cust.email || "—"],
        ["Blood Group", cust.blood_group || "—"],
      ];
      for (const cf of cust.custom_fields || []) {
        if (cf?.key) coreRows.push([cf.key, cf.value || "—"]);
      }
      for (const [k, v] of coreRows) {
        const row = document.createElement("div");
        row.className = "profile-kv-row";
        const kl = document.createElement("span");
        kl.className = "profile-kv-key";
        kl.textContent = k;
        const vl = document.createElement("span");
        vl.className = "profile-kv-val";
        vl.textContent = v;
        row.append(kl, vl);
        kvList.appendChild(row);
      }
    }
  }

  function renderDocuments() {
    const q = $("doc-search").value.trim().toLowerCase();
    const cat = state.selectedCategory || $("cat-filter").value || "ALL";
    const subCat = state.selectedSubCategory || "ALL";
    const sortBy = $("doc-sort")?.value || "newest";
    const filtered = state.docs.filter((d) => {
      const catOk = cat === "ALL" || (d.category || "General").toLowerCase() === cat.toLowerCase();
      const subOk = subCat === "ALL" || (d.sub_category || "").toLowerCase() === subCat.toLowerCase();
      const qOk = !q ||
        (d.title || "").toLowerCase().includes(q) ||
        (d.original_name || "").toLowerCase().includes(q) ||
        (d.sub_category || "").toLowerCase().includes(q);
      return catOk && subOk && qOk;
    });
    if (sortBy === "name") filtered.sort((a, b) => a.title.localeCompare(b.title));
    else if (sortBy === "category") filtered.sort((a, b) => a.category.localeCompare(b.category));
    else if (sortBy === "size") filtered.sort((a, b) => b.size_bytes - a.size_bytes);

    const list = $("doc-list");
    list.innerHTML = "";
    if (!filtered.length) {
      const emp = document.createElement("div");
      emp.className = "empty-state";
      emp.textContent = "No documents match your filter. Upload your first PDF or image above.";
      list.appendChild(emp);
      return;
    }

    for (const d of filtered) {
      const row = document.createElement("div");
      row.className = "doc-item";

      const info = document.createElement("div");
      info.className = "doc-info";
      const titleEl = document.createElement("div");
      titleEl.className = "doc-title";
      titleEl.textContent = d.title;

      const metaEl = document.createElement("div");
      metaEl.className = "doc-meta";
      const catSpan = document.createElement("span");
      catSpan.className = "cat-tag";
      catSpan.textContent = d.category || "General";
      metaEl.appendChild(catSpan);

      if (d.sub_category) {
        const subSpan = document.createElement("span");
        subSpan.className = "sub-tag";
        subSpan.textContent = d.sub_category;
        metaEl.appendChild(subSpan);
      }

      const szSpan = document.createElement("span");
      szSpan.textContent = formatBytes(d.size_bytes);
      const dtSpan = document.createElement("span");
      dtSpan.textContent = (d.created_at || "").slice(0, 10);
      metaEl.append(szSpan, dtSpan);
      info.append(titleEl, metaEl);

      const actions = document.createElement("div");
      actions.className = "doc-actions";

      const viewBtn = document.createElement("button");
      viewBtn.className = "btn btn-ghost sm";
      viewBtn.textContent = "View";
      viewBtn.onclick = () => openPreview(d);

      const dlBtn = document.createElement("a");
      dlBtn.className = "btn btn-primary sm";
      dlBtn.textContent = "Download";
      dlBtn.href = `/api/documents/${encodeURIComponent(d.doc_uid)}/download`;
      dlBtn.download = d.original_name;

      const editBtn = document.createElement("button");
      editBtn.className = "btn btn-ghost sm";
      editBtn.textContent = "Edit";
      editBtn.onclick = () => {
        $("de-uid").value = d.doc_uid;
        $("de-title").value = d.title;
        $("de-issue").value = d.issue_date || "";
        $("de-expiry").value = d.expiry_date || "";
        const catSel = $("de-category");
        catSel.value = d.category || "General";
        syncSubCategorySelect("de-sub", catSel.value, d.sub_category || "");
        $("doc-edit-status").classList.add("hidden");
        $("doc-edit-modal").classList.remove("hidden");
      };

      const studioBtn = document.createElement("button");
      studioBtn.className = "btn btn-primary sm";
      studioBtn.textContent = "Studio";
      studioBtn.onclick = () => openStudioModal(d);

      const delBtn = document.createElement("button");
      delBtn.className = "btn btn-danger-soft sm";
      delBtn.textContent = "Delete";
      delBtn.onclick = () => deleteDoc(d);

      actions.append(viewBtn, studioBtn, editBtn, dlBtn, delBtn);
      row.append(info, actions);
      list.appendChild(row);
    }
  }

  function openPreview(doc) {
    $("preview-title").textContent = doc.title;
    const dl = $("preview-download");
    dl.href = `/api/documents/${encodeURIComponent(doc.doc_uid)}/download`;
    dl.download = doc.original_name;

    const body = $("preview-body");
    body.innerHTML = "";
    const viewUrl = `/api/documents/${encodeURIComponent(doc.doc_uid)}/view`;
    if (doc.ext.toLowerCase() === ".pdf") {
      const iframe = document.createElement("iframe");
      iframe.src = viewUrl;
      body.appendChild(iframe);
    } else if ([".png", ".jpg", ".jpeg", ".webp", ".bmp"].includes(doc.ext.toLowerCase())) {
      const img = document.createElement("img");
      img.src = viewUrl;
      img.alt = doc.title;
      body.appendChild(img);
    } else {
      const emp = document.createElement("div");
      emp.className = "empty-state";
      emp.textContent = "Preview not available inline. Click Download above.";
      body.appendChild(emp);
    }
    $("preview-modal").classList.remove("hidden");
  }

  async function deleteDoc(doc) {
    if (!confirm(`Delete "${doc.title}" permanently?`)) return;
    try {
      await api(`/api/documents/${encodeURIComponent(doc.doc_uid)}`, { method: "DELETE" });
      await loadPortalData();
    } catch (err) {
      alert(err.message);
    }
  }

  function applyCustomerBootstrap(boot, saveCache = false) {
    state.customer = boot.customer;
    state.docs = boot.documents || [];
    state.categories = boot.categories || state.categories;
    state.subCategories = boot.sub_categories || {};
    state.ledger = boot.ledger || {};
    if (boot.encryption?.cipher && $("enc-badge")) {
      $("enc-badge").textContent = `${boot.encryption.cipher} • ${boot.encryption.key_bits || 256}-bit`;
    }
    syncCategorySelects();
    renderProfile(boot.customer, boot.doc_count ?? state.docs.length, state.ledger);
    renderDocuments();

    const audit = $("audit-list");
    audit.innerHTML = "";
    for (const item of boot.recent_activity || []) {
      const li = document.createElement("li");
      const left = document.createElement("span");
      const act = document.createElement("strong");
      act.textContent = item.action || "";
      left.append(act, document.createTextNode(` · ${item.detail || ""}`));
      const right = document.createElement("span");
      right.className = "muted";
      right.textContent = (item.created_at || "").slice(5, 16);
      li.append(left, right);
      audit.appendChild(li);
    }
    showPortal();
    if (saveCache && boot.customer?.user_id) {
      try {
        localStorage.setItem(`cdp_cust_boot_${String(boot.customer.user_id).toUpperCase()}`, JSON.stringify(boot));
      } catch (_) {}
    }
  }

  async function loadPortalData() {
    const boot = await api("/api/customer/bootstrap");
    applyCustomerBootstrap(boot, true);
  }

  function fileToBase64(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ""));
      reader.onerror = () => reject(new Error("Could not read file"));
      reader.readAsDataURL(file);
    });
  }

  function setSelectedFile(file) {
    state.selectedFile = file || null;
    const lbl = $("selected-file-label");
    if (file) {
      lbl.textContent = `${file.name} (${formatBytes(file.size)})`;
      lbl.classList.remove("hidden");
      if (!$("doc-title").value.trim()) {
        $("doc-title").value = file.name.replace(/\.[^.]+$/, "");
      }
    } else {
      lbl.classList.add("hidden");
    }
  }

  // ── Profile Edit & Custom Fields Modal ───────────────────────────────────
  function renderDraftCustomFields() {
    const box = $("pf-cf-list");
    if (!box) return;
    box.innerHTML = "";
    if (!state.draftCustomFields.length) {
      const empty = document.createElement("div");
      empty.className = "muted";
      empty.style.fontSize = "0.78rem";
      empty.textContent = "No custom fields yet. Click '+ Add Field' to add extra profile details.";
      box.appendChild(empty);
      return;
    }
    state.draftCustomFields.forEach((cf, idx) => {
      const row = document.createElement("div");
      row.className = "cf-row";
      const kIn = document.createElement("input");
      kIn.type = "text";
      kIn.placeholder = "Field Name (e.g. Father Name)";
      kIn.maxLength = 40;
      kIn.value = cf.key || "";
      kIn.addEventListener("input", () => { state.draftCustomFields[idx].key = kIn.value; });

      const vIn = document.createElement("input");
      vIn.type = "text";
      vIn.placeholder = "Value";
      vIn.maxLength = 240;
      vIn.value = cf.value || "";
      vIn.addEventListener("input", () => { state.draftCustomFields[idx].value = vIn.value; });

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "btn btn-danger-soft xs";
      delBtn.textContent = "Delete";
      delBtn.addEventListener("click", () => {
        state.draftCustomFields.splice(idx, 1);
        renderDraftCustomFields();
      });

      row.append(kIn, vIn, delBtn);
      box.appendChild(row);
    });
  }

  function openProfileModal() {
    const c = state.customer;
    if (!c) return;
    $("pf-uid").value = c.user_id || "";
    $("pf-name").value = c.full_name || "";
    $("pf-phone").value = c.phone || "";
    $("pf-dob").value = c.dob || "";
    $("pf-address").value = c.address || "";
    $("pf-email").value = c.email || "";
    $("pf-blood").value = c.blood_group || "";
    state.draftCustomFields = (c.custom_fields || []).map((x) => ({ key: x.key || "", value: x.value || "" }));
    renderDraftCustomFields();
    $("profile-status").classList.add("hidden");
    $("profile-modal").classList.remove("hidden");
  }

  $("open-profile-btn")?.addEventListener("click", openProfileModal);
  $("edit-profile-inline-btn")?.addEventListener("click", openProfileModal);
  $("profile-close")?.addEventListener("click", () => $("profile-modal").classList.add("hidden"));
  $("pf-add-cf-btn")?.addEventListener("click", () => {
    state.draftCustomFields.push({ key: "", value: "" });
    renderDraftCustomFields();
  });

  $("profile-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const st = $("profile-status");
    st.classList.add("hidden");
    st.classList.remove("err");
    const btn = $("profile-save-btn");
    btn.disabled = true;
    try {
      const cleanedFields = state.draftCustomFields
        .map((x) => ({ key: (x.key || "").trim(), value: (x.value || "").trim() }))
        .filter((x) => x.key.length > 0);
      await api("/api/me/profile", {
        method: "PUT",
        body: JSON.stringify({
          full_name: $("pf-name").value.trim(),
          phone: $("pf-phone").value.trim(),
          dob: $("pf-dob").value.trim(),
          address: $("pf-address").value.trim(),
          email: $("pf-email").value.trim(),
          blood_group: $("pf-blood").value.trim(),
          custom_fields: cleanedFields,
        }),
      });
      st.textContent = "Profile updated & encrypted successfully!";
      st.classList.remove("hidden");
      await loadPortalData();
    } catch (err) {
      st.textContent = err.message;
      st.classList.add("err");
      st.classList.remove("hidden");
    } finally {
      btn.disabled = false;
    }
  });

  // ── 3D ID Card Tilt & Flip ───────────────────────────────────────────────
  function init3DCard() {
    const stage = $("card-stage");
    const card = $("id-card-3d");
    const sheen = $("holo-sheen");

    stage.addEventListener("pointermove", (e) => {
      const rect = stage.getBoundingClientRect();
      const px = (e.clientX - rect.left) / rect.width;
      const py = (e.clientY - rect.top) / rect.height;
      const rotY = (px - 0.5) * 26 + (state.flipped ? 180 : 0);
      const rotX = (0.5 - py) * 20;
      card.classList.add("dragging");
      card.style.transform = `rotateX(${rotX.toFixed(1)}deg) rotateY(${rotY.toFixed(1)}deg)`;
      sheen.style.transform = `translateX(${((px - 0.5) * 70).toFixed(1)}%)`;
    });

    stage.addEventListener("pointerleave", () => {
      card.classList.remove("dragging");
      card.style.transform = state.flipped ? "rotateY(180deg)" : "rotateY(0deg)";
      sheen.style.transform = "translateX(-20%)";
    });

    $("flip-card-btn").addEventListener("click", () => {
      state.flipped = !state.flipped;
      card.classList.remove("dragging");
      card.classList.toggle("flipped", state.flipped);
      card.style.transform = state.flipped ? "rotateY(180deg)" : "rotateY(0deg)";
    });
  }

  // ── Auth Events ──────────────────────────────────────────────────────────
  $("toggle-pw").addEventListener("click", () => {
    const inp = $("login-pw");
    const isPw = inp.type === "password";
    inp.type = isPw ? "text" : "password";
    $("toggle-pw").textContent = isPw ? "Hide" : "Show";
  });

  $("open-register-btn")?.addEventListener("click", () => {
    $("reg-err").classList.add("hidden");
    $("register-modal").classList.remove("hidden");
  });
  $("register-close")?.addEventListener("click", () => $("register-modal").classList.add("hidden"));
  $("register-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    $("reg-err").classList.add("hidden");
    try {
      await api("/api/auth/register", {
        method: "POST",
        body: JSON.stringify({
          user_id: $("reg-uid").value.trim(),
          full_name: $("reg-name").value.trim(),
          phone: $("reg-phone").value.trim(),
          password: $("reg-pw").value,
        }),
      });
      $("register-modal").classList.add("hidden");
      await loadPortalData();
    } catch (err) {
      $("reg-err").textContent = err.message;
      $("reg-err").classList.remove("hidden");
    }
  });

  $("open-forgot-btn")?.addEventListener("click", () => {
    $("fg-status").classList.add("hidden");
    $("forgot-modal").classList.remove("hidden");
  });
  $("forgot-close")?.addEventListener("click", () => $("forgot-modal").classList.add("hidden"));
  $("forgot-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const st = $("fg-status");
    st.classList.add("hidden");
    st.classList.remove("err");
    try {
      const r = await api("/api/auth/forgot", {
        method: "POST",
        body: JSON.stringify({ user_id: $("fg-uid").value.trim(), phone: $("fg-phone").value.trim() }),
      });
      st.textContent = r.message;
      st.classList.remove("hidden");
    } catch (err) {
      st.textContent = err.message;
      st.classList.add("err");
      st.classList.remove("hidden");
    }
  });

  $("login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errEl = $("login-error");
    errEl.classList.add("hidden");
    const btn = $("login-btn");
    btn.disabled = true;
    btn.textContent = "Signing in...";
    try {
      await api("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({
          user_id: $("login-uid").value.trim(),
          password: $("login-pw").value,
        }),
      });
      await loadPortalData();
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove("hidden");
    } finally {
      btn.disabled = false;
      btn.textContent = "Sign In Securely";
    }
  });

  $("logout-btn").addEventListener("click", async () => {
    const uid = state.customer?.user_id;
    await api("/api/auth/logout", { method: "POST" }).catch(() => {});
    if (uid) {
      try { localStorage.removeItem(`cdp_cust_boot_${String(uid).toUpperCase()}`); } catch (_) {}
    }
    state.customer = null;
    state.docs = [];
    showLogin();
  });

  // ── Category Add & Sub-Category Sync ─────────────────────────────────────
  $("add-cat-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const name = $("cust-new-cat").value.trim();
    if (!name) return;
    try {
      const res = await api("/api/me/categories", {
        method: "POST",
        body: JSON.stringify({ name }),
      });
      $("cust-new-cat").value = "";
      state.categories = res.categories || state.categories;
      if (res.sub_categories) state.subCategories = res.sub_categories;
      syncCategorySelects();
      $("doc-category").value = name;
      syncSubCategorySelect("doc-subcategory", name);
    } catch (err) {
      alert(err.message);
    }
  });

  $("doc-category")?.addEventListener("change", () => {
    syncSubCategorySelect("doc-subcategory", $("doc-category").value);
  });
  $("de-category")?.addEventListener("change", () => {
    syncSubCategorySelect("de-sub", $("de-category").value);
  });

  // ── Upload & Filter ──────────────────────────────────────────────────────
  $("drop-area").addEventListener("click", () => $("file-input").click());
  $("file-input").addEventListener("change", (e) => setSelectedFile(e.target.files?.[0]));
  $("drop-area").addEventListener("dragover", (e) => {
    e.preventDefault();
    $("drop-area").classList.add("drag-over");
  });
  $("drop-area").addEventListener("dragleave", () => $("drop-area").classList.remove("drag-over"));
  $("drop-area").addEventListener("drop", (e) => {
    e.preventDefault();
    $("drop-area").classList.remove("drag-over");
    setSelectedFile(e.dataTransfer?.files?.[0]);
  });

  $("upload-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const status = $("upload-status");
    status.classList.add("hidden");
    status.classList.remove("err");
    if (!state.selectedFile) {
      status.textContent = "Please choose a file first.";
      status.classList.add("err");
      status.classList.remove("hidden");
      return;
    }
    const btn = $("upload-btn");
    btn.disabled = true;
    btn.textContent = "Encrypting...";
    try {
      const b64 = await fileToBase64(state.selectedFile);
      await api("/api/documents/upload", {
        method: "POST",
        body: JSON.stringify({
          filename: state.selectedFile.name,
          title: $("doc-title").value.trim() || state.selectedFile.name,
          category: $("doc-category").value,
          sub_category: $("doc-subcategory")?.value || "",
          content_base64: b64,
        }),
      });
      setSelectedFile(null);
      $("file-input").value = "";
      $("doc-title").value = "";
      status.textContent = "Encrypted (AES-256-GCM) & uploaded securely to your private vault.";
      status.classList.remove("hidden");
      await loadPortalData();
    } catch (err) {
      status.textContent = err.message;
      status.classList.add("err");
      status.classList.remove("hidden");
    } finally {
      btn.disabled = false;
      btn.textContent = "Upload";
    }
  });

  $("doc-search").addEventListener("input", renderDocuments);
  $("cat-filter").addEventListener("change", () => {
    state.selectedCategory = $("cat-filter").value;
    state.selectedSubCategory = "ALL";
    renderCategoryBar();
    renderDocuments();
  });
  $("doc-sort")?.addEventListener("change", renderDocuments);

  $("upload-photo-btn")?.addEventListener("click", () => $("card-photo-input").click());
  $("card-photo-input")?.addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      const b64 = await fileToBase64(file);
      await api("/api/me/photo", {
        method: "POST",
        body: JSON.stringify({ photo_base64: b64 }),
      });
      await loadPortalData();
    } catch (err) {
      alert(err.message);
    }
  });

  $("download-card-btn")?.addEventListener("click", () => {
    const c = state.customer;
    if (!c) return;
    const canvas = document.createElement("canvas");
    canvas.width = 1012;
    canvas.height = 638;
    const ctx = canvas.getContext("2d");
    const grad = ctx.createLinearGradient(0, 0, canvas.width, canvas.height);
    grad.addColorStop(0, "#0c1b33");
    grad.addColorStop(0.5, "#111c3d");
    grad.addColorStop(1, "#091326");
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.strokeStyle = "#38bdf8";
    ctx.lineWidth = 6;
    ctx.strokeRect(18, 18, canvas.width - 36, canvas.height - 36);
    ctx.fillStyle = "#e2e8f0";
    ctx.font = "bold 28px sans-serif";
    ctx.fillText("CUSTOMER DESK PRO", 56, 78);
    ctx.fillStyle = "#fde68a";
    ctx.font = "bold 22px sans-serif";
    ctx.fillText(c.tier || "VERIFIED MEMBER", 720, 78);
    ctx.fillStyle = "#ffffff";
    ctx.font = "bold 46px sans-serif";
    ctx.fillText(c.full_name, 56, 260);
    ctx.fillStyle = "#7dd3fc";
    ctx.font = "bold 32px monospace";
    ctx.fillText(c.user_id, 56, 315);
    ctx.fillStyle = "#cbd5e1";
    ctx.font = "26px sans-serif";
    ctx.fillText(c.phone || "", 56, 370);
    ctx.fillText(c.email || "", 56, 415);
    ctx.fillText(`Blood: ${c.blood_group || "—"}   Since: ${(c.created_at || "2026").slice(0, 4)}`, 56, 560);
    const a = document.createElement("a");
    a.download = `${c.user_id}_ID_Card.png`;
    a.href = canvas.toDataURL("image/png");
    a.click();
  });

  // ── Document Edit & Studio Modal ─────────────────────────────────────────
  $("doc-edit-close")?.addEventListener("click", () => $("doc-edit-modal").classList.add("hidden"));
  $("doc-edit-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const st = $("doc-edit-status");
    st.classList.add("hidden");
    st.classList.remove("err");
    try {
      await api(`/api/documents/${encodeURIComponent($("de-uid").value)}`, {
        method: "PUT",
        body: JSON.stringify({
          title: $("de-title").value.trim(),
          category: $("de-category").value,
          sub_category: $("de-sub").value,
          issue_date: $("de-issue").value,
          expiry_date: $("de-expiry").value,
        }),
      });
      st.textContent = "Document updated!";
      st.classList.remove("hidden");
      await loadPortalData();
    } catch (err) {
      st.textContent = err.message;
      st.classList.add("err");
      st.classList.remove("hidden");
    }
  });

  let studioRotDeg = 0;

  function openStudioModal(d) {
    studioRotDeg = 0;
    $("st-uid").value = d.doc_uid;
    $("studio-title").textContent = `Studio — ${d.title}`;
    $("st-format").value = "jpg";
    $("st-rotate").value = "0";
    if ($("st-rot-slider")) $("st-rot-slider").value = "0";
    if ($("st-rot-val")) $("st-rot-val").textContent = "0";
    $("st-kb").value = "";
    $("st-brightness").value = "100";
    $("st-contrast").value = "100";
    if ($("st-saturation")) $("st-saturation").value = "100";
    if ($("st-sharpness")) $("st-sharpness").value = "100";
    if ($("st-smooth")) $("st-smooth").value = "0";
    $("st-gray").checked = false;
    $("st-cl").value = "0";
    $("st-ct").value = "0";
    $("st-cr").value = "100";
    $("st-cb").value = "100";
    $("studio-status").classList.add("hidden");
    const previewUrl = `/api/documents/${encodeURIComponent(d.doc_uid)}/preview-image`;
    const img = $("studio-preview-img");
    const pdfFrame = $("studio-preview-pdf");
    pdfFrame.classList.add("hidden");
    pdfFrame.src = "";
    img.classList.remove("hidden");
    img.src = previewUrl;
    img.style.filter = "";
    img.style.transform = "";
    img.style.clipPath = "";
    updateStudioLiveFilter();
    $("studio-modal").classList.remove("hidden");
  }

  function updateStudioLiveFilter() {
    const br = Number($("st-brightness").value || 100);
    const ct = Number($("st-contrast").value || 100);
    const sat = Number($("st-saturation")?.value || 100);
    const shp = Number($("st-sharpness")?.value || 100);
    const sm = Number($("st-smooth")?.value || 0);
    const gray = $("st-gray").checked ? 100 : 0;
    $("st-br-val").textContent = String(br);
    $("st-ct-val").textContent = String(ct);
    if ($("st-sat-val")) $("st-sat-val").textContent = String(sat);
    if ($("st-shp-val")) $("st-shp-val").textContent = String(shp);
    if ($("st-sm-val")) $("st-sm-val").textContent = String(sm);
    if ($("st-rot-val")) $("st-rot-val").textContent = String(studioRotDeg);
    const img = $("studio-preview-img");
    img.style.filter = `brightness(${br}%) contrast(${ct}%) saturate(${sat}%) blur(${sm}px) grayscale(${gray}%)`;
    img.style.transform = `rotate(${studioRotDeg}deg)`;
  }

  for (const id of ["st-brightness", "st-contrast", "st-saturation", "st-sharpness", "st-smooth", "st-rotate", "st-rot-slider", "st-gray"]) {
    $(id)?.addEventListener("input", () => {
      if (id === "st-rotate") {
        studioRotDeg = Number($("st-rotate").value || 0);
        if ($("st-rot-slider")) $("st-rot-slider").value = String(studioRotDeg);
      } else if (id === "st-rot-slider") {
        studioRotDeg = Number($("st-rot-slider").value || 0);
      }
      updateStudioLiveFilter();
    });
    $(id)?.addEventListener("change", updateStudioLiveFilter);
  }

  (function initStudioMouseTools() {
    const wrap = $("studio-canvas-wrap");
    const cropBox = $("studio-crop-box");
    if (!wrap || !cropBox) return;
    let mode = null;
    let sx = 0, sy = 0, baseRot = 0;

    wrap.addEventListener("contextmenu", (e) => e.preventDefault());
    wrap.addEventListener("mousedown", (e) => {
      const rect = wrap.getBoundingClientRect();
      sx = e.clientX - rect.left;
      sy = e.clientY - rect.top;
      if (e.button === 2) {
        mode = "rotate";
        baseRot = studioRotDeg;
      } else if (e.button === 0) {
        mode = "crop";
        cropBox.classList.remove("hidden");
        cropBox.style.left = `${sx}px`;
        cropBox.style.top = `${sy}px`;
        cropBox.style.width = "0px";
        cropBox.style.height = "0px";
      }
    });
    window.addEventListener("mousemove", (e) => {
      if (!mode) return;
      const rect = wrap.getBoundingClientRect();
      const cx = Math.max(0, Math.min(rect.width, e.clientX - rect.left));
      const cy = Math.max(0, Math.min(rect.height, e.clientY - rect.top));
      if (mode === "rotate") {
        studioRotDeg = Math.round((baseRot + (cx - sx) * 0.6) % 360);
        if ($("st-rot-slider")) $("st-rot-slider").value = String(Math.max(-180, Math.min(180, studioRotDeg)));
        updateStudioLiveFilter();
      } else if (mode === "crop") {
        const l = Math.min(sx, cx), t = Math.min(sy, cy);
        const w = Math.abs(cx - sx), h = Math.abs(cy - sy);
        cropBox.style.left = `${l}px`;
        cropBox.style.top = `${t}px`;
        cropBox.style.width = `${w}px`;
        cropBox.style.height = `${h}px`;
        if (rect.width > 0 && rect.height > 0 && w > 8 && h > 8) {
          $("st-cl").value = String(Math.round((l / rect.width) * 100));
          $("st-ct").value = String(Math.round((t / rect.height) * 100));
          $("st-cr").value = String(Math.round(((l + w) / rect.width) * 100));
          $("st-cb").value = String(Math.round(((t + h) / rect.height) * 100));
        }
      }
    });
    window.addEventListener("mouseup", () => { mode = null; });
  })();

  $("st-apply-crop")?.addEventListener("click", () => {
    const l = Math.max(0, Math.min(90, Number($("st-cl").value || 0)));
    const t = Math.max(0, Math.min(90, Number($("st-ct").value || 0)));
    const r = Math.max(l + 5, Math.min(100, Number($("st-cr").value || 100)));
    const b = Math.max(t + 5, Math.min(100, Number($("st-cb").value || 100)));
    $("studio-preview-img").style.clipPath = `inset(${t}% ${100 - r}% ${100 - b}% ${l}%)`;
    $("studio-crop-box")?.classList.add("hidden");
  });

  $("st-reset-crop")?.addEventListener("click", () => {
    $("st-cl").value = "0";
    $("st-ct").value = "0";
    $("st-cr").value = "100";
    $("st-cb").value = "100";
    $("studio-preview-img").style.clipPath = "";
    $("studio-crop-box")?.classList.add("hidden");
  });

  $("studio-close")?.addEventListener("click", () => $("studio-modal").classList.add("hidden"));
  $("studio-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const st = $("studio-status");
    st.classList.add("hidden");
    st.classList.remove("err");
    const btn = $("studio-save-btn");
    btn.disabled = true;
    btn.textContent = "Processing...";
    try {
      const kbVal = $("st-kb").value.trim();
      await api(`/api/documents/${encodeURIComponent($("st-uid").value)}/process`, {
        method: "POST",
        body: JSON.stringify({
          format: $("st-format").value,
          rotate_deg: ((studioRotDeg % 360) + 360) % 360,
          target_kb: kbVal ? parseInt(kbVal, 10) : null,
          brightness: Number($("st-brightness").value) / 100,
          contrast: Number($("st-contrast").value) / 100,
          saturation: Number($("st-saturation")?.value || 100) / 100,
          sharpness: Number($("st-sharpness")?.value || 100) / 100,
          smooth: Number($("st-smooth")?.value || 0),
          grayscale: $("st-gray").checked,
          crop_pct: [
            Number($("st-cl").value || 0),
            Number($("st-ct").value || 0),
            Number($("st-cr").value || 100),
            Number($("st-cb").value || 100),
          ],
        }),
      });
      st.textContent = "Saved as new encrypted version!";
      st.classList.remove("hidden");
      await loadPortalData();
    } catch (err) {
      st.textContent = err.message;
      st.classList.add("err");
      st.classList.remove("hidden");
    } finally {
      btn.disabled = false;
      btn.textContent = "Save as New Version (v2+)";
    }
  });

  $("preview-close").addEventListener("click", () => $("preview-modal").classList.add("hidden"));
  $("preview-modal").addEventListener("click", (e) => {
    if (e.target === $("preview-modal")) $("preview-modal").classList.add("hidden");
  });

  $("open-security-btn").addEventListener("click", () => $("security-modal").classList.remove("hidden"));
  $("security-close").addEventListener("click", () => $("security-modal").classList.add("hidden"));
  $("security-modal").addEventListener("click", (e) => {
    if (e.target === $("security-modal")) $("security-modal").classList.add("hidden");
  });

  // Live Password Strength Meter
  $("new-pw")?.addEventListener("input", () => {
    const pw = $("new-pw").value;
    let score = 0;
    if (pw.length >= 8) score++;
    if (pw.length >= 12) score++;
    if (/[a-z]/.test(pw) && /[A-Z]/.test(pw)) score++;
    if (/\d/.test(pw)) score++;
    if (/[^A-Za-z0-9]/.test(pw)) score++;
    const pct = Math.min(100, score * 20);
    const fill = $("pw-meter-fill");
    const lbl = $("pw-meter-lbl");
    if (fill) {
      fill.style.width = `${pct}%`;
      fill.style.background = score <= 2 ? "#fb7185" : score === 3 ? "#fbbf24" : "#34d399";
    }
    if (lbl) {
      const words = ["Very Weak", "Weak", "Fair", "Strong", "Very Strong", "Maximum"];
      lbl.textContent = `Password strength: ${pw ? words[score] : "—"}`;
    }
  });

  $("password-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const st = $("pw-status");
    st.classList.add("hidden");
    st.classList.remove("err");
    try {
      const res = await api("/api/me/password", {
        method: "POST",
        body: JSON.stringify({
          current_password: $("cur-pw").value,
          new_password: $("new-pw").value,
        }),
      });
      $("cur-pw").value = "";
      $("new-pw").value = "";
      st.textContent = res.message || "Password updated successfully.";
      st.classList.remove("hidden");
      await loadPortalData();
    } catch (err) {
      st.textContent = err.message;
      st.classList.add("err");
      st.classList.remove("hidden");
    }
  });

  const themeBtn = $("theme-toggle-btn");
  function applySavedTheme() {
    const saved = localStorage.getItem("cdp_theme") || "dark";
    document.body.classList.toggle("day-mode", saved === "day");
    if (themeBtn) themeBtn.textContent = saved === "day" ? "Dark Mode" : "Day Mode";
  }
  applySavedTheme();
  themeBtn?.addEventListener("click", () => {
    const next = document.body.classList.contains("day-mode") ? "dark" : "day";
    localStorage.setItem("cdp_theme", next);
    applySavedTheme();
  });

  init3DCard();
  api("/api/auth/config")
    .then((cfg) => {
      if (cfg.public_register_enabled) {
        $("open-register-btn")?.classList.remove("hidden");
      }
      if (cfg.encryption?.cipher && $("enc-badge")) {
        $("enc-badge").textContent = `${cfg.encryption.cipher} • ${cfg.encryption.key_bits || 256}-bit`;
      }
    })
    .catch(() => {});
  loadPortalData().catch(() => showLogin());
})();
