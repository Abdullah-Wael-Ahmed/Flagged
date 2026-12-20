/**
 * University Official triage dashboard (Style A Warm Campus Editorial):
 * RBAC guard, clickable KPI tiles, 7-day trend SVG chart, top unresolved hotspots,
 * clickable department & category breakdowns, full multi-filter bar with status
 * checkboxes, paginated 25-row ledger table, Slide-Over Case Inspector Drawer
 * with live ML department suggestions, duplicate auto-close, archive/delete, and
 * filtered CSV/PDF exports.
 */

import {
  CATEGORIES,
  DEPARTMENTS,
  ICONS,
  PRIORITIES,
  STATUSES,
  apiFetch,
  buildPostQueryParams,
  clearSession,
  downloadProtectedFile,
  escapeHtml,
  formatCategory,
  formatFullDateTime,
  formatPriority,
  formatRelativeTime,
  formatStatus,
  getInitials,
  getToken,
  initServedByFooter,
  initStatusMultiSelect,
  showToast,
  statusBadgeHtml,
  syncCurrentUser,
} from "/static/js/api.js";

const PAGE_SIZE = 25;
const ALL_STATUS_VALUES = STATUSES.map((s) => s.value);

const state = {
  user: null,
  page: 1,
  total: 0,
  rows: [],
  summary: null,
  activeKpi: null,
  splitMode: "dept",
  filters: {
    q: "",
    status: [...ALL_STATUS_VALUES],
    category: "",
    department: "",
    priority: "",
    sort: "top",
    include_archived: false,
  },
  drawerPost: null,
  deletingPostId: null,
  tableAbort: null,
};

// DOM references
const guardLoading = document.getElementById("guard-loading");
const accessDeniedCard = document.getElementById("access-denied-card");
const officialWorkspace = document.getElementById("official-workspace");
const officialUserPill = document.getElementById("official-user-pill");
const officialLogoutBtn = document.getElementById("official-logout-btn");
const officialEyebrow = document.getElementById("official-eyebrow");

const kpiOpenCard = document.getElementById("kpi-open-card");
const kpiProgressCard = document.getElementById("kpi-progress-card");
const kpiFixedCard = document.getElementById("kpi-fixed-card");
const kpiUrgentCard = document.getElementById("kpi-urgent-card");
const kpiOpen = document.getElementById("kpi-open");
const kpiOpenSub = document.getElementById("kpi-open-sub");
const kpiInProgress = document.getElementById("kpi-in-progress");
const kpiInProgressSub = document.getElementById("kpi-in-progress-sub");
const kpiFixedWeek = document.getElementById("kpi-fixed-week");
const kpiFixedWeekSub = document.getElementById("kpi-fixed-week-sub");
const kpiUrgentUnassigned = document.getElementById("kpi-urgent-unassigned");
const kpiUrgentSub = document.getElementById("kpi-urgent-sub");

const trendHeading = document.getElementById("trend-heading");
const trendPeakLabel = document.getElementById("trend-peak-label");
const trendChartMount = document.getElementById("trend-chart-mount");
const hotspotsMount = document.getElementById("hotspots-mount");
const workloadHeading = document.getElementById("workload-heading");
const splitTabDept = document.getElementById("split-tab-dept");
const splitTabCat = document.getElementById("split-tab-cat");
const departmentBars = document.getElementById("department-bars");
const categoryBars = document.getElementById("category-bars");

const triageCountLabel = document.getElementById("triage-count-label");
const officialError = document.getElementById("official-error");
const triageTbody = document.getElementById("triage-tbody");
const triageEmpty = document.getElementById("triage-empty");
const paginationInfo = document.getElementById("pagination-info");
const prevPageBtn = document.getElementById("prev-page-btn");
const nextPageBtn = document.getElementById("next-page-btn");

const filterQ = document.getElementById("filter-q");
const filterStatusDropdown = document.getElementById("filter-status-dropdown");
const filterStatusTrigger = document.getElementById("filter-status-trigger");
const filterStatusLabel = document.getElementById("filter-status-label");
const filterStatusMenu = document.getElementById("filter-status-menu");
const filterCategory = document.getElementById("filter-category");
const filterDepartment = document.getElementById("filter-department");
const filterPriority = document.getElementById("filter-priority");
const filterSort = document.getElementById("filter-sort");
const filterArchived = document.getElementById("filter-archived");
const resetFiltersBtn = document.getElementById("reset-official-filters-btn");

const refreshBtn = document.getElementById("refresh-btn");
const exportCsvBtn = document.getElementById("export-csv-btn");
const exportPdfBtn = document.getElementById("export-pdf-btn");

const drawerBackdrop = document.getElementById("triage-drawer-bg");
const drawerEyebrow = document.getElementById("drawer-eyebrow");
const drawerTitle = document.getElementById("drawer-title");
const drawerBody = document.getElementById("drawer-body");
const drawerCloseBtn = document.getElementById("drawer-close-btn");
const drawerViewPublic = document.getElementById("drawer-view-public");
const drawerSaveBtn = document.getElementById("drawer-save-btn");

