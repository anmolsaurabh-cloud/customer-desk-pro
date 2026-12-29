// 3D Holographic Frosted CR80 Identity Card + Deterministic Pattern Badge + HD PNG Exporter

const SVG_NS = "http://www.w3.org/2000/svg";

function deterministicMatrixSvg(seedText) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 21 21");
  svg.setAttribute("width", "72");
  svg.setAttribute("height", "72");
  let h = 2166136261;
  for (let i = 0; i < seedText.length; i++) {
    h ^= seedText.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  const addRect = (x, y, w = 1, hgt = 1) => {
    const r = document.createElementNS(SVG_NS, "rect");
    r.setAttribute("x", String(x));
    r.setAttribute("y", String(y));
    r.setAttribute("width", String(w));
    r.setAttribute("height", String(hgt));
    r.setAttribute("fill", "#0b132b");
    svg.appendChild(r);
  };
  const finder = (ox, oy) => {
    for (let y = 0; y < 7; y++) {
      for (let x = 0; x < 7; x++) {
        if (x === 0 || x === 6 || y === 0 || y === 6 || (x >= 2 && x <= 4 && y >= 2 && y <= 4)) {
          addRect(ox + x, oy + y);
        }
      }
    }
  };
  finder(0, 0);
  finder(14, 0);
  finder(0, 14);
  for (let y = 0; y < 21; y++) {
    for (let x = 0; x < 21; x++) {
      if ((x < 8 && y < 8) || (x > 12 && y < 8) || (x < 8 && y > 12)) continue;
      h ^= (x * 37 + y * 131);
      h = Math.imul(h, 16777619);
      if ((h >>> 0) % 11 < 5) addRect(x, y);
    }
  }
  return svg;
}

function guillocheSvg() {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("class", "card-guilloche");
  svg.setAttribute("viewBox", "0 0 440 280");
  svg.setAttribute("preserveAspectRatio", "none");
  for (let i = 0; i < 9; i++) {
    const p = document.createElementNS(SVG_NS, "path");
    const y = 30 + i * 26;
    p.setAttribute("d", `M -20 ${y} Q 110 ${y - 26} 220 ${y} T 460 ${y}`);
    p.setAttribute("fill", "none");
    p.setAttribute("stroke", "#38bdf8");
    p.setAttribute("stroke-width", "0.9");
    svg.appendChild(p);
  }
  return svg;
}

