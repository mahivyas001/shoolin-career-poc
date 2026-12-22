import { useEffect, useRef, useState } from "react";
import {
  API_BASE,
  downloadFile,
  getOneDriveStatus,
  listFiles,
  permanentDeleteFile,
  replaceFile,
  softDeleteFile,
  uploadFile,
} from "./api";

const MOCK_USERS = [
  {
    key: "cand-1",
    label: "Candidate 1 (candidate)",
    id: "candidate-1",
    role: "candidate",
    hint: "Own files only",
  },
  {
    key: "cand-2",
    label: "Candidate 2 (candidate)",
    id: "candidate-2",
    role: "candidate",
    hint: "Own files only",
  },
  {
    key: "recruiter",
    label: "Recruiter Admin (recruiter_admin)",
    id: "recruiter-1",
    role: "recruiter_admin",
    hint: "All active · Replace & Soft Delete",
  },
  {
    key: "admin",
    label: "Admin (admin)",
    id: "admin-1",
    role: "admin",
    hint: "Full access · Permanent Delete",
  },
];

function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function getInitialTheme() {
  try {
    const saved = localStorage.getItem("theme");
    if (saved === "light" || saved === "dark") return saved;
  } catch {
    // ignore storage errors
  }
  if (typeof window !== "undefined" && window.matchMedia) {
    return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }
  return "dark";
}

