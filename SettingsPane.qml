import QtQuick
import "kit"
import "Model.js" as Model
import "Preferences.js" as Preferences
import "kit/FoamyPrefs.js" as Prefs

// Power settings on the foamy settings skeleton: bar percentage options and
// Omarchy's AC/battery default profiles.
FoamySettingsPage {
  id: root

  required property var settings
  property var profiles: []
  property var defaults: ({})

  signal save(string key, var value)
  signal saveDefault(string source, string profile)

  // A failed save leaves `defaults` unchanged, so the dropdown would keep the
  // unsaved pick for its hold time. Only the dropdown whose pick failed shows
  // the saved default again, and not when a newer pick is still on show.
  // No newer pick can come while a default save runs: the panel sets `saving`
  // while a power action runs (PowerService.busy), and both dropdowns are
  // disabled while `saving`. The pickedValue check stays because foamy-kit
  // asks for it (CHANGELOG 0.13.1: saveFailed() takes no value, so after two
  // quick picks a failure of the first must not drop the second), and it
  // costs one comparison.
  function defaultSaveFailed(source, profile) {
    var dropdown = source === "ac" ? acDropdown : source === "battery" ? batteryDropdown : null
    if (dropdown && dropdown.pickedValue === profile)
      dropdown.saveFailed()
  }

  readonly property var profileOptions: profiles.map(function (p) {
    return {
      value: p,
      label: FoamyI18n.t(Model.profileLabel(p))
    }
  })

  FoamySettingsSection {
    width: parent.width
    title: FoamyI18n.t("Bar")
    FoamyToggle {
      id: showPercentageToggle
      width: parent.width
      enabled: !root.saving
      label: FoamyI18n.t("Show percentage in the bar")
      checked: Prefs.value(Preferences.fields, root.settings, "showPercentage")
      onClicked: root.save("showPercentage", !checked)
    }
    FoamyToggle {
      visible: showPercentageToggle.checked
      width: parent.width
      enabled: !root.saving
      label: FoamyI18n.t("Show only when battery is low")
      description: FoamyI18n.t("10% or less while on battery")
      checked: Prefs.value(Preferences.fields, root.settings, "showPercentageWhenLow")
      onClicked: root.save("showPercentageWhenLow", !checked)
    }
  }

  FoamySettingsSection {
    width: parent.width
    title: FoamyI18n.t("Default power profiles")
    description: FoamyI18n.t("A profile selected from the main view lasts until the power source changes.")
    FoamyDropdown {
      id: acDropdown
      objectName: "acDefault"
      width: parent.width
      compact: true
      label: FoamyI18n.t("Plugged in (AC)")
      value: root.defaults.ac === null ? FoamyI18n.t("Unavailable") : root.defaults.ac || ""
      options: root.profileOptions
      enabled: !root.saving && root.profiles.length > 0 && root.defaults.ac !== null
      onChanged: function (value) {
        root.saveDefault("ac", value)
      }
    }
    FoamyDropdown {
      id: batteryDropdown
      objectName: "batteryDefault"
      width: parent.width
      compact: true
      label: FoamyI18n.t("On battery (DC)")
      value: root.defaults.battery === null ? FoamyI18n.t("Unavailable") : root.defaults.battery || ""
      options: root.profileOptions
      enabled: !root.saving && root.profiles.length > 0 && root.defaults.battery !== null
      onChanged: function (value) {
        root.saveDefault("battery", value)
      }
    }
  }
}