export function renderCr80Card(container, cust) {
  container.textContent = "";
  const wrap = document.createElement("div");
  wrap.className = "card-3d-wrap";

  const card = document.createElement("div");
  card.className = "card-3d";
  card.addEventListener("click", () => card.classList.toggle("flipped"));
  wrap.addEventListener("pointermove", (ev) => {
    const r = wrap.getBoundingClientRect();
    const nx = (ev.clientX - r.left) / r.width - 0.5;
    const ny = (ev.clientY - r.top) / r.height - 0.5;
    const flip = card.classList.contains("flipped") ? 180 : 0;
    card.style.transform = `rotateY(${flip + nx * 16}deg) rotateX(${-ny * 12}deg)`;
    card.style.setProperty("--cmx", `${((nx + 0.5) * 100).toFixed(1)}%`);
    card.style.setProperty("--cmy", `${((ny + 0.5) * 100).toFixed(1)}%`);
    card.style.setProperty("--glare", `${(nx * 55).toFixed(1)}%`);
  });
  wrap.addEventListener("pointerleave", () => {
    card.style.transform = card.classList.contains("flipped") ? "rotateY(180deg)" : "";
  });

  // FRONT FACE
  const front = document.createElement("div");
  front.className = "card-face card-front";
  front.appendChild(guillocheSvg());
  const holoF = document.createElement("div");
  holoF.className = "card-holo";
  const glareF = document.createElement("div");
  glareF.className = "card-glare";
  front.append(holoF, glareF);

  const top = document.createElement("div");
  top.className = "card-top";
  const brand = document.createElement("span");
  brand.style.fontSize = "0.72rem";
  brand.style.fontWeight = "700";
  brand.style.letterSpacing = "0.14em";
  brand.style.color = "#7dd3fc";
  brand.textContent = "CUSTOMER DESK PRO";
  const tier = document.createElement("span");
  tier.className = "pill";
  tier.style.fontSize = "0.66rem";
  tier.style.color = "#fde68a";
  tier.style.borderColor = "rgba(253,230,138,0.35)";
  tier.textContent = cust.tier || "VERIFIED MEMBER";
  top.append(brand, tier);

  const mid = document.createElement("div");
  mid.className = "card-mid";
  const photoWrap = document.createElement("div");
  photoWrap.className = "card-photo";
  if (cust.photo_base64) {
    const img = document.createElement("img");
    img.src = cust.photo_base64;
    img.alt = "ID Portrait";
    photoWrap.appendChild(img);
  } else {
    const ini = document.createElement("div");
    ini.className = "card-photo-ini";
    ini.textContent = String(cust.full_name || "CD").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join("") || "CD";
    photoWrap.appendChild(ini);
  }

  const info = document.createElement("div");
  info.style.minWidth = "0";
  const nm = document.createElement("div");
  nm.style.fontSize = "1.06rem";
  nm.style.fontWeight = "700";
  nm.style.whiteSpace = "nowrap";
  nm.style.overflow = "hidden";
  nm.style.textOverflow = "ellipsis";
  nm.textContent = cust.full_name || "Customer";
  const uid = document.createElement("div");
  uid.className = "mono";
  uid.style.fontSize = "0.78rem";
  uid.style.color = "#7dd3fc";
  uid.textContent = cust.user_id || "CUST-ID";
  info.append(nm, uid);

  let father = String(cust.father_name || "").trim();
  let mother = String(cust.mother_name || "").trim();
  for (const cf of cust.custom_fields || []) {
    const ck = String(cf?.key || "").trim().toLowerCase();
    const cv = String(cf?.value || "").trim();
    if (!cv) continue;
    if (!father && (ck.includes("father") || ck.includes("s/o") || ck.includes("d/o"))) father = cv;
    else if (!mother && ck.includes("mother")) mother = cv;
  }

  const cardRows = {
    father_name: father ? `Father: ${father}` : "",
    mother_name: mother ? `Mother: ${mother}` : "",
    phone: cust.phone ? String(cust.phone) : "",
    email: cust.email ? String(cust.email) : "",
  };
  const defOrder = ["father_name", "mother_name", "phone", "email"];
  const prefOrder = Array.isArray(cust.profile_order) ? cust.profile_order : [];
  const frontOrder = [...prefOrder.filter((k) => k in cardRows), ...defOrder.filter((k) => !prefOrder.includes(k))];
  let added = 0;
  for (const fk of frontOrder) {
    const txt = cardRows[fk];
    if (!txt || added >= 3) continue;
    const rowEl = document.createElement("div");
    rowEl.style.fontSize = "0.71rem";
    rowEl.style.color = fk === "phone" ? "#e2e8f0" : "#cbd5e1";
    rowEl.style.marginTop = "2px";
    rowEl.style.whiteSpace = "nowrap";
    rowEl.style.overflow = "hidden";
    rowEl.style.textOverflow = "ellipsis";
    rowEl.textContent = txt;
    info.appendChild(rowEl);
    added += 1;
  }
  mid.append(photoWrap, info);

  const bot = document.createElement("div");
  bot.className = "card-bottom";
  const chip = document.createElement("div");
  chip.className = "emv-chip";
  const bRight = document.createElement("div");
  bRight.style.textAlign = "right";
  bRight.style.fontSize = "0.70rem";
  bRight.style.color = "#cbd5e1";
  bRight.textContent = `DOB: ${cust.dob || "—"}  •  BLOOD: ${cust.blood_group || "O+"}`;
  bot.append(chip, bRight);

  front.append(top, mid, bot);

  // BACK FACE
  const back = document.createElement("div");
  back.className = "card-face card-back";
  const holoB = document.createElement("div");
  holoB.className = "card-holo";
  back.appendChild(holoB);

  const mag = document.createElement("div");
  mag.style.height = "30px";
  mag.style.margin = "0 -20px";
  mag.style.background = "linear-gradient(90deg,#020617,#1e293b,#020617)";

  const backGrid = document.createElement("div");
  backGrid.className = "card-back-grid";
  const metaList = document.createElement("div");
  metaList.style.fontSize = "0.73rem";
  metaList.style.lineHeight = "1.55";
  metaList.style.color = "#cbd5e1";
  const rows = [
    `Address: ${cust.address || "—"}`,
    `Email: ${cust.email || "—"}`,
  ];
  for (const cf of (cust.custom_fields || []).slice(0, 2)) {
    if (cf.key && cf.value) rows.push(`${cf.key}: ${cf.value}`);
  }
  rows.forEach((line) => {
    const d = document.createElement("div");
    d.style.whiteSpace = "nowrap";
    d.style.overflow = "hidden";
    d.style.textOverflow = "ellipsis";
    d.textContent = line;
    metaList.appendChild(d);
  });
  const qrBox = document.createElement("div");
  qrBox.className = "card-qr-box";
  qrBox.appendChild(deterministicMatrixSvg(`CDP:${cust.user_id || ""}:${cust.full_name || ""}`));
  backGrid.append(metaList, qrBox);

  const bFoot = document.createElement("div");
  bFoot.style.fontSize = "0.66rem";
  bFoot.style.color = "#64748b";
  bFoot.style.letterSpacing = "0.08em";
  bFoot.textContent = "AES-256-GCM PROTECTED IDENTITY • TAP TO FLIP";

  back.append(mag, backGrid, bFoot);
  card.append(front, back);
  wrap.appendChild(card);
  container.appendChild(wrap);
  return card;
}

