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
import Tabbed from '@shell/components/Tabbed';
import Tab from '@shell/components/Tabbed/Tab';
import SimpleBox from '@shell/components/SimpleBox';
import LabeledSelect from '@shell/components/form/LabeledSelect';
import { Banner } from '@components/Banner';
import { BadgeState } from '@components/BadgeState';
import ConnectionEditor from './ConnectionEditor.vue';
import NodeDiagnosticsPanel from './NodeDiagnosticsPanel.vue';
import ValidationRunPanel from './ValidationRunPanel.vue';
import {
  errorText,
  paths,
  summaryNodeCheck,
  summaryReportState,
  type Capabilities,
  type ConnectionSummary,
  type ConnectionSummaryNode,
  type StorageClass,
  type StorageConnection,
  type StorageSetupApi,
} from '../../utils/storage-setup/api';
import { parseCDI } from '../../utils/storage-setup/cdi';
import { useResourceWatch, type HostWatchAdapter } from '../../utils/storage-setup/useResourceWatch';

const props = defineProps<{
  api: StorageSetupApi;
  hostWatch: HostWatchAdapter;
  namespace: string;
  isAllNamespaces?: boolean;
  activeNamespaces?: string[];
  availableNamespaces?: string[];
  connectionName: string;
  capabilities: Capabilities;
  approvedStorageClassNames: string[];
  allowedNodeNames: string[];
  crdsInstalled?: boolean;
  requestedTab?: string;
}>();

const emit = defineEmits<{
  tabChanged: [tab: string];
  profileChanged: [name: string];
}>();

const store = useStore();
const { t } = useI18n(store);

const tabbedRef = ref<any>();
const activeTab = ref('overview');

function onTabChanged(event: { selectedName?: string }) {
  if (event?.selectedName) {
    activeTab.value = event.selectedName;
    emit('tabChanged', event.selectedName);
  }
}

function selectTab(name: string) {
  activeTab.value = name;
  tabbedRef.value?.select?.(name);
}

watch(
  () => props.requestedTab,
  (tab) => {
    if (tab && ['overview', 'connections', 'nodes', 'runs'].includes(tab)) {
      selectTab(tab);
    }
  }
);

const singleActiveNamespace = computed(() => (!props.isAllNamespaces && props.activeNamespaces?.length === 1 ? props.activeNamespaces[0] : undefined));

const connectionsWatchPath = computed(() => (singleActiveNamespace.value ? paths.connections(singleActiveNamespace.value) : (props.isAllNamespaces || (props.activeNamespaces?.length ?? 0) > 1 ? paths.allConnections : paths.connections(props.namespace))));

const connections = useResourceWatch<StorageConnection>(
  {
    path:      connectionsWatchPath.value,
    list:      (signal) => props.api.list<StorageConnection>(connectionsWatchPath.value, signal),
    hostWatch: props.hostWatch,
  },
  props.capabilities.readConnection
);

const visibleConnections = computed(() => {
  const all = connections.items.value;
  const active = props.activeNamespaces ?? [];

  if (props.isAllNamespaces || !active.length) {
    return all;
  }

  return all.filter((item) => !item.metadata.namespace || active.includes(item.metadata.namespace));
});

const selectedName = ref(props.connectionName);
const summary = ref<ConnectionSummary>();
const summaryLive = ref(false);
const message = ref('');

const selected = computed(() => visibleConnections.value.find((c) => c.metadata.name === selectedName.value));

const effectiveNamespace = computed(() => selected.value?.metadata.namespace || singleActiveNamespace.value || props.namespace);

const namespaceScopeLabel = computed(() => {
  if (selected.value?.metadata.namespace) {
    return selected.value.metadata.namespace;
  }

  if (props.isAllNamespaces) {
    return t('nav.ns.all');
  }

  if (props.activeNamespaces?.length) {
    return props.activeNamespaces.join(', ');
  }

  return props.namespace;
});

