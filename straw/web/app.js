/* Straw dashboard — vanilla JS, talks to the /api backend. */
(() => {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fmtDate = (s) => (s ? new Date(s).toLocaleString() : "—");

  let token = localStorage.getItem("straw_token") || "";
  let username = localStorage.getItem("straw_user") || "";

  // ---- API helper --------------------------------------------------------
  async function api(method, path, body) {
    const opts = { method, headers: {} };
    if (token) opts.headers["Authorization"] = "Bearer " + token;
    if (body !== undefined && !(body instanceof FormData)) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    } else if (body instanceof FormData) {
      opts.body = body;
    }
    const res = await fetch("/api" + path, opts);
    if (res.status === 401 && path !== "/auth/login") { signOut(true); throw new Error("Session expired"); }
    let data = null;
    const text = await res.text();
    if (text) { try { data = JSON.parse(text); } catch { data = text; } }
    if (!res.ok) {
      const msg = (data && data.detail) ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)) : ("Error " + res.status);
      const err = new Error(msg); err.status = res.status; throw err;
    }
    return data;
  }

  // ---- toast -------------------------------------------------------------
  function toast(msg, kind = "") {
    const t = document.createElement("div");
    t.className = "toast " + kind;
    t.textContent = msg;
    $("#toasts").appendChild(t);
    setTimeout(() => { t.style.opacity = "0"; t.style.transform = "translateX(30px)"; t.style.transition = "all .3s"; setTimeout(() => t.remove(), 300); }, 3200);
  }
  const ok = (m) => toast(m, "ok");
  const fail = (m) => toast(m, "err");

  // ---- auth --------------------------------------------------------------
  $("#login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = $("#login-btn"); const err = $("#login-err");
    err.textContent = ""; btn.disabled = true; btn.innerHTML = '<span class="spin"></span>';
    try {
      const r = await api("POST", "/auth/login", { username: $("#lu").value, password: $("#lp").value });
      token = r.token; username = r.username;
      localStorage.setItem("straw_token", token); localStorage.setItem("straw_user", username);
      enterApp();
    } catch (ex) { err.textContent = ex.message; }
    finally { btn.disabled = false; btn.textContent = "Enter"; }
  });

  function signOut(expired) {
    if (token) api("POST", "/auth/logout").catch(() => {});
    token = ""; username = "";
    localStorage.removeItem("straw_token"); localStorage.removeItem("straw_user");
    $("#app").classList.remove("active"); $("#login").style.display = "grid";
    if (expired) fail("Session expired — sign in again");
  }
  $("#logout").addEventListener("click", () => signOut(false));

  async function enterApp() {
    $("#login").style.display = "none"; $("#app").classList.add("active");
    try { const me = await api("GET", "/auth/me"); username = me.username; } catch {}
    $("#who-name").textContent = username;
    go("overview");
  }

  // ---- navigation --------------------------------------------------------
  const TITLES = { overview: "Overview", accounts: "Accounts", works: "Works", tasker: "Tasker", schedule: "Schedule", config: "Configuration", settings: "Settings" };
  const RENDER = {};
  function go(sec) {
    $$(".nav-item[data-sec]").forEach((n) => n.classList.toggle("active", n.dataset.sec === sec));
    $$(".section").forEach((s) => s.classList.remove("active"));
    $("#sec-" + sec).classList.add("active");
    $("#page-title").textContent = TITLES[sec];
    $("#topbar-actions").innerHTML = "";
    (RENDER[sec] || (() => {}))();
  }
  $$(".nav-item[data-sec]").forEach((n) => n.addEventListener("click", () => go(n.dataset.sec)));

  function loading(host) { host.innerHTML = '<div class="card"><div class="empty"><span class="spin"></span></div></div>'; }
  function tile(k, v, cls = "") {
    return `<div class="tile ${cls}"><div class="bar"></div><div class="k">${esc(k)}</div><div class="v display">${esc(v)}</div></div>`;
  }
  const pill = (s) => `<span class="pill ${esc(s)}">${esc(s)}</span>`;

  // ---- OVERVIEW ----------------------------------------------------------
  RENDER.overview = async () => {
    const host = $("#sec-overview"); loading(host);
    try {
      const [acc, works] = await Promise.all([
        api("GET", "/accounts/overview"),
        api("GET", "/works/summary").catch(() => null),
      ]);
      const a = acc.accounts;
      let sched = null;
      try { sched = await api("GET", "/schedule/day/0"); } catch {}
      host.innerHTML = `
        <div class="card">
          <h3 class="display">Accounts</h3>
          <p class="hint">Where every managed account stands right now.</p>
          <div class="grid cols-4">
            ${tile("Uploaded", a.uploaded, "uploaded")}
            ${tile("Unverified", a.unverified, "unverified")}
            ${tile("Verified", a.verified, "verified")}
            ${tile("Failed", a.failed, "failed")}
          </div>
        </div>
        ${works ? `<div class="card"><h3 class="display">Works catalogue</h3>
          <p class="hint">Last synced ${fmtDate(works.last_synced)}.</p>
          <div class="grid cols-4">
            ${tile("Albums", works.albums)}
            ${tile("Singles", works.singles)}
            ${tile("Album tracks", works.album_tracks)}
            ${tile("Total tracks", works.total_tracks)}
          </div></div>` : ""}
        ${sched ? `<div class="card"><h3 class="display">Today's rotation</h3>
          <p class="hint">${sched.workers_per_day} account(s) scheduled, in batches of ${sched.batch_size}.</p>
          ${renderTimeline(sched)}</div>` : ""}
      `;
    } catch (ex) { host.innerHTML = `<div class="card"><div class="error-text">${esc(ex.message)}</div></div>`; }
  };

  // ---- ACCOUNTS ----------------------------------------------------------
  let accFilter = "";
  RENDER.accounts = async () => {
    $("#topbar-actions").innerHTML = `<button class="btn" id="btn-verify-all">Verify all unverified</button>`;
    $("#btn-verify-all").onclick = async () => {
      try { await api("POST", "/accounts/verify", { include_failed: false }); ok("Verification started"); setTimeout(RENDER.accounts, 800); }
      catch (ex) { fail(ex.message); }
    };
    const host = $("#sec-accounts");
    host.innerHTML = `
      <div class="grid cols-2">
        <div class="card">
          <h3 class="display">Add one account</h3>
          <p class="hint">Saved as uploaded, then checked and moved to unverified.</p>
          <form id="f-add">
            <label>Gmail</label><input id="a-email" placeholder="name@gmail.com">
            <label>Password</label><input id="a-pass" type="password">
            <button class="btn primary mt" type="submit">Add account</button>
            <div class="error-text" id="a-err"></div>
          </form>
        </div>
        <div class="card">
          <h3 class="display">Upload CSV</h3>
          <p class="hint">Columns: email, password. Rows are counted, then checked.</p>
          <form id="f-csv">
            <label>CSV file</label><input id="a-file" type="file" accept=".csv,text/csv">
            <button class="btn primary mt" type="submit">Upload & process</button>
            <div class="error-text" id="c-err"></div>
          </form>
        </div>
      </div>
      <div class="card">
        <div class="sectionbar">
          <h3 class="display">Accounts</h3>
          <div class="chips" id="acc-chips">
            ${["", "uploaded", "unverified", "verified", "failed"].map((s) =>
              `<div class="chip ${s === accFilter ? "active" : ""}" data-f="${s}">${s || "all"}</div>`).join("")}
          </div>
        </div>
        <div id="acc-list"><div class="empty"><span class="spin"></span></div></div>
      </div>`;

    $("#f-add").onsubmit = async (e) => {
      e.preventDefault(); $("#a-err").textContent = "";
      try {
        const r = await api("POST", "/accounts", { email: $("#a-email").value, password: $("#a-pass").value });
        ok(`Added ${r.email} → ${r.status}`); $("#a-email").value = ""; $("#a-pass").value = ""; loadAccounts();
      } catch (ex) { $("#a-err").textContent = ex.message; }
    };
    $("#f-csv").onsubmit = async (e) => {
      e.preventDefault(); $("#c-err").textContent = "";
      const f = $("#a-file").files[0];
      if (!f) { $("#c-err").textContent = "Choose a file"; return; }
      const fd = new FormData(); fd.append("file", f);
      try {
        const r = await api("POST", "/accounts/uploads?wait=true", fd);
        ok(`${r.total_rows} rows · ${r.accepted_count} accepted · ${r.duplicate_count} dup · ${r.invalid_count} invalid`);
        loadAccounts();
      } catch (ex) { $("#c-err").textContent = ex.message; }
    };
    $$("#acc-chips .chip").forEach((c) => c.onclick = () => { accFilter = c.dataset.f; RENDER.accounts(); });
    loadAccounts();
  };
  async function loadAccounts() {
    const host = $("#acc-list");
    try {
      const q = accFilter ? `?status=${accFilter}&limit=200` : "?limit=200";
      const data = await api("GET", "/accounts" + q);
      if (!data.items.length) { host.innerHTML = `<div class="empty">No accounts${accFilter ? " with status " + accFilter : ""} yet.</div>`; return; }
      host.innerHTML = `<div class="table-wrap"><table>
        <thead><tr><th>ID</th><th>Email</th><th>Status</th><th>Attempts</th><th>Last error</th><th class="right">Action</th></tr></thead>
        <tbody>${data.items.map((a) => `<tr>
          <td class="mono">${a.id}</td><td>${esc(a.email)}</td><td>${pill(a.status)}</td>
          <td class="mono">${a.attempt_count}</td><td class="muted">${esc(a.last_error || "—")}</td>
          <td class="right">${(a.status === "unverified" || a.status === "failed")
            ? `<button class="btn sm" data-verify="${a.id}">Verify</button>` : ""}</td>
        </tr>`).join("")}</tbody></table></div>
        <p class="hint mt">${data.total} total</p>`;
      $$("[data-verify]").forEach((b) => b.onclick = async () => {
        b.disabled = true; b.innerHTML = '<span class="spin"></span>';
        try { const r = await api("POST", `/accounts/${b.dataset.verify}/verify`); ok(`Account → ${r.account.status}`); loadAccounts(); }
        catch (ex) { fail(ex.message); b.disabled = false; b.textContent = "Verify"; }
      });
    } catch (ex) { host.innerHTML = `<div class="error-text">${esc(ex.message)}</div>`; }
  }

  // ---- WORKS -------------------------------------------------------------
  let workKind = "";
  RENDER.works = async () => {
    $("#topbar-actions").innerHTML = `<button class="btn primary" id="btn-sync">⟳ Sync now</button>`;
    $("#btn-sync").onclick = async () => {
      const b = $("#btn-sync"); b.disabled = true; b.innerHTML = '<span class="spin"></span> Syncing';
      try { await api("POST", "/works/scan"); ok("Sync started — listing the speaker's works"); setTimeout(RENDER.works, 2500); }
      catch (ex) { fail(ex.message); }
      finally { b.disabled = false; b.textContent = "⟳ Sync now"; }
    };
    const host = $("#sec-works"); loading(host);
    try {
      const sum = await api("GET", "/works/summary");
      host.innerHTML = `
        <div class="card"><h3 class="display">Catalogue summary</h3>
          <p class="hint">Last synced ${fmtDate(sum.last_synced)}. ${sum.removed} removed from our list.</p>
          <div class="grid cols-4">
            ${tile("Albums", sum.albums)}${tile("Compilations", sum.compilations)}
            ${tile("Singles", sum.singles)}${tile("Episodes", sum.episodes)}
          </div>
          <div class="grid cols-2 mt">
            ${tile("Album tracks", sum.album_tracks)}${tile("Total tracks", sum.total_tracks)}
          </div>
        </div>
        <div class="card">
          <div class="sectionbar"><h3 class="display">Works</h3>
            <div class="chips" id="w-chips">
              ${["", "album", "compilation", "track", "episode"].map((k) =>
                `<div class="chip ${k === workKind ? "active" : ""}" data-k="${k}">${k || "all"}</div>`).join("")}
            </div>
          </div>
          <div id="w-list"><div class="empty"><span class="spin"></span></div></div>
        </div>`;
      $$("#w-chips .chip").forEach((c) => c.onclick = () => { workKind = c.dataset.k; RENDER.works(); });
      loadWorks();
    } catch (ex) { host.innerHTML = `<div class="card"><div class="empty">No works yet. Configure a work URL and press Sync.</div></div>`; }
  };
  async function loadWorks() {
    const host = $("#w-list");
    try {
      const q = "?include_removed=true&limit=500" + (workKind ? `&kind=${workKind}` : "");
      const data = await api("GET", "/works" + q);
      if (!data.items.length) { host.innerHTML = `<div class="empty">No works.</div>`; return; }
      host.innerHTML = `<div class="table-wrap"><table>
        <thead><tr><th>#</th><th>Kind</th><th>Title</th><th>In album</th><th>URL</th><th class="right">Action</th></tr></thead>
        <tbody>${data.items.map((w) => `<tr style="${w.removed ? "opacity:.45" : ""}">
          <td class="mono">${w.ref_number}</td><td>${pill(w.kind)}</td>
          <td>${esc(w.title || "—")}</td><td class="mono muted">${w.parent_id ?? "—"}</td>
          <td class="muted"><a href="${esc(w.url)}" target="_blank" rel="noopener" style="color:var(--gold-soft)">open ↗</a></td>
          <td class="right">${w.removed
            ? `<button class="btn sm" data-restore="${w.id}">Restore</button>`
            : `<button class="btn sm danger" data-remove="${w.id}">Remove</button>`}</td>
        </tr>`).join("")}</tbody></table></div><p class="hint mt">${data.total} rows (removed shown faded)</p>`;
      $$("[data-remove]").forEach((b) => b.onclick = async () => {
        try { await api("DELETE", "/works/" + b.dataset.remove); ok("Removed from our list"); RENDER.works(); } catch (ex) { fail(ex.message); }
      });
      $$("[data-restore]").forEach((b) => b.onclick = async () => {
        try { await api("POST", `/works/${b.dataset.restore}/restore`); ok("Restored"); RENDER.works(); } catch (ex) { fail(ex.message); }
      });
    } catch (ex) { host.innerHTML = `<div class="error-text">${esc(ex.message)}</div>`; }
  }

  // ---- TASKER ------------------------------------------------------------
  RENDER.tasker = async () => {
    $("#topbar-actions").innerHTML = `<button class="btn primary" id="btn-task">Build assignment</button>`;
    $("#btn-task").onclick = async () => {
      try { await api("POST", "/tasks", {}); ok("Tracks shared across verified accounts"); RENDER.tasker(); }
      catch (ex) { fail(ex.message); }
    };
    const host = $("#sec-tasker"); loading(host);
    try {
      const runs = await api("GET", "/tasks");
      if (!runs.length) { host.innerHTML = `<div class="card"><div class="empty">No task runs yet. Press “Build assignment” to share tracks across the verified accounts.</div></div>`; return; }
      const plan = await api("GET", "/tasks/" + runs[0].id);
      host.innerHTML = `
        <div class="card"><h3 class="display">Latest run #${plan.run.id}</h3>
          <p class="hint">${plan.run.track_count} tracks across ${plan.run.account_count} account(s), ${plan.run.per_account} each. ${fmtDate(plan.run.created_at)}</p>
          ${plan.accounts.map((p) => `<div class="plan-acct">
            <div class="head"><b>${esc(p.email)}</b><span class="muted">${p.track_count} tracks</span></div>
            <div class="tracknums">${p.tracks.map((t) => `<span class="tracknum" title="${esc(t.title)}">#${t.ref_number}</span>`).join("")}</div>
          </div>`).join("")}
        </div>
        <div class="card"><h3 class="display">History</h3>
          <div class="table-wrap"><table><thead><tr><th>Run</th><th>Tracks</th><th>Accounts</th><th>Per account</th><th>When</th></tr></thead>
          <tbody>${runs.map((r) => `<tr><td class="mono">#${r.id}</td><td class="mono">${r.track_count}</td><td class="mono">${r.account_count}</td><td class="mono">${r.per_account}</td><td class="muted">${fmtDate(r.created_at)}</td></tr>`).join("")}</tbody></table></div>
        </div>`;
    } catch (ex) { host.innerHTML = `<div class="card"><div class="error-text">${esc(ex.message)}</div></div>`; }
  };

  // ---- SCHEDULE ----------------------------------------------------------
  function renderTimeline(day) {
    if (!day.account_ids.length) return `<div class="empty">No accounts scheduled (set workers per day).</div>`;
    return `<div class="timeline">${day.batches.map((b) =>
      `<div class="tl-batch"><span class="when">${b.start_offset_minutes}–${b.end_offset_minutes}m</span>
        <span>Batch ${b.index + 1}</span>
        <span class="muted">accounts ${b.account_ids.join(", ")}</span></div>`).join("")}</div>
      ${day.exceeds_day_limit ? `<p class="error-text">⚠ Batches run past the day limit (${day.day_work_minutes}m).</p>` : ""}`;
  }
  RENDER.schedule = async () => {
    const host = $("#sec-schedule"); loading(host);
    try {
      const cfg = await api("GET", "/config");
      host.innerHTML = `
        <div class="card"><h3 class="display">Rotation & timing</h3>
          <p class="hint">How many verified accounts work each day, how they batch, and for how long.</p>
          <form id="f-sched">
            <div class="row">
              <div><label>Workers per day</label><input id="s-wpd" type="number" min="0" value="${cfg.workers_per_day}"></div>
              <div><label>Batch size (run together)</label><input id="s-bs" type="number" min="1" value="${cfg.batch_size}"></div>
              <div><label>Interval between batches (min)</label><input id="s-bi" type="number" min="0" value="${cfg.batch_interval_minutes}"></div>
            </div>
            <div class="row">
              <div><label>Each account works (min)</label><input id="s-aw" type="number" min="0" value="${cfg.account_work_minutes}"></div>
              <div><label>Each batch works (min)</label><input id="s-bw" type="number" min="0" value="${cfg.batch_work_minutes}"></div>
              <div><label>Whole day lasts (min)</label><input id="s-dw" type="number" min="0" value="${cfg.day_work_minutes}"></div>
            </div>
            <button class="btn primary mt" type="submit">Save schedule</button>
            <div class="error-text" id="s-err"></div>
          </form>
        </div>
        <div class="card"><h3 class="display">7-day preview</h3>
          <p class="hint">Which accounts run, and when, over the coming days.</p>
          <div id="sched-preview"><div class="empty"><span class="spin"></span></div></div>
        </div>`;
      $("#f-sched").onsubmit = async (e) => {
        e.preventDefault(); $("#s-err").textContent = "";
        const body = {
          workers_per_day: +$("#s-wpd").value, batch_size: +$("#s-bs").value,
          batch_interval_minutes: +$("#s-bi").value, account_work_minutes: +$("#s-aw").value,
          batch_work_minutes: +$("#s-bw").value, day_work_minutes: +$("#s-dw").value,
        };
        try { await api("PUT", "/config", body); ok("Schedule saved"); loadPreview(); }
        catch (ex) { $("#s-err").textContent = ex.message; }
      };
      loadPreview();
    } catch (ex) { host.innerHTML = `<div class="card"><div class="error-text">${esc(ex.message)}</div></div>`; }
  };
  async function loadPreview() {
    const host = $("#sched-preview");
    try {
      const days = await api("GET", "/schedule?days=7");
      host.innerHTML = days.map((d) => `<div class="plan-acct">
        <div class="head"><b>Day ${d.day_index}</b><span class="muted">${d.account_ids.length ? "accounts " + d.account_ids.join(", ") : "no workers"}</span></div>
        ${d.account_ids.length ? renderTimeline(d) : ""}
      </div>`).join("");
    } catch (ex) { host.innerHTML = `<div class="error-text">${esc(ex.message)}</div>`; }
  }

  // ---- CONFIG ------------------------------------------------------------
  RENDER.config = async () => {
    const host = $("#sec-config"); loading(host);
    try {
      const [cfg, accounts] = await Promise.all([
        api("GET", "/config"),
        api("GET", "/accounts?status=verified&limit=200"),
      ]);
      host.innerHTML = `
        <div class="card"><h3 class="display">Platform & worker</h3>
          <p class="hint">Where to log in, which profile to list, and which verified account the worker uses.</p>
          <form id="f-cfg">
            <label>Auth URL (login page)</label><input id="c-auth" value="${esc(cfg.auth_url)}" placeholder="https://…/login">
            <label>Work URL (speaker profile)</label><input id="c-work" value="${esc(cfg.work_url)}" placeholder="https://…/speaker/…">
            <label>Worker account (for listing works)</label>
            <select id="c-acct">
              <option value="">— earliest verified (auto) —</option>
              ${accounts.items.map((a) => `<option value="${a.id}" ${String(a.id) === cfg.worker_account_id ? "selected" : ""}>#${a.id} · ${esc(a.email)}</option>`).join("")}
            </select>
            <button class="btn primary mt" type="submit">Save configuration</button>
            <div class="error-text" id="cfg-err"></div>
          </form>
        </div>`;
      $("#f-cfg").onsubmit = async (e) => {
        e.preventDefault(); $("#cfg-err").textContent = "";
        try {
          await api("PUT", "/config", { auth_url: $("#c-auth").value, work_url: $("#c-work").value, worker_account_id: $("#c-acct").value });
          ok("Configuration saved");
        } catch (ex) { $("#cfg-err").textContent = ex.message; }
      };
    } catch (ex) { host.innerHTML = `<div class="card"><div class="error-text">${esc(ex.message)}</div></div>`; }
  };

  // ---- SETTINGS (admins) -------------------------------------------------
  RENDER.settings = async () => {
    const host = $("#sec-settings"); loading(host);
    try {
      const admins = await api("GET", "/admins");
      host.innerHTML = `
        <div class="grid cols-2">
          <div class="card"><h3 class="display">Change password</h3>
            <form id="f-pw">
              <label>Current password</label><input id="pw-cur" type="password">
              <label>New password (min 8)</label><input id="pw-new" type="password">
              <button class="btn primary mt" type="submit">Update password</button>
              <div class="error-text" id="pw-err"></div>
            </form>
          </div>
          <div class="card"><h3 class="display">Change username</h3>
            <form id="f-un">
              <label>New username</label><input id="un-new">
              <label>Confirm with password</label><input id="un-pw" type="password">
              <button class="btn primary mt" type="submit">Update username</button>
              <div class="error-text" id="un-err"></div>
            </form>
          </div>
        </div>
        <div class="card"><h3 class="display">Administrators</h3>
          <p class="hint">Add another admin. There is no public sign-up.</p>
          <form id="f-admin" class="row" style="align-items:flex-end">
            <div><label>Username</label><input id="ad-user"></div>
            <div><label>Password (min 8)</label><input id="ad-pass" type="password"></div>
            <button class="btn primary" type="submit" style="flex:0 0 auto">Add admin</button>
          </form>
          <div class="error-text" id="ad-err"></div>
          <div class="table-wrap mt"><table><thead><tr><th>ID</th><th>Username</th><th>Added</th><th class="right"></th></tr></thead>
          <tbody>${admins.map((a) => `<tr><td class="mono">${a.id}</td><td>${esc(a.username)}${a.username === username ? ' <span class="muted">(you)</span>' : ""}</td><td class="muted">${fmtDate(a.created_at)}</td>
            <td class="right">${a.username === username ? "" : `<button class="btn sm danger" data-del="${a.id}">Remove</button>`}</td></tr>`).join("")}</tbody></table></div>
        </div>`;
      $("#f-pw").onsubmit = async (e) => {
        e.preventDefault(); $("#pw-err").textContent = "";
        try { await api("POST", "/auth/password", { current_password: $("#pw-cur").value, new_password: $("#pw-new").value });
          ok("Password changed — please sign in again"); setTimeout(() => signOut(false), 900); }
        catch (ex) { $("#pw-err").textContent = ex.message; }
      };
      $("#f-un").onsubmit = async (e) => {
        e.preventDefault(); $("#un-err").textContent = "";
        try { await api("POST", "/auth/username", { new_username: $("#un-new").value, password: $("#un-pw").value });
          username = $("#un-new").value.trim().toLowerCase(); localStorage.setItem("straw_user", username); $("#who-name").textContent = username;
          ok("Username changed"); RENDER.settings(); }
        catch (ex) { $("#un-err").textContent = ex.message; }
      };
      $("#f-admin").onsubmit = async (e) => {
        e.preventDefault(); $("#ad-err").textContent = "";
        try { await api("POST", "/admins", { username: $("#ad-user").value, password: $("#ad-pass").value }); ok("Admin added"); RENDER.settings(); }
        catch (ex) { $("#ad-err").textContent = ex.message; }
      };
      $$("[data-del]").forEach((b) => b.onclick = async () => {
        try { await api("DELETE", "/admins/" + b.dataset.del); ok("Admin removed"); RENDER.settings(); } catch (ex) { fail(ex.message); }
      });
    } catch (ex) { host.innerHTML = `<div class="card"><div class="error-text">${esc(ex.message)}</div></div>`; }
  };

  // ---- boot --------------------------------------------------------------
  if (token) {
    api("GET", "/auth/me").then((me) => { username = me.username; enterApp(); })
      .catch(() => { $("#login").style.display = "grid"; });
  } else {
    $("#login").style.display = "grid";
  }
})();
