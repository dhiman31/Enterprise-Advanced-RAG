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

import { SourceList } from './SourceList.jsx';
import { Topbar } from './Topbar.jsx';
export function ChatPage({ token, conversations, activeId, setActiveId, onNewChat, refreshConversations, conversationMessages, ensureConversationLoaded, cacheConversationMessages }) {
  const [messages, setMessages] = useState([]);
  const [question, setQuestion] = useState('');
  const [topK, setTopK] = useState(5);
  const [sending, setSending] = useState(false);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [error, setError] = useState('');
  const [showSettings, setShowSettings] = useState(false);
  const bottomRef = useRef(null);
  const textareaRef = useRef(null);
  const activeIdRef = useRef(activeId);
  activeIdRef.current = activeId;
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

    const originConversationId = activeId;
    const stillViewingOrigin = () => activeIdRef.current === originConversationId;
    const userMessage = { role: 'user', content: clean, id: `local-user-${Date.now()}` };
    const baseMessages = [...messages, userMessage];
    const assistantId = `streaming-assistant-${Date.now()}`;
    const initialMessages = [
      ...baseMessages,
      {
        id: assistantId, role: 'assistant', content: '', sources: [],
        streaming: true, phase: 'Searching your authorized documents…',
      },
    ];

    setQuestion('');
    setError('');
    setSending(true);
    setMessages(initialMessages);

    let conversationId = activeId;
    let questionPersisted = false;
    let streamedAnswer = '';
    let completion = null;

    try {
      completion = await streamChat({
        token,
        body: { message: clean, conversation_id: activeId || null, top_k: topK },
        onEvent: ({ event: eventName, data }) => {
          if (eventName === 'metadata') {
            conversationId = data.conversation_id || conversationId;
            questionPersisted = Boolean(conversationId);
            if (stillViewingOrigin()) {
              setMessages((current) => current.map((message) => (
                message.id === assistantId
                  ? {
                    ...message,
                    phase: 'Generating answer…',
                    sources: data.sources || [],
                    retrieval: data.retrieval || null,
                    generation: data.generation || null,
                  }
                  : message
              )));
            }
          } else if (eventName === 'token') {
            const content = String(data.content || '');
            if (!content) return;
            streamedAnswer += content;
            if (stillViewingOrigin()) {
              setMessages((current) => current.map((message) => (
                message.id === assistantId
                  ? { ...message, content: streamedAnswer, phase: 'Generating answer…' }
                  : message
              )));
            }
          } else if (eventName === 'complete') {
            completion = data;
            conversationId = data.conversation_id || conversationId;
          }
        },
      });

      const finalResult = completion;
      if (!finalResult?.conversation_id) {
        throw new Error('The answer stream completed without a conversation ID. Please retry.');
      }
      conversationId = finalResult.conversation_id;

      const assistantMessage = {
        id: finalResult.message_id || `assistant-${Date.now()}`,
        role: 'assistant',
        content: finalResult.answer ?? streamedAnswer,
        sources: finalResult.sources || [],
        retrieval: finalResult.retrieval || null,
        generation: finalResult.generation || null,
        citation_validation: finalResult.citation_validation,
      };
      const completedMessages = [...baseMessages, assistantMessage];

      // Update IndexedDB even if the user navigated to another conversation
      // while this answer was streaming. Only update the visible chat if it is
      // still the conversation from which this request was sent.
      await cacheConversationMessages(conversationId, completedMessages);
      if (stillViewingOrigin()) setMessages(completedMessages);

      const refreshed = await refreshConversations();
      const session = Array.isArray(refreshed)
        ? refreshed.find((item) => item.id === conversationId)
        : null;
      if (session) await cacheConversationMessages(conversationId, completedMessages, session);
      if (stillViewingOrigin()) setActiveId(conversationId);
    } catch (err) {
      setQuestion(clean);
      setError(err.message || 'The answer stream failed. Please try again.');

      // The stream endpoint persists the user question before sending metadata.
      // If metadata arrived, preserve that server-backed question and reconcile
      // once with Neon in case the answer was saved just before a network drop.
      if (conversationId && questionPersisted) {
        await cacheConversationMessages(conversationId, baseMessages).catch(() => {});
        const refreshed = await refreshConversations();
        if (stillViewingOrigin()) {
          setMessages(baseMessages);
          setActiveId(conversationId);
        }
        const session = Array.isArray(refreshed)
          ? refreshed.find((item) => item.id === conversationId)
          : null;
        if (session) {
          try {
            const latestMessages = await ensureConversationLoaded(conversationId, session, true);
            if (stillViewingOrigin()) setMessages(latestMessages || baseMessages);
          } catch {
            // Keep the user's persisted question visible if a reconciliation
            // request also fails. The next app sync can refresh it.
          }
        }
      } else if (stillViewingOrigin()) {
        setMessages(baseMessages);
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
                  {message.streaming && !message.content && <div className="thinking-indicator"><span /><span /><span /> <small>{message.phase || 'Preparing your answer…'}</small></div>}
                  {message.streaming && message.content && <span className="streaming-cursor" aria-hidden="true" />}
                </div>{message.role === 'assistant' && <><SourceList sources={message.sources || []} />{message.retrieval && <div className="retrieval-footnote"><Zap size={12} /> {message.retrieval.context_count ?? message.retrieval.prompt_source_count ?? 0} passages retrieved · {message.retrieval.method || 'dense search'}</div>}</>}</div>
              </article>)}<div ref={bottomRef} /></div>
            )}
          </div>
          {error && <div className="chat-error"><X size={15} /> {error}</div>}
          <form className="composer-wrap" onSubmit={sendQuestion}>
            <div className="composer"><textarea ref={textareaRef} rows={1} maxLength={4000} value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="Ask a question about your documents…" onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendQuestion(); } }} disabled={sending} /><div className="composer-bottom"><span><ShieldCheck size={13} /> Answers use your authorized documents</span><div><small>{question.length}/4000</small><button type="submit" className="send-button" disabled={!question.trim() || sending} aria-label="Send question">{sending ? <LoaderCircle size={17} className="spin" /> : <Send size={17} />}</button></div></div></div>
            
          </form>
        </div>
        <aside className="chat-side-panel"><div className="side-panel-section"><div className="side-panel-title"><span>CONVERSATION</span><span className="active-indicator">ACTIVE</span></div><div className="side-conversation-card"><div className="side-conversation-icon"><MessageSquare size={16} /></div><div><strong>{currentConversation?.title || (activeId ? 'Current conversation' : 'New conversation')}</strong><span>{messages.length ? `${messages.length} messages` : 'Ready for your first question'}</span></div></div></div><div className="side-panel-section"><div className="side-panel-title">HOW IT WORKS</div><div className="pipeline-list"><div className="pipeline-step"><span className="pipeline-icon"><Search size={14} /></span><div><strong>Retrieve</strong><span>Find relevant authorized passages</span></div></div><div className="pipeline-connector" /><div className="pipeline-step"><span className="pipeline-icon"><Bot size={14} /></span><div><strong>Generate</strong><span>Groq creates a grounded response</span></div></div><div className="pipeline-connector" /><div className="pipeline-step"><span className="pipeline-icon"><FileText size={14} /></span><div><strong>Reference</strong><span>Review the sources behind the answer</span></div></div></div></div><div className="side-panel-note"><ShieldCheck size={16} /><p><strong>Your access is enforced.</strong> Tenant and role filters are applied by the backend on every request.</p></div></aside>
      </div>
    </>
  );
}