const profileOptions = computed(() => [
  ...visibleConnections.value.map((item) => ({
    label: props.isAllNamespaces && item.metadata.namespace ? `${ item.metadata.namespace } / ${ item.metadata.name } (${ item.spec.transport })` : `${ item.metadata.name } (${ item.spec.transport })`,
    value: item.metadata.name,
  })),
  {
    label: `+ ${ t('harvester.storageSetup.connection.newProfile') }`,
    value: '',
  },
]);

watch(
  visibleConnections,
  (items) => {
    if (!selectedName.value && items.length > 0) {
      selectedName.value = items[0].metadata.name;
    } else if (selectedName.value && items.length > 0 && !items.some((i) => i.metadata.name === selectedName.value)) {
      selectedName.value = items[0].metadata.name;
    }
  },
  { immediate: true }
);

const abort = new AbortController();
let timer: ReturnType<typeof setInterval>;
let loading = false;

onScopeDispose(() => {
  abort.abort();
  clearInterval(timer);
});

async function refreshSummary() {
  if (!selectedName.value || loading || abort.signal.aborted || !props.capabilities.readConnection) {
    return;
  }

  const name = selectedName.value;

  loading = true;

  try {
    const next = await props.api.summary(effectiveNamespace.value, name, abort.signal);

    if (abort.signal.aborted || name !== selectedName.value) {
      return;
    }

    if (next.connection.name !== name || (selected.value && next.connection.uid !== selected.value.metadata.uid)) {
      throw new Error('Summary UID mismatch');
    }

    summary.value = next;
    summaryLive.value = true;
    message.value = '';
  } catch (error) {
    if (!abort.signal.aborted && name === selectedName.value) {
      summary.value = undefined;
      summaryLive.value = false;
      message.value = errorText(error);
    }
  } finally {
    loading = false;
  }
}

onMounted(() => {
  refreshSummary();
  timer = setInterval(() => {
    refreshSummary();
  }, 10000);
});

watch(selectedName, () => {
  summary.value = undefined;
  summaryLive.value = false;
  emit('profileChanged', selectedName.value);
  refreshSummary();

  if (!selectedName.value && props.capabilities.readConnection) {
    selectTab('connections');
  }
});

watch(
  () => selected.value?.metadata.uid,
  () => {
    summary.value = undefined;
    summaryLive.value = false;
    refreshSummary();
  }
);

function onSaved(connection: StorageConnection) {
  selectedName.value = connection.metadata.name;
  refreshSummary();
}

const editCapabilities = computed<Capabilities>(() => ({
  ...props.capabilities,
  writeConnection:  props.capabilities.writeConnection && connections.state.value === 'live',
  editStorageClass: props.capabilities.editStorageClass,
}));

const runCapabilities = computed<Capabilities>(() => ({
  ...props.capabilities,
  createRun:
    props.capabilities.createRun &&
    connections.state.value === 'live' &&
    !selected.value?.spec.paused &&
    selected.value?.metadata.generation !== undefined &&
    selected.value?.status?.observedGeneration === selected.value?.metadata.generation,
}));

const targetNodes = computed(() => {
  const fromStatus = (selected.value?.status?.selectedNodes ?? []).map((n) => n.name);

  if (fromStatus.length) {
    return fromStatus.filter((n) => props.allowedNodeNames.includes(n));
  }

  return (summary.value?.nodes ?? [])
    .map((n) => n.name)
    .filter((n) => props.allowedNodeNames.includes(n));
});

const freshCount = computed(() => {
  if (!summaryLive.value) {
    return 0;
  }

  return (summary.value?.nodes ?? []).filter((n) => summaryReportState(n, true) === 'Fresh').length;
});

function nodeCheckResult(node: ConnectionSummaryNode, id: string): string {
  if (summaryReportState(node, summaryLive.value) !== 'Fresh' && id !== 'CSI_REGISTRATION') {
    return 'Unknown';
  }

  return summaryNodeCheck(summary.value, node.name, id)?.result ?? 'Unknown';
}

function csiStatusText(node: ConnectionSummaryNode): string {
  const res = nodeCheckResult(node, 'CSI_REGISTRATION');

  if (res === 'Passed') {
    return t('harvester.storageSetup.nodes.registered');
  }

  if (res === 'Failed') {
    return t('harvester.storageSetup.nodes.unregistered');
  }

  return 'Unknown';
}

