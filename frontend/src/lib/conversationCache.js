/**
 * Browser-side conversation cache backed by IndexedDB.
 *
 * Cache records are partitioned by the authenticated user + tenant. This keeps
 * one signed-in account's conversations from being shown to another account on
 * the same browser. The cache is cleared on logout by App.jsx.
 */

const DATABASE_NAME = 'atlas-browser-cache';
const DATABASE_VERSION = 1;
const CONVERSATION_STORE = 'conversations';

let databasePromise;

function openDatabase() {
  if (typeof indexedDB === 'undefined') {
    return Promise.reject(new Error('IndexedDB is not available in this browser.'));
  }

  if (!databasePromise) {
    databasePromise = new Promise((resolve, reject) => {
      const request = indexedDB.open(DATABASE_NAME, DATABASE_VERSION);

      request.onupgradeneeded = () => {
        const database = request.result;
        if (!database.objectStoreNames.contains(CONVERSATION_STORE)) {
          const store = database.createObjectStore(CONVERSATION_STORE, { keyPath: 'cacheKey' });
          store.createIndex('accountKey', 'accountKey', { unique: false });
        }
      };

      request.onsuccess = () => {
        const database = request.result;
        database.onversionchange = () => {
          database.close();
          databasePromise = undefined;
        };
        resolve(database);
      };

      request.onerror = () => {
        databasePromise = undefined;
        reject(request.error || new Error('Unable to open the conversation cache.'));
      };

      request.onblocked = () => {
        reject(new Error('The conversation cache is blocked by another browser tab.'));
      };
    });
  }

  return databasePromise;
}

function makeCacheKey(accountKey, conversationId) {
  return `${accountKey}::${conversationId}`;
}

export function getAccountCacheKey(user) {
  if (!user?.id || !user?.tenant_id) return null;
  return `${user.tenant_id}::${user.id}`;
}

export async function getCachedConversations(accountKey) {
  if (!accountKey) return [];
  const database = await openDatabase();

  return new Promise((resolve, reject) => {
    const transaction = database.transaction(CONVERSATION_STORE, 'readonly');
    const request = transaction.objectStore(CONVERSATION_STORE)
      .index('accountKey')
      .getAll(accountKey);

    request.onsuccess = () => resolve(Array.isArray(request.result) ? request.result : []);
    request.onerror = () => reject(request.error || new Error('Unable to read cached conversations.'));
    transaction.onabort = () => reject(transaction.error || new Error('Conversation cache read was aborted.'));
  });
}

export async function putCachedConversation(accountKey, session, messages) {
  if (!accountKey || !session?.id) return;
  const database = await openDatabase();
  const record = {
    cacheKey: makeCacheKey(accountKey, session.id),
    accountKey,
    id: session.id,
    session: {
      id: session.id,
      title: session.title || 'New conversation',
      created_at: session.created_at || null,
      updated_at: session.updated_at || null,
    },
    messages: Array.isArray(messages) ? messages : [],
    cached_at: new Date().toISOString(),
  };

  return new Promise((resolve, reject) => {
    const transaction = database.transaction(CONVERSATION_STORE, 'readwrite');
    transaction.objectStore(CONVERSATION_STORE).put(record);
    transaction.oncomplete = () => resolve();
    transaction.onerror = () => reject(transaction.error || new Error('Unable to save the conversation cache.'));
    transaction.onabort = () => reject(transaction.error || new Error('Conversation cache write was aborted.'));
  });
}

export async function deleteCachedConversationsNotIn(accountKey, conversationIds) {
  if (!accountKey) return;
  const keep = new Set(conversationIds || []);
  const records = await getCachedConversations(accountKey);
  const staleKeys = records.filter((record) => !keep.has(record.id)).map((record) => record.cacheKey);
  if (!staleKeys.length) return;

  const database = await openDatabase();
  return new Promise((resolve, reject) => {
    const transaction = database.transaction(CONVERSATION_STORE, 'readwrite');
    const store = transaction.objectStore(CONVERSATION_STORE);
    staleKeys.forEach((key) => store.delete(key));
    transaction.oncomplete = () => resolve();
    transaction.onerror = () => reject(transaction.error || new Error('Unable to prune cached conversations.'));
    transaction.onabort = () => reject(transaction.error || new Error('Conversation cache cleanup was aborted.'));
  });
}

export async function clearCachedConversations(accountKey) {
  if (!accountKey) return;
  const database = await openDatabase();
  return new Promise((resolve, reject) => {
    const transaction = database.transaction(CONVERSATION_STORE, 'readwrite');
    const request = transaction.objectStore(CONVERSATION_STORE).index('accountKey').openCursor(accountKey);
    request.onsuccess = () => {
      const cursor = request.result;
      if (cursor) {
        cursor.delete();
        cursor.continue();
      }
    };
    request.onerror = () => reject(request.error || new Error('Unable to clear cached conversations.'));
    transaction.oncomplete = () => resolve();
    transaction.onerror = () => reject(transaction.error || new Error('Unable to clear the conversation cache.'));
    transaction.onabort = () => reject(transaction.error || new Error('Conversation cache cleanup was aborted.'));
  });
}
