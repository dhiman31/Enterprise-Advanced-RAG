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

export function Sidebar({ page, setPage, user, conversations, activeId, onNewChat, onSelectConversation, onLogout }) {
  const [historyOpen, setHistoryOpen] = useState(true);
  const navItems = [
    { id: 'overview', label: 'Overview', icon: LayoutDashboard },
    { id: 'chat', label: 'Ask Atlas', icon: MessageSquare },
    { id: 'documents', label: 'Documents', icon: Files },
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
