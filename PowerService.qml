pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Services.UPower
import "kit"
import "Model.js" as Model
import "kit/FoamyNative.js" as FoamyNative

// Power state for every bar instance (one per monitor on 4.5), read in
// process like Omarchy 4.5's battery service:
//   battery   UPower display device + batteries (signals, no polling); charge
//             limit and cycle count from sysfs, re-read when a panel opens
//   profiles  PowerProfiles change signals, plus one `busctl` read at start,
//             when a panel opens, after an action, on a power-source change
//             and on Retry (the daemon may have been down when the shell
//             started)
//   defaults  Omarchy's ac/battery state files, watched
// Actions run the native helper (bin/<arch>/foamy-power-helper), once, from here.
QtObject {
  id: root

  // Live while at least one bar panel is loaded; an open popup raises demand.
  readonly property bool hasMembers: FoamyShared.memberCount("power") > 0
  readonly property bool demanded: FoamyShared.demandCount("power") > 0

  property var onBatteryOverride: null
  readonly property string source: (onBatteryOverride !== null ? onBatteryOverride === true : UPower.onBattery) ? "battery" : "ac"
  property var display: UPower.displayDevice
  readonly property bool batteryPresent: !!(display && display.isPresent && display.type === UPowerDeviceType.Battery)
  readonly property real fraction: batteryPresent && typeof display.percentage === "number" && isFinite(display.percentage) ? Math.max(0, Math.min(1, display.percentage)) : 0
  readonly property bool ready: !display || display.ready !== false

  property var deviceList: UPower.devices ? UPower.devices.values : []
  // Present power-supply batteries (the display device aggregates them).
  readonly property var packs: {
    if (!hasMembers)
      return []
    var list = deviceList || []
    return list.filter(function (d) {
      return d && d.type === UPowerDeviceType.Battery && d.powerSupply && d.isPresent
    })
  }
  property var packFacts: []

  readonly property var battery: Model.normalizeBattery(batteryPresent ? {
    present: true,
    isBattery: true,
    percentage: display.percentage * 100,
    state: display.state,
    capacity: display.energyCapacity,
    rate: display.changeRate,
    timeToEmpty: display.timeToEmpty,
    timeToFull: display.timeToFull
  } : null, packFacts, source)

  property var profiles: []
  property string active: ""
  property bool profilesKnown: false
  property string profilesError: ""
  property bool probePending: false
  property bool probeInFlight: false
  property int profileSignals: 0
  property int probeSignals: 0

  readonly property string stateDir: {
    var override = Quickshell.env("OMARCHY_POWERPROFILES_STATE_DIR")
    if (override)
      return override
    var state = Quickshell.env("XDG_STATE_HOME") || (Quickshell.env("HOME") + "/.local/state")
    return state + "/omarchy/powerprofiles"
  }
  readonly property var defaults: profiles.length ? {
    ac: acFile.loadedText === null ? null : Model.effectiveDefault(acFile.loadedText, "ac", profiles),
    battery: batteryFile.loadedText === null ? null : Model.effectiveDefault(batteryFile.loadedText, "battery", profiles)
  } : ({})

  property string actionError: ""
  property bool actionInFlight: false
  readonly property bool busy: actionProcess.running
  readonly property string pluginDir: FoamyNative.localPath(Qt.resolvedUrl("."))

  function profileName(profile) {
    if (profile === PowerProfile.PowerSaver)
      return "power-saver"
    if (profile === PowerProfile.Performance)
      return "performance"
    return "balanced"
  }

  function refreshProfiles() {
    if (!hasMembers)
      return
    // A read already running (or still exiting after cancel) may predate this refresh.
    if (probe.running) {
      probePending = true
      return
    }
    probePending = false
    probeSignals = profileSignals
    probeInFlight = true
    probe.running = true
  }

  // Each probe run ends here once: through exited() on any exit, or through
  // running -> false alone when busctl couldn't start (Quickshell emits no
  // exited() then), so a failed start reads as unavailable, not as no data.
  // Cancelled probes on unload end with probeInFlight cleared and report nothing.
  function finishProbe(text) {
    if (probeInFlight) {
      probeInFlight = false
      if (hasMembers)
        applyProbe(text)
    }
    if (probePending && hasMembers && !probe.running) {
      probePending = false
      Qt.callLater(refreshProfiles)
    }
  }

  function applyProbe(text) {
    try {
      var parsed = Model.parseProfiles(text)
      profiles = parsed.profiles
      // A change signal that arrived during the read is newer than its reply.
      if (probeSignals === profileSignals)
        active = parsed.active
      profilesKnown = true
      profilesError = ""
    } catch (error) {
      profilesKnown = false
      profiles = []
      active = ""
      profilesError = "Power profiles are unavailable. Check power-profiles-daemon."
    }
  }

  // Re-read the defaults and every battery's sysfs facts; packFacts is
  // published by collectFacts() once the reloads have completed.
  function reloadFacts() {
    if (!hasMembers)
      return
    acFile.reload()
    batteryFile.reload()
    for (var i = 0; i < factReaders.count; i++) {
      var reader = factReaders.objectAt(i)
      if (reader)
        reader.reload()
    }
  }

  function collectFacts() {
    var facts = []
    for (var i = 0; i < factReaders.count; i++) {
      var reader = factReaders.objectAt(i)
      if (reader)
        facts.push({
          threshold: reader.threshold,
          cycles: reader.cycles
        })
    }
    packFacts = facts
  }

  function refresh() {
    actionError = ""
    reloadFacts()
    refreshProfiles()
  }

  function setProfile(profile) {
    runAction(["set", profile])
  }
  function setDefault(source, profile) {
    runAction(["default", source, profile])
  }

  // Release the pending pick when the helper could not confirm it on disk.
  signal defaultFailed(string source, string profile)
  property var actionArgs: []

  function runAction(args) {
    if (actionProcess.running)
      return
    actionError = ""
    actionArgs = args
    actionProcess.command = ["timeout", "--kill-after=1s", "30s"].concat(FoamyNative.command(pluginDir, "foamy-power-helper", args))
    actionInFlight = true
    actionProcess.running = true
  }

  function failAction(message, visibleOnDisk) {
    actionError = message
    if (actionArgs[0] === "default" && !visibleOnDisk)
      defaultFailed(actionArgs[1], actionArgs[2])
  }
  // Each action ends here once, like finishProbe: a wrapper that couldn't
  // start emits no exited(), only running -> false, and must still fail.
  function finishAction(code, text) {
    if (!actionInFlight)
      return
    actionInFlight = false
    if (FoamyNative.unavailable(code)) {
      // No helper for this CPU (or not executable): say so; actions only run on request, never retried.
      failAction(FoamyNative.UNAVAILABLE_TEXT, false)
      return
    }
    var failure = ""
    var visibleOnDisk = false
    try {
      var response = JSON.parse(text)
      if (code !== 0 || response.ok !== true) {
        failure = response.error && typeof response.error.message === "string" ? response.error.message : "Power action failed. Try again."
        visibleOnDisk = !!response.error && (response.error.code === "DEFAULT_SAVED_APPLY_FAILED" || response.error.code === "DEFAULT_DURABILITY_UNCONFIRMED")
      }
    } catch (error) {
      failure = "Power action failed. Try again."
    }
    if (failure !== "")
      failAction(failure, visibleOnDisk)
    if (hasMembers) {
      acFile.reload()
      batteryFile.reload()
      Qt.callLater(refreshProfiles)
    }
  }

  property bool _completed: false
  property bool _active: false

  function syncMembers() {
    if (!_completed || hasMembers === _active)
      return
    _active = hasMembers
    if (_active) {
      reloadFacts()
      refreshProfiles()
      return
    }
    transition.stop()
    probePending = false
    probeInFlight = false
    probe.running = false
  }

  onHasMembersChanged: syncMembers()
  onDemandedChanged: if (demanded && hasMembers)
    refresh()
  onSourceChanged: if (_completed && hasMembers)
    transition.restart()
  onPacksChanged: Qt.callLater(collectFacts)
  Component.onCompleted: {
    _completed = true
    syncMembers()
  }

  // busctl has its own D-Bus deadline. Stop it as soon as its reply exceeds 64 KiB.
  property Process probe: Process {
    command: ["busctl", "--json=short", "get-property", "net.hadess.PowerProfiles", "/net/hadess/PowerProfiles", "net.hadess.PowerProfiles", "ActiveProfile", "Profiles"]
    stdout: StdioCollector {
      id: probeOutput
      // Inspect raw pipe bytes on each read. Decode only the complete, accepted reply.
      waitForEnd: false
      readonly property int byteLimit: 65536
      onDataChanged: if (data.byteLength > byteLimit && root.probe.running)
        root.probe.signal(9)
    }
    onExited: function (code) {
      root.finishProbe(code === 0 && probeOutput.data.byteLength <= probeOutput.byteLimit ? probeOutput.text : "")
    }
    onRunningChanged: if (!running)
      root.finishProbe("")
  }

  property Process actionProcess: Process {
    stdout: StdioCollector {
      id: actionOutput
      waitForEnd: true
    }
    onExited: function (code) {
      root.finishAction(code, actionOutput.text)
    }
    onRunningChanged: if (!running)
      root.finishAction(-1, "")
  }

  property Connections profileWatcher: Connections {
    target: PowerProfiles
    enabled: root.hasMembers
    function onProfileChanged() {
      root.profileSignals++
      root.active = root.profileName(PowerProfiles.profile)
      if (!root.profilesKnown)
        root.refreshProfiles()
    }
    function onHasPerformanceProfileChanged() {
      // A probe started before this signal can no longer publish either success or failure.
      root.probeInFlight = false
      if (root.profilesKnown)
        root.profiles = Model.availableProfiles(PowerProfiles.hasPerformanceProfile)
      if (!root.profilesKnown || !root.profiles.includes(root.active))
        root.refreshProfiles()
    }
  }

  // Let Omarchy's battery service finish restoring the source default first.
  property Timer transition: Timer {
    interval: 650
    onTriggered: {
      if (!root.hasMembers)
        return
      root.refreshProfiles()
      root.reloadFacts()
    }
  }

  component DefaultFile: FileView {
    property var loadedText: null
    watchChanges: !!path
    printErrors: false
    onPathChanged: loadedText = null
    onLoaded: loadedText = text()
    onLoadFailed: function (error) {
      loadedText = path && error === FileViewError.FileNotFound ? "" : null
    }
    onFileChanged: if (path)
      reload()
  }

  property DefaultFile acFile: DefaultFile {
    path: root.hasMembers ? root.stateDir + "/ac" : ""
  }
  property DefaultFile batteryFile: DefaultFile {
    path: root.hasMembers ? root.stateDir + "/battery" : ""
  }

  // Charge limit and cycle count per battery (see BatteryFacts): each
  // reader publishes when its files finish loading.
  property Instantiator factReaders: Instantiator {
    active: root.hasMembers
    model: root.packs
    delegate: BatteryFacts {
      required property var modelData
      supply: modelData.nativePath
      onUpdated: Qt.callLater(root.collectFacts)
    }
  }
}
