/**
 * Student feed, infinite scroll pagination, deep-linked post detail view,
 * interactive upvotes/comments, and submit/edit issue modal with photo preview.
 */

import {
  STATUSES,
  ApiError,
  apiFetch,
  buildPostQueryParams,
  categoryBadgeHtml,
  clearSession,
  escapeHtml,
  fetchPublicConfig,
  formatBytes,
  formatFullDateTime,
  formatRelativeTime,
  getUser,
  initServedByFooter,
  initStatusMultiSelect,
  priorityBadgeHtml,
  showToast,
  statusBadgeHtml,
  syncCurrentUser,
} from "/static/js/api.js";

const PAGE_LIMIT = 20;
const ALLOWED_IMAGE_TYPES = new Set(["image/jpeg", "image/png", "image/webp"]);

const state = {
  user: getUser(),
  maxUploadMb: 5,
  filters: {
    q: "",
    category: "",
    status: [...STATUSES],
    sort: "top",
  },
  posts: [],
  total: 0,
  nextOffset: 0,
  hasMore: false,
  isLoadingFeed: false,
  feedLoadedOnce: false,
  feedAbort: null,
  detailPost: null,
  editingPostId: null,
  deletingPostId: null,
  selectedPhotoFile: null,
  photoPreviewUrl: null,
};

// DOM references
const navBrandLink = document.getElementById("nav-brand-link");
const navOfficialLink = document.getElementById("nav-official-link");
const openSubmitBtn = document.getElementById("open-submit-btn");
const navLoginLink = document.getElementById("nav-login-link");
const navUserGroup = document.getElementById("nav-user-group");
const navUserPill = document.getElementById("nav-user-pill");
const navLogoutBtn = document.getElementById("nav-logout-btn");

const feedView = document.getElementById("feed-view");
const detailView = document.getElementById("detail-view");

const searchInput = document.getElementById("search-input");
const statusFilterDropdown = document.getElementById("status-filter-dropdown");
const statusFilterTrigger = document.getElementById("status-filter-trigger");
const statusFilterLabel = document.getElementById("status-filter-label");
const statusFilterMenu = document.getElementById("status-filter-menu");
const sortSelect = document.getElementById("sort-select");
const categoryPills = document.getElementById("category-pills");
const feedCountLabel = document.getElementById("feed-count-label");
const resetFiltersBtn = document.getElementById("reset-filters-btn");
const feedError = document.getElementById("feed-error");
const feedList = document.getElementById("feed-list");
const feedEmpty = document.getElementById("feed-empty");
const feedSentinel = document.getElementById("feed-sentinel");
const loadMoreBtn = document.getElementById("load-more-btn");
const feedEndLabel = document.getElementById("feed-end-label");

const backToFeedBtn = document.getElementById("back-to-feed-btn");
const detailError = document.getElementById("detail-error");
const detailCard = document.getElementById("detail-card");
const detailCommentsSection = document.getElementById("detail-comments-section");
const commentsHeading = document.getElementById("comments-heading");
const commentComposerWrap = document.getElementById("comment-composer-wrap");
const commentsList = document.getElementById("comments-list");

const issueModal = document.getElementById("issue-modal");
const issueModalTitle = document.getElementById("issue-modal-title");
const issueModalClose = document.getElementById("issue-modal-close");
const issueModalCancel = document.getElementById("issue-modal-cancel");
const issueModalError = document.getElementById("issue-modal-error");
const issueForm = document.getElementById("issue-form");
const issueTitleInput = document.getElementById("issue-title");
const issueCategoryInput = document.getElementById("issue-category");
const issueLocationInput = document.getElementById("issue-location");
const issueDescInput = document.getElementById("issue-description");
const issueAnonInput = document.getElementById("issue-anonymous");
const issueSubmitBtn = document.getElementById("issue-submit-btn");

const photoFieldWrap = document.getElementById("photo-field-wrap");
const editPhotoNote = document.getElementById("edit-photo-note");
const photoLimitHint = document.getElementById("photo-limit-hint");
const photoDropzone = document.getElementById("photo-dropzone");
const photoInput = document.getElementById("photo-input");
const photoPlaceholder = document.getElementById("photo-placeholder");
const photoPreviewBox = document.getElementById("photo-preview-box");
const photoPreviewImg = document.getElementById("photo-preview-img");
const photoPreviewMeta = document.getElementById("photo-preview-meta");
const photoRemoveBtn = document.getElementById("photo-remove-btn");
const photoError = document.getElementById("photo-error");

const deleteModal = document.getElementById("delete-modal");
const deleteModalText = document.getElementById("delete-modal-text");
const deleteCancelBtn = document.getElementById("delete-cancel-btn");
const deleteConfirmBtn = document.getElementById("delete-confirm-btn");

