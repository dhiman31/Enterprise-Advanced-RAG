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

export function Topbar({ title, subtitle, right }) {
  return <header className="topbar"><div><div className="breadcrumbs">WORKSPACE <span>/</span> {title.toUpperCase()}</div><h1>{title}</h1>{subtitle && <p>{subtitle}</p>}</div><div className="topbar-right">{right}</div></header>;
}
