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
import { apiRequest, formatBytes, formatDate } from './lib/api.js';
import {
  clearCachedConversations, deleteCachedConversationsNotIn, getAccountCacheKey,
  getCachedConversations, putCachedConversation,
} from './lib/conversationCache.js';

const TOKEN_KEY = 'atlas_access_token';
const ROLE_OPTIONS = ['admin', 'engineering', 'employee', 'hr', 'finance'];

function initials(name = '') {
  return name.trim().split(/\s+/).slice(0, 2).map((part) => part[0]?.toUpperCase()).join('') || 'U';
}

function AuthScreen({ onAuthenticated }) {
  const [mode, setMode] = useState('login');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [login, setLogin] = useState({ email: '', password: '' });
  const [registration, setRegistration] = useState({
    tenant_name: 'BluePeak Logistics',
    tenant_slug: 'bluepeak-logistics',
    admin_name: '',
    admin_email: '',
    password: '',
  });

  const updateRegistration = (field, value) => {
    setRegistration((current) => {
      const next = { ...current, [field]: value };
      if (field === 'tenant_name') {
        next.tenant_slug = value.toLowerCase().trim().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 60);
      }
      return next;
    });
  };

  const submitLogin = async (event) => {
    event.preventDefault();
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const result = await apiRequest('/api/v1/auth/login', { method: 'POST', body: login });
      localStorage.setItem(TOKEN_KEY, result.access_token);
      onAuthenticated(result.access_token, result.user);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const submitRegistration = async (event) => {
    event.preventDefault();
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await apiRequest('/api/v1/auth/register-tenant', { method: 'POST', body: registration });
      const result = await apiRequest('/api/v1/auth/login', {
        method: 'POST',
        body: { email: registration.admin_email, password: registration.password },
      });
      localStorage.setItem(TOKEN_KEY, result.access_token);
      onAuthenticated(result.access_token, result.user);
    } catch (err) {
      if (err.status === 409) {
        setError(`${err.message} Try signing in with the tenant administrator account instead.`);
        setLogin({ email: registration.admin_email, password: '' });
      } else {
        setError(err.message);
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="auth-layout">
      <section className="auth-story">
        <div className="brand brand-light">
          <span className="brand-mark"><Command size={19} strokeWidth={2.4} /></span>
          <span>atlas<span className="brand-dot">.</span></span>
        </div>
        <div className="story-copy">
          <div className="eyebrow eyebrow-light"><span className="eyebrow-line" /> PRIVATE KNOWLEDGE, MADE USEFUL</div>
          <h1>Make your company knowledge <em>work for you.</em></h1>
          <p>Bring your internal documents together. Ask better questions. Get answers grounded in the information your team is allowed to see.</p>
          <div className="story-points">
            <div><ShieldCheck size={17} /><span>Tenant and role-aware access</span></div>
            <div><Database size={17} /><span>Private document retrieval</span></div>
            <div><Sparkles size={17} /><span>Answers with source references</span></div>
          </div>
        </div>
        <div className="story-footer"><span className="status-dot" /> PRIVATE WORKSPACE <span className="footer-separator">/</span> GROQ-POWERED ANSWERS</div>
      </section>

      <section className="auth-panel">
        <div className="auth-topline"><span>YOUR WORKSPACE</span><span className="secure-label"><ShieldCheck size={14} /> SECURE SIGN-IN</span></div>
        <div className="auth-card">
          <div className="auth-heading">
            <div className="auth-icon"><Command size={21} /></div>
            <div>
              <h2>{mode === 'login' ? 'Welcome back' : 'Create your workspace'}</h2>
              <p>{mode === 'login' ? 'Sign in to continue to your knowledge base.' : 'Set up a tenant and its first administrator.'}</p>
            </div>
          </div>
          <div className="auth-tabs" role="tablist" aria-label="Authentication mode">
            <button className={mode === 'login' ? 'active' : ''} onClick={() => { setMode('login'); setError(''); setNotice(''); }}>Sign in</button>
            <button className={mode === 'register' ? 'active' : ''} onClick={() => { setMode('register'); setError(''); setNotice(''); }}>New workspace</button>
          </div>
          {error && <div className="alert alert-error" role="alert"><X size={16} /> <span>{error}</span></div>}
          {notice && <div className="alert alert-success"><CheckCircle2 size={16} /> <span>{notice}</span></div>}

          {mode === 'login' ? (
            <form className="form-stack" onSubmit={submitLogin}>
              <label className="field-label">Work email<input type="email" autoComplete="username" required value={login.email} onChange={(e) => setLogin({ ...login, email: e.target.value })} placeholder="you@company.com" /></label>
              <label className="field-label">Password<input type="password" autoComplete="current-password" required minLength={10} value={login.password} onChange={(e) => setLogin({ ...login, password: e.target.value })} placeholder="Enter your password" /></label>
              <button className="btn btn-primary btn-full" type="submit" disabled={busy}>{busy ? <LoaderCircle className="spin" size={17} /> : null} Sign in <ArrowRight size={16} /></button>
            </form>
          ) : (
            <form className="form-stack" onSubmit={submitRegistration}>
              <div className="form-section-label">WORKSPACE DETAILS</div>
              <label className="field-label">Company / tenant name<input required minLength={2} maxLength={120} value={registration.tenant_name} onChange={(e) => updateRegistration('tenant_name', e.target.value)} /></label>
              <label className="field-label">Workspace slug<input required minLength={2} maxLength={60} pattern="[a-z0-9-]+" value={registration.tenant_slug} onChange={(e) => setRegistration({ ...registration, tenant_slug: e.target.value })} /><small>Lowercase letters, numbers and hyphens only.</small></label>
              <div className="form-section-label form-section-spaced">ADMINISTRATOR ACCOUNT</div>
              <label className="field-label">Full name<input required minLength={2} maxLength={120} value={registration.admin_name} onChange={(e) => setRegistration({ ...registration, admin_name: e.target.value })} placeholder="Your name" /></label>
              <label className="field-label">Work email<input type="email" required value={registration.admin_email} onChange={(e) => setRegistration({ ...registration, admin_email: e.target.value })} placeholder="admin@company.com" /></label>
              <label className="field-label">Password<input type="password" required minLength={10} maxLength={128} autoComplete="new-password" value={registration.password} onChange={(e) => setRegistration({ ...registration, password: e.target.value })} placeholder="At least 10 characters" /><small>Use at least 10 characters.</small></label>
              <button className="btn btn-primary btn-full" type="submit" disabled={busy}>{busy ? <LoaderCircle className="spin" size={17} /> : null} Create workspace <ArrowRight size={16} /></button>
            </form>
          )}
          <div className="auth-footnote"><ShieldCheck size={14} /> Your Groq API key stays on the backend. Never enter it here.</div>
        </div>
        <div className="auth-copyright">ATLAS KNOWLEDGE WORKSPACE <span>•</span> PRIVATE BY DESIGN</div>
      </section>
    </main>
  );
}

function Sidebar({ page, setPage, user, conversations, activeId, onNewChat, onSelectConversation, onLogout }) {
  const [historyOpen, setHistoryOpen] = useState(true);
  const navItems = [
    { id: 'overview', label: 'Overview', icon: LayoutDashboard },
    { id: 'chat', label: 'Ask Atlas', icon: MessageSquare },
    { id: 'documents', label: 'Documents', icon: Files },
    { id: 'retrieval', label: 'Retrieval lab', icon: Search },
  ];
  return (
    <aside className="sidebar">
      <div className="sidebar-brand">
        <span className="brand-mark"><Command size={18} strokeWidth={2.4} /></span>
        <span>atlas<span className="brand-dot">.</span></span>
      </div>
      <div className="workspace-switcher">
        <div className="workspace-avatar">{initials(user.tenant_name)}</div>
        <div className="workspace-meta"><strong>{user.tenant_name}</strong><span>Workspace</span></div>
        <ChevronDown size={15} />
      </div>
      <div className="sidebar-label">WORKSPACE</div>
      <nav className="main-nav" aria-label="Main navigation">
        {navItems.map(({ id, label, icon: Icon }) => (
          <button key={id} className={`nav-item ${page === id ? 'selected' : ''}`} onClick={() => setPage(id)}>
            <Icon size={17} /><span>{label}</span>{id === 'documents' && <span className="nav-trailing">↗</span>}
          </button>
        ))}
      </nav>
      <div className="history-header">
        <span className="sidebar-label">RECENT CHATS</span>
        <button className="icon-button small" aria-label="Toggle chat history" onClick={() => setHistoryOpen((open) => !open)}><ChevronDown size={15} className={historyOpen ? '' : 'rotated'} /></button>
      </div>
      {historyOpen && <div className="conversation-list">
        {conversations.length === 0 ? <div className="empty-history">Your conversations will appear here.</div> : conversations.map((conversation) => (
          <button key={conversation.id} className={`conversation-link ${activeId === conversation.id ? 'active' : ''}`} title={conversation.title} onClick={() => onSelectConversation(conversation.id)}>
            <MessageSquare size={14} /><span>{conversation.title || 'New conversation'}</span>
          </button>
        ))}
      </div>}
      <div className="sidebar-bottom">
        <div className="sidebar-status"><span className="status-dot" /><span>API connection checked live</span></div>
        <div className="user-card">
          <div className="user-avatar">{initials(user.full_name)}</div>
          <div className="user-meta"><strong>{user.full_name}</strong><span>{user.role} · {user.email}</span></div>
          <button className="icon-button logout-button" onClick={onLogout} aria-label="Sign out" title="Sign out"><LogOut size={16} /></button>
        </div>
      </div>
    </aside>
  );
}

function Topbar({ title, subtitle, right }) {
  return <header className="topbar"><div><div className="breadcrumbs">WORKSPACE <span>/</span> {title.toUpperCase()}</div><h1>{title}</h1>{subtitle && <p>{subtitle}</p>}</div><div className="topbar-right">{right}</div></header>;
}

function OverviewPage({ user, documents, onNavigate, refreshDocuments }) {
  const roleDescription = user.role === 'admin' ? 'Administrator access' : `${user.role} role access`;
  return (
    <>
      <Topbar title="Overview" subtitle="Your team's private knowledge, in one place." right={<button className="btn btn-secondary" onClick={refreshDocuments}><RefreshCw size={15} /> Refresh</button>} />
      <div className="page-content">
        <section className="welcome-banner">
          <div className="welcome-text"><div className="eyebrow"><span className="eyebrow-line" /> YOUR KNOWLEDGE WORKSPACE</div><h2>Good to have you here, {user.full_name.split(' ')[0]}.</h2><p>Upload your team's documents and start asking questions. Atlas retrieves relevant passages before generating an answer.</p><div className="welcome-actions"><button className="btn btn-primary" onClick={() => onNavigate('documents')}><UploadCloud size={16} /> Add documents</button><button className="btn btn-ghost" onClick={() => onNavigate('chat')}>Open assistant <ArrowRight size={16} /></button></div></div>
          <div className="welcome-art"><div className="orbit orbit-one" /><div className="orbit orbit-two" /><div className="orb-core"><Sparkles size={28} /></div><div className="float-card float-card-a"><FileText size={15} /><span>Internal docs</span><CheckCircle2 size={14} /></div><div className="float-card float-card-b"><Bot size={15} /><span>Grounded answers</span></div></div>
        </section>
        <div className="stats-grid">
          <div className="stat-card"><div className="stat-icon stat-blue"><Files size={18} /></div><div className="stat-label">AVAILABLE DOCUMENTS</div><div className="stat-value">{documents.length}</div><div className="stat-note">Visible to your current role</div></div>
          <div className="stat-card"><div className="stat-icon stat-purple"><ShieldCheck size={18} /></div><div className="stat-label">ACCESS LEVEL</div><div className="stat-value stat-value-text">{user.role}</div><div className="stat-note">{roleDescription}</div></div>
          <div className="stat-card"><div className="stat-icon stat-green"><Activity size={18} /></div><div className="stat-label">RETRIEVAL MODE</div><div className="stat-value stat-value-text">Dense search</div><div className="stat-note">Tenant and role filtered</div></div>
        </div>
        <div className="section-heading"><div><h3>Get started</h3><p>A simple path from documents to useful answers.</p></div></div>
        <div className="steps-grid">
          <button className="step-card" onClick={() => onNavigate('documents')}><div className="step-number">01</div><div className="step-icon"><UploadCloud size={19} /></div><h4>Bring in your knowledge</h4><p>Upload PDF, DOCX, TXT or Markdown files. Set which roles can access each one.</p><span className="step-link">Manage documents <ArrowRight size={14} /></span></button>
          <button className="step-card" onClick={() => onNavigate('retrieval')}><div className="step-number">02</div><div className="step-icon"><Search size={19} /></div><h4>Check what gets retrieved</h4><p>Test a query and inspect the passages your retriever finds before generation.</p><span className="step-link">Open retrieval lab <ArrowRight size={14} /></span></button>
          <button className="step-card" onClick={() => onNavigate('chat')}><div className="step-number">03</div><div className="step-icon"><Sparkles size={19} /></div><h4>Ask grounded questions</h4><p>Chat with your authorized documents and inspect the sources used in each answer.</p><span className="step-link">Ask Atlas <ArrowRight size={14} /></span></button>
        </div>
        {documents.length === 0 && <div className="inline-notice"><CircleHelp size={17} /><div><strong>Your workspace is empty.</strong><span>Upload at least one document before testing retrieval or chat.</span></div><button className="text-button" onClick={() => onNavigate('documents')}>Upload now <ArrowRight size={14} /></button></div>}
      </div>
    </>
  );
}

function DocumentsPage({ token, user, documents, setDocuments, refreshDocuments }) {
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

function SourceList({ sources = [] }) {
  const [expanded, setExpanded] = useState(false);
  if (!sources.length) return null;
  return <div className="message-sources"><button className="sources-toggle" onClick={() => setExpanded((value) => !value)}><FileText size={14} /> {sources.length} {sources.length === 1 ? 'source' : 'sources'} used <ChevronDown size={13} className={expanded ? 'rotated' : ''} /></button>{expanded && <div className="sources-list">{sources.map((source, index) => <div className="source-item" key={`${source.source_id || 'source'}-${source.document_id || index}`}><span className="source-index">{source.source_id || `S${index + 1}`}</span><div><strong>{source.filename || `Document ${String(source.document_id || '').slice(0, 8)}`}</strong><span>{source.page_number ? `Page ${source.page_number}` : Array.isArray(source.heading_path) ? source.heading_path.join(' / ') : source.file_type?.toUpperCase() || 'Indexed passage'}</span>{source.snippet && <p>{source.snippet}</p>}</div></div>)}</div>}</div>;
}

function ChatPage({ token, conversations, activeId, setActiveId, onNewChat, refreshConversations, conversationMessages, ensureConversationLoaded, cacheConversationMessages }) {
  const [messages, setMessages] = useState([]);
  const [question, setQuestion] = useState('');
  const [topK, setTopK] = useState(5);
  const [sending, setSending] = useState(false);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [error, setError] = useState('');
  const [showSettings, setShowSettings] = useState(false);
  const bottomRef = useRef(null);
  const textareaRef = useRef(null);
  useEffect(() => {
    let alive = true;
    if (!activeId) {
      setMessages([]);
      setLoadingHistory(false);
      return () => { alive = false; };
    }

    // A conversation already hydrated into app state is displayed immediately.
    // Selecting it again never triggers another network request.
    if (Object.prototype.hasOwnProperty.call(conversationMessages, activeId)) {
      setMessages(conversationMessages[activeId] || []);
      setLoadingHistory(false);
      setError('');
      return () => { alive = false; };
    }

    setLoadingHistory(true);
    setError('');
    ensureConversationLoaded(activeId)
      .then((loadedMessages) => { if (alive) setMessages(loadedMessages || []); })
      .catch((err) => { if (alive) setError(err.message); })
      .finally(() => { if (alive) setLoadingHistory(false); });
    return () => { alive = false; };
  }, [activeId, conversationMessages, ensureConversationLoaded]);

  useEffect(() => { bottomRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }); }, [messages, sending]);

  const sendQuestion = async (event) => {
    event?.preventDefault();
    const clean = question.trim();
    if (!clean || sending) return;
    setQuestion('');
    setError('');
    setSending(true);
    const optimisticMessages = [
      ...messages,
      { role: 'user', content: clean, id: `local-${Date.now()}` },
    ];
    setMessages(optimisticMessages);
    try {
      const result = await apiRequest('/api/v1/chat', {
        token,
        method: 'POST',
        body: { message: clean, conversation_id: activeId || null, top_k: topK },
      });
      const conversationId = result.conversation_id;
      const completedMessages = [...optimisticMessages, {
        role: 'assistant', content: result.answer, sources: result.sources || [],
        sufficient_evidence: result.sufficient_evidence, retrieval: result.retrieval,
        citation_status: result.citation_status, id: `answer-${Date.now()}`,
      }];
      setMessages(completedMessages);
      await cacheConversationMessages(conversationId, completedMessages);
      setActiveId(conversationId);
      const refreshed = await refreshConversations();
      const session = Array.isArray(refreshed) ? refreshed.find((item) => item.id === conversationId) : null;
      if (session) await cacheConversationMessages(conversationId, completedMessages, session);
    } catch (err) {
      // The backend may have persisted the user turn before the model failed.
      // Keep the question visible and refresh the conversation list for recovery.
      setQuestion(clean);
      setError(err.message);
      const refreshed = await refreshConversations();
      if (!activeId && Array.isArray(refreshed)) {
        const saved = refreshed.find((item) => item.title === clean.slice(0, 100));
        if (saved) setActiveId(saved.id);
      }
    } finally {
      setSending(false);
      textareaRef.current?.focus();
    }
  };

  const currentConversation = conversations.find((item) => item.id === activeId);
  const hasMessages = messages.length > 0;

  return (
    <>
      <Topbar title="Ask Atlas" subtitle="Ask questions. Get answers grounded in your authorized documents." right={<><button className="btn btn-secondary topbar-new-chat" onClick={onNewChat}><Plus size={15} /> New chat</button><div className="topbar-settings-wrap"><button className={`icon-button ${showSettings ? 'icon-active' : ''}`} aria-label="Chat settings" onClick={() => setShowSettings((v) => !v)}><MoreHorizontal size={18} /></button>{showSettings && <div className="settings-popover"><strong>Retrieval settings</strong><label>Context count <select value={topK} onChange={(e) => setTopK(Number(e.target.value))}>{[3, 5, 7, 10].map((n) => <option key={n} value={n}>{n} sources</option>)}</select></label><span>Controls how many passages are retrieved for each question.</span></div>}</div></>} />
      <div className="chat-layout">
        <div className="chat-main">
          <div className={`chat-scroll ${hasMessages ? 'has-messages' : ''}`}>
            {loadingHistory ? <div className="chat-loading"><LoaderCircle size={20} className="spin" /> Loading conversation…</div> : !hasMessages ? (
              <div className="chat-empty">
                <div className="chat-orb"><Sparkles size={26} /></div>
                <div className="eyebrow"><span className="eyebrow-line" /> YOUR KNOWLEDGE ASSISTANT</div>
                <h2>{currentConversation?.title ? currentConversation.title : 'What would you like to know?'}</h2>
                <p>Ask a question about your company's documents. Atlas searches only the information your account is authorized to access.</p>
                <div className="suggestion-grid">{[
                  'Summarize the key policies in my documents.',
                  'What are the most important engineering standards?',
                  'What should I know about incident response?',
                ].map((suggestion) => <button key={suggestion} onClick={() => { setQuestion(suggestion); textareaRef.current?.focus(); }}>{suggestion}<ArrowRight size={14} /></button>)}</div>
              </div>
            ) : (
              <div className="message-list">{messages.map((message, index) => <article key={message.id || `${message.role}-${index}`} className={`message-row ${message.role === 'user' ? 'user-message' : 'assistant-message'}`}>
                <div className={`message-avatar ${message.role === 'user' ? 'human-avatar' : 'ai-avatar'}`}>{message.role === 'user' ? <UserRound size={16} /> : <Sparkles size={16} />}</div>
                <div className="message-body"><div className="message-author">{message.role === 'user' ? 'You' : 'Atlas'} <span>{message.role === 'assistant' && message.sufficient_evidence === false ? '· Limited evidence' : ''}</span></div><div className={`message-content ${message.role === 'user' ? 'user-content' : ''}`}>
                  {message.role === 'assistant' ? <ReactMarkdown remarkPlugins={[remarkGfm]}>{message.content || ''}</ReactMarkdown> : <p>{message.content}</p>}
                </div>{message.role === 'assistant' && <><SourceList sources={message.sources || []} />{message.retrieval && <div className="retrieval-footnote"><Zap size={12} /> {message.retrieval.context_count ?? message.retrieval.prompt_source_count ?? 0} passages retrieved · {message.retrieval.method || 'dense search'}</div>}</>}</div>
              </article>)}{sending && <div className="message-row assistant-message"><div className="message-avatar ai-avatar"><Sparkles size={16} /></div><div className="message-body"><div className="message-author">Atlas</div><div className="thinking-indicator"><span /><span /><span /> <small>Searching your knowledge base…</small></div></div></div>}<div ref={bottomRef} /></div>
            )}
          </div>
          {error && <div className="chat-error"><X size={15} /> {error}</div>}
          <form className="composer-wrap" onSubmit={sendQuestion}>
            <div className="composer"><textarea ref={textareaRef} rows={1} maxLength={4000} value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="Ask a question about your documents…" onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendQuestion(); } }} disabled={sending} /><div className="composer-bottom"><span><ShieldCheck size={13} /> Answers use your authorized documents</span><div><small>{question.length}/4000</small><button type="submit" className="send-button" disabled={!question.trim() || sending} aria-label="Send question">{sending ? <LoaderCircle size={17} className="spin" /> : <Send size={17} />}</button></div></div></div>
            <div className="composer-disclaimer">Atlas can make mistakes. Verify important information against the cited source documents.</div>
          </form>
        </div>
        <aside className="chat-side-panel"><div className="side-panel-section"><div className="side-panel-title"><span>CONVERSATION</span><span className="active-indicator">ACTIVE</span></div><div className="side-conversation-card"><div className="side-conversation-icon"><MessageSquare size={16} /></div><div><strong>{currentConversation?.title || (activeId ? 'Current conversation' : 'New conversation')}</strong><span>{messages.length ? `${messages.length} messages` : 'Ready for your first question'}</span></div></div></div><div className="side-panel-section"><div className="side-panel-title">HOW IT WORKS</div><div className="pipeline-list"><div className="pipeline-step"><span className="pipeline-icon"><Search size={14} /></span><div><strong>Retrieve</strong><span>Find relevant authorized passages</span></div></div><div className="pipeline-connector" /><div className="pipeline-step"><span className="pipeline-icon"><Bot size={14} /></span><div><strong>Generate</strong><span>Groq creates a grounded response</span></div></div><div className="pipeline-connector" /><div className="pipeline-step"><span className="pipeline-icon"><FileText size={14} /></span><div><strong>Reference</strong><span>Review the sources behind the answer</span></div></div></div></div><div className="side-panel-note"><ShieldCheck size={16} /><p><strong>Your access is enforced.</strong> Tenant and role filters are applied by the backend on every request.</p></div></aside>
      </div>
    </>
  );
}