const deleteModal = document.getElementById("official-delete-modal");
const deleteText = document.getElementById("official-delete-text");
const deleteCancelBtn = document.getElementById("official-delete-cancel");
const deleteConfirmBtn = document.getElementById("official-delete-confirm");

function formatTrendDate(isoDate) {
  const parts = String(isoDate || "").split("-");
  if (parts.length === 3) {
    return `${Number(parts[1])}/${Number(parts[2])}`;
  }
  return String(isoDate || "");
}

function syncKpiActiveUi() {
  const pairs = [
    [kpiOpenCard, "open"],
    [kpiProgressCard, "in_progress"],
    [kpiFixedCard, "fixed"],
    [kpiUrgentCard, "urgent_unassigned"],
  ];
  pairs.forEach(([el, key]) => {
    el.classList.toggle("is-active", state.activeKpi === key);
  });
}

function renderTrendChart(trend) {
  const points = Array.isArray(trend) ? trend : [];
  if (points.length === 0) {
    trendHeading.textContent = "No 7-Day Data";
    trendPeakLabel.textContent = "";
    trendChartMount.innerHTML = `<div class="muted-text">No reports in the past 7 days.</div>`;
    return;
  }

  const total7d = points.reduce((sum, d) => sum + (Number(d.count) || 0), 0);
  const maxVal = Math.max(1, ...points.map((d) => Number(d.count) || 0));
  const peakPoint = points.reduce((best, cur) => ((cur.count || 0) > (best.count || 0) ? cur : best), points[0]);

  trendHeading.textContent = `${total7d} ${total7d === 1 ? "Report" : "Reports"} Across 7 Days`;
  trendPeakLabel.textContent = peakPoint && peakPoint.count > 0
    ? `Peak: ${peakPoint.count} (${formatTrendDate(peakPoint.date)})`
    : "No reports yet";

  const W = 380;
  const H = 132;
  const padB = 24;
  const padT = 18;
  const barW = 30;
  const gap = points.length > 1 ? (W - barW * points.length) / (points.length - 1) : 0;

  const barsSvg = points
    .map((d, i) => {
      const count = Number(d.count) || 0;
      const x = Math.round(i * (barW + gap));
      const bh = count > 0 ? Math.max(8, Math.round((count / maxVal) * (H - padB - padT))) : 3;
      const y = H - padB - bh;
      const isPeak = count > 0 && count === maxVal;
      const fill = isPeak ? "#b83b2a" : "#181715";
      const opacity = count === 0 ? "0.2" : isPeak ? "1" : "0.82";
      return `
        <rect x="${x}" y="${y}" width="${barW}" height="${bh}" rx="5" fill="${fill}" opacity="${opacity}"/>
        <text x="${x + barW / 2}" y="${y - 5}" text-anchor="middle" font-size="10" font-family="JetBrains Mono, monospace" fill="#4c4840" font-weight="600">${count}</text>
        <text x="${x + barW / 2}" y="${H - 6}" text-anchor="middle" font-size="9.5" fill="#767065">${escapeHtml(formatTrendDate(d.date))}</text>
      `;
    })
    .join("");

  trendChartMount.innerHTML = `<svg viewBox="0 0 ${W} ${H}" style="width: 100%; height: auto; display: block;" role="img" aria-label="7-day report trend">${barsSvg}</svg>`;
}

function renderHotspots(items) {
  const top = Array.isArray(items) ? items.slice(0, 4) : [];
  if (top.length === 0) {
    hotspotsMount.innerHTML = `<div class="muted-text" style="padding: 12px 0;">No unresolved issues right now.</div>`;
    return;
  }

  hotspotsMount.innerHTML = top
    .map((h) => `
      <div class="hotspot-item" data-open-drawer="${h.id}">
        <div style="min-width: 0;">
          <div class="hotspot-title">#${h.id} ${escapeHtml(h.title)}</div>
          <div style="font-size: 0.74rem; color: var(--ink-muted);">
            ${escapeHtml(h.location)} &middot; <span class="pri-${escapeHtml(h.priority)}">${escapeHtml(formatPriority(h.priority))}</span>
          </div>
        </div>
        <span class="mono" style="font-size: 0.8rem; font-weight: 700; padding: 3px 8px; border-radius: 6px; background: var(--bg); border: 1px solid var(--rule); flex-shrink: 0;">&#9650; ${h.vote_count}</span>
      </div>
    `)
    .join("");
}

