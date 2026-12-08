"""Load the real Panel.qml in an isolated offscreen shell on a chosen Omarchy
host and drive it as a user and the host do.

The main run loads two panels (two monitors). Through the host's own IPC
registry (the path `omarchy-shell foamy.power <fn>` takes) it checks that one
handler answers and runs all six IPC functions. It checks that PowerService
reads the power profiles once at start for both panels (a logging stub
`busctl`) and again on demand, that the popup body builds lazily, that the
width does not change between the overview and Settings, that the widget
hides without a battery, that the bar reads its setting through the schema,
that bar clicks and quick successive saves are queued on the inline and CLI
paths, that the default-profile dropdowns follow the saved defaults after a
pick (whose action reaches the native helper and its JSON reply) and show
the saved default again at once when that save fails, that
re-read sysfs facts are published once their reload completes, and that the
popup keys reach Retry, Settings and the profiles. Real Esc presses through
the host's panel close the popup after it was closed on Settings and opened
again, and on Settings go back, so that the next Esc closes the popup. Last,
it checks non-finite battery percentages, stops all watchers, readers, timers
and in-flight probes when both panels unload, and resumes when one loads again.

A second run starts with only `qs` and the harness's omarchy stubs on PATH:
a profile read or an action whose command can't start ends with an error
instead of empty data. Then the test installs the missing commands one at a
time, each followed by a refresh over `qs ipc`. With a working `busctl` stub
the profiles are read; an AC default picked then can't start (no `timeout`, so
no JSON reply), and one picked after `timeout` is installed ends with exit
127 (no `bash`). After each failed save the dropdown shows the saved default
again at once. With `bash` too, the widget recovers, and a profile picked
with the keys goes through the real helper and shows as the active one. Last,
an AC default is picked whose save succeeds while `omarchy-powerprofiles-set`
fails: the dropdown keeps the pick until the saved file is read and never
shows the old default again. A visible default whose durability could not be
confirmed also keeps its pick, refreshes from disk, and reconciles the active
profile.

A third run loads the popup body alone and feeds it battery and profile
states: the visible texts for discharging, charging, holding, several
batteries, no battery and loading, the unavailable profiles with Retry, the
marked profile button and its clicks, the keys' accent border on the
profile, Retry or Settings the keys reach and none after the pointer or
on opening again, and the settings toggles and dropdowns.
Its theme has a dim red: the unavailable profiles' error reads at 4.5:1, and a
dim accent still draws the hero ring stroke at 4.5:1 on the header band.

  python3 tests/runtime.py

Runs on the installed Omarchy shell and configured FOAMY_HOST_45 or FOAMY_HOST_46 trees.

Uses foamy-kit's preview harness (FOAMY_KIT, default ~/GitHub/Personal/foamy-kit):
temp HOME/XDG dirs, no Wayland/Hyprland variables, no host scripts run. The
`omarchy` CLI is a stub that only logs its arguments; a run that tried any other
host command fails.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

plugin = Path(__file__).resolve().parents[1]
kit = Path(os.environ.get("FOAMY_KIT", Path.home() / "GitHub/Personal/foamy-kit"))
sys.path.insert(0, str(kit / "preview"))
import harness  # noqa: E402

# The IPC target and the bar entry are the manifest's id.
PLUGIN_ID = json.loads((plugin / "manifest.json").read_text())["id"]
PPD = "net.hadess.PowerProfiles /net/hadess/PowerProfiles net.hadess.PowerProfiles"
# The widget's own profile read; every helper call starts with --system.
WIDGET_READ = f"--json=short get-property {PPD} ActiveProfile Profiles"
HELPER_READ = f"--system {WIDGET_READ}"

SHELL = r"""import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Ui
import "harness"
import "plugin" as Plugin
import "plugin/kit" as Kit
import "plugin/kit/FoamyIpcResolver.js" as IpcResolver