export async function downloadCr80Png(cust) {
  const c = document.createElement("canvas");
  c.width = 1012;
  c.height = 638;
  const ctx = c.getContext("2d");
  const g = ctx.createLinearGradient(0, 0, c.width, c.height);
  g.addColorStop(0, "#0b1936");
  g.addColorStop(0.5, "#16234e");
  g.addColorStop(1, "#071329");
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, c.width, c.height);

  ctx.strokeStyle = "rgba(56,189,248,0.22)";
  ctx.lineWidth = 2;
  for (let i = 0; i < 8; i++) {
    ctx.beginPath();
    ctx.moveTo(0, 80 + i * 65);
    ctx.quadraticCurveTo(506, 20 + i * 65, 1012, 80 + i * 65);
    ctx.stroke();
  }

  ctx.fillStyle = "#7dd3fc";
  ctx.font = "bold 24px Plus Jakarta Sans, sans-serif";
  ctx.fillText("CUSTOMER DESK PRO", 48, 68);
  ctx.fillStyle = "#fde68a";
  ctx.textAlign = "right";
  ctx.font = "bold 20px Plus Jakarta Sans, sans-serif";
  ctx.fillText(cust.tier || "VERIFIED MEMBER", 964, 68);
  ctx.textAlign = "left";

  if (cust.photo_base64) {
    await new Promise((res) => {
      const im = new Image();
      im.onload = () => {
        ctx.save();
        ctx.beginPath();
        ctx.roundRect(48, 130, 175, 175, 24);
        ctx.clip();
        ctx.drawImage(im, 48, 130, 175, 175);
        ctx.restore();
        res();
      };
      im.onerror = res;
      im.src = cust.photo_base64;
    });
  }

  const tx = 255;
  ctx.fillStyle = "#ffffff";
  ctx.font = "bold 38px Plus Jakarta Sans, sans-serif";
  ctx.fillText(String(cust.full_name || "Customer").slice(0, 26), tx, 180);
  ctx.fillStyle = "#7dd3fc";
  ctx.font = "bold 26px JetBrains Mono, monospace";
  ctx.fillText(cust.user_id || "CUST-ID", tx, 224);

  let fatherPng = String(cust.father_name || "").trim();
  let motherPng = String(cust.mother_name || "").trim();
  for (const cf of cust.custom_fields || []) {
    const ck = String(cf?.key || "").trim().toLowerCase();
    const cv = String(cf?.value || "").trim();
    if (!cv) continue;
    if (!fatherPng && (ck.includes("father") || ck.includes("s/o") || ck.includes("d/o"))) fatherPng = cv;
    else if (!motherPng && ck.includes("mother")) motherPng = cv;
  }
  ctx.fillStyle = "#cbd5e1";
  ctx.font = "23px Plus Jakarta Sans, sans-serif";
  let yLine = 266;
  if (fatherPng) {
    ctx.fillText(`Father: ${fatherPng}`.slice(0, 38), tx, yLine);
    yLine += 34;
  }
  if (motherPng) {
    ctx.fillText(`Mother: ${motherPng}`.slice(0, 38), tx, yLine);
    yLine += 34;
  }
  ctx.fillStyle = "#f1f5f9";
  ctx.fillText(cust.phone || "—", tx, yLine);
  yLine += 34;
  if (cust.email && yLine < 470) {
    ctx.fillStyle = "#94a3b8";
    ctx.fillText(String(cust.email).slice(0, 42), tx, yLine);
  }
  ctx.fillStyle = "#cbd5e1";
  ctx.fillText(`DOB: ${cust.dob || "—"}   |   BLOOD: ${cust.blood_group || "O+"}`, 48, 576);
  ctx.strokeStyle = "rgba(255,255,255,0.28)";
  ctx.lineWidth = 4;
  ctx.strokeRect(12, 12, c.width - 24, c.height - 24);

  const a = document.createElement("a");
  a.href = c.toDataURL("image/png");
  a.download = `${cust.user_id || "ID"}_Card.png`;
  a.click();
}