function renderWorkloadBars() {
  if (!state.summary) {
    return;
  }
  const summary = state.summary;

  const deptKeys = [...DEPARTMENTS, "Unassigned"];
  const deptCounts = deptKeys.map((dept) => ({
    key: dept,
    label: dept,
    count: summary.by_department?.[dept] ?? 0,
  }));
  const deptMax = Math.max(1, ...deptCounts.map((d) => d.count));

  departmentBars.innerHTML = deptCounts
    .map(({ key, label, count }) => {
      const pct = Math.round((count / deptMax) * 100);
      const isAccent = key === "Unassigned";
      const isActive = !isAccent && state.filters.department === key;
      return `
        <div class="bar-row ${isActive ? "is-active" : ""}" data-dept-bar="${escapeHtml(key)}">
          <div class="bar-top">
            <span>${escapeHtml(label)}</span>
            <span class="mono">${count}</span>
          </div>
          <div class="bar-track">
            <div class="bar-fill ${isAccent ? "is-accent" : ""}" style="width: ${pct}%;"></div>
          </div>
        </div>
      `;
    })
    .join("");

  const catCounts = CATEGORIES.map((cat) => ({
    key: cat.value,
    label: cat.label,
    count: summary.by_category?.[cat.value] ?? 0,
  }));
  const catMax = Math.max(1, ...catCounts.map((c) => c.count));

  categoryBars.innerHTML = catCounts
    .map(({ key, label, count }) => {
      const pct = Math.round((count / catMax) * 100);
      const isActive = state.filters.category === key;
      return `
        <div class="bar-row ${isActive ? "is-active" : ""}" data-cat-bar="${escapeHtml(key)}">
          <div class="bar-top">
            <span>${escapeHtml(label)}</span>
            <span class="mono">${count}</span>
          </div>
          <div class="bar-track">
            <div class="bar-fill" style="width: ${pct}%;"></div>
          </div>
        </div>
      `;
    })
    .join("");
}

function setSplitMode(mode) {
  state.splitMode = mode;
  const isDept = mode === "dept";
  splitTabDept.classList.toggle("is-active", isDept);
  splitTabDept.setAttribute("aria-selected", String(isDept));
  splitTabCat.classList.toggle("is-active", !isDept);
  splitTabCat.setAttribute("aria-selected", String(!isDept));
  workloadHeading.textContent = isDept ? "By Department" : "By Category";
  departmentBars.classList.toggle("hidden", !isDept);
  categoryBars.classList.toggle("hidden", isDept);
}

function renderSummary(summary) {
  state.summary = summary;
  const byStatus = summary.by_status || {};
  const byPriority = summary.by_priority || {};

  kpiOpen.textContent = String(byStatus.open ?? 0);
  kpiOpenSub.textContent = `${byStatus.under_review ?? 0} under review \u00b7 ${summary.total_posts} active total`;

  kpiInProgress.textContent = String(byStatus.in_progress ?? 0);
  kpiInProgressSub.textContent = `${byStatus.closed ?? 0} closed`;

  kpiFixedWeek.textContent = String(summary.fixed_this_week ?? 0);
  kpiFixedWeekSub.textContent = `${byStatus.fixed ?? 0} resolved all-time`;

  const urgentUnassigned = summary.urgent_unassigned ?? 0;
  kpiUrgentUnassigned.textContent = String(urgentUnassigned);
  kpiUrgentCard.classList.toggle("is-alert", urgentUnassigned > 0);
  kpiUrgentSub.textContent = `${byPriority.urgent ?? 0} total urgent`;

  renderTrendChart(summary.trend_7d);
  renderHotspots(summary.top_unresolved);
  renderWorkloadBars();
}

async function loadSummary() {
  const summary = await apiFetch("/api/official/summary");
  renderSummary(summary);
}

function buildOptionsHtml(items, selectedValue, { includeEmptyLabel = null } = {}) {
  const parts = [];
  if (includeEmptyLabel !== null) {
    const sel = !selectedValue ? " selected" : "";
    parts.push(`<option value=""${sel}>${escapeHtml(includeEmptyLabel)}</option>`);
  }
  items.forEach((item) => {
    const val = typeof item === "string" ? item : item.value;
    const label = typeof item === "string" ? item : item.label;
    const sel = val === selectedValue ? " selected" : "";
    parts.push(`<option value="${escapeHtml(val)}"${sel}>${escapeHtml(label)}</option>`);
  });
  return parts.join("");
}

