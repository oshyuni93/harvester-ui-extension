"""StorageValidationRun 교육용 오퍼레이터: 실제 API 호출을 사용하는 단일 worker 예제.
자동 배포하지 않습니다. 기본은 부작용 시험 비활성. 실제 SAN/클러스터 실행은 미검증입니다.
지원: PreflightReadOnly, ProvisionAttach, MultiNodeBlock (FC/iSCSI).
운영용에는 leader election, Admission, quota, node agent, SAN 삭제 확인 어댑터가 더 필요합니다.
"""
from __future__ import annotations
import argparse
import copy
import hashlib
import json
import logging
import re
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

from kubernetes import client, config
from kubernetes.client.exceptions import ApiException
from kubernetes.utils.quantity import parse_quantity
from block_probe import payload_for

GROUP, VERSION = 'storage.example.com', 'v1alpha1'
RUNS, CONNECTIONS, REPORTS = 'storagevalidationruns', 'storageconnections', 'nodestoragereports'
FINALIZER = GROUP + '/test-cleanup'
RUN_LABEL = GROUP + '/run-uid'
APPROVED_SC = GROUP + '/validation-enabled'
GIB, WRITE_BYTES = 1073741824, 4096
TERMINAL = {'Succeeded', 'Failed', 'Cancelled'}


def now() -> str:
    return datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')


def date(value: str) -> datetime:
    return datetime.fromisoformat(value.replace('Z', '+00:00'))


def prefix(run: dict) -> str:
    return 'svr-' + hashlib.sha256(run['metadata']['uid'].encode()).hexdigest()[:20]


def owner(run: dict) -> dict:
    return {'apiVersion': f'{GROUP}/{VERSION}', 'kind': 'StorageValidationRun',
            'name': run['metadata']['name'], 'uid': run['metadata']['uid'],
            'controller': True, 'blockOwnerDeletion': True}


def owned(resource: dict, run: dict) -> bool:
    meta = resource['metadata']
    return (meta.get('labels', {}).get(RUN_LABEL) == run['metadata']['uid'] and
            any(o.get('uid') == run['metadata']['uid'] and o.get('controller')
                and o.get('kind') == 'StorageValidationRun'
                and o.get('apiVersion') == f'{GROUP}/{VERSION}'
                for o in meta.get('ownerReferences', [])))


def class_digest(sc: dict) -> str:
    fields = {k: sc.get(k) for k in ['provisioner', 'parameters', 'reclaimPolicy',
              'volumeBindingMode', 'allowedTopologies', 'mountOptions']}
    fields['approved'] = sc['metadata'].get('annotations', {}).get(APPROVED_SC)
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def resource_ref(resource: dict) -> dict:
    return {k: resource['metadata'][k] for k in ['name', 'uid', 'namespace']
            if k in resource['metadata']} | {'apiVersion': resource['apiVersion'], 'kind': resource['kind']}


def matches_template(actual, expected):
    """API 기본값은 허용하되 명시한 값과 배열의 추가/교체는 거부합니다."""
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(matches_template(actual.get(k), v) for k, v in expected.items())
    if isinstance(expected, list):
        return isinstance(actual, list) and len(actual) == len(expected) and all(matches_template(a, b) for a, b in zip(actual, expected))
    return actual == expected


class GuardError(Exception):
    pass


class Kube:
    """SDK 모델은 dict로 정규화합니다. 예제는 API 호출에 15초 제한을 둡니다."""
    def __init__(self):
        self.api = client.ApiClient()
        self.core = client.CoreV1Api(self.api)
        self.storage = client.StorageV1Api(self.api)
        self.custom = client.CustomObjectsApi(self.api)

    def call(self, fn, *args, **kwargs) -> Any:
        try:
            return self.api.sanitize_for_serialization(fn(*args, _request_timeout=15, **kwargs))
        except ApiException as e:
            if e.status == 404:
                return None
            raise

    def get_run(self, ns, name):
        return self.call(self.custom.get_namespaced_custom_object, GROUP, VERSION, ns, RUNS, name)

    def list_runs(self, ns):
        result = self.call(self.custom.list_namespaced_custom_object, GROUP, VERSION, ns, RUNS)
        return result['items']

    def save_status(self, run, status):
        body = copy.deepcopy(run)
        body['status'] = status
        return self.call(self.custom.replace_namespaced_custom_object_status,
                         GROUP, VERSION, run['metadata']['namespace'], RUNS, run['metadata']['name'], body)

    def save_metadata(self, run, finalizers):
        body = copy.deepcopy(run)
        body['metadata']['finalizers'] = finalizers
        # PUT의 resourceVersion으로 CAS. 변경 충돌은 main loop가 다시 GET해서 재시도합니다.
        return self.call(self.custom.replace_namespaced_custom_object,
                         GROUP, VERSION, run['metadata']['namespace'], RUNS, run['metadata']['name'], body)

    def connection(self, ns, name):
        return self.call(self.custom.get_namespaced_custom_object, GROUP, VERSION, ns, CONNECTIONS, name)

    def report(self, name):
        return self.call(self.custom.get_cluster_custom_object, GROUP, VERSION, REPORTS, name)

    def node(self, name):
        return self.call(self.core.read_node, name)

    def csi_node(self, name):
        return self.call(self.storage.read_csi_node, name)

    def storage_class(self, name):
        return self.call(self.storage.read_storage_class, name)

    def pvc(self, ns, name):
        return self.call(self.core.read_namespaced_persistent_volume_claim, name, ns)

    def pv(self, name):
        return self.call(self.core.read_persistent_volume, name)

    def pod(self, ns, name):
        return self.call(self.core.read_namespaced_pod, name, ns)

    def configmap(self, ns, name):
        return self.call(self.core.read_namespaced_config_map, name, ns)

    def attachments(self, pv_name):
        result = self.call(self.storage.list_volume_attachment)
        return [a for a in result['items'] if a['spec']['source'].get('persistentVolumeName') == pv_name]

    def create(self, kind, ns, body):
        methods = {'Pod': self.core.create_namespaced_pod,
                   'PersistentVolumeClaim': self.core.create_namespaced_persistent_volume_claim,
                   'ConfigMap': self.core.create_namespaced_config_map}
        return self.call(methods[kind], ns, body)

    def delete(self, kind, ns, name, uid):
        methods = {'Pod': self.core.delete_namespaced_pod,
                   'PersistentVolumeClaim': self.core.delete_namespaced_persistent_volume_claim,
                   'ConfigMap': self.core.delete_namespaced_config_map}
        return self.call(methods[kind], name, ns, body={'preconditions': {'uid': uid}})


