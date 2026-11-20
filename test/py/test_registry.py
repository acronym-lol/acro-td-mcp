"""Instance registry and port choice."""

import json
import os
import shutil
import tempfile
import unittest

import support  # noqa: F401
import acromcp_core as core


def entry(pid, port, token='t', started='2026-01-01T00:00:00', path='C:/p'):
    return {'port': port, 'project_name': 'p', 'project_path': path,
            'pid': pid, 'started': started, 'token': token}


class TestRegistryFile(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='acro-registry-')
        self.path = core.registry_path(self.dir)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_path_is_in_the_given_folder(self):
        self.assertEqual(self.path, os.path.join(self.dir, 'acro-td-mcp-instances.json'))
        self.assertEqual(os.path.basename(core.registry_path()), 'acro-td-mcp-instances.json')

    def test_missing_or_bad_file_reads_as_empty(self):
        self.assertEqual(core.read_registry(self.path), [])
        with open(self.path, 'w') as f:
            f.write('{ not json')
        self.assertEqual(core.read_registry(self.path), [])
        with open(self.path, 'w') as f:
            f.write('[1, 2]')
        self.assertEqual(core.read_registry(self.path), [])

    def test_round_trip(self):
        instances = [entry(1, 54200), entry(2, 54201)]
        core.write_registry(self.path, instances)
        self.assertEqual(core.read_registry(self.path), instances)
        with open(self.path) as f:
            self.assertEqual(json.load(f), {'instances': instances})

    @unittest.skipIf(os.name == 'nt', 'POSIX permissions')
    def test_file_is_private(self):
        core.write_registry(self.path, [])
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)


class TestPorts(unittest.TestCase):

    def test_lowest_free_port(self):
        port = core.find_available_port([], reserved=lambda p: False, listening=lambda p: False)
        self.assertEqual(port, 54200)

    def test_skips_ports_taken_by_other_instances(self):
        port = core.find_available_port([entry(1, 54200), entry(2, 54201)],
                                        reserved=lambda p: False, listening=lambda p: False)
        self.assertEqual(port, 54202)

    def test_skips_reserved_and_listening_ports(self):
        port = core.find_available_port([], reserved=lambda p: p == 54200,
                                        listening=lambda p: p == 54201)
        self.assertEqual(port, 54202)

    def test_own_saved_port_counts_as_free_even_if_listening(self):
        # This instance's own webserver is already listening on its saved port
        port = core.find_available_port([], own_port=54200, reserved=lambda p: False,
                                        listening=lambda p: True)
        self.assertEqual(port, 54200)

    def test_raises_when_the_range_is_full(self):
        with self.assertRaises(RuntimeError):
            core.find_available_port([], reserved=lambda p: True, listening=lambda p: False)


class TestPlanRegistration(unittest.TestCase):

    def plan(self, instances, pid=10, alive=lambda pid: True, port=54205):
        return core.plan_registration(
            instances, pid=pid, project_name='proj', project_path='C:\\Projects\\proj',
            now_iso='2026-11-19T12:00:00', new_token=lambda: 'new-token',
            pick_port=lambda others: port, alive=alive)

    def test_first_registration(self):
        instances, me = self.plan([])
        self.assertEqual(me, {'port': 54205, 'project_name': 'proj', 'project_path': 'C:/Projects/proj',
                              'pid': 10, 'started': '2026-11-19T12:00:00', 'token': 'new-token'})
        self.assertEqual(instances, [me])

    def test_reinit_keeps_port_token_and_start_time(self):
        old = entry(10, 54201, token='kept', started='2026-11-19T09:00:00')
        instances, me = self.plan([old, entry(11, 54200)])
        self.assertEqual((me['port'], me['token'], me['started']), (54201, 'kept', '2026-11-19T09:00:00'))
        self.assertEqual([i['pid'] for i in instances], [11, 10])

    def test_reinit_moves_off_a_port_another_instance_took(self):
        instances, me = self.plan([entry(10, 54200), entry(11, 54200)], port=54203)
        self.assertEqual(me['port'], 54203)

    def test_drops_entries_of_exited_processes(self):
        instances, me = self.plan([entry(11, 54200), entry(12, 54201)], alive=lambda pid: pid == 12)
        self.assertEqual([i['pid'] for i in instances], [12, 10])

    def test_pick_port_sees_only_live_other_instances(self):
        seen = []
        core.plan_registration(
            [entry(10, 54200), entry(11, 54201), entry(12, 54202)], pid=10,
            project_name='p', project_path='p', now_iso='now', new_token=lambda: 't',
            pick_port=lambda others: seen.append(sorted(i['pid'] for i in others)) or 54203,
            alive=lambda pid: pid != 12)
        self.assertEqual(seen, [])  # kept its own port, so no pick was needed
        core.plan_registration(
            [entry(11, 54201), entry(12, 54202)], pid=10,
            project_name='p', project_path='p', now_iso='now', new_token=lambda: 't',
            pick_port=lambda others: seen.append(sorted(i['pid'] for i in others)) or 54203,
            alive=lambda pid: pid != 12)
        self.assertEqual(seen, [[11]])

    def test_without_pid(self):
        self.assertEqual(core.without_pid([entry(1, 1), entry(2, 2)], 1), [entry(2, 2)])


class TestProcessAlive(unittest.TestCase):

    def test_this_process_is_alive(self):
        self.assertTrue(core.is_process_alive(os.getpid()))

    def test_no_pid_is_not_alive(self):
        self.assertFalse(core.is_process_alive(None))
        self.assertFalse(core.is_process_alive(0))

    def test_an_unused_pid_is_not_alive(self):
        self.assertFalse(core.is_process_alive(2147483646))


if __name__ == '__main__':
    unittest.main()