function buildTriageRowElement(post) {
  const tr = document.createElement("tr");
  tr.dataset.rowId = String(post.id);
  tr.dataset.openDrawer = String(post.id);

  const thumbHtml = post.attachment_url
    ? `<img src="${escapeHtml(post.attachment_url)}" alt="" loading="lazy" style="width: 44px; height: 36px; object-fit: cover; border-radius: 6px; border: 1px solid var(--rule); flex-shrink: 0;">`
    : "";

  const archivedBadge = post.is_archived
    ? `<span class="badge badge-archived" style="margin-left: 6px;">Archived</span>`
    : "";

  const deptCell = post.assigned_department
    ? `<span style="font-weight: 600;">${escapeHtml(post.assigned_department)}</span>`
    : `<span class="chip st-open">${ICONS.sparkle} Unassigned &middot; ML Ready</span>`;

  tr.innerHTML = `
    <td>
      <div style="display: flex; align-items: center; gap: 10px;">
        ${thumbHtml}
        <div style="min-width: 0;">
          <div style="font-weight: 700; line-height: 1.3;">
            <span class="mono" style="color: var(--accent); margin-right: 5px;">#${post.id}</span>${escapeHtml(post.title)}${archivedBadge}
          </div>
          <div style="font-size: 0.75rem; color: var(--ink-muted); margin-top: 2px;">
            ${escapeHtml(post.location)} &middot; ${escapeHtml(post.author_name)} &middot;
            <span title="${escapeHtml(formatFullDateTime(post.created_at))}">${escapeHtml(formatRelativeTime(post.created_at))}</span>
          </div>
        </div>
      </div>
    </td>
    <td>${statusBadgeHtml(post.status)}</td>
    <td><span class="pri-${escapeHtml(post.priority)}">${escapeHtml(formatPriority(post.priority))}</span></td>
    <td>${deptCell}</td>
    <td class="mono" style="font-weight: 600;">&#9650; ${post.vote_count}</td>
    <td style="text-align: right;">
      <button type="button" class="btn btn-outline btn-xs" data-open-drawer="${post.id}">Triage &rarr;</button>
    </td>
  `;
  return tr;
}

function renderTriageTable() {
  triageTbody.innerHTML = "";
  if (state.rows.length === 0) {
    triageEmpty.classList.remove("hidden");
    triageCountLabel.textContent = "0 matching issues";
    paginationInfo.textContent = "Showing 0 of 0 issues";
    prevPageBtn.disabled = true;
    nextPageBtn.disabled = true;
    return;
  }

  triageEmpty.classList.add("hidden");
  const start = (state.page - 1) * PAGE_SIZE + 1;
  const end = start + state.rows.length - 1;
  const totalPages = Math.max(1, Math.ceil(state.total / PAGE_SIZE));

  triageCountLabel.textContent = `${state.total} matching ${state.total === 1 ? "issue" : "issues"}`;
  paginationInfo.textContent = `Showing ${start}\u2013${end} of ${state.total} (Page ${state.page} of ${totalPages})`;
  prevPageBtn.disabled = state.page <= 1;
  nextPageBtn.disabled = end >= state.total;

  const fragment = document.createDocumentFragment();
  state.rows.forEach((post) => fragment.appendChild(buildTriageRowElement(post)));
  triageTbody.appendChild(fragment);
}

async function loadTriageRows() {
  if (state.tableAbort) {
    state.tableAbort.abort();
  }
  const controller = new AbortController();
  state.tableAbort = controller;
  officialError.classList.add("hidden");

  const params = buildPostQueryParams({
    ...state.filters,
    status: statusFilterControl.getEffective(),
    limit: PAGE_SIZE,
    offset: (state.page - 1) * PAGE_SIZE,
  });

  try {
    const data = await apiFetch(`/api/posts?${params.toString()}`, {
      signal: controller.signal,
    });
    if (controller.signal.aborted) {
      return;
    }
    state.rows = Array.isArray(data.items) ? data.items : [];
    state.total = data.total ?? state.rows.length;

    if (state.rows.length === 0 && state.page > 1 && state.total > 0) {
      state.page = Math.max(1, Math.ceil(state.total / PAGE_SIZE));
      await loadTriageRows();
      return;
    }
    renderTriageTable();
  } catch (err) {
    if (err.name === "AbortError") {
      return;
    }
    officialError.textContent = err.message || "Failed to load triage queue.";
    officialError.classList.remove("hidden");
  }
}

function renderMlIdleCard(post) {
  const slot = document.getElementById("drawer-ml-slot");
  if (!slot) {
    return;
  }
  slot.innerHTML = `
    <div class="row-between">
      <span style="display: inline-flex; align-items: center; gap: 6px; font-size: 0.8rem; font-weight: 700;">
        ${ICONS.sparkle} ML Department Suggestion
      </span>
      <button type="button" class="btn btn-ink btn-xs" id="d-run-ml">Suggest Department</button>
    </div>
    <div class="muted-text" style="font-size: 0.78rem;">
      Click to classify this issue's category, title, description, and location on demand.
    </div>
  `;
  const runBtn = document.getElementById("d-run-ml");
  if (runBtn) {
    runBtn.addEventListener("click", () => loadMlSuggestionIntoDrawer(post));
  }
}

