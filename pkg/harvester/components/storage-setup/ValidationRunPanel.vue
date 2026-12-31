<script setup lang="ts">
import {
  computed,
  onMounted,
  onScopeDispose,
  ref,
  watch,
} from 'vue';
import { useStore } from 'vuex';
import { useI18n } from '@shell/composables/useI18n';
import SimpleBox from '@shell/components/SimpleBox';
import { Banner } from '@components/Banner';
import { BadgeState } from '@components/BadgeState';
import RunConfirmDialog from './RunConfirmDialog.vue';
import {
  ApiError,
  errorText,
  paths,
  type Capabilities,
  type RunRequest,
  type RunView,
  type StorageConnection,
  type StorageSetupApi,
} from '../../utils/storage-setup/api';
import { useResourceWatch, type HostWatchAdapter } from '../../utils/storage-setup/useResourceWatch';

const props = defineProps<{
  api: StorageSetupApi;
  hostWatch: HostWatchAdapter;
  namespace: string;
  connection: StorageConnection;
  capabilities: Capabilities;
  allowedNodeNames: string[];
  approvedStorageClassNames: string[];
  initialRunName?: string;
}>();

const store = useStore();
const { t } = useI18n(store);

const raw = useResourceWatch<RunView>(
  {
    path:      paths.runs(props.namespace),
    list:      (signal) => props.api.list<RunView>(paths.runs(props.namespace), signal),
    hostWatch: props.hostWatch,
  },
  props.capabilities.readRun && props.capabilities.readRawRuns === true
);

const selectedName = ref(props.initialRunName ?? '');
const fetchedRun = ref<RunView>();
const fetchedLive = ref(false);
const expectedRunUID = ref<string>();
const identityConflict = ref(false);
let selectionVersion = 0;

const dialog = ref(false);
const busy = ref(false);
const message = ref('');
const pending = ref<{ request: RunRequest; key: string }>();

const abort = new AbortController();
let timer: ReturnType<typeof setInterval>;
let reading = false;

onScopeDispose(() => {
  abort.abort();
  clearInterval(timer);
});

const runs = computed(() => raw.items.value.filter(
  (r) => r.spec?.connectionRef.uid === props.connection.metadata.uid &&
    (!r.metadata.namespace || r.metadata.namespace === props.namespace)
));

const watchedRun = computed(() => raw.items.value.find((r) => r.metadata.name === selectedName.value));

function sameIdentity(candidate: RunView): boolean {
  return candidate.metadata.name === selectedName.value &&
    (!candidate.metadata.namespace || candidate.metadata.namespace === props.namespace) &&
    candidate.spec?.connectionRef.uid === props.connection.metadata.uid &&
    !!candidate.metadata.uid &&
    (!expectedRunUID.value || candidate.metadata.uid === expectedRunUID.value);
}

watch(
  [watchedRun, raw.state],
  ([candidate, state]) => {
    if (abort.signal.aborted || state !== 'live' || !candidate) {
      return;
    }

    if (!sameIdentity(candidate)) {
      identityConflict.value = true;
      fetchedLive.value = false;
    } else if (!expectedRunUID.value) {
      expectedRunUID.value = candidate.metadata.uid;
    }
  },
  { flush: 'sync' }
);

const run = computed(() => {
  if (identityConflict.value) {
    return undefined;
  }

  const watched = watchedRun.value && sameIdentity(watchedRun.value) ? watchedRun.value : undefined;

  if (watched && raw.state.value === 'live') {
    return watched;
  }

  if (fetchedRun.value && sameIdentity(fetchedRun.value)) {
    return fetchedRun.value;
  }

  return watched;
});

const live = computed(() => {
  if (identityConflict.value || !expectedRunUID.value) {
    return false;
  }

  const watchValid = !!watchedRun.value && sameIdentity(watchedRun.value) && raw.state.value === 'live';
  const fetchValid = fetchedLive.value && !!fetchedRun.value && sameIdentity(fetchedRun.value);

  return watchValid || fetchValid;
});

const terminal = computed(() => ['Succeeded', 'Failed', 'Cancelled'].includes(run.value?.status?.phase ?? ''));

const stages = [
  'Pending',
  'Preflight',
  'Provisioning',
  'Attaching',
  'Verifying',
  'CleaningUp',
];

