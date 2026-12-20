/**
 * Shared ES module for Flagged REST API calls, JWT session management,
 * protected file downloads, XSS-safe formatting, and X-Served-By tracking.
 */

const TOKEN_STORAGE_KEY = "flagged_access_token";
const USER_STORAGE_KEY = "flagged_user";
const HOST_STORAGE_KEY = "flagged_served_by_host";

export const CATEGORIES = [
  { value: "labs", label: "Labs" },
  { value: "wifi_it", label: "Wi-Fi & IT" },
  { value: "facilities", label: "Facilities" },
  { value: "academics", label: "Academics" },
  { value: "campus_services", label: "Campus Services" },
];

export const STATUSES = [
  { value: "open", label: "Open" },
  { value: "under_review", label: "Under Review" },
  { value: "in_progress", label: "In Progress" },
  { value: "fixed", label: "Fixed" },
  { value: "closed", label: "Closed" },
];

export const PRIORITIES = [
  { value: "low", label: "Low" },
  { value: "medium", label: "Medium" },
  { value: "high", label: "High" },
  { value: "urgent", label: "Urgent" },
];

export const DEPARTMENTS = [
  "IT",
  "Facilities",
  "Student Affairs",
  "Academic Affairs",
  "Campus Services",
];

const CATEGORY_LABELS = Object.fromEntries(CATEGORIES.map((c) => [c.value, c.label]));
const STATUS_LABELS = Object.fromEntries(STATUSES.map((s) => [s.value, s.label]));
const PRIORITY_LABELS = Object.fromEntries(PRIORITIES.map((p) => [p.value, p.label]));

export class ApiError extends Error {
  constructor(message, status, payload = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.payload = payload;
  }
}

export function escapeHtml(value) {
  if (value === null || value === undefined) {
    return "";
  }
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;")
    .replaceAll("`", "&#96;");
}

export function getToken() {
  try {
    return localStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function getUser() {
  try {
    const raw = localStorage.getItem(USER_STORAGE_KEY);
    if (!raw) {
      return null;
    }
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === "object" ? parsed : null;
  } catch {
    return null;
  }
}

export function setSession(accessToken, user) {
  localStorage.setItem(TOKEN_STORAGE_KEY, accessToken);
  localStorage.setItem(USER_STORAGE_KEY, JSON.stringify(user));
}

export function clearSession() {
  localStorage.removeItem(TOKEN_STORAGE_KEY);
  localStorage.removeItem(USER_STORAGE_KEY);
}

export function updateServedByHost(hostname) {
  if (!hostname) {
    return;
  }
  try {
    sessionStorage.setItem(HOST_STORAGE_KEY, hostname);
  } catch {
    // Ignore storage failures in restricted modes.
  }
  const el = document.getElementById("served-by-host");
  if (el) {
    el.textContent = hostname;
  }
}

export function initServedByFooter() {
  try {
    const cached = sessionStorage.getItem(HOST_STORAGE_KEY);
    if (cached) {
      updateServedByHost(cached);
    }
  } catch {
    // Ignore storage failures.
  }
}

function captureServedBy(response) {
  const host = response.headers.get("X-Served-By");
  if (host) {
    updateServedByHost(host);
  }
}

function extractErrorMessage(payload, fallbackText) {
  if (!payload || typeof payload !== "object") {
    return fallbackText || "Request failed";
  }
  const detail = payload.detail;
  if (typeof detail === "string" && detail.trim()) {
    return detail;
  }
  if (Array.isArray(detail) && detail.length > 0) {
    return detail
      .map((item) => {
        if (typeof item === "string") {
          return item;
        }
        const loc = Array.isArray(item.loc)
          ? item.loc.filter((part) => part !== "body").join(".")
          : "";
        return loc ? `${loc}: ${item.msg}` : item.msg || "Validation error";
      })
      .join("; ");
  }
  return fallbackText || "Request failed";
}

async function authorizedFetch(path, { auth = true, headers: customHeaders = {}, ...rest } = {}) {
  const headers = new Headers(customHeaders);
  const token = auth ? getToken() : null;
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const response = await fetch(path, { ...rest, headers });
  captureServedBy(response);

  if (response.status === 401 && token) {
    clearSession();
  }
  return response;
}

async function readResponsePayload(response) {
  const contentType = response.headers.get("Content-Type") || "";
  if (contentType.includes("application/json")) {
    return response.json().catch(() => null);
  }
  const text = await response.text().catch(() => "");
  return text || null;
}

function buildApiError(response, payload, fallbackMessage) {
  const fallback = fallbackMessage || `HTTP ${response.status} ${response.statusText}`.trim();
  const message =
    typeof payload === "string" && payload
      ? payload
      : extractErrorMessage(payload, fallback);
  return new ApiError(message, response.status, payload);
}

export async function apiFetch(path, options = {}) {
  const { auth = true, headers: customHeaders = {}, body, ...rest } = options;
  const headers = new Headers(customHeaders);

  let preparedBody = body;
  const isFormOrBinary =
    body instanceof FormData ||
    body instanceof Blob ||
    body instanceof URLSearchParams ||
    typeof body === "string";

  if (body !== undefined && body !== null && !isFormOrBinary) {
    if (!headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }
    preparedBody = JSON.stringify(body);
  }

  const response = await authorizedFetch(path, {
    ...rest,
    auth,
    headers,
    body: preparedBody,
  });

  if (response.status === 204) {
    return null;
  }

  const payload = await readResponsePayload(response);
  if (!response.ok) {
    throw buildApiError(response, payload);
  }
  return payload;
}

export async function syncCurrentUser() {
  const token = getToken();
  if (!token) {
    return null;
  }
  try {
    const user = await apiFetch("/api/auth/me");
    setSession(token, user);
    return user;
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) {
      clearSession();
      return null;
    }
    return getUser();
  }
}

export async function fetchPublicConfig() {
  try {
    return await apiFetch("/api/config", { auth: false });
  } catch {
    return { show_demo_credentials: false, max_upload_mb: 5 };
  }
}

export async function downloadProtectedFile(url, fallbackFilename) {
  const response = await authorizedFetch(url, { method: "GET" });

  if (!response.ok) {
    const payload = await readResponsePayload(response);
    throw buildApiError(response, payload, `Export failed (${response.status})`);
  }

  let filename = fallbackFilename;
  const disposition = response.headers.get("Content-Disposition") || "";
  const match = disposition.match(/filename\*?=(?:UTF-8'')?"?([^";]+)"?/i);
  if (match && match[1]) {
    filename = match[1].trim();
  }

  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
}