async function loadMlSuggestionIntoDrawer(post) {
  const slot = document.getElementById("drawer-ml-slot");
  if (!slot) {
    return;
  }
  slot.innerHTML = `
    <div class="row-between">
      <span style="display: inline-flex; align-items: center; gap: 6px; font-size: 0.8rem; font-weight: 700;">
        ${ICONS.sparkle} ML Department Suggestion
      </span>
      <button type="button" class="btn btn-ink btn-xs" disabled>Suggesting...</button>
    </div>
    <div class="muted-text" style="font-size: 0.78rem;">Analyzing issue text &amp; location...</div>
  `;

  try {
    const result = await apiFetch("/api/official/suggest-department", {
      method: "POST",
      body: {
        category: post.category,
        title: post.title,
        description: post.description,
        location: post.location,
      },
    });
    // Ignore stale response if drawer switched to another post or closed.
    if (!state.drawerPost || state.drawerPost.id !== post.id) {
      return;
    }
    const pct = Math.round((Number(result.confidence) || 0) * 100);
    const isAssignable = DEPARTMENTS.includes(result.department);
    const applyBtnHtml = isAssignable
      ? `<button type="button" class="btn btn-ink btn-xs" id="d-apply-ml">Apply ${escapeHtml(result.department)}</button>`
      : `<span class="chip st-in_progress">Manual review</span>`;

    slot.innerHTML = `
      <div class="row-between">
        <span style="display: inline-flex; align-items: center; gap: 6px; font-size: 0.8rem; font-weight: 700;">
          ${ICONS.sparkle} ML Department Suggestion
        </span>
        ${applyBtnHtml}
      </div>
      <div class="row-between" style="font-size: 0.78rem; color: var(--ink-secondary);">
        <span>Predicted owner: <strong>${escapeHtml(result.department)}</strong></span>
        <span class="mono" style="font-weight: 600; color: var(--pine);">${pct}% confidence</span>
      </div>
      <div class="conf-track"><div class="conf-fill" style="width: ${pct}%;"></div></div>
    `;

    const applyBtn = document.getElementById("d-apply-ml");
    if (applyBtn) {
      applyBtn.addEventListener("click", () => {
        const deptSelect = document.getElementById("d-dept");
        if (deptSelect) {
          deptSelect.value = result.department;
          showToast(`Selected ${result.department} (${pct}% ML confidence) — click Save to apply`, "info");
        }
      });
    }
  } catch (err) {
    if (!state.drawerPost || state.drawerPost.id !== post.id) {
      return;
    }
    slot.innerHTML = `
      <div class="row-between">
        <span style="display: inline-flex; align-items: center; gap: 6px; font-size: 0.8rem; font-weight: 700;">
          ${ICONS.sparkle} ML Department Suggestion
        </span>
        <button type="button" class="btn btn-outline btn-xs" id="d-run-ml">Retry</button>
      </div>
      <div class="muted-text" style="font-size: 0.78rem;">${escapeHtml(err.message || "Unable to fetch department suggestion.")}</div>
    `;
    const retryBtn = document.getElementById("d-run-ml");
    if (retryBtn) {
      retryBtn.addEventListener("click", () => loadMlSuggestionIntoDrawer(post));
    }
  }
}

function renderDrawerForm(post) {
  state.drawerPost = post;
  drawerEyebrow.textContent = `Case #${post.id} \u00b7 ${formatCategory(post.category)}`;
  drawerTitle.textContent = post.title;
  drawerViewPublic.href = `/posts/${post.id}`;
  drawerSaveBtn.disabled = false;
  drawerSaveBtn.textContent = "Save Triage Changes";

  const photoHtml = post.attachment_url
    ? `<img src="${escapeHtml(post.attachment_url)}" alt="Attachment for issue ${post.id}" style="width: 100%; height: 175px; object-fit: cover; border-radius: 10px; border: 1px solid var(--rule);">`
    : "";

  const dupInfoHtml = post.duplicate_of
    ? `<div class="muted-text" style="font-size: 0.75rem; margin-top: 4px;">Currently linked to #${post.duplicate_of.id}: ${escapeHtml(post.duplicate_of.title)}</div>`
    : "";

  drawerBody.innerHTML = `
    ${photoHtml}
    <div style="font-size: 0.84rem; color: var(--ink-secondary); line-height: 1.58;" class="whitespace-pre-wrap">${escapeHtml(post.description)}</div>
    <div style="font-size: 0.77rem; color: var(--ink-muted);">
      ${escapeHtml(post.location)} &middot; ${escapeHtml(post.author_name)} &middot; &#9650; ${post.vote_count} votes
      ${post.is_archived ? ` &middot; <span class="badge badge-archived">Archived</span>` : ""}
    </div>

    <div class="form-two-col">
      <div>
        <label class="field-label" for="d-status">Status</label>
        <select id="d-status" class="select">${buildOptionsHtml(STATUSES, post.status)}</select>
      </div>
      <div>
        <label class="field-label" for="d-priority">Priority</label>
        <select id="d-priority" class="select">${buildOptionsHtml(PRIORITIES, post.priority)}</select>
      </div>
    </div>

    <div>
      <label class="field-label" for="d-dept">Assigned Department</label>
      <select id="d-dept" class="select">
        ${buildOptionsHtml(DEPARTMENTS, post.assigned_department || "", { includeEmptyLabel: "(Unassigned)" })}
      </select>
    </div>

    <div id="drawer-ml-slot" class="ml-card"></div>

    <div>
      <label class="field-label" for="d-dup">Duplicate of Issue # (auto-closes)</label>
      <input id="d-dup" class="input" type="number" min="1" placeholder="Optional parent post ID" value="${post.duplicate_of_id ?? ""}">
      ${dupInfoHtml}
    </div>

    <div>
      <label class="field-label" for="d-note">Official Resolution Note</label>
      <textarea id="d-note" class="textarea" rows="3" placeholder="Visible to students on the feed &amp; dossier...">${escapeHtml(post.official_note || "")}</textarea>
    </div>

    <div style="padding-top: 10px; border-top: 1px solid var(--rule); display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap;">
      <button type="button" class="btn btn-outline btn-xs" id="d-toggle-archive">
        ${post.is_archived ? "Unarchive Issue" : "Archive Issue"}
      </button>
      <button type="button" class="btn btn-danger-outline btn-xs" id="d-hard-delete">
        Hard Delete Issue
      </button>
    </div>
  `;

  document.getElementById("d-toggle-archive").addEventListener("click", async (event) => {
    const btn = event.currentTarget;
    const nextArchived = !post.is_archived;
    btn.disabled = true;
    try {
      const updated = await apiFetch(`/api/official/posts/${post.id}/triage`, {
        method: "PATCH",
        body: { is_archived: nextArchived },
      });
      showToast(nextArchived ? `Archived #${post.id}` : `Restored #${post.id}`, "success");
      await Promise.all([loadTriageRows(), loadSummary()]);
      if (nextArchived && !state.filters.include_archived) {
        closeDrawer();
      } else {
        renderDrawerForm(updated);
      }
    } catch (err) {
      showToast(err.message || `Failed to update archive state on #${post.id}`, "error");
      btn.disabled = false;
    }
  });

  document.getElementById("d-hard-delete").addEventListener("click", () => {
    state.deletingPostId = post.id;
    deleteText.textContent = `Permanently delete issue #${post.id} ("${post.title}")? This cascades to votes, comments, and photo attachments.`;
    deleteModal.classList.remove("hidden");
  });

  renderMlIdleCard(post);
}