ShellRoot {
  id: shell
  readonly property string pluginId: Quickshell.env("FOAMY_PLUGIN_ID")
  readonly property var service: Plugin.PowerService
  property var calls: []
  property bool inline: true
  property var lead: null
  property var other: null
  property real width0: 0
  property int factUpdates: 0
  property int saves: 0
  function fail(message) { console.log("FOAMY FAIL " + message); Qt.quit() }
  function check(condition, message) { if (!condition) fail(message); return condition }
  // Waits for a state; a timeout logs the label as a failure and ends the run.
  function waitThen(condition, ms, label, next) {
    wait.waitFor(condition, ms, function(ok) { if (ok) next(); else Qt.quit() }, label)
  }
  // An IPC function, called in process as the omarchy-shell socket calls it.
  function call(fn) {
    var result = IpcResolver.call(shell, pluginId, fn, [])
    check(result.ran, "IPC " + pluginId + " " + fn + " did not run")
    return result.ran
  }
  // The widget's profile reads so far (the helper's calls start with --system).
  function reads() {
    busctlLog.reload()
    return busctlLog.text().split("\n").filter(function(line) { return line !== "" && line.indexOf("--system") !== 0 }).length
  }
  function find(item, name) {
    if (!item) return null
    if (item.objectName === name) return item
    var kids = item.children || []
    for (var i = 0; i < kids.length; i++) { var hit = find(kids[i], name); if (hit) return hit }
    return null
  }
  // A visible Text under `item` that shows `text`.
  function shownText(item, text) {
    if (!item || !item.visible) return null
    if (item.text === text) return item
    var kids = item.children || []
    for (var i = 0; i < kids.length; i++) { var hit = shownText(kids[i], text); if (hit) return hit }
    return null
  }
  // A real Esc press: QtTest sends it to the focused window, the open popup.
  function esc() { ev.keyClick(Qt.Key_Escape, Qt.NoModifier, -1) }
  // Where the keys are in the leader's popup (its active focus).
  function keysAt() {
    var body = lead.popup.bodyItem
    var window = body ? body.Window.window : null
    return window ? window.activeFocusItem : null
  }
  // The leader's settings page: the AC dropdown's ancestor with a Back button.
  function settingsPage() {
    for (var at = find(lead.popup.bodyItem, "acDefault"); at; at = at.parent)
      if (at.backTarget !== undefined) return at
    return null
  }

  Component {
    id: panelComp
    Plugin.Panel { width: 30; height: 26 }
  }
  readonly property var one: slotOne.item
  readonly property var two: slotTwo.item

  FloatingWindow {
    implicitWidth: 1920; implicitHeight: 1080
    ScreenSim { id: sim }
    Loader { id: slotOne; x: 1400; y: 4; sourceComponent: panelComp }
    Loader { id: slotTwo; x: 1440; y: 4; sourceComponent: panelComp }
    Item { TestEvent { id: ev } }
  }

  MockBar {
    id: bar
    shell: QtObject {
      function updateEntryInline(id, settings) {
        shell.calls = shell.calls.concat([{ id: id, settings: JSON.parse(JSON.stringify(settings)) }])
        return shell.inline
      }
    }
  }

  // A stored value of the wrong type: every read must go through the schema.
  Component.onCompleted: {
    for (var p of [one, two]) { p.bar = bar; p.moduleName = pluginId; p.settings = { showPercentage: "true" } }
    step1()
  }

  FoamyWait { id: wait }

  function step1() {
    waitThen(function() { return service.profiles.length === 3 && service.defaults.ac != null && service.defaults.battery != null && reads() >= 1 }, 10000, "profiles and defaults are read at start", function() {
      var handlers = IpcResolver.handlersFor(shell, pluginId)
      if (!check(handlers.length === 1, "one enabled IPC handler for " + pluginId + " with two panels, got " + handlers.length)) return
      if (!check(JSON.stringify(service.profiles) === '["power-saver","balanced","performance"]' && service.active === "balanced", "profiles from busctl: " + JSON.stringify(service.profiles) + " " + service.active)) return
      if (!check(service.defaults.ac === "power-saver" && service.defaults.battery === "balanced", "defaults from state files: " + JSON.stringify(service.defaults))) return
      if (!check(one.popup.bodyItem === null && two.popup.bodyItem === null, "no popup body before the first open")) return
      if (!check(reads() === 1, "one profile read at start for two panels, got " + reads())) return
      for (var p of [one, two]) {
        if (!check(p.showPercentage === false && p.percentageVisible === false, "the bar reads the invalid stored \"true\" as the default (off)")) return
        // No battery in the harness: the widget takes no space.
        if (!check(!p.visible && p.implicitWidth === 0, "hidden without a battery: visible " + p.visible + ", width " + p.implicitWidth)) return
      }
      step2()
    })
  }

  // IPC `settings` on closed popups opens Settings on the leader only.
  function step2() {
    if (!call("settings")) return
    waitThen(function() {
      var open = [one, two].filter(function(p) { return p.opened && p.editingSettings })
      return open.length === 1 && open[0].popup.bodyItem !== null && reads() >= 2
    }, 10000, "IPC settings opens Settings on one panel and asks for a profile read", function() {
      shell.lead = one.opened ? one : two
      shell.other = lead === one ? two : one
      if (!check(!other.opened, "only the leader opens")) return
      if (!check(reads() === 2, "one profile read when a panel opens, got " + reads())) return
      if (!check(lead.visible === true, "the widget shows while its popup is open")) return
      shell.width0 = lead.popup.contentWidth
      step3()
    })
  }

  // The popup closes on Settings while its Back button has the keys and opens
  // again: the panel's key catcher has them, and a real Esc closes the popup.
  function step3() {
    waitThen(function() { return keysAt() === settingsPage().backTarget }, 10000, "Settings' Back button has the keys", function() {
      if (!call("close")) return
      waitThen(function() { return !lead.opened && !lead.editingSettings }, 10000, "IPC close closes the popup and leaves Settings", function() {
        if (!call("toggle")) return
        waitThen(function() { return lead.opened && !lead.editingSettings && keysAt() === lead.popup.bodyItem }, 10000, "IPC toggle opens the overview with the keys on the panel's key catcher", function() {
          if (!check(lead.popup.contentWidth === shell.width0, "width " + shell.width0 + " in Settings, " + lead.popup.contentWidth + " on the overview")) return
          esc()
          waitThen(function() { return !lead.opened }, 10000, "Esc closes the popup that was closed on Settings", function() {
            if (!call("toggle")) return
            waitThen(function() { return lead.opened }, 10000, "IPC toggle opens the popup", function() {
              if (!call("toggle")) return
              waitThen(function() { return !lead.opened }, 10000, "IPC toggle closes the popup", function() {
                if (!call("open")) return
                waitThen(function() { return lead.opened }, 10000, "IPC open opens the popup", step4)
              })
            })
          })
        })
      })
    })
  }

  // Bar clicks and inline saves: the shell entry does not update yet, so each
  // save must carry the ones before it.
  function step4() {
    var w0 = lead.implicitWidth
    lead.popup.anchorItem.pressed(Qt.RightButton)
    if (!check(shell.calls.length === 1 && shell.calls[0].id === pluginId && shell.calls[0].settings.showPercentage === true, "right-click saves showPercentage true for " + pluginId + ": " + JSON.stringify(shell.calls))) return
    waitThen(function() { return shownText(lead, "0%") !== null && lead.implicitWidth > w0 }, 5000, "the bar shows 0% and widens (from " + w0 + ")", function() {
      bar.position = "left"
      waitThen(function() { return shownText(lead, "0%") === null }, 5000, "no percentage on a vertical bar", function() {
        lead.popup.anchorItem.pressed(Qt.RightButton)
        if (!check(shell.calls.length === 1 && lead.showPercentage === true && lead.opened, "right-click on a vertical bar does not toggle showPercentage or the popup: " + JSON.stringify(shell.calls))) return
        lead.popup.anchorItem.pressed(Qt.MiddleButton)
        if (!check(shell.calls.length === 1 && lead.opened, "middle-click on a vertical bar does not toggle the popup")) return
        bar.position = "top"
        lead.popup.anchorItem.pressed(Qt.MiddleButton)
        if (!check(lead.opened, "middle-click on a horizontal bar does not close the popup")) return
        lead.savePreference("showPercentageWhenLow", true)
        if (!check(shell.calls.length === 2 && shell.calls[1].settings.showPercentage === true && shell.calls[1].settings.showPercentageWhenLow === true, "second inline save keeps the first: " + JSON.stringify(shell.calls[1]))) return
        if (!check(lead.showPercentage === true, "a pending save reads at once")) return
        if (!call("togglePercentage")) return
        if (!check(shell.calls.length === 3 && shell.calls[2].settings.showPercentage === false && shell.calls[2].settings.showPercentageWhenLow === true, "IPC togglePercentage saves false and keeps low-only: " + JSON.stringify(shell.calls[2]))) return
        lead.popup.anchorItem.pressed(Qt.LeftButton)
        waitThen(function() { return !lead.opened }, 10000, "left-click closes the popup", function() {
          lead.popup.anchorItem.pressed(Qt.MiddleButton)
          if (!check(!lead.opened, "middle-click on a horizontal bar does not open the popup")) return
          lead.popup.anchorItem.pressed(Qt.LeftButton)
          waitThen(function() { return lead.opened }, 10000, "left-click opens the popup", step5)
        })
      })
    })
  }

  // CLI path: both saves run, one process at a time.
  function step5() {
    shell.inline = false
    other.savePreference("showPercentage", true)
    other.savePreference("showPercentageWhenLow", true)
    if (!check(other.saving, "second CLI save queued while the first runs")) return
    waitThen(function() { return !other.saving }, 15000, "the CLI save queue drains", function() {
      cliLog.reload()
      var lines = cliLog.text().trim().split("\n")
      var first = "bar set " + pluginId + " showPercentage true --json", second = "bar set " + pluginId + " showPercentageWhenLow true --json"
      if (!check(JSON.stringify(lines) === JSON.stringify(["begin " + first, first, "begin " + second, second]), "CLI saves in order, one at a time: " + JSON.stringify(lines))) return
      if (!check(other.prefs.error === "", "queue drained without error: " + other.prefs.error)) return
      step6()
    })
  }

  // Default-profile dropdown: a pick must not cut its binding to the saved default.
  function step6() {
    lead.openSettings()
    waitThen(function() { return lead.editingSettings && find(lead.popup.bodyItem, "acDefault") !== null }, 10000, "Settings opens with the AC dropdown", function() {
      var dd = find(lead.popup.bodyItem, "acDefault")
      if (!check(dd.value === "power-saver", "AC dropdown shows the saved default: " + dd.value)) return
      dd.select("balanced")
      if (!check(dd.value === "power-saver", "dropdown stays bound to the saved default after a pick, got " + dd.value)) return
      // The pick runs the helper through FoamyNative; the stub busctl refuses everything but the widget's read.
      waitThen(function() { return !service.busy && service.actionError !== "" }, 20000, "the helper replies", function() {
        if (!check(service.actionError === "busctl failed. Check the power service and permissions.", "helper replied through QML: " + service.actionError)) return
        if (!check(dd.shownValue === "power-saver", "the dropdown shows the saved default again after the failed save: " + dd.shownValue)) return
        if (!check(lead.popup.contentWidth === shell.width0, "width stays " + shell.width0 + " in Settings, got " + lead.popup.contentWidth)) return
        step7()
      })
    })
  }

  function step7() {
    if (!check(facts.threshold === 80 && facts.cycles === 186, "sysfs facts loaded: " + facts.threshold + "/" + facts.cycles)) return
    shell.saves = 0
    thresholdWriter.setText("60\n")
    cyclesWriter.setText("190\n")
    acWriter.setText("performance\n")   // a default changed elsewhere
    waitThen(function() { return shell.saves === 3 }, 10000, "the fixture files are written", function() {
      shell.factUpdates = 0
      facts.reload()
      waitThen(function() {
        var dd = find(lead.popup.bodyItem, "acDefault")
        return facts.threshold === 60 && facts.cycles === 190 && shell.factUpdates >= 2 && dd && dd.value === "performance"
      }, 10000, "reloaded sysfs facts are published after load, and the dropdown follows a default changed elsewhere", function() {
        var dd = find(lead.popup.bodyItem, "acDefault")
        if (!check(dd.shownValue === "performance", "the dropdown shows the default changed elsewhere: " + dd.shownValue)) return
        step8()
      })
    })
  }

  // Keys on the overview: profiles, then Retry (while an error shows), then Settings.
  function step8() {
    if (!check(service.actionError !== "" && service.profiles.length === 3, "an action error and three profiles before the keys")) return
    lead.closeSettings()
    waitThen(function() { return !lead.editingSettings }, 10000, "Settings closes", function() {
      var body = lead.popup.bodyItem
      body.panelOpened()
      for (var i = 0; i < 4; i++) body.moveRequested(0, 1)
      body.forceActiveFocus()
      ev.keyClick(Qt.Key_Return, Qt.NoModifier, -1)
      if (!check(service.actionError === "" && !lead.editingSettings, "Enter on Retry clears the error: " + JSON.stringify(service.actionError) + ", settings " + lead.editingSettings)) return
      // Without the error the cursor is on Settings.
      body.forceActiveFocus()
      ev.keyClick(Qt.Key_Return, Qt.NoModifier, -1)
      waitThen(function() { return lead.editingSettings }, 10000, "Enter on Settings opens it", function() {
        lead.closeSettings()
        waitThen(function() { return !lead.editingSettings }, 10000, "Settings closes again", function() {
          body.panelOpened()
          body.moveRequested(0, 1)
          body.forceActiveFocus()
          ev.keyClick(Qt.Key_Return, Qt.NoModifier, -1)
          waitThen(function() { return !service.busy && service.actionError !== "" }, 20000, "Enter on a profile runs the helper", function() {
            body.textKey("r", Qt.ControlModifier)
            if (!check(service.actionError !== "", "Ctrl+R does nothing")) return
            body.textKey("r", Qt.NoModifier)
            if (!check(service.actionError === "", "R retries and clears the error")) return
            body.textKey("s", Qt.NoModifier)
            waitThen(function() { return lead.editingSettings }, 10000, "S opens Settings", step9)
          })
        })
      })
    })
  }

  // IPC refresh reads the profiles again.
  function step9() {
    waitThen(function() { return !service.probe.running && !service.probePending }, 10000, "earlier profile reads end", function() {
      var n = reads()
      if (!call("refresh")) return
      waitThen(function() { return reads() > n }, 10000, "IPC refresh reads the profiles", step10)
    })
  }

  // Real Esc presses on Settings (opened with S): the first goes back, the
  // panel's key catcher has the keys again, and the next closes the popup.
  function step10() {
    waitThen(function() { return keysAt() === settingsPage().backTarget }, 10000, "Settings' Back button has the keys", function() {
      esc()
      if (!check(!lead.editingSettings && lead.opened, "Esc on Settings goes back and leaves the popup open")) return
      waitThen(function() { return keysAt() === lead.popup.bodyItem }, 10000, "the panel's key catcher has the keys after Esc went back from Settings", function() {
        esc()
        waitThen(function() { return !lead.opened }, 10000, "the next Esc closes the popup", step11)
      })
    })
  }

  Timer {
    id: idleTimer
    interval: 800
    property var next: null
    onTriggered: if (next) next()
  }

  // Unloading all panels stops in-flight probes, timers, readers, watchers
  // and automatic AC/battery transitions; loading a panel again resumes cleanly.
  function step11() {
    service.onBatteryOverride = false
    service.deviceList = [{ type: 2, powerSupply: true, isPresent: true, nativePath: "BAT0" }]
    for (var bad of [NaN, Infinity, -Infinity, undefined, null]) {
      service.display = { isPresent: true, type: 2, percentage: bad, state: 2 }
      if (!check(!isNaN(service.fraction) && service.fraction === 0, "non-finite display percentage (" + bad + ") yields fraction 0, got " + service.fraction)) return
    }
    service.display = { isPresent: true, type: 2, percentage: 0.42, state: 2 }
    if (!check(Math.abs(service.fraction - 0.42) < 1e-6, "finite display percentage yields fraction 0.42, got " + service.fraction)) return
    service.display = null
    waitThen(function() { return service.factReaders.count === 1 && !service.probe.running }, 5000, "battery fact reader active while panels are loaded", function() {
      shell.saves = 0
      holdProbeWriter.setText("1\n")
      waitThen(function() { return shell.saves === 1 }, 5000, "hold flag written", function() {
        service.onBatteryOverride = true
        service.refreshProfiles()
        waitThen(function() { return service.probe.running && service.transition.running }, 5000, "probe and source transition are in flight before unload", function() {
          shell.lead = null
          shell.other = null
          slotOne.active = false
          slotTwo.active = false
          waitThen(function() {
            return Kit.FoamyShared.memberCount("power") === 0 && !service.probe.running && !service.probeInFlight
              && !service.transition.running && service.factReaders.count === 0
              && !service.acFile.watchChanges && !service.batteryFile.watchChanges
          }, 3000, "unloading all panels stops in-flight probes, timers, readers and watchers", function() {
            if (!check(service.profilesError === "", "cancelling an in-flight probe on unload sets no error: " + service.profilesError)) return
            shell.saves = 0
            holdProbeWriter.setText("")
            acWriter.setText("balanced\n")
            waitThen(function() { return shell.saves === 2 }, 5000, "state file changed while all panels are unloaded", function() {
              var idleReads = reads()
              service.onBatteryOverride = false
              if (!check(!service.transition.running, "power-source change while unloaded starts no transition timer")) return
              idleTimer.next = function() {
                if (!check(reads() === idleReads, "no background busctl probes while unloaded: " + reads() + " vs " + idleReads)) return
                if (!check(service.acFile.loadedText === null && service.factReaders.count === 0, "state watchers and fact readers stay stopped while unloaded")) return
                slotOne.active = true
                one.bar = bar; one.moduleName = pluginId; one.settings = {}
                waitThen(function() {
                  return reads() === idleReads + 1 && service.defaults.ac === "balanced" && service.factReaders.count === 1 && service.acFile.watchChanges
                }, 10000, "reloading a panel resumes watchers, readers and profile reads", function() {
                  service.onBatteryOverride = true
                  if (!check(service.transition.running, "power-source transitions resume once a panel is loaded again")) return
                  service.transition.stop()
                  service.onBatteryOverride = null
                  service.deviceList = []
                  console.log("FOAMY DONE")
                  Qt.quit()
                })
              }
              idleTimer.restart()
            })
          })
        })
      })
    })
  }

  FileView { id: busctlLog; path: Quickshell.env("FOAMY_BUSCTL_LOG"); blockAllReads: true; printErrors: false }
  FileView { id: cliLog; path: Quickshell.env("FOAMY_CLI_LOG"); blockAllReads: true; printErrors: false }
  FileView { id: holdProbeWriter; onSaved: shell.saves++; path: Quickshell.env("FOAMY_HOLD_PROBE"); printErrors: false }
  Plugin.BatteryFacts { id: facts; base: Quickshell.env("FOAMY_SYSFS"); supply: "BAT0"; onUpdated: shell.factUpdates++ }
  FileView { id: thresholdWriter; onSaved: shell.saves++; path: Quickshell.env("FOAMY_SYSFS") + "/BAT0/charge_control_end_threshold"; printErrors: false }
  FileView { id: cyclesWriter; onSaved: shell.saves++; path: Quickshell.env("FOAMY_SYSFS") + "/BAT0/cycle_count"; printErrors: false }
  FileView { id: acWriter; onSaved: shell.saves++; path: Quickshell.env("HOME") + "/.local/state/omarchy/powerprofiles/ac"; printErrors: false }
}
"""

# Neither `busctl` nor `timeout` can start at first: Quickshell then emits no
# exited(), only running -> false. Both must still end, with an error. Then
# the test installs the commands one at a time. After a default save that
# fails because no JSON reply comes, or because the helper can't run (exit
# 127), the dropdown must show the saved default again at once. With all
# commands installed, the widget must recover.
FAILED_START = r"""import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
import qs.Ui
import "harness"
import "plugin" as Plugin