const validation = ref<InstanceType<typeof ValidationRunPanel>>();
const loadedClasses = ref<Record<string, StorageClass>>({});

function onCDILoaded(storageClass: StorageClass) {
  loadedClasses.value = {
    ...loadedClasses.value,
    [storageClass.metadata.name]: storageClass,
  };
}

const currentCDI = computed(() => {
  const name = selected.value?.spec.storageClassRefs[0]?.name ?? props.approvedStorageClassNames[0];

  return name && loadedClasses.value[name] ? parseCDI(loadedClasses.value[name]) : undefined;
});

const volumeMetric = computed(() => {
  if (currentCDI.value?.volumeMode !== 'Block') {
    return 'Unknown';
  }

  const modes = currentCDI.value.accessModes.map((mode) => (mode === 'ReadWriteMany' ? 'RWX' : 'RWO')).join('+');

  return `Block / ${ modes }`;
});

const apiStatusText = computed(() => {
  if (summaryLive.value) {
    return 'Responding';
  }

  return props.crdsInstalled === false ? 'CRD Missing' : 'Unknown';
});

function openRun() {
  selectTab('runs');
  validation.value?.openDialog();
}
</script>

<template>
  <div class="storage-setup-root">
    <header class="page-header mb-20">
      <div class="title">
        <h1>{{ t('harvester.storageSetup.title') }}</h1>
        <p class="text-muted">
          {{ t('harvester.storageSetup.subtitle') }}
        </p>
      </div>
      <div class="actions-container">
        <slot name="header-actions" />
        <button
          type="button"
          class="btn role-primary"
          :disabled="!selected || !runCapabilities.createRun"
          @click="openRun"
        >
          {{ t('harvester.storageSetup.runs.newRequest') }}
        </button>
      </div>
    </header>

    <slot name="banner" />

    <SimpleBox class="mb-20">
      <div class="row align-center">
        <div class="col span-5">
          <LabeledSelect
            v-model:value="selectedName"
            :label="t('harvester.storageSetup.connection.title')"
            :options="profileOptions"
            :disabled="!capabilities.readConnection"
          />
        </div>
        <div class="col span-7">
          <div class="context-badges">
            <BadgeState
              color="bg-info"
              :label="selected?.spec.transport ?? 'NEW'"
            />
            <span class="text-muted">
              {{ t('generic.namespace') }}: <strong class="mono">{{ namespaceScopeLabel }}</strong>
            </span>
            <BadgeState
              :color="connections.state.value === 'live' ? 'bg-success' : 'bg-darker'"
              :label="`watch: ${ connections.state.value }`"
            />
          </div>
        </div>
      </div>
    </SimpleBox>

    <Banner
      v-if="message || connections.error.value"
      color="warning"
      class="mb-20"
    >
      {{ message || connections.error.value }}
    </Banner>

    <Tabbed
      ref="tabbedRef"
      :use-hash="false"
      @changed="onTabChanged"
    >
      <Tab
        name="overview"
        :label="t('harvester.storageSetup.tabs.overview')"
        :weight="4"
      >
        <div class="row mb-20">
          <div class="col span-3">
            <SimpleBox class="metric-box">
              <div class="text-muted field-hint">
                {{ t('harvester.storageSetup.overview.metricProfiles') }}
              </div>
              <div class="metric-value mono">
                {{ visibleConnections.length }}
              </div>
              <div class="text-muted field-hint">
                FC / iSCSI
              </div>
            </SimpleBox>
          </div>
          <div class="col span-3">
            <SimpleBox class="metric-box">
              <div class="text-muted field-hint">
                {{ t('harvester.storageSetup.overview.metricNodes') }}
              </div>
              <div class="metric-value mono">
                {{ targetNodes.length }}
              </div>
              <div class="text-muted field-hint">
                {{ freshCount }} Fresh · {{ Math.max(0, targetNodes.length - freshCount) }} Unknown / Stale
              </div>
            </SimpleBox>
          </div>
          <div class="col span-3">
            <SimpleBox class="metric-box">
              <div class="text-muted field-hint">
                {{ t('harvester.storageSetup.overview.metricVolume') }}
              </div>
              <div class="metric-value metric-value-sm mono">
                {{ volumeMetric }}
              </div>
              <div class="text-muted field-hint">
                CDI Clone · {{ currentCDI?.cloneStrategy ?? 'Unknown' }}
              </div>
            </SimpleBox>
          </div>
          <div class="col span-3">
            <SimpleBox class="metric-box">
              <div class="text-muted field-hint">
                {{ t('harvester.storageSetup.overview.metricApi') }}
              </div>
              <div class="metric-value metric-value-sm mono">
                {{ apiStatusText }}
              </div>
              <div class="text-muted field-hint">
                {{ t('harvester.storageSetup.overview.apiHint') }}
              </div>
            </SimpleBox>
          </div>
        </div>

        <div class="row mb-20">
          <div class="col span-7">
            <SimpleBox :title="t('harvester.storageSetup.overview.topologyTitle')">
              <div class="topology-flow">
                <div class="topology-node">
                  <i class="icon icon-host icon-2x" />
                  <strong>Harvester</strong>
                  <span class="text-muted mono field-hint">{{ targetNodes.length }} nodes</span>
                </div>
                <div class="topology-connector">
                  <span class="text-muted mono field-hint">{{ selected?.spec.transport ?? 'Unknown' }}</span>
                  <div class="connector-line" />
                </div>
                <div class="topology-node">
                  <i class="icon icon-storage icon-2x" />
                  <strong>Unity CSI</strong>
                  <span class="text-muted mono field-hint">Block</span>
                </div>
                <div class="topology-connector">
                  <span class="text-muted mono field-hint">CSI</span>
                  <div class="connector-line" />
                </div>
                <div class="topology-node">
                  <i class="icon icon-database icon-2x" />
                  <strong>{{ selected?.spec.backendRef?.vendor ?? 'Dell Unity' }}</strong>
                  <span class="text-muted mono field-hint">{{ selected?.spec.backendRef?.arrayId ?? 'Unknown' }}</span>
                </div>
              </div>
              <div class="topology-footer text-muted field-hint">
                <span class="mono">{{ selected?.spec.driverRef.provisioner ?? 'Unknown' }}</span>
                <span>{{ t('harvester.storageSetup.overview.topologyFootnote') }}</span>
              </div>
            </SimpleBox>
          </div>

          <div class="col span-5">
            <SimpleBox :title="t('harvester.storageSetup.overview.scopeTitle')">
              <ol class="scope-list">
                <li>
                  <strong>{{ t('harvester.storageSetup.overview.scope01Title') }}</strong>
                  <div class="text-muted field-hint">
                    {{ t('harvester.storageSetup.overview.scope01Desc') }}
                  </div>
                </li>
                <li>
                  <strong>{{ t('harvester.storageSetup.overview.scope02Title') }}</strong>
                  <div class="text-muted field-hint">
                    {{ t('harvester.storageSetup.overview.scope02Desc') }}
                  </div>
                </li>
                <li>
                  <strong>{{ t('harvester.storageSetup.overview.scope03Title') }}</strong>
                  <div class="text-muted field-hint">
                    {{ t('harvester.storageSetup.overview.scope03Desc') }}
                  </div>
                </li>
              </ol>
              <p class="text-muted field-hint mt-15 mb-0">
                {{ t('harvester.storageSetup.overview.scopeFootnote') }}
              </p>
            </SimpleBox>
          </div>
        </div>

        <SimpleBox class="mb-20">
          <div class="section-bar mb-15">
            <div>
              <h3 class="m-0">
                {{ t('harvester.storageSetup.nodes.title') }}
              </h3>
              <p class="text-muted field-hint mt-5 mb-0">
                {{ t('harvester.storageSetup.overview.nodeSummaryDesc') }}
              </p>
            </div>
            <button
              type="button"
              class="btn role-link"
              @click="selectTab('nodes')"
            >
              {{ t('harvester.storageSetup.overview.viewDetails') }}
            </button>
          </div>

          <table class="harvester-table">
            <thead>
              <tr>
                <th>{{ t('harvester.storageSetup.overview.tableNode') }}</th>
                <th>{{ t('harvester.storageSetup.overview.tableReportState') }}</th>
                <th>{{ selected?.spec.transport === 'iSCSI' ? 'iSCSI initiator' : t('harvester.storageSetup.overview.tableFcPort') }}</th>
                <th>{{ t('harvester.storageSetup.overview.tableCsi') }}</th>
                <th>{{ t('harvester.storageSetup.overview.tableLunPath') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="node in summary?.nodes ?? []"
                :key="node.name"
              >
                <td class="mono">
                  <strong>{{ node.name }}</strong>
                </td>
                <td>
                  <BadgeState
                    :color="summaryReportState(node, summaryLive) === 'Fresh' ? 'bg-success' : 'bg-warning'"
                    :label="summaryReportState(node, summaryLive)"
                  />
                </td>
                <td>{{ nodeCheckResult(node, 'TRANSPORT_OBSERVATION') }}</td>
                <td>
                  <span
                    class="status-dot"
                    :class="{ ok: nodeCheckResult(node, 'CSI_REGISTRATION') === 'Passed' }"
                  />
                  {{ csiStatusText(node) }}
                </td>
                <td class="text-muted">
                  {{ t('harvester.storageSetup.nodes.noTestLun') }}
                </td>
              </tr>
              <tr v-if="!summary?.nodes?.length">
                <td
                  colspan="5"
                  class="text-center text-muted"
                >
                  {{ t('harvester.storageSetup.overview.waitingSummary') }}
                </td>
              </tr>
            </tbody>
          </table>
        </SimpleBox>

        <slot name="overview-extra" />

        <p class="text-muted field-hint mt-15">
          <strong>{{ t('harvester.storageSetup.overview.riskTitle') }}:</strong>
          {{ t('harvester.storageSetup.overview.riskDesc') }}
        </p>
      </Tab>

      <Tab
        name="connections"
        :label="t('harvester.storageSetup.tabs.connections')"
        :weight="3"
      >
        <ConnectionEditor
          :key="selected?.metadata.uid ?? 'new'"
          :api="api"
          :namespace="effectiveNamespace"
          :available-namespaces="availableNamespaces"
          :connection="selected"
          :capabilities="editCapabilities"
          :approved-storage-class-names="approvedStorageClassNames"
          @saved="onSaved"
          @cdi-loaded="onCDILoaded"
        />
      </Tab>

      <Tab
        name="nodes"
        :label="`${ t('harvester.storageSetup.tabs.nodes') } (${ targetNodes.length })`"
        :weight="2"
      >
        <NodeDiagnosticsPanel
          v-if="selectedName"
          :key="`${ selected?.metadata.uid ?? selectedName }/${ capabilities.readRawReports }`"
          :api="api"
          :host-watch="hostWatch"
          :connection="selected"
          :summary="summary"
          :summary-live="summaryLive"
          :can-read-raw-reports="capabilities.readRawReports"
        />
        <SimpleBox
          v-else
          class="text-center text-muted"
        >
          {{ t('harvester.storageSetup.selectProfileFirst') }}
        </SimpleBox>
      </Tab>

      <Tab
        name="runs"
        :label="t('harvester.storageSetup.tabs.runs')"
        :weight="1"
      >
        <ValidationRunPanel
          v-if="selected"
          ref="validation"
          :key="`${ selected.metadata.uid }/run`"
          :api="api"
          :host-watch="hostWatch"
          :namespace="effectiveNamespace"
          :connection="selected"
          :capabilities="runCapabilities"
          :approved-storage-class-names="approvedStorageClassNames"
          :allowed-node-names="targetNodes"
          :initial-run-name="summary?.latestValidationRunRef?.name"
        />
        <SimpleBox
          v-else
          class="text-center text-muted"
        >
          {{ t('harvester.storageSetup.selectProfileFirst') }}
        </SimpleBox>
      </Tab>
    </Tabbed>
  </div>
</template>

<style lang="scss" scoped>
@import './styles.scss';
</style>