async function openDrawer(postId) {
  const cached = state.rows.find((r) => r.id === postId) || null;
  drawerBackdrop.classList.remove("hidden");
  drawerSaveBtn.disabled = true;

  if (cached) {
    renderDrawerForm(cached);
  } else {
    drawerEyebrow.textContent = `Case #${postId}`;
    drawerTitle.textContent = "Loading...";
    drawerViewPublic.href = `/posts/${postId}`;
    drawerBody.innerHTML = `<div class="empty-state">Loading issue #${escapeHtml(postId)}...</div>`;
  }

  try {
    const fresh = await apiFetch(`/api/posts/${postId}`);
    if (drawerBackdrop.classList.contains("hidden")) {
      return;
    }
    // Avoid re-rendering if user switched to another issue while loading.
    if (state.drawerPost && state.drawerPost.id !== postId && cached) {
      return;
    }
    renderDrawerForm(fresh);
  } catch (err) {
    if (!cached) {
      closeDrawer();
    }
    showToast(err.message || `Unable to load issue #${postId}`, "error");
  }
}

function closeDrawer() {
  drawerBackdrop.classList.add("hidden");
  state.drawerPost = null;
}

drawerSaveBtn.addEventListener("click", async () => {
  const post = state.drawerPost;
  if (!post) {
    return;
  }

  const nextStatus = document.getElementById("d-status").value;
  const nextPriority = document.getElementById("d-priority").value;
  const nextDept = document.getElementById("d-dept").value || null;
  const rawDup = document.getElementById("d-dup").value.trim();
  const nextNote = document.getElementById("d-note").value.trim();

  let nextDupId = null;
  if (rawDup !== "") {
    const parsed = Number(rawDup);
    if (!Number.isInteger(parsed) || parsed < 1) {
      showToast("Duplicate ID must be a positive post number", "error");
      return;
    }
    nextDupId = parsed;
  }

  const payload = {};
  const dupChanged = nextDupId !== (post.duplicate_of_id ?? null);
  const statusChanged = nextStatus !== post.status;

  // Omit unchanged status when linking a new duplicate so backend auto-closes cleanly.
  if (statusChanged) {
    payload.status = nextStatus;
  }
  if (nextPriority !== post.priority) {
    payload.priority = nextPriority;
  }
  if (nextDept !== (post.assigned_department || null)) {
    payload.assigned_department = nextDept;
  }
  if (dupChanged) {
    payload.duplicate_of_id = nextDupId;
  }
  if (nextNote !== (post.official_note || "")) {
    payload.official_note = nextNote;
  }

  if (Object.keys(payload).length === 0) {
    showToast("No changes to save", "info");
    closeDrawer();
    return;
  }

  drawerSaveBtn.disabled = true;
  drawerSaveBtn.textContent = "Saving...";
  try {
    const updated = await apiFetch(`/api/official/posts/${post.id}/triage`, {
      method: "PATCH",
      body: payload,
    });
    closeDrawer();
    await Promise.all([loadTriageRows(), loadSummary()]);
    const suffix = dupChanged && nextDupId ? ` (linked to #${nextDupId}, ${formatStatus(updated.status)})` : "";
    showToast(`Saved triage updates on #${post.id}${suffix}`, "success");
  } catch (err) {
    showToast(err.message || `Failed to save triage updates on #${post.id}`, "error");
  } finally {
    drawerSaveBtn.disabled = false;
    drawerSaveBtn.textContent = "Save Triage Changes";
  }
});