ShellRoot {
  id: shell
  function fail(message) { console.log("FOAMY FAIL " + message); Qt.quit() }
  FloatingWindow {
    implicitWidth: 1920; implicitHeight: 1080
    ScreenSim { }
    Item { TestEvent { id: ev } }
    Plugin.Panel { id: one; x: 1400; y: 4; width: 30; height: 26 }
  }
  MockBar { id: bar; shell: QtObject { function updateEntryInline(id, settings) { return true } } }
  Component.onCompleted: { one.bar = bar; one.moduleName = Quickshell.env("FOAMY_PLUGIN_ID"); one.settings = {}; noProbe() }
  FoamyWait { id: wait }
  readonly property var service: Plugin.PowerService
  function state() { return "profiles " + JSON.stringify(service.profilesError) + ", action " + JSON.stringify(service.actionError) + ", busy " + service.busy + ", active " + service.active }
  function marked(item, found) {
    if (!item) return found
    if (typeof item.modelData === "string" && item.selected === true) found.push(item.modelData)
    var kids = item.children || []
    for (var i = 0; i < kids.length; i++) marked(kids[i], found)
    return found
  }
  // Each failure has 10 s to arrive on a loaded machine.
  function noProbe() {
    wait.waitFor(function() { return service.profilesError !== "" }, 10000, function(ok) {
      if (!ok) return shell.fail("the profile read that couldn't start never ended: " + state())
      if (service.profilesKnown || service.probe.running) return shell.fail("probe that couldn't start still pending")
      service.setProfile("balanced")
      noAction()
    })
  }
  function noAction() {
    wait.waitFor(function() { return service.actionError !== "" }, 10000, function(ok) {
      if (!ok) return shell.fail("the action that couldn't start never ended: " + state())
      if (service.busy || service.actionError !== "Power action failed. Try again.") return shell.fail("action that couldn't start: " + state())
      install("busctl", failedDefaults)
    })
  }
  // Asks the test to put `name` on PATH. The test then refreshes over IPC,
  // which reads the profiles and clears the action error.
  function install(name, next) {
    console.log("FOAMY PHASE install " + name)
    wait.waitFor(function() { return service.profiles.length === 3 && service.profilesError === "" && service.actionError === "" }, 30000, function(ok) {
      if (!ok) return shell.fail("no recovery after installing " + name + " and an IPC refresh: " + state())
      next()
    })
  }
  // With the profiles known, the default dropdowns can be used. Two AC
  // default saves fail: without `timeout` the save can't start and no JSON
  // reply comes; with `timeout` but no `bash` it exits 127.
  function failedDefaults() {
    one.openSettings()
    wait.waitFor(function() { return one.editingSettings && find(one.popup.bodyItem, "acDefault") !== null }, 10000, function(ok) {
      if (!ok) return shell.fail("Settings never showed the AC dropdown")
      var dd = find(one.popup.bodyItem, "acDefault")
      // Longer than the run, so only the failed save can end a pick before the checks.
      dd.pickHoldMs = 600000
      pickFails(dd, "balanced", "Power action failed. Try again.", "a default save that couldn't start", function() {
        install("timeout", function() {
          pickFails(dd, "power-saver", "This plugin's helper isn't available for this CPU.", "a default save whose helper couldn't run", function() {
            // The keys in recovered() work on the overview.
            one.closeSettings()
            install("bash", recovered)
          })
        })
      })
    })
  }
  // Picks `profile` on the AC dropdown, and the save fails with `error`. The
  // dropdown must show the saved default again as soon as the error shows.
  function pickFails(dd, profile, error, what, next) {
    var saved = dd.value
    var shownValues = []
    var record = function() { shownValues.push(dd.shownValue) }
    dd.shownValueChanged.connect(record)
    dd.select(profile)
    wait.waitFor(function() { return !service.busy && service.actionError !== "" }, 10000, function(ok) {
      dd.shownValueChanged.disconnect(record)
      if (!ok) return shell.fail(what + " never ended: " + state())
      if (service.actionError !== error) return shell.fail(what + ": " + state())
      if (JSON.stringify(shownValues) !== JSON.stringify([profile, saved])) return shell.fail("the AC dropdown showed " + JSON.stringify(shownValues) + " after " + what + ", not the saved default " + saved + " again")
      next()
    })
  }
  function recovered() {
    if (service.active !== "power-saver" || service.actionError !== "") return shell.fail("the refresh read the daemon and cleared the error: " + state())
    one.open()
    wait.waitFor(function() { return one.popup.bodyItem !== null }, 10000, function(ok) {
      if (!ok) return shell.fail("the popup body never built")
      var body = one.popup.bodyItem
      body.panelOpened()
      for (var i = 0; i < 3; i++) body.moveRequested(0, 1)
      body.forceActiveFocus()
      ev.keyClick(Qt.Key_Return, Qt.NoModifier, -1)
      // A second request while the first runs is dropped, not queued. It asks
      // for another profile, so the result shows that the keys made the change:
      // with a dead Enter key, Balanced would become active.
      service.setProfile("balanced")
      wait.waitFor(function() { return !service.busy && service.active === "performance" }, 20000, function(ok) {
        if (!ok) return shell.fail("the profile picked with the keys never became active: " + state())
        if (service.actionError !== "") return shell.fail("the change reported an error: " + state())
        var shown = marked(body, [])
        if (JSON.stringify(shown) !== '["performance"]') return shell.fail("marked profile buttons: " + JSON.stringify(shown))
        savedNotApplied()
      })
    })
  }
  function find(item, name) {
    if (!item) return null
    if (item.objectName === name) return item
    var kids = item.children || []
    for (var i = 0; i < kids.length; i++) { var hit = find(kids[i], name); if (hit) return hit }
    return null
  }
  // The helper writes the AC default, then the stub omarchy-powerprofiles-set
  // fails to apply it. The default was saved, so the dropdown must not fall
  // back to the old one before the state file is read again.
  function savedNotApplied() {
    one.openSettings()
    wait.waitFor(function() { return one.editingSettings && find(one.popup.bodyItem, "acDefault") !== null }, 10000, function(ok) {
      if (!ok) return shell.fail("Settings never showed the AC dropdown")
      var dd = find(one.popup.bodyItem, "acDefault")
      if (dd.value !== "performance") return shell.fail("the AC default without a state file: " + dd.value)
      var shownValues = []
      dd.shownValueChanged.connect(function() { shownValues.push(dd.shownValue) })
      dd.select("power-saver")
      wait.waitFor(function() { return !service.busy && service.actionError !== "" && dd.value === "power-saver" }, 20000, function(ok) {
        if (!ok) return shell.fail("the saved AC default never reached the dropdown: " + state() + ", value " + dd.value)
        if (service.actionError !== "Default saved, but the active profile could not be applied. Try again.") return shell.fail("the helper's reply: " + state())
        if (JSON.stringify(shownValues) !== '["power-saver"]') return shell.fail("the AC dropdown showed " + JSON.stringify(shownValues) + " after a default that was saved but not applied")
        // Hold the cached default until the action reloads the fixture's replacement.
        service.acFile.watchChanges = false
        console.log("FOAMY PHASE uncertain default")
      })
    })
  }
  IpcHandler {
    target: "durability-test"
    function pick(): void {
      var dd = shell.find(one.popup.bodyItem, "acDefault")
      if (dd.value !== "power-saver") return shell.fail("expected the cached AC default before the pick")
      var shown = []
      dd.shownValueChanged.connect(function() { shown.push(dd.shownValue) })
      dd.select("balanced")
      wait.waitFor(function() {
        return !service.busy && service.actionError !== "" && dd.value === "balanced" && service.active === "balanced"
      }, 10000, function(ok) {
        if (!ok || service.actionError !== "The default is visible, but it may not survive a restart. Try saving again.")
          return shell.fail("durability warning, disk and active profile: " + shell.state())
        if (JSON.stringify(shown) !== '["balanced"]')
          return shell.fail("the confirmed AC choice reverted before reload: " + JSON.stringify(shown))
        one.close()
        console.log("FOAMY DONE")
        Qt.quit()
      })
    }
  }

}
"""

# The popup body alone, fed battery and profile states through its
# properties (as preview/Preview.qml does), read back as the visible texts.
VIEW = r"""import QtQuick
import Quickshell
import qs.Commons as Commons
import qs.Ui
import "harness"
import "plugin" as Plugin
import "plugin/kit" as Kit

