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
import { Card } from '@components/Card';
import { Banner } from '@components/Banner';
import { Checkbox } from '@components/Form/Checkbox';
import { LabeledInput } from '@components/Form/LabeledInput';
import LabeledSelect from '@shell/components/form/LabeledSelect';
import {
  API_VERSION,
  errorText,
  validateRun,
  type RunMode,
  type RunRequest,
  type StorageConnection,
  type StorageSetupApi,
} from '../../utils/storage-setup/api';

const props = defineProps<{
  api: StorageSetupApi;
  connection: StorageConnection;
  allowedNodeNames: string[];
  approvedStorageClassNames: string[];
  busy: boolean;
  multiNodeBlock?: boolean;
}>();

const emit = defineEmits<{
  confirmed: [request: RunRequest];
  close: [];
}>();

const store = useStore();
const { t } = useI18n(store);

const mode = ref<RunMode>('PreflightReadOnly');
const acknowledged = ref(false);
const provisioned = ref(1073741824);
const writeBytes = ref(4096);
const timeout = ref(300);
const nodes = ref<string[]>(props.allowedNodeNames.slice(0, 1));

const classes = computed(() => props.connection.spec.storageClassRefs
  .map((r) => r.name)
  .filter((n) => props.approvedStorageClassNames.includes(n)));

const classOptions = computed(() => classes.value.map((item) => ({
  label: item,
  value: item,
})));

const modeOptions = computed(() => [
  {
    label: t('harvester.storageSetup.dialog.modes.preflight'),
    value: 'PreflightReadOnly',
  },
  {
    label: t('harvester.storageSetup.dialog.modes.singleNode'),
    value: 'ProvisionAttach',
  },
  {
    label:    t('harvester.storageSetup.dialog.modes.multiNode'),
    value:    'MultiNodeBlock',
    disabled: !props.multiNodeBlock,
  },
]);

const className = ref(classes.value[0] ?? '');
const error = ref('');
const checking = ref(false);
const abort = new AbortController();

onMounted(() => {
  if (typeof window !== 'undefined') {
    window.addEventListener('keydown', onKeydown);
  }
});

onScopeDispose(() => {
  abort.abort();

  if (typeof window !== 'undefined') {
    window.removeEventListener('keydown', onKeydown);
  }
});

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape' && !props.busy && !checking.value) {
    emit('close');
  }
}

watch(mode, () => {
  acknowledged.value = false;
  error.value = '';
  nodes.value = props.allowedNodeNames.slice(0, mode.value === 'MultiNodeBlock' ? 2 : 1);
});

const readonly = computed(() => mode.value === 'PreflightReadOnly');

function toggleNode(nodeName: string, checked: boolean) {
  if (checked && !nodes.value.includes(nodeName)) {
    nodes.value = [...nodes.value, nodeName];
  } else if (!checked) {
    nodes.value = nodes.value.filter((n) => n !== nodeName);
  }
}

async function confirm() {
  if (props.busy || checking.value) {
    return;
  }

  checking.value = true;
  error.value = '';

  try {
    if (mode.value === 'MultiNodeBlock' && !props.multiNodeBlock) {
      throw new Error('MultiNodeBlock disabled');
    }

    if (
      !classes.value.includes(className.value) ||
      nodes.value.some((n) => !props.allowedNodeNames.includes(n))
    ) {
      throw new Error('Invalid class or nodes');
    }

    const request: RunRequest = {
      apiVersion: API_VERSION,
      kind:       'StorageValidationRun',
      metadata:   { generateName: 'storage-validation-' },
      spec:       {
        connectionRef: {
          name: props.connection.metadata.name,
          uid:  props.connection.metadata.uid ?? '',
        },
        storageClassRef: { name: className.value },
        mode:            mode.value,
        nodeNames:       [...nodes.value],
        timeoutSeconds:  Number(timeout.value),
        effects:         readonly.value ? {
          acknowledged:        false,
          maxProvisionedBytes: 0,
          maxWriteBytes:       0,
        } : {
          acknowledged:        acknowledged.value,
          maxProvisionedBytes: Number(provisioned.value),
          maxWriteBytes:       Number(writeBytes.value),
        },
        cleanupPolicy:           'DeleteTestResources',
        ttlSecondsAfterFinished: 86400,
      },
    };

    validateRun(request);
    const sc = await props.api.getStorageClass(className.value, abort.signal);

    if (
      sc.provisioner !== props.connection.spec.driverRef.provisioner ||
      (!readonly.value && sc.reclaimPolicy !== 'Delete')
    ) {
      throw new Error('CSI provisioner or Delete reclaimPolicy mismatch');
    }

    if (!abort.signal.aborted) {
      emit('confirmed', request);
    }
  } catch (cause) {
    if (!abort.signal.aborted) {
      error.value = cause instanceof Error && cause.name !== 'ApiError' ? t('harvester.storageSetup.dialog.validationError') : errorText(cause);
    }
  } finally {
    checking.value = false;
  }
}
</script>