drawerCloseBtn.addEventListener("click", closeDrawer);
drawerBackdrop.addEventListener("click", (event) => {
  if (event.target === drawerBackdrop) {
    closeDrawer();
  }
});

// Delete confirmation modal
function closeDeleteModal() {
  deleteModal.classList.add("hidden");
  state.deletingPostId = null;
}

deleteCancelBtn.addEventListener("click", closeDeleteModal);
deleteModal.addEventListener("click", (event) => {
  if (event.target === deleteModal) {
    closeDeleteModal();
  }
});
document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") {
    return;
  }
  if (!deleteModal.classList.contains("hidden")) {
    closeDeleteModal();
  } else if (!drawerBackdrop.classList.contains("hidden")) {
    closeDrawer();
  }
});
deleteConfirmBtn.addEventListener("click", async () => {
  const postId = state.deletingPostId;
  if (!postId) {
    return;
  }
  deleteConfirmBtn.disabled = true;
  deleteConfirmBtn.textContent = "Deleting...";
  try {
    await apiFetch(`/api/posts/${postId}`, { method: "DELETE" });
    closeDeleteModal();
    if (state.drawerPost && state.drawerPost.id === postId) {
      closeDrawer();
    }
    await Promise.all([loadTriageRows(), loadSummary()]);
    showToast(`Deleted issue #${postId}`, "success");
  } catch (err) {
    showToast(err.message || "Failed to delete issue", "error");
  } finally {
    deleteConfirmBtn.disabled = false;
    deleteConfirmBtn.textContent = "Delete Permanently";
  }
});

// Filter controls
let searchTimer = null;
filterQ.addEventListener("input", () => {
  window.clearTimeout(searchTimer);
  searchTimer = window.setTimeout(() => {
    state.activeKpi = null;
    syncKpiActiveUi();
    state.filters.q = filterQ.value;
    state.page = 1;
    loadTriageRows();
  }, 280);
});

const statusFilterControl = initStatusMultiSelect({
  dropdown: filterStatusDropdown,
  trigger: filterStatusTrigger,
  label: filterStatusLabel,
  menu: filterStatusMenu,
  onChange(selected) {
    state.activeKpi = null;
    syncKpiActiveUi();
    state.filters.status = selected;
    state.page = 1;
    loadTriageRows();
  },
});

[
  [filterCategory, "category"],
  [filterDepartment, "department"],
  [filterPriority, "priority"],
  [filterSort, "sort"],
].forEach(([el, key]) => {
  el.addEventListener("change", () => {
    state.activeKpi = null;
    syncKpiActiveUi();
    state.filters[key] = el.value;
    state.page = 1;
    renderWorkloadBars();
    loadTriageRows();
  });
});

filterArchived.addEventListener("change", () => {
  state.filters.include_archived = filterArchived.checked;
  state.page = 1;
  loadTriageRows();
});

function resetAllFilters() {
  state.activeKpi = null;
  syncKpiActiveUi();
  state.filters = {
    q: "",
    status: statusFilterControl.reset(),
    category: "",
    department: "",
    priority: "",
    sort: "top",
    include_archived: false,
  };
  filterQ.value = "";
  filterCategory.value = "";
  filterDepartment.value = "";
  filterPriority.value = "";
  filterSort.value = "top";
  filterArchived.checked = false;
  state.page = 1;
  renderWorkloadBars();
  loadTriageRows();
}

resetFiltersBtn.addEventListener("click", resetAllFilters);

