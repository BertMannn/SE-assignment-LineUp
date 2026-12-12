import { isObject, isUuid } from './authApi.ts';
import { isJoinIntent, type JoinIntent } from './enrollmentApi.ts';

export type EnrollmentStorage = {
  read(owner: string): Promise<JoinIntent[]>;
  write(owner: string, intents: JoinIntent[]): Promise<void>;
};

export function createEnrollmentStorage(origin: string | undefined, secure: {
  get(key: string): Promise<string | null>;
  set(key: string, value: string): Promise<void>;
  remove(key: string): Promise<void>;
}): EnrollmentStorage {
  let tail = Promise.resolve();
  function queue<T>(task: () => Promise<T>): Promise<T> {
    const result = tail.then(task);
    tail = result.then(() => {}, () => {});
    return result;
  }
  function key(owner: string) {
    if (!origin || !isUuid(owner)) throw new Error('Enrollment storage is unavailable');
    const scope = Array.from(origin, character => character.charCodeAt(0).toString(16).padStart(4, '0')).join('');
    return `lineup.enrollments.v1.${scope}.${owner}`;
  }
  return {
    read: owner => queue(async () => {
      const value = await secure.get(key(owner));
      if (value === null) return [];
      const data: unknown = JSON.parse(value);
      if (!isObject(data) || data.origin !== origin || data.owner !== owner || !Array.isArray(data.intents) ||
          !data.intents.every(isJoinIntent) || new Set(data.intents.map(item => item.activityId)).size !== data.intents.length) {
        throw new Error('Saved enrollment requests are unreadable');
      }
      return data.intents;
    }),
    write: (owner, intents) => queue(() => intents.length === 0 ? secure.remove(key(owner)) :
      secure.set(key(owner), JSON.stringify({ origin, owner, intents }))),
  };
}