class UnknownDeletionVerifier:
    """여기에 Unity의 읽기 전용 삭제 확인 어댑터를 주입해야 합니다.
    None: 확인 불가, False: 아직 존재, True: 백엔드 삭제 확인.
    PV가 없다는 사실을 True로 바꾸지 않습니다.
    """
    def is_deleted(self, driver: str, volume_handle: str):
        return None


class Reconciler:
    def __init__(self, kube, *, allowed_classes, image, enable_effects=False, verifier=None):
        self.k = kube
        self.allowed_classes = set(allowed_classes)
        self.image = image
        self.enable_effects = enable_effects
        self.verifier = verifier or UnknownDeletionVerifier()

    def save(self, run, status):
        status['observedGeneration'] = run['metadata'].get('generation', 1)
        return self.k.save_status(run, status)

    def condition(self, st, kind, value, reason, message):
        conditions = [c for c in st.get('conditions', []) if c['type'] != kind]
        conditions.append({'type': kind, 'status': value, 'reason': reason,
                           'message': message[:2048], 'lastTransitionTime': now()})
        st['conditions'] = conditions

    def failure(self, run, st, reason):
        st.update({'testOutcome': 'Failed', 'terminalReason': reason[:128]})
        if FINALIZER in run['metadata'].get('finalizers', []):
            st['phase'] = 'CleaningUp'
            st.setdefault('cleanup', {'state': 'Pending', 'backendDeletion': 'Pending'})
        else:
            st.update({'phase': 'Failed', 'finishedAt': now(),
                       'cleanup': {'state': 'Complete', 'backendDeletion': 'NotApplicable'}})
        self.condition(st, 'TestPassed', 'False', 'ValidationFailed', reason)
        self.save(run, st)

    def preflight(self, run):
        ns, spec = run['metadata']['namespace'], run['spec']
        conn = self.k.connection(ns, spec['connectionRef']['name'])
        if not conn or conn['metadata']['uid'] != spec['connectionRef']['uid']:
            raise GuardError('ConnectionUIDMismatch')
        cs = conn['spec']
        if conn['metadata'].get('deletionTimestamp') or cs.get('paused') or cs['transport'] not in {'FC', 'iSCSI'}:
            raise GuardError('ConnectionPausedOrUnsupportedTransport')
        sc_name = spec['storageClassRef']['name']
        class_allowed = (
            sc_name in self.allowed_classes
            or (spec['mode'] == 'PreflightReadOnly' and '*' in self.allowed_classes)
        )
        if not class_allowed or sc_name not in {r['name'] for r in cs['storageClassRefs']}:
            raise GuardError('StorageClassNotApproved')
        sc = self.k.storage_class(sc_name)
        if not sc or sc['provisioner'] != cs['driverRef']['provisioner']:
            raise GuardError('StorageClassProvisionerMismatch')
        if spec['mode'] != 'PreflightReadOnly':
            if sc.get('reclaimPolicy', 'Delete') != 'Delete':
                raise GuardError('TestStorageClassMustDelete')
            if sc['metadata'].get('annotations', {}).get(APPROVED_SC) != 'true':
                raise GuardError('DedicatedTestStorageClassRequired')
        nodes = []
        expected = cs.get('expectations', {})
        for name in spec['nodeNames']:
            node, report, csi = self.k.node(name), self.k.report(name), self.k.csi_node(name)
            if (not node or node['metadata']['name'] != name or not report or
                    report.get('metadata', {}).get('deletionTimestamp') or
                    report['spec']['nodeRef'] != {'name': name, 'uid': node['metadata']['uid']}):
                raise GuardError('NodeReportIdentityMismatch')
            labels = node['metadata'].get('labels', {})
            if not all(labels.get(k) == v for k, v in cs['nodeSelector'].items()):
                raise GuardError('NodeOutsideConnection')
            if node['metadata'].get('deletionTimestamp') or not any(c['type'] == 'Ready' and c['status'] == 'True'
                       for c in node.get('status', {}).get('conditions', [])):
                raise GuardError('NodeNotReady')
            rs = report.get('status', {})
            age = (datetime.now(timezone.utc) - date(rs.get('receivedAt', '1970-01-01T00:00:00Z'))).total_seconds()
            if age < -30 or age > expected.get('maxReportAgeSeconds', 120) or rs.get('collectionState') == 'Unavailable':
                raise GuardError('NodeReportStale')
            if cs['transport'] == 'FC':
                if sum(p['portState'] == 'Online' for p in rs.get('fcPorts', [])) < expected.get('minOnlineHBAPorts', 1):
                    raise GuardError('InsufficientOnlineFCPorts')
            else:
                iscsi = rs.get('iscsi', {})
                if (iscsi.get('initiatorState') != 'Observed' or not re.fullmatch(
                        r'(iqn\.[^\s]+|eui\.[0-9a-fA-F]{16}|naa\.[0-9a-fA-F]+)', iscsi.get('initiatorName') or '')):
                    raise GuardError('ISCSIInitiatorNotReported')
                # 기존 session이 0개여도 새 LUN 접근 실패를 뜻하지 않습니다.
            csi_owners = csi.get('metadata', {}).get('ownerReferences', []) if csi else []
            if (not csi or (csi_owners and not any(o.get('kind') == 'Node' and o.get('uid') == node['metadata']['uid'] for o in csi_owners)) or
                    not any(d['name'] == sc['provisioner'] for d in csi['spec'].get('drivers', []))):
                raise GuardError('CSINodeNotRegistered')
            if rs.get('multipath', {}).get('serviceState') != 'Running':
                raise GuardError('MultipathNotRunningOrUnknown')
            nodes.append({'name': name, 'uid': node['metadata']['uid']})
        return {'connectionUID': conn['metadata']['uid'],
                'connectionGeneration': conn['metadata'].get('generation', 1),
                'storageClassUID': sc['metadata']['uid'],
                'storageClassResourceVersion': sc['metadata']['resourceVersion'],
                'storageClassDigest': class_digest(sc), 'nodes': nodes,
                'runSpecDigest': hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()}

    def frozen_ok(self, old, current):
        # 관련 없는 metadata 변경은 시험 중단 사유로 삼지 않습니다.
        keys = ['connectionUID', 'connectionGeneration', 'storageClassUID', 'storageClassDigest', 'nodes', 'runSpecDigest']
        return all(old.get(k) == current.get(k) for k in keys)

    def metadata(self, run, name):
        return {'name': name, 'namespace': run['metadata']['namespace'],
                'labels': {RUN_LABEL: run['metadata']['uid']}, 'ownerReferences': [owner(run)]}

    def ensure(self, run, st, kind, name, body, getter):
        ns = run['metadata']['namespace']
        existing = getter(ns, name)
        recorded = next((r for r in st.get('testResources', []) if r['kind'] == kind and r['name'] == name), None)
        if existing is None:
            if recorded:
                raise GuardError('RecordedTestResourceMissing')
            try:
                existing = self.k.create(kind, ns, body)
            except ApiException as e:
                if e.status != 409:
                    raise
                existing = getter(ns, name)
        if not existing or not owned(existing, run):
            raise GuardError('ForeignTestResource')
        if recorded and recorded['uid'] != existing['metadata']['uid']:
            raise GuardError('TestResourceUIDChanged')
        if kind == 'PersistentVolumeClaim':
            actual = existing['spec']
            if (actual.get('storageClassName') != body['spec']['storageClassName'] or
                    actual.get('volumeMode') != 'Block' or actual.get('accessModes') != self.access_modes(run) or
                    parse_quantity(actual['resources']['requests']['storage']) != GIB or
                    any(actual.get(k) for k in ['dataSource', 'dataSourceRef', 'selector', 'volumeAttributesClassName'])):
                raise GuardError('TestPVCSpecChanged')
        if kind == 'Pod':
            actual = existing['spec']
            if (not matches_template(actual, body['spec']) or actual.get('initContainers') or actual.get('ephemeralContainers') or
                    any(actual.get(k, False) for k in ['hostNetwork', 'hostPID', 'hostIPC']) or
                    any(c.get('securityContext', {}).get('privileged', False) for c in actual.get('containers', []))):
                raise GuardError('TestPodTemplateChanged')
        if kind == 'ConfigMap' and (existing.get('data') != body['data'] or existing.get('immutable') is not True):
            raise GuardError('ApprovalMarkerChanged')
        refs = [r for r in st.get('testResources', []) if not (r['kind'] == kind and r['name'] == name)]
        st['testResources'] = refs + [resource_ref(existing)]
        return existing

    def validate_spec(self, spec):
        allowed = {'connectionRef', 'storageClassRef', 'mode', 'nodeNames', 'timeoutSeconds',
                   'effects', 'cleanupPolicy', 'ttlSecondsAfterFinished'}
        if set(spec) - allowed or set(spec['connectionRef']) != {'name', 'uid'} or set(spec['storageClassRef']) != {'name'}:
            raise GuardError('ExistingVolumeInputsForbidden')
        if spec['mode'] not in {'PreflightReadOnly', 'ProvisionAttach', 'MultiNodeBlock'}:
            raise GuardError('ModeNotImplementedInExample')
        nodes = spec['nodeNames']
        if (not isinstance(nodes, list) or not 1 <= len(nodes) <= 8 or
                not all(isinstance(n, str) and n for n in nodes) or len(set(nodes)) != len(nodes)):
            raise GuardError('InvalidTestBudgetOrNodes')
        if not 30 <= spec.get('timeoutSeconds', 300) <= 1800 or spec['cleanupPolicy'] != 'DeleteTestResources':
            raise GuardError('InvalidTimeoutOrCleanupPolicy')
        effects = spec['effects']
        if set(effects) != {'acknowledged', 'maxProvisionedBytes', 'maxWriteBytes'}:
            raise GuardError('InvalidTestBudgetOrNodes')
        if spec['mode'] == 'PreflightReadOnly':
            if effects.get('acknowledged') or effects['maxProvisionedBytes'] != 0 or effects['maxWriteBytes'] != 0:
                raise GuardError('ReadOnlyModeMustHaveZeroEffects')
        else:
            if not self.enable_effects or effects.get('acknowledged') is not True:
                raise GuardError('SideEffectsDisabledOrNotAcknowledged')
            required_nodes = len(nodes) == 1 if spec['mode'] == 'ProvisionAttach' else 2 <= len(nodes) <= 8
            if (not required_nodes or not GIB <= effects['maxProvisionedBytes'] <= 10737418240 or
                    not WRITE_BYTES <= effects['maxWriteBytes'] <= 1048576):
                raise GuardError('InvalidTestBudgetOrNodes')

    def access_modes(self, run):
        return ['ReadWriteMany'] if run['spec']['mode'] == 'MultiNodeBlock' else ['ReadWriteOnce']

    def consumers(self, run):
        name = prefix(run)
        nodes = run['spec']['nodeNames']
        if run['spec']['mode'] != 'MultiNodeBlock':
            return [(name + '-probe', nodes[0], 'writer')]
        return [(name + '-writer', nodes[0], 'writer')] + [
            (name + '-reader-' + str(i), node, 'reader') for i, node in enumerate(nodes[1:], 1)]

    def gate_body(self, run, *, reader=False):
        name = prefix(run) + ('-read-approval' if reader else '-approval')
        return {'apiVersion': 'v1', 'kind': 'ConfigMap', 'metadata': self.metadata(run, name),
                'immutable': True, 'data': {'approved': run['metadata']['uid']}}

    def pvc_body(self, run):
        return {'apiVersion': 'v1', 'kind': 'PersistentVolumeClaim',
                'metadata': self.metadata(run, prefix(run) + '-disk'),
                'spec': {'storageClassName': run['spec']['storageClassRef']['name'],
                         'accessModes': self.access_modes(run), 'volumeMode': 'Block',
                         'resources': {'requests': {'storage': '1Gi'}}}}

    def pod_body(self, run, node=None, role='writer', pod_name=None):
        name = prefix(run)
        node = node or run['spec']['nodeNames'][0]
        pod_name = pod_name or self.consumers(run)[0][0]
        gate_name = name + ('-read-approval' if role == 'reader' else '-approval')
        return {'apiVersion': 'v1', 'kind': 'Pod', 'metadata': self.metadata(run, pod_name),
            'spec': {'restartPolicy': 'Never', 'automountServiceAccountToken': False,
                'activeDeadlineSeconds': run['spec'].get('timeoutSeconds', 300),
                # nodeName으로 scheduler를 우회하지 않습니다. WFFC 볼륨 바인딩을 지원합니다.
                'affinity': {'nodeAffinity': {'requiredDuringSchedulingIgnoredDuringExecution': {
                    'nodeSelectorTerms': [{'matchFields': [{'key': 'metadata.name', 'operator': 'In',
                        'values': [node]}]}]}}},
                'securityContext': {'seccompProfile': {'type': 'RuntimeDefault'}},
                'containers': [{'name': 'probe', 'image': self.image,
                    'command': ['python3', '/app/block_probe.py'],
                    'env': [{'name': 'RUN_UID', 'value': run['metadata']['uid']},
                            {'name': 'PROBE_ROLE', 'value': role},
                            {'name': 'NODE_NAME', 'valueFrom': {'fieldRef': {'fieldPath': 'spec.nodeName'}}},
                            {'name': 'POD_UID', 'valueFrom': {'fieldRef': {'fieldPath': 'metadata.uid'}}},
                            {'name': 'APPROVAL_TIMEOUT_SECONDS', 'value': str(run['spec'].get('timeoutSeconds', 300))}],
                    'securityContext': {'runAsUser': 0, 'allowPrivilegeEscalation': False,
                        'readOnlyRootFilesystem': True, 'capabilities': {'drop': ['ALL']}},
                    'resources': {'requests': {'cpu': '100m', 'memory': '64Mi'},
                                  'limits': {'cpu': '200m', 'memory': '128Mi'}},
                    'volumeDevices': [{'name': 'test', 'devicePath': '/dev/validation'}],
                    'volumeMounts': [{'name': 'approval', 'mountPath': '/approval', 'readOnly': True}],
                    'terminationMessagePolicy': 'File'}],
                'volumes': [{'name': 'test', 'persistentVolumeClaim': {'claimName': name + '-disk', 'readOnly': role == 'reader'}},
                            {'name': 'approval', 'configMap': {'name': gate_name, 'optional': True}}]}}

    def inspect_consumers(self, run, st):
        pods = []
        for pod_name, node_name, role in self.consumers(run):
            pod = self.ensure(run, st, 'Pod', pod_name,
                              self.pod_body(run, node_name, role, pod_name), self.k.pod)
            assigned = pod['spec'].get('nodeName')
            if assigned and assigned != node_name:
                raise GuardError('PodNodeIdentityMismatch')
            if pod['metadata'].get('deletionTimestamp'):
                raise GuardError('ConsumerPodDeleting')
            pods.append((pod, node_name, role))
        return pods

    def prove_volume(self, run, pvc, pv):
        if not pv or not owned(pvc, run):
            raise GuardError('UnsafeVolumeOwnership')
        # cleanup에도 같은 PVC 검증을 적용하여 clone/기존 볼륨 입력을 보존합니다.
        ps = pvc['spec']
        if (ps.get('volumeMode') != 'Block' or ps.get('accessModes') != self.access_modes(run) or
                ps.get('storageClassName') != run['spec']['storageClassRef']['name'] or
                parse_quantity(ps['resources']['requests']['storage']) != GIB or
                any(ps.get(k) for k in ['dataSource', 'dataSourceRef', 'selector', 'volumeAttributesClassName'])):
            raise GuardError('TestPVCSpecChanged')
        claim = pv['spec'].get('claimRef', {})
        if (claim.get('uid') != pvc['metadata']['uid'] or claim.get('name') != pvc['metadata']['name'] or
                claim.get('namespace') != run['metadata']['namespace'] or ps.get('volumeName') != pv['metadata']['name']):
            raise GuardError('PVClaimUIDMismatch')
        if pv['spec'].get('volumeMode') != 'Block' or pv['spec'].get('persistentVolumeReclaimPolicy') != 'Delete':
            raise GuardError('UnexpectedPVModeOrReclaimPolicy')
        if pv['spec'].get('accessModes') != self.access_modes(run):
            raise GuardError('PVAccessModesMismatch')
        if pv['spec'].get('storageClassName') != run['spec']['storageClassRef']['name']:
            raise GuardError('PVStorageClassMismatch')
        storage_class = self.k.storage_class(run['spec']['storageClassRef']['name'])
        if not storage_class:
            raise GuardError('StorageClassMissingDuringCleanup')
        provisioner = storage_class['provisioner']
        csi = pv['spec'].get('csi', {})
        if csi.get('driver') != provisioner or not csi.get('volumeHandle'):
            raise GuardError('UnexpectedCSIVolume')
        if pv['metadata'].get('annotations', {}).get('pv.kubernetes.io/provisioned-by') != provisioner:
            raise GuardError('DynamicProvisioningNotProven')
        if date(pv['metadata']['creationTimestamp']) < date(pvc['metadata']['creationTimestamp']):
            raise GuardError('PreExistingPVRejected')
        pv_capacity = pv['spec'].get('capacity', {}).get('storage')
        pvc_capacity = pvc.get('status', {}).get('capacity', {}).get('storage')
        if not pv_capacity or not pvc_capacity:
            raise GuardError('VolumeCapacityNotReported')
        if parse_quantity(pv_capacity) > GIB or parse_quantity(pvc_capacity) > GIB:
            raise GuardError('ProvisionedCapacityExceedsBudget')
        if parse_quantity(pv_capacity) != GIB or parse_quantity(pvc_capacity) != GIB:
            raise GuardError('ProvisionedCapacityMismatch')
        return csi

    def record_volume(self, run, st, pvc, pv):
        csi = self.prove_volume(run, pvc, pv)
        for resource in [pvc, pv]:
            recorded = next((r for r in st.get('testResources', []) if r['kind'] == resource['kind']), None)
            if recorded and recorded['uid'] != resource['metadata']['uid']:
                raise GuardError(resource['kind'] + 'UIDChangedDuringValidation')
        backend = {'driver': csi['driver'], 'volumeHandle': csi['volumeHandle']}
        if st.get('backendVolumeRef') and st['backendVolumeRef'] != backend:
            raise GuardError('CSIVolumeIdentityChanged')
        proof = {'pvcUID': pvc['metadata']['uid'], 'pvUID': pv['metadata']['uid'],
                 'pvName': pv['metadata']['name'], 'driver': csi['driver'], 'volumeHandle': csi['volumeHandle'],
                 'volumeMode': 'Block', 'accessModes': self.access_modes(run),
                 'provisionedBytes': GIB, 'writeBytes': WRITE_BYTES,
                 'maxProvisionedBytes': run['spec']['effects']['maxProvisionedBytes'],
                 'maxWriteBytes': run['spec']['effects']['maxWriteBytes']}
        if st.get('volumeProof') and st['volumeProof'] != proof:
            raise GuardError('VolumeProofChanged')
        st['volumeProof'] = proof
        st['backendVolumeRef'] = backend
        st['testResources'] = [r for r in st.get('testResources', []) if r['kind'] != 'PersistentVolume'] + [resource_ref(pv)]

    def result(self, run, pod, node_name, role):
        if pod['spec'].get('nodeName') != node_name:
            raise GuardError('PodNodeIdentityMismatch')
        phase = pod.get('status', {}).get('phase')
        if phase == 'Failed':
            raise GuardError('ProbePodFailed')
        if phase != 'Succeeded':
            return None
        containers = pod['status'].get('containerStatuses', [])
        terminated = next((c.get('state', {}).get('terminated') for c in containers if c['name'] == 'probe'), None)
        if not terminated or terminated.get('exitCode') != 0:
            raise GuardError('NoSuccessfulProbeTermination')
        report = json.loads(terminated.get('message', '{}'))
        digest = hashlib.sha256(payload_for(run['metadata']['uid'])).hexdigest()
        if (not isinstance(report, dict) or report.get('runUID') != run['metadata']['uid'] or
                report.get('role') != role or report.get('nodeName') != node_name or
                report.get('podUID') != pod['metadata']['uid'] or report.get('bytesRead') != WRITE_BYTES or
                type(report.get('bytesRead')) is not int or type(report.get('bytesWritten')) is not int or
                report.get('bytesWritten') != (WRITE_BYTES if role == 'writer' else 0) or
                report.get('sha256') != digest or report.get('passed') is not True):
            raise GuardError('ProbeResultInvalid')
        return {k: report[k] for k in ['runUID', 'role', 'nodeName', 'podUID', 'bytesRead', 'bytesWritten', 'sha256', 'passed']} | {
            'podName': pod['metadata']['name'],
            'nodeUID': next(n['uid'] for n in run['status']['frozenInputs']['nodes'] if n['name'] == node_name)}

    def node_still_ready(self, run, node_name):
        node = self.k.node(node_name)
        frozen = next((n for n in run.get('status', {}).get('frozenInputs', {}).get('nodes', [])
                       if n['name'] == node_name), None)
        return bool(node and frozen and node['metadata']['name'] == node_name and
                    not node['metadata'].get('deletionTimestamp') and
                    node['metadata']['uid'] == frozen['uid'] and any(
                    c['type'] == 'Ready' and c['status'] == 'True' for c in node.get('status', {}).get('conditions', [])))

    def cleanup_consumers(self, run, st):
        """정상 grace 삭제만 요청. 비응답 Node에서 API 소실은 fencing/종료 증거가 아닙니다."""
        ns = run['metadata']['namespace']
        records = {r['podName']: r for r in st.get('consumerCleanup', [])}
        all_absent = True
        for pod_name, node_name, role in self.consumers(run):
            pod = self.k.pod(ns, pod_name)
            ref = next((r for r in st.get('testResources', []) if r['kind'] == 'Pod' and r['name'] == pod_name), None)
            previous = records.get(pod_name)
            if pod:
                all_absent = False
                if not owned(pod, run):
                    raise GuardError('ForeignPodBlocksCleanup')
                if (ref and ref['uid'] != pod['metadata']['uid']) or (previous and previous['podUID'] != pod['metadata']['uid']):
                    raise GuardError('PodUIDChangedDuringCleanup')
                assigned = pod['spec'].get('nodeName')
                if assigned and assigned != node_name:
                    raise GuardError('PodNodeIdentityMismatchDuringCleanup')
                statuses = pod.get('status', {}).get('containerStatuses', [])
                terminal = (pod.get('status', {}).get('phase') in {'Succeeded', 'Failed'} and
                            len(statuses) == 1 and statuses[0].get('name') == 'probe' and
                            statuses[0].get('state', {}).get('terminated') is not None)
                if run['spec']['mode'] == 'MultiNodeBlock' and not terminal and not self.node_still_ready(run, node_name):
                    raise GuardError('ConsumerTerminationUnverifiedNodeNotReady')
                # API status 기록을 삭제보다 먼저 저장해 재시작 후 비응답 Node를 판별합니다.
                records[pod_name] = {'podName': pod_name, 'podUID': pod['metadata']['uid'],
                                     'nodeName': node_name, 'role': role,
                                     'state': 'Terminated' if terminal else 'GracefulDeletionRequested'}
                st['consumerCleanup'] = list(records.values())
                st['testResources'] = [r for r in st.get('testResources', [])
                                       if not (r['kind'] == 'Pod' and r['name'] == pod_name)] + [resource_ref(pod)]
                self.save(run, st)
                if not pod['metadata'].get('deletionTimestamp'):
                    self.k.delete('Pod', ns, pod_name, pod['metadata']['uid'])
                return False
            if ref or previous:
                if run['spec']['mode'] == 'MultiNodeBlock' and (not previous or previous['state'] != 'Terminated'):
                    if not previous or not self.node_still_ready(run, node_name):
                        raise GuardError('ConsumerTerminationUnverifiedNodeNotReady')
                    records[pod_name] = previous | {'state': 'AbsentOnReadyNode'}
        st['consumerCleanup'] = list(records.values())
        return all_absent

    def cleanup(self, run, st):
        ns, name = run['metadata']['namespace'], prefix(run)
        # 결정적 이름을 사용하여 create 이후 status 기록 직전 재시작도 복구합니다.
        if not self.cleanup_consumers(run, st):
            return
        pvc = self.k.pvc(ns, name + '-disk')
        if pvc:
            if not owned(pvc, run):
                raise GuardError('ForeignPVCBlocksCleanup')
            previous = next((r for r in st.get('testResources', []) if r['kind'] == 'PersistentVolumeClaim'), None)
            if previous and previous['uid'] != pvc['metadata']['uid']:
                raise GuardError('PVCUIDChangedDuringCleanup')
            st['testResources'] = [r for r in st.get('testResources', []) if r['kind'] != 'PersistentVolumeClaim'] + [resource_ref(pvc)]
            pv_name = pvc.get('spec', {}).get('volumeName')
            if pv_name:
                pv = self.k.pv(pv_name)
                if pv:
                    # 기존/외부 PV에 결합됐으면 삭제로 원본 LUN을 지울 수 있으므로 보존합니다.
                    self.record_volume(run, st, pvc, pv)
                    self.save(run, st)  # 삭제 요청 전에 backend identity를 영속 기록합니다.
                    return self._delete_pvc_after_saved(run, pvc)
            if not pv_name:
                # Pending PVC의 CSI CreateVolume이 진행 중일 수 있습니다. 성공 회수라고 단정하지 않습니다.
                st['cleanup']['backendDeletion'] = 'Unverified'
                self.save(run, st)
                return self._delete_pvc_after_saved(run, pvc)
            # PV identity가 기록되지 않은 상태에서 PV까지 사라졌다면 소유권 확인 불가.
            if not st.get('backendVolumeRef'):
                raise GuardError('MissingBackendIdentity')
            self.k.delete('PersistentVolumeClaim', ns, pvc['metadata']['name'], pvc['metadata']['uid'])
            return
        # PVC 삭제 뒤에도 남은 PV / VolumeAttachment는 직접 강제 삭제하지 않습니다.
        for ref in st.get('testResources', []):
            if ref['kind'] == 'PersistentVolume':
                pv = self.k.pv(ref['name'])
                if pv is not None:
                    if pv['metadata']['uid'] != ref['uid']:
                        raise GuardError('PVUIDChangedDuringCleanup')
                    return
                if self.k.attachments(ref['name']):
                    return
        for suffix in ['-approval', '-read-approval']:
            gate = self.k.configmap(ns, name + suffix)
            if gate:
                if not owned(gate, run):
                    raise GuardError('ForeignApprovalBlocksCleanup')
                ref = next((r for r in st.get('testResources', []) if r['kind'] == 'ConfigMap' and r['name'] == name + suffix), None)
                if ref and ref['uid'] != gate['metadata']['uid']:
                    raise GuardError('GateUIDChangedDuringCleanup')
                self.k.delete('ConfigMap', ns, gate['metadata']['name'], gate['metadata']['uid'])
                return
        backend = st.get('backendVolumeRef')
        if backend:
            answer = self.verifier.is_deleted(backend['driver'], backend['volumeHandle'])
            if answer is not True:
                st['cleanup'].update({'state': 'Blocked', 'backendDeletion': 'Unverified' if answer is None else 'Pending',
                    'reason': 'BackendDeletionNotConfirmed', 'lastAttemptAt': now()})
                self.condition(st, 'CleanupVerified', 'Unknown', 'BackendDeletionNotConfirmed',
                               '기능 검증 결과와 SAN 회수 확인은 별개입니다. 삭제 확인 어댑터가 필요합니다.')
                self.save(run, st)
                return
            deletion = 'Confirmed'
        elif any(r['kind'] == 'PersistentVolumeClaim' for r in st.get('testResources', [])):
            st['cleanup'].update({'state': 'Blocked', 'backendDeletion': 'Unverified',
                                  'reason': 'ProvisioningRaceNeedsAudit'})
            self.save(run, st)
            return
        else:
            deletion = 'NotApplicable'
        st['cleanup'] = {'state': 'Complete', 'backendDeletion': deletion}
        self.condition(st, 'CleanupVerified', 'True',
                       'BackendDeletionConfirmed' if deletion == 'Confirmed' else 'NoTestVolumeCreated',
                       '시험 리소스 정리가 확인되었습니다.')
        outcome = st.get('testOutcome', 'Failed')
        st.update({'phase': {'Passed': 'Succeeded', 'Cancelled': 'Cancelled'}.get(outcome, 'Failed'),
                   'finishedAt': now()})
        self.save(run, st)
        current = self.k.get_run(ns, run['metadata']['name'])
        if current:
            self.k.save_metadata(current, [f for f in current['metadata'].get('finalizers', []) if f != FINALIZER])

    def _delete_pvc_after_saved(self, run, pvc):
        self.k.delete('PersistentVolumeClaim', run['metadata']['namespace'], pvc['metadata']['name'], pvc['metadata']['uid'])

    def reconcile(self, ns, name):
        run = self.k.get_run(ns, name)
        if not run:
            return
        st = copy.deepcopy(run.get('status', {}))
        if st.get('phase') in TERMINAL and st.get('cleanup', {}).get('state') == 'Complete':
            # status 확정 직후 재시작했다면 finalizer 제거를 재시도합니다.
            if FINALIZER in run['metadata'].get('finalizers', []):
                self.k.save_metadata(run, [f for f in run['metadata']['finalizers'] if f != FINALIZER])
            return
        cancelled = (run['metadata'].get('deletionTimestamp') or
                     run['metadata'].get('annotations', {}).get(GROUP + '/cancel-requested') == 'true' or
                     st.get('cancellation', {}).get('requested'))
        if cancelled and st.get('phase') != 'CleaningUp':
            st['cancellation'] = st.get('cancellation', {}) | {
                'requested': True, 'requestedAt': st.get('cancellation', {}).get('requestedAt', now()),
                'observedAt': now()}
            st.update({'phase': 'CleaningUp', 'testOutcome': 'Cancelled'})
            st.setdefault('cleanup', {'state': 'Pending', 'backendDeletion': 'Pending'})
            self.save(run, st)
            return
        if st.get('phase') == 'CleaningUp':
            st.setdefault('cleanup', {'state': 'InProgress', 'backendDeletion': 'Pending'})
            if st.get('cleanupDeadlineAt') and datetime.now(timezone.utc) > date(st['cleanupDeadlineAt']):
                self.condition(st, 'CleanupWithinDeadline', 'False', 'CleanupDeadlineExceeded',
                               '정리 기한을 넘겼습니다. finalizer를 보존하고 안전한 정리를 계속 재시도합니다.')
            try:
                self.cleanup(run, st)
            except GuardError as e:
                st['cleanup'].update({'state': 'Blocked', 'reason': str(e), 'message': '보존한 시험 리소스를 관리자가 확인해야 합니다.'})
                self.save(run, st)
            except (ValueError, KeyError, TypeError) as e:
                st['cleanup'].update({'state': 'Blocked', 'reason': 'CleanupInspectionError',
                                      'message': f'정리 증거를 해석할 수 없습니다: {type(e).__name__}'})
                self.save(run, st)
            return
        spec = run['spec']
        try:
            self.validate_spec(spec)
            frozen = self.preflight(run)
            if st.get('frozenInputs') and not self.frozen_ok(st['frozenInputs'], frozen):
                raise GuardError('InputsChangedDuringValidation')
            if st.get('startedAt') and (datetime.now(timezone.utc) - date(st['startedAt'])).total_seconds() > spec.get('timeoutSeconds', 300):
                raise GuardError('ValidationTimeout')
            if not st.get('startedAt'):
                st.update({'startedAt': now(), 'phase': 'Preflight', 'frozenInputs': frozen,
                           'testOutcome': 'NotCompleted', 'testResources': []})
                self.condition(st, 'LiveMigrationVerified', 'Unknown', 'VMNotTested', '실제 VM 마이그레이션 시험은 수행하지 않았습니다.')
                if spec['mode'] == 'PreflightReadOnly':
                    st.update({'phase': 'Succeeded', 'testOutcome': 'Passed', 'finishedAt': now(),
                               'cleanup': {'state': 'Complete', 'backendDeletion': 'NotApplicable'}})
                    st['checks'] = [{'id': 'PREFLIGHT', 'result': 'Passed', 'reason': 'ObservedPrerequisites', 'evidenceLevel': 'Observed'}]
                    self.save(run, st)
                    return
                if FINALIZER not in run['metadata'].get('finalizers', []):
                    run = self.k.save_metadata(run, run['metadata'].get('finalizers', []) + [FINALIZER])
                st['cleanupDeadlineAt'] = (datetime.now(timezone.utc) + timedelta(seconds=spec.get('timeoutSeconds', 300) + 600)).isoformat().replace('+00:00', 'Z')
                self.save(run, st)
                return
            if st['phase'] == 'Preflight':
                st['phase'] = 'Provisioning'
                self.save(run, st)
                return
            resource_name = prefix(run)
            if st['phase'] == 'Provisioning':
                self.ensure(run, st, 'PersistentVolumeClaim', resource_name + '-disk', self.pvc_body(run), self.k.pvc)
                # 모든 소비 Pod를 먼저 생성: WFFC 지원 및 writer 조기 종료 방지.
                self.inspect_consumers(run, st)
                st['phase'] = 'Attaching'
                self.save(run, st)
                return
            if st['phase'] == 'Attaching':
                pvc = self.ensure(run, st, 'PersistentVolumeClaim', resource_name + '-disk', self.pvc_body(run), self.k.pvc)
                pods = self.inspect_consumers(run, st)
                if pvc.get('status', {}).get('phase') != 'Bound':
                    return
                pv = self.k.pv(pvc['spec']['volumeName'])
                self.record_volume(run, st, pvc, pv)
                gate_body = self.gate_body(run)
                gate = self.k.configmap(ns, gate_body['metadata']['name'])
                if spec['mode'] == 'MultiNodeBlock':
                    if gate:
                        # create 성공/status 저장 전 재시작. 선행 readiness 증거가 있어야 복구.
                        if not st.get('consumerReadiness'):
                            raise GuardError('WriteGateWithoutConsumerReadiness')
                    else:
                        if any(p.get('status', {}).get('phase') in {'Succeeded', 'Failed'} for p, _, _ in pods):
                            raise GuardError('ConsumerExitedBeforeWriteGate')
                        if not all(p['spec'].get('nodeName') == n and p.get('status', {}).get('phase') == 'Running'
                                   and any(c.get('name') == 'probe' and c.get('state', {}).get('running') is not None
                                           for c in p.get('status', {}).get('containerStatuses', [])) for p, n, _ in pods):
                            self.save(run, st)
                            return
                        st['consumerReadiness'] = [{'podName': p['metadata']['name'], 'podUID': p['metadata']['uid'],
                            'nodeName': n, 'nodeUID': next(x['uid'] for x in frozen['nodes'] if x['name'] == n),
                            'role': role, 'phase': 'Running'} for p, n, role in pods]
                        self.condition(st, 'ConsumersReady', 'True', 'AllConsumersRunning',
                                       '모든 소비 Pod가 지정 노드에서 Running입니다. backend 동시 매핑 증명은 아닙니다.')
                        self.condition(st, 'BackendConcurrentMappingVerified', 'Unknown', 'BackendAdapterNotImplemented',
                                       '소비자 준비와 다중 노드 readback만 시험하며 Unity 동시 매핑은 독립 확인하지 않습니다.')
                # 쓰기 gate보다 PV/PVC UID, CSI identity, mode, access mode와 budget을 먼저 영속화.
                run = self.save(run, st)
                st = copy.deepcopy(run['status'])
                self.ensure(run, st, 'ConfigMap', gate_body['metadata']['name'], gate_body, self.k.configmap)
                st['phase'] = 'Verifying'
                self.save(run, st)
                return
            if st['phase'] == 'Verifying':
                pvc = self.ensure(run, st, 'PersistentVolumeClaim', resource_name + '-disk', self.pvc_body(run), self.k.pvc)
                self.record_volume(run, st, pvc, self.k.pv(pvc['spec']['volumeName']))
                pods = self.inspect_consumers(run, st)
                gate_body = self.gate_body(run)
                self.ensure(run, st, 'ConfigMap', gate_body['metadata']['name'], gate_body, self.k.configmap)
                writer, writer_node, writer_role = pods[0]
                writer_report = self.result(run, writer, writer_node, writer_role)
                read_gate_body = self.gate_body(run, reader=True)
                if spec['mode'] == 'MultiNodeBlock':
                    read_gate = self.k.configmap(ns, read_gate_body['metadata']['name'])
                    if read_gate and not st.get('writerVerifiedAt'):
                        raise GuardError('ReadGateWithoutWriterVerification')
                    if not read_gate and any(p.get('status', {}).get('phase') == 'Succeeded' for p, _, _ in pods[1:]):
                        raise GuardError('ReaderExitedBeforeReadGate')
                    if any(p.get('status', {}).get('phase') == 'Failed' for p, _, _ in pods[1:]):
                        raise GuardError('ProbePodFailed')
                if writer_report is None:
                    return
                st['probeReports'] = [writer_report]
                if spec['mode'] == 'MultiNodeBlock':
                    if not st.get('writerVerifiedAt'):
                        st['writerVerifiedAt'] = now()
                    # 성공 writer 보고를 먼저 저장. 재시작 시 gate는 이 증거 뒤에만 복구합니다.
                    run = self.save(run, st)
                    st = copy.deepcopy(run['status'])
                    self.ensure(run, st, 'ConfigMap', read_gate_body['metadata']['name'], read_gate_body, self.k.configmap)
                    reports = [self.result(run, p, n, role) for p, n, role in pods[1:]]
                    st['probeReports'] += [r for r in reports if r is not None]
                    if any(r is None for r in reports):
                        self.save(run, st)
                        return
                st['checks'] = [{'id': 'BLOCK-WRITE-READBACK' if r['role'] == 'writer' else 'MULTI-NODE-BLOCK-READ',
                    'nodeName': r['nodeName'], 'result': 'Passed', 'reason': 'PatternMatched',
                    'evidenceLevel': 'Tested', 'observedAt': now()} for r in st['probeReports']]
                st.update({'testOutcome': 'Passed', 'phase': 'CleaningUp',
                           'cleanup': {'state': 'InProgress', 'backendDeletion': 'Pending'}})
                self.condition(st, 'TestPassed', 'True', 'PatternMatched',
                               '전용 시험 볼륨의 단일 writer 4096 byte 쓰기/fsync/readback과 모든 reader 결과가 일치했습니다.')
                self.save(run, st)
        except (GuardError, ValueError, KeyError, TypeError) as e:
            self.failure(run, st, str(e))