function RetrievalPage({ token }) {
  const [query, setQuery] = useState('');
  const [topK, setTopK] = useState(5);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState(null);
  const submit = async (event) => {
    event.preventDefault();
    if (query.trim().length < 2) return;
    setBusy(true); setError(''); setResult(null);
    try {
      const response = await apiRequest('/api/v1/retrieval/search', { token, method: 'POST', body: { query: query.trim(), top_k: topK } });
      setResult(response);
    } catch (err) { setError(err.message); }
    finally { setBusy(false); }
  };
  return (
    <>
      <Topbar title="Retrieval lab" subtitle="Inspect the evidence Atlas finds before the language model sees it." />
      <div className="page-content retrieval-page">
        <section className="panel retrieval-query-panel"><div className="panel-heading"><div className="panel-icon"><Search size={18} /></div><div><h3>Test a retrieval query</h3><p>This calls the retrieval endpoint only. No LLM generation is involved.</p></div></div><form onSubmit={submit}><label className="field-label">Search query<textarea rows={3} value={query} onChange={(e) => setQuery(e.target.value)} placeholder="e.g. What approvals are required before merging an authentication change?" maxLength={2000} /></label><div className="retrieval-form-footer"><label className="field-label inline-field">Results to retrieve<select value={topK} onChange={(e) => setTopK(Number(e.target.value))}>{[3, 5, 10, 15, 20].map((n) => <option key={n}>{n}</option>)}</select></label><button className="btn btn-primary" type="submit" disabled={busy || query.trim().length < 2}>{busy ? <LoaderCircle size={16} className="spin" /> : <Search size={16} />} Run retrieval <ArrowRight size={15} /></button></div></form>{error && <div className="alert alert-error compact-alert"><X size={15} /> {error}</div>}</section>
        {result && <section className="retrieval-results"><div className="results-heading"><div><div className="overline">RETRIEVAL OUTPUT</div><h3>{result.context_count ?? result.contexts?.length ?? 0} contexts found</h3><p>Query: “{result.query}”</p></div><div className="result-metrics"><div><strong>{result.search_hit_count ?? '—'}</strong><span>Vector hits</span></div><div><strong>{result.context_count ?? result.contexts?.length ?? 0}</strong><span>Final contexts</span></div></div></div>{!result.contexts?.length ? <div className="empty-state panel"><div className="empty-state-icon"><Search size={23} /></div><strong>No matching passages found</strong><span>Try rephrasing the query or upload more relevant documents.</span></div> : <div className="context-list">{result.contexts.map((context, index) => <article className="context-card" key={context.context_id || index}><div className="context-rank">{String(index + 1).padStart(2, '0')}</div><div className="context-content"><div className="context-meta"><strong>{context.filename}</strong><span>{context.page_number ? `Page ${context.page_number}` : context.file_type?.toUpperCase()}</span>{Array.isArray(context.heading_path) && context.heading_path.length > 0 && <span>{context.heading_path.join(' / ')}</span>}</div><p>{context.text}</p><div className="context-footer"><span>Context {context.context_id?.slice(0, 8) || index + 1}</span><span className="score-label">Cosine score <strong>{Number(context.score || 0).toFixed(4)}</strong></span></div></div></article>)}</div>}</section>}
        {!result && <div className="retrieval-help"><div className="retrieval-help-icon"><Activity size={19} /></div><div><strong>Why use the retrieval lab?</strong><p>It separates retrieval quality from answer generation. When a chat answer is weak, inspect whether the correct source passages are present here before changing your prompt or model.</p></div></div>}
      </div>
    </>
  );
}