ShellRoot {
  id: shell
  property var requested: []
  property bool failed: false
  function fail(message) { failed = true; console.log("FOAMY FAIL " + message) }
  function check(condition, message) { if (!condition) fail(message); return condition }

  FloatingWindow {
    implicitWidth: 1920; implicitHeight: 1080
    ScreenSim { }
    // Starts with its own defaults (no battery yet), as a direct use does.
    Plugin.PowerView {
      id: view
      width: 420
      height: 1000
      onProfileRequested: function(profile) { shell.requested = shell.requested.concat([profile]) }
    }
  }

  // Visible, non-empty Text items in tree order.
  function texts() {
    var out = []
    var walk = function(at) {
      if (!at || !at.visible || at.opacity === 0) return
      if (typeof at.text === "string" && at.elide !== undefined && at.lineCount !== undefined && at.text !== "") out.push(at.text)
      for (var child of at.children) walk(child)
    }
    walk(view)
    return out
  }
  function walkAll(item, keep, found) {
    if (!item) return found
    if (keep(item)) found.push(item)
    for (var child of item.children) walkAll(child, keep, found)
    return found
  }
  // What draws the keys' accent border: a profile (by name) or an action
  // (by label, else its icon).
  function keysBorders() {
    var accent = Kit.FoamyPalette.accent
    return JSON.stringify(walkAll(view, function(item) {
      if (item.byKeys !== undefined && item.borderSpec !== undefined)
        return item.hasCursor && item.borderTop > 0 && Qt.colorEqual(item.borderSpec.color, accent)
      return item.cursorByKeys !== undefined && item.border !== undefined && item.border.width > 0
    }, []).map(function(item) { return item.modelData || item.label || item.iconName }))
  }
  function profileButtons() {
    return walkAll(view, function(item) { return typeof item.modelData === "string" && typeof item.selected === "boolean" }, [])
  }
  function toggle(label) {
    return walkAll(view, function(item) { return item.label === label && typeof item.checked === "boolean" }, [])[0] || null
  }
  function count(list, text) { return list.filter(function(t) { return t === text }).length }
  // Each `label` is followed by its value, as a Fact shows them (the
  // details come last; a status text can repeat a label above them).
  function pairs(name, list, expected) {
    for (var label in expected) {
      var at = list.lastIndexOf(label)
      check(at >= 0 && list[at + 1] === expected[label], name + ": " + label + " shows " + JSON.stringify(expected[label]) + ": " + JSON.stringify(list))
    }
  }
  function shows(name, list, wanted, unwanted) {
    for (var text of wanted) check(list.indexOf(text) >= 0, name + " shows " + JSON.stringify(text) + ": " + JSON.stringify(list))
    for (var text of (unwanted || [])) check(list.indexOf(text) < 0, name + " does not show " + JSON.stringify(text) + ": " + JSON.stringify(list))
  }
  readonly property var profileLabels: ["Power saver", "Balanced", "Performance"]
  function battery(values) {
    return Object.assign({ present: true, percentage: 68, state: "discharging", capacity: 57, rate: 9.4, seconds: 11520, cycles: 186, threshold: null, count: 1 }, values)
  }
  // Every property back to a populated, idle overview.
  function show(values) {
    var state = Object.assign({
      battery: battery({}), ready: true, profiles: ["power-saver", "balanced", "performance"], activeProfile: "balanced",
      defaults: { ac: "performance", battery: "power-saver" }, settings: {}, error: "", busy: false, editingSettings: false, saving: false, settingsError: ""
    }, values)
    for (var key in state) view[key] = state[key]
    return texts()
  }

  Component.onCompleted: Qt.callLater(run)

  function run() {
    var t = show({})
    shows("discharging", t, ["Power", "68% · On battery", "3 h 12 min left", "9.4 W", "Battery details"].concat(profileLabels), ["Unavailable", "Retry", "Charging at"])
    pairs("discharging", t, { "Full capacity": "57 Wh", "Charge cycles": "186", "Discharging at": "9.4 W", "Time left": "3 h 12 min" })

    t = show({ battery: battery({ percentage: 41, state: "charging", rate: 24.6, seconds: 2520 }) })
    shows("charging", t, ["41% · Charging", "42 min to full"], ["Discharging at"])
    pairs("charging", t, { "Charging at": "24.6 W", "Time to full": "42 min" })
    t = show({ battery: battery({ percentage: 41, state: "charging", rate: 24.6, seconds: null }) })
    // The summary under the status line is a bare dash, not "— to full".
    check(t[t.indexOf("Charging") + 1] === "—", "charging, time unknown: the summary is \"—\": " + JSON.stringify(t))
    pairs("charging, time unknown", t, { "Time to full": "—" })

    t = show({ battery: battery({ percentage: 79, state: "holding", rate: 0, seconds: null, threshold: 80 }) })
    shows("holding", t, ["79% · Charge limit", "Holding at 80%"], ["0 W"])
    pairs("holding", t, { "Battery state": "Holding", "Charge limit": "80%" })

    t = show({ battery: battery({ percentage: 55, state: "connected", rate: null, seconds: null, cycles: null, count: 2 }) })
    shows("connected, two packs", t, ["55% · Connected", "Connected to power", "Cycle counts are per battery; no combined value is available."])
    pairs("connected, two packs", t, { "Charge cycles": "—", "Battery state": "Connected" })

    t = show({ battery: { present: false } })
    check(count(t, "No battery detected") === 1, "no battery: \"No battery detected\" once: " + JSON.stringify(t))
    shows("no battery", t, profileLabels, ["Battery details", "Full capacity"])
    // The view's default battery, null, reads as no battery too.
    t = show({ battery: null })
    check(count(t, "No battery detected") === 1, "battery null: \"No battery detected\" once: " + JSON.stringify(t))
    shows("battery null", t, profileLabels, ["Battery details", "Full capacity"])

    t = show({ battery: { present: false }, ready: false })
    check(count(t, "Reading battery…") === 1, "loading: \"Reading battery…\" once: " + JSON.stringify(t))
    shows("loading", t, [], ["No battery detected", "Battery details"])

    var error = "Power profiles are unavailable. Check power-profiles-daemon."
    t = show({ profiles: [], activeProfile: "", error: error })
    shows("profiles unavailable", t, ["Unavailable", error, "Retry"], profileLabels)
    // The run's theme has a dim red: the error line still reads on the popup.
    var palette = Kit.FoamyPalette
    var line = walkAll(view, function(item) { return item.text === error && item.color !== undefined }, [])[0]
    check(palette.contrastRatio(palette.error, palette.background) < 4.5, "the theme's red is dim: " + palette.error)
    check(line && palette.contrastRatio(line.color, palette.background) >= 4.5,
      "profiles unavailable: the error reads on the popup: " + (line && line.color) + " at "
      + (line && palette.contrastRatio(line.color, palette.background).toFixed(2)) + ":1")
    // With a dim accent, the hero ring stroke still reads at >= 4.5:1 on bandFill.
    var savedAccent = Commons.Color.accent
    Commons.Color.accent = "#a54242"
    var ring = walkAll(view, function(item) { return item.fraction !== undefined && item.track !== undefined && item.accent !== undefined }, [])[0]
    check(palette.contrastRatio(palette.accent, palette.bandFill) < 4.5, "dim accent is under 4.5:1 on bandFill: " + palette.accent)
    check(ring && palette.contrastRatio(ring.accent, palette.bandFill) >= 4.5,
      "hero ring stroke reads on bandFill: " + (ring && ring.accent) + " at "
      + (ring && palette.contrastRatio(ring.accent, palette.bandFill).toFixed(2)) + ":1")
    Commons.Color.accent = savedAccent

    show({ activeProfile: "performance" })
    var buttons = profileButtons()
    var marked = buttons.filter(function(b) { return b.selected }).map(function(b) { return b.modelData })
    check(JSON.stringify(buttons.map(function(b) { return b.modelData })) === '["power-saver","balanced","performance"]', "one button per profile, in order")
    check(JSON.stringify(marked) === '["performance"]', "only the active profile is marked: " + JSON.stringify(marked))
    buttons[0].clicked()
    check(JSON.stringify(shell.requested) === '["power-saver"]', "a click asks for that profile: " + JSON.stringify(shell.requested))
    view.busy = true
    buttons[1].clicked()
    check(shell.requested.length === 1, "no request while an action runs: " + JSON.stringify(shell.requested))
    // The keys' cursor draws an accent border on the profile or Retry it
    // reaches; the pointer's cursor draws none.
    show({ activeProfile: "performance" })
    view.panelOpened()
    buttons = profileButtons()
    check(keysBorders() === "[]", "no keys' border on open: " + keysBorders())
    view.moveRequested(0, 1)
    view.moveRequested(0, 1)
    check(keysBorders() === '["balanced"]', "Down twice: the keys' border on Balanced: " + keysBorders())
    // Opened again, the popup shows no keys' border until a key moves.
    view.panelOpened()
    check(keysBorders() === "[]", "opened again after the keys: no keys' border: " + keysBorders())
    view.moveRequested(0, 1)
    view.moveRequested(0, 1)
    buttons[2].hovered()
    check(buttons[2].hasCursor && keysBorders() === "[]", "the pointer on Performance: no keys' border: " + keysBorders())
    show({ activeProfile: "performance", error: "x" })
    view.panelOpened()
    for (var down = 0; down < 4; down++) view.moveRequested(0, 1)
    check(keysBorders() === '["Retry"]', "Down to Retry: the keys' border there: " + keysBorders())
    view.moveRequested(0, 1)
    check(keysBorders() === '["settings"]', "Down to Settings: the keys' border there: " + keysBorders())

    show({ editingSettings: true, settings: { showPercentage: "true" } })
    var main = toggle("Show percentage in the bar"), low = toggle("Show only when battery is low")
    if (check(main && low, "both bar toggles exist")) {
      check(main.checked === false && !low.visible, "an invalid stored \"true\" reads as off and hides the low-only toggle")
      show({ editingSettings: true, settings: { showPercentage: true } })
      check(main.checked === true && low.visible, "the low-only toggle shows while the percentage is on")
      show({ editingSettings: true, settings: { showPercentage: true }, saving: true })
      check(!main.enabled && !low.enabled, "the toggles are disabled while saving")
    }
    show({ editingSettings: true, profiles: [] })
    var dropdowns = ["acDefault", "batteryDefault"].map(function(name) { return walkAll(view, function(item) { return item.objectName === name }, [])[0] })
    check(dropdowns[0] && dropdowns[1] && !dropdowns[0].enabled && !dropdowns[1].enabled, "both default dropdowns are disabled without profiles")
    show({ editingSettings: true })
    check(dropdowns[0].enabled && dropdowns[1].enabled, "the default dropdowns are enabled with profiles")
    // A failed default save gives the saved default back only on the
    // dropdown whose pick failed, and never over a newer pick.
    dropdowns[0].select("balanced")
    check(dropdowns[0].shownValue === "balanced", "the AC pick shows while it is saved: " + dropdowns[0].shownValue)
    view.defaultSaveFailed("battery", "balanced")
    check(dropdowns[0].shownValue === "balanced", "a failed battery save leaves the AC pick: " + dropdowns[0].shownValue)
    view.defaultSaveFailed("ac", "power-saver")
    check(dropdowns[0].shownValue === "balanced", "a failed older AC pick leaves the newer one: " + dropdowns[0].shownValue)
    view.defaultSaveFailed("ac", "balanced")
    check(dropdowns[0].shownValue === "performance", "the failed AC pick gives way to the saved default: " + dropdowns[0].shownValue)

    if (!failed) console.log("FOAMY DONE")
    Qt.quit()
  }
}
"""

# The widget's profile read answers; the helper's calls (--system) fail.
BUSCTL = """#!/bin/sh
printf '%s\\n' "$*" >>"$FOAMY_BUSCTL_LOG"
[ -s "$FOAMY_HOLD_PROBE" ] && exec sleep 10
[ "$2" = get-property ] || exit 1
echo '{"type":"s","data":"balanced"}'
echo '{"type":"aa{sv}","data":[{"Profile":{"type":"s","data":"power-saver"}},{"Profile":{"type":"s","data":"balanced"}},{"Profile":{"type":"s","data":"performance"}}]}'
"""

# A daemon stub for the recovery: shell builtins only (the run's PATH holds
# nothing else). The active profile lives in $FOAMY_ACTIVE.
WORKING_BUSCTL = """#!/bin/sh
printf '%s\\n' "$*" >>"$FOAMY_BUSCTL_LOG"
[ "$1" = --system ] && shift
[ "$1" = --json=short ] && shift
case $1 in
get-property)
  read -r active <"$FOAMY_ACTIVE"
  printf '{"type":"s","data":"%s"}\\n' "$active"
  echo '{"type":"aa{sv}","data":[{"Profile":{"type":"s","data":"power-saver"}},{"Profile":{"type":"s","data":"balanced"}},{"Profile":{"type":"s","data":"performance"}}]}'
  ;;