const stageIndex = computed(() => (terminal.value ? stages.length : stages.indexOf(run.value?.status?.phase ?? 'Pending')));

const showPartialWarning = computed(() => {
  const current = run.value;

  if (current?.status?.testOutcome !== 'Passed') {
    return false;
  }

  const cleanupComplete = current.status.cleanup?.state === 'Complete';
  const backendDone = ['Confirmed', 'NotApplicable'].includes(current.status.cleanup?.backendDeletion ?? '');

  return !cleanupComplete || !backendDone;
});

function createKey(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }

  return `run-${ Date.now() }-${ Math.random().toString(36).slice(2, 10) }`;
}

async function refresh() {
  if (!props.capabilities.readRun || !selectedName.value || reading || abort.signal.aborted) {
    return;
  }

  reading = true;
  const name = selectedName.value;
  const version = selectionVersion;

  try {
    const result = await props.api.getRun(props.namespace, name, abort.signal);

    if (abort.signal.aborted || version !== selectionVersion) {
      return;
    }

    if (!sameIdentity(result)) {
      identityConflict.value = true;
      fetchedLive.value = false;

      return;
    }

    if (!expectedRunUID.value) {
      expectedRunUID.value = result.metadata.uid;
    }

    fetchedRun.value = result;
    fetchedLive.value = !identityConflict.value;
  } catch (error) {
    if (!abort.signal.aborted && version === selectionVersion) {
      fetchedLive.value = false;
      message.value = errorText(error);

      if (error instanceof ApiError && [401, 403].includes(error.status)) {
        fetchedRun.value = undefined;
      }
    }
  } finally {
    reading = false;

    if (!abort.signal.aborted && version !== selectionVersion) {
      refresh();
    }
  }
}

function selectRun(name: string, uid?: string) {
  selectionVersion++;
  selectedName.value = name;
  expectedRunUID.value = uid;
  identityConflict.value = false;
  fetchedRun.value = undefined;
  fetchedLive.value = false;
  message.value = '';

  if (raw.state.value === 'live' && watchedRun.value) {
    if (!sameIdentity(watchedRun.value)) {
      identityConflict.value = true;
    } else if (!expectedRunUID.value) {
      expectedRunUID.value = watchedRun.value.metadata.uid;
    }
  }

  refresh();
}

watch(
  () => props.initialRunName,
  (name) => {
    if (!selectedName.value && name) {
      selectRun(name);
    }
  }
);

onMounted(() => {
  refresh();
  timer = setInterval(() => {
    refresh();
  }, 5000);
});

async function submit(request?: RunRequest) {
  if (!props.capabilities.createRun || busy.value) {
    return;
  }

  if (!pending.value && request) {
    pending.value = {
      request: JSON.parse(JSON.stringify(request)),
      key:     createKey(),
    };
  }

  if (!pending.value) {
    return;
  }

  busy.value = true;
  dialog.value = false;
  message.value = '';

  try {
    const accepted = await props.api.createRun(
      props.namespace,
      pending.value.request,
      pending.value.key,
      abort.signal
    );

    if (abort.signal.aborted) {
      return;
    }

    if (accepted.namespace !== props.namespace || !accepted.uid) {
      throw new Error('Accepted run namespace/UID mismatch');
    }

    selectRun(accepted.name, accepted.uid);
    pending.value = undefined;
    message.value = t('harvester.storageSetup.runs.acceptedNotice');
    await refresh();
  } catch (error) {
    if (!abort.signal.aborted) {
      message.value = `${ errorText(error) } — ${ t('harvester.storageSetup.runs.retryHint') }`;
    }
  } finally {
    busy.value = false;
  }
}

async function cancel() {
  const current = run.value;

  if (
    !props.capabilities.cancelRun ||
    !live.value ||
    identityConflict.value ||
    !current ||
    !sameIdentity(current) ||
    !current.metadata.resourceVersion ||
    busy.value ||
    terminal.value
  ) {
    return;
  }

  busy.value = true;

  try {
    await props.api.cancelRun(
      props.namespace,
      current.metadata.name,
      current.metadata.resourceVersion,
      abort.signal,
      !!current.metadata.annotations
    );

    if (!abort.signal.aborted) {
      message.value = t('harvester.storageSetup.runs.cancelAcceptedNotice');
      await refresh();
    }
  } catch (error) {
    if (!abort.signal.aborted) {
      message.value = `${ errorText(error) } — ${ t('harvester.storageSetup.runs.cancelConflictHint') }`;
      await refresh();
    }
  } finally {
    busy.value = false;
  }
}