const photoLightbox = document.getElementById("photo-lightbox");
const lightboxImg = document.getElementById("lightbox-img");
const lightboxClose = document.getElementById("lightbox-close");

function renderNavbar() {
  const user = state.user;
  if (user) {
    navLoginLink.classList.add("hidden");
    navUserGroup.classList.remove("hidden");
    navUserPill.innerHTML = `${escapeHtml(user.full_name)} <span class="badge badge-role-${escapeHtml(user.role)}">${escapeHtml(user.role)}</span>`;
    navOfficialLink.classList.toggle("hidden", user.role !== "official");
  } else {
    navLoginLink.classList.remove("hidden");
    navUserGroup.classList.add("hidden");
    navOfficialLink.classList.add("hidden");
    navUserPill.innerHTML = "";
  }
}

function updateFilterUiIndicators() {
  const hasFilters = Boolean(
    state.filters.q.trim()
      || state.filters.category
      || statusFilterControl.getEffective().length > 0,
  );
  resetFiltersBtn.classList.toggle("hidden", !hasFilters);

  const pills = categoryPills.querySelectorAll("[data-category]");
  pills.forEach((pill) => {
    const active = pill.getAttribute("data-category") === state.filters.category;
    pill.classList.toggle("is-active", active);
  });
}

function canModifyPost(post) {
  return Boolean(post.is_owner && post.status === "open");
}

function renderPostMetaRow(post, { showId = false, deptPrefix = "" } = {}) {
  const idBadge = showId ? `<span class="muted-text mono-text">#${post.id}</span>` : "";
  const anonBadge = post.is_anonymous
    ? `<span class="badge badge-category">Anonymous</span>`
    : "";
  const deptBadge = post.assigned_department
    ? `<span class="badge badge-dept">${escapeHtml(`${deptPrefix}${post.assigned_department}`)}</span>`
    : "";

  return `
    <div class="meta-row">
      <div class="meta-left">
        ${idBadge}
        <span class="author-name">${escapeHtml(post.author_name)}</span>
        ${anonBadge}
        <span aria-hidden="true">&bull;</span>
        <time datetime="${escapeHtml(post.created_at)}" title="${escapeHtml(formatFullDateTime(post.created_at))}">
          ${escapeHtml(formatRelativeTime(post.created_at))}
        </time>
        <span aria-hidden="true">&bull;</span>
        <span>${escapeHtml(post.location)}</span>
      </div>
      <div class="meta-right">
        ${categoryBadgeHtml(post.category)}
        ${deptBadge}
        ${priorityBadgeHtml(post.priority)}
        ${statusBadgeHtml(post.status)}
      </div>
    </div>
  `;
}

function renderVoteButton(post, { showLabel = false } = {}) {
  return `
    <button
      type="button"
      class="vote-btn ${post.has_voted ? "is-voted" : ""}"
      data-vote-post="${post.id}"
      aria-pressed="${post.has_voted ? "true" : "false"}"
    >
      <span aria-hidden="true">&#9650;</span>
      ${showLabel ? "<span>Upvote</span>" : ""}
      <span data-vote-count="${post.id}">${post.vote_count}</span>
    </button>
  `;
}

function renderOwnerControls(post, { sizeClass = "btn-xs", editLabel = "Edit" } = {}) {
  if (!canModifyPost(post)) {
    return "";
  }
  return `
    <div class="row-wrap">
      <button type="button" class="btn btn-secondary ${sizeClass}" data-edit-post="${post.id}">${editLabel}</button>
      <button type="button" class="btn btn-danger-outline ${sizeClass}" data-delete-post="${post.id}">Delete</button>
    </div>
  `;
}

function renderDuplicateBanner(post, { isDetail = false } = {}) {
  if (post.duplicate_of) {
    return `
      <div class="callout-duplicate">
        <span>
          <strong>Duplicate:</strong> Linked to
          <a href="/posts/${post.duplicate_of.id}" data-post-link="${post.duplicate_of.id}" class="underline font-bold">
            #${post.duplicate_of.id}: ${escapeHtml(post.duplicate_of.title)}
          </a>
        </span>
        ${statusBadgeHtml(post.duplicate_of.status)}
      </div>
    `;
  }
  if (post.duplicate_of_id) {
    // In PostDetail, duplicate_of === null while duplicate_of_id is set means the parent
    // is archived and hidden from this caller, so avoid rendering a dead 404 link.
    if (isDetail) {
      return `
        <div class="callout-duplicate">
          <span>
            <strong>Duplicate:</strong> Linked to an archived issue (#${post.duplicate_of_id})
          </span>
        </div>
      `;
    }
    return `
      <div class="callout-duplicate">
        <span>
          <strong>Duplicate:</strong> Linked to
          <a href="/posts/${post.duplicate_of_id}" data-post-link="${post.duplicate_of_id}" class="underline font-bold">
            Issue #${post.duplicate_of_id}
          </a>
        </span>
      </div>
    `;
  }
  return "";
}

