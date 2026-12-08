"""Black-box tests of the power action helper: it runs as a process, with fake
`busctl` and `omarchy-powerprofiles-set` executables on a PATH that holds
nothing else, and temporary HOME/XDG/state directories. Nothing here can reach
the real power-profiles daemon, UPower or Omarchy's state files.

FOAMY_HELPER is the helper's argv prefix as a JSON list (default: this
machine's bin/<arch>/foamy-power-helper), e.g. the aarch64 build through
qemu binfmt:
  FOAMY_HELPER='["bin/aarch64/foamy-power-helper"]' python3 -m unittest discover -s tests -p 'test_*.py'
"""

import fcntl
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

PLUGIN = Path(__file__).resolve().parents[1]
PPD = ["net.hadess.PowerProfiles", "/net/hadess/PowerProfiles", "net.hadess.PowerProfiles"]
GET_PROFILES = ["busctl", "--system", "--json=short", "get-property", *PPD, "ActiveProfile", "Profiles"]
GET_SOURCE = [
    "busctl",
    "--system",
    "--json=short",
    "call",
    "org.freedesktop.UPower",
    "/org/freedesktop/UPower",
    "org.freedesktop.DBus.Properties",
    "GetAll",
    "s",
    "org.freedesktop.UPower",
]


def set_profile(profile):
    return ["busctl", "--system", "set-property", *PPD, "ActiveProfile", "s", profile]


def helper_prefix():
    prefix = (
        json.loads(os.environ["FOAMY_HELPER"])
        if os.environ.get("FOAMY_HELPER")
        else [str(PLUGIN / "bin" / platform.machine() / "foamy-power-helper")]
    )
    # Resolve the program now: the helper itself runs with a PATH of fakes only.
    program = prefix[0] if "/" in prefix[0] else shutil.which(prefix[0])
    if not program:
        raise RuntimeError(f"helper program not found: {prefix[0]}")
    return [str(Path(program).resolve()), *prefix[1:]]


HELPER = helper_prefix()

# One script serves every fake: it logs its argv (and LC_ALL) to calls.jsonl
# and answers from fixture.json, which tests edit.
FAKE = textwrap.dedent("""\
    #!{python}
    import json, os, sys, time
    from pathlib import Path
    here = Path(__file__).resolve().parent
    name, args = os.path.basename(sys.argv[0]), sys.argv[1:]
    with open(here / "calls.jsonl", "a") as log:
        log.write(json.dumps({{"argv": [name, *args], "lc_all": os.environ.get("LC_ALL")}}) + "\\n")
    fixture = here / "fixture.json"
    data = json.loads(fixture.read_text())
    if name == "busctl":
        key = "get-property" if "get-property" in args else "set-property" if "set-property" in args else "GetAll"
    else:
        key = name
    time.sleep(data["sleep"].get(key, 0))
    if key in data["fail"]:
        print("diagnostics with a machine id 0123456789abcdef", file=sys.stderr)
        sys.exit(1)
    if key == "get-property":
        if "profiles_reply" in data:
            sys.stdout.write(data["profiles_reply"])
        else:
            print(json.dumps({{"type": "s", "data": data["active"]}}))
            print(json.dumps({{"type": "aa{{sv}}", "data": [{{"Profile": {{"type": "s", "data": p}}, "Driver": {{"type": "s", "data": "placeholder"}}}} for p in data["profiles"]]}}))
    elif key == "set-property":
        data["active"] = args[-1]
    elif key == "GetAll":
        if "upower_reply" in data:
            sys.stdout.write(data["upower_reply"])
        else:
            sources = data["sources"]
            battery = (sources.pop(0) if len(sources) > 1 else sources[0]) == "battery"
            print(json.dumps({{"type": "a{{sv}}", "data": [{{"OnBattery": {{"type": "b", "data": battery}}, "DaemonVersion": {{"type": "s", "data": "1.90"}}}}]}}))
    elif key == "omarchy-powerprofiles-set":
        data["applied"].append(args)
        # What the real script reads at this moment: the saved default, if any.
        # An empty variable counts as unset, as in the script.
        state = os.environ.get("OMARCHY_POWERPROFILES_STATE_DIR") or None
        saved = Path(state, *args[:1]) if state else None
        data["seen"].append(saved.read_text() if saved and saved.is_file() else None)
    fixture.write_text(json.dumps(data))
""")


