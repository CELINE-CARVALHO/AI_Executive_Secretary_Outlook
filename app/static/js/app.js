/**
 * AI Executive Secretary — Frontend JS
 * Handles all AJAX interactions with the Flask backend.
 */

// ── Toast Notification ────────────────────────────────────────────────────────
function showToast(message, type = "success") {
  const toast = document.getElementById("toast");
  if (!toast) return;
  toast.textContent = message;
  toast.className = `toast ${type}`;
  toast.classList.remove("hidden");
  setTimeout(() => toast.classList.add("hidden"), 4000);
}

// ── Fetch New Emails ──────────────────────────────────────────────────────────
async function fetchEmails() {
  const btn  = document.getElementById("fetchBtn");
  const text = document.getElementById("fetchBtnText");
  text.textContent = "⏳ Fetching...";
  btn.disabled = true;

  try {
    const resp = await fetch("/fetch-emails", { method: "POST" });
    const data = await resp.json();

    if (!resp.ok) throw new Error(data.error || "Request failed");

    if (data.tasks_created > 0) {
      showToast(`✅ ${data.tasks_created} new task(s) created from ${data.fetched} email(s).`);
      setTimeout(() => location.reload(), 1500);
    } else {
      showToast(`📭 No new tasks. (${data.fetched} emails checked)`, "warning");
    }
  } catch (err) {
    showToast(`❌ Error: ${err.message}`, "error");
  } finally {
    text.textContent = "📥 Fetch New Emails";
    btn.disabled = false;
  }
}

// ── Approve Modal ─────────────────────────────────────────────────────────────
function openApproveModal(taskId) {
  document.getElementById("modalTaskId").value = taskId;

  // Default start time: 1 hour from now, rounded to nearest 30 min
  const now = new Date();
  now.setHours(now.getHours() + 1);
  now.setMinutes(now.getMinutes() < 30 ? 30 : 0);
  if (now.getMinutes() === 0) now.setHours(now.getHours() + 1);

  // Format for datetime-local input (YYYY-MM-DDTHH:MM)
  const pad = n => String(n).padStart(2, "0");
  const localISO = `${now.getFullYear()}-${pad(now.getMonth()+1)}-${pad(now.getDate())}T${pad(now.getHours())}:${pad(now.getMinutes())}`;
  document.getElementById("startTime").value = localISO;

  document.getElementById("approveModal").classList.remove("hidden");
}

function closeModal() {
  document.getElementById("approveModal").classList.add("hidden");
}

async function approveTask() {
  const taskId   = document.getElementById("modalTaskId").value;
  const startRaw = document.getElementById("startTime").value;
  const duration = document.getElementById("duration").value;

  // Convert local datetime to ISO UTC string
  const startDate = new Date(startRaw);
  const startISO  = startDate.toISOString().replace("Z", "");

  try {
    const resp = await fetch(`/tasks/${taskId}/approve`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ start_time: startISO, duration_minutes: parseInt(duration) }),
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.error || "Failed to schedule task.");

    closeModal();
    const msg = data.rescheduled
      ? `📅 Task scheduled (conflict detected — moved to ${new Date(data.start).toLocaleString()})`
      : `📅 Task scheduled for ${new Date(data.start).toLocaleString()}`;
    showToast(msg);
    updateRowStatus(taskId, "Scheduled");
    setTimeout(() => location.reload(), 1800);
  } catch (err) {
    showToast(`❌ ${err.message}`, "error");
  }
}

// ── Complete Task ─────────────────────────────────────────────────────────────
async function completeTask(taskId) {
  if (!confirm("Mark this task as completed? A notification will be sent to the original sender.")) return;

  try {
    const resp = await fetch(`/tasks/${taskId}/complete`, { method: "POST" });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.error || "Failed.");

    showToast("✅ Task completed! Sender has been notified.");
    updateRowStatus(taskId, "Completed");
    setTimeout(() => location.reload(), 1800);
  } catch (err) {
    showToast(`❌ ${err.message}`, "error");
  }
}

// ── Reject Task ───────────────────────────────────────────────────────────────
async function rejectTask(taskId) {
  if (!confirm("Reject this task?")) return;

  try {
    const resp = await fetch(`/tasks/${taskId}/reject`, { method: "POST" });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.error || "Failed.");

    showToast("Task rejected.", "warning");
    updateRowStatus(taskId, "Rejected");
    setTimeout(() => location.reload(), 1500);
  } catch (err) {
    showToast(`❌ ${err.message}`, "error");
  }
}

// ── Update Row Status (optimistic UI) ────────────────────────────────────────
function updateRowStatus(taskId, newStatus) {
  const row = document.getElementById(`task-row-${taskId}`);
  if (!row) return;
  row.className = `task-row status-${newStatus.toLowerCase()}`;

  // Update the status badge
  const badge = row.querySelector(".status-badge");
  if (badge) {
    badge.textContent = newStatus;
    badge.className = `badge status-badge status-${newStatus.toLowerCase()}`;
  }

  // Remove action buttons
  const actionsCell = row.querySelector(".td-actions");
  if (actionsCell) actionsCell.innerHTML = '<span class="muted">—</span>';
}

// ── Close modal on overlay click ──────────────────────────────────────────────
document.addEventListener("DOMContentLoaded", () => {
  const overlay = document.getElementById("approveModal");
  if (overlay) {
    overlay.addEventListener("click", (e) => {
      if (e.target === overlay) closeModal();
    });
  }
});