call) echo '{"type":"a{sv}","data":[{"OnBattery":{"type":"b","data":false}}]}' ;;
set-property)
  for last; do :; done
  printf '%s\\n' "$last" >"$FOAMY_ACTIVE"
  ;;
*) exit 1 ;;
esac
"""

# The CLI stub logs when each save starts and ends, so overlapping saves show.
OMARCHY = '#!/bin/sh\necho "begin $*" >> "$FOAMY_CLI_LOG"\nsleep 0.2\necho "$*" >> "$FOAMY_CLI_LOG"\n'


def busctl_lines(path):
    return path.read_text().splitlines() if path.exists() else []


def run_failed_start(host):
    r = harness.Run(host, FAILED_START, plugin=plugin, prefix=f"foamy-power-nostart-{host}-")
    stub = r.base / "bin"
    stub.mkdir()
    qs = shutil.which("qs")
    (stub / "qs").symlink_to(qs)
    # busctl, timeout and bash are not on PATH. The stand-in for
    # omarchy-powerprofiles-set fails, as a broken apply does; it comes before
    # the harness's stubs, which shadow every other omarchy command.
    (stub / "omarchy-powerprofiles-set").write_text("#!/bin/sh\nexit 1\n")
    (stub / "omarchy-powerprofiles-set").chmod(0o755)
    r.env["PATH"] = f"{stub}:{r.base / 'host-bin'}"
    log = r.base / "busctl.log"
    active = r.base / "active"
    active.write_text("power-saver\n")
    r.env.update({"FOAMY_BUSCTL_LOG": str(log), "FOAMY_ACTIVE": str(active), "FOAMY_PLUGIN_ID": PLUGIN_ID})
    problems = []
    r.start()
    try:
        # The scene asks for one command at a time.
        for name in ("busctl", "timeout", "bash"):
            if not r.wait_for_log(f"FOAMY PHASE install {name}", 30):
                problems.append(f"the scene never asked for {name}")
                break
            if name == "busctl":
                (stub / "busctl").write_text(WORKING_BUSCTL)
                (stub / "busctl").chmod(0o755)
            else:
                (stub / name).symlink_to(shutil.which(name))
            # The plugin's own IPC, as a user runs it, in the run's isolated runtime dir.
            reply = subprocess.run(
                [qs, "ipc", "-p", str(r.root), "call", PLUGIN_ID, "refresh"],
                env=r.env,
                capture_output=True,
                text=True,
                timeout=15,
            )
            if reply.returncode != 0:
                problems.append(
                    f"qs ipc call {PLUGIN_ID} refresh: exit {reply.returncode} {reply.stdout}{reply.stderr}"
                )
        else:
            saved = r.base / "home/.local/state/omarchy/powerprofiles/ac"
            if r.wait_for_log("FOAMY PHASE uncertain default", 30) and saved.read_text() == "power-saver\n":
                # Exercise the QML reply contract. The native fault-injection test covers
                # the writer's actual post-rename directory sync failure.
                wrapper = stub / "timeout"
                wrapper.unlink()
                wrapper.write_text(
                    "#!/bin/bash\n"
                    "[[ ${@: -3:1} == default && ${@: -2:1} == ac && ${@: -1} == balanced ]] || exit 2\n"
                    'printf "balanced\\n" > "$HOME/.local/state/omarchy/powerprofiles/ac"\n'
                    'printf "balanced\\n" > "$FOAMY_ACTIVE"\n'
                    """echo '{"ok":false,"error":{"code":"DEFAULT_DURABILITY_UNCONFIRMED","message":"The default is visible, but it may not survive a restart. Try saving again."}}'\n"""
                    "exit 1\n"
                )
                wrapper.chmod(0o755)
                subprocess.run(
                    [qs, "ipc", "-p", str(r.root), "call", "durability-test", "pick"],
                    env=r.env,
                    check=True,
                    timeout=15,
                )
                r.wait(20)
            else:
                problems.append("the first AC default was not saved before the durability check")
    finally:
        r.stop()
    r.ok = "FOAMY DONE" in r.log and not r.failures()
    sets = [line for line in busctl_lines(log) if "set-property" in line]
    want = f"--system set-property {PPD} ActiveProfile s performance"
    if sets != [want]:
        problems.append(f"one set-property for the profile pick, got {sets}")
    if active.read_text() != "balanced\n":
        problems.append(f"the stub daemon's profile: {active.read_text()!r}")
    saved = r.base / "home/.local/state/omarchy/powerprofiles/ac"
    if r.ok and (not saved.exists() or saved.read_text() != "balanced\n"):
        problems.append(f"the helper saved the AC default: {saved.read_text() if saved.exists() else 'no file'!r}")
    return finish(r, "foamy-power runtime (commands that can't start, then recovery)", problems)


def run(host):
    r = harness.Run(
        host,
        SHELL,
        plugin=plugin,
        prefix=f"foamy-power-runtime-{host}-",
        fakebin={"omarchy": OMARCHY, "busctl": BUSCTL},
    )
    profiles = r.base / "home/.local/state/omarchy/powerprofiles"
    profiles.mkdir(parents=True)
    (profiles / "ac").write_text("power-saver\n")
    sysfs = r.base / "sysfs/BAT0"
    sysfs.mkdir(parents=True)
    (sysfs / "charge_control_end_threshold").write_text("80\n")
    (sysfs / "cycle_count").write_text("186\n")
    log = r.base / "busctl.log"
    r.env.update(
        {
            "FOAMY_SYSFS": str(sysfs.parent),
            "FOAMY_CLI_LOG": str(r.base / "cli.log"),
            "FOAMY_HOLD_PROBE": str(r.base / "hold-probe"),
            # The helper passes its environment to busctl, so its calls are logged too.
            "FOAMY_BUSCTL_LOG": str(log),
            "FOAMY_PLUGIN_ID": PLUGIN_ID,
        }
    )
    r.run(timeout=60)
    for line in r.log.splitlines():
        if ("WARN" in line or "rror" in line) and "wl_display" not in line and "window masks" not in line:
            print("  log:", line.strip())
    lines = busctl_lines(log)
    problems = []
    reads = [line for line in lines if not line.startswith("--system")]
    if any(line != WIDGET_READ for line in reads):
        problems.append(f"the widget reads only ActiveProfile and Profiles: {reads}")
    # Two actions ran (a default pick and a profile key); the stub refuses the
    # helper's first call, so each leaves one line. Opening, Settings, Retry
    # and refresh run no helper. A scene that stopped early ran fewer actions
    # and already names its failure, so the count is checked only after a full run.
    helper = [line for line in lines if line.startswith("--system")]
    if r.ok and helper != [HELPER_READ] * 2:
        problems.append(f"one helper call per action, two actions: {helper}")
    return finish(r, "foamy-power runtime", problems)


def run_read_errors(host):
    scene = r"""import QtQuick
