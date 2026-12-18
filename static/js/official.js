/**
 * University Official triage dashboard: RBAC guard, live KPIs, category & department bars,
 * paginated 25-row inline triage table, duplicate auto-close, and filtered CSV/PDF exports.
 */

import {
  CATEGORIES,
  DEPARTMENTS,
  PRIORITIES,
  STATUSES,
  apiFetch,
  buildPostQueryParams,
  categoryBadgeHtml,
  clearSession,
  downloadProtectedFile,
  escapeHtml,
  formatFullDateTime,
  formatRelativeTime,
  formatStatus,
  getToken,
  initServedByFooter,
  initStatusMultiSelect,
  showToast,
  syncCurrentUser,
} from "/static/js/api.js";

const PAGE_SIZE = 25;

const state = {
  user: null,
  page: 1,
  total: 0,
  rows: [],
  filters: {
    q: "",
    status: [...STATUSES],
    category: "",
    department: "",
    priority: "",
    sort: "top",
    include_archived: false,
  },
  deletingPostId: null,
  tableAbort: null,
};

// DOM references
const guardLoading = document.getElementById("guard-loading");
const accessDeniedCard = document.getElementById("access-denied-card");
const officialWorkspace = document.getElementById("official-workspace");
const officialUserPill = document.getElementById("official-user-pill");
const officialLogoutBtn = document.getElementById("official-logout-btn");

const kpiOpen = document.getElementById("kpi-open");
const kpiOpenSub = document.getElementById("kpi-open-sub");
const kpiInProgress = document.getElementById("kpi-in-progress");
const kpiInProgressSub = document.getElementById("kpi-in-progress-sub");
const kpiFixedWeek = document.getElementById("kpi-fixed-week");
const kpiFixedWeekSub = document.getElementById("kpi-fixed-week-sub");
const kpiUrgentCard = document.getElementById("kpi-urgent-card");
const kpiUrgentUnassigned = document.getElementById("kpi-urgent-unassigned");
const kpiUrgentSub = document.getElementById("kpi-urgent-sub");
const categoryBars = document.getElementById("category-bars");
const departmentBars = document.getElementById("department-bars");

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

const deleteModal = document.getElementById("official-delete-modal");
const deleteText = document.getElementById("official-delete-text");
const deleteCancelBtn = document.getElementById("official-delete-cancel");
const deleteConfirmBtn = document.getElementById("official-delete-confirm");

function renderBarBreakdown(container, entries, { totalPosts, indigo = false } = {}) {
  const maxVal = Math.max(1, ...entries.map((item) => item.count));
  const denom = Math.max(1, totalPosts || 0);
  container.innerHTML = entries
    .map(({ label, count }) => {
      const widthPct = Math.round((count / maxVal) * 100);
      const sharePct = totalPosts > 0 ? Math.round((count / denom) * 100) : 0;
      return `
        <div class="bar-row">
          <div class="bar-label-row">
            <span>${escapeHtml(label)}</span>
            <span class="mono-text">${count} (${sharePct}%)</span>
          </div>
          <div class="bar-track">
            <div class="bar-fill ${indigo ? "bar-fill-indigo" : ""}" style="width: ${widthPct}%;"></div>
          </div>
        </div>
      `;
    })
    .join("");
}