def parse_namespaces(values: list[str]) -> list[str]:
    result = []
    for item in values:
        for ns in item.split(','):
            ns = ns.strip()
            if ns and ns not in result:
                result.append(ns)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--namespace', action='append', required=True,
                        help='Watch namespace (repeatable or comma-separated, e.g. default,storage-validation)')
    parser.add_argument('--allow-storageclass', action='append', required=True,
                        help='Approved StorageClass name (use * for PreflightReadOnly only; write modes require explicit names)')
    parser.add_argument('--verifier-image', required=True, help='승인된 image@sha256:...')
    parser.add_argument('--enable-side-effects', action='store_true')
    parser.add_argument('--kubeconfig')
    args = parser.parse_args()
    namespaces = parse_namespaces(args.namespace)
    if not namespaces:
        parser.error('최소 1개 이상의 namespace가 필요합니다.')
    if not re.search(r'@sha256:[0-9a-f]{64}$', args.verifier_image):
        parser.error('검증 이미지는 실제 digest로 고정해야 합니다.')
    if args.kubeconfig:
        config.load_kube_config(config_file=args.kubeconfig)
    else:
        config.load_incluster_config()
    logging.basicConfig(level=logging.INFO)
    kube = Kube()
    reconciler = Reconciler(kube, allowed_classes=args.allow_storageclass,
                           image=args.verifier_image, enable_effects=args.enable_side_effects)
    # 교육용 level-triggered loop. 운영에서는 informer/workqueue와 leader election을 사용하십시오.
    while True:
        for ns in namespaces:
            try:
                runs = kube.list_runs(ns)
                active = [r for r in runs if FINALIZER in r['metadata'].get('finalizers', [])]
                # 부작용 Run은 하나씩 실행하고, 정리 미완료도 quota를 소비합니다.
                for run in sorted(runs, key=lambda r: r['metadata'].get('creationTimestamp', '')):
                    if (run['spec']['mode'] != 'PreflightReadOnly' and active
                            and run['metadata']['uid'] != active[0]['metadata']['uid']):
                        continue
                    try:
                        reconciler.reconcile(ns, run['metadata']['name'])
                        refreshed = kube.get_run(ns, run['metadata']['name'])
                        if refreshed and FINALIZER in refreshed['metadata'].get('finalizers', []) and not active:
                            active = [refreshed]
                    except ApiException as e:
                        # 409: 다음 reconcile에서 최신 객체 재조회. API 오류 body/Secret은 로깅하지 않습니다.
                        logging.warning('Kubernetes API status=%s; retry next loop', e.status)
                    except Exception as e:
                        # 네트워크 오류 등으로 전체 루프를 죽이지 않습니다. 객체 내용은 로그에 남기지 않습니다.
                        logging.warning('reconcile interrupted type=%s; retry next loop', type(e).__name__)
            except ApiException as e:
                logging.warning('list failed namespace=%s status=%s', ns, e.status)
            except Exception as e:
                logging.warning('loop interrupted namespace=%s type=%s; retry next loop', ns, type(e).__name__)
        time.sleep(5)


if __name__ == '__main__':
    main()
