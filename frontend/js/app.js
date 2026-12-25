(() => {
  const TOKEN_KEY = "cm_auth_token";

  const state = {
    token: localStorage.getItem(TOKEN_KEY) || "",
    user: null,
    view: "overview",
    buildings: [],
    rooms: [],
    selectedBuildingId: null,
    roomViewMode: "matrix", // matrix | table
    filters: {
      rooms: { status: "", q: "" },
      residents: { building_id: "", role_type: "", status: "", q: "" },
      parking: { zone: "", status: "", q: "" },
      bills: { period: "", bill_type: "", status: "", q: "" },
    },
    pagination: {
      rooms: { page: 1, page_size: 20 },
      residents: { page: 1, page_size: 20 },
      parking: { page: 1, page_size: 20 },
      bills: { page: 1, page_size: 20 },
      users: { page: 1, page_size: 20 },
      logs: { page: 1, page_size: 20 },
    },
  };

  // ==================== Helpers ====================

  const $ = (sel) => document.querySelector(sel);
  const esc = (v) =>
    String(v ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");

  const fmtMoney = (n) =>
    "¥" + Number(n || 0).toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

  const canManageProp = () => state.user && ["admin", "manager"].includes(state.user.role);
  const canManageFinance = () => state.user && ["admin", "finance"].includes(state.user.role);
  const canRevealPII = () => state.user && ["admin", "manager", "finance"].includes(state.user.role);
  const isAdmin = () => state.user && state.user.role === "admin";

  const SMALL_EYE_SVG = `<svg class="s-eye" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7S1 12 1 12z"/><circle cx="12" cy="12" r="3"/></svg>`;
  const SMALL_EYE_OFF_SVG = `<svg class="s-eye-off hidden" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17.94 17.94A10.94 10.94 0 0 1 12 19c-7 0-11-7-11-7a21.77 21.77 0 0 1 5.06-5.94"/><path d="M9.9 4.24A10.94 10.94 0 0 1 12 5c7 0 11 7 11 7a21.8 21.8 0 0 1-3.17 4.35"/><path d="M14.12 14.12a3 3 0 1 1-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/></svg>`;

  function sensitiveFieldHtml(resId, field, maskedVal, hasVal) {
    if (!hasVal || !maskedVal) {
      return '<span style="color:var(--ink-muted)">—</span>';
    }
    const eyeBtn = canRevealPII()
      ? `<button type="button" class="sensitive-eye" data-reveal-id="${resId}" data-reveal-field="${field}" data-masked="${esc(maskedVal)}" data-shown="false" title="点击查看明文" aria-label="查看明文">${SMALL_EYE_SVG}${SMALL_EYE_OFF_SVG}</button>`
      : "";
    return `<span class="sensitive-cell"><span class="mono sensitive-val">${esc(maskedVal)}</span>${eyeBtn}</span>`;
  }

  function renderPaginationHtml(meta, prefix) {
    const total = Number(meta.total || 0);
    const page = Number(meta.page || 1);
    const pageSize = Number(meta.page_size || 20);
    const totalPages = Math.max(1, Number(meta.total_pages || 1));

    const pages = [];
    const addPage = (p) => {
      if (p >= 1 && p <= totalPages && !pages.includes(p)) pages.push(p);
    };
    addPage(1);
    for (let p = page - 2; p <= page + 2; p++) addPage(p);
    addPage(totalPages);
    pages.sort((a, b) => a - b);

    let numsHtml = "";
    let prev = 0;
    for (const p of pages) {
      if (prev && p - prev > 1) numsHtml += `<span class="page-ellipsis">…</span>`;
      numsHtml += `<button type="button" class="page-btn ${p === page ? "active" : ""}" data-${prefix}-page="${p}">${p}</button>`;
      prev = p;
    }

    const sizes = [10, 20, 50, 100];
    return `
      <div class="pagination-bar">
        <div class="pagination-info">
          <span>共 <strong class="tabular">${total}</strong> 条 · 第 <strong class="tabular">${page}</strong> / ${totalPages} 页</span>
          <select id="${prefix}-page-size" aria-label="每页条数">
            ${sizes.map((s) => `<option value="${s}" ${pageSize === s ? "selected" : ""}>${s} 条/页</option>`).join("")}
          </select>
        </div>
        <div class="page-controls">
          <button type="button" class="page-btn" data-${prefix}-page="${page - 1}" ${page <= 1 ? "disabled" : ""}>上一页</button>
          ${numsHtml}
          <button type="button" class="page-btn" data-${prefix}-page="${page + 1}" ${page >= totalPages ? "disabled" : ""}>下一页</button>
        </div>
      </div>`;
  }

  function bindPagination(prefix, meta, pgState, reloadFn) {
    const totalPages = Math.max(1, Number(meta.total_pages || 1));
    document.querySelectorAll(`[data-${prefix}-page]`).forEach((btn) =>
      btn.addEventListener("click", () => {
        const target = Number(btn.getAttribute(`data-${prefix}-page`));
        if (target >= 1 && target <= totalPages && target !== pgState.page) {
          pgState.page = target;
          reloadFn();
        }
      })
    );
    const sel = document.getElementById(`${prefix}-page-size`);
    sel?.addEventListener("change", (e) => {
      pgState.page_size = Number(e.target.value);
      pgState.page = 1;
      reloadFn();
    });
  }

  function toast(msg, isError = false) {
    const el = document.createElement("div");
    el.className = "toast" + (isError ? " error" : "");
    el.textContent = msg;
    $("#toast-root").appendChild(el);
    setTimeout(() => el.remove(), 3400);
  }

  async function api(path, opts = {}) {
    const headers = new Headers(opts.headers || {});
    if (state.token) headers.set("Authorization", `Bearer ${state.token}`);
    if (opts.body && !(opts.body instanceof FormData) && !headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }
    const res = await fetch(path, { ...opts, headers });
    if (res.status === 401) {
      logout(false);
      throw new Error("登录已过期，请重新登录");
    }
    const ct = res.headers.get("content-type") || "";
    const data = ct.includes("application/json") ? await res.json() : await res.text();
    if (!res.ok) {
      const detail = typeof data === "object" && data?.detail ? data.detail : "请求失败";
      throw new Error(detail);
    }
    return data;
  }

  function downloadExport(path) {
    const sep = path.includes("?") ? "&" : "?";
    const url = `${path}${sep}token=${encodeURIComponent(state.token)}`;
    window.open(url, "_blank");
  }

  function statusBadge(st) {
    const map = {
      自住: "badge-green",
      在住: "badge-green",
      已缴: "badge-green",
      已绑定: "badge-green",
      出租: "badge-blue",
      已出租: "badge-blue",
      业主: "badge-green",
      家属: "badge-blue",
      租户: "badge-amber",
      部分缴费: "badge-amber",
      装修: "badge-amber",
      商铺: "badge-amber",
      未缴: "badge-amber",
      逾期: "badge-red",
      维修: "badge-red",
      空置: "badge-gray",
      空闲: "badge-gray",
      已搬离: "badge-gray",
      作废: "badge-gray",
    };
    return `<span class="badge ${map[st] || "badge-gray"}">${esc(st)}</span>`;
  }

  function plateTag(plate) {
    if (!plate) return '<span style="color:var(--ink-muted)">—</span>';
    const compact = plate.replace(/[·\s-]/g, "");
    const isEv = compact.length >= 8;
    return `<span class="plate-tag ${isEv ? "ev" : ""}">${esc(plate)}</span>`;
  }

  // ==================== Modal & Drawer ====================

  function openModal(title, html, onMount) {
    $("#modal-title").textContent = title;
    $("#modal-body").innerHTML = html;
    $("#modal-backdrop").classList.remove("hidden");
    if (onMount) onMount($("#modal-body"));
  }

  function closeModal() {
    $("#modal-backdrop").classList.add("hidden");
    $("#modal-body").innerHTML = "";
  }

  function openDrawer(title, html) {
    $("#drawer-title").textContent = title;
    $("#drawer-body").innerHTML = html;
    $("#drawer-backdrop").classList.remove("hidden");
  }

  function closeDrawer() {
    $("#drawer-backdrop").classList.add("hidden");
    $("#drawer-body").innerHTML = "";
  }

  // ==================== Auth Lifecycle ====================

  function showLogin() {
    $("#app-shell").classList.add("hidden");
    $("#login-screen").classList.remove("hidden");
  }

  function showApp() {
    $("#login-screen").classList.add("hidden");
    $("#app-shell").classList.remove("hidden");
    $("#user-display-name").textContent = state.user.display_name;
    $("#user-role-label").textContent = state.user.role_label;
    $("#user-avatar").textContent = (state.user.display_name || "U").slice(0, 1);
    $("#nav-users").classList.toggle("hidden", !isAdmin());
    switchView(state.view);
  }

  function logout(notify = true) {
    state.token = "";
    state.user = null;
    localStorage.removeItem(TOKEN_KEY);
    closeModal();
    closeDrawer();
    showLogin();
    if (notify) toast("已退出登录");
  }

  async function initSession() {
    if (!state.token) {
      showLogin();
      return;
    }
    try {
      state.user = await api("/api/auth/me");
      showApp();
    } catch {
      showLogin();
    }
  }

  // ==================== Navigation ====================

  const VIEW_META = {
    overview: ["总览看板", "实时汇总小区楼栋、房态入住、住户、车位与收费台账"],
    buildings: ["楼栋与房态管理", "支持楼栋维护、楼层房态矩阵视图与批量生成房间"],
    residents: ["人口与业主名册", "支持人员名册 Excel 一键导入导出、搜索筛选与隐私脱敏"],
    parking: ["车位管理", "管理地下/地面产权车位、月租车位、绑定房号与车牌到期提醒"],
    billing: ["物业费 / 车位费台账", "按月批量生成费用账单、登记收款、打印收据与导出财务台账"],
    users: ["角色权限与审计日志", "管理后台账号、RBAC 角色权限分配与操作留痕追踪"],
  };

  function switchView(viewName) {
    if (viewName === "users" && !isAdmin()) viewName = "overview";
    state.view = viewName;
    document.querySelectorAll(".nav-item").forEach((el) => {
      el.classList.toggle("active", el.dataset.view === viewName);
    });
    $("#sidebar").classList.remove("open");

    const [title, sub] = VIEW_META[viewName] || ["工作台", ""];
    $("#page-title").textContent = title;
    $("#page-subtitle").textContent = sub;
    $("#topbar-actions").innerHTML = "";
    $("#view-container").innerHTML = '<div class="panel"><div class="empty-state">正在加载数据...</div></div>';

    if (viewName === "overview") renderOverview();
    else if (viewName === "buildings") renderBuildingsView();
    else if (viewName === "residents") renderResidentsView();
    else if (viewName === "parking") renderParkingView();
    else if (viewName === "billing") renderBillingView();
    else if (viewName === "users") renderUsersView();
  }

  // ==================== 1. Overview Dashboard ====================

  async function renderOverview() {
    const actions = [];
    if (canManageProp()) {
      actions.push(`<button class="btn btn-secondary" id="ov-import-btn">导入人员名册</button>`);
    }
    if (canManageFinance()) {
      actions.push(`<button class="btn btn-primary" id="ov-gen-bill-btn">生成月度账单</button>`);
    }
    $("#topbar-actions").innerHTML = actions.join("");
    $("#ov-import-btn")?.addEventListener("click", () => {
      switchView("residents");
      setTimeout(() => openImportModal(), 120);
    });
    $("#ov-gen-bill-btn")?.addEventListener("click", () => {
      switchView("billing");
      setTimeout(() => openGenerateBillsModal(), 120);
    });

    try {
      const data = await api("/api/overview");
      const c = data.counts;
      const f = data.finance;

      const buildingBars = data.buildings.length
        ? data.buildings
            .map((b) => {
              const rate = b.room_count ? Math.round((b.occupied_count / b.room_count) * 100) : 0;
              return `
                <div class="progress-row">
                  <div class="progress-head">
                    <strong>${esc(b.name)}</strong>
                    <span class="tabular" style="color:var(--ink-secondary)">
                      已入住 ${b.occupied_count}/${b.room_count} 间（${rate}%） · 在住 ${b.resident_count} 人
                    </span>
                  </div>
                  <div class="progress-track"><div class="progress-fill" style="width:${rate}%"></div></div>
                </div>`;
            })
            .join("")
        : '<div class="empty-state">暂无楼栋数据</div>';

      const recentBillsHtml = data.recent_bills.length
        ? `<div class="table-wrap"><table class="data-table">
            <thead><tr><th>账期</th><th>费用</th><th>关联对象</th><th>缴费人</th><th>应收/实收</th><th>状态</th></tr></thead>
            <tbody>
              ${data.recent_bills
                .map(
                  (b) => `<tr>
                    <td class="tabular">${esc(b.period)}</td>
                    <td>${esc(b.bill_type)}</td>
                    <td>${esc(b.target_label)}</td>
                    <td>${esc(b.payer_name)}</td>
                    <td class="tabular">${fmtMoney(b.amount_due)} / <span class="text-green">${fmtMoney(b.amount_paid)}</span></td>
                    <td>${statusBadge(b.status)}</td>
                  </tr>`
                )
                .join("")}
            </tbody>
          </table></div>`
        : '<div class="empty-state">暂无账单记录</div>';

      const logsHtml = data.recent_logs.length
        ? data.recent_logs
            .map(
              (l) => `
              <div class="mini-item">
                <div>
                  <div style="font-weight:500">${esc(l.action)} · <span style="color:var(--accent)">${esc(l.target)}</span></div>
                  <div style="font-size:12px;color:var(--ink-muted)">${esc(l.detail || l.username)}</div>
                </div>
                <div class="tabular" style="font-size:12px;color:var(--ink-muted);white-space:nowrap">${esc(l.created_at.slice(5, 16))}</div>
              </div>`
            )
            .join("")
        : '<div class="empty-state">暂无操作记录</div>';

      $("#view-container").innerHTML = `
        <section class="kpi-grid">
          <div class="kpi-card">
            <div class="kpi-label">楼栋 / 房间总数</div>
            <div class="kpi-value">${c.buildings} 栋 · ${c.rooms_total} 间</div>
            <div class="kpi-meta">当前入住 ${c.rooms_occupied} 间 · 入住率 ${c.occupancy_rate}%</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">在住人口（业主 / 租户）</div>
            <div class="kpi-value">${c.residents_total} 人</div>
            <div class="kpi-meta">业主 ${c.residents_owners} 人 · 租户 ${c.residents_tenants} 人</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">车位使用情况</div>
            <div class="kpi-value">${c.parking_used} / ${c.parking_total}</div>
            <div class="kpi-meta">使用率 ${c.parking_rate}% · 空闲 ${Math.max(0, c.parking_total - c.parking_used)} 个</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">${esc(f.active_period)} 收费进度</div>
            <div class="kpi-value text-green">${f.period_rate}%</div>
            <div class="kpi-meta">累计待收 <strong class="text-red tabular">${fmtMoney(f.total_unpaid)}</strong>（${f.unpaid_count} 笔）</div>
          </div>
        </section>

        <section class="two-col">
          <div class="panel">
            <div class="panel-header">
              <h2 class="panel-title">楼栋入住与人口分布</h2>
              <button class="btn btn-ghost btn-sm" id="ov-goto-buildings">查看房态矩阵 →</button>
            </div>
            <div class="panel-body">${buildingBars}</div>
          </div>
          <div class="panel">
            <div class="panel-header">
              <h2 class="panel-title">近期动态</h2>
            </div>
            <div class="panel-body"><div class="mini-list">${logsHtml}</div></div>
          </div>
        </section>

        <section class="panel">
          <div class="panel-header">
            <h2 class="panel-title">最新物业 / 车位费台账</h2>
            <button class="btn btn-ghost btn-sm" id="ov-goto-bills">进入收费台账 →</button>
          </div>
          ${recentBillsHtml}
        </section>
      `;

      $("#ov-goto-buildings")?.addEventListener("click", () => switchView("buildings"));
      $("#ov-goto-bills")?.addEventListener("click", () => switchView("billing"));
    } catch (e) {
      toast(e.message, true);
    }
  }

  // ==================== 2. Buildings & Rooms (Matrix + Table) ====================

  async function renderBuildingsView() {
    const actions = [];
    if (canManageProp()) {
      actions.push(`<button class="btn btn-secondary" id="btn-import-area">导入建筑面积 (.xlsx)</button>`);
      actions.push(`<button class="btn btn-secondary" id="btn-add-building">+ 新增楼栋</button>`);
      actions.push(`<button class="btn btn-secondary" id="btn-batch-rooms">批量生成房间</button>`);
      actions.push(`<button class="btn btn-primary" id="btn-add-room">+ 新增房间</button>`);
    }
    $("#topbar-actions").innerHTML = actions.join("");
    $("#btn-import-area")?.addEventListener("click", () => openImportAreaModal());
    $("#btn-add-building")?.addEventListener("click", () => openBuildingModal());
    $("#btn-batch-rooms")?.addEventListener("click", () => openBatchRoomsModal());
    $("#btn-add-room")?.addEventListener("click", () => openRoomModal());

    try {
      state.buildings = await api("/api/buildings");
      if (!state.selectedBuildingId && state.buildings.length) {
        state.selectedBuildingId = state.buildings[0].id;
      } else if (state.selectedBuildingId && !state.buildings.some((b) => b.id === state.selectedBuildingId)) {
        state.selectedBuildingId = state.buildings[0]?.id || null;
      }
      await loadAndPaintBuildings();
    } catch (e) {
      toast(e.message, true);
    }
  }

  async function loadAndPaintBuildings() {
    const f = state.filters.rooms;
    const pg = state.pagination.rooms;
    const qs = new URLSearchParams();
    if (state.selectedBuildingId) qs.set("building_id", state.selectedBuildingId);
    if (f.status) qs.set("status", f.status);
    if (f.q) qs.set("q", f.q);
    if (state.roomViewMode === "matrix") {
      qs.set("page", "1");
      qs.set("page_size", "500");
    } else {
      qs.set("page", String(pg.page));
      qs.set("page_size", String(pg.page_size));
    }
    const resp = await api(`/api/rooms?${qs.toString()}`);
    state.rooms = resp.items;
    if (state.roomViewMode === "table") pg.page = resp.page;

    const activeBld = state.buildings.find((b) => b.id === state.selectedBuildingId);

    const tabsHtml = state.buildings.length
      ? state.buildings
          .map(
            (b) => `
            <button class="building-tab ${b.id === state.selectedBuildingId ? "active" : ""}" data-bid="${b.id}">
              <strong>${esc(b.name)}</strong>
              <span class="tabular">${b.room_count} 间 · 在住 ${b.resident_count} 人 · ¥${Number(b.property_fee_rate).toFixed(2)}/㎡</span>
            </button>`
          )
          .join("")
      : '<div style="color:var(--ink-muted)">尚未创建楼栋，请点击右上角「新增楼栋」或直接导入人员名册。</div>';

    let contentHtml = "";
    if (!state.rooms.length) {
      contentHtml = '<div class="empty-state">当前条件下暂无房间记录</div>';
    } else if (state.roomViewMode === "matrix") {
      // Group by unit_name -> floor descending
      const byUnit = new Map();
      for (const r of state.rooms) {
        if (!byUnit.has(r.unit_name)) byUnit.set(r.unit_name, new Map());
        const flMap = byUnit.get(r.unit_name);
        if (!flMap.has(r.floor)) flMap.set(r.floor, []);
        flMap.get(r.floor).push(r);
      }

      const unitRank = (u) => {
        const order = ["甲", "乙", "丙", "丁", "戊", "一", "二", "三", "四", "五", "1", "2", "3", "4", "5"];
        const idx = order.findIndex((ch) => u.startsWith(ch));
        return idx === -1 ? 99 : idx;
      };
      const sortedUnits = Array.from(byUnit.entries()).sort((a, b) => {
        const diff = unitRank(a[0]) - unitRank(b[0]);
        return diff !== 0 ? diff : a[0].localeCompare(b[0], "zh-CN");
      });

      const unitBlocks = [];
      for (const [unitName, flMap] of sortedUnits) {
        const floors = Array.from(flMap.keys()).sort((a, b) => b - a);
        const maxPerFloor = Math.max(...floors.map((fl) => flMap.get(fl).length));
        const rowsHtml = floors
          .map((fl) => {
            const tiles = flMap
              .get(fl)
              .map((rm) => {
                const stCls =
                  rm.status === "自住"
                    ? "st-occupied"
                    : rm.status === "出租"
                    ? "st-rented"
                    : rm.status === "装修"
                    ? "st-reno"
                    : "st-vacant";
                const namesTxt = rm.resident_names || "未登记住户";
                return `
                  <button class="room-tile ${stCls}" data-room-id="${rm.id}">
                    <div class="room-tile-top">
                      <span class="room-no">${esc(rm.room_no)}</span>
                      <span style="display:flex;align-items:center;gap:5px;flex-shrink:0">
                        ${rm.unpaid_bills > 0 ? '<span class="unpaid-dot" title="有未缴账单"></span>' : ""}
                        ${statusBadge(rm.status)}
                      </span>
                    </div>
                    <div class="room-tile-names" title="${esc(namesTxt)}">${esc(namesTxt)}</div>
                    <div class="room-tile-sub tabular" style="color:var(--ink-muted)">${esc(rm.usage_type)} · ${rm.area}㎡ · ${rm.resident_count}人</div>
                  </button>`;
              })
              .join("");
            return `<div class="floor-row"><div class="floor-label">${fl}F</div><div class="floor-rooms">${tiles}</div></div>`;
          })
          .join("");
        const wideCls = maxPerFloor >= 4 ? " unit-wide" : "";
        unitBlocks.push(`<div class="unit-section${wideCls}"><h3 class="unit-heading">${esc(unitName)}</h3>${rowsHtml}</div>`);
      }
      contentHtml = `<div class="panel-body"><div class="units-grid">${unitBlocks.join("")}</div></div>`;
    } else {
      contentHtml = `
        <div class="table-wrap"><table class="data-table">
          <thead><tr><th>楼栋</th><th>单元/用途</th><th>房号</th><th>楼层</th><th>用途</th><th>面积(㎡)</th><th>物业单价</th><th>房态</th><th>在住人员</th><th>操作</th></tr></thead>
          <tbody>
            ${state.rooms
              .map(
                (r) => `<tr>
                  <td>${esc(r.building_name)}</td>
                  <td>${esc(r.unit_name)}</td>
                  <td><strong>${esc(r.room_no)}</strong></td>
                  <td class="tabular">${r.floor}F</td>
                  <td>${esc(r.usage_type)}</td>
                  <td class="tabular">${r.area}</td>
                  <td class="tabular">¥${Number(r.effective_rate).toFixed(2)}</td>
                  <td>${statusBadge(r.status)}</td>
                  <td>${esc(r.resident_names || "—")}</td>
                  <td class="row-actions">
                    <button class="btn btn-ghost btn-xs" data-room-detail="${r.id}">详情</button>
                    ${canManageProp() ? `<button class="btn btn-ghost btn-xs" data-room-edit="${r.id}">编辑</button>` : ""}
                    ${canManageProp() ? `<button class="btn btn-danger btn-xs" data-room-del="${r.id}">删除</button>` : ""}
                  </td>
                </tr>`
              )
              .join("")}
          </tbody>
        </table></div>
        ${renderPaginationHtml(resp, "rooms")}`;
    }

    $("#view-container").innerHTML = `
      <div class="building-tabs">${tabsHtml}</div>

      <section class="panel">
        <div class="panel-header">
          <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap">
            <h2 class="panel-title">${activeBld ? `${esc(activeBld.name)} 房态总览` : "全部房间"}</h2>
            ${
              activeBld && canManageProp()
                ? `<button class="btn btn-ghost btn-xs" id="btn-edit-active-bld">编辑楼栋</button>`
                : ""
            }
            ${
              activeBld && isAdmin()
                ? `<button class="btn btn-danger btn-xs" id="btn-del-active-bld">删除楼栋</button>`
                : ""
            }
          </div>
          <div class="matrix-legend">
            <span><i class="legend-dot" style="background:#146c53"></i>自住</span>
            <span><i class="legend-dot" style="background:#1d5fa7"></i>出租</span>
            <span><i class="legend-dot" style="background:#b4690e"></i>装修</span>
            <span><i class="legend-dot" style="background:#9ca3af"></i>空置</span>
            <span><i class="unpaid-dot" style="vertical-align:middle;margin-right:4px"></i>有欠费</span>
            <div style="display:flex;gap:4px">
              <button class="btn btn-xs ${state.roomViewMode === "matrix" ? "btn-primary" : "btn-secondary"}" id="mode-matrix">房态矩阵</button>
              <button class="btn btn-xs ${state.roomViewMode === "table" ? "btn-primary" : "btn-secondary"}" id="mode-table">列表视图</button>
            </div>
          </div>
        </div>

        <div class="filter-bar">
          <input type="text" class="search-input" id="room-search" placeholder="搜索房号、单元或住户姓名..." value="${esc(f.q)}" />
          <select id="room-status-filter">
            <option value="">全部房态</option>
            ${["自住", "出租", "空置", "装修"].map((s) => `<option value="${s}" ${f.status === s ? "selected" : ""}>${s}</option>`).join("")}
          </select>
        </div>

        ${contentHtml}
      </section>
    `;

    if (state.roomViewMode === "table") {
      bindPagination("rooms", resp, state.pagination.rooms, loadAndPaintBuildings);
    }

    document.querySelectorAll(".building-tab").forEach((btn) =>
      btn.addEventListener("click", () => {
        state.selectedBuildingId = Number(btn.dataset.bid);
        state.pagination.rooms.page = 1;
        loadAndPaintBuildings();
      })
    );
    $("#mode-matrix")?.addEventListener("click", () => {
      state.roomViewMode = "matrix";
      loadAndPaintBuildings();
    });
    $("#mode-table")?.addEventListener("click", () => {
      state.roomViewMode = "table";
      state.pagination.rooms.page = 1;
      loadAndPaintBuildings();
    });
    $("#room-search")?.addEventListener("input", debounce((e) => {
      state.filters.rooms.q = e.target.value;
      state.pagination.rooms.page = 1;
      loadAndPaintBuildings();
    }, 240));
    $("#room-status-filter")?.addEventListener("change", (e) => {
      state.filters.rooms.status = e.target.value;
      state.pagination.rooms.page = 1;
      loadAndPaintBuildings();
    });
    $("#btn-edit-active-bld")?.addEventListener("click", () => openBuildingModal(activeBld));
    $("#btn-del-active-bld")?.addEventListener("click", async () => {
      if (!confirm(`确定删除楼栋「${activeBld.name}」吗？该楼栋下所有房间和住户也会一并删除！`)) return;
      try {
        await api(`/api/buildings/${activeBld.id}`, { method: "DELETE" });
        toast("楼栋已删除");
        state.selectedBuildingId = null;
        renderBuildingsView();
      } catch (e) {
        toast(e.message, true);
      }
    });

    document.querySelectorAll("[data-room-id],[data-room-detail]").forEach((el) =>
      el.addEventListener("click", () => openRoomDrawer(Number(el.dataset.roomId || el.dataset.roomDetail)))
    );
    document.querySelectorAll("[data-room-edit]").forEach((el) =>
      el.addEventListener("click", () => {
        const rm = state.rooms.find((x) => x.id === Number(el.dataset.roomEdit));
        if (rm) openRoomModal(rm);
      })
    );
    document.querySelectorAll("[data-room-del]").forEach((el) =>
      el.addEventListener("click", async () => {
        if (!confirm("确定删除该房间？关联住户记录也将被移除。")) return;
        try {
          await api(`/api/rooms/${el.dataset.roomDel}`, { method: "DELETE" });
          toast("房间已删除");
          loadAndPaintBuildings();
        } catch (e) {
          toast(e.message, true);
        }
      })
    );
  }

  async function openRoomDrawer(roomId) {
    try {
      const d = await api(`/api/rooms/${roomId}/detail`);
      const rm = d.room;
      const html = `
        <div class="detail-kv">
          <div><span>所属楼栋</span><strong>${esc(rm.building_name)} · ${esc(rm.unit_name)}</strong></div>
          <div><span>房态 / 用途</span>${statusBadge(rm.status)} ${esc(rm.usage_type)}</div>
          <div><span>建筑面积</span><strong class="tabular">${rm.area} ㎡</strong></div>
          <div><span>物业费单价</span><strong class="tabular">¥${Number(rm.effective_rate).toFixed(2)} /㎡·月</strong></div>
        </div>
        ${
          canManageProp()
            ? `<div style="display:flex;gap:8px">
                <button class="btn btn-secondary btn-sm" id="drw-edit-room">编辑房间资料</button>
                <button class="btn btn-primary btn-sm" id="drw-add-res">+ 登记住户</button>
              </div>`
            : ""
        }
        <div>
          <h4 style="margin:0 0 8px;font-size:13.5px">关联住户（${d.residents.length} 人）</h4>
          <div class="mini-list">
            ${
              d.residents.length
                ? d.residents
                    .map(
                      (r) => `<div class="mini-item">
                        <div>
                          <strong>${esc(r.name)}</strong> ${statusBadge(r.role_type)} ${statusBadge(r.status)}
                          <div style="display:flex;flex-wrap:wrap;gap:10px;margin-top:4px;color:var(--ink-muted)">
                            <span>手机：${sensitiveFieldHtml(r.id, "phone", r.phone, r.has_phone)}</span>
                            <span>证件：${sensitiveFieldHtml(r.id, "id_card", r.id_card, r.has_id_card)}</span>
                          </div>
                        </div>
                      </div>`
                    )
                    .join("")
                : '<div style="color:var(--ink-muted);font-size:13px">暂无住户登记</div>'
            }
          </div>
        </div>
        <div>
          <h4 style="margin:0 0 8px;font-size:13.5px">关联车位（${d.parkings.length} 个）</h4>
          <div class="mini-list">
            ${
              d.parkings.length
                ? d.parkings
                    .map(
                      (p) => `<div class="mini-item">
                        <div><strong>${esc(p.code)}</strong>（${esc(p.zone)} · ${esc(p.spot_type)}）</div>
                        <div>${plateTag(p.plate_number)}</div>
                      </div>`
                    )
                    .join("")
                : '<div style="color:var(--ink-muted);font-size:13px">暂无绑定车位</div>'
            }
          </div>
        </div>
        <div>
          <h4 style="margin:0 0 8px;font-size:13.5px">近期账单（${d.bills.length} 笔）</h4>
          <div class="mini-list">
            ${
              d.bills.length
                ? d.bills
                    .map(
                      (b) => `<div class="mini-item">
                        <div>
                          <div style="font-weight:500">${esc(b.period)} ${esc(b.bill_type)}</div>
                          <div class="tabular" style="font-size:12px;color:var(--ink-muted)">应收 ${fmtMoney(b.amount_due)} · 实收 ${fmtMoney(b.amount_paid)}</div>
                        </div>
                        <div style="display:flex;align-items:center;gap:6px">
                          ${statusBadge(b.status)}
                          ${
                            canManageFinance() && !["已缴", "作废"].includes(b.status)
                              ? `<button class="btn btn-primary btn-xs" data-drw-pay="${b.id}">收款</button>`
                              : ""
                          }
                        </div>
                      </div>`
                    )
                    .join("")
                : '<div style="color:var(--ink-muted);font-size:13px">暂无账单记录</div>'
            }
          </div>
        </div>
      `;
      openDrawer(`${rm.building_name} ${rm.unit_name} ${rm.room_no}`, html);
      $("#drw-edit-room")?.addEventListener("click", () => {
        closeDrawer();
        openRoomModal(rm);
      });
      $("#drw-add-res")?.addEventListener("click", () => {
        closeDrawer();
        openResidentModal(null, rm.id);
      });
      document.querySelectorAll("[data-drw-pay]").forEach((btn) =>
        btn.addEventListener("click", () => {
          const bill = d.bills.find((x) => x.id === Number(btn.dataset.drwPay));
          if (bill) openPayModal(bill, () => openRoomDrawer(roomId));
        })
      );
    } catch (e) {
      toast(e.message, true);
    }
  }

  function openBuildingModal(bld = null) {
    openModal(
      bld ? `编辑楼栋 · ${bld.name}` : "新增楼栋",
      `<form id="bld-form" class="form-grid">
        <div class="field"><label>楼栋名称 *</label><input name="name" type="text" required placeholder="如 1幢 / A座" value="${esc(bld?.name || "")}" /></div>
        <div class="field"><label>物业费标准（元/㎡/月）</label><input name="property_fee_rate" type="number" step="0.01" min="0" value="${esc(bld?.property_fee_rate ?? 2.2)}" /></div>
        <div class="field"><label>单元数</label><input name="units_count" type="number" min="1" max="20" value="${esc(bld?.units_count ?? 2)}" /></div>
        <div class="field"><label>总楼层</label><input name="floors_count" type="number" min="1" max="80" value="${esc(bld?.floors_count ?? 6)}" /></div>
        <div class="field full"><label>位置说明</label><input name="address" type="text" value="${esc(bld?.address || "")}" /></div>
        <div class="field full"><label>备注</label><textarea name="notes" rows="2">${esc(bld?.notes || "")}</textarea></div>
        <div class="form-actions full">
          <button type="button" class="btn btn-secondary" id="m-cancel">取消</button>
          <button type="submit" class="btn btn-primary">保存</button>
        </div>
      </form>`,
      (body) => {
        body.querySelector("#m-cancel").addEventListener("click", closeModal);
        body.querySelector("#bld-form").addEventListener("submit", async (e) => {
          e.preventDefault();
          const fd = new FormData(e.target);
          const payload = {
            name: fd.get("name"),
            units_count: Number(fd.get("units_count")),
            floors_count: Number(fd.get("floors_count")),
            property_fee_rate: Number(fd.get("property_fee_rate")),
            address: fd.get("address"),
            notes: fd.get("notes"),
          };
          try {
            if (bld) await api(`/api/buildings/${bld.id}`, { method: "PUT", body: JSON.stringify(payload) });
            else {
              const r = await api("/api/buildings", { method: "POST", body: JSON.stringify(payload) });
              state.selectedBuildingId = r.id;
            }
            closeModal();
            toast(bld ? "楼栋已更新" : "楼栋创建成功");
            renderBuildingsView();
          } catch (err) {
            toast(err.message, true);
          }
        });
      }
    );
  }

  function openRoomModal(rm = null) {
    if (!state.buildings.length) return toast("请先创建楼栋", true);
    const bOpts = state.buildings
      .map((b) => `<option value="${b.id}" ${(rm?.building_id || state.selectedBuildingId) === b.id ? "selected" : ""}>${esc(b.name)}</option>`)
      .join("");
    openModal(
      rm ? `编辑房间 · ${rm.room_no}` : "新增房间",
      `<form id="room-form" class="form-grid">
        <div class="field"><label>所属楼栋 *</label><select name="building_id">${bOpts}</select></div>
        <div class="field"><label>单元 / 用途 *</label><input name="unit_name" type="text" required placeholder="如 甲单元 / 商铺" value="${esc(rm?.unit_name || "甲单元")}" /></div>
        <div class="field"><label>房号 *</label><input name="room_no" type="text" required placeholder="如 201室" value="${esc(rm?.room_no || "")}" /></div>
        <div class="field"><label>所在楼层</label><input name="floor" type="number" value="${esc(rm?.floor ?? 1)}" /></div>
        <div class="field"><label>用途类型</label>
          <select name="usage_type">${["住宅", "商铺", "车库", "办公"].map((u) => `<option ${rm?.usage_type === u ? "selected" : ""}>${u}</option>`).join("")}</select>
        </div>
        <div class="field"><label>房态</label>
          <select name="status">${["自住", "出租", "空置", "装修"].map((s) => `<option ${rm?.status === s ? "selected" : ""}>${s}</option>`).join("")}</select>
        </div>
        <div class="field"><label>建筑面积（㎡）</label><input name="area" type="number" step="0.01" min="0" value="${esc(rm?.area ?? 95)}" /></div>
        <div class="field"><label>自定义物业单价（留空沿用楼栋）</label><input name="property_fee_rate" type="number" step="0.01" min="0" value="${esc(rm?.property_fee_rate ?? "")}" /></div>
        <div class="field full"><label>备注</label><textarea name="notes" rows="2">${esc(rm?.notes || "")}</textarea></div>
        <div class="form-actions full">
          <button type="button" class="btn btn-secondary" id="m-cancel">取消</button>
          <button type="submit" class="btn btn-primary">保存</button>
        </div>
      </form>`,
      (body) => {
        body.querySelector("#m-cancel").addEventListener("click", closeModal);
        body.querySelector("#room-form").addEventListener("submit", async (e) => {
          e.preventDefault();
          const fd = new FormData(e.target);
          const rateRaw = String(fd.get("property_fee_rate") || "").trim();
          const payload = {
            building_id: Number(fd.get("building_id")),
            unit_name: fd.get("unit_name"),
            room_no: fd.get("room_no"),
            floor: Number(fd.get("floor")),
            usage_type: fd.get("usage_type"),
            status: fd.get("status"),
            area: Number(fd.get("area")),
            property_fee_rate: rateRaw ? Number(rateRaw) : null,
            notes: fd.get("notes"),
          };
          try {
            if (rm) await api(`/api/rooms/${rm.id}`, { method: "PUT", body: JSON.stringify(payload) });
            else await api("/api/rooms", { method: "POST", body: JSON.stringify(payload) });
            closeModal();
            toast(rm ? "房间已更新" : "房间创建成功");
            loadAndPaintBuildings();
          } catch (err) {
            toast(err.message, true);
          }
        });
      }
    );
  }

  function openBatchRoomsModal() {
    if (!state.buildings.length) return toast("请先创建楼栋", true);
    const bOpts = state.buildings
      .map((b) => `<option value="${b.id}" ${state.selectedBuildingId === b.id ? "selected" : ""}>${esc(b.name)}</option>`)
      .join("");
    openModal(
      "批量生成楼层房间",
      `<form id="batch-room-form" class="form-grid">
        <div class="field"><label>所属楼栋 *</label><select name="building_id">${bOpts}</select></div>
        <div class="field"><label>单元名称 *</label><input name="unit_name" type="text" required value="甲单元" /></div>
        <div class="field"><label>起始楼层</label><input name="floor_start" type="number" min="1" value="1" /></div>
        <div class="field"><label>结束楼层</label><input name="floor_end" type="number" min="1" value="6" /></div>
        <div class="field"><label>每层户数</label><input name="rooms_per_floor" type="number" min="1" max="20" value="2" /></div>
        <div class="field"><label>默认建筑面积（㎡）</label><input name="default_area" type="number" step="0.1" value="98.5" /></div>
        <div class="form-actions full">
          <button type="button" class="btn btn-secondary" id="m-cancel">取消</button>
          <button type="submit" class="btn btn-primary">一键生成</button>
        </div>
      </form>`,
      (body) => {
        body.querySelector("#m-cancel").addEventListener("click", closeModal);
        body.querySelector("#batch-room-form").addEventListener("submit", async (e) => {
          e.preventDefault();
          const fd = new FormData(e.target);
          try {
            const r = await api("/api/rooms/batch", {
              method: "POST",
              body: JSON.stringify({
                building_id: Number(fd.get("building_id")),
                unit_name: fd.get("unit_name"),
                floor_start: Number(fd.get("floor_start")),
                floor_end: Number(fd.get("floor_end")),
                rooms_per_floor: Number(fd.get("rooms_per_floor")),
                default_area: Number(fd.get("default_area")),
                usage_type: "住宅",
              }),
            });
            closeModal();
            toast(`已批量生成 ${r.created} 间房（已存在的房号自动跳过）`);
            renderBuildingsView();
          } catch (err) {
            toast(err.message, true);
          }
        });
      }
    );
  }

  function openImportAreaModal() {
    openModal(
      "批量导入建筑面积（仅更新面积）",
      `<form id="import-area-form" class="form-stack">
        <div style="padding:12px 14px;background:#f8f7f3;border:1px solid var(--border-hairline);border-radius:8px;font-size:12.5px;color:var(--ink-secondary)">
          <strong>严格只改建筑面积：</strong>按表头 <code>楼栋 / 单元 / 用途 / 房号 / 面积 / ㎡</code> 匹配已有房间并仅更新面积，
          表内如有 <code>姓名（待核）</code> 等其他列会被自动忽略，<strong>不会改动任何住户、房态或账单数据</strong>。
        </div>
        <div class="field">
          <label>选择 Excel 文件（仅支持 .xlsx）*</label>
          <input type="file" name="file" accept=".xlsx" required />
        </div>
        <label style="display:flex;align-items:center;gap:8px;cursor:pointer;font-size:13px">
          <input type="checkbox" name="create_missing" style="width:auto" />
          <span>若系统中暂无对应房号，自动新建空置房间并写入面积（不导入人员）</span>
        </label>
        <div id="import-area-result" class="hidden"></div>
        <div class="form-actions" style="justify-content:space-between">
          <button type="button" class="btn btn-ghost btn-sm" id="btn-dl-area-tpl">下载面积导入模板</button>
          <div style="display:flex;gap:8px">
            <button type="button" class="btn btn-secondary" id="m-cancel">关闭</button>
            <button type="submit" class="btn btn-primary" id="import-area-submit">开始导入</button>
          </div>
        </div>
      </form>`,
      (body) => {
        body.querySelector("#m-cancel").addEventListener("click", closeModal);
        body.querySelector("#btn-dl-area-tpl").addEventListener("click", () => downloadExport("/api/rooms/area-template"));
        body.querySelector("#import-area-form").addEventListener("submit", async (e) => {
          e.preventDefault();
          const btn = body.querySelector("#import-area-submit");
          btn.disabled = true;
          btn.textContent = "正在更新面积...";
          try {
            const formEl = e.target;
            const fd = new FormData();
            fd.append("file", formEl.querySelector('input[name="file"]').files[0]);
            fd.append("create_missing", formEl.querySelector('input[name="create_missing"]').checked ? "true" : "false");
            const res = await api("/api/rooms/import-area", { method: "POST", body: fd });
            const box = body.querySelector("#import-area-result");
            box.classList.remove("hidden");
            box.innerHTML = `
              <div style="padding:12px 14px;background:var(--accent-soft);border-radius:8px;font-size:13px;color:var(--ink-primary)">
                <strong>面积导入完成！</strong><br/>
                更新面积 <b>${res.rooms_updated}</b> 间 · 面积无变化 <b>${res.rooms_unchanged}</b> 间 ·
                新建房间 <b>${res.rooms_created}</b> 间 · 未匹配房号 <b>${res.not_found_rows}</b> 行（跳过 ${res.skipped_rows} 行）
                ${
                  res.not_found_list?.length
                    ? `<div style="margin-top:6px;font-size:12px;color:var(--warn)">未匹配房号（前${res.not_found_list.length}条）：${res.not_found_list.map(esc).join("、")}</div>`
                    : ""
                }
                ${
                  res.warnings?.length
                    ? `<div style="margin-top:6px;font-size:12px;color:var(--warn)">${res.warnings.map(esc).join("<br/>")}</div>`
                    : ""
                }
              </div>`;
            toast(`已更新 ${res.rooms_updated} 间房的建筑面积`);
            renderBuildingsView();
          } catch (err) {
            toast(err.message, true);
          } finally {
            btn.disabled = false;
            btn.textContent = "开始导入";
          }
        });
      }
    );
  }

  // ==================== 3. Residents & Excel Import/Export ====================

  async function renderResidentsView() {
    const actions = [
      `<button class="btn btn-secondary" id="btn-dl-tpl">下载模板</button>`,
      `<button class="btn btn-secondary" id="btn-export-res">导出 Excel</button>`,
    ];
    if (canManageProp()) {
      actions.push(`<button class="btn btn-secondary" id="btn-import-res">导入名册 (.xlsx)</button>`);
      actions.push(`<button class="btn btn-primary" id="btn-add-res">+ 登记住户</button>`);
    }
    $("#topbar-actions").innerHTML = actions.join("");

    $("#btn-dl-tpl")?.addEventListener("click", () => downloadExport("/api/residents/template"));
    $("#btn-export-res")?.addEventListener("click", () => {
      const qs = residentFilterParams(false);
      downloadExport(`/api/residents/export?${qs.toString()}`);
    });
    $("#btn-import-res")?.addEventListener("click", () => openImportModal());
    $("#btn-add-res")?.addEventListener("click", () => openResidentModal());

    try {
      state.buildings = await api("/api/buildings");
      await loadAndPaintResidents();
    } catch (e) {
      toast(e.message, true);
    }
  }

  function residentFilterParams(withPagination = true) {
    const f = state.filters.residents;
    const pg = state.pagination.residents;
    const qs = new URLSearchParams();
    if (f.building_id) qs.set("building_id", f.building_id);
    if (f.role_type) qs.set("role_type", f.role_type);
    if (f.status) qs.set("status", f.status);
    if (f.q) qs.set("q", f.q);
    if (withPagination) {
      qs.set("page", String(pg.page));
      qs.set("page_size", String(pg.page_size));
    }
    return qs;
  }

  async function loadAndPaintResidents() {
    const f = state.filters.residents;
    const pg = state.pagination.residents;
    const resp = await api(`/api/residents?${residentFilterParams(true).toString()}`);
    const rows = resp.items;
    pg.page = resp.page;
    const startIdx = (resp.page - 1) * resp.page_size;

    const bOpts = state.buildings
      .map((b) => `<option value="${b.id}" ${String(f.building_id) === String(b.id) ? "selected" : ""}>${esc(b.name)}</option>`)
      .join("");

    const tbody = rows.length
      ? rows
          .map(
            (r, idx) => `<tr>
              <td class="tabular" style="color:var(--ink-muted)">${startIdx + idx + 1}</td>
              <td>${esc(r.building_name)}</td>
              <td>${esc(r.unit_name)}</td>
              <td><strong>${esc(r.room_no)}</strong></td>
              <td><strong>${esc(r.name)}</strong></td>
              <td>${statusBadge(r.role_type)}</td>
              <td>${sensitiveFieldHtml(r.id, "id_card", r.id_card, r.has_id_card)}</td>
              <td>${sensitiveFieldHtml(r.id, "phone", r.phone, r.has_phone)}</td>
              <td>${statusBadge(r.status)}</td>
              <td class="row-actions">
                ${canManageProp() ? `<button class="btn btn-ghost btn-xs" data-res-edit="${r.id}">编辑</button>` : ""}
                ${canManageProp() ? `<button class="btn btn-danger btn-xs" data-res-del="${r.id}">删除</button>` : ""}
                ${!canManageProp() ? '<span style="color:var(--ink-muted);font-size:12px">只读</span>' : ""}
              </td>
            </tr>`
          )
          .join("")
      : '<tr><td colspan="10"><div class="empty-state">未查询到匹配的住户记录</div></td></tr>';

    $("#view-container").innerHTML = `
      <section class="panel">
        <div class="filter-bar">
          <input type="text" class="search-input" id="res-q" placeholder="搜索姓名、房号、手机号、证件号..." value="${esc(f.q)}" />
          <select id="res-bld"><option value="">全部楼栋</option>${bOpts}</select>
          <select id="res-role">
            <option value="">全部身份</option>
            ${["业主", "家属", "租户", "其他"].map((t) => `<option value="${t}" ${f.role_type === t ? "selected" : ""}>${t}</option>`).join("")}
          </select>
          <select id="res-status">
            <option value="">全部状态</option>
            ${["在住", "已搬离"].map((s) => `<option value="${s}" ${f.status === s ? "selected" : ""}>${s}</option>`).join("")}
          </select>
          <span style="margin-left:auto;font-size:12.5px;color:var(--ink-muted)">共 <strong class="tabular">${resp.total}</strong> 条记录</span>
        </div>

        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr><th>序号</th><th>楼栋</th><th>单元 / 用途</th><th>房号</th><th>姓名</th><th>身份</th><th>证件号码</th><th>手机号码</th><th>状态</th><th>操作</th></tr>
            </thead>
            <tbody>${tbody}</tbody>
          </table>
        </div>
        ${renderPaginationHtml(resp, "residents")}
      </section>
    `;

    bindPagination("residents", resp, state.pagination.residents, loadAndPaintResidents);

    $("#res-q").addEventListener("input", debounce((e) => {
      state.filters.residents.q = e.target.value;
      state.pagination.residents.page = 1;
      loadAndPaintResidents();
    }, 240));
    $("#res-bld").addEventListener("change", (e) => {
      state.filters.residents.building_id = e.target.value;
      state.pagination.residents.page = 1;
      loadAndPaintResidents();
    });
    $("#res-role").addEventListener("change", (e) => {
      state.filters.residents.role_type = e.target.value;
      state.pagination.residents.page = 1;
      loadAndPaintResidents();
    });
    $("#res-status").addEventListener("change", (e) => {
      state.filters.residents.status = e.target.value;
      state.pagination.residents.page = 1;
      loadAndPaintResidents();
    });

    document.querySelectorAll("[data-res-edit]").forEach((btn) =>
      btn.addEventListener("click", () => {
        const rec = rows.find((x) => x.id === Number(btn.dataset.resEdit));
        if (rec) openResidentModal(rec);
      })
    );
    document.querySelectorAll("[data-res-del]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        if (!confirm("确定删除该住户记录吗？")) return;
        try {
          await api(`/api/residents/${btn.dataset.resDel}`, { method: "DELETE" });
          toast("已删除住户");
          loadAndPaintResidents();
        } catch (err) {
          toast(err.message, true);
        }
      })
    );
  }

  async function openResidentModal(rec = null, presetRoomId = null) {
    const roomsResp = await api("/api/rooms?page=1&page_size=500");
    const allRooms = roomsResp.items || [];
    if (!allRooms.length) return toast("请先创建楼栋和房间，或直接导入 Excel 名册", true);
    const targetRoomId = rec?.room_id || presetRoomId || allRooms[0].id;
    const rOpts = allRooms
      .map(
        (r) => `<option value="${r.id}" ${r.id === targetRoomId ? "selected" : ""}>${esc(r.building_name)} · ${esc(r.unit_name)} · ${esc(r.room_no)}</option>`
      )
      .join("");

    openModal(
      rec ? `编辑住户 · ${rec.name}` : "登记住户 / 业主",
      `<form id="res-form" class="form-grid">
        <div class="field full"><label>关联房间 *</label><select name="room_id">${rOpts}</select></div>
        <div class="field"><label>姓名 *</label><input name="name" type="text" required value="${esc(rec?.name || "")}" /></div>
        <div class="field"><label>人员身份</label>
          <select name="role_type">${["业主", "家属", "租户", "其他"].map((t) => `<option ${rec?.role_type === t ? "selected" : ""}>${t}</option>`).join("")}</select>
        </div>
        <div class="field"><label>手机号码</label><input name="phone" type="text" value="${esc(rec?.phone || "")}" placeholder="11 位手机号" /></div>
        <div class="field"><label>证件号码</label><input name="id_card" type="text" value="${esc(rec?.id_card || "")}" placeholder="身份证号" /></div>
        <div class="field"><label>居住状态</label>
          <select name="status">${["在住", "已搬离"].map((s) => `<option ${rec?.status === s ? "selected" : ""}>${s}</option>`).join("")}</select>
        </div>
        <div class="field"><label>入住日期</label><input name="move_in_date" type="date" value="${esc(rec?.move_in_date || "")}" /></div>
        <div class="field full"><label>备注</label><textarea name="notes" rows="2">${esc(rec?.notes || "")}</textarea></div>
        <div class="form-actions full">
          <button type="button" class="btn btn-secondary" id="m-cancel">取消</button>
          <button type="submit" class="btn btn-primary">保存</button>
        </div>
      </form>`,
      (body) => {
        body.querySelector("#m-cancel").addEventListener("click", closeModal);
        body.querySelector("#res-form").addEventListener("submit", async (e) => {
          e.preventDefault();
          const fd = new FormData(e.target);
          const payload = {
            room_id: Number(fd.get("room_id")),
            name: fd.get("name"),
            role_type: fd.get("role_type"),
            phone: fd.get("phone"),
            id_card: fd.get("id_card"),
            status: fd.get("status"),
            move_in_date: fd.get("move_in_date"),
            notes: fd.get("notes"),
          };
          try {
            if (rec) await api(`/api/residents/${rec.id}`, { method: "PUT", body: JSON.stringify(payload) });
            else await api("/api/residents", { method: "POST", body: JSON.stringify(payload) });
            closeModal();
            toast(rec ? "住户资料已更新" : "住户登记成功");
            if (state.view === "residents") loadAndPaintResidents();
            else renderBuildingsView();
          } catch (err) {
            toast(err.message, true);
          }
        });
      }
    );
  }

  function openImportModal() {
    openModal(
      "导入人员 / 业主名册（Excel .xlsx）",
      `<form id="import-form" class="form-stack">
        <div style="padding:12px 14px;background:#f8f7f3;border:1px solid var(--border-hairline);border-radius:8px;font-size:12.5px;color:var(--ink-secondary)">
          <strong>智能表头识别：</strong>原生兼容 <code>序号 / 楼栋 / 单元 / 用途 / 房号 / 姓名 / 证件号码 / 手机号码</code>，
          同时自动识别综合版名册中的 <code>建筑面积 / 人员类型 / 车位号 / 车牌号 / 备注</code>；缺失的楼栋和房间会自动补建，已有住户自动去重更新。
        </div>
        <div class="field">
          <label>选择 Excel 文件（仅支持 .xlsx）*</label>
          <input type="file" name="file" accept=".xlsx" required />
        </div>
        <div class="field">
          <label>表格未标明身份时的默认人员类型</label>
          <select name="default_role">
            <option value="业主">业主</option>
            <option value="家属">家属</option>
            <option value="租户">租户</option>
            <option value="其他">其他</option>
          </select>
        </div>
        <div id="import-result" class="hidden"></div>
        <div class="form-actions">
          <button type="button" class="btn btn-secondary" id="m-cancel">关闭</button>
          <button type="submit" class="btn btn-primary" id="import-submit">开始导入</button>
        </div>
      </form>`,
      (body) => {
        body.querySelector("#m-cancel").addEventListener("click", closeModal);
        body.querySelector("#import-form").addEventListener("submit", async (e) => {
          e.preventDefault();
          const btn = body.querySelector("#import-submit");
          btn.disabled = true;
          btn.textContent = "正在解析导入...";
          try {
            const fd = new FormData(e.target);
            const res = await api("/api/residents/import", { method: "POST", body: fd });
            const box = body.querySelector("#import-result");
            box.classList.remove("hidden");
            box.innerHTML = `
              <div style="padding:12px 14px;background:var(--accent-soft);border-radius:8px;font-size:13px;color:var(--ink-primary)">
                <strong>导入完成！</strong><br/>
                新增楼栋 <b>${res.buildings_created}</b> 栋 · 新增房间 <b>${res.rooms_created}</b> 间 ·
                新增住户 <b>${res.residents_created}</b> 人 · 更新 <b>${res.residents_updated}</b> 人 ·
                新增车位 <b>${res.parking_created}</b> 个（跳过 ${res.skipped_rows} 行）
                ${
                  res.warnings?.length
                    ? `<div style="margin-top:6px;font-size:12px;color:var(--warn)">${res.warnings.map(esc).join("<br/>")}</div>`
                    : ""
                }
              </div>`;
            toast(`成功导入 ${res.residents_created} 条住户，更新 ${res.residents_updated} 条`);
            renderResidentsView();
          } catch (err) {
            toast(err.message, true);
          } finally {
            btn.disabled = false;
            btn.textContent = "开始导入";
          }
        });
      }
    );
  }

  // ==================== 4. Parking Management ====================

  async function renderParkingView() {
    const actions = [`<button class="btn btn-secondary" id="btn-export-park">导出车位台账</button>`];
    if (canManageProp()) {
      actions.push(`<button class="btn btn-primary" id="btn-add-park">+ 新增车位</button>`);
    }
    $("#topbar-actions").innerHTML = actions.join("");
    $("#btn-export-park")?.addEventListener("click", () => {
      const qs = parkingFilterParams(false);
      downloadExport(`/api/parking/export?${qs.toString()}`);
    });
    $("#btn-add-park")?.addEventListener("click", () => openParkingModal());

    await loadAndPaintParking();
  }

  function parkingFilterParams(withPagination = true) {
    const f = state.filters.parking;
    const pg = state.pagination.parking;
    const qs = new URLSearchParams();
    if (f.zone) qs.set("zone", f.zone);
    if (f.status) qs.set("status", f.status);
    if (f.q) qs.set("q", f.q);
    if (withPagination) {
      qs.set("page", String(pg.page));
      qs.set("page_size", String(pg.page_size));
    }
    return qs;
  }

  async function loadAndPaintParking() {
    const f = state.filters.parking;
    const pg = state.pagination.parking;
    const resp = await api(`/api/parking?${parkingFilterParams(true).toString()}`);
    const rows = resp.items;
    pg.page = resp.page;
    const sm = resp.summary || { total: rows.length, used: 0, free: 0, monthly_rev: 0 };

    const zones = Array.from(new Set(["地下一层", "地下二层", "地面东区", "地面西区", ...(resp.zones || [])]));

    const tbody = rows.length
      ? rows
          .map(
            (p) => `<tr>
              <td><strong>${esc(p.code)}</strong></td>
              <td>${esc(p.zone)}</td>
              <td>${esc(p.spot_type)}</td>
              <td>${statusBadge(p.status)}</td>
              <td>${esc(p.room_label || "—")}</td>
              <td>${esc(p.resident_name || "—")}</td>
              <td>${plateTag(p.plate_number)}</td>
              <td class="tabular">${fmtMoney(p.monthly_fee)}/月</td>
              <td class="tabular">${esc(p.expire_date || "—")}</td>
              <td class="row-actions">
                ${canManageProp() ? `<button class="btn btn-ghost btn-xs" data-p-edit="${p.id}">编辑</button>` : ""}
                ${canManageProp() ? `<button class="btn btn-danger btn-xs" data-p-del="${p.id}">删除</button>` : ""}
                ${!canManageProp() ? '<span style="color:var(--ink-muted);font-size:12px">只读</span>' : ""}
              </td>
            </tr>`
          )
          .join("")
      : '<tr><td colspan="10"><div class="empty-state">暂无车位记录</div></td></tr>';

    $("#view-container").innerHTML = `
      <div class="summary-strip">
        <div class="summary-box"><span>筛选车位总数</span><strong class="tabular">${sm.total} 个</strong></div>
        <div class="summary-box"><span>已绑定 / 已出租</span><strong class="text-green tabular">${sm.used} 个</strong></div>
        <div class="summary-box"><span>空闲可用</span><strong class="tabular">${sm.free} 个</strong></div>
        <div class="summary-box"><span>月度车位费应收</span><strong class="tabular">${fmtMoney(sm.monthly_rev)}</strong></div>
      </div>

      <section class="panel">
        <div class="filter-bar">
          <input type="text" class="search-input" id="park-q" placeholder="搜索车位号、车牌号、房号或车主..." value="${esc(f.q)}" />
          <select id="park-zone">
            <option value="">全部区域</option>
            ${zones.map((z) => `<option value="${esc(z)}" ${f.zone === z ? "selected" : ""}>${esc(z)}</option>`).join("")}
          </select>
          <select id="park-status">
            <option value="">全部状态</option>
            ${["已绑定", "已出租", "空闲", "维修"].map((s) => `<option value="${s}" ${f.status === s ? "selected" : ""}>${s}</option>`).join("")}
          </select>
        </div>
        <div class="table-wrap">
          <table class="data-table">
            <thead><tr><th>车位编号</th><th>区域</th><th>类型</th><th>状态</th><th>绑定房号</th><th>使用人</th><th>车牌号</th><th>月费标准</th><th>到期日</th><th>操作</th></tr></thead>
            <tbody>${tbody}</tbody>
          </table>
        </div>
        ${renderPaginationHtml(resp, "parking")}
      </section>
    `;

    bindPagination("parking", resp, state.pagination.parking, loadAndPaintParking);

    $("#park-q").addEventListener("input", debounce((e) => {
      state.filters.parking.q = e.target.value;
      state.pagination.parking.page = 1;
      loadAndPaintParking();
    }, 240));
    $("#park-zone").addEventListener("change", (e) => {
      state.filters.parking.zone = e.target.value;
      state.pagination.parking.page = 1;
      loadAndPaintParking();
    });
    $("#park-status").addEventListener("change", (e) => {
      state.filters.parking.status = e.target.value;
      state.pagination.parking.page = 1;
      loadAndPaintParking();
    });

    document.querySelectorAll("[data-p-edit]").forEach((btn) =>
      btn.addEventListener("click", () => {
        const rec = rows.find((x) => x.id === Number(btn.dataset.pEdit));
        if (rec) openParkingModal(rec);
      })
    );
    document.querySelectorAll("[data-p-del]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        if (!confirm("确定删除该车位吗？")) return;
        try {
          await api(`/api/parking/${btn.dataset.pDel}`, { method: "DELETE" });
          toast("车位已删除");
          loadAndPaintParking();
        } catch (err) {
          toast(err.message, true);
        }
      })
    );
  }

  async function openParkingModal(rec = null) {
    const [roomsResp, resResp] = await Promise.all([
      api("/api/rooms?page=1&page_size=500"),
      api("/api/residents?page=1&page_size=500"),
    ]);
    const allRooms = roomsResp.items || [];
    const allRes = resResp.items || [];
    const rOpts = [
      `<option value="">— 不绑定房间 —</option>`,
      ...allRooms.map(
        (r) => `<option value="${r.id}" ${rec?.room_id === r.id ? "selected" : ""}>${esc(r.building_name)} · ${esc(r.unit_name)} · ${esc(r.room_no)}</option>`
      ),
    ].join("");
    const resOpts = [
      `<option value="">— 不绑定使用人 —</option>`,
      ...allRes.map(
        (r) => `<option value="${r.id}" ${rec?.resident_id === r.id ? "selected" : ""}>${esc(r.name)}（${esc(r.building_name)} ${esc(r.room_no)}）</option>`
      ),
    ].join("");

    openModal(
      rec ? `编辑车位 · ${rec.code}` : "新增车位",
      `<form id="park-form" class="form-grid">
        <div class="field"><label>车位编号 *</label><input name="code" type="text" required placeholder="如 B1-A05" value="${esc(rec?.code || "")}" /></div>
        <div class="field"><label>所属区域</label><input name="zone" type="text" value="${esc(rec?.zone || "地下一层")}" /></div>
        <div class="field"><label>车位类型</label>
          <select name="spot_type">${["产权车位", "月租车位", "子母车位", "临停车位"].map((t) => `<option ${rec?.spot_type === t ? "selected" : ""}>${t}</option>`).join("")}</select>
        </div>
        <div class="field"><label>当前状态</label>
          <select name="status">${["空闲", "已绑定", "已出租", "维修"].map((s) => `<option ${rec?.status === s ? "selected" : ""}>${s}</option>`).join("")}</select>
        </div>
        <div class="field"><label>车牌号码</label><input name="plate_number" type="text" placeholder="如 浙A·D12880" value="${esc(rec?.plate_number || "")}" /></div>
        <div class="field"><label>月费 / 管理费（元）</label><input name="monthly_fee" type="number" step="0.01" min="0" value="${esc(rec?.monthly_fee ?? 300)}" /></div>
        <div class="field"><label>绑定房间</label><select name="room_id">${rOpts}</select></div>
        <div class="field"><label>绑定使用人</label><select name="resident_id">${resOpts}</select></div>
        <div class="field"><label>租期到期日</label><input name="expire_date" type="date" value="${esc(rec?.expire_date || "")}" /></div>
        <div class="field full"><label>备注</label><textarea name="notes" rows="2">${esc(rec?.notes || "")}</textarea></div>
        <div class="form-actions full">
          <button type="button" class="btn btn-secondary" id="m-cancel">取消</button>
          <button type="submit" class="btn btn-primary">保存</button>
        </div>
      </form>`,
      (body) => {
        body.querySelector("#m-cancel").addEventListener("click", closeModal);
        body.querySelector("#park-form").addEventListener("submit", async (e) => {
          e.preventDefault();
          const fd = new FormData(e.target);
          const payload = {
            code: fd.get("code"),
            zone: fd.get("zone"),
            spot_type: fd.get("spot_type"),
            status: fd.get("status"),
            room_id: fd.get("room_id") ? Number(fd.get("room_id")) : null,
            resident_id: fd.get("resident_id") ? Number(fd.get("resident_id")) : null,
            plate_number: fd.get("plate_number"),
            monthly_fee: Number(fd.get("monthly_fee")),
            expire_date: fd.get("expire_date"),
            notes: fd.get("notes"),
          };
          try {
            if (rec) await api(`/api/parking/${rec.id}`, { method: "PUT", body: JSON.stringify(payload) });
            else await api("/api/parking", { method: "POST", body: JSON.stringify(payload) });
            closeModal();
            toast(rec ? "车位已更新" : "车位创建成功");
            loadAndPaintParking();
          } catch (err) {
            toast(err.message, true);
          }
        });
      }
    );
  }

  // ==================== 5. Billing Ledger (Property & Parking Fees) ====================

  async function renderBillingView() {
    const actions = [`<button class="btn btn-secondary" id="btn-export-bills">导出财务台账</button>`];
    if (canManageFinance()) {
      actions.push(`<button class="btn btn-secondary" id="btn-add-bill">+ 手工开单</button>`);
      actions.push(`<button class="btn btn-primary" id="btn-gen-bills">按月批量生成账单</button>`);
    }
    $("#topbar-actions").innerHTML = actions.join("");
    $("#btn-export-bills")?.addEventListener("click", () => {
      downloadExport(`/api/bills/export?${billFilterParams(false).toString()}`);
    });
    $("#btn-add-bill")?.addEventListener("click", () => openAddBillModal());
    $("#btn-gen-bills")?.addEventListener("click", () => openGenerateBillsModal());

    await loadAndPaintBills();
  }

  function billFilterParams(withPagination = true) {
    const f = state.filters.bills;
    const pg = state.pagination.bills;
    const qs = new URLSearchParams();
    if (f.period) qs.set("period", f.period);
    if (f.bill_type) qs.set("bill_type", f.bill_type);
    if (f.status) qs.set("status", f.status);
    if (f.q) qs.set("q", f.q);
    if (withPagination) {
      qs.set("page", String(pg.page));
      qs.set("page_size", String(pg.page_size));
    }
    return qs;
  }

  async function loadAndPaintBills() {
    const f = state.filters.bills;
    const pg = state.pagination.bills;
    const data = await api(`/api/bills?${billFilterParams(true).toString()}`);
    const s = data.summary;
    const rows = data.items;
    pg.page = data.page;

    const pOpts = data.periods
      .map((p) => `<option value="${esc(p)}" ${f.period === p ? "selected" : ""}>${esc(p)}</option>`)
      .join("");

    const tbody = rows.length
      ? rows
          .map((b) => {
            const target = [b.room_label, b.parking_code].filter(Boolean).join(" / ") || "—";
            const unpaid = b.status === "作废" ? 0 : Math.max(0, b.amount_due - b.amount_paid);
            return `<tr>
              <td class="mono">${esc(b.bill_no)}</td>
              <td class="tabular">${esc(b.period)}</td>
              <td>${esc(b.bill_type)}</td>
              <td>${esc(target)}</td>
              <td>${esc(b.payer_name || "—")}</td>
              <td class="tabular">${fmtMoney(b.amount_due)}</td>
              <td class="tabular text-green">${fmtMoney(b.amount_paid)}</td>
              <td class="tabular ${unpaid > 0 ? "text-red" : ""}">${fmtMoney(unpaid)}</td>
              <td>${statusBadge(b.status)}</td>
              <td class="row-actions">
                ${
                  canManageFinance() && !["已缴", "作废"].includes(b.status)
                    ? `<button class="btn btn-primary btn-xs" data-bill-pay="${b.id}">收款</button>`
                    : ""
                }
                ${
                  b.amount_paid > 0
                    ? `<button class="btn btn-secondary btn-xs" data-bill-receipt="${b.id}">收据</button>`
                    : ""
                }
                ${
                  canManageFinance() && b.status !== "作废" && b.amount_paid === 0
                    ? `<button class="btn btn-danger btn-xs" data-bill-void="${b.id}">作废</button>`
                    : ""
                }
              </td>
            </tr>`;
          })
          .join("")
      : '<tr><td colspan="10"><div class="empty-state">暂无账单记录</div></td></tr>';

    $("#view-container").innerHTML = `
      <div class="summary-strip">
        <div class="summary-box"><span>应收总额（${s.count} 笔）</span><strong class="tabular">${fmtMoney(s.total_due)}</strong></div>
        <div class="summary-box"><span>实收总额</span><strong class="text-green tabular">${fmtMoney(s.total_paid)}</strong></div>
        <div class="summary-box"><span>当前欠费</span><strong class="text-red tabular">${fmtMoney(s.total_unpaid)}</strong></div>
        <div class="summary-box"><span>综合收缴率</span><strong class="tabular">${s.rate}%</strong></div>
      </div>

      <section class="panel">
        <div class="filter-bar">
          <input type="text" class="search-input" id="bill-q" placeholder="搜索账单号、缴费人、房号或车位号..." value="${esc(f.q)}" />
          <select id="bill-period"><option value="">全部账期</option>${pOpts}</select>
          <select id="bill-type">
            <option value="">全部费用</option>
            ${["物业费", "车位费", "其他"].map((t) => `<option value="${t}" ${f.bill_type === t ? "selected" : ""}>${t}</option>`).join("")}
          </select>
          <select id="bill-status">
            <option value="">全部状态</option>
            ${["未缴", "部分缴费", "已缴", "逾期", "作废"].map((st) => `<option value="${st}" ${f.status === st ? "selected" : ""}>${st}</option>`).join("")}
          </select>
        </div>

        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr><th>账单号</th><th>账期</th><th>类型</th><th>房号 / 车位</th><th>缴费人</th><th>应收</th><th>实收</th><th>待收</th><th>状态</th><th>操作</th></tr>
            </thead>
            <tbody>${tbody}</tbody>
          </table>
        </div>
        ${renderPaginationHtml(data, "bills")}
      </section>
    `;

    bindPagination("bills", data, state.pagination.bills, loadAndPaintBills);

    $("#bill-q").addEventListener("input", debounce((e) => {
      state.filters.bills.q = e.target.value;
      state.pagination.bills.page = 1;
      loadAndPaintBills();
    }, 240));
    $("#bill-period").addEventListener("change", (e) => {
      state.filters.bills.period = e.target.value;
      state.pagination.bills.page = 1;
      loadAndPaintBills();
    });
    $("#bill-type").addEventListener("change", (e) => {
      state.filters.bills.bill_type = e.target.value;
      state.pagination.bills.page = 1;
      loadAndPaintBills();
    });
    $("#bill-status").addEventListener("change", (e) => {
      state.filters.bills.status = e.target.value;
      state.pagination.bills.page = 1;
      loadAndPaintBills();
    });

    document.querySelectorAll("[data-bill-pay]").forEach((btn) =>
      btn.addEventListener("click", () => {
        const bill = rows.find((x) => x.id === Number(btn.dataset.billPay));
        if (bill) openPayModal(bill, loadAndPaintBills);
      })
    );
    document.querySelectorAll("[data-bill-receipt]").forEach((btn) =>
      btn.addEventListener("click", () => {
        const bill = rows.find((x) => x.id === Number(btn.dataset.billReceipt));
        if (bill) openReceiptModal(bill);
      })
    );
    document.querySelectorAll("[data-bill-void]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        if (!confirm("确定作废这笔未缴账单吗？")) return;
        try {
          await api(`/api/bills/${btn.dataset.billVoid}/void`, { method: "POST" });
          toast("账单已作废");
          loadAndPaintBills();
        } catch (err) {
          toast(err.message, true);
        }
      })
    );
  }

  function openGenerateBillsModal() {
    const curMonth = new Date().toISOString().slice(0, 7);
    openModal(
      "按月批量生成物业费 / 车位费账单",
      `<form id="gen-bill-form" class="form-stack">
        <div class="field"><label>账期月份（YYYY-MM）*</label><input name="period" type="month" required value="${curMonth}" /></div>
        <div class="field"><label>缴费截止日期（可选，默认当月25日）</label><input name="due_date" type="date" /></div>
        <label style="display:flex;align-items:center;gap:8px;cursor:pointer">
          <input type="checkbox" name="include_property" checked style="width:auto" />
          <span>按房间「建筑面积 × 物业单价」生成 <strong>物业费</strong></span>
        </label>
        <label style="display:flex;align-items:center;gap:8px;cursor:pointer">
          <input type="checkbox" name="include_parking" checked style="width:auto" />
          <span>按已绑定/已出租车位月费标准生成 <strong>车位费</strong></span>
        </label>
        <div style="font-size:12.5px;color:var(--ink-muted)">同账期、同房间或车位如已生成有效账单会自动跳过，不会重复开单。</div>
        <div class="form-actions">
          <button type="button" class="btn btn-secondary" id="m-cancel">取消</button>
          <button type="submit" class="btn btn-primary">立即生成</button>
        </div>
      </form>`,
      (body) => {
        body.querySelector("#m-cancel").addEventListener("click", closeModal);
        body.querySelector("#gen-bill-form").addEventListener("submit", async (e) => {
          e.preventDefault();
          const fd = new FormData(e.target);
          try {
            const r = await api("/api/bills/generate", {
              method: "POST",
              body: JSON.stringify({
                period: fd.get("period"),
                due_date: fd.get("due_date") || "",
                include_property: fd.get("include_property") === "on",
                include_parking: fd.get("include_parking") === "on",
              }),
            });
            closeModal();
            toast(`生成完成：物业费 ${r.property_created} 笔，车位费 ${r.parking_created} 笔（跳过 ${r.skipped} 笔）`);
            state.filters.bills.period = fd.get("period");
            state.pagination.bills.page = 1;
            loadAndPaintBills();
          } catch (err) {
            toast(err.message, true);
          }
        });
      }
    );
  }

  async function openAddBillModal() {
    const [roomsResp, parkResp] = await Promise.all([
      api("/api/rooms?page=1&page_size=500"),
      api("/api/parking?page=1&page_size=500"),
    ]);
    const allRooms = roomsResp.items || [];
    const allPark = parkResp.items || [];
    const rOpts = [
      '<option value="">— 不关联房间 —</option>',
      ...allRooms.map((r) => `<option value="${r.id}">${esc(r.building_name)} · ${esc(r.unit_name)} · ${esc(r.room_no)}</option>`),
    ].join("");
    const pOpts = [
      '<option value="">— 不关联车位 —</option>',
      ...allPark.map((p) => `<option value="${p.id}">${esc(p.code)}（${esc(p.zone)}）</option>`),
    ].join("");
    const curMonth = new Date().toISOString().slice(0, 7);

    openModal(
      "手工新增费用账单",
      `<form id="add-bill-form" class="form-grid">
        <div class="field"><label>费用类型 *</label>
          <select name="bill_type"><option>物业费</option><option>车位费</option><option>其他</option></select>
        </div>
        <div class="field"><label>账期 *</label><input name="period" type="month" required value="${curMonth}" /></div>
        <div class="field"><label>关联房间</label><select name="room_id">${rOpts}</select></div>
        <div class="field"><label>关联车位</label><select name="parking_id">${pOpts}</select></div>
        <div class="field"><label>缴费人姓名</label><input name="payer_name" type="text" placeholder="如 张明远" /></div>
        <div class="field"><label>应收金额（元）*</label><input name="amount_due" type="number" step="0.01" min="0.01" required /></div>
        <div class="field full"><label>费用摘要 *</label><input name="title" type="text" required placeholder="如 2026-12 物业费 / 装修垃圾清运费" /></div>
        <div class="field full"><label>备注</label><textarea name="notes" rows="2"></textarea></div>
        <div class="form-actions full">
          <button type="button" class="btn btn-secondary" id="m-cancel">取消</button>
          <button type="submit" class="btn btn-primary">创建账单</button>
        </div>
      </form>`,
      (body) => {
        body.querySelector("#m-cancel").addEventListener("click", closeModal);
        body.querySelector("#add-bill-form").addEventListener("submit", async (e) => {
          e.preventDefault();
          const fd = new FormData(e.target);
          try {
            await api("/api/bills", {
              method: "POST",
              body: JSON.stringify({
                bill_type: fd.get("bill_type"),
                period: fd.get("period"),
                room_id: fd.get("room_id") ? Number(fd.get("room_id")) : null,
                parking_id: fd.get("parking_id") ? Number(fd.get("parking_id")) : null,
                payer_name: fd.get("payer_name"),
                amount_due: Number(fd.get("amount_due")),
                title: fd.get("title"),
                notes: fd.get("notes"),
              }),
            });
            closeModal();
            toast("账单已创建");
            loadAndPaintBills();
          } catch (err) {
            toast(err.message, true);
          }
        });
      }
    );
  }

  function openPayModal(bill, onSuccess) {
    const remain = Math.max(0, Number((bill.amount_due - bill.amount_paid).toFixed(2)));
    openModal(
      `登记收款 · ${bill.bill_no}`,
      `<form id="pay-form" class="form-stack">
        <div class="detail-kv">
          <div><span>费用项目</span><strong>${esc(bill.title)}</strong></div>
          <div><span>缴费人</span><strong>${esc(bill.payer_name || "—")}</strong></div>
          <div><span>应收 / 已收</span><strong class="tabular">${fmtMoney(bill.amount_due)} / ${fmtMoney(bill.amount_paid)}</strong></div>
          <div><span>本次待收</span><strong class="text-red tabular">${fmtMoney(remain)}</strong></div>
        </div>
        <div class="form-grid">
          <div class="field"><label>本次实收金额（元）*</label><input name="amount" type="number" step="0.01" min="0.01" max="${remain}" value="${remain}" required /></div>
          <div class="field"><label>支付方式 *</label>
            <select name="payment_method"><option>微信</option><option>支付宝</option><option>银行转账</option><option>现金</option><option>POS刷卡</option></select>
          </div>
          <div class="field full"><label>收款备注</label><input name="notes" type="text" placeholder="选填，如流水号或减免说明" /></div>
        </div>
        <div class="form-actions">
          <button type="button" class="btn btn-secondary" id="m-cancel">取消</button>
          <button type="submit" class="btn btn-primary">确认收款并开具收据</button>
        </div>
      </form>`,
      (body) => {
        body.querySelector("#m-cancel").addEventListener("click", closeModal);
        body.querySelector("#pay-form").addEventListener("submit", async (e) => {
          e.preventDefault();
          const fd = new FormData(e.target);
          try {
            const r = await api(`/api/bills/${bill.id}/pay`, {
              method: "POST",
              body: JSON.stringify({
                amount: Number(fd.get("amount")),
                payment_method: fd.get("payment_method"),
                notes: fd.get("notes"),
              }),
            });
            closeModal();
            toast(`收款成功！收据号：${r.receipt_no}`);
            if (onSuccess) onSuccess();
          } catch (err) {
            toast(err.message, true);
          }
        });
      }
    );
  }

  function openReceiptModal(bill) {
    const target = [bill.room_label, bill.parking_code].filter(Boolean).join(" / ") || "—";
    openModal(
      "物业收费电子收据",
      `<div class="receipt-sheet">
        <h4>小区物业收费收据</h4>
        <div class="receipt-sub">收据编号：${esc(bill.receipt_no || bill.bill_no)} · 开具时间：${esc(bill.paid_at || "-")}</div>
        <table class="receipt-grid">
          <tr><td class="k">账单编号</td><td class="mono">${esc(bill.bill_no)}</td><td class="k">费用账期</td><td class="tabular">${esc(bill.period)}</td></tr>
          <tr><td class="k">缴费人</td><td><strong>${esc(bill.payer_name || "—")}</strong></td><td class="k">关联房号/车位</td><td>${esc(target)}</td></tr>
          <tr><td class="k">费用摘要</td><td colspan="3">${esc(bill.title)}</td></tr>
          <tr><td class="k">应收金额</td><td class="tabular">${fmtMoney(bill.amount_due)}</td><td class="k">实收金额</td><td class="tabular"><strong class="text-green">${fmtMoney(bill.amount_paid)}</strong></td></tr>
          <tr><td class="k">支付方式</td><td>${esc(bill.payment_method || "—")}</td><td class="k">收款员</td><td>${esc(bill.collector || "—")}</td></tr>
        </table>
        <div style="display:flex;justify-content:space-between;font-size:12px;color:var(--ink-muted)">
          <span>注：本收据由社区智管本地台账系统生成，可作为物业缴费凭证。</span>
          <span>状态：${esc(bill.status)}</span>
        </div>
      </div>
      <div class="form-actions">
        <button type="button" class="btn btn-secondary" id="m-cancel">关闭</button>
        <button type="button" class="btn btn-primary" id="btn-print-rc">打印收据</button>
      </div>`,
      (body) => {
        body.querySelector("#m-cancel").addEventListener("click", closeModal);
        body.querySelector("#btn-print-rc").addEventListener("click", () => window.print());
      }
    );
  }

  // ==================== 6. Users & Audit Logs (Admin) ====================

  async function renderUsersView() {
    $("#topbar-actions").innerHTML = `<button class="btn btn-primary" id="btn-add-user">+ 新建账号</button>`;
    $("#btn-add-user").addEventListener("click", () => openUserModal());

    try {
      const uPg = state.pagination.users;
      const lPg = state.pagination.logs;
      const [usersResp, logsResp] = await Promise.all([
        api(`/api/users?page=${uPg.page}&page_size=${uPg.page_size}`),
        api(`/api/audit-logs?page=${lPg.page}&page_size=${lPg.page_size}`),
      ]);
      const users = usersResp.items || [];
      const logs = logsResp.items || [];
      uPg.page = usersResp.page || 1;
      lPg.page = logsResp.page || 1;

      const uRows = users
        .map(
          (u) => `<tr>
            <td class="mono"><strong>${esc(u.username)}</strong></td>
            <td>${esc(u.display_name)}</td>
            <td><span class="badge ${u.role === "admin" ? "badge-green" : u.role === "finance" ? "badge-amber" : u.role === "manager" ? "badge-blue" : "badge-gray"}">${esc(u.role_label)}</span></td>
            <td>${u.active ? '<span class="badge badge-green">启用</span>' : '<span class="badge badge-red">停用</span>'}</td>
            <td class="tabular" style="color:var(--ink-muted)">${esc(u.last_login_at || "尚未登录")}</td>
            <td class="row-actions">
              <button class="btn btn-ghost btn-xs" data-u-edit="${u.id}">编辑 / 重置密码</button>
            </td>
          </tr>`
        )
        .join("");

      const lRows = logs
        .map(
          (l) => `<tr>
            <td class="tabular" style="color:var(--ink-muted)">${esc(l.created_at)}</td>
            <td class="mono">${esc(l.username)}</td>
            <td>${esc(l.action)}</td>
            <td><strong>${esc(l.target)}</strong></td>
            <td style="color:var(--ink-secondary)">${esc(l.detail)}</td>
          </tr>`
        )
        .join("");

      $("#view-container").innerHTML = `
        <section class="panel">
          <div class="panel-header">
            <h2 class="panel-title">系统账号与角色权限（RBAC · 共 ${usersResp.total} 个）</h2>
            <span style="font-size:12px;color:var(--ink-muted)">管理员：全权 · 物业管家：房/人/车/导入 · 财务：账单/收款 · 访客：只读脱敏</span>
          </div>
          <div class="table-wrap">
            <table class="data-table">
              <thead><tr><th>用户名</th><th>姓名/称呼</th><th>角色</th><th>状态</th><th>最近登录</th><th>操作</th></tr></thead>
              <tbody>${uRows || '<tr><td colspan="6"><div class="empty-state">暂无账号</div></td></tr>'}</tbody>
            </table>
          </div>
          ${renderPaginationHtml(usersResp, "users")}
        </section>

        <section class="panel">
          <div class="panel-header"><h2 class="panel-title">操作审计日志（共 ${logsResp.total} 条）</h2></div>
          <div class="table-wrap">
            <table class="data-table">
              <thead><tr><th>时间</th><th>操作账号</th><th>动作</th><th>对象</th><th>详情</th></tr></thead>
              <tbody>${lRows || '<tr><td colspan="5"><div class="empty-state">暂无审计日志</div></td></tr>'}</tbody>
            </table>
          </div>
          ${renderPaginationHtml(logsResp, "logs")}
        </section>
      `;

      bindPagination("users", usersResp, state.pagination.users, renderUsersView);
      bindPagination("logs", logsResp, state.pagination.logs, renderUsersView);

      document.querySelectorAll("[data-u-edit]").forEach((btn) =>
        btn.addEventListener("click", () => {
          const rec = users.find((x) => x.id === Number(btn.dataset.uEdit));
          if (rec) openUserModal(rec);
        })
      );
    } catch (e) {
      toast(e.message, true);
    }
  }

  const PW_EYE_BTN = `
    <button type="button" class="pw-toggle" aria-label="显示密码" title="显示/隐藏密码" data-visible="false">
      <svg class="icon-eye" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7S1 12 1 12z"/><circle cx="12" cy="12" r="3"/></svg>
      <svg class="icon-eye-off hidden" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M17.94 17.94A10.94 10.94 0 0 1 12 19c-7 0-11-7-11-7a21.77 21.77 0 0 1 5.06-5.94"/><path d="M9.9 4.24A10.94 10.94 0 0 1 12 5c7 0 11 7 11 7a21.8 21.8 0 0 1-3.17 4.35"/><path d="M14.12 14.12a3 3 0 1 1-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/></svg>
    </button>`;

  const PW_RULES_HTML = `
    <div class="pw-rules" data-pw-rules>
      <span class="pw-rule" data-rule="len">至少8位</span>
      <span class="pw-rule" data-rule="upper">大写字母</span>
      <span class="pw-rule" data-rule="lower">小写字母</span>
      <span class="pw-rule" data-rule="digit">数字</span>
      <span class="pw-rule" data-rule="special">特殊字符</span>
    </div>`;

  function checkPasswordRules(pw) {
    return {
      len: pw.length >= 8,
      upper: /[A-Z]/.test(pw),
      lower: /[a-z]/.test(pw),
      digit: /[0-9]/.test(pw),
      special: /[^A-Za-z0-9\s]/.test(pw),
    };
  }

  function passwordStrengthError(pw) {
    const r = checkPasswordRules(pw);
    const missing = [];
    if (!r.len) missing.push("至少 8 位");
    if (!r.upper) missing.push("大写字母");
    if (!r.lower) missing.push("小写字母");
    if (!r.digit) missing.push("数字");
    if (!r.special) missing.push("特殊字符");
    return missing.length ? `密码需满足：${missing.join("、")}` : "";
  }

  function bindPasswordRuleHints(container, inputName) {
    const input = container.querySelector(`input[name="${inputName}"]`);
    const rulesEl = container.querySelector("[data-pw-rules]");
    if (!input || !rulesEl) return;
    const update = () => {
      const r = checkPasswordRules(input.value || "");
      for (const [k, ok] of Object.entries(r)) {
        rulesEl.querySelector(`[data-rule="${k}"]`)?.classList.toggle("ok", ok);
      }
    };
    input.addEventListener("input", update);
    update();
  }

  function openUserModal(u = null) {
    openModal(
      u ? `编辑账号 · ${u.username}` : "新建系统账号",
      `<form id="user-form" class="form-grid">
        <div class="field"><label>登录用户名 *</label><input name="username" type="text" required ${u ? "disabled" : ""} value="${esc(u?.username || "")}" /></div>
        <div class="field"><label>姓名 / 显示名称 *</label><input name="display_name" type="text" required value="${esc(u?.display_name || "")}" /></div>
        <div class="field full"><label>分配角色 *</label>
          <select name="role">
            <option value="admin" ${u?.role === "admin" ? "selected" : ""}>超级管理员（全权限）</option>
            <option value="manager" ${u?.role === "manager" ? "selected" : ""}>物业管家（楼栋/房间/住户/车位/导入）</option>
            <option value="finance" ${u?.role === "finance" ? "selected" : ""}>财务专员（物业/车位费账单/收款）</option>
            <option value="viewer" ${u?.role === "viewer" ? "selected" : ""}>只读访客（只读脱敏浏览）</option>
          </select>
        </div>
        <div class="field"><label>${u ? "重置密码（留空不改）" : "初始密码 *"}</label><div class="password-wrap"><input name="password" type="password" ${u ? "" : "required"} minlength="8" placeholder="${u ? "留空则保持原密码" : "至少 8 位含大小写/数字/符号"}" />${PW_EYE_BTN}</div></div>
        <div class="field"><label>${u ? "确认重置密码" : "确认密码 *"}</label><div class="password-wrap"><input name="confirm_password" type="password" ${u ? "" : "required"} minlength="8" placeholder="请再次输入密码" />${PW_EYE_BTN}</div></div>
        <div class="field full">${PW_RULES_HTML}</div>
        ${
          u
            ? `<div class="field full"><label style="display:flex;align-items:center;gap:8px;cursor:pointer">
                <input type="checkbox" name="active" ${u.active ? "checked" : ""} style="width:auto" />
                <span>启用该账号</span>
              </label></div>`
            : ""
        }
        <div class="form-actions full">
          <button type="button" class="btn btn-secondary" id="m-cancel">取消</button>
          <button type="submit" class="btn btn-primary">保存</button>
        </div>
      </form>`,
      (body) => {
        bindPasswordRuleHints(body, "password");
        body.querySelector("#m-cancel").addEventListener("click", closeModal);
        body.querySelector("#user-form").addEventListener("submit", async (e) => {
          e.preventDefault();
          const fd = new FormData(e.target);
          const pw = String(fd.get("password") || "");
          const confirmPw = String(fd.get("confirm_password") || "");
          if ((pw || confirmPw) && pw !== confirmPw) {
            return toast("两次输入的密码不一致，请重新核对", true);
          }
          if (pw) {
            const errMsg = passwordStrengthError(pw);
            if (errMsg) return toast(errMsg, true);
          }
          try {
            if (u) {
              const payload = {
                display_name: fd.get("display_name"),
                role: fd.get("role"),
                active: fd.get("active") === "on",
              };
              if (pw) payload.password = pw;
              await api(`/api/users/${u.id}`, { method: "PUT", body: JSON.stringify(payload) });
            } else {
              await api("/api/users", {
                method: "POST",
                body: JSON.stringify({
                  username: fd.get("username"),
                  display_name: fd.get("display_name"),
                  role: fd.get("role"),
                  password: pw,
                }),
              });
            }
            closeModal();
            toast(u ? "账号已更新" : "新账号已创建");
            renderUsersView();
          } catch (err) {
            toast(err.message, true);
          }
        });
      }
    );
  }

  function openChangePasswordModal() {
    openModal(
      "修改登录密码",
      `<form id="cpw-form" class="form-stack">
        <div class="field"><label>原密码 *</label><div class="password-wrap"><input name="old_password" type="password" required placeholder="请输入当前密码" />${PW_EYE_BTN}</div></div>
        <div class="field">
          <label>新密码 *</label>
          <div class="password-wrap"><input name="new_password" type="password" minlength="8" required placeholder="至少 8 位含大小写/数字/特殊字符" />${PW_EYE_BTN}</div>
          ${PW_RULES_HTML}
        </div>
        <div class="field"><label>确认新密码 *</label><div class="password-wrap"><input name="confirm_new_password" type="password" minlength="8" required placeholder="请再次输入新密码" />${PW_EYE_BTN}</div></div>
        <div class="form-actions">
          <button type="button" class="btn btn-secondary" id="m-cancel">取消</button>
          <button type="submit" class="btn btn-primary">确认修改</button>
        </div>
      </form>`,
      (body) => {
        bindPasswordRuleHints(body, "new_password");
        body.querySelector("#m-cancel").addEventListener("click", closeModal);
        body.querySelector("#cpw-form").addEventListener("submit", async (e) => {
          e.preventDefault();
          const fd = new FormData(e.target);
          const newPw = String(fd.get("new_password") || "");
          const confirmNewPw = String(fd.get("confirm_new_password") || "");
          const errMsg = passwordStrengthError(newPw);
          if (errMsg) return toast(errMsg, true);
          if (newPw !== confirmNewPw) {
            return toast("两次输入的新密码不一致，请重新核对", true);
          }
          try {
            await api("/api/auth/change-password", {
              method: "POST",
              body: JSON.stringify({
                old_password: fd.get("old_password"),
                new_password: newPw,
              }),
            });
            closeModal();
            toast("密码修改成功");
          } catch (err) {
            toast(err.message, true);
          }
        });
      }
    );
  }

  function debounce(fn, ms) {
    let t;
    return (...args) => {
      clearTimeout(t);
      t = setTimeout(() => fn(...args), ms);
    };
  }

  // ==================== Global Event Wiring ====================

  document.addEventListener("click", (e) => {
    const btn = e.target.closest(".pw-toggle");
    if (!btn) return;
    const input = btn.closest(".password-wrap")?.querySelector("input");
    if (!input) return;
    const showing = input.type === "text";
    input.type = showing ? "password" : "text";
    btn.dataset.visible = String(!showing);
    btn.setAttribute("aria-label", showing ? "显示密码" : "隐藏密码");
    btn.querySelector(".icon-eye")?.classList.toggle("hidden", !showing);
    btn.querySelector(".icon-eye-off")?.classList.toggle("hidden", showing);
  });

  document.addEventListener("click", async (e) => {
    const btn = e.target.closest(".sensitive-eye");
    if (!btn || btn.disabled) return;
    const cell = btn.closest(".sensitive-cell");
    const valEl = cell?.querySelector(".sensitive-val");
    if (!valEl) return;

    const isShown = btn.dataset.shown === "true";
    if (isShown) {
      valEl.textContent = btn.dataset.masked || "";
      btn.dataset.shown = "false";
      btn.title = "点击查看明文";
      btn.setAttribute("aria-label", "查看明文");
      btn.querySelector(".s-eye")?.classList.remove("hidden");
      btn.querySelector(".s-eye-off")?.classList.add("hidden");
      return;
    }

    const resId = btn.dataset.revealId;
    const field = btn.dataset.revealField;
    btn.disabled = true;
    try {
      const res = await api(`/api/residents/${resId}/reveal`, {
        method: "POST",
        body: JSON.stringify({ field }),
      });
      valEl.textContent = res.value || btn.dataset.masked || "";
      btn.dataset.shown = "true";
      btn.title = "点击隐藏明文";
      btn.setAttribute("aria-label", "隐藏明文");
      btn.querySelector(".s-eye")?.classList.add("hidden");
      btn.querySelector(".s-eye-off")?.classList.remove("hidden");
    } catch (err) {
      toast(err.message, true);
    } finally {
      btn.disabled = false;
    }
  });

  $("#login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errEl = $("#login-error");
    errEl.classList.add("hidden");
    const username = $("#login-username").value.trim();
    const password = $("#login-password").value;
    try {
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "登录失败");
      state.token = data.token;
      state.user = data.user;
      localStorage.setItem(TOKEN_KEY, state.token);
      toast(`欢迎回来，${state.user.display_name}`);
      showApp();
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove("hidden");
    }
  });

  document.querySelectorAll(".demo-chip").forEach((chip) =>
    chip.addEventListener("click", () => {
      $("#login-username").value = chip.dataset.user;
      $("#login-password").value = chip.dataset.pass;
      $("#login-form").requestSubmit();
    })
  );

  document.querySelectorAll(".nav-item").forEach((btn) =>
    btn.addEventListener("click", () => switchView(btn.dataset.view))
  );

  $("#btn-logout").addEventListener("click", () => logout(true));
  $("#btn-change-pw").addEventListener("click", openChangePasswordModal);
  $("#modal-close").addEventListener("click", closeModal);
  $("#modal-backdrop").addEventListener("click", (e) => {
    if (e.target.id === "modal-backdrop") closeModal();
  });
  $("#drawer-close").addEventListener("click", closeDrawer);
  $("#drawer-backdrop").addEventListener("click", (e) => {
    if (e.target.id === "drawer-backdrop") closeDrawer();
  });
  $("#sidebar-open").addEventListener("click", () => $("#sidebar").classList.add("open"));
  $("#sidebar-close").addEventListener("click", () => $("#sidebar").classList.remove("open"));

  initSession();
})();