import Quickshell
import "harness"
import "plugin" as Plugin
ShellRoot {
  id: shell
  property bool acFailed: false
  property bool batteryFailed: false
  Loader { id: loader; active: false; sourceComponent: Component { Plugin.Panel { moduleName: "foamy.power" } } }
  FoamyWait { id: wait }
  readonly property var service: Plugin.PowerService
  Connections { target: service.acFile; function onLoadFailed(error) { if (service.acFile.path) shell.acFailed = true } }
  Connections { target: service.batteryFile; function onLoadFailed(error) { if (service.batteryFile.path) shell.batteryFailed = true } }
  Component.onCompleted: {
    loader.active = true
    wait.waitFor(function() { return service.profilesKnown && shell.acFailed && shell.batteryFailed }, 10000, function(ok) {
      if (!ok || service.defaults.ac !== null || service.defaults.battery !== "balanced") {
        console.log("FOAMY FAIL unreadable AC and missing battery defaults: " + JSON.stringify(service.defaults))
        Qt.quit()
        return
      }
      console.log("FOAMY DONE")
      Qt.quit()
    })
  }
}
"""
    r = harness.Run(host, scene, plugin=plugin, fakebin={"busctl": WORKING_BUSCTL})
    profiles = r.base / "home/.local/state/omarchy/powerprofiles"
    profiles.mkdir(parents=True)
    ac = profiles / "ac"
    ac.write_text("power-saver\n")
    ac.chmod(0)
    active = r.base / "active"
    active.write_text("balanced\n")
    r.env.update({"FOAMY_BUSCTL_LOG": str(r.base / "busctl.log"), "FOAMY_ACTIVE": str(active)})
    r.start()
    try:
        r.wait(15)
    finally:
        r.stop()
    r.ok = "FOAMY DONE" in r.log and not r.failures()
    return finish(r, "foamy-power runtime (unreadable and missing defaults)")


def run_probe_order(host):
    scene = r"""import QtQuick
