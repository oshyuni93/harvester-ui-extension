import { onMounted, onScopeDispose, shallowReadonly, shallowRef } from 'vue';
import { ApiError, errorText, type Resource, type ResourceList } from './api';

export type WatchEvent<T> =
  | { type: 'ADDED' | 'MODIFIED' | 'DELETED'; object: T }
  | { type: 'BOOKMARK'; object: { metadata: { resourceVersion: string } } };

export type WatchState = 'idle' | 'listing' | 'connecting' | 'live' | 'reconnecting' | 'denied' | 'stopped';

export interface HostWatchAdapter {
  watch<T extends Resource>(options: {
    path: string;
    resourceVersion: string;
    signal: AbortSignal;
    onOpen: () => void;
    onEvent: (event: WatchEvent<T>) => void;
  }): Promise<void>;
}

export interface WatchSource<T extends Resource> {
  path: string;
  list: (signal: AbortSignal) => Promise<ResourceList<T>>;
  hostWatch: HostWatchAdapter;
}

const resourceKey = (item: Resource): string => `${ item.metadata.namespace ?? '' }/${ item.metadata.name }`;

function delay(ms: number, signal: AbortSignal): Promise<void> {
  if (signal.aborted) {
    return Promise.resolve();
  }

  return new Promise((resolve) => {
    const finish = () => {
      clearTimeout(timer);
      signal.removeEventListener('abort', finish);
      resolve();
    };
    const timer = setTimeout(finish, ms);

    signal.addEventListener('abort', finish, { once: true });
  });
}

export function startResourceWatch<T extends Resource>(
  source: WatchSource<T>,
  sink: {
    items: (items: T[]) => void;
    state: (state: WatchState) => void;
    error: (error?: string) => void;
  },
  retryBaseMs = 1000
): { stop: () => void; done: Promise<void> } {
  const abort = new AbortController();
  const { signal } = abort;
  const cache = new Map<string, T>();
  let resourceVersion = '';
  let needsList = true;
  let failures = 0;

  const done = (async() => {
    while (!signal.aborted) {
      try {
        if (needsList) {
          sink.state('listing');
          const snapshot = await source.list(signal);

          if (signal.aborted) {
            break;
          }

          if (!snapshot.metadata.resourceVersion) {
            throw new ApiError(502, 'MISSING_LIST_RV', 'List resourceVersion missing');
          }

          cache.clear();
          snapshot.items.forEach((item) => cache.set(resourceKey(item), item));
          resourceVersion = snapshot.metadata.resourceVersion;
          sink.items([...cache.values()]);
          needsList = false;
        }

        sink.state('connecting');
        await source.hostWatch.watch<T>({
          path:   source.path,
          resourceVersion,
          signal,
          onOpen: () => {
            if (!signal.aborted) {
              sink.state('live');
              sink.error();
            }
          },
          onEvent: (event) => {
            if (signal.aborted) {
              return;
            }

            const rv = event.object.metadata.resourceVersion;

            if (!rv) {
              throw new ApiError(502, 'MISSING_EVENT_RV', 'Watch resourceVersion missing');
            }

            resourceVersion = rv;
            failures = 0;

            if (event.type === 'BOOKMARK') {
              return;
            }

            const key = resourceKey(event.object);

            if (event.type === 'DELETED') {
              if (cache.get(key)?.metadata.uid === event.object.metadata.uid) {
                cache.delete(key);
              }
            } else {
              cache.set(key, event.object);
            }

            sink.items([...cache.values()]);
          },
        });

        if (signal.aborted) {
          break;
        }

        sink.state('reconnecting');
      } catch (error) {
        if (signal.aborted) {
          break;
        }

        sink.error(errorText(error));

        if (error instanceof ApiError && (error.status === 401 || error.status === 403)) {
          cache.clear();
          sink.items([]);
          sink.state('denied');

          return;
        }

        if (error instanceof ApiError && error.status === 410) {
          needsList = true;
        }

        sink.state('reconnecting');
      }

      failures = Math.min(failures + 1, 6);
      await delay(
        Math.min(30000, retryBaseMs * 2 ** (failures - 1)) + Math.random() * retryBaseMs,
        signal
      );
    }

    sink.state('stopped');
  })();

  return {
    stop: () => abort.abort(),
    done,
  };
}

export function useResourceWatch<T extends Resource>(source: WatchSource<T>, enabled = true) {
  const items = shallowRef<T[]>([]);
  const state = shallowRef<WatchState>('idle');
  const error = shallowRef<string>();
  let runner: ReturnType<typeof startResourceWatch<T>> | undefined;

  onMounted(() => {
    if (enabled) {
      runner = startResourceWatch(source, {
        items: (next) => {
          items.value = next;
        },
        state: (next) => {
          state.value = next;
        },
        error: (next) => {
          error.value = next;
        },
      });
    }
  });

  onScopeDispose(() => runner?.stop());

  return {
    items: shallowReadonly(items),
    state: shallowReadonly(state),
    error: shallowReadonly(error),
  };
}
