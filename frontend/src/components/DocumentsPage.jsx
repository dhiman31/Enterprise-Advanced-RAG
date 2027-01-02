import { useCallback, useEffect, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  Activity, ArrowRight, Bot, Check, CheckCircle2, ChevronDown,
  CircleHelp, Command, Database, FileText, Files, LayoutDashboard,
  LoaderCircle, LogOut, MessageSquare, MoreHorizontal, Plus, RefreshCw,
  Search, Send, ShieldCheck, Sparkles, Trash2, UploadCloud, UserRound,
  X, Zap,
} from 'lucide-react';
import { Topbar } from './Topbar.jsx';
import { apiRequest, streamChat, formatBytes, formatDate } from '../lib/api.js';
import {
  clearCachedConversations, deleteCachedConversationsNotIn, getAccountCacheKey,
  getCachedConversations, putCachedConversation,
} from '../lib/conversationCache.js';


const ROLE_OPTIONS = ['admin', 'engineering', 'employee', 'hr', 'finance'];
function initials(name = '') { return name.trim().split(/\s+/).slice(0, 2).map((part) => part[0]?.toUpperCase()).join('') || 'U'; }

export function DocumentsPage({ token, user, documents, setDocuments, refreshDocuments }) {
  const [file, setFile] = useState(null);
  const [roles, setRoles] = useState(['admin']);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState('');
  const [uploadResult, setUploadResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [listError, setListError] = useState('');
  const fileInputRef = useRef(null);

  const loadDocuments = useCallback(async () => {
    setLoading(true);
    setListError('');
    try {
      const result = await apiRequest('/api/v1/documents', { token });
      setDocuments(result.documents || []);
    } catch (err) {
      setListError(err.message);
    } finally {
      setLoading(false);
    }
  }, [token, setDocuments]);

  useEffect(() => { loadDocuments(); }, [loadDocuments]);

  const toggleRole = (role) => setRoles((current) => current.includes(role) ? current.filter((item) => item !== role) : [...current, role]);

  const upload = async (event) => {
    event.preventDefault();
    setUploadError('');
    setUploadResult(null);
    if (!file) { setUploadError('Choose a file to upload.'); return; }
    if (roles.length === 0) { setUploadError('Select at least one role that can access this document.'); return; }
    const formData = new FormData();
    formData.append('file', file);
    roles.forEach((role) => formData.append('allowed_roles', role));
    setUploading(true);
    try {
      const result = await apiRequest('/api/v1/documents/upload', { token, method: 'POST', body: formData });
      setUploadResult(result);
      setFile(null);
      if (fileInputRef.current) fileInputRef.current.value = '';
      await loadDocuments();
    } catch (err) {
      setUploadError(err.message);
    } finally {
      setUploading(false);
    }
  };

  const deleteDocument = async (document) => {
    const confirmed = window.confirm(`Delete "${document.filename}" and its indexed vectors? This cannot be undone.`);
    if (!confirmed) return;
    try {
      await apiRequest(`/api/v1/documents/${document.id}`, { token, method: 'DELETE' });
      await loadDocuments();
    } catch (err) {
      setListError(err.message);
    }
  };

  return (
    <>
      <Topbar title="Documents" subtitle="Upload, organize and control access to your knowledge base." right={<button className="btn btn-secondary" onClick={loadDocuments} disabled={loading}><RefreshCw size={15} className={loading ? 'spin' : ''} /> Refresh</button>} />
      <div className="page-content documents-layout">
        <section className="panel upload-panel">
          <div className="panel-heading"><div className="panel-icon"><UploadCloud size={18} /></div><div><h3>Upload a document</h3><p>Files are parsed, chunked, embedded and indexed by the backend.</p></div></div>
          <form onSubmit={upload}>
            <input id="document-file-input" ref={fileInputRef} type="file" accept=".pdf,.docx,.txt,.md,application/pdf,text/plain" hidden onChange={(e) => setFile(e.target.files?.[0] || null)} />
            <label htmlFor="document-file-input" className={`dropzone ${file ? 'has-file' : ''}`} onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); const dropped = e.dataTransfer.files?.[0]; if (dropped) setFile(dropped); }}>
              <span className="dropzone-icon"><UploadCloud size={22} /></span>
              {file ? <><strong className="selected-filename">{file.name}</strong><span>{formatBytes(file.size)} · Ready to upload</span></> : <><strong>Drop a file here or <span>browse</span></strong><span>PDF, DOCX, TXT or MD · up to 10 MB</span></>}
            </label>
            <div className="access-heading"><div><strong>Who can access this document?</strong><span>Only selected roles can retrieve its content.</span></div><span className="role-count">{roles.length} selected</span></div>
            <div className="role-options">{ROLE_OPTIONS.map((role) => <label key={role} className={`role-option ${roles.includes(role) ? 'checked' : ''}`}><input type="checkbox" checked={roles.includes(role)} onChange={() => toggleRole(role)} /><span className="check-box">{roles.includes(role) && <Check size={12} />}</span>{role}</label>)}</div>
            <div className="upload-foot"><span><ShieldCheck size={14} /> Tenant is taken from your login</span><button type="submit" className="btn btn-primary" disabled={uploading || !file || roles.length === 0}>{uploading ? <LoaderCircle size={16} className="spin" /> : <UploadCloud size={16} />} {uploading ? 'Processing file…' : 'Upload & index'}</button></div>
          </form>
          {uploadError && <div className="alert alert-error compact-alert"><X size={15} /> {uploadError}</div>}
          {uploadResult && <div className="upload-success"><CheckCircle2 size={18} /><div><strong>{uploadResult.filename} indexed successfully</strong><span>{uploadResult.chunk_count} chunks · {uploadResult.embedded_chunk_count} vectors · {uploadResult.embedding_model}</span></div></div>}
        </section>

        <section className="panel document-panel">
          <div className="panel-heading panel-heading-spread"><div><div className="overline">YOUR KNOWLEDGE BASE</div><h3>Indexed documents <span className="count-pill">{documents.length}</span></h3><p>Documents visible to your current role.</p></div><button className="icon-button" onClick={loadDocuments} aria-label="Refresh documents"><RefreshCw size={16} className={loading ? 'spin' : ''} /></button></div>
          {listError && <div className="alert alert-error compact-alert"><X size={15} /> {listError}</div>}
          {loading && documents.length === 0 ? <div className="empty-state"><LoaderCircle className="spin" size={22} /><span>Loading documents…</span></div> : documents.length === 0 ? <div className="empty-state"><div className="empty-state-icon"><Files size={24} /></div><strong>No documents yet</strong><span>Upload a document to give Atlas something to search.</span></div> : (
            <div className="document-table-wrap"><table className="document-table"><thead><tr><th>DOCUMENT</th><th>SIZE</th><th>ACCESS</th><th>ADDED</th><th /></tr></thead><tbody>{documents.map((document) => <tr key={document.id}><td><div className="document-name"><span className={`file-type-icon file-${document.file_type}`}><FileText size={16} /></span><div><strong title={document.filename}>{document.filename}</strong><span>{(document.file_type || '').toUpperCase()} · {document.page_count ? `${document.page_count} pages` : `${document.character_count || 0} chars`}</span></div></div></td><td className="muted-cell">{formatBytes(document.size_bytes)}</td><td><div className="role-tags">{(document.allowed_roles || []).slice(0, 3).map((role) => <span key={role}>{role}</span>)}{(document.allowed_roles || []).length > 3 && <span>+{document.allowed_roles.length - 3}</span>}</div></td><td className="muted-cell">{formatDate(document.created_at)}</td><td>{user.role === 'admin' && <button className="icon-button danger-hover" aria-label={`Delete ${document.filename}`} title="Delete document" onClick={() => deleteDocument(document)}><Trash2 size={15} /></button>}</td></tr>)}</tbody></table></div>
          )}
        </section>
      </div>
    </>
  );
}
