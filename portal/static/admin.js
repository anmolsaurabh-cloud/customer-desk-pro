(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const admState = {
    admin: null,
    isOwner: false,
    customers: [],
    categories: [],
    subCategories: {},
    tasks: [],
  };

  async function api(url, opts = {}) {
    const res = await fetch(url, {
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
      ...opts,
    });
    const data = await res.json().catch(() => ({ ok: false, error: "Unexpected response" }));
    if (!res.ok || data.ok === false) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }

  function showAdmErr(msg) {
    const el = $("adm-action-err");
    if (!msg) { el.classList.add("hidden"); return; }
    el.textContent = msg;
    el.classList.remove("hidden");
  }

  function renderSecurityWarnings(warnings) {
    const box = $("adm-sec-warnings");
    if (!box) return;
    if (!warnings || !warnings.length) {
      box.classList.add("hidden");
      box.innerHTML = "";
      return;
    }
    box.classList.remove("hidden");
    box.innerHTML = "";
    const title = document.createElement("strong");
    title.textContent = "Security Action Recommended: ";
    box.appendChild(title);
    box.appendChild(document.createTextNode(warnings.join(" • ")));
  }

  function syncCustomerDropdowns() {
    const custOpts = admState.customers.map((c) => {
      const opt = document.createElement("option");
      opt.value = String(c.id);
      opt.textContent = `${c.full_name} [${c.user_id}]`;
      return opt;
    });
    const atC = $("at-cust");
    atC.innerHTML = `<option value="">— Optional Customer —</option>`;
    const apC = $("ap-cust");
    apC.innerHTML = `<option value="">— Select Customer —</option>`;
    custOpts.forEach((o) => { atC.appendChild(o.cloneNode(true)); apC.appendChild(o); });
    syncPaymentTasks();
  }

  function syncPaymentTasks() {
    const cid = Number($("ap-cust").value || 0);
    const apT = $("ap-task");
    apT.innerHTML = `<option value="">General / Account Payment</option>`;
    for (const t of admState.tasks) {
      if (!cid || Number(t.customer_id || 0) === cid) {
        const opt = document.createElement("option");
        opt.value = t.title;
        opt.textContent = `${t.title} (₹${t.total_payable || t.amount || 0} • ${t.status || "pending"})`;
        apT.appendChild(opt);
      }
    }
  }

  function renderCustomers() {
    const q = ($("adm-cust-search").value || "").trim().toLowerCase();
    const box = $("adm-list");
    box.innerHTML = "";
    const items = admState.customers.filter((c) =>
      !q ||
      (c.full_name || "").toLowerCase().includes(q) ||
      (c.user_id || "").toLowerCase().includes(q) ||
      (c.phone || "").toLowerCase().includes(q)
    );
    if (!items.length) {
      const empty = document.createElement("div");
      empty.className = "empty-state";
      empty.textContent = "No customers match filter.";
      box.appendChild(empty);
      return;
    }
    for (const c of items) {
      const row = document.createElement("div");
      row.className = "doc-item";

      const info = document.createElement("div");
      info.className = "doc-info";
      const titleEl = document.createElement("div");
      titleEl.className = "doc-title";
      titleEl.textContent = c.full_name;
      const metaEl = document.createElement("div");
      metaEl.className = "doc-meta";
      const tag = document.createElement("span");
      tag.className = "cat-tag";
      tag.textContent = c.user_id;
      const phSpan = document.createElement("span");
      phSpan.textContent = c.phone || "No phone";
      const docSpan = document.createElement("span");
      docSpan.textContent = `${c.doc_count || 0} docs`;
      metaEl.append(tag, phSpan, docSpan);
      info.append(titleEl, metaEl);

      const actions = document.createElement("div");
      actions.className = "doc-actions";

      if (admState.isOwner) {
        const editBtn = document.createElement("button");
        editBtn.className = "btn btn-ghost sm";
        editBtn.textContent = "Edit / Assign ID & PW";
        editBtn.onclick = () => {
          $("ae-cid").value = c.id;
          $("ae-uid").value = c.user_id;
          $("ae-name").value = c.full_name;
          $("ae-phone").value = c.phone || "";
          $("ae-dob").value = c.dob || "";
          $("ae-email").value = c.email || "";
          $("ae-addr").value = c.address || "";
          $("ae-blood").value = c.blood_group || "";
          $("ae-pw").value = "";
          $("ae-err").classList.add("hidden");
          $("adm-edit-modal").classList.remove("hidden");
        };

        const openBtn = document.createElement("button");
        openBtn.className = "btn btn-primary sm";
        openBtn.textContent = "Open Vault";
        openBtn.onclick = async () => {
          showAdmErr("");
          try {
            await api("/api/admin/impersonate", { method: "POST", body: JSON.stringify({ customer_id: c.id }) });
            $("cust-docs-title").textContent = `${c.full_name} (${c.user_id}) — Full Customer Panel`;
            $("cust-panel-frame").src = "/";
            $("cust-docs-modal").classList.remove("hidden");
          } catch (err) { showAdmErr(err.message); }
        };

        const delBtn = document.createElement("button");
        delBtn.className = "btn btn-danger-soft sm";
        delBtn.textContent = "Trash";
        delBtn.onclick = async () => {
          showAdmErr("");
          try {
            await api(`/api/admin/customers/${c.id}/delete`, { method: "POST", body: JSON.stringify({}) });
            await refreshAdminDashboard();
          } catch (err) { showAdmErr(err.message); }
        };
        actions.append(editBtn, openBtn, delBtn);
      } else {
        const unlockBtn = document.createElement("button");
        unlockBtn.className = "btn btn-primary sm";
        unlockBtn.textContent = "Unlock";
        unlockBtn.onclick = () => {
          $("unlock-uid").value = c.user_id;
          $("unlock-title").textContent = `Unlock ${c.full_name} (${c.user_id})`;
          $("unlock-pw").value = "";
          $("unlock-err").classList.add("hidden");
          $("unlock-modal").classList.remove("hidden");
        };
        const delBtn = document.createElement("button");
        delBtn.className = "btn btn-danger-soft sm";
        delBtn.textContent = "Trash";
        delBtn.onclick = async () => {
          showAdmErr("");
          try {
            await api(`/api/admin/customers/${c.id}/delete`, { method: "POST", body: JSON.stringify({}) });
            await refreshAdminDashboard();
          } catch (err) { showAdmErr(err.message); }
        };
        actions.append(unlockBtn, delBtn);
      }
      row.append(info, actions);
      box.appendChild(row);
    }
  }

  function renderCategoriesAndSubCategories() {
    const cats = admState.categories || [];
    const catBox = $("adm-cat-list");
    if (catBox) {
      catBox.innerHTML = "";
      for (const cat of cats) {
        const pill = document.createElement("span");
        pill.className = "cat-pill";
        pill.style.padding = "4px 10px";
        pill.style.fontSize = "0.78rem";
        pill.appendChild(document.createTextNode(cat));
        if (cat.toLowerCase() !== "general") {
          const del = document.createElement("button");
          del.type = "button";
          del.className = "del-x";
          del.textContent = "×";
          del.onclick = async () => {
            try {
              const r = await api("/api/admin/categories/delete", { method: "POST", body: JSON.stringify({ name: cat }) });
              admState.categories = r.categories || cats;
              admState.subCategories = r.sub_categories || admState.subCategories;
              renderCategoriesAndSubCategories();
            } catch (err) { showAdmErr(err.message); }
          };
          pill.appendChild(del);
        }
        catBox.appendChild(pill);
      }
    }

    const parentSel = $("adm-subcat-parent");
    if (parentSel) {
      const prev = parentSel.value;
      parentSel.innerHTML = "";
      for (const cat of cats) {
        const opt = document.createElement("option");
        opt.value = cat;
        opt.textContent = cat;
        parentSel.appendChild(opt);
      }
      if (prev && cats.includes(prev)) parentSel.value = prev;
      renderSubCategoryList();
    }
  }

  function renderSubCategoryList() {
    const parentCat = $("adm-subcat-parent")?.value || "";
    const box = $("adm-subcat-list");
    if (!box) return;
    box.innerHTML = "";
    const map = admState.subCategories || {};
    const matchKey = Object.keys(map).find((k) => k.toLowerCase() === parentCat.toLowerCase());
    const subs = matchKey ? map[matchKey] : [];
    if (!subs.length) {
      const msg = document.createElement("span");
      msg.className = "muted";
      msg.style.fontSize = "0.78rem";
      msg.textContent = parentCat ? `No sub-categories in "${parentCat}" yet. Add as many as you want above.` : "";
      box.appendChild(msg);
      return;
    }
    for (const s of subs) {
      const pill = document.createElement("span");
      pill.className = "cat-pill";
      pill.style.padding = "4px 10px";
      pill.style.fontSize = "0.78rem";
      pill.appendChild(document.createTextNode(`${parentCat} › ${s}`));
      const del = document.createElement("button");
      del.type = "button";
      del.className = "del-x";
      del.textContent = "×";
      del.onclick = async () => {
        try {
          const r = await api("/api/admin/subcategories/delete", {
            method: "POST",
            body: JSON.stringify({ category: parentCat, name: s }),
          });
          admState.subCategories = r.sub_categories || {};
          renderSubCategoryList();
        } catch (err) { showAdmErr(err.message); }
      };
      pill.appendChild(del);
      box.appendChild(pill);
    }
  }

  function renderTasksAndPaymentsData(tasksList, paymentsList, totalAmount) {
    admState.tasks = tasksList || [];
    const tl = $("adm-task-list");
    tl.innerHTML = "";
    for (const t of admState.tasks) {
      const d = document.createElement("div");
      d.className = "doc-item";
      d.style.padding = "8px 12px";
      const left = document.createElement("div");
      const strong = document.createElement("strong");
      strong.textContent = t.title || "";
      left.appendChild(strong);
      if (t.customer_user_id) left.appendChild(document.createTextNode(` [${t.customer_user_id}]`));
      const meta = document.createElement("div");
      meta.className = "muted";
      const done = t.status === "completed";
      meta.textContent = `${t.due_date || "No date"} • ₹${t.total_payable || t.amount || 0} • ${done ? "COMPLETED" : "PENDING"}`;
      left.appendChild(meta);
      d.appendChild(left);
      if (!done) {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "btn btn-ghost sm";
        b.textContent = "Complete";
        b.onclick = async () => {
          await api(`/api/admin/tasks/${t.id}/complete`, { method: "POST", body: JSON.stringify({}) });
          await refreshAdminDashboard();
        };
        d.appendChild(b);
      }
      tl.appendChild(d);
    }

    const pl = $("adm-pay-list");
    pl.innerHTML = "";
    $("adm-total-money").textContent = `₹${Number(totalAmount || 0).toFixed(2)}`;
    for (const p of paymentsList || []) {
      const d = document.createElement("div");
      d.className = "doc-item";
      d.style.padding = "8px 12px";
      const left = document.createElement("span");
      const amtEl = document.createElement("strong");
      amtEl.textContent = `₹${p.amount}`;
      const custLabel = p.customer_user_id ? ` [${p.customer_user_id}]` : "";
      left.append(amtEl, document.createTextNode(`${custLabel} · ${p.note || "Payment"}`));
      const right = document.createElement("span");
      right.className = "muted";
      right.textContent = p.paid_date || "";
      d.append(left, right);
      pl.appendChild(d);
    }
    syncPaymentTasks();
  }

  function applyAdminBootstrap(data) {
    admState.customers = data.customers || [];
    admState.categories = data.categories || [];
    admState.subCategories = data.sub_categories || {};
    renderSecurityWarnings(data.security_warnings || []);
    renderCategoriesAndSubCategories();
    renderCustomers();
    renderTasksAndPaymentsData(data.tasks || [], data.payments || [], data.total_amount || 0);
    syncCustomerDropdowns();
  }

  async function refreshAdminDashboard() {
    const boot = await api("/api/admin/bootstrap");
    applyAdminBootstrap(boot);
  }

  function enterAdminSession(admin) {
    admState.admin = admin;
    admState.isOwner = Boolean(admin.is_owner || admin.role === "backup_admin" || admin.admin_id === "ADMIN-2");
    $("adm-role-label").textContent = `${admin.display_name} (${admin.admin_id} • ${admState.isOwner ? "Owner" : "Support"})`;
    $("adm-new-cust-btn").classList.remove("hidden");
    $("adm-manage-btn").classList.toggle("hidden", !admState.isOwner);
    $("adm-owner-bar").classList.toggle("hidden", !admState.isOwner);
    $("adm-scope-note").textContent = admState.isOwner
      ? "Full Owner Access (ADMIN-2): assign usernames, edit/reset passwords, add unlimited sub-categories, manage admins & open any vault."
      : "Support Mode (ADMIN-1): create customers, manage tasks/payments, or unlock vaults using customer password.";
    $("admin-login-view").classList.add("hidden");
    $("admin-app-view").classList.remove("hidden");
  }

  $("adm-cust-search").addEventListener("input", renderCustomers);
  $("ap-cust").addEventListener("change", syncPaymentTasks);
  $("adm-subcat-parent")?.addEventListener("change", renderSubCategoryList);

  $("adm-open-recover-btn")?.addEventListener("click", () => {
    $("ar-status").classList.add("hidden");
    $("adm-recover-modal").classList.remove("hidden");
  });
  $("adm-rec-close")?.addEventListener("click", () => $("adm-recover-modal").classList.add("hidden"));
  $("adm-rec-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const st = $("ar-status");
    st.classList.add("hidden");
    st.classList.remove("err");
    try {
      const r = await api("/api/admin/recover", {
        method: "POST",
        body: JSON.stringify({
          admin_id: $("ar-uid").value.trim(),
          recovery_code: $("ar-code").value.trim(),
          new_password: $("ar-pw").value,
        }),
      });
      st.textContent = r.message || "Admin password reset successfully.";
      st.classList.remove("hidden");
    } catch (err) {
      st.textContent = err.message;
      st.classList.add("err");
      st.classList.remove("hidden");
    }
  });

  $("adm-login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    $("adm-err").classList.add("hidden");
    try {
      const res = await api("/api/admin/login", {
        method: "POST",
        body: JSON.stringify({ admin_id: $("adm-uid").value.trim(), password: $("adm-pw").value }),
      });
      let admin = res.admin;
      if (res.requires_password2) {
        admin = await new Promise((resolve, reject) => {
          $("adm-p2-input").value = "";
          $("adm-p2-err").classList.add("hidden");
          $("adm-p2-modal").classList.remove("hidden");
          $("adm-p2-close").onclick = () => {
            $("adm-p2-modal").classList.add("hidden");
            reject(new Error("2nd Master Password verification cancelled."));
          };
          $("adm-p2-form").onsubmit = async (ev) => {
            ev.preventDefault();
            $("adm-p2-err").classList.add("hidden");
            try {
              const vres = await api("/api/admin/verify-p2", {
                method: "POST",
                body: JSON.stringify({ preauth_token: res.preauth_token, password2: $("adm-p2-input").value }),
              });
              $("adm-p2-modal").classList.add("hidden");
              resolve(vres.admin);
            } catch (verr) {
              $("adm-p2-err").textContent = verr.message;
              $("adm-p2-err").classList.remove("hidden");
            }
          };
        });
      }
      enterAdminSession(admin);
      await refreshAdminDashboard();
    } catch (err) {
      $("adm-err").textContent = err.message;
      $("adm-err").classList.remove("hidden");
    }
  });

  $("cust-docs-close").addEventListener("click", () => {
    $("cust-panel-frame").src = "";
    $("cust-docs-modal").classList.add("hidden");
  });
  $("unlock-close").addEventListener("click", () => $("unlock-modal").classList.add("hidden"));
  $("unlock-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    $("unlock-err").classList.add("hidden");
    try {
      const res = await api("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ user_id: $("unlock-uid").value, password: $("unlock-pw").value }),
      });
      $("unlock-modal").classList.add("hidden");
      $("cust-docs-title").textContent = `${res.customer.full_name} (${res.customer.user_id}) — Full Customer Panel`;
      $("cust-panel-frame").src = "/";
      $("cust-docs-modal").classList.remove("hidden");
    } catch (err) {
      $("unlock-err").textContent = err.message;
      $("unlock-err").classList.remove("hidden");
    }
  });

  $("adm-create-close").addEventListener("click", () => $("adm-create-modal").classList.add("hidden"));
  $("adm-edit-close").addEventListener("click", () => $("adm-edit-modal").classList.add("hidden"));
  $("adm-new-cust-btn").addEventListener("click", () => {
    $("ac-uid").value = "";
    $("ac-name").value = "";
    $("ac-phone").value = "";
    $("ac-pw").value = "";
    $("ac-err").classList.add("hidden");
    $("adm-create-modal").classList.remove("hidden");
  });
  $("adm-create-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    $("ac-err").classList.add("hidden");
    try {
      await api("/api/admin/customers", {
        method: "POST",
        body: JSON.stringify({
          user_id: $("ac-uid").value.trim(),
          full_name: $("ac-name").value.trim(),
          phone: $("ac-phone").value.trim(),
          password: $("ac-pw").value,
        }),
      });
      $("adm-create-modal").classList.add("hidden");
      await refreshAdminDashboard();
    } catch (err) {
      $("ac-err").textContent = err.message;
      $("ac-err").classList.remove("hidden");
    }
  });

  $("adm-edit-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    $("ae-err").classList.add("hidden");
    try {
      await api(`/api/admin/customers/${$("ae-cid").value}`, {
        method: "PUT",
        body: JSON.stringify({
          user_id: $("ae-uid").value.trim(),
          full_name: $("ae-name").value.trim(),
          phone: $("ae-phone").value.trim(),
          dob: $("ae-dob").value.trim(),
          email: $("ae-email").value.trim(),
          address: $("ae-addr").value.trim(),
          blood_group: $("ae-blood").value.trim(),
          new_password: $("ae-pw").value,
        }),
      });
      $("adm-edit-modal").classList.add("hidden");
      await refreshAdminDashboard();
    } catch (err) {
      $("ae-err").textContent = err.message;
      $("ae-err").classList.remove("hidden");
    }
  });

  $("adm-cat-add-btn").addEventListener("click", async () => {
    const name = $("adm-cat-input").value.trim();
    if (!name) return;
    showAdmErr("");
    try {
      const r = await api("/api/admin/categories", { method: "POST", body: JSON.stringify({ name }) });
      $("adm-cat-input").value = "";
      admState.categories = r.categories || admState.categories;
      admState.subCategories = r.sub_categories || admState.subCategories;
      renderCategoriesAndSubCategories();
    } catch (err) { showAdmErr(err.message); }
  });

  $("adm-subcat-add-btn")?.addEventListener("click", async () => {
    const cat = $("adm-subcat-parent")?.value || "";
    const raw = $("adm-subcat-input")?.value || "";
    const names = raw.split(",").map((s) => s.trim()).filter(Boolean);
    if (!cat || !names.length) return;
    showAdmErr("");
    try {
      const r = await api("/api/admin/subcategories", {
        method: "POST",
        body: JSON.stringify({ category: cat, names }),
      });
      $("adm-subcat-input").value = "";
      admState.categories = r.categories || admState.categories;
      admState.subCategories = r.sub_categories || {};
      renderCategoriesAndSubCategories();
    } catch (err) { showAdmErr(err.message); }
  });

  async function loadTasksAndPayments() {
    const [tr, pr] = await Promise.all([api("/api/admin/tasks"), api("/api/admin/payments")]);
    renderTasksAndPaymentsData(tr.tasks || [], pr.payments || [], pr.total_amount || 0);
  }
  $("adm-task-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    await api("/api/admin/tasks", {
      method: "POST",
      body: JSON.stringify({
        customer_id: $("at-cust").value || null,
        title: $("at-title").value.trim(),
        due_date: $("at-date").value,
        amount: Number($("at-amt").value || 0),
        discount: Number($("at-disc").value || 0),
        gst_pct: Number($("at-gst").value || 0),
      }),
    });
    $("at-title").value = ""; $("at-amt").value = ""; $("at-disc").value = ""; $("at-gst").value = "";
    await loadTasksAndPayments();
  });
  $("adm-pay-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const tNote = $("ap-task").value ? `[${$("ap-task").value}] ` : "";
    await api("/api/admin/payments", {
      method: "POST",
      body: JSON.stringify({
        customer_id: $("ap-cust").value || null,
        amount: Number($("ap-amt").value || 0),
        paid_date: $("ap-date").value,
        note: `${tNote}${$("ap-note").value.trim()}`.trim(),
      }),
    });
    $("ap-amt").value = ""; $("ap-note").value = "";
    await loadTasksAndPayments();
  });

  document.querySelectorAll("[data-layout]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const l = btn.getAttribute("data-layout");
      document.body.classList.remove("layout-compact", "layout-stacked", "layout-wide");
      if (l !== "default") document.body.classList.add(`layout-${l}`);
      localStorage.setItem("cdp_layout", l);
    });
  });

  document.querySelectorAll("[data-theme]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const t = btn.getAttribute("data-theme");
      document.body.classList.remove("day-mode", "theme-ocean", "theme-emerald", "theme-royal");
      if (t === "day") document.body.classList.add("day-mode");
      else if (t === "ocean") document.body.classList.add("theme-ocean");
      else if (t === "emerald") document.body.classList.add("theme-emerald");
      else if (t === "royal") document.body.classList.add("theme-royal");
    });
  });

  $("adm-manage-btn").addEventListener("click", () => {
    $("ma-status").classList.add("hidden");
    $("adm-manage-modal").classList.remove("hidden");
  });
  $("adm-manage-close").addEventListener("click", () => $("adm-manage-modal").classList.add("hidden"));
  $("ma-target").addEventListener("change", (e) => {
    $("ma-p2-wrap").classList.toggle("hidden", e.target.value !== "ADMIN-2");
  });
  $("ma-chk-u").addEventListener("change", (e) => { $("ma-uid").disabled = !e.target.checked; });
  $("ma-chk-p1").addEventListener("change", (e) => { $("ma-p1").disabled = !e.target.checked; });
  $("ma-chk-p2").addEventListener("change", (e) => { $("ma-p2").disabled = !e.target.checked; });
  $("ma-chk-rec")?.addEventListener("change", (e) => { $("ma-rec").disabled = !e.target.checked; });
  $("adm-manage-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const st = $("ma-status");
    st.classList.add("hidden");
    st.classList.remove("err");
    try {
      await api("/api/admin/manage-admins", {
        method: "POST",
        body: JSON.stringify({
          target_admin_id: $("ma-target").value,
          new_admin_id: $("ma-chk-u").checked ? $("ma-uid").value.trim() : null,
          new_password: $("ma-chk-p1").checked ? $("ma-p1").value : null,
          new_password2: $("ma-chk-p2").checked ? $("ma-p2").value : null,
          new_recovery_code: $("ma-chk-rec")?.checked ? $("ma-rec").value.trim() : null,
        }),
      });
      st.textContent = "Updated successfully!";
      st.classList.remove("hidden");
      await refreshAdminDashboard();
    } catch (err) {
      st.textContent = err.message;
      st.classList.add("err");
      st.classList.remove("hidden");
    }
  });

  $("adm-trash-close").addEventListener("click", () => $("adm-trash-modal").classList.add("hidden"));
  $("adm-trash-btn").addEventListener("click", async () => {
    const data = await api("/api/admin/customers/trash");
    const box = $("adm-trash-list");
    box.innerHTML = "";
    const list = data.customers || [];
    if (!list.length) {
      const empty = document.createElement("div");
      empty.className = "empty-state";
      empty.textContent = "Trash is empty.";
      box.appendChild(empty);
    } else {
      for (const c of list) {
        const row = document.createElement("div");
        row.className = "doc-item";
        const info = document.createElement("div");
        info.className = "doc-info";
        const t = document.createElement("div");
        t.className = "doc-title";
        t.textContent = c.full_name;
        const m = document.createElement("div");
        m.className = "doc-meta";
        const tag = document.createElement("span");
        tag.className = "cat-tag";
        tag.textContent = c.user_id;
        const dt = document.createElement("span");
        dt.textContent = `Deleted: ${(c.deleted_at || "").slice(0, 10)}`;
        m.append(tag, dt);
        info.append(t, m);
        const btn = document.createElement("button");
        btn.className = "btn btn-primary sm";
        btn.textContent = "Restore";
        btn.onclick = async () => {
          await api(`/api/admin/customers/${c.id}/restore`, { method: "POST", body: JSON.stringify({}) });
          row.remove();
          await refreshAdminDashboard();
        };
        row.append(info, btn);
        box.appendChild(row);
      }
    }
    $("adm-trash-modal").classList.remove("hidden");
  });

  $("adm-logout-btn").addEventListener("click", async () => {
    await api("/api/admin/logout", { method: "POST" }).catch(() => {});
    $("admin-app-view").classList.add("hidden");
    $("admin-login-view").classList.remove("hidden");
  });

  (async () => {
    try {
      const me = await api("/api/admin/me");
      if (me && me.ok && me.admin) {
        enterAdminSession(me.admin);
        await refreshAdminDashboard();
      }
    } catch (_) {}
  })();
})();