export function buildPostQueryParams(filters = {}) {
  const params = new URLSearchParams();
  if (filters.q && filters.q.trim()) {
    params.set("q", filters.q.trim());
  }
  if (filters.category) {
    params.set("category", filters.category);
  }
  if (Array.isArray(filters.status)) {
    for (const statusValue of filters.status) {
      if (statusValue) {
        params.append("status", statusValue);
      }
    }
  } else if (filters.status) {
    params.set("status", filters.status);
  }
  if (filters.priority) {
    params.set("priority", filters.priority);
  }
  if (filters.department) {
    params.set("department", filters.department);
  }
  if (filters.sort) {
    params.set("sort", filters.sort);
  }
  if (filters.include_archived) {
    params.set("include_archived", "true");
  }
  if (filters.limit !== undefined) {
    params.set("limit", String(filters.limit));
  }
  if (filters.offset !== undefined) {
    params.set("offset", String(filters.offset));
  }
  return params;
}

export function formatCategory(value) {
  return CATEGORY_LABELS[value] ?? String(value || "");
}

export function formatStatus(value) {
  return STATUS_LABELS[value] ?? String(value || "");
}

export function formatPriority(value) {
  return PRIORITY_LABELS[value] ?? String(value || "");
}

export const ICONS = {
  flag: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z"/><line x1="4" y1="22" x2="4" y2="15"/></svg>`,
  up: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="18 15 12 9 6 15"/></svg>`,
  comment: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>`,
  pin: `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"/><circle cx="12" cy="10" r="3"/></svg>`,
  eyeOff: `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94"/><path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19"/><line x1="1" y1="1" x2="23" y2="23"/></svg>`,
  link: `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>`,
  check: `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>`,
  sparkle: `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l1.9 5.8L20 11l-6.1 2.2L12 19l-1.9-5.8L4 11l6.1-2.2z"/></svg>`,
  search: `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>`,
  wifi_it: `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12.55a11 11 0 0 1 14.08 0"/><path d="M1.42 9a16 16 0 0 1 21.16 0"/><path d="M8.53 16.11a6 6 0 0 1 6.95 0"/><line x1="12" y1="20" x2="12.01" y2="20"/></svg>`,
  labs: `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="3" width="20" height="14" rx="2"/><line x1="8" y1="21" x2="16" y2="21"/><line x1="12" y1="17" x2="12" y2="21"/></svg>`,
  facilities: `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/></svg>`,
  academics: `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M22 10v6M2 10l10-5 10 5-10 5z"/><path d="M6 12v5c3 3 9 3 12 0v-5"/></svg>`,
  campus_services: `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="12" rx="2"/><path d="M7 20l2-4h6l2 4"/><circle cx="7.5" cy="12.5" r="1"/><circle cx="16.5" cy="12.5" r="1"/></svg>`,
};

export function catIcon(value) {
  return ICONS[value] || ICONS.flag;
}

export function getInitials(name) {
  const parts = String(name || "")
    .trim()
    .split(/\s+/)
    .filter(Boolean);
  if (parts.length === 0) {
    return "?";
  }
  if (parts.length === 1) {
    return parts[0].slice(0, 2).toUpperCase();
  }
  return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase();
}

export function statusBadgeHtml(status) {
  const safe = escapeHtml(status || "open");
  return `<span class="chip st-${safe}"><span class="chip-dot"></span>${escapeHtml(formatStatus(status))}</span>`;
}

export function priorityBadgeHtml(priority) {
  const safe = escapeHtml(priority || "medium");
  return `<span class="badge badge-priority-${safe}">${escapeHtml(formatPriority(priority))}</span>`;
}