function renderOfficialNoteCallout(post) {
  if (!post.official_note) {
    return "";
  }
  const isFixed = post.status === "fixed";
  const boxClass = isFixed ? "callout-fixed" : "callout-note";
  const heading = isFixed ? "Official Resolution Note" : "Official Update Note";
  return `
    <div class="${boxClass}">
      <div class="font-extrabold text-sm mb-1">
        ${isFixed ? "&#10003; " : ""}${escapeHtml(heading)}
      </div>
      <div class="whitespace-pre-wrap text-sm">${escapeHtml(post.official_note)}</div>
    </div>
  `;
}

function buildFeedCardElement(post) {
  const card = document.createElement("article");
  card.className = "card feed-card";
  card.dataset.postId = String(post.id);

  const photoHtml = post.attachment_url
    ? `
      <a href="/posts/${post.id}" data-post-link="${post.id}" class="feed-photo-wrap">
        <img
          src="${escapeHtml(post.attachment_url)}"
          alt="Attachment for ${escapeHtml(post.title)}"
          loading="lazy"
          class="feed-photo"
        >
      </a>
    `
    : "";

  const officialNoteIndicatorHtml = post.official_note
    ? `
      <a
        href="/posts/${post.id}"
        data-post-link="${post.id}"
        class="badge ${post.status === "fixed" ? "badge-status-fixed" : "badge-role-official"}"
        title="View official note"
      >
        ${post.status === "fixed" ? "&#10003; Resolution Note" : "Official Note"}
      </a>
    `
    : "";

  card.innerHTML = `
    ${renderPostMetaRow(post)}
    ${renderDuplicateBanner(post, { isDetail: false })}

    <a href="/posts/${post.id}" data-post-link="${post.id}" class="post-title-link">
      ${escapeHtml(post.title)}
    </a>
    <p class="post-excerpt">${escapeHtml(post.description)}</p>
    ${photoHtml}

    <div class="card-footer">
      <div class="row-wrap">
        ${renderVoteButton(post)}
        <a href="/posts/${post.id}" data-post-link="${post.id}" class="btn btn-ghost btn-xs">
          ${post.comment_count} ${post.comment_count === 1 ? "Comment" : "Comments"}
        </a>
        ${officialNoteIndicatorHtml}
      </div>
      ${renderOwnerControls(post, { sizeClass: "btn-xs", editLabel: "Edit" })}
    </div>
  `;
  return card;
}

function renderFeedList({ append = false } = {}) {
  if (!append) {
    feedList.innerHTML = "";
  }

  if (state.posts.length === 0) {
    feedEmpty.classList.remove("hidden");
    feedCountLabel.textContent = "0 issues found";
    loadMoreBtn.classList.add("hidden");
    feedEndLabel.classList.add("hidden");
    return;
  }

  feedEmpty.classList.add("hidden");
  feedCountLabel.textContent = `Showing ${state.posts.length} of ${state.total} ${state.total === 1 ? "issue" : "issues"}`;

  if (!append) {
    const fragment = document.createDocumentFragment();
    state.posts.forEach((post) => fragment.appendChild(buildFeedCardElement(post)));
    feedList.appendChild(fragment);
  }

  loadMoreBtn.classList.toggle("hidden", !state.hasMore);
  loadMoreBtn.disabled = state.isLoadingFeed;
  loadMoreBtn.textContent = state.isLoadingFeed ? "Loading..." : "Load More Issues";

  if (!state.hasMore && state.posts.length > 0) {
    feedEndLabel.textContent = `All ${state.total} matching ${state.total === 1 ? "issue" : "issues"} loaded`;
    feedEndLabel.classList.remove("hidden");
  } else {
    feedEndLabel.classList.add("hidden");
  }
}

