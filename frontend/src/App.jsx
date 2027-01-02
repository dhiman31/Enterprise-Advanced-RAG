import { useCallback, useEffect, useRef, useState } from 'react';
import { Command, LoaderCircle } from 'lucide-react';
import { apiRequest } from './lib/api.js';
import { clearCachedConversations, deleteCachedConversationsNotIn, getAccountCacheKey, getCachedConversations, putCachedConversation } from './lib/conversationCache.js';
import { AuthScreen } from './components/AuthScreen.jsx';
import { Sidebar } from './components/Sidebar.jsx';
import { OverviewPage } from './components/OverviewPage.jsx';
import { DocumentsPage } from './components/DocumentsPage.jsx';
import { ChatPage } from './components/ChatPage.jsx';
const TOKEN_KEY = 'atlas_access_token';
function App() {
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
      </main>
    </div>
  );
}

export default App;