import Quickshell
import "harness"
import "plugin" as Plugin
ShellRoot {
  id: shell
  readonly property var service: Plugin.PowerService
  property string phase: "initial"
  property bool lostAvailability: false
  property bool waitingForFragment: false
  Loader { id: loader; active: false; sourceComponent: Component { Plugin.Panel { moduleName: "foamy.power" } } }
  FoamyWait { id: wait }
  function fail(message) { console.log("FOAMY FAIL " + message); Qt.quit() }
  function step(mode, next) {
    phase = mode
    service.refreshProfiles()
    wait.waitFor(function() {
      return !service.probe.running && (mode !== "recovering" || service.profilesKnown)
    }, 5000, function(ok) {
      if (!ok) fail("probe did not settle: " + mode)
      else next()
    })
  }
  Connections {
    target: service.probe
    function onStarted() {
      if (phase === "stale") {
        // The private bus has no performance profile. This signal is newer than the pending reply.
        service.profileWatcher.target.hasPerformanceProfileChanged()
        if (service.profiles.includes("performance")) return shell.fail("availability signal did not remove Performance")
        lostAvailability = true
      }
      if (phase === "recovering") {
        // With profiles unknown, invalidating this reply must queue a fresh read.
        lostAvailability = true
        phase = "limit"
        service.profileWatcher.target.hasPerformanceProfileChanged()
        service.probe.write("stale\n")
        return
      }
      waitingForFragment = phase === "limit"
      service.probe.write(phase + "\n")
    }
  }
  Connections {
    target: service.probe.stdout
    function onDataChanged() {
      if (shell.waitingForFragment && service.probe.stdout.data.byteLength > 0) {
        shell.waitingForFragment = false
        service.probe.write("continue\n")
      }
    }
  }
  Connections {
    target: service
    function onProfilesChanged() {
      if (lostAvailability && service.profiles.includes("performance"))
        shell.fail("the older probe restored Performance")
    }
  }
  Component.onCompleted: {
    service.probe.stdinEnabled = true
    loader.active = true
    wait.waitFor(function() { return service.profilesKnown }, 5000, function(ok) {
      if (!ok || !service.profiles.includes("performance")) return fail("missing initial profiles")
      step("stale", function() {
        if (service.profiles.length !== 2 || !service.profilesKnown) return fail("lost the signalled availability")
        lostAvailability = false
        step("oversized", function() {
          if (service.profilesKnown || !service.profilesError) return fail("oversized profile reply was accepted")
          step("recovering", function() {
            if (service.profiles.length !== 2 || service.profilesError) return fail("fresh reply at the byte limit did not recover")
            console.log("FOAMY DONE")
            Qt.quit()
          })
        })
      })
    })
  }
}
"""
    producer = r"""#!/usr/bin/python3