export function categoryBadgeHtml(category) {
  return `<span class="badge badge-category">${escapeHtml(formatCategory(category))}</span>`;
}

function parseIsoDate(isoString) {
  const normalized = /[zZ]|[+-]\d{2}:\d{2}$/.test(isoString) ? isoString : `${isoString}Z`;
  const parsed = new Date(normalized);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

export function formatRelativeTime(isoString) {
  if (!isoString) {
    return "";
  }
  const parsed = parseIsoDate(isoString);
  if (!parsed) {
    return String(isoString);
  }
  const diffSeconds = Math.floor((Date.now() - parsed.getTime()) / 1000);
  if (diffSeconds < 45) {
    return "just now";
  }
  const diffMinutes = Math.floor(diffSeconds / 60);
  if (diffMinutes < 60) {
    return `${diffMinutes}m ago`;
  }
  const diffHours = Math.floor(diffMinutes / 60);
  if (diffHours < 24) {
    return `${diffHours}h ago`;
  }
  const diffDays = Math.floor(diffHours / 24);
  if (diffDays < 30) {
    return `${diffDays}d ago`;
  }
  return parsed.toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
}

export function formatFullDateTime(isoString) {
  if (!isoString) {
    return "";
  }
  const parsed = parseIsoDate(isoString);
  return parsed ? parsed.toLocaleString() : String(isoString);
}

export function formatBytes(bytes) {
  if (!Number.isFinite(bytes) || bytes <= 0) {
    return "0 KB";
  }
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  const kb = bytes / 1024;
  if (kb < 1024) {
    return `${Math.round(kb)} KB`;
  }
  return `${(kb / 1024).toFixed(2)} MB`;
}

export function showToast(message, type = "info", actionLink = null) {
  let stack = document.getElementById("toast-stack");
  if (!stack) {
    stack = document.createElement("div");
    stack.id = "toast-stack";
    stack.className = "toast-stack";
    stack.setAttribute("aria-live", "polite");
    document.body.appendChild(stack);
  }

  const toast = document.createElement("div");
  const variant =
    type === "error" ? "toast-error" : type === "success" ? "toast-success" : "";
  toast.className = `toast ${variant}`.trim();

  const textSpan = document.createElement("span");
  textSpan.textContent = message;
  toast.appendChild(textSpan);

  if (actionLink && actionLink.href && actionLink.label) {
    const link = document.createElement("a");
    link.href = actionLink.href;
    link.textContent = actionLink.label;
    link.style.textDecoration = "underline";
    link.style.fontWeight = "700";
    link.style.color = "#f5b8ae";
    toast.appendChild(link);
  }

  stack.appendChild(toast);
  window.setTimeout(() => {
    toast.remove();
  }, 4200);
}

/**
 * Wire up a multi-select status checkbox dropdown with "all checked by default" semantics.
 */
export function initStatusMultiSelect({ dropdown, trigger, label, menu, onChange }) {
  const checkboxes = Array.from(menu.querySelectorAll('input[type="checkbox"]'));

  function getSelected() {
    return checkboxes.filter((cb) => cb.checked).map((cb) => cb.value);
  }

  function getEffective() {
    const selected = getSelected();
    return selected.length === STATUSES.length ? [] : selected;
  }

  function updateLabel() {
    const selected = getSelected();
    if (selected.length === STATUSES.length) {
      label.textContent = "All Statuses";
    } else if (selected.length === 1) {
      label.textContent = formatStatus(selected[0]);
    } else {
      label.textContent = `${selected.length} statuses`;
    }
  }

  function setOpen(isOpen) {
    menu.classList.toggle("hidden", !isOpen);
    trigger.setAttribute("aria-expanded", String(isOpen));
  }

  function reset() {
    checkboxes.forEach((cb) => {
      cb.checked = true;
    });
    updateLabel();
    setOpen(false);
    return STATUSES.map((s) => s.value);
  }

  function setSelected(values) {
    const allowed = new Set(Array.isArray(values) && values.length > 0 ? values : STATUSES.map((s) => s.value));
    checkboxes.forEach((cb) => {
      cb.checked = allowed.has(cb.value);
    });
    if (getSelected().length === 0) {
      checkboxes.forEach((cb) => {
        cb.checked = true;
      });
    }
    updateLabel();
    setOpen(false);
    return getSelected();
  }

  trigger.addEventListener("click", (event) => {
    event.stopPropagation();
    const isCurrentlyOpen = !menu.classList.contains("hidden");
    setOpen(!isCurrentlyOpen);
  });

  menu.addEventListener("change", (event) => {
    const selected = getSelected();
    if (selected.length === 0 && event.target instanceof HTMLInputElement) {
      event.target.checked = true;
      return;
    }
    updateLabel();
    onChange(selected);
  });

  document.addEventListener("click", (event) => {
    if (!dropdown.contains(event.target)) {
      setOpen(false);
    }
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      setOpen(false);
    }
  });

  updateLabel();
  return { getSelected, getEffective, reset, setSelected };
}
