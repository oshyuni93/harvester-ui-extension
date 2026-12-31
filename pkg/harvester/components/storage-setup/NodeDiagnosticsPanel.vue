<script setup lang="ts">
import {
  computed,
  onMounted,
  onScopeDispose,
  ref,
} from 'vue';
import { useStore } from 'vuex';
import { useI18n } from '@shell/composables/useI18n';
import SimpleBox from '@shell/components/SimpleBox';
import { Banner } from '@components/Banner';
import { BadgeState } from '@components/BadgeState';
import {
  freshness,
  paths,
  summaryNodeCheck,
  summaryReportState,
  type ConnectionSummary,
  type NodeStorageReport,
  type StorageConnection,
  type StorageSetupApi,
} from '../../utils/storage-setup/api';
import { useResourceWatch, type HostWatchAdapter } from '../../utils/storage-setup/useResourceWatch';

const props = defineProps<{
  api: StorageSetupApi;
  hostWatch: HostWatchAdapter;
  connection?: StorageConnection;
  summary?: ConnectionSummary;
  summaryLive: boolean;
  canReadRawReports: boolean;
}>();

const store = useStore();
const { t } = useI18n(store);

const reports = useResourceWatch<NodeStorageReport>(
  {
    path:      paths.reports,
    list:      (signal) => props.api.list<NodeStorageReport>(paths.reports, signal),
    hostWatch: props.hostWatch,
  },
  props.canReadRawReports
);

const now = ref(Date.now());
let timer: ReturnType<typeof setInterval>;

onMounted(() => {
  timer = setInterval(() => {
    now.value = Date.now();
  }, 1000);
});

onScopeDispose(() => clearInterval(timer));

const rows = computed(() => {
  if (!props.canReadRawReports) {
    return (props.summary?.nodes ?? []).map((n) => ({
      name:     n.name,
      fresh:    summaryReportState(n, props.summaryLive),
      checks:   n.checks ?? props.summary?.checks?.filter((c) => c.nodeName === n.name) ?? [],
      report:   undefined as NodeStorageReport | undefined,
      rawFresh: 'Unknown' as 'Fresh' | 'Stale' | 'Unknown',
      scope:    t('harvester.storageSetup.nodes.scopeSummary'),
    }));
  }

  const current = props.connection?.metadata.generation !== undefined &&
    props.connection.status?.observedGeneration === props.connection.metadata.generation;

  const selectedNodes = props.connection?.status?.selectedNodes?.length ? props.connection.status.selectedNodes : (props.summary?.nodes ?? []).map((n) => ({
    name: n.name,
    uid:  reports.items.value.find((r) => r.spec.nodeRef.name === n.name)?.spec.nodeRef.uid ?? '',
  }));

  return selectedNodes.map((node) => {
    const report = reports.items.value.find(
      (r) => r.spec.nodeRef.name === node.name && (!node.uid || r.spec.nodeRef.uid === node.uid)
    );
    const summaryNode = props.summary?.nodes?.find((n) => n.name === node.name);
    const maxAge = props.connection?.spec.expectations?.maxReportAgeSeconds ?? 120;
    let rawFresh: 'Fresh' | 'Stale' | 'Unknown' = 'Unknown';

    if (reports.state.value === 'live' && (current || !props.connection?.status?.observedGeneration) && node.uid) {
      rawFresh = freshness(report, node.uid, maxAge, now.value);
    }

    let freshState: 'Fresh' | 'Stale' | 'Unknown' = 'Unknown';

    if (props.summary) {
      freshState = summaryReportState(summaryNode, props.summaryLive);
    } else if (props.summaryLive) {
      freshState = rawFresh;
    }

    return {
      name:   node.name,
      fresh:  freshState,
      rawFresh,
      checks: props.summary ? (summaryNode?.checks ?? props.summary.checks?.filter((c) => c.nodeName === node.name) ?? []) : (report?.status?.checks ?? []),
      report,
      scope:  t('harvester.storageSetup.nodes.scopeRaw'),
    };
  });
});

function csiResult(row: (typeof rows.value)[number]): string {
  if (!props.summaryLive) {
    return 'Unknown';
  }

  return summaryNodeCheck(props.summary, row.name, 'CSI_REGISTRATION')?.result ?? 'Unknown';
}

function csiBadgeColor(row: (typeof rows.value)[number]): string {
  const result = csiResult(row);

  if (result === 'Passed') {
    return 'bg-success';
  }

  if (result === 'Failed') {
    return 'bg-warning';
  }

  return 'bg-darker';
}