async function loadFeed(reset = true) {
  if (reset && state.feedAbort) {
    state.feedAbort.abort();
  }
  if (!reset && (state.isLoadingFeed || !state.hasMore)) {
    return;
  }

  const controller = new AbortController();
  state.feedAbort = controller;
  state.isLoadingFeed = true;
  feedError.classList.add("hidden");

  if (reset) {
    state.nextOffset = 0;
    loadMoreBtn.classList.add("hidden");
    feedEndLabel.classList.add("hidden");
    feedCountLabel.textContent = "Loading issues...";
  } else {
    loadMoreBtn.disabled = true;
    loadMoreBtn.textContent = "Loading...";
  }

  const params = buildPostQueryParams({
    ...state.filters,
    status: statusFilterControl.getEffective(),
    limit: PAGE_LIMIT,
    offset: reset ? 0 : state.nextOffset,
  });

  try {
    const data = await apiFetch(`/api/posts?${params.toString()}`, {
      signal: controller.signal,
    });
    if (controller.signal.aborted) {
      return;
    }

    const incoming = Array.isArray(data.items) ? data.items : [];
    state.total = data.total ?? incoming.length;
    state.hasMore = Boolean(data.has_more);
    state.nextOffset = data.next_offset ?? 0;
    state.feedLoadedOnce = true;

    if (reset) {
      state.posts = incoming;
      renderFeedList({ append: false });
    } else {
      const existingIds = new Set(state.posts.map((p) => p.id));
      const uniqueIncoming = incoming.filter((p) => !existingIds.has(p.id));
      state.posts = [...state.posts, ...uniqueIncoming];
      const fragment = document.createDocumentFragment();
      uniqueIncoming.forEach((post) => fragment.appendChild(buildFeedCardElement(post)));
      feedList.appendChild(fragment);
      renderFeedList({ append: true });
    }
  } catch (err) {
    if (err.name === "AbortError") {
      return;
    }
    feedError.textContent = err.message || "Failed to load campus issues.";
    feedError.classList.remove("hidden");
    if (reset) {
      feedCountLabel.textContent = "Unable to load issues";
    }
  } finally {
    if (state.feedAbort === controller) {
      state.isLoadingFeed = false;
      loadMoreBtn.disabled = false;
      loadMoreBtn.textContent = "Load More Issues";
    }
  }
}

function updateFeedCardInPlace(updatedPost) {
  const idx = state.posts.findIndex((p) => p.id === updatedPost.id);
  if (idx !== -1) {
    state.posts[idx] = { ...state.posts[idx], ...updatedPost };
  }
  const existingEl = feedList.querySelector(`[data-post-id="${updatedPost.id}"]`);
  if (existingEl) {
    const replacement = buildFeedCardElement(state.posts[idx] || updatedPost);
    existingEl.replaceWith(replacement);
  }
}

function renderCommentsList(comments) {
  commentsHeading.textContent = `Comments (${comments.length})`;
  if (comments.length === 0) {
    commentsList.innerHTML = `<p class="muted-text" style="margin: 0;">No comments yet. Start the discussion below.</p>`;
    return;
  }

  commentsList.innerHTML = comments
    .map((comment) => {
      const isOfficial = comment.author_role === "official";
      const roleBadge = isOfficial
        ? `<span class="badge badge-role-official">Official</span>`
        : `<span class="badge badge-role-student">Student</span>`;
      return `
        <div class="comment-item ${isOfficial ? "is-official" : ""}">
          <div class="meta-row">
            <div class="meta-left">
              <span class="author-name">${escapeHtml(comment.author_name)}</span>
              ${roleBadge}
            </div>
            <time datetime="${escapeHtml(comment.created_at)}" title="${escapeHtml(formatFullDateTime(comment.created_at))}">
              ${escapeHtml(formatRelativeTime(comment.created_at))}
            </time>
          </div>
          <p class="comment-body">${escapeHtml(comment.body)}</p>
        </div>
      `;
    })
    .join("");
}

function renderCommentComposer(postId) {
  if (!state.user) {
    commentComposerWrap.innerHTML = `
      <div class="callout-note" style="margin-top: 0;">
        <a href="/auth?next=/posts/${postId}" style="font-weight: 700; text-decoration: underline; color: #1d4ed8;">
          Sign in
        </a> to add a comment or confirm this issue.
      </div>
    `;
    return;
  }

  commentComposerWrap.innerHTML = `
    <form id="comment-form" class="stack-xs">
      <label class="sr-only" for="comment-body-input">Add a comment</label>
      <textarea id="comment-body-input" class="textarea" rows="3" maxlength="4000" required placeholder="Add an update, confirmation, or workaround..."></textarea>
      <div style="display: flex; justify-content: flex-end;">
        <button type="submit" id="comment-submit-btn" class="btn btn-primary btn-sm">Post Comment</button>
      </div>
    </form>
  `;

  const commentForm = document.getElementById("comment-form");
  commentForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const input = document.getElementById("comment-body-input");
    const submitBtn = document.getElementById("comment-submit-btn");
    const body = input.value.trim();
    if (!body) {
      return;
    }

    submitBtn.disabled = true;
    submitBtn.textContent = "Posting...";
    try {
      const created = await apiFetch(`/api/posts/${postId}/comments`, {
        method: "POST",
        body: { body },
      });
      input.value = "";
      if (state.detailPost && state.detailPost.id === postId) {
        state.detailPost.comments.push(created);
        state.detailPost.comment_count += 1;
        renderCommentsList(state.detailPost.comments);
        updateFeedCardInPlace(state.detailPost);
      }
      showToast("Comment posted", "success");
    } catch (err) {
      showToast(err.message || "Failed to post comment", "error");
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = "Post Comment";
    }
  });
}

