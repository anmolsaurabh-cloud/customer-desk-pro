import { svgIcon } from "/modules/icons.js";

function _hasLock(state, stype, skey) {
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

function _isUnlocked(state, stype, skey) {
  if (state.ownerUnlockedAll) return true;
  const k = `${String(stype || "").toLowerCase()}:${String(skey || "").toLowerCase()}`;
  return Boolean(state.unlockedTokens && state.unlockedTokens.has(k));
}

export function renderCategoryChips(catBar, subBar, state, onChange, apiFns) {
  catBar.textContent = "";
  subBar.textContent = "";

  const cats = state.categories.length ? state.categories : ["ID Proof", "Education", "Finance", "General"];
  const allBtn = document.createElement("button");
  allBtn.type = "button";
  allBtn.className = `chip${state.activeCat === "ALL" ? " active" : ""}`;
  allBtn.textContent = `All (${state.docs.length})`;
  allBtn.addEventListener("click", () => onChange("ALL", "ALL"));
  catBar.appendChild(allBtn);

  for (const cat of cats) {
    const grp = document.createElement("span");
    grp.className = "chip-group";
    const count = state.docs.filter((d) => (d.category || "General").toLowerCase() === cat.toLowerCase()).length;
    const locked = _hasLock(state, "category", cat);
    const unlocked = _isUnlocked(state, "category", cat);
    const b = document.createElement("button");
    b.type = "button";
    b.className = `chip${state.activeCat.toLowerCase() === cat.toLowerCase() ? " active" : ""}`;
    if (locked) {
      b.appendChild(svgIcon("lock", 12));
      const sp = document.createElement("span");
      sp.textContent = ` ${cat} ${unlocked ? `(Unlocked · ${count})` : "(Locked)"}`;
      b.appendChild(sp);
    } else {
      b.textContent = `${cat} (${count})`;
    }
    b.addEventListener("click", () => onChange(cat, "ALL"));
    grp.appendChild(b);

    if (cat.toLowerCase() !== "general") {
      const del = document.createElement("button");
      del.type = "button";
      del.className = "chip-del";
      del.title = `Delete ${cat}`;
      del.appendChild(svgIcon("close", 12));
      del.addEventListener("click", () => apiFns.onDeleteCategory(cat));
      grp.appendChild(del);
    }
    catBar.appendChild(grp);
  }

  const addCatBtn = document.createElement("button");
  addCatBtn.type = "button";
  addCatBtn.className = "chip chip-add";
  addCatBtn.append(svgIcon("plus", 13));
  const addSpan = document.createElement("span");
  addSpan.textContent = "Category";
  addCatBtn.appendChild(addSpan);
  addCatBtn.addEventListener("click", apiFns.onAddCategory);
  catBar.appendChild(addCatBtn);

  const targetCat = state.activeCat === "ALL" ? null : state.activeCat;
  if (!targetCat) {
    subBar.classList.add("hidden");
    return;
  }
  subBar.classList.remove("hidden");

  const subs = (state.subCategories && state.subCategories[targetCat]) || [];
  const allSub = document.createElement("button");
  allSub.type = "button";
  allSub.className = `chip chip-sub${state.activeSubCat === "ALL" ? " active" : ""}`;
  allSub.textContent = `All ${targetCat}`;
  allSub.addEventListener("click", () => onChange(targetCat, "ALL"));
  subBar.appendChild(allSub);

  for (const sub of subs) {
    const sGrp = document.createElement("span");
    sGrp.className = "chip-group";
    const skey = `${targetCat}|${sub}`;
    const sLocked = _hasLock(state, "subcategory", skey);
    const sUnlocked = _isUnlocked(state, "subcategory", skey);
    const sBtn = document.createElement("button");
    sBtn.type = "button";
    sBtn.className = `chip chip-sub${state.activeSubCat.toLowerCase() === sub.toLowerCase() ? " active" : ""}`;
    if (sLocked) {
      sBtn.appendChild(svgIcon("lock", 11));
      const ss = document.createElement("span");
      ss.textContent = ` ${sub}${sUnlocked ? " (Unlocked)" : ""}`;
      sBtn.appendChild(ss);
    } else {
      sBtn.textContent = sub;
    }
    sBtn.addEventListener("click", () => onChange(targetCat, sub));
    const sDel = document.createElement("button");
    sDel.type = "button";
    sDel.className = "chip-del";
    sDel.title = `Delete ${sub}`;
    sDel.appendChild(svgIcon("close", 12));
    sDel.addEventListener("click", () => apiFns.onDeleteSubCategory(targetCat, sub));
    sGrp.append(sBtn, sDel);
    subBar.appendChild(sGrp);
  }

  const addSubBtn = document.createElement("button");
  addSubBtn.type = "button";
  addSubBtn.className = "chip chip-add";
  addSubBtn.append(svgIcon("plus", 13));
  const subTxt = document.createElement("span");
  subTxt.textContent = "Sub-Category";
  addSubBtn.appendChild(subTxt);
  addSubBtn.addEventListener("click", () => apiFns.onAddSubCategory(targetCat));
  subBar.appendChild(addSubBtn);

  if (apiFns.onLockFolder) {
    const lockChip = document.createElement("button");
    lockChip.type = "button";
    lockChip.className = "chip chip-add";
    lockChip.append(svgIcon("lock", 12));
    const lt = document.createElement("span");
    lt.textContent = "Folder Lock";
    lockChip.appendChild(lt);
    lockChip.addEventListener("click", () => apiFns.onLockFolder(targetCat, state.activeSubCat === "ALL" ? "" : state.activeSubCat));
    subBar.appendChild(lockChip);
  }
}
