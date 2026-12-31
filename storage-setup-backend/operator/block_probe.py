"""새 전용 raw Block PVC 전용 probe. 기존 디스크/hostPath에 사용하지 마십시오.
regular file 허용은 로컬 단위 테스트 함수 인자뿐이며 CLI에는 없습니다.
fsync/readback은 패턴 일치 시험이며 전원 장애 내구성 시험이 아닙니다.
"""
import hashlib
import json
import os
import stat
import time

DEVICE = '/dev/validation'
WRITE_BYTES = 4096


def payload_for(run_uid: str) -> bytes:
    if not run_uid:
        raise ValueError('Run UID가 필요합니다.')
    digest = hashlib.sha256(('storage-validation:' + run_uid).encode()).digest()
    return (digest * (WRITE_BYTES // len(digest)))[:WRITE_BYTES]


def probe(path: str, run_uid: str, *, role='writer', node_name='', pod_uid='',
          allow_regular_file=False) -> dict:
    """writer만 4096 byte 1회 기록. reader는 O_RDONLY와 pread만 사용합니다."""
    if role not in {'writer', 'reader'}:
        raise ValueError('알 수 없는 probe 역할입니다.')
    expected = payload_for(run_uid)
    flags = os.O_RDONLY if role == 'reader' else os.O_RDWR | os.O_SYNC
    # symlink 교체와 stat/open 간 경합을 피하고 실제 열린 fd의 종류를 검사합니다.
    fd = os.open(path, flags | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if not stat.S_ISBLK(info.st_mode) and not (allow_regular_file and stat.S_ISREG(info.st_mode)):
            raise ValueError('Raw Block 장치가 아니므로 접근을 거부합니다.')
        written = 0
        if role == 'writer':
            written = os.pwrite(fd, expected, 0)
            if written != len(expected):
                raise IOError('전체 시험 패턴을 쓰지 못했습니다.')
            os.fsync(fd)
        actual = os.pread(fd, len(expected), 0)
        if actual != expected:
            raise IOError('readback 내용이 다릅니다.')
        return {'runUID': run_uid, 'role': role, 'nodeName': node_name, 'podUID': pod_uid,
                'bytesWritten': written, 'bytesRead': len(actual),
                'sha256': hashlib.sha256(actual).hexdigest(), 'passed': True}
    finally:
        os.close(fd)


def wait_for_gate(path: str, run_uid: str, timeout: int, *, clock=time.monotonic, sleep=time.sleep):
    """immutable ConfigMap volume의 원자 갱신을 기다립니다. UID 불일치는 즉시 실패."""
    deadline = clock() + timeout
    while True:
        try:
            with open(path, encoding='utf-8') as marker:
                if marker.read().strip() != run_uid:
                    raise ValueError('승인 표식의 Run UID가 다릅니다.')
            return
        except FileNotFoundError:
            if clock() >= deadline:
                raise TimeoutError('볼륨 승인 대기시간을 초과했습니다.')
            sleep(1)


def main():
    role = os.environ['PROBE_ROLE']
    if role not in {'writer', 'reader'}:
        raise ValueError('알 수 없는 probe 역할입니다.')
    run_uid = os.environ['RUN_UID']
    # reader는 controller가 writer의 성공 termination을 확인한 별도 gate만 기다립니다.
    wait_for_gate('/approval/approved', run_uid,
                  int(os.environ.get('APPROVAL_TIMEOUT_SECONDS', '300')))
    result = probe(DEVICE, run_uid, role=role,
                   node_name=os.environ['NODE_NAME'], pod_uid=os.environ['POD_UID'])
    output = json.dumps(result, separators=(',', ':'))
    with open('/dev/termination-log', 'w', encoding='utf-8') as report:
        report.write(output)
    print(output)


if __name__ == '__main__':
    main()
