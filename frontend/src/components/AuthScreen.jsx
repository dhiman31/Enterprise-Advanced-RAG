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
import { apiRequest, streamChat, formatBytes, formatDate } from '../lib/api.js';
import {
  clearCachedConversations, deleteCachedConversationsNotIn, getAccountCacheKey,
  getCachedConversations, putCachedConversation,
} from '../lib/conversationCache.js';


const ROLE_OPTIONS = ['admin', 'engineering', 'employee', 'hr', 'finance'];
function initials(name = '') { return name.trim().split(/\s+/).slice(0, 2).map((part) => part[0]?.toUpperCase()).join('') || 'U'; }

export function AuthScreen({ onAuthenticated }) {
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
          
        </div>
        <div className="auth-copyright">ATLAS KNOWLEDGE WORKSPACE <span>•</span> PRIVATE BY DESIGN</div>
      </section>
    </main>
  );
}