defineExpose({
  openDialog: () => {
    if (props.capabilities.createRun && !pending.value) {
      dialog.value = true;
    }
  },
});
</script>

<template>
  <section aria-labelledby="validation-heading">
    <div class="section-bar mb-15">
      <div>
        <h2
          id="validation-heading"
          class="mb-5"
        >
          {{ t('harvester.storageSetup.runs.title') }}
        </h2>
        <p class="text-muted">
          {{ t('harvester.storageSetup.runs.description') }}
        </p>
      </div>
      <button
        type="button"
        class="btn role-primary"
        :disabled="!capabilities.createRun || busy || !!pending"
        @click="dialog = true"
      >
        {{ t('harvester.storageSetup.runs.newRequest') }}
      </button>
    </div>

    <Banner
      v-if="pending"
      color="warning"
      class="mb-15"
    >
      <div class="section-bar">
        <span>{{ t('harvester.storageSetup.runs.pendingNotice') }}</span>
        <button
          type="button"
          class="btn role-secondary btn-sm"
          :disabled="busy"
          @click="submit()"
        >
          {{ t('harvester.storageSetup.runs.retrySameKey') }}
        </button>
      </div>
    </Banner>

    <RunConfirmDialog
      v-if="dialog"
      :api="api"
      :connection="connection"
      :busy="busy"
      :allowed-node-names="allowedNodeNames"
      :approved-storage-class-names="approvedStorageClassNames"
      :multi-node-block="capabilities.multiNodeBlock === true"
      @confirmed="submit"
      @close="dialog = false"
    />

    <SimpleBox class="mb-20">
      <div class="section-bar mb-10">
        <h3 class="m-0">
          {{ t('harvester.storageSetup.runs.historyTitle') }}
        </h3>
        <BadgeState
          :color="raw.state.value === 'live' ? 'bg-success' : 'bg-info'"
          :label="`watch: ${ raw.state.value }`"
        />
      </div>

      <table class="harvester-table">
        <thead>
          <tr>
            <th>Run</th>
            <th>{{ t('harvester.storageSetup.runs.columns.mode') }}</th>
            <th>{{ t('harvester.storageSetup.runs.columns.phase') }}</th>
            <th>{{ t('harvester.storageSetup.runs.columns.outcome') }}</th>
            <th>{{ t('harvester.storageSetup.runs.columns.cleanup') }}</th>
            <th>{{ t('harvester.storageSetup.runs.columns.backendDeletion') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="item in runs"
            :key="item.metadata.uid"
            :class="{ selected: item.metadata.name === selectedName && item.metadata.uid === expectedRunUID }"
          >
            <td>
              <a
                href="#"
                class="mono"
                @click.prevent="selectRun(item.metadata.name, item.metadata.uid)"
              >
                {{ item.metadata.name }}
              </a>
            </td>
            <td class="mono">
              {{ item.spec?.mode }}
            </td>
            <td class="mono">
              {{ item.status?.phase ?? 'Unknown' }}
            </td>
            <td>
              <BadgeState
                :color="item.status?.testOutcome === 'Passed' ? 'bg-success' : 'bg-darker'"
                :label="item.status?.testOutcome ?? 'NotCompleted'"
              />
            </td>
            <td class="mono">
              {{ item.status?.cleanup?.state ?? 'Pending' }}
            </td>
            <td>
              <BadgeState
                :color="item.status?.cleanup?.backendDeletion === 'Unverified' ? 'bg-warning' : 'bg-darker'"
                :label="item.status?.cleanup?.backendDeletion ?? 'Pending'"
              />
            </td>
          </tr>
          <tr v-if="!runs.length">
            <td
              colspan="6"
              class="text-center text-muted"
            >
              {{ t('harvester.storageSetup.runs.empty') }}
            </td>
          </tr>
        </tbody>
      </table>
    </SimpleBox>

    <Banner
      v-if="identityConflict"
      color="warning"
      class="mb-15"
    >
      {{ t('harvester.storageSetup.runs.uidConflict') }}
    </Banner>

    <SimpleBox
      v-if="run"
      class="mb-20"
    >
      <div class="section-bar mb-15">
        <h3 class="mono m-0">
          {{ run.metadata.name }}
        </h3>
        <BadgeState
          color="bg-info"
          :label="run.status?.phase ?? 'Unknown'"
        />
      </div>

      <div class="run-stages mb-20">
        <div
          v-for="(stage, index) in stages"
          :key="stage"
          :class="{ done: index < stageIndex, active: index === stageIndex }"
        >
          <span>{{ index + 1 }}</span>
          <small class="mono">{{ stage }}</small>
        </div>
      </div>

      <p
        v-if="run.spec?.mode === 'PreflightReadOnly'"
        class="text-muted mb-15"
      >
        {{ t('harvester.storageSetup.runs.preflightNote') }}
      </p>

      <div class="result-trio mb-15">
        <div>
          <div class="text-muted field-hint mb-5">
            {{ t('harvester.storageSetup.runs.trio.functional') }}
          </div>
          <strong class="mono">{{ run.status?.testOutcome ?? 'NotCompleted' }}</strong>
          <div class="text-muted field-hint mt-5">
            {{ t('harvester.storageSetup.runs.trio.functionalHint') }}
          </div>
        </div>
        <div>
          <div class="text-muted field-hint mb-5">
            {{ t('harvester.storageSetup.runs.trio.cleanup') }}
          </div>
          <strong
            class="mono"
            :class="{ 'text-warning': run.status?.cleanup?.state === 'Blocked' }"
          >
            {{ run.status?.cleanup?.state ?? 'Pending' }}
          </strong>
          <div class="text-muted field-hint mt-5">
            {{ run.status?.cleanup?.reason ?? t('harvester.storageSetup.runs.trio.waiting') }}
          </div>
        </div>
        <div>
          <div class="text-muted field-hint mb-5">
            {{ t('harvester.storageSetup.runs.trio.backend') }}
          </div>
          <strong class="mono text-warning">
            {{ run.status?.cleanup?.backendDeletion === 'Unverified' ? 'BackendUnverified' : (run.status?.cleanup?.backendDeletion ?? 'Pending') }}
          </strong>
          <div class="text-muted field-hint mt-5">
            {{ t('harvester.storageSetup.runs.trio.backendHint') }}
          </div>
        </div>
      </div>

      <Banner
        v-if="showPartialWarning"
        color="warning"
        class="mb-15"
      >
        {{ t('harvester.storageSetup.runs.partialWarning') }}
      </Banner>

      <ul
        v-if="(run.status?.checks ?? []).length"
        class="evidence-list mb-15"
      >
        <li
          v-for="check in run.status?.checks ?? []"
          :key="`${ check.id }/${ check.nodeName ?? '' }`"
          class="evidence-row"
        >
          <span class="mono">{{ check.id }} {{ check.nodeName }}</span>
          <span class="text-muted">{{ check.result }} / {{ check.reason }} / {{ check.evidenceLevel }}</span>
        </li>
      </ul>

      <div class="run-meta text-muted mb-15">
        <span>{{ live ? t('harvester.storageSetup.runs.liveResponse') : t('harvester.storageSetup.runs.staleResponse') }}</span>
        <span class="mono">RV {{ run.metadata.resourceVersion }}</span>
        <span>{{ t('harvester.storageSetup.runs.vmMigrationScope') }}</span>
      </div>

      <p
        v-if="run.status?.cleanupDeadlineAt"
        class="text-muted mb-10"
      >
        {{ t('harvester.storageSetup.runs.cleanupDeadline', { deadline: run.status.cleanupDeadlineAt }) }}
      </p>

      <Banner
        v-if="run.status?.cancellation?.requested"
        color="info"
        class="mb-15"
      >
        {{ t('harvester.storageSetup.runs.cancelRecorded') }}
      </Banner>

      <button
        type="button"
        class="btn role-secondary"
        :disabled="!capabilities.cancelRun || !live || terminal || busy || !run.metadata.resourceVersion || run.status?.cancellation?.requested"
        @click="cancel"
      >
        {{ t('harvester.storageSetup.runs.cancelButton') }}
      </button>
    </SimpleBox>

    <Banner
      v-if="message"
      color="info"
    >
      {{ message }}
    </Banner>
  </section>
</template>
