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

export function SourceList({ sources = [] }) {
  const [expanded, setExpanded] = useState(false);
  if (!sources.length) return null;
  return <div className="message-sources"><button className="sources-toggle" onClick={() => setExpanded((value) => !value)}><FileText size={14} /> {sources.length} {sources.length === 1 ? 'source' : 'sources'} used <ChevronDown size={13} className={expanded ? 'rotated' : ''} /></button>{expanded && <div className="sources-list">{sources.map((source, index) => <div className="source-item" key={`${source.source_id || 'source'}-${source.document_id || index}`}><span className="source-index">{source.source_id || `S${index + 1}`}</span><div><strong>{source.filename || `Document ${String(source.document_id || '').slice(0, 8)}`}</strong><span>{source.page_number ? `Page ${source.page_number}` : Array.isArray(source.heading_path) ? source.heading_path.join(' / ') : source.file_type?.toUpperCase() || 'Indexed passage'}</span>{source.snippet && <p>{source.snippet}</p>}</div></div>)}</div>}</div>;
}