function renderDetailPost(post) {
  state.detailPost = post;
  const attachmentHtml = post.attachment_url
    ? `
      <div class="stack-xs mt-3">
        <div class="detail-photo-frame" id="detail-photo-trigger" title="Click to enlarge photo">
          <img src="${escapeHtml(post.attachment_url)}" alt="Issue photo attachment" class="detail-photo">
        </div>
        ${
          post.attachment
            ? `<div class="muted-text">${escapeHtml(post.attachment.filename)} &bull; ${post.attachment.width}&times;${post.attachment.height}px &bull; ${escapeHtml(formatBytes(post.attachment.size_bytes))}</div>`
            : ""
        }
      </div>
    `
    : "";

  detailCard.innerHTML = `
    ${renderPostMetaRow(post, { showId: true, deptPrefix: "Assigned: " })}
    ${renderDuplicateBanner(post, { isDetail: true })}

    <h1 class="detail-title">${escapeHtml(post.title)}</h1>
    <p class="detail-description">${escapeHtml(post.description)}</p>

    ${attachmentHtml}
    ${renderOfficialNoteCallout(post)}

    <div class="card-footer">
      ${renderVoteButton(post, { showLabel: true })}
      ${renderOwnerControls(post, { sizeClass: "btn-sm", editLabel: "Edit Issue" })}
    </div>
  `;

  const photoTrigger = document.getElementById("detail-photo-trigger");
  if (photoTrigger && post.attachment_url) {
    photoTrigger.addEventListener("click", () => {
      lightboxImg.src = post.attachment_url;
      photoLightbox.classList.remove("hidden");
    });
  }

  detailCommentsSection.classList.remove("hidden");
  renderCommentComposer(post.id);
  renderCommentsList(post.comments || []);
}

async function openPostDetail(postId, { pushUrl = true } = {}) {
  if (pushUrl) {
    const targetPath = `/posts/${postId}`;
    if (window.location.pathname !== targetPath) {
      history.pushState({ postId }, "", targetPath);
    }
  }

  feedView.classList.add("hidden");
  detailView.classList.remove("hidden");
  detailError.classList.add("hidden");
  detailCommentsSection.classList.add("hidden");
  detailCard.innerHTML = `<div class="empty-state">Loading issue #${escapeHtml(postId)}...</div>`;
  window.scrollTo({ top: 0, behavior: "instant" });

  try {
    const post = await apiFetch(`/api/posts/${postId}`);
    renderDetailPost(post);
  } catch (err) {
    detailCard.innerHTML = "";
    detailError.textContent =
      err instanceof ApiError && err.status === 404
        ? "This campus issue was not found or has been archived."
        : err.message || "Failed to load issue details.";
    detailError.classList.remove("hidden");
  }
}

function showFeedView({ pushUrl = true } = {}) {
  if (pushUrl && window.location.pathname !== "/") {
    history.pushState({}, "", "/");
  }
  state.detailPost = null;
  detailView.classList.add("hidden");
  feedView.classList.remove("hidden");
  if (!state.feedLoadedOnce) {
    loadFeed(true);
  }
}

function clearPhotoSelection() {
  state.selectedPhotoFile = null;
  if (state.photoPreviewUrl) {
    URL.revokeObjectURL(state.photoPreviewUrl);
    state.photoPreviewUrl = null;
  }
  photoInput.value = "";
  photoPreviewImg.removeAttribute("src");
  photoPreviewBox.classList.add("hidden");
  photoPlaceholder.classList.remove("hidden");
  photoError.classList.add("hidden");
}

function handleSelectedPhoto(file) {
  photoError.classList.add("hidden");
  if (!file) {
    clearPhotoSelection();
    return;
  }
  if (!ALLOWED_IMAGE_TYPES.has(file.type)) {
    clearPhotoSelection();
    photoError.textContent = "Only JPG, PNG, and WebP images are supported.";
    photoError.classList.remove("hidden");
    return;
  }
  const maxBytes = state.maxUploadMb * 1024 * 1024;
  if (file.size > maxBytes) {
    clearPhotoSelection();
    photoError.textContent = `Photo exceeds the ${state.maxUploadMb} MB upload limit (${formatBytes(file.size)} selected).`;
    photoError.classList.remove("hidden");
    return;
  }

  if (state.photoPreviewUrl) {
    URL.revokeObjectURL(state.photoPreviewUrl);
  }
  state.selectedPhotoFile = file;
  state.photoPreviewUrl = URL.createObjectURL(file);
  photoPreviewImg.src = state.photoPreviewUrl;
  photoPreviewMeta.textContent = `${file.name} (${formatBytes(file.size)})`;
  photoPlaceholder.classList.add("hidden");
  photoPreviewBox.classList.remove("hidden");
}