function renderSummary(summary) {
  const byStatus = summary.by_status || {};
  const byPriority = summary.by_priority || {};

  kpiOpen.textContent = String(byStatus.open ?? 0);
  kpiOpenSub.textContent = `${byStatus.under_review ?? 0} under review \u2022 ${summary.total_posts} active total`;

  kpiInProgress.textContent = String(byStatus.in_progress ?? 0);
  kpiInProgressSub.textContent = `${byStatus.closed ?? 0} closed`;

  kpiFixedWeek.textContent = String(summary.fixed_this_week ?? 0);
  kpiFixedWeekSub.textContent = `${byStatus.fixed ?? 0} fixed all-time`;

  const urgentUnassigned = summary.urgent_unassigned ?? 0;
  kpiUrgentUnassigned.textContent = String(urgentUnassigned);
  kpiUrgentCard.classList.toggle("is-alert", urgentUnassigned > 0);
  kpiUrgentSub.textContent = `${byPriority.urgent ?? 0} total urgent`;

  const categoryEntries = CATEGORIES.map((cat) => ({
    label: cat.label,
    count: summary.by_category?.[cat.value] ?? 0,
  }));
  renderBarBreakdown(categoryBars, categoryEntries, {
    totalPosts: summary.total_posts,
  });

  const deptKeys = [...DEPARTMENTS, "Unassigned"];
  const departmentEntries = deptKeys.map((dept) => ({
    label: dept,
    count: summary.by_department?.[dept] ?? 0,
  }));
  renderBarBreakdown(departmentBars, departmentEntries, {
    totalPosts: summary.total_posts,
    indigo: true,
  });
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

  const archivedBadge = post.is_archived
    ? `<span class="badge badge-archived">Archived</span>`
    : "";
  const photoBadge = post.attachment_url
    ? `<span class="badge badge-category">Photo</span>`
    : "";
  const anonBadge = post.is_anonymous
    ? `<span class="badge badge-category">Anon</span>`
    : "";

  tr.innerHTML = `
    <td>
      <div class="stack-xs">
        <div class="row-wrap">
          <a href="/posts/${post.id}" class="mono-text" style="font-weight: 800; color: #1d4ed8; text-decoration: underline;">
            #${post.id}
          </a>
          ${categoryBadgeHtml(post.category)}
          <span class="badge badge-category">&#9650; ${post.vote_count}</span>
          ${photoBadge}
          ${anonBadge}
          ${archivedBadge}
        </div>
        <a href="/posts/${post.id}" style="font-weight: 700; color: #0f172a; line-height: 1.3;">
          ${escapeHtml(post.title)}
        </a>
        <div class="muted-text" style="font-size: 0.76rem;">
          ${escapeHtml(post.author_name)} &bull; ${escapeHtml(post.location)} &bull;
          <span title="${escapeHtml(formatFullDateTime(post.created_at))}">${escapeHtml(formatRelativeTime(post.created_at))}</span>
        </div>
      </div>
    </td>
    <td>
      <select class="select select-sm" aria-label="Status for issue ${post.id}" data-field="status" data-post-id="${post.id}">
        ${buildOptionsHtml(STATUSES, post.status)}
      </select>
    </td>
    <td>
      <select class="select select-sm" aria-label="Priority for issue ${post.id}" data-field="priority" data-post-id="${post.id}">
        ${buildOptionsHtml(PRIORITIES, post.priority)}
      </select>
    </td>
    <td>
      <div class="stack-xs">
        <select class="select select-sm" aria-label="Department for issue ${post.id}" data-field="assigned_department" data-post-id="${post.id}">
          ${buildOptionsHtml(DEPARTMENTS, post.assigned_department || "", { includeEmptyLabel: "(Unassigned)" })}
        </select>
        <div class="row-wrap" style="gap: 0.3rem;">
          <button type="button" class="btn btn-secondary btn-xs" data-suggest-dept="${post.id}">
            Suggest
          </button>
        </div>
        <div class="hidden stack-xs" data-suggest-result="${post.id}"></div>
      </div>
    </td>
    <td>
      <div style="display: flex; gap: 0.3rem; align-items: center;">
        <input
          type="number"
          min="1"
          class="input input-sm"
          style="width: 78px;"
          placeholder="Post #"
          aria-label="Duplicate of post ID for issue ${post.id}"
          data-dup-input="${post.id}"
          value="${post.duplicate_of_id ?? ""}"
        >
        <button type="button" class="btn btn-secondary btn-xs" data-save-dup="${post.id}">
          Save
        </button>
      </div>
    </td>
    <td>
      <div class="stack-xs">
        <textarea
          rows="2"
          class="textarea input-sm"
          style="min-width: 205px;"
          placeholder="Add resolution or status note..."
          aria-label="Official note for issue ${post.id}"
          data-note-input="${post.id}"
        >${escapeHtml(post.official_note || "")}</textarea>
        <div style="display: flex; justify-content: flex-end;">
          <button type="button" class="btn btn-secondary btn-xs" data-save-note="${post.id}">
            Save Note
          </button>
        </div>
      </div>
    </td>
    <td>
      <div class="stack-xs">
        <button type="button" class="btn btn-secondary btn-xs" data-toggle-archive="${post.id}">
          ${post.is_archived ? "Unarchive" : "Archive"}
        </button>
        <button type="button" class="btn btn-danger-outline btn-xs" data-delete-post="${post.id}">
          Delete
        </button>
      </div>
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

function replaceRowInStateAndDom(updatedPost) {
  const idx = state.rows.findIndex((row) => row.id === updatedPost.id);
  if (idx !== -1) {
    state.rows[idx] = updatedPost;
  }
  const existingRow = triageTbody.querySelector(`[data-row-id="${updatedPost.id}"]`);
  if (existingRow) {
    existingRow.replaceWith(buildTriageRowElement(updatedPost));
  }
}

async function patchTriage(postId, payload, { successMessage = null, reloadTableOnSuccess = false } = {}) {
  const existing = state.rows.find((r) => r.id === postId);
  try {
    const updated = await apiFetch(`/api/official/posts/${postId}/triage`, {
      method: "PATCH",
      body: payload,
    });
    if (reloadTableOnSuccess) {
      await Promise.all([loadTriageRows(), loadSummary()]);
    } else {
      replaceRowInStateAndDom(updated);
      loadSummary().catch(() => {});
    }
    const toastMessage =
      typeof successMessage === "function"
        ? successMessage(updated)
        : successMessage || `Issue #${postId} updated`;
    showToast(toastMessage, "success");
    return updated;
  } catch (err) {
    if (existing) {
      replaceRowInStateAndDom(existing);
    }
    showToast(err.message || `Failed to update issue #${postId}`, "error");
    return null;
  }
}