import json, sys
phase = input()
active = json.dumps({"type": "s", "data": "balanced"})
names = ("power-saver", "balanced") if phase == "limit" else ("power-saver", "balanced", "performance")
entries = [{"Profile": {"type": "s", "data": p}} for p in names]
# UTF-8 metadata keeps the character count below the byte cap.
entries[0]["Driver"] = {"type": "s", "data": "ø" * 100}
reply = active + "\n" + json.dumps({"type": "aa{sv}", "data": entries}, ensure_ascii=False)
if phase in ("limit", "oversized"):
    reply += " " * (65536 + int(phase == "oversized") - len(reply.encode()))
wire = reply.encode()
if phase == "limit":
    # Withhold the final UTF-8 byte until Quickshell has received the first fragment.
    cut = wire.index("ø".encode()) + 1
    sys.stdout.buffer.write(wire[:cut])
    sys.stdout.buffer.flush()
    assert input() == "continue"
    wire = wire[cut:]
sys.stdout.buffer.write(wire)
sys.stdout.buffer.flush()
if phase == "oversized":
    # The producer withholds EOF. Overflow must terminate the read immediately.
    sys.stdin.readline()
"""
    r = harness.Run(host, scene, plugin=plugin, fakebin={"busctl": producer})
    return finish(r.run(timeout=25), "foamy-power runtime (probe ordering and byte limit)")


def run_view(host):
    # A dark theme with a dim red, for the error line's contrast check.
    dim_red = kit / "tests/fixtures/themes/dim-red.toml"
    r = harness.Run(host, VIEW, plugin=plugin, prefix=f"foamy-power-view-{host}-", theme=dim_red)
    return finish(r.run(timeout=40), "foamy-power runtime (what the popup shows)")


def finish(r, name, problems=()):
    """Pass only when the scene finished, the checks after it held and no
    real host command was tried."""
    commands = r.host_commands()
    ok = r.ok and not commands and not problems
    if not ok:
        print(r.log)
        for line in commands:
            print("  host command:", line)
        for line in problems:
            print("  FAIL:", line)
    print(f"{name} ({r.host_name}): {'pass' if ok else 'FAIL'}")
    r.cleanup()
    return ok


results = [
    check(host)
    for host in harness.available_hosts(what="power runtime")
    for check in (run, run_failed_start, run_read_errors, run_probe_order, run_view)
]
sys.exit(0 if all(results) else 1)