function openCreateModal() {
  if (!state.user) {
    window.location.assign("/auth?next=/?compose=1");
    return;
  }
  state.editingPostId = null;
  issueModalTitle.textContent = "Report Campus Issue";
  issueSubmitBtn.textContent = "Submit Issue";
  issueModalError.classList.add("hidden");
  issueForm.reset();
  issueCategoryInput.value = "wifi_it";
  clearPhotoSelection();
  photoFieldWrap.classList.remove("hidden");
  editPhotoNote.classList.add("hidden");
  issueModal.classList.remove("hidden");
  issueTitleInput.focus();
}

function openEditModal(post) {
  state.editingPostId = post.id;
  issueModalTitle.textContent = `Edit Issue #${post.id}`;
  issueSubmitBtn.textContent = "Save Changes";
  issueModalError.classList.add("hidden");
  clearPhotoSelection();
  photoFieldWrap.classList.add("hidden");
  editPhotoNote.classList.remove("hidden");

  issueTitleInput.value = post.title;
  issueCategoryInput.value = post.category;
  issueLocationInput.value = post.location;
  issueDescInput.value = post.description;
  issueAnonInput.checked = Boolean(post.is_anonymous);

  issueModal.classList.remove("hidden");
  issueTitleInput.focus();
}

function closeIssueModal() {
  issueModal.classList.add("hidden");
  clearPhotoSelection();
  state.editingPostId = null;
}

function openDeleteModal(post) {
  state.deletingPostId = post.id;
  deleteModalText.textContent = `Delete "${post.title}"? This permanently removes the post, votes, comments, and photo attachment.`;
  deleteModal.classList.remove("hidden");
}

function closeDeleteModal() {
  deleteModal.classList.add("hidden");
  state.deletingPostId = null;
}

async function handleVoteClick(postId) {
  if (!state.user) {
    showToast("Sign in to upvote campus issues", "info", {
      href: `/auth?next=${encodeURIComponent(window.location.pathname)}`,
      label: "Sign In",
    });
    return;
  }

  const buttons = document.querySelectorAll(`[data-vote-post="${postId}"]`);
  buttons.forEach((btn) => {
    btn.disabled = true;
  });

  try {
    const res = await apiFetch(`/api/posts/${postId}/vote`, { method: "POST" });
    buttons.forEach((btn) => {
      btn.classList.toggle("is-voted", res.voted);
      btn.setAttribute("aria-pressed", res.voted ? "true" : "false");
    });
    document
      .querySelectorAll(`[data-vote-count="${postId}"]`)
      .forEach((span) => {
        span.textContent = String(res.vote_count);
      });

    const cached = state.posts.find((p) => p.id === postId);
    if (cached) {
      cached.has_voted = res.voted;
      cached.vote_count = res.vote_count;
    }
    if (state.detailPost && state.detailPost.id === postId) {
      state.detailPost.has_voted = res.voted;
      state.detailPost.vote_count = res.vote_count;
    }
  } catch (err) {
    showToast(err.message || "Unable to update vote", "error");
  } finally {
    buttons.forEach((btn) => {
      btn.disabled = false;
    });
  }
}

function findPostById(postId) {
  if (state.detailPost && state.detailPost.id === postId) {
    return state.detailPost;
  }
  return state.posts.find((p) => p.id === postId) || null;
}

// Event Wiring
openSubmitBtn.addEventListener("click", openCreateModal);
issueModalClose.addEventListener("click", closeIssueModal);
issueModalCancel.addEventListener("click", closeIssueModal);
issueModal.addEventListener("click", (event) => {
  if (event.target === issueModal) {
    closeIssueModal();
  }
});

deleteCancelBtn.addEventListener("click", closeDeleteModal);
deleteModal.addEventListener("click", (event) => {
  if (event.target === deleteModal) {
    closeDeleteModal();
  }
});

lightboxClose.addEventListener("click", () => photoLightbox.classList.add("hidden"));
photoLightbox.addEventListener("click", (event) => {
  if (event.target === photoLightbox) {
    photoLightbox.classList.add("hidden");
  }
});

document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") {
    return;
  }
  if (!photoLightbox.classList.contains("hidden")) {
    photoLightbox.classList.add("hidden");
  } else if (!deleteModal.classList.contains("hidden")) {
    closeDeleteModal();
  } else if (!issueModal.classList.contains("hidden")) {
    closeIssueModal();
  }
});