function csiLabel(row: (typeof rows.value)[number]): string {
  const result = csiResult(row);

  if (result === 'Passed') {
    return t('harvester.storageSetup.nodes.registered');
  }

  if (result === 'Failed') {
    return t('harvester.storageSetup.nodes.unregistered');
  }

  return 'Unknown';
}

function freshBadgeColor(state: string): string {
  if (state === 'Fresh') {
    return 'bg-success';
  }

  if (state === 'Stale') {
    return 'bg-warning';
  }

  return 'bg-darker';
}

function rawCSI(row: (typeof rows.value)[number]) {
  return row.report?.status?.csiRegistrations?.find(
    (csi) => csi.provisioner === props.connection?.spec.driverRef.provisioner
  );
}

function rawObservationLive(row: (typeof rows.value)[number]): boolean {
  return props.summaryLive && row.fresh === 'Fresh' && row.rawFresh === 'Fresh';
}

function formatReceivedAt(receivedAt?: string): string {
  if (!receivedAt) {
    return 'Unknown';
  }

  const parsed = new Date(receivedAt);

  return Number.isNaN(parsed.getTime()) ? 'Unknown' : parsed.toLocaleTimeString(undefined, { hour12: false });
}
</script>

<template>
  <section aria-labelledby="node-heading">
    <div class="section-bar mb-15">
      <div>
        <h2
          id="node-heading"
          class="mb-5"
        >
          {{ t('harvester.storageSetup.nodes.title') }}
        </h2>
        <p class="text-muted">
          {{ t('harvester.storageSetup.nodes.description') }}
        </p>
      </div>
      <BadgeState
        :color="reports.state.value === 'live' ? 'bg-success' : 'bg-info'"
        :label="`watch: ${ canReadRawReports ? reports.state.value : 'summary' }`"
      />
    </div>

    <Banner
      v-if="canReadRawReports && reports.error.value"
      color="warning"
      class="mb-15"
    >
      {{ reports.error.value }}
    </Banner>
    <Banner
      v-if="!canReadRawReports"
      color="info"
      class="mb-15"
    >
      {{ t('harvester.storageSetup.nodes.rawPermissionNotice') }}
    </Banner>

    <SimpleBox
      v-if="!rows.length"
      class="text-center text-muted"
    >
      {{ t('harvester.storageSetup.nodes.empty') }}
    </SimpleBox>

    <SimpleBox
      v-for="row in rows"
      :key="row.name"
      class="mb-20"
    >
      <div class="section-bar mb-15">
        <div>
          <h3 class="mono mb-5">
            {{ row.name }}
          </h3>
          <span class="text-muted">{{ row.scope }}</span>
        </div>
        <BadgeState
          :color="freshBadgeColor(row.fresh)"
          :label="row.fresh"
        />
      </div>

      <div
        v-if="row.report && canReadRawReports"
        class="row mb-15"
      >
        <div class="col span-5">
          <div v-if="connection?.spec.transport === 'iSCSI'">
            <h4 class="sub-heading">
              iSCSI · Initiator
            </h4>
            <p class="mono mb-5">
              {{ rawObservationLive(row) ? (row.report.status?.iscsi?.initiatorState ?? 'Unknown') : 'Unknown' }}
            </p>
            <p class="mono mb-5">
              {{ row.report.status?.iscsi?.initiatorName ?? 'Unknown' }}{{ !rawObservationLive(row) ? ` · ${ t('harvester.storageSetup.nodes.lastCollected') }` : '' }}
            </p>
            <p class="text-muted field-hint">
              {{ t('harvester.storageSetup.nodes.iscsiHint', { state: row.report.status?.iscsi?.sessionsState ?? 'Unknown' }) }}
            </p>
          </div>
          <div v-else>
            <h4 class="sub-heading">
              Fibre Channel · HBA
            </h4>
            <table class="harvester-table compact">
              <thead>
                <tr>
                  <th>{{ t('harvester.storageSetup.nodes.port') }}</th>
                  <th>{{ t('harvester.storageSetup.nodes.stateSpeed') }}</th>
                  <th>WWPN</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="port in row.report.status?.fcPorts ?? []"
                  :key="port.host"
                >
                  <td class="mono">
                    {{ port.host }}
                  </td>
                  <td>
                    <span
                      class="status-dot"
                      :class="{ ok: port.portState === 'Online' && rawObservationLive(row) }"
                    />
                    {{ rawObservationLive(row) ? port.portState : 'Unknown' }}
                    <div class="text-muted mono field-hint">
                      {{ port.speed ?? 'Unknown' }}{{ !rawObservationLive(row) ? ` · ${ t('harvester.storageSetup.nodes.lastCollected') }` : '' }}
                    </div>
                  </td>
                  <td class="mono break-all">
                    {{ port.portWWPN }}
                  </td>
                </tr>
                <tr v-if="!row.report.status?.fcPorts?.length">
                  <td
                    colspan="3"
                    class="text-muted"
                  >
                    {{ t('harvester.storageSetup.nodes.noFcPorts') }}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        <div class="col span-4">
          <h4 class="sub-heading">
            Multipath
          </h4>
          <div class="mb-10">
            <span
              class="status-dot"
              :class="{ ok: rawObservationLive(row) && row.report.status?.multipath?.serviceState === 'Running' }"
            />
            <strong class="mono">
              {{ rawObservationLive(row) ? (row.report.status?.multipath?.serviceState ?? 'Unknown') : 'Unknown' }}
            </strong>
          </div>
          <div
            v-for="device in row.report.status?.multipath?.devices ?? []"
            :key="device.wwid"
            class="mb-10"
          >
            <div class="inline-meta">
              <span class="mono">{{ device.healthyPathCount }} / {{ device.pathCount }} paths</span>
              <BadgeState
                :color="rawObservationLive(row) && device.state === 'Healthy' ? 'bg-success' : 'bg-darker'"
                :label="rawObservationLive(row) ? device.state : 'Unknown'"
              />
            </div>
            <div class="text-muted mono break-all field-hint">
              {{ device.wwid }}{{ !rawObservationLive(row) ? ` · ${ t('harvester.storageSetup.nodes.lastCollected') }` : '' }}
            </div>
          </div>
          <p
            v-if="!row.report.status?.multipath?.devices?.length"
            class="text-muted field-hint"
          >
            {{ t('harvester.storageSetup.nodes.noTestLun') }}
          </p>
        </div>

        <div class="col span-3">
          <h4 class="sub-heading">
            CSI · Node registration
          </h4>
          <p class="text-muted field-hint mb-10">
            {{ t('harvester.storageSetup.nodes.csiSourceHint') }}
          </p>
          <div class="mb-10">
            <BadgeState
              :color="csiBadgeColor(row)"
              :label="csiLabel(row)"
            />
          </div>
          <p class="mono break-all mb-5">
            {{ connection?.spec.driverRef.provisioner ?? 'Unknown' }}
          </p>
          <p class="text-muted field-hint">
            Plugin pod · {{ rawObservationLive(row) ? (rawCSI(row)?.pluginPodReady ?? 'Unknown') : 'Unknown' }}
          </p>
        </div>
      </div>

      <div
        v-else
        class="mb-15"
      >
        <h4 class="sub-heading">
          CSI · Node registration
        </h4>
        <p class="text-muted field-hint mb-10">
          {{ t('harvester.storageSetup.nodes.csiSourceHint') }}
        </p>
        <div class="inline-meta">
          <BadgeState
            :color="csiBadgeColor(row)"
            :label="csiLabel(row)"
          />
          <span class="mono">{{ connection?.spec.driverRef.provisioner ?? 'Unknown' }}</span>
        </div>
      </div>

      <div class="node-footer">
        <span class="text-muted">
          {{ t('harvester.storageSetup.nodes.received') }}:
          <span class="mono">{{ formatReceivedAt(row.report?.status?.receivedAt) }}</span>
        </span>
        <span
          v-if="row.fresh !== 'Fresh'"
          class="text-warning"
        >
          {{ row.fresh }} · {{ t('harvester.storageSetup.nodes.staleWarning') }}
        </span>
        <details class="ml-auto">
          <summary>{{ t('harvester.storageSetup.nodes.checkEvidence', { count: row.checks.length }) }}</summary>
          <ul class="evidence-list">
            <li
              v-for="check in row.checks"
              :key="check.id"
            >
              <span class="mono">{{ check.id }}</span>:
              {{ row.fresh === 'Fresh' ? check.result : 'Unknown' }} / {{ check.reason }} / {{ check.evidenceLevel }}
              <span v-if="row.fresh !== 'Fresh'">
                ({{ t('harvester.storageSetup.nodes.lastCollected') }}: {{ check.result }})
              </span>
            </li>
          </ul>
        </details>
      </div>
    </SimpleBox>
  </section>
</template>
