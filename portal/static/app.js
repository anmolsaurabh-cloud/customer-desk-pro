(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);

  const state = {
    customer: null,
    docs: [],
    selectedFile: null,
    flipped: false,
    authMode: "customer",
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
    $("admin-view").classList.add("hidden");
  }

  function showPortal() {
    $("login-view").classList.add("hidden");
    $("admin-view").classList.add("hidden");
    $("portal-view").classList.remove("hidden");
  }

  function showAdmin() {
    $("login-view").classList.add("hidden");
    $("portal-view").classList.add("hidden");
    $("admin-view").classList.remove("hidden");
  }

  function syncCategorySelects(cats) {
    const list = cats && cats.length ? cats : ["ID Proof", "Education", "Finance", "General"];
    for (const id of ["doc-category", "adm-up-cat"]) {
      const sel = $(id);
      if (!sel) continue;
      sel.innerHTML = "";
      for (const c of list) {
        const opt = document.createElement("option");
        opt.value = c;
        opt.textContent = c;
        sel.appendChild(opt);
      }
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
    }
    const tagBox = $("admin-cat-tags");
    if (tagBox) {
      tagBox.innerHTML = "";
      for (const c of list) {
        const sp = document.createElement("span");
        sp.className = "cat-tag";
        sp.textContent = c;
        tagBox.appendChild(sp);
      }
    }
  }

  async function loadAdminData(adminInfo) {
    if (adminInfo) {
      $("admin-topbar-user").textContent = `${adminInfo.display_name} (${adminInfo.admin_id})`;
    }
    const data = await api("/api/admin/customers");
    const custs = data.customers || [];
    syncCategorySelects(data.categories || []);
    $("adm-kpi-custs").textContent = String(custs.length);
    const st = data.storage || {};
    const parts = [];
    if (st.offline_backup) parts.push("Offline");
    if (st.cloud_primary_configured) parts.push("TG-1");
    if (st.cloud_backup_configured) parts.push("TG-2");
    $("adm-kpi-storage").textContent = parts.length ? parts.join(" + ") : "Local";

    const list = $("admin-customer-list");
    list.innerHTML = "";
    if (!custs.length) {
      list.innerHTML = `<div class="empty-state">No customers yet.</div>`;
    } else {
      for (const c of custs) {
        const row = document.createElement("div");
        row.className = "doc-item";

        const info = document.createElement("div");
        info.className = "doc-info";
        info.innerHTML = `
          <div class="doc-title"></div>
          <div class="doc-meta">
            <span class="cat-tag"></span>
            <span>${c.phone || "No phone"}</span>
            <span>${c.doc_count || 0} docs</span>
          </div>
        `;
        info.querySelector(".doc-title").textContent = c.full_name;
        info.querySelector(".cat-tag").textContent = c.user_id;

        const actions = document.createElement("div");
        actions.className = "doc-actions";

        const editBtn = document.createElement("button");
        editBtn.className = "btn btn-ghost sm";
        editBtn.textContent = "Edit / Reset PW";
        editBtn.onclick = () => {
          $("edit-cid").value = c.id;
          $("edit-uid").value = c.user_id;
          $("edit-name").value = c.full_name;
          $("edit-phone").value = c.phone || "";
          $("edit-email").value = c.email || "";
          $("edit-address").value = c.address || "";
          $("edit-new-pw").value = "";
          $("admin-edit-status").classList.add("hidden");
          $("admin-edit-modal").classList.remove("hidden");
        };

        const upBtn = document.createElement("button");
        upBtn.className = "btn btn-primary sm";
        upBtn.textContent = "+ Add Doc";
        upBtn.onclick = () => {
          $("adm-up-cid").value = c.id;
          $("admin-upload-title").textContent = `Upload Doc for ${c.full_name} (${c.user_id})`;
          $("adm-up-file").value = "";
          $("adm-up-title").value = "";
          $("admin-upload-status").classList.add("hidden");
          $("admin-upload-modal").classList.remove("hidden");
        };

        actions.append(editBtn, upBtn);
        row.append(info, actions);
        list.appendChild(row);
      }
    }
    showAdmin();
  }

  function renderProfile(cust, docCount, totalBytes) {
    $("topbar-user").textContent = `${cust.full_name} • ${cust.user_id}`;
    $("card-name").textContent = cust.full_name;
    $("card-uid").textContent = cust.user_id;
    $("card-uid-back").textContent = cust.user_id;
    $("card-phone").textContent = cust.phone || "No phone added";
    $("card-email").textContent = cust.email || "—";
    $("card-dob").textContent = cust.dob || "—";
    $("card-address").textContent = cust.address || "—";
    $("card-blood").textContent = cust.blood_group || "—";
    $("card-tier").textContent = cust.tier || "VERIFIED MEMBER";
    $("card-since").textContent = (cust.created_at || "2026").slice(0, 4);
    $("card-initials").textContent = initials(cust.full_name);
    const avatarBox = $("card-initials");
    if (cust.photo_base64) {
      avatarBox.innerHTML = `<img src="${cust.photo_base64}" alt="Photo" style="width:100%;height:100%;object-fit:cover;border-radius:14px" />`;
    } else {
      avatarBox.textContent = initials(cust.full_name);
    }
    $("kpi-docs").textContent = String(docCount);
    $("kpi-size").textContent = formatBytes(totalBytes);
    renderQrPattern(`${cust.user_id}|${cust.full_name}`);
  }

  function renderDocuments() {
    const q = $("doc-search").value.trim().toLowerCase();
    const cat = $("cat-filter").value;
    const sortBy = $("doc-sort")?.value || "newest";
    const filtered = state.docs.filter((d) => {
      const catOk = cat === "ALL" || d.category === cat;
      const qOk = !q || d.title.toLowerCase().includes(q) || d.original_name.toLowerCase().includes(q) || (d.sub_category || "").toLowerCase().includes(q);
      return catOk && qOk;
    });
    if (sortBy === "name") filtered.sort((a, b) => a.title.localeCompare(b.title));
    else if (sortBy === "category") filtered.sort((a, b) => a.category.localeCompare(b.category));
    else if (sortBy === "size") filtered.sort((a, b) => b.size_bytes - a.size_bytes);

    const list = $("doc-list");
    list.innerHTML = "";
    if (!filtered.length) {
      list.innerHTML = `<div class="empty-state">No documents yet. Upload your first PDF or image above.</div>`;
      return;
    }

    for (const d of filtered) {
      const row = document.createElement("div");
      row.className = "doc-item";

      const info = document.createElement("div");
      info.className = "doc-info";
      info.innerHTML = `
        <div class="doc-title"></div>
        <div class="doc-meta">
          <span class="cat-tag"></span>
          <span>${formatBytes(d.size_bytes)}</span>
          <span>${d.created_at.slice(0, 10)}</span>
        </div>
      `;
      info.querySelector(".doc-title").textContent = d.title;
      info.querySelector(".cat-tag").textContent = d.category;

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
        $("de-sub").value = d.sub_category || "";
        $("de-issue").value = d.issue_date || "";
        $("de-expiry").value = d.expiry_date || "";
        const catSel = $("de-category");
        catSel.innerHTML = $("doc-category").innerHTML;
        catSel.value = d.category || "General";
        $("doc-edit-status").classList.add("hidden");
        $("doc-edit-modal").classList.remove("hidden");
      };

      const studioBtn = document.createElement("button");
      studioBtn.className = "btn btn-primary sm";
      studioBtn.textContent = "Studio";
      studioBtn.onclick = () => {
        $("st-uid").value = d.doc_uid;
        $("studio-title").textContent = `Studio — ${d.title}`;
        $("st-format").value = "jpg";
        $("st-rotate").value = "0";
        $("st-kb").value = "";
        $("st-brightness").value = "100";
        $("st-contrast").value = "100";
        $("st-br-val").textContent = "100";
        $("st-ct-val").textContent = "100";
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
        $("studio-modal").classList.remove("hidden");
      };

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
      body.innerHTML = `<div class="empty-state">Preview not available for this file type. Click <strong>Download</strong>.</div>`;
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
    renderProfile(boot.customer, boot.doc_count ?? state.docs.length, boot.total_bytes ?? 0);
    renderDocuments();

    const audit = $("audit-list");
    audit.innerHTML = "";
    for (const item of boot.recent_activity || []) {
      const li = document.createElement("li");
      li.innerHTML = `<span><strong>${item.action}</strong> &middot; ${item.detail}</span><span class="muted">${item.created_at.slice(5, 16)}</span>`;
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
    const uidHint = (state.customer?.user_id || $("login-uid")?.value || "").trim().toUpperCase();
    if (uidHint) {
      try {
        const cached = localStorage.getItem(`cdp_cust_boot_${uidHint}`);
        if (cached) applyCustomerBootstrap(JSON.parse(cached), false);
      } catch (_) {}
    }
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

  // ── Events ───────────────────────────────────────────────────────────────
  $("toggle-pw").addEventListener("click", () => {
    const inp = $("login-pw");
    const isPw = inp.type === "password";
    inp.type = isPw ? "text" : "password";
    $("toggle-pw").textContent = isPw ? "Hide" : "Show";
  });

  function setAuthMode(mode) {
    state.authMode = mode;
    const isAdmin = mode === "admin";
    $("tab-customer").classList.toggle("active", !isAdmin);
    $("tab-admin").classList.toggle("active", isAdmin);
    $("login-uid-label").textContent = isAdmin ? "Admin User ID" : "Customer User ID";
    $("login-uid").placeholder = isAdmin ? "ADMIN-1 or ADMIN-2" : "e.g. CUST-1001";
    $("login-btn").textContent = isAdmin ? "Sign In as Admin" : "Sign In Securely";
    $("open-recover-btn").classList.toggle("hidden", !isAdmin);
    $("demo-hint").innerHTML = isAdmin
      ? "Admins: <code>ADMIN-1</code> / <code>admin1234</code> &bull; <code>ADMIN-2</code> / <code>admin2345</code>"
      : "Demo: <code>CUST-1001</code> / <code>demo1234</code>";
    $("login-error").classList.add("hidden");
  }

  $("tab-customer")?.addEventListener("click", () => setAuthMode("customer"));
  $("tab-admin")?.addEventListener("click", () => setAuthMode("admin"));

  $("open-recover-btn").addEventListener("click", async () => {
    const adminId = prompt("Enter Admin ID (ADMIN-1 or ADMIN-2):", "ADMIN-1");
    if (!adminId) return;
    const code = prompt("Enter Recovery Code:", "");
    if (!code) return;
    const newPw = prompt("Enter New Password (min 6 chars):", "");
    if (!newPw) return;
    try {
      await api("/api/admin/recover", {
        method: "POST",
        body: JSON.stringify({ admin_id: adminId.trim(), recovery_code: code.trim(), new_password: newPw }),
      });
      alert("Admin password reset successfully! You can sign in now.");
    } catch (err) {
      alert(err.message);
    }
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
      if (state.authMode === "admin") {
        const res = await api("/api/admin/login", {
          method: "POST",
          body: JSON.stringify({
            admin_id: $("login-uid").value.trim(),
            password: $("login-pw").value,
          }),
        });
        await loadAdminData(res.admin);
      } else {
        await api("/api/auth/login", {
          method: "POST",
          body: JSON.stringify({
            user_id: $("login-uid").value.trim(),
            password: $("login-pw").value,
          }),
        });
        await loadPortalData();
      }
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove("hidden");
    } finally {
      btn.disabled = false;
      btn.textContent = state.authMode === "admin" ? "Sign In as Admin" : "Sign In Securely";
    }
  });

  $("logout-btn").addEventListener("click", async () => {
    await api("/api/auth/logout", { method: "POST" }).catch(() => {});
    state.customer = null;
    state.docs = [];
    showLogin();
  });

  $("admin-logout-btn").addEventListener("click", async () => {
    await api("/api/auth/logout", { method: "POST" }).catch(() => {});
    setAuthMode("customer");
    $("login-uid").value = "";
    $("login-pw").value = "";
    showLogin();
  });

  $("admin-refresh-btn").addEventListener("click", () => loadAdminData());

  $("admin-cat-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const name = $("adm-new-cat").value.trim();
    if (!name) return;
    try {
      const res = await api("/api/admin/categories", {
        method: "POST",
        body: JSON.stringify({ name }),
      });
      $("adm-new-cat").value = "";
      syncCategorySelects(res.categories || []);
    } catch (err) {
      alert(err.message);
    }
  });

  $("admin-edit-close").addEventListener("click", () => $("admin-edit-modal").classList.add("hidden"));
  $("admin-edit-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const st = $("admin-edit-status");
    st.classList.add("hidden");
    st.classList.remove("err");
    try {
      await api(`/api/admin/customers/${encodeURIComponent($("edit-cid").value)}`, {
        method: "PUT",
        body: JSON.stringify({
          user_id: $("edit-uid").value.trim(),
          full_name: $("edit-name").value.trim(),
          phone: $("edit-phone").value.trim(),
          email: $("edit-email").value.trim(),
          address: $("edit-address").value.trim(),
          new_password: $("edit-new-pw").value,
        }),
      });
      st.textContent = "Customer updated successfully!";
      st.classList.remove("hidden");
      await loadAdminData();
    } catch (err) {
      st.textContent = err.message;
      st.classList.add("err");
      st.classList.remove("hidden");
    }
  });

  $("admin-upload-close").addEventListener("click", () => $("admin-upload-modal").classList.add("hidden"));
  $("admin-upload-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const st = $("admin-upload-status");
    st.classList.add("hidden");
    st.classList.remove("err");
    const file = $("adm-up-file").files?.[0];
    if (!file) return;
    try {
      const b64 = await fileToBase64(file);
      await api(`/api/admin/customers/${encodeURIComponent($("adm-up-cid").value)}/upload`, {
        method: "POST",
        body: JSON.stringify({
          filename: file.name,
          title: $("adm-up-title").value.trim() || file.name,
          category: $("adm-up-cat").value || "General",
          content_base64: b64,
        }),
      });
      st.textContent = "Document uploaded to customer vault!";
      st.classList.remove("hidden");
      $("adm-up-file").value = "";
      $("adm-up-title").value = "";
      await loadAdminData();
    } catch (err) {
      st.textContent = err.message;
      st.classList.add("err");
      st.classList.remove("hidden");
    }
  });

  $("admin-create-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const st = $("admin-create-status");
    st.classList.add("hidden");
    st.classList.remove("err");
    try {
      await api("/api/admin/customers", {
        method: "POST",
        body: JSON.stringify({
          user_id: $("adm-new-uid").value.trim(),
          full_name: $("adm-new-name").value.trim(),
          phone: $("adm-new-phone").value.trim(),
          password: $("adm-new-pw").value,
        }),
      });
      $("adm-new-uid").value = "";
      $("adm-new-name").value = "";
      $("adm-new-phone").value = "";
      $("adm-new-pw").value = "";
      st.textContent = "Customer account created!";
      st.classList.remove("hidden");
      await loadAdminData();
    } catch (err) {
      st.textContent = err.message;
      st.classList.add("err");
      st.classList.remove("hidden");
    }
  });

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
    btn.textContent = "Uploading...";
    try {
      const b64 = await fileToBase64(state.selectedFile);
      await api("/api/documents/upload", {
        method: "POST",
        body: JSON.stringify({
          filename: state.selectedFile.name,
          title: $("doc-title").value.trim() || state.selectedFile.name,
          category: $("doc-category").value,
          content_base64: b64,
        }),
      });
      setSelectedFile(null);
      $("file-input").value = "";
      $("doc-title").value = "";
      status.textContent = "Uploaded securely to your private vault.";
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
  $("cat-filter").addEventListener("change", renderDocuments);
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

  // ── Document Edit & Studio Modal Handlers ────────────────────────────────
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
          sub_category: $("de-sub").value.trim(),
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

  function updateStudioLiveFilter() {
    const br = Number($("st-brightness").value || 100);
    const ct = Number($("st-contrast").value || 100);
    const sat = Number($("st-saturation")?.value || 100);
    const shp = Number($("st-sharpness")?.value || 100);
    const sm = Number($("st-smooth")?.value || 0);
    const rot = Number($("st-rotate").value || studioRotDeg || 0);
    const gray = $("st-gray").checked ? 100 : 0;
    $("st-br-val").textContent = String(br);
    $("st-ct-val").textContent = String(ct);
    if ($("st-sat-val")) $("st-sat-val").textContent = String(sat);
    if ($("st-shp-val")) $("st-shp-val").textContent = String(shp);
    if ($("st-sm-val")) $("st-sm-val").textContent = String(sm);
    const img = $("studio-preview-img");
    img.style.filter = `brightness(${br}%) contrast(${ct}%) saturate(${sat}%) blur(${sm}px) grayscale(${gray}%)`;
    img.style.transform = `rotate(${rot}deg)`;
  }
  for (const id of ["st-brightness", "st-contrast", "st-saturation", "st-sharpness", "st-smooth", "st-rotate", "st-rot-slider", "st-gray"]) {
    $(id)?.addEventListener("input", () => {
      if (id === "st-rotate") {
        studioRotDeg = Number($("st-rotate").value || 0);
        if ($("st-rot-slider")) $("st-rot-slider").value = String(studioRotDeg);
      } else if (id === "st-rot-slider") {
        studioRotDeg = Number($("st-rot-slider").value || 0);
      }
      if ($("st-rot-val")) $("st-rot-val").textContent = String(studioRotDeg);
      updateStudioLiveFilter();
      $("studio-preview-img").style.transform = `rotate(${studioRotDeg}deg)`;
    });
    $(id)?.addEventListener("change", updateStudioLiveFilter);
  }

  // Left-drag: Custom Crop Box | Right-drag: Custom Rotate on preview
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
        const img = $("studio-preview-img");
        const br = Number($("st-brightness").value || 100);
        const ct = Number($("st-contrast").value || 100);
        const sat = Number($("st-saturation")?.value || 100);
        const sm = Number($("st-smooth")?.value || 0);
        const gray = $("st-gray").checked ? 100 : 0;
        img.style.filter = `brightness(${br}%) contrast(${ct}%) saturate(${sat}%) blur(${sm}px) grayscale(${gray}%)`;
        img.style.transform = `rotate(${studioRotDeg}deg)`;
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
    const img = $("studio-preview-img");
    img.style.clipPath = `inset(${t}% ${100 - r}% ${100 - b}% ${l}%)`;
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
          rotate_deg: parseInt($("st-rotate").value, 10) || 0,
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
      st.textContent = "Saved as new version!";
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

  $("password-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const st = $("pw-status");
    st.classList.add("hidden");
    st.classList.remove("err");
    try {
      await api("/api/me/password", {
        method: "POST",
        body: JSON.stringify({
          current_password: $("cur-pw").value,
          new_password: $("new-pw").value,
        }),
      });
      $("cur-pw").value = "";
      $("new-pw").value = "";
      st.textContent = "Password updated successfully.";
      st.classList.remove("hidden");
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
  loadPortalData().catch(() => showLogin());
})();
