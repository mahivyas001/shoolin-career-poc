export const API_BASE = import.meta.env.VITE_API_BASE || "http://localhost:8000";

function authHeaders(user) {
  return {
    "X-User-Id": user.id,
    "X-User-Role": user.role,
  };
}

async function parseError(resp) {
  try {
    const data = await resp.json();
    return data.detail || `Request failed (${resp.status})`;
  } catch {
    return `Request failed (${resp.status})`;
  }
}

export async function getOneDriveStatus() {
  const resp = await fetch(`${API_BASE}/auth/onedrive/status`);
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function listFiles(user, includeDeleted = false) {
  const query = includeDeleted ? "?include_deleted=true" : "";
  const resp = await fetch(`${API_BASE}/files${query}`, {
    headers: authHeaders(user),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function uploadFile(user, file) {
  const form = new FormData();
  form.append("file", file);
  const resp = await fetch(`${API_BASE}/files/upload`, {
    method: "POST",
    headers: authHeaders(user),
    body: form,
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function replaceFile(user, fileId, file) {
  const form = new FormData();
  form.append("file", file);
  const resp = await fetch(`${API_BASE}/files/${fileId}`, {
    method: "PUT",
    headers: authHeaders(user),
    body: form,
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function softDeleteFile(user, fileId) {
  const resp = await fetch(`${API_BASE}/files/${fileId}`, {
    method: "DELETE",
    headers: authHeaders(user),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function permanentDeleteFile(user, fileId) {
  const resp = await fetch(`${API_BASE}/files/${fileId}/permanent`, {
    method: "DELETE",
    headers: authHeaders(user),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function downloadFile(user, fileId, fallbackName) {
  const resp = await fetch(`${API_BASE}/files/${fileId}/download`, {
    headers: authHeaders(user),
  });
  if (!resp.ok) throw new Error(await parseError(resp));

  const disposition = resp.headers.get("Content-Disposition") || "";
  const match = disposition.match(/filename="?([^"]+)"?/i);
  const filename = match ? match[1] : fallbackName || "document.pdf";

  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