// Photo Dropzone events
photoDropzone.addEventListener("click", (event) => {
  if (event.target.closest("#photo-remove-btn")) {
    return;
  }
  photoInput.click();
});
photoDropzone.addEventListener("keydown", (event) => {
  if (event.key === "Enter" || event.key === " ") {
    event.preventDefault();
    photoInput.click();
  }
});
photoInput.addEventListener("change", () => {
  handleSelectedPhoto(photoInput.files?.[0] || null);
});
photoRemoveBtn.addEventListener("click", (event) => {
  event.stopPropagation();
  clearPhotoSelection();
});
photoDropzone.addEventListener("dragover", (event) => {
  event.preventDefault();
  photoDropzone.classList.add("is-dragover");
});
photoDropzone.addEventListener("dragleave", () => {
  photoDropzone.classList.remove("is-dragover");
});
photoDropzone.addEventListener("drop", (event) => {
  event.preventDefault();
  photoDropzone.classList.remove("is-dragover");
  const file = event.dataTransfer?.files?.[0] || null;
  handleSelectedPhoto(file);
});

issueForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  issueModalError.classList.add("hidden");

  const payloadFields = {
    title: issueTitleInput.value.trim(),
    description: issueDescInput.value.trim(),
    category: issueCategoryInput.value,
    location: issueLocationInput.value.trim(),
    is_anonymous: issueAnonInput.checked,
  };

  const isEditing = state.editingPostId !== null;
  issueSubmitBtn.disabled = true;
  issueSubmitBtn.textContent = isEditing ? "Saving..." : "Submitting...";

  try {
    if (isEditing) {
      const updated = await apiFetch(`/api/posts/${state.editingPostId}`, {
        method: "PATCH",
        body: payloadFields,
      });
      updateFeedCardInPlace(updated);
      if (state.detailPost && state.detailPost.id === updated.id) {
        renderDetailPost(updated);
      }
      closeIssueModal();
      showToast("Issue updated", "success");
    } else {
      let requestBody;
      if (state.selectedPhotoFile) {
        const formData = new FormData();
        formData.append("title", payloadFields.title);
        formData.append("description", payloadFields.description);
        formData.append("category", payloadFields.category);
        formData.append("location", payloadFields.location);
        formData.append("is_anonymous", String(payloadFields.is_anonymous));
        formData.append("photo", state.selectedPhotoFile);
        requestBody = formData;
      } else {
        requestBody = payloadFields;
      }

      const created = await apiFetch("/api/posts", {
        method: "POST",
        body: requestBody,
      });

      closeIssueModal();

      if (!detailView.classList.contains("hidden")) {
        showToast("Issue submitted!", "success");
        openPostDetail(created.id, { pushUrl: true });
      } else if (!state.feedLoadedOnce || state.filters.q.trim()) {
        showToast("Issue submitted!", "success");
        await loadFeed(true);
      } else {
        const matchesCategory =
          !state.filters.category || created.category === state.filters.category;
        const matchesStatus =
          state.filters.status.includes(created.status);

        if (matchesCategory && matchesStatus) {
          state.posts = [created, ...state.posts];
          state.total += 1;
          if (state.hasMore) {
            state.nextOffset += 1;
          }
          feedList.prepend(buildFeedCardElement(created));
          renderFeedList({ append: true });
          showToast("Issue submitted!", "success");
        } else {
          showToast("Issue submitted (hidden by active filter)", "success");
        }
      }
    }
  } catch (err) {
    issueModalError.textContent = err.message || "Unable to save issue.";
    issueModalError.classList.remove("hidden");
  } finally {
    issueSubmitBtn.disabled = false;
    issueSubmitBtn.textContent = isEditing ? "Save Changes" : "Submit Issue";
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

    const wasInFeed = state.posts.some((p) => p.id === postId);
    if (wasInFeed) {
      state.posts = state.posts.filter((p) => p.id !== postId);
      state.total = Math.max(0, state.total - 1);
      if (state.hasMore) {
        state.nextOffset = Math.max(0, state.nextOffset - 1);
      }
      const card = feedList.querySelector(`[data-post-id="${postId}"]`);
      if (card) {
        card.remove();
      }
      if (state.feedLoadedOnce) {
        if (state.posts.length === 0 && state.hasMore) {
          await loadFeed(true);
        } else {
          renderFeedList({ append: true });
        }
      }
    } else if (state.feedLoadedOnce) {
      state.feedLoadedOnce = false;
    }

    if (state.detailPost && state.detailPost.id === postId) {
      showFeedView({ pushUrl: true });
    }
    showToast("Issue deleted", "success");
  } catch (err) {
    showToast(err.message || "Failed to delete issue", "error");
  } finally {
    deleteConfirmBtn.disabled = false;
    deleteConfirmBtn.textContent = "Delete Permanently";
  }
});

