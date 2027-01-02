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

export function OverviewPage({ user, documents, onNavigate, refreshDocuments }) {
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
