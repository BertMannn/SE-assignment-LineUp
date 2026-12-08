import { isAccessToken } from './authApi.ts';

export type StoredSession = { token: string; expiresAt: number };
export type SessionStorage = {
  read(): Promise<StoredSession | null>;
  write(session: StoredSession): Promise<void>;
  clear(): Promise<void>;
};
type SecureStorage = {
  get(key: string): Promise<string | null>;
  set(key: string, value: string): Promise<void>;
  remove(key: string): Promise<void>;
};

const key = 'lineup.session.v1';

export function createSessionStorage(origin: string | undefined, secure: SecureStorage): SessionStorage {
  return {
    async read() {
      if (!origin) return null;
      const value = await secure.get(key);
      if (value === null) return null;
      try {
        const record = JSON.parse(value);
        if (record?.origin === origin && isAccessToken(record.token) &&
            typeof record.expiresAt === 'number' && Number.isFinite(record.expiresAt)) {
          return { token: record.token, expiresAt: record.expiresAt };
        }
        if (typeof record?.origin === 'string' && record.origin !== origin) return null;
      } catch {
        // Avoid retaining the native error or the stored value in a visible exception.
      }
      throw new Error('Stored session is unreadable');
    },
    async write(session) {
      if (!origin) throw new Error('Session origin is unavailable');
      await secure.set(key, JSON.stringify({
        origin, token: session.token, expiresAt: session.expiresAt,
      }));
    },
    clear: () => secure.remove(key),
  };
}