// Delegated handlers on feed & detail views
document.addEventListener("click", (event) => {
  const postLink = event.target.closest("[data-post-link]");
  if (postLink && !event.metaKey && !event.ctrlKey && !event.shiftKey) {
    event.preventDefault();
    const postId = Number(postLink.getAttribute("data-post-link"));
    if (Number.isInteger(postId) && postId > 0) {
      openPostDetail(postId, { pushUrl: true });
    }
    return;
  }

  const voteBtn = event.target.closest("[data-vote-post]");
  if (voteBtn) {
    const postId = Number(voteBtn.getAttribute("data-vote-post"));
    if (Number.isInteger(postId) && postId > 0) {
      handleVoteClick(postId);
    }
    return;
  }

  const editBtn = event.target.closest("[data-edit-post]");
  if (editBtn) {
    const postId = Number(editBtn.getAttribute("data-edit-post"));
    const post = findPostById(postId);
    if (post) {
      openEditModal(post);
    }
    return;
  }

  const deleteBtn = event.target.closest("[data-delete-post]");
  if (deleteBtn) {
    const postId = Number(deleteBtn.getAttribute("data-delete-post"));
    const post = findPostById(postId);
    if (post) {
      openDeleteModal(post);
    }
  }
});

navBrandLink.addEventListener("click", (event) => {
  if (!event.metaKey && !event.ctrlKey && !event.shiftKey) {
    event.preventDefault();
    showFeedView({ pushUrl: true });
  }
});

backToFeedBtn.addEventListener("click", () => {
  showFeedView({ pushUrl: true });
});

navLogoutBtn.addEventListener("click", async () => {
  clearSession();
  state.user = null;
  renderNavbar();
  showToast("Signed out", "info");
  if (state.detailPost) {
    await openPostDetail(state.detailPost.id, { pushUrl: false });
  } else {
    await loadFeed(true);
  }
});

// Feed filter & search bindings
let searchTimer = null;
searchInput.addEventListener("input", () => {
  window.clearTimeout(searchTimer);
  searchTimer = window.setTimeout(() => {
    state.filters.q = searchInput.value;
    updateFilterUiIndicators();
    loadFeed(true);
  }, 280);
});

categoryPills.addEventListener("click", (event) => {
  const pill = event.target.closest("[data-category]");
  if (!pill) {
    return;
  }
  state.filters.category = pill.getAttribute("data-category") || "";
  updateFilterUiIndicators();
  loadFeed(true);
});

const statusFilterControl = initStatusMultiSelect({
  dropdown: statusFilterDropdown,
  trigger: statusFilterTrigger,
  label: statusFilterLabel,
  menu: statusFilterMenu,
  onChange(selected) {
    state.filters.status = selected;
    updateFilterUiIndicators();
    loadFeed(true);
  },
});

sortSelect.addEventListener("change", () => {
  state.filters.sort = sortSelect.value;
  loadFeed(true);
});

resetFiltersBtn.addEventListener("click", () => {
  state.filters.q = "";
  state.filters.category = "";
  state.filters.status = statusFilterControl.reset();
  searchInput.value = "";
  updateFilterUiIndicators();
  loadFeed(true);
});

loadMoreBtn.addEventListener("click", () => loadFeed(false));

if ("IntersectionObserver" in window) {
  const observer = new IntersectionObserver(
    (entries) => {
      if (entries.some((entry) => entry.isIntersecting)) {
        if (detailView.classList.contains("hidden") && state.hasMore && !state.isLoadingFeed) {
          loadFeed(false);
        }
      }
    },
    { rootMargin: "240px 0px" },
  );
  observer.observe(feedSentinel);
}

function routeFromLocation() {
  const match = window.location.pathname.match(/^\/posts\/(\d+)\/?$/);
  if (match) {
    const postId = Number(match[1]);
    openPostDetail(postId, { pushUrl: false });
  } else {
    showFeedView({ pushUrl: false });
  }
}

window.addEventListener("popstate", routeFromLocation);

async function init() {
  initServedByFooter();
  renderNavbar();
  updateFilterUiIndicators();

  const [config, syncedUser] = await Promise.all([
    fetchPublicConfig(),
    syncCurrentUser(),
  ]);

  if (config && Number.isInteger(config.max_upload_mb)) {
    state.maxUploadMb = config.max_upload_mb;
    photoLimitHint.textContent = `(Optional \u2022 JPG, PNG, WebP up to ${state.maxUploadMb} MB)`;
  }

  state.user = syncedUser;
  renderNavbar();
  routeFromLocation();

  const params = new URLSearchParams(window.location.search);
  if (params.get("compose") === "1" && state.user) {
    history.replaceState({}, "", window.location.pathname);
    openCreateModal();
  }
}

init();