async function saveDuplicateField(postId) {
  const input = triageTbody.querySelector(`[data-dup-input="${postId}"]`);
  if (!input) {
    return;
  }
  const raw = input.value.trim();
  let duplicateOfId = null;
  if (raw !== "") {
    const parsed = Number(raw);
    if (!Number.isInteger(parsed) || parsed < 1) {
      showToast("Duplicate ID must be a positive post number", "error");
      return;
    }
    duplicateOfId = parsed;
  }

  // Omit `status` so backend auto-sets `status = 'closed'` when linking a valid duplicate.
  await patchTriage(
    postId,
    { duplicate_of_id: duplicateOfId },
    {
      successMessage: (updated) =>
        duplicateOfId
          ? `Issue #${postId} linked to #${duplicateOfId} (${formatStatus(updated.status)})`
          : `Cleared duplicate link on #${postId}`,
    },
  );
}

async function saveNoteField(postId) {
  const textarea = triageTbody.querySelector(`[data-note-input="${postId}"]`);
  if (!textarea) {
    return;
  }
  const note = textarea.value.trim();
  await patchTriage(
    postId,
    { official_note: note },
    { successMessage: `Saved official note on #${postId}` },
  );
}

async function suggestDepartmentForPost(postId, button) {
  const post = state.rows.find((r) => r.id === postId);
  const resultSlot = triageTbody.querySelector(`[data-suggest-result="${postId}"]`);
  if (!post || !resultSlot) {
    return;
  }

  button.disabled = true;
  button.textContent = "Suggesting...";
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
    const pct = `${Math.round((Number(result.confidence) || 0) * 100)}%`;
    const isAssignable = DEPARTMENTS.includes(result.department);

    if (isAssignable) {
      const alreadyAssigned = post.assigned_department === result.department;
      const actionHtml = alreadyAssigned
        ? `<span class="muted-text" style="font-size: 0.72rem;">Matches current</span>`
        : `<button type="button" class="btn btn-primary btn-xs" data-apply-dept="${postId}" data-dept-value="${escapeHtml(result.department)}">Apply</button>`;
      resultSlot.innerHTML = `
        <div class="row-wrap" style="gap: 0.3rem;">
          <span class="badge badge-dept">${escapeHtml(result.department)} (${pct})</span>
          ${actionHtml}
        </div>
      `;
    } else {
      resultSlot.innerHTML = `
        <span class="badge badge-status-in_progress">${escapeHtml(result.department)} (${pct})</span>
      `;
    }
    resultSlot.classList.remove("hidden");
  } catch (err) {
    showToast(err.message || `Failed to suggest department for #${postId}`, "error");
  } finally {
    button.disabled = false;
    button.textContent = "Suggest";
  }
}

// Inline table change & click delegation
triageTbody.addEventListener("change", (event) => {
  const select = event.target.closest("select[data-field]");
  if (!select) {
    return;
  }
  const postId = Number(select.getAttribute("data-post-id"));
  const field = select.getAttribute("data-field");
  if (!Number.isInteger(postId) || !field) {
    return;
  }
  const value = select.value === "" && field === "assigned_department" ? null : select.value;
  patchTriage(postId, { [field]: value });
});