<template>
  <div
    class="modal-overlay"
    @click.self="!busy && !checking && emit('close')"
  >
    <div class="modal-dialog-box">
      <Card :show-highlight-border="false">
        <template #title>
          <h4 class="m-0">
            {{ t('harvester.storageSetup.dialog.title') }}
          </h4>
        </template>

        <template #body>
          <div class="mb-15">
            <LabeledSelect
              v-model:value="mode"
              :label="t('harvester.storageSetup.dialog.mode')"
              :options="modeOptions"
              :disabled="busy || checking"
            />
          </div>

          <p
            v-if="!multiNodeBlock"
            class="text-muted field-hint mb-15"
          >
            {{ t('harvester.storageSetup.dialog.multiNodeDisabledHint') }}
          </p>

          <div class="mb-15">
            <LabeledSelect
              v-model:value="className"
              :label="t('harvester.storageSetup.dialog.approvedClass')"
              :options="classOptions"
              :disabled="busy || checking"
              required
            />
          </div>

          <div class="node-choice-box mb-15">
            <div class="text-muted field-hint mb-10">
              {{ t('harvester.storageSetup.dialog.targetNodes') }}
            </div>
            <div class="node-choice-list">
              <Checkbox
                v-for="node in allowedNodeNames"
                :key="node"
                :value="nodes.includes(node)"
                :label="node"
                :disabled="busy || checking"
                @update:value="toggleNode(node, $event)"
              />
            </div>
          </div>

          <div class="mb-15">
            <LabeledInput
              v-model:value="timeout"
              type="number"
              min="30"
              max="1800"
              :label="t('harvester.storageSetup.dialog.timeout')"
              :disabled="busy || checking"
              required
            />
          </div>

          <Banner
            v-if="readonly"
            color="info"
            class="mb-15"
          >
            {{ t('harvester.storageSetup.dialog.readonlyNotice') }}
          </Banner>

          <template v-else>
            <p class="text-muted field-hint mb-10">
              {{ t('harvester.storageSetup.dialog.dedicatedPvcNotice') }}
            </p>
            <Banner
              v-if="mode === 'MultiNodeBlock'"
              color="info"
              class="mb-15"
            >
              {{ t('harvester.storageSetup.dialog.multiNodeNotice') }}
            </Banner>

            <div class="row mb-15">
              <div class="col span-6">
                <LabeledInput
                  v-model:value="provisioned"
                  type="number"
                  min="1073741824"
                  max="10737418240"
                  :label="t('harvester.storageSetup.dialog.maxProvisionedBytes')"
                  :disabled="busy || checking"
                  required
                />
              </div>
              <div class="col span-6">
                <LabeledInput
                  v-model:value="writeBytes"
                  type="number"
                  min="4096"
                  max="1048576"
                  :label="t('harvester.storageSetup.dialog.maxWriteBytes')"
                  :disabled="busy || checking"
                  required
                />
              </div>
            </div>

            <p class="text-muted field-hint mb-10">
              {{ t('harvester.storageSetup.dialog.budgetFootnote') }}
            </p>

            <Checkbox
              v-model:value="acknowledged"
              :label="t('harvester.storageSetup.dialog.acknowledgeEffects')"
              :disabled="busy || checking"
            />
          </template>

          <Banner
            v-if="error"
            color="error"
            class="mt-15"
          >
            {{ error }}
          </Banner>
        </template>

        <template #actions>
          <div class="modal-actions">
            <button
              type="button"
              class="btn role-secondary mr-10"
              :disabled="busy || checking"
              @click="emit('close')"
            >
              {{ t('generic.cancel') }}
            </button>
            <button
              type="button"
              class="btn role-primary"
              :disabled="busy || checking || (!readonly && !acknowledged)"
              @click="confirm"
            >
              {{ checking ? t('harvester.storageSetup.dialog.checking') : t('harvester.storageSetup.dialog.submit') }}
            </button>
          </div>
        </template>
      </Card>
    </div>
  </div>
</template>