export default function App() {
  const [token, setToken] = useState(() => localStorage.getItem(TOKEN_KEY) || '');
  const [user, setUser] = useState(null);
  const [checkingAuth, setCheckingAuth] = useState(Boolean(localStorage.getItem(TOKEN_KEY)));
  const [page, setPage] = useState('overview');
  const [documents, setDocuments] = useState([]);
  const [conversations, setConversations] = useState([]);
  const [conversationMessages, setConversationMessages] = useState({});
  const [activeId, setActiveId] = useState(null);
  const [apiHealthy, setApiHealthy] = useState(null);
  const conversationMessagesRef = useRef({});
  const conversationLoadPromises = useRef(new Map());
  const historySyncPromises = useRef(new Map());
  const conversationsRef = useRef(conversations);
  const accountCacheKeyRef = useRef(null);

  // Keep refs synchronized so asynchronous preload workers always see the latest cache.
  conversationMessagesRef.current = conversationMessages;
  conversationsRef.current = conversations;
  accountCacheKeyRef.current = getAccountCacheKey(user);

  const logout = useCallback(() => {
    const accountKey = accountCacheKeyRef.current;
    // Prevent any in-flight preload from writing new private data after logout.
    accountCacheKeyRef.current = null;
    if (accountKey) {
      clearCachedConversations(accountKey).catch((error) => {
        console.warn('Could not clear this account conversation cache:', error);
      });
    }
    localStorage.removeItem(TOKEN_KEY);
    setToken('');
    setUser(null);
    setDocuments([]);
    setConversations([]);
    setConversationMessages({});
    conversationMessagesRef.current = {};
    conversationLoadPromises.current.clear();
    historySyncPromises.current.clear();
    setActiveId(null);
    setPage('overview');
  }, []);

  useEffect(() => {
    const onExpired = () => logout();
    window.addEventListener('atlas:auth-expired', onExpired);
    return () => window.removeEventListener('atlas:auth-expired', onExpired);
  }, [logout]);

  useEffect(() => {
    if (!token) { setCheckingAuth(false); return; }
    let alive = true;
    setCheckingAuth(true);
    apiRequest('/api/v1/auth/me', { token })
      .then((profile) => { if (alive) setUser(profile); })
      .catch(() => { if (alive) logout(); })
      .finally(() => { if (alive) setCheckingAuth(false); });
    return () => { alive = false; };
  }, [token, logout]);

  const refreshDocuments = useCallback(async () => {
    if (!token) return;
    try {
      const result = await apiRequest('/api/v1/documents', { token });
      setDocuments(result.documents || []);
    } catch { /* page-specific UI reports its own errors */ }
  }, [token]);

  const refreshConversations = useCallback(async () => {
    if (!token) return [];
    try {
      const result = await apiRequest('/api/v1/chat/sessions', { token });
      const items = result.sessions || [];
      setConversations(items);
      return items;
    } catch {
      // Keep the IndexedDB-backed history visible when the API is temporarily unavailable.
      return [];
    }
  }, [token]);

  const cacheConversationMessages = useCallback(async (conversationId, messages, sessionOverride = null) => {
    if (!conversationId) return;
    const nextMessages = Array.isArray(messages) ? messages : [];
    const nextMap = {
      ...conversationMessagesRef.current,
      [conversationId]: nextMessages,
    };
    conversationMessagesRef.current = nextMap;
    setConversationMessages(nextMap);

    const accountKey = accountCacheKeyRef.current;
    if (!accountKey) return;
    const session = sessionOverride
      || conversationsRef.current.find((item) => item.id === conversationId)
      || { id: conversationId, title: 'New conversation' };
    try {
      await putCachedConversation(accountKey, session, nextMessages);
    } catch (error) {
      // In-memory navigation remains functional even when browser storage is unavailable.
      console.warn('Could not persist this conversation in IndexedDB:', error);
    }
  }, []);

  const ensureConversationLoaded = useCallback((conversationId, sessionMeta = null, force = false) => {
    if (!conversationId) return Promise.resolve([]);
    const currentMap = conversationMessagesRef.current;
    if (!force && Object.prototype.hasOwnProperty.call(currentMap, conversationId)) {
      return Promise.resolve(currentMap[conversationId] || []);
    }
    if (conversationLoadPromises.current.has(conversationId)) {
      return conversationLoadPromises.current.get(conversationId);
    }

    const request = apiRequest(`/api/v1/chat/sessions/${conversationId}`, { token })
      .then(async (result) => {
        const serverMessages = result.messages || [];
        // Preserve client-only metadata (such as source cards) for matching messages.
        const cachedMessages = conversationMessagesRef.current[conversationId] || [];
        const unmatched = [...cachedMessages];
        const mergedMessages = serverMessages.map((message) => {
          const cachedIndex = unmatched.findIndex((candidate) => (
            candidate.role === message.role && candidate.content === message.content
          ));
          const cached = cachedIndex >= 0 ? unmatched.splice(cachedIndex, 1)[0] : {};
          return {
            ...cached,
            ...message,
            sources: message.sources || cached.sources || [],
            sufficient_evidence: message.sufficient_evidence ?? cached.sufficient_evidence,
            retrieval: message.retrieval ?? cached.retrieval,
            citation_status: message.citation_status ?? cached.citation_status,
          };
        });
        await cacheConversationMessages(conversationId, mergedMessages, sessionMeta);
        return mergedMessages;
      })
      .finally(() => conversationLoadPromises.current.delete(conversationId));

    conversationLoadPromises.current.set(conversationId, request);
    return request;
  }, [token, cacheConversationMessages]);

  const loadConversationHistory = useCallback(async () => {
    const accountKey = accountCacheKeyRef.current;
    if (!token || !accountKey) return [];
    if (historySyncPromises.current.has(accountKey)) {
      return historySyncPromises.current.get(accountKey);
    }

    const syncPromise = (async () => {
      // Hydrate immediately from the local browser cache. This also supports
      // temporarily offline access to conversations that were previously opened.
      let cachedRecords = [];
      try {
        cachedRecords = await getCachedConversations(accountKey);
        const cachedSummaries = cachedRecords
          .map((record) => record.session)
          .filter((session) => session?.id)
          .sort((left, right) => new Date(right.updated_at || right.created_at || 0) - new Date(left.updated_at || left.created_at || 0));
        const cachedMap = Object.fromEntries(
          cachedRecords.filter((record) => record?.id).map((record) => [record.id, record.messages || []]),
        );
        setConversations(cachedSummaries);
        conversationMessagesRef.current = cachedMap;
        setConversationMessages(cachedMap);
      } catch (error) {
        console.warn('Could not read the browser conversation cache:', error);
      }

      // Load the full session index from the API, then fetch only histories that
      // are missing locally or whose updated_at has changed since the last sync.
      try {
        const result = await apiRequest('/api/v1/chat/sessions', { token });
        const sessions = result.sessions || [];
        setConversations(sessions);
        const cachedById = new Map(cachedRecords.map((record) => [record.id, record]));
        try {
          await deleteCachedConversationsNotIn(accountKey, sessions.map((session) => session.id));
        } catch (error) {
          console.warn('Could not prune deleted conversations from browser cache:', error);
        }

        const staleSessions = sessions.filter((session) => {
          const cached = cachedById.get(session.id);
          return !cached || String(cached.session?.updated_at || '') !== String(session.updated_at || '');
        });

        // Limit concurrency so a user with a long history does not burst the API.
        let nextIndex = 0;
        const worker = async () => {
          while (nextIndex < staleSessions.length) {
            const session = staleSessions[nextIndex++];
            try {
              await ensureConversationLoaded(session.id, session, true);
            } catch (error) {
              // Do not discard an older cached copy when an individual refresh fails.
              console.warn(`Could not refresh conversation ${session.id}:`, error);
            }
          }
        };
        await Promise.all(Array.from(
          { length: Math.min(4, staleSessions.length) },
          () => worker(),
        ));
        return sessions;
      } catch (error) {
        // Cached history is still available if the backend is offline.
        console.warn('Could not synchronize conversation history:', error);
        return cachedRecords.map((record) => record.session).filter(Boolean);
      }
    })();

    historySyncPromises.current.set(accountKey, syncPromise);
    try {
      return await syncPromise;
    } finally {
      historySyncPromises.current.delete(accountKey);
    }
  }, [token, ensureConversationLoaded]);

  useEffect(() => {
    if (!token || !user) return;
    let alive = true;
    apiRequest('/health')
      .then((result) => { if (alive) setApiHealthy(result.status === 'ok'); })
      .catch(() => { if (alive) setApiHealthy(false); });
    refreshDocuments();
    loadConversationHistory();
    return () => { alive = false; };
  }, [token, user, refreshDocuments, loadConversationHistory]);

  const handleAuthenticated = (newToken, profile) => {
    setToken(newToken);
    setUser(profile);
    setPage('overview');
    setApiHealthy(true);
  };

  const newChat = () => { setActiveId(null); setPage('chat'); };
  const selectConversation = (id) => { setActiveId(id); setPage('chat'); };

  if (checkingAuth) return <div className="boot-screen"><div className="boot-mark"><Command size={23} /></div><LoaderCircle className="spin" size={18} /><span>Opening your workspace…</span></div>;
  if (!token || !user) return <AuthScreen onAuthenticated={handleAuthenticated} />;

  return (
    <div className="app-shell">
      <Sidebar page={page} setPage={setPage} user={user} conversations={conversations} activeId={activeId} onNewChat={newChat} onSelectConversation={selectConversation} onLogout={logout} />
      <main className="main-area">
        <div className="connection-pill"><span className={apiHealthy === false ? 'status-dot status-red' : 'status-dot'} />{apiHealthy === false ? 'API unavailable' : 'Connected'}</div>
        {page === 'overview' && <OverviewPage user={user} documents={documents} onNavigate={setPage} refreshDocuments={refreshDocuments} />}
        {page === 'documents' && <DocumentsPage token={token} user={user} documents={documents} setDocuments={setDocuments} refreshDocuments={refreshDocuments} />}
        {page === 'chat' && <ChatPage
          token={token}
          conversations={conversations}
          activeId={activeId}
          setActiveId={setActiveId}
          onNewChat={newChat}
          refreshConversations={refreshConversations}
          conversationMessages={conversationMessages}
          ensureConversationLoaded={ensureConversationLoaded}
          cacheConversationMessages={cacheConversationMessages}
        />}
        {page === 'retrieval' && <RetrievalPage token={token} />}
      </main>
    </div>
  );
}