triageTbody.addEventListener("keydown", (event) => {
  if (event.key !== "Enter") {
    return;
  }
  const dupInput = event.target.closest("[data-dup-input]");
  if (dupInput) {
    event.preventDefault();
    const postId = Number(dupInput.getAttribute("data-dup-input"));
    if (Number.isInteger(postId)) {
      saveDuplicateField(postId);
    }
  }
});

triageTbody.addEventListener("click", (event) => {
  const suggestBtn = event.target.closest("[data-suggest-dept]");
  if (suggestBtn) {
    suggestDepartmentForPost(Number(suggestBtn.getAttribute("data-suggest-dept")), suggestBtn);
    return;
  }

  const applyDeptBtn = event.target.closest("[data-apply-dept]");
  if (applyDeptBtn) {
    const postId = Number(applyDeptBtn.getAttribute("data-apply-dept"));
    const deptValue = applyDeptBtn.getAttribute("data-dept-value");
    if (Number.isInteger(postId) && deptValue) {
      patchTriage(
        postId,
        { assigned_department: deptValue },
        { successMessage: `Assigned #${postId} to ${deptValue}` },
      );
    }
    return;
  }

  const dupBtn = event.target.closest("[data-save-dup]");
  if (dupBtn) {
    saveDuplicateField(Number(dupBtn.getAttribute("data-save-dup")));
    return;
  }

  const noteBtn = event.target.closest("[data-save-note]");
  if (noteBtn) {
    saveNoteField(Number(noteBtn.getAttribute("data-save-note")));
    return;
  }

  const archiveBtn = event.target.closest("[data-toggle-archive]");
  if (archiveBtn) {
    const postId = Number(archiveBtn.getAttribute("data-toggle-archive"));
    const post = state.rows.find((r) => r.id === postId);
    if (!post) {
      return;
    }
    const nextArchived = !post.is_archived;
    patchTriage(
      postId,
      { is_archived: nextArchived },
      {
        successMessage: nextArchived ? `Archived #${postId}` : `Restored #${postId}`,
        reloadTableOnSuccess: nextArchived && !state.filters.include_archived,
      },
    );
    return;
  }

  const deleteBtn = event.target.closest("[data-delete-post]");
  if (deleteBtn) {
    const postId = Number(deleteBtn.getAttribute("data-delete-post"));
    const post = state.rows.find((r) => r.id === postId);
    if (!post) {
      return;
    }
    state.deletingPostId = postId;
    deleteText.textContent = `Permanently delete issue #${postId} ("${post.title}")? This cascades to votes, comments, and photo attachments.`;
    deleteModal.classList.remove("hidden");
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
  if (event.key === "Escape" && !deleteModal.classList.contains("hidden")) {
    closeDeleteModal();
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
    await Promise.all([loadTriageRows(), loadSummary()]);
    showToast(`Deleted issue #${postId}`, "success");
  } catch (err) {
    showToast(err.message || "Failed to delete issue", "error");
  } finally {
    deleteConfirmBtn.disabled = false;
    deleteConfirmBtn.textContent = "Delete Permanently";
  }
});

// Filter & export listeners
let searchTimer = null;
filterQ.addEventListener("input", () => {
  window.clearTimeout(searchTimer);
  searchTimer = window.setTimeout(() => {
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
    state.filters[key] = el.value;
    state.page = 1;
    loadTriageRows();
  });
});

filterArchived.addEventListener("change", () => {
  state.filters.include_archived = filterArchived.checked;
  state.page = 1;
  loadTriageRows();
});

resetFiltersBtn.addEventListener("click", () => {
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
  loadTriageRows();
});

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
  const deptLabel = isOfficial && user.department ? ` (${escapeHtml(user.department)})` : "";
  const roleLabel = isOfficial ? "Official" : "Student";
  officialUserPill.innerHTML = `${escapeHtml(user.full_name)}${deptLabel} <span class="badge badge-role-${escapeHtml(user.role)}">${roleLabel}</span>`;
  officialUserPill.classList.remove("hidden");
  officialLogoutBtn.classList.remove("hidden");

  if (!isOfficial) {
    accessDeniedCard.classList.remove("hidden");
    return;
  }

  officialWorkspace.classList.remove("hidden");
  await Promise.all([loadSummary(), loadTriageRows()]);
}

init();