class Helper(unittest.TestCase):
    def setUp(self):
        base = tempfile.TemporaryDirectory(prefix="foamy-power-test-")
        self.addCleanup(base.cleanup)
        self.base = Path(base.name)
        self.bin = self.base / "bin"
        self.bin.mkdir()
        self.runtime = self.base / "runtime"
        self.runtime.mkdir(mode=0o700)
        self.state = self.base / "powerprofiles"
        self.state.mkdir()
        (self.base / "home").mkdir()
        script = FAKE.format(python=sys.executable)
        # powerprofilesctl and omarchy-shell must never run: the call log would show them.
        for name in ("busctl", "omarchy-powerprofiles-set", "powerprofilesctl", "omarchy-shell"):
            (self.bin / name).write_text(script)
            (self.bin / name).chmod(0o755)
        self.fixture = {
            "sources": ["ac"],
            "active": "balanced",
            "profiles": ["power-saver", "balanced", "performance"],
            "fail": [],
            "sleep": {},
            "applied": [],
            "seen": [],
        }
        self.write_fixture()
        self.env = {
            "PATH": str(self.bin),
            "HOME": str(self.base / "home"),
            "XDG_RUNTIME_DIR": str(self.runtime),
            "XDG_STATE_HOME": str(self.base / "state"),
            "XDG_CACHE_HOME": str(self.base / "cache"),
            "OMARCHY_POWERPROFILES_STATE_DIR": str(self.state),
        }
        # Defence in depth: the helper must only ever find the fakes.
        self.assertEqual(shutil.which("busctl", path=self.env["PATH"]), str(self.bin / "busctl"))

    def write_fixture(self, **values):
        self.fixture.update(values)
        (self.bin / "fixture.json").write_text(json.dumps(self.fixture))

    def read_fixture(self):
        return json.loads((self.bin / "fixture.json").read_text())

    def calls(self):
        log = self.bin / "calls.jsonl"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def argvs(self):
        return [call["argv"] for call in self.calls()]

    def helper(self, *args, code=0, env=None):
        result = subprocess.run(
            [*HELPER, *args],
            env=env or self.env,
            cwd=self.base,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(len(result.stdout.splitlines()), 1, result.stdout)
        reply = json.loads(result.stdout)
        if code == 0:
            self.assertEqual(reply, {"ok": True})
        else:
            self.assertIs(reply["ok"], False)
            self.assertEqual(sorted(reply["error"]), ["code", "message"])
        return reply

    def error(self, *args, env=None):
        return self.helper(*args, code=1, env=env)["error"]

    def state_files(self):
        return sorted(p.name for p in self.state.iterdir())

    def wait_for_no_fake_processes(self, seconds=2):
        """Fail unless every fake that the helper started has ended within `seconds`."""
        deadline = time.monotonic() + seconds
        while True:
            left = []
            for proc in Path("/proc").iterdir():
                try:
                    cmdline = (proc / "cmdline").read_bytes()
                except OSError:
                    continue
                if str(self.bin).encode() in cmdline:
                    left.append(cmdline.replace(b"\0", b" ").decode(errors="replace"))
            if not left:
                return
            if time.monotonic() > deadline:
                self.fail(f"processes outlive the helper's reply: {left}")
            time.sleep(0.02)

    def side_effects(self, calls):
        """The calls that are not one of the helper's two reads."""
        return [argv for argv in calls if argv not in (GET_PROFILES, GET_SOURCE)]


class ProfileTests(Helper):
    def test_current_selection_preserves_defaults(self):
        (self.state / "ac").write_text("performance\n")
        self.helper("set", "balanced")
        calls = self.argvs()
        self.assertEqual(calls[0], GET_PROFILES)
        self.assertEqual(self.side_effects(calls), [set_profile("balanced")])
        # The source is read before the change and checked again after it.
        applied = calls.index(set_profile("balanced"))
        self.assertIn(GET_SOURCE, calls[:applied])
        self.assertIn(GET_SOURCE, calls[applied + 1 :])
        self.assertEqual((self.state / "ac").read_text(), "performance\n")
        self.assertEqual(self.read_fixture()["active"], "balanced")

    def test_inactive_default_never_applies(self):
        self.helper("default", "battery", "power-saver")
        calls = self.argvs()
        self.assertEqual(calls[0], GET_PROFILES)
        self.assertEqual(self.side_effects(calls), [])
        self.assertEqual((self.state / "battery").read_text(), "power-saver\n")
        self.assertEqual(self.read_fixture()["active"], "balanced")

    def test_active_default_applies(self):
        self.helper("default", "ac", "performance")
        calls = self.argvs()
        self.assertEqual(calls[0], GET_PROFILES)
        apply = ["omarchy-powerprofiles-set", "ac"]
        self.assertEqual(self.side_effects(calls), [apply])
        self.assertEqual(calls[calls.index(apply) - 1], GET_SOURCE)
        self.assertEqual(calls[-1], GET_SOURCE)
        self.assertEqual((self.state / "ac").read_text(), "performance\n")
        # Omarchy's script applies what the file holds: it is written first.
        self.assertEqual(self.read_fixture()["seen"], ["performance\n"])

    def test_default_file_is_private_and_replaced_whole(self):
        (self.state / "ac").write_text("balanced\n")
        os.chmod(self.state / "ac", 0o644)
        self.helper("default", "ac", "power-saver")
        self.assertEqual((self.state / "ac").read_text(), "power-saver\n")
        self.assertEqual((self.state / "ac").stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.state_files(), ["ac"])

    def test_source_transition_wins_over_manual_request(self):
        self.write_fixture(sources=["ac", "battery", "battery"])
        self.helper("set", "performance")
        self.assertEqual(
            self.argvs(),
            [
                GET_PROFILES,
                GET_SOURCE,
                set_profile("performance"),
                GET_SOURCE,
                ["omarchy-powerprofiles-set", "battery"],
                GET_SOURCE,
            ],
        )

    def test_source_that_keeps_changing_gives_up(self):
        self.write_fixture(sources=["ac", "battery", "ac", "battery", "ac"])
        self.assertEqual(
            self.error("set", "balanced"),
            {"code": "SOURCE_UNSTABLE", "message": "Power source keeps changing. Try again when it is stable."},
        )
        self.assertEqual(self.read_fixture()["applied"], [["battery"], ["ac"], ["battery"]])

    def test_unknown_source_does_not_write_default(self):
        self.write_fixture(upower_reply='{"type":"a{sv}","data":[{"OnBattery":{"type":"s","data":"maybe"}}]}\n')
        self.assertEqual(
            self.error("default", "ac", "balanced"),
            {"code": "UNKNOWN_SOURCE", "message": "Cannot determine the power source."},
        )
        self.assertEqual(self.state_files(), [])

    def test_policy_refusal_never_applies_an_already_matching_default(self):
        saved = self.state / "ac"
        saved.write_text("performance\n")
        self.state.chmod(0o777)
        self.addCleanup(self.state.chmod, 0o700)
        self.assertEqual(self.error("default", "ac", "performance")["code"], "STATE_WRITE_FAILED")
        self.assertEqual(saved.read_text(), "performance\n")
        self.assertEqual(self.read_fixture()["active"], "balanced")
        self.assertEqual(self.side_effects(self.argvs()), [])

    @unittest.skipUnless(
        os.getenv("FOAMY_TEST_FSYNC") == "1"
        and HELPER == [str(PLUGIN / "bin" / platform.machine() / "foamy-power-helper")],
        "set FOAMY_TEST_FSYNC=1 for native directory fsync fault injection with gdb",
    )
    def test_directory_sync_error_after_rename(self):
        # The pinned writer syncs the temporary file, renames it, then syncs
        # the directory. Pass an invalid fd only to that second fsync.
        fd = {"x86_64": "$rdi", "aarch64": "$x0"}[platform.machine()]
        commands = self.base / "inject.gdb"
        commands.write_text(
            f"catch syscall fsync\nignore 1 2\nrun default ac performance >reply.json\n"
            f"set {fd} = -1\ndisable 1\ncontinue\n"
        )
        for source, apply_fails in (("ac", False), ("battery", False), ("ac", True)):
            with self.subTest(source=source, apply_fails=apply_fails):
                saved = self.state / "ac"
                saved.write_text("balanced\n")
                self.write_fixture(sources=[source], active="balanced", fail=["set-property"] if apply_fails else [])
                subprocess.run(
                    [shutil.which("gdb") or "gdb", "-nx", "-batch", "-x", str(commands), "--args", *HELPER],
                    env={**self.env, "SHELL": "/bin/sh"},
                    cwd=self.base,
                    capture_output=True,
                    timeout=15,
                    check=True,
                )
                reply = json.loads((self.base / "reply.json").read_text())
                self.assertFalse(reply["ok"])
                self.assertEqual(reply["error"]["code"], "DEFAULT_DURABILITY_UNCONFIRMED")
                self.assertEqual("could not be applied" in reply["error"]["message"], apply_fails)
                self.assertEqual(saved.read_text(), "performance\n")
                self.assertEqual(
                    self.read_fixture()["active"], "performance" if source == "ac" and not apply_fails else "balanced"
                )

    def test_failed_apply_reports_saved_default(self):
        self.write_fixture(fail=["omarchy-powerprofiles-set"])
        self.assertEqual(
            self.error("default", "ac", "balanced"),
            {
                "code": "DEFAULT_SAVED_APPLY_FAILED",
                "message": "Default saved, but the active profile could not be applied. Try again.",
            },
        )
        self.assertEqual((self.state / "ac").read_text(), "balanced\n")

    def test_unavailable_profile_cannot_be_saved(self):
        self.write_fixture(profiles=["balanced"])
        self.assertEqual(
            self.error("default", "ac", "performance"),
            {"code": "PROFILE_UNAVAILABLE", "message": "This power profile is not available on this machine."},
        )
        self.assertEqual(self.state_files(), [])
        self.assertEqual(self.argvs(), [GET_PROFILES])

    def test_duplicate_operation_is_rejected(self):
        with open(self.runtime / "foamy-power.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(
                self.error("set", "balanced"),
                {"code": "BUSY", "message": "Another power-profile change is running. Try again."},
            )
        self.assertEqual(self.argvs(), [])

    def test_lock_stays_out_of_omarchy_state(self):
        self.helper("default", "battery", "power-saver")
        self.assertEqual(self.state_files(), ["battery"])
        self.assertTrue((self.runtime / "foamy-power.lock").is_file())

    def test_lock_falls_back_to_the_cache_without_a_runtime_dir(self):
        env = {**self.env}
        del env["XDG_RUNTIME_DIR"]
        self.helper("set", "balanced", env=env)
        cache = self.base / "cache/foamy-power"
        self.assertEqual(cache.stat().st_mode & 0o777, 0o700)
        self.assertTrue((cache / "action.lock").is_file())
        self.assertFalse((self.runtime / "foamy-power.lock").exists())

    def test_lock_ignores_a_relative_cache_home(self):
        # A relative value would put the lock under the helper's working directory.
        env = {**self.env, "XDG_CACHE_HOME": "relcache"}
        del env["XDG_RUNTIME_DIR"]
        self.helper("set", "balanced", env=env)
        self.assertFalse((self.base / "relcache").exists())
        self.assertTrue((self.base / "home/.cache/foamy-power/action.lock").is_file())

    def test_lock_falls_back_to_the_cache_when_the_runtime_dir_is_not_private(self):
        # In a runtime dir that others can enter or write (a /tmp-like one),
        # another user could create the lock file first and block every change.
        shared = self.base / "shared"
        shared.mkdir()
        # A link's target could change between the check and the open.
        link = self.base / "runtime-link"
        link.symlink_to(self.runtime)
        for name, runtime, mode in [
            ("a link to a private directory", link, None),
            ("readable by others", shared, 0o755),
            ("writable by all, sticky", shared, 0o1777),
            ("owned by root", Path("/"), None),
            # Relative to the helper's working directory, where self.runtime is.
            ("relative", Path("runtime"), None),
        ]:
            with self.subTest(name):
                if mode is not None:
                    shared.chmod(mode)
                cache = self.base / "cache/foamy-power"
                shutil.rmtree(cache, ignore_errors=True)
                self.helper("set", "balanced", env={**self.env, "XDG_RUNTIME_DIR": str(runtime)})
                self.assertTrue((cache / "action.lock").is_file())
                self.assertEqual(sorted(shared.iterdir()), [])
                self.assertFalse((self.runtime / "foamy-power.lock").exists())

    def test_default_creates_missing_state_directory(self):
        nested = self.state / "fresh"
        self.helper("default", "ac", "balanced", env={**self.env, "OMARCHY_POWERPROFILES_STATE_DIR": str(nested)})
        self.assertEqual((nested / "ac").read_text(), "balanced\n")

    def test_state_directory_follows_xdg_state_home(self):
        env = {**self.env}
        del env["OMARCHY_POWERPROFILES_STATE_DIR"]
        self.helper("default", "battery", "balanced", env=env)
        self.assertEqual((self.base / "state/omarchy/powerprofiles/battery").read_text(), "balanced\n")
        self.assertEqual(self.state_files(), [])

    def test_empty_variables_count_as_unset(self):
        # As in Omarchy's scripts and the widget (${XDG_STATE_HOME:-$HOME/.local/state}).
        # A helper that took "" as a path would write into its working directory.
        env = {
            **self.env,
            "OMARCHY_POWERPROFILES_STATE_DIR": "",
            "XDG_STATE_HOME": "",
            "XDG_RUNTIME_DIR": "",
            "XDG_CACHE_HOME": "",
        }
        before = sorted(p.name for p in self.base.iterdir())
        self.helper("default", "battery", "balanced", env=env)
        # First, so a failure names what landed in the working directory.
        self.assertEqual(sorted(p.name for p in self.base.iterdir()), before)
        home = self.base / "home"
        self.assertEqual((home / ".local/state/omarchy/powerprofiles/battery").read_text(), "balanced\n")
        lock = home / ".cache/foamy-power/action.lock"
        self.assertTrue(lock.is_file(), f"no lock at {lock}")

    def test_default_refuses_a_symlinked_target(self):
        # A planted link must not redirect the write to another file.
        outside = self.base / "outside"
        outside.write_text("balanced\n")
        (self.state / "ac").symlink_to(outside)
        self.assertEqual(
            self.error("default", "ac", "balanced"),
            {"code": "STATE_WRITE_FAILED", "message": "Cannot save power-profile state. Check directory permissions."},
        )
        self.assertEqual(outside.read_text(), "balanced\n")
        self.assertTrue((self.state / "ac").is_symlink())
        self.assertEqual(self.state_files(), ["ac"])
        self.assertEqual(self.read_fixture()["applied"], [])

    def test_unwritable_state_reports_write_failure(self):
        blocker = self.base / "blocker"
        blocker.write_text("")
        env = {**self.env, "OMARCHY_POWERPROFILES_STATE_DIR": str(blocker / "sub")}
        self.assertEqual(
            self.error("default", "ac", "balanced", env=env),
            {"code": "STATE_WRITE_FAILED", "message": "Cannot save power-profile state. Check directory permissions."},
        )
        self.assertEqual(self.read_fixture()["applied"], [])


class BoundaryTests(Helper):
    def test_real_busctl_response_format(self):
        self.write_fixture(upower_reply='{"type":"a{sv}","data":[{"OnBattery":{"type":"b","data":true}}]}')
        self.helper("default", "battery", "balanced")
        self.assertEqual(self.read_fixture()["applied"], [["battery"]])

    def test_real_profiles_format(self):
        self.write_fixture(
            profiles_reply='{"type":"s","data":"performance"}\n'
            '{"type":"aa{sv}","data":[{"Profile":{"type":"s","data":"power-saver"}},'
            '{"Profile":{"type":"s","data":"balanced"}},{"Profile":{"type":"s","data":"performance"}}]}\n'
        )
        self.helper("set", "power-saver")
        self.assertEqual(self.argvs()[0], GET_PROFILES)
        self.assertNotIn("powerprofilesctl", [argv[0] for argv in self.argvs()])
        self.assertEqual(self.read_fixture()["active"], "power-saver")

    def test_unusable_profiles_reply(self):
        active = '{"type":"s","data":"balanced"}'
        listed = '{"type":"aa{sv}","data":[{"Profile":{"type":"s","data":"balanced"}}]}'
        for reply in (
            "",
            "{}",
            "not json\n",
            f"{active}\n{listed}\n{{}}",
            '{"type":"b","data":"balanced"}\n' + listed,
            f"{active}\n{listed.replace('aa{sv}', 'as')}",
            active
            + '\n{"type":"aa{sv}","data":[{"Profile":{"type":"s","data":"balanced"}},{"Profile":{"type":"s","data":42}}]}',
            '{"type":"s","data":"turbo"}\n{"type":"aa{sv}","data":[]}',
            '{"type":"s","data":"balanced"}\n{"type":"aa{sv}","data":[{"Driver":{"type":"s","data":"x"}}]}',
            '{"type":"s","data":"balanced"}\n',
        ):
            with self.subTest(reply=reply):
                self.write_fixture(profiles_reply=reply)
                self.assertEqual(
                    self.error("set", "balanced"),
                    {
                        "code": "PROFILES_UNAVAILABLE",
                        "message": "Power profiles are unavailable. Check power-profiles-daemon.",
                    },
                )
        self.assertNotIn(set_profile("balanced"), self.argvs())

    def test_unusable_upower_reply(self):
        for reply in (
            "",
            "nope",
            '{"type":"a{sv}","data":[]}',
            '{"type":"a{sv}","data":["x"]}',
            '{"type":"a{sv}","data":[{"OnBattery":true}]}',
        ):
            with self.subTest(reply=reply):
                self.write_fixture(upower_reply=reply)
                self.assertEqual(
                    self.error("set", "balanced"),
                    {"code": "INVALID_RESPONSE", "message": "Invalid response from UPower."},
                )
        self.assertNotIn(set_profile("balanced"), self.argvs())

    def test_failing_service_hides_its_diagnostics(self):
        # The fake prints a machine id on stderr; the reply never carries it,
        # and helper() asserts an empty stderr.
        for call in ("get-property", "GetAll", "set-property"):
            with self.subTest(call=call):
                self.write_fixture(fail=[call])
                self.assertEqual(
                    self.error("set", "balanced"),
                    {"code": "COMMAND_FAILED", "message": "busctl failed. Check the power service and permissions."},
                )

    def test_missing_busctl(self):
        (self.bin / "busctl").unlink()
        self.assertEqual(
            self.error("set", "balanced"),
            {"code": "MISSING_COMMAND", "message": "Required command is missing: busctl."},
        )

    def test_hung_service_times_out(self):
        self.write_fixture(sleep={"get-property": 20})
        started = time.monotonic()
        self.assertEqual(
            self.error("set", "balanced"), {"code": "TIMEOUT", "message": "Power service timed out. Try again."}
        )
        self.assertLess(time.monotonic() - started, 10)
        # The hung busctl is stopped, not left behind.
        self.wait_for_no_fake_processes()

    def test_slow_service_answers_within_the_widget_deadline(self):
        # Every call answers inside its 5 s deadline and the source keeps
        # changing: the nine calls of `set` would take 31.5 s. The widget's
        # wrapper (as in PowerService.qml) kills only the helper at 30 s, so
        # the helper must reply before that itself.
        self.write_fixture(
            sources=["ac", "battery"] * 10,
            sleep={"get-property": 3.5, "GetAll": 3.5, "set-property": 3.5, "omarchy-powerprofiles-set": 3.5},
        )
        started = time.monotonic()
        result = subprocess.run(
            [shutil.which("timeout"), "--kill-after=1s", "30s", *HELPER, "set", "balanced"],
            env=self.env,
            cwd=self.base,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=40,
        )
        elapsed = time.monotonic() - started
        self.assertEqual(result.returncode, 1, f"{result.stdout}{result.stderr} after {elapsed:.1f} s")
        self.assertEqual(json.loads(result.stdout)["error"]["code"], "TIMEOUT")
        self.assertLess(elapsed, 27)
        # Nothing the helper started outlives its reply, so nothing acts late
        # (each fake saves the fixture when it finishes).
        fixture = (self.bin / "fixture.json").read_text()
        self.wait_for_no_fake_processes()
        self.assertEqual((self.bin / "fixture.json").read_text(), fixture)

    def test_commands_run_in_the_c_locale(self):
        self.helper("default", "ac", "balanced", env={**self.env, "LC_ALL": "nb_NO.UTF-8"})
        self.assertEqual({call["lc_all"] for call in self.calls()}, {"C"})

    def test_invalid_arguments_change_nothing(self):
        for args in (
            ["status"],
            [],
            ["set"],
            ["set", "turbo"],
            ["set", "balanced", "extra"],
            ["default", "mains", "balanced"],
            ["default", "ac"],
        ):
            with self.subTest(args=args):
                self.assertEqual(
                    self.helper(*args, code=2)["error"],
                    {"code": "INVALID_ARGUMENT", "message": "Invalid power profile or source."},
                )
        self.assertEqual(self.argvs(), [])
        self.assertEqual(self.state_files(), [])
        self.assertEqual(list(self.runtime.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