export default function App() {
  const [theme, setTheme] = useState(getInitialTheme);
  const [userKey, setUserKey] = useState(MOCK_USERS[0].key);
  const currentUser = MOCK_USERS.find((u) => u.key === userKey) || MOCK_USERS[0];

  const [connected, setConnected] = useState(false);
  const [files, setFiles] = useState([]);
  const [includeDeleted, setIncludeDeleted] = useState(false);
  const [selectedFile, setSelectedFile] = useState(null);
  const [isDragging, setIsDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  // Candidate Registration Form state
  const [candName, setCandName] = useState("");
  const [candEmail, setCandEmail] = useState("");
  const [candPhone, setCandPhone] = useState("");
  const [candInfo, setCandInfo] = useState("");
  const [candResume, setCandResume] = useState(null);
  const [idempotencyKey, setIdempotencyKey] = useState(() =>
    typeof crypto !== "undefined" && crypto.randomUUID ? crypto.randomUUID() : `idem-${Date.now()}`
  );
  const candResumeRef = useRef(null);

  const uploadInputRef = useRef(null);
  const replaceInputRef = useRef(null);
  const [replaceTargetId, setReplaceTargetId] = useState(null);

  async function refreshStatus() {
    try {
      const status = await getOneDriveStatus();
      setConnected(Boolean(status.connected));
    } catch (err) {
      setError(err.message);
    }
  }

  async function refreshFiles(user = currentUser, showDeleted = includeDeleted) {
    try {
      const data = await listFiles(user, user.role === "admin" && showDeleted);
      setFiles(data);
    } catch (err) {
      setError(err.message);
    }
  }

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    try {
      localStorage.setItem("theme", theme);
    } catch {
      // ignore storage errors
    }
  }, [theme]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get("onedrive") === "connected") {
      setSuccess("OneDrive connected successfully.");
      window.history.replaceState({}, document.title, window.location.pathname);
    }
    refreshStatus();
  }, []);

  useEffect(() => {
    refreshFiles(currentUser, includeDeleted);
  }, [userKey, includeDeleted]);

  function handleConnectOneDrive() {
    window.location.href = `${API_BASE}/auth/onedrive/login`;
  }

  function clearSelectedFile() {
    setSelectedFile(null);
    if (uploadInputRef.current) uploadInputRef.current.value = "";
  }

  async function handleCandidateSubmit(e) {
    e.preventDefault();
    if (!candResume) return;
    setError("");
    setSuccess("");
    setBusy(true);
    try {
      const form = new FormData();
      form.append("name", candName);
      form.append("email", candEmail);
      form.append("contact_number", candPhone);
      if (candInfo.trim()) form.append("additional_info", candInfo.trim());
      form.append("resume", candResume);

      const resp = await fetch(`${API_BASE}/candidates`, {
        method: "POST",
        headers: {
          "X-User-Id": currentUser.id,
          "X-User-Role": currentUser.role,
          "Idempotency-Key": idempotencyKey,
        },
        body: form,
      });
      if (!resp.ok) {
        const errData = await resp.json().catch(() => ({}));
        throw new Error(errData.detail || `Registration failed (${resp.status})`);
      }
      setSuccess(`Registered candidate "${candName}" and uploaded resume.`);
      setCandName("");
      setCandEmail("");
      setCandPhone("");
      setCandInfo("");
      setCandResume(null);
      if (candResumeRef.current) candResumeRef.current.value = "";
      setIdempotencyKey(
        typeof crypto !== "undefined" && crypto.randomUUID ? crypto.randomUUID() : `idem-${Date.now()}`
      );
      await refreshFiles();
    } catch (err) {
      // Keep same idempotencyKey on failure so retries are deduplicated
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function handleUpload(e) {
    e.preventDefault();
    if (!selectedFile) return;
    setError("");
    setSuccess("");
    setBusy(true);
    try {
      await uploadFile(currentUser, selectedFile);
      setSuccess(`Uploaded "${selectedFile.name}".`);
      clearSelectedFile();
      await refreshFiles();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function handleDownload(file) {
    setError("");
    setBusy(true);
    try {
      await downloadFile(currentUser, file.id, file.original_filename);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  function triggerReplace(fileId) {
    setReplaceTargetId(fileId);
    if (replaceInputRef.current) {
      replaceInputRef.current.value = "";
      replaceInputRef.current.click();
    }
  }

  async function handleReplaceSelected(e) {
    const file = e.target.files?.[0];
    if (!file || !replaceTargetId) return;
    setError("");
    setSuccess("");
    setBusy(true);
    try {
      await replaceFile(currentUser, replaceTargetId, file);
      setSuccess(`Replaced file with "${file.name}".`);
      await refreshFiles();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
      setReplaceTargetId(null);
    }
  }

  async function handleSoftDelete(file) {
    setError("");
    setSuccess("");
    setBusy(true);
    try {
      await softDeleteFile(currentUser, file.id);
      setSuccess(`Soft-deleted "${file.original_filename}".`);
      await refreshFiles();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function handlePermanentDelete(file) {
    if (
      !window.confirm(
        `Permanently delete "${file.original_filename}" from OneDrive and Postgres? This cannot be undone.`
      )
    ) {
      return;
    }
    setError("");
    setSuccess("");
    setBusy(true);
    try {
      await permanentDeleteFile(currentUser, file.id);
      setSuccess(`Permanently deleted "${file.original_filename}".`);
      await refreshFiles();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  const canUpload = currentUser.role !== "recruiter_admin";

  return (
    <div className="container">
      <header className="topbar">
        <div className="topbar-group">
          <div className="brand">
            <span className="brand-icon" aria-hidden="true">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="M17.5 19H9a7 7 0 1 1 6.71-9h1.79a4.5 4.5 0 1 1 0 9Z" />
              </svg>
            </span>
            <h1>OneDrive Cloud Storage PoC</h1>
          </div>

          <span className={`badge ${connected ? "badge-connected" : "badge-disconnected"}`}>
            <span className="status-dot" />
            {connected ? "OneDrive Connected" : "OneDrive Disconnected"}
          </span>

          <button type="button" className="primary" onClick={handleConnectOneDrive}>
            {connected ? "Reconnect OneDrive" : "Connect OneDrive"}
          </button>
        </div>

        <div className="topbar-group">
          <label htmlFor="user-switcher" className="muted">
            Acting as:
          </label>
          <select
            id="user-switcher"
            value={userKey}
            onChange={(e) => {
              setError("");
              setSuccess("");
              setUserKey(e.target.value);
            }}
          >
            {MOCK_USERS.map((u) => (
              <option key={u.key} value={u.key}>
                {u.label}
              </option>
            ))}
          </select>
          <span className="role-hint">{currentUser.hint}</span>
          <button
            type="button"
            className="icon-btn"
            onClick={() => setTheme((prev) => (prev === "dark" ? "light" : "dark"))}
            aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
            title={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
          >
            {theme === "dark" ? (
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <circle cx="12" cy="12" r="4" />
                <path d="M12 2v2" />
                <path d="M12 20v2" />
                <path d="m4.93 4.93 1.41 1.41" />
                <path d="m17.66 17.66 1.41 1.41" />
                <path d="M2 12h2" />
                <path d="M20 12h2" />
                <path d="m6.34 17.66-1.41 1.41" />
                <path d="m19.07 4.93-1.41 1.41" />
              </svg>
            ) : (
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z" />
              </svg>
            )}
          </button>
        </div>
      </header>

      {error && (
        <div className="banner banner-error" role="alert">
          <div className="banner-content">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <circle cx="12" cy="12" r="10" />
              <line x1="12" y1="8" x2="12" y2="12" />
              <line x1="12" y1="16" x2="12.01" y2="16" />
            </svg>
            <span>{error}</span>
          </div>
          <button type="button" onClick={() => setError("")}>
            Dismiss
          </button>
        </div>
      )}

      {success && (
        <div className="banner banner-success" role="status">
          <div className="banner-content">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M22 11.08V12a10 10 0 1 1-5.93-9.14" />
              <polyline points="22 4 12 14.01 9 11.01" />
            </svg>
            <span>{success}</span>
          </div>
          <button type="button" onClick={() => setSuccess("")}>
            Dismiss
          </button>
        </div>
      )}

      {canUpload && (
        <section className="card">
          <h2>Candidate Registration</h2>
          <form onSubmit={handleCandidateSubmit} style={{ display: "grid", gap: 12 }}>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: 12 }}>
              <input
                type="text"
                placeholder="Full Name *"
                required
                disabled={busy}
                value={candName}
                onChange={(e) => setCandName(e.target.value)}
                style={{ padding: "8px 12px", borderRadius: 8, border: "1px solid var(--border-control)", background: "var(--bg-subtle)", color: "var(--text-primary)" }}
              />
              <input
                type="email"
                placeholder="Email *"
                required
                disabled={busy}
                value={candEmail}
                onChange={(e) => setCandEmail(e.target.value)}
                style={{ padding: "8px 12px", borderRadius: 8, border: "1px solid var(--border-control)", background: "var(--bg-subtle)", color: "var(--text-primary)" }}
              />
              <input
                type="tel"
                placeholder="Contact Number *"
                required
                disabled={busy}
                value={candPhone}
                onChange={(e) => setCandPhone(e.target.value)}
                style={{ padding: "8px 12px", borderRadius: 8, border: "1px solid var(--border-control)", background: "var(--bg-subtle)", color: "var(--text-primary)" }}
              />
            </div>
            <input
              type="text"
              placeholder="Additional Info (optional)"
              disabled={busy}
              value={candInfo}
              onChange={(e) => setCandInfo(e.target.value)}
              style={{ padding: "8px 12px", borderRadius: 8, border: "1px solid var(--border-control)", background: "var(--bg-subtle)", color: "var(--text-primary)" }}
            />
            <div className="upload-footer" style={{ marginTop: 4 }}>
              <input
                ref={candResumeRef}
                type="file"
                accept=".pdf,.doc,.docx"
                required
                disabled={busy}
                onChange={(e) => setCandResume(e.target.files?.[0] || null)}
              />
              <button type="submit" className="primary" disabled={!candResume || busy}>
                {busy ? "Registering..." : "Register & Upload Resume"}
              </button>
            </div>
          </form>
        </section>
      )}

      {canUpload && (
        <section className="card">
          <h2>Upload Resume (Quick)</h2>
          <form onSubmit={handleUpload}>
            <div
              className={`dropzone ${isDragging ? "dropzone-active" : ""}`}
              onClick={() => !busy && uploadInputRef.current?.click()}
              onDragOver={(e) => {
                e.preventDefault();
                if (!busy) setIsDragging(true);
              }}
              onDragLeave={() => setIsDragging(false)}
              onDrop={(e) => {
                e.preventDefault();
                setIsDragging(false);
                if (busy) return;
                const dropped = e.dataTransfer.files?.[0];
                if (dropped) setSelectedFile(dropped);
              }}
            >
              <input
                ref={uploadInputRef}
                type="file"
                style={{ display: "none" }}
                disabled={busy}
                onChange={(e) => setSelectedFile(e.target.files?.[0] || null)}
              />
              <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#60a5fa" strokeWidth="1.8">
                <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                <polyline points="17 8 12 3 7 8" />
                <line x1="12" y1="3" x2="12" y2="15" />
              </svg>
              <p className="dropzone-title">Click to browse or drag &amp; drop a file here</p>
              <p className="dropzone-sub">PDF, DOC, or DOCX up to 10 MB (validated server-side)</p>
            </div>

            <div className="upload-footer">
              <div>
                {selectedFile ? (
                  <span className="selected-file-pill">
                    <span>{selectedFile.name}</span>
                    <span className="muted tabular-nums">({formatBytes(selectedFile.size)})</span>
                    <button
                      type="button"
                      className="clear-file-btn"
                      aria-label="Clear selected file"
                      onClick={clearSelectedFile}
                    >
                      ×
                    </button>
                  </span>
                ) : (
                  <span className="muted">No file selected</span>
                )}
              </div>
              <button type="submit" className="primary" disabled={!selectedFile || busy}>
                {busy ? "Uploading..." : "Upload PDF"}
              </button>
            </div>
          </form>
        </section>
      )}

      <section className="card">
        <div className="topbar-group" style={{ justifyContent: "space-between", marginBottom: 14 }}>
          <h2 style={{ margin: 0 }}>Files</h2>
          {currentUser.role === "admin" && (
            <label className="toggle-label">
              <span className="toggle-switch">
                <input
                  type="checkbox"
                  checked={includeDeleted}
                  onChange={(e) => setIncludeDeleted(e.target.checked)}
                />
                <span className="toggle-slider" />
              </span>
              Include Soft-Deleted
            </label>
          )}
        </div>

        <input
          ref={replaceInputRef}
          type="file"
          style={{ display: "none" }}
          onChange={handleReplaceSelected}
        />

        {files.length === 0 ? (
          <div className="empty-state">
            <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
              <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
              <polyline points="14 2 14 8 20 8" />
            </svg>
            <p>No files found for {currentUser.id}.</p>
          </div>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Filename</th>
                <th>Owner</th>
                <th>Type</th>
                <th>Size</th>
                <th>Status</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {files.map((file) => (
                <tr key={file.id}>
                  <td data-label="Filename">
                    <div className="filename-cell">
                      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#60a5fa" strokeWidth="2">
                        <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                        <polyline points="14 2 14 8 20 8" />
                      </svg>
                      <span>{file.original_filename}</span>
                    </div>
                  </td>
                  <td data-label="Owner" className="muted">
                    {file.owner_id}
                  </td>
                  <td data-label="Type" className="muted">
                    {file.mime_type || "application/pdf"}
                  </td>
                  <td data-label="Size" className="tabular-nums">
                    {formatBytes(file.size_bytes)}
                  </td>
                  <td data-label="Status">
                    <span className={`badge ${file.is_deleted ? "badge-deleted" : "badge-active"}`}>
                      {file.file_status || (file.is_deleted ? "deleted" : "active")}
                    </span>
                  </td>
                  <td data-label="Actions" className="actions-cell">
                    <div className="actions">
                      <button
                        type="button"
                        className="btn-sm"
                        disabled={busy}
                        onClick={() => handleDownload(file)}
                      >
                        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                          <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                          <polyline points="7 10 12 15 17 10" />
                          <line x1="12" y1="15" x2="12" y2="3" />
                        </svg>
                        Download
                      </button>

                      {!file.is_deleted && (
                        <>
                          <button
                            type="button"
                            className="btn-sm"
                            disabled={busy}
                            onClick={() => triggerReplace(file.id)}
                          >
                            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                              <polyline points="23 4 23 10 17 10" />
                              <path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10" />
                            </svg>
                            Replace
                          </button>
                          <button
                            type="button"
                            className="btn-sm danger"
                            disabled={busy}
                            onClick={() => handleSoftDelete(file)}
                          >
                            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                              <polyline points="3 6 5 6 21 6" />
                              <path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6" />
                            </svg>
                            Soft Delete
                          </button>
                        </>
                      )}

                      {currentUser.role === "admin" && file.is_deleted && (
                        <button
                          type="button"
                          className="btn-sm danger"
                          disabled={busy}
                          onClick={() => handlePermanentDelete(file)}
                        >
                          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                            <line x1="18" y1="6" x2="6" y2="18" />
                            <line x1="6" y1="6" x2="18" y2="18" />
                          </svg>
                          Permanent Delete
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