// KPI tile & intel click delegation
document.addEventListener("click", (event) => {
  const kpiBtn = event.target.closest("[data-kpi]");
  if (kpiBtn) {
    const kind = kpiBtn.getAttribute("data-kpi");
    if (state.activeKpi === kind) {
      resetAllFilters();
      return;
    }
    state.activeKpi = kind;
    syncKpiActiveUi();
    state.filters.department = "";
    filterDepartment.value = "";
    state.filters.priority = "";
    filterPriority.value = "";

    if (kind === "open") {
      state.filters.status = statusFilterControl.setSelected(["open"]);
    } else if (kind === "in_progress") {
      state.filters.status = statusFilterControl.setSelected(["in_progress"]);
    } else if (kind === "fixed") {
      state.filters.status = statusFilterControl.setSelected(["fixed"]);
    } else if (kind === "urgent_unassigned") {
      state.filters.priority = "urgent";
      filterPriority.value = "urgent";
      state.filters.status = statusFilterControl.setSelected(["open", "under_review", "in_progress"]);
    }
    state.page = 1;
    renderWorkloadBars();
    loadTriageRows();
    return;
  }

  const deptBar = event.target.closest("[data-dept-bar]");
  if (deptBar) {
    const dept = deptBar.getAttribute("data-dept-bar");
    state.activeKpi = null;
    syncKpiActiveUi();
    if (dept === "Unassigned") {
      state.filters.department = "";
      filterDepartment.value = "";
      showToast("Showing all departments — unassigned issues are tagged in the table", "info");
    } else {
      const next = state.filters.department === dept ? "" : dept;
      state.filters.department = next;
      filterDepartment.value = next;
    }
    state.page = 1;
    renderWorkloadBars();
    loadTriageRows();
    return;
  }

  const catBar = event.target.closest("[data-cat-bar]");
  if (catBar) {
    const cat = catBar.getAttribute("data-cat-bar");
    state.activeKpi = null;
    syncKpiActiveUi();
    const next = state.filters.category === cat ? "" : cat;
    state.filters.category = next;
    filterCategory.value = next;
    state.page = 1;
    renderWorkloadBars();
    loadTriageRows();
    return;
  }

  const drawerTrigger = event.target.closest("[data-open-drawer]");
  if (drawerTrigger) {
    const postId = Number(drawerTrigger.getAttribute("data-open-drawer"));
    if (Number.isInteger(postId) && postId > 0) {
      openDrawer(postId);
    }
  }
});

splitTabDept.addEventListener("click", () => setSplitMode("dept"));
splitTabCat.addEventListener("click", () => setSplitMode("cat"));

prevPageBtn.addEventListener("click", () => {
  if (state.page > 1) {
    state.page -= 1;
    loadTriageRows();
  }
});

nextPageBtn.addEventListener("click", () => {
  state.page += 1;
  loadTriageRows();
});

refreshBtn.addEventListener("click", async () => {
  refreshBtn.disabled = true;
  try {
    await Promise.all([loadSummary(), loadTriageRows()]);
    showToast("Dashboard refreshed", "info");
  } finally {
    refreshBtn.disabled = false;
  }
});

function buildExportQueryString() {
  const params = buildPostQueryParams({
    q: state.filters.q,
    category: state.filters.category,
    status: statusFilterControl.getEffective(),
    priority: state.filters.priority,
    department: state.filters.department,
    include_archived: state.filters.include_archived,
  });
  const qs = params.toString();
  return qs ? `?${qs}` : "";
}

async function handleExportDownload(button, { busyLabel, idleLabel, endpoint, filename, successMessage, errorMessage }) {
  button.disabled = true;
  button.textContent = busyLabel;
  try {
    await downloadProtectedFile(`${endpoint}${buildExportQueryString()}`, filename);
    showToast(successMessage, "success");
  } catch (err) {
    showToast(err.message || errorMessage, "error");
  } finally {
    button.disabled = false;
    button.textContent = idleLabel;
  }
}

exportCsvBtn.addEventListener("click", () =>
  handleExportDownload(exportCsvBtn, {
    busyLabel: "Exporting CSV...",
    idleLabel: "Export CSV",
    endpoint: "/api/official/export.csv",
    filename: "flagged_issues.csv",
    successMessage: "CSV downloaded",
    errorMessage: "CSV export failed",
  }),
);

exportPdfBtn.addEventListener("click", () =>
  handleExportDownload(exportPdfBtn, {
    busyLabel: "Generating PDF...",
    idleLabel: "Generate PDF Report",
    endpoint: "/api/official/export.pdf",
    filename: "flagged_report.pdf",
    successMessage: "PDF report downloaded",
    errorMessage: "PDF generation failed",
  }),
);

officialLogoutBtn.addEventListener("click", () => {
  clearSession();
  window.location.assign("/auth?next=/official&role=official");
});

async function init() {
  initServedByFooter();

  if (!getToken()) {
    window.location.replace("/auth?next=/official&role=official");
    return;
  }

  const user = await syncCurrentUser();
  guardLoading.classList.add("hidden");

  if (!user) {
    window.location.replace("/auth?next=/official&role=official");
    return;
  }

  state.user = user;
  const isOfficial = user.role === "official";
  const deptLabel = isOfficial && user.department ? ` (${user.department})` : "";
  const roleLabel = isOfficial ? "Official" : "Student";
  officialUserPill.innerHTML = `
    <span class="avatar-dot">${escapeHtml(getInitials(user.full_name))}</span>
    <span>${escapeHtml(user.full_name)}${escapeHtml(deptLabel)}</span>
    <span class="badge badge-role-${escapeHtml(user.role)}">${roleLabel}</span>
  `;
  officialUserPill.classList.remove("hidden");
  officialLogoutBtn.classList.remove("hidden");

  if (!isOfficial) {
    accessDeniedCard.classList.remove("hidden");
    return;
  }

  officialEyebrow.textContent = `University Official Operations \u00b7 ${user.full_name}${deptLabel}`;
  officialWorkspace.classList.remove("hidden");
  await Promise.all([loadSummary(), loadTriageRows()]);
}

init();
