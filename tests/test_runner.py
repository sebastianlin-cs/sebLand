import signal
from unittest.mock import Mock

from sebland.proc import terminate_process_group


def test_group_cleanup_handles_transient_eperm_and_does_not_stop_at_leader_exit(monkeypatch):
    process = Mock(pid=12345)
    process.poll.return_value = 0
    signals = []

    def killpg(group, sig):
        assert group == process.pid
        signals.append(sig)
        if signals == [signal.SIGTERM, 0]:
            raise PermissionError

    monkeypatch.setattr("sebland.proc.os.killpg", killpg)
    terminate_process_group(process, grace_s=0.1)
    assert signals[0] == signal.SIGTERM and signals[1:3] == [0, 0]
    assert signals[-1] == signal.SIGKILL
    process.wait.assert_called_once()
