import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Wayland

Item {
  id: root

  property var shell: null
  property var manifest: null

  readonly property string pluginId: "io.github.nekrasovp.firec"
  readonly property string pluginDir: Quickshell.env("HOME") + "/.config/omarchy/plugins/" + pluginId
  readonly property string bridgePath: pluginDir + "/contrib/omarchy/firec_bridge.py"
  readonly property string fireBinary: Quickshell.env("FIREC_BIN") || "fire"
  readonly property int columns: 96
  readonly property int rows: 28
  readonly property int frameRate: 10
  readonly property int rendererFrameTimeout: 5

  property bool active: false
  property bool starting: false
  property bool inputArmed: false
  property bool stopping: false
  property var frame: null
  property int frameRevision: 0
  property int malformedLines: 0
  property string lastError: ""
  property string lastStopReason: ""

  function logEvent(event) {
    console.log("firec screensaver " + new Date().toISOString() + " " + event)
  }

  function start() {
    if (root.active || root.starting || bridge.running) return "already running"
    root.lastError = ""
    root.lastStopReason = ""
    root.frame = null
    root.frameRevision = 0
    root.malformedLines = 0
    root.stopping = false
    root.inputArmed = false
    root.active = false
    root.starting = true
    bridge.running = true
    root.logEvent("manual preview starting")
    return "starting"
  }

  function stop(reason) {
    if (!root.active && !root.starting && !bridge.running) return "not running"
    root.lastStopReason = String(reason || "requested")
    root.stopping = true
    root.inputArmed = false
    inputArmTimer.stop()
    root.active = false
    root.starting = false
    if (bridge.running) bridge.running = false
    root.logEvent("stopped: " + root.lastStopReason)
    return "stopped"
  }

  function acceptLine(line) {
    var text = String(line || "")
    if (!text || text.length > 524288) {
      root.malformedLines += 1
      if (root.malformedLines >= 3) {
        root.lastError = "bridge protocol violation"
        root.stop("protocol-error")
      }
      return
    }
    var message
    try {
      message = JSON.parse(text)
    } catch (error) {
      root.malformedLines += 1
      if (root.malformedLines >= 3) {
        root.lastError = "bridge emitted malformed JSON"
        root.stop("protocol-error")
      }
      return
    }
    if (!message || message.v !== 1) return
    if (message.type === "ready") {
      if (!root.starting || !bridge.running) return
      root.starting = false
      root.active = true
      inputArmTimer.restart()
      root.logEvent("manual preview started")
      return
    }
    if (message.type !== "frame" || !root.active) return
    if (message.cols !== root.columns || message.rows !== root.rows || !Array.isArray(message.data)) {
      root.malformedLines += 1
      return
    }
    root.frame = message
    root.frameRevision += 1
  }

  function statusJson() {
    return JSON.stringify({
      mode: "manual-preview",
      active: root.active,
      starting: root.starting,
      bridgeRunning: bridge.running,
      inputArmed: root.inputArmed,
      frameRevision: root.frameRevision,
      malformedLines: root.malformedLines,
      lastError: root.lastError,
      lastStopReason: root.lastStopReason,
      binary: root.fireBinary
    })
  }

  Timer {
    id: inputArmTimer
    interval: 500
    repeat: false
    onTriggered: if (root.active) root.inputArmed = true
  }

  Process {
    id: bridge
    command: [
      "/usr/bin/python3",
      root.bridgePath,
      "--binary", root.fireBinary,
      "--columns", String(root.columns),
      "--rows", String(root.rows),
      "--fps", String(root.frameRate),
      "--frame-timeout", String(root.rendererFrameTimeout)
    ]
    environment: ({ PYTHONDONTWRITEBYTECODE: "1" })
    stdout: SplitParser {
      onRead: function(line) { root.acceptLine(line) }
    }
    stderr: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        var error = String(text || "").trim()
        if (error) root.lastError = error.split("\n").pop()
      }
    }
    onExited: function(exitCode, exitStatus) {
      var expected = root.stopping || (!root.active && !root.starting)
      if (!expected) {
        root.lastError = root.lastError || ("bridge exited unexpectedly: " + exitCode + "/" + exitStatus)
        root.active = false
        root.starting = false
        root.inputArmed = false
        inputArmTimer.stop()
      }
      root.stopping = false
      root.logEvent("bridge exited: " + exitCode + "/" + exitStatus)
    }
  }

  Variants {
    model: root.active ? Quickshell.screens : []

    PanelWindow {
      id: panel
      required property var modelData

      screen: modelData
      visible: true
      color: "#000000"
      anchors { top: true; bottom: true; left: true; right: true }
      exclusionMode: ExclusionMode.Ignore
      WlrLayershell.layer: WlrLayer.Overlay
      WlrLayershell.keyboardFocus: WlrKeyboardFocus.Exclusive
      WlrLayershell.namespace: "org.firec.screensaver"

      readonly property real characterAspect: 0.58
      readonly property real cellHeight: Math.max(1, Math.min(
        height / root.rows,
        width / (root.columns * characterAspect)
      ))
      readonly property real cellWidth: cellHeight * characterAspect
      readonly property real gridWidth: cellWidth * root.columns
      readonly property real gridHeight: cellHeight * root.rows
      readonly property real gridX: (width - gridWidth) / 2
      readonly property real gridY: (height - gridHeight) / 2

      Component.onCompleted: {
        if ("cursorShape" in WlrLayershell) WlrLayershell.cursorShape = Qt.BlankCursor
        Qt.callLater(function() {
          if (root.active) inputCatcher.forceActiveFocus()
        })
      }

      Canvas {
        id: canvas
        anchors.fill: parent
        renderStrategy: Canvas.Cooperative

        function paintFrame() {
          var ctx = getContext("2d")
          ctx.reset()
          ctx.fillStyle = "#000000"
          ctx.fillRect(0, 0, width, height)
          var snapshot = root.frame
          if (!snapshot || !Array.isArray(snapshot.data)) return

          ctx.textBaseline = "top"
          ctx.font = Math.max(1, Math.floor(panel.cellHeight * 0.94)) + "px monospace"
          for (var row = 0; row < Math.min(root.rows, snapshot.data.length); row++) {
            var runs = snapshot.data[row]
            if (!Array.isArray(runs)) continue
            var column = 0
            for (var runIndex = 0; runIndex < runs.length && column < root.columns; runIndex++) {
              var run = runs[runIndex] || {}
              var text = String(run.t || "")
              if (text.length > root.columns - column) text = text.slice(0, root.columns - column)
              if (run.b && run.b !== "#000000") {
                ctx.fillStyle = String(run.b)
                ctx.fillRect(
                  panel.gridX + column * panel.cellWidth,
                  panel.gridY + row * panel.cellHeight,
                  text.length * panel.cellWidth,
                  panel.cellHeight
                )
              }
              ctx.fillStyle = String(run.f || "#ffffff")
              for (var offset = 0; offset < text.length; offset++) {
                var character = text.charAt(offset)
                if (character !== " ") {
                  ctx.fillText(
                    character,
                    panel.gridX + (column + offset) * panel.cellWidth,
                    panel.gridY + row * panel.cellHeight
                  )
                }
              }
              column += text.length
            }
          }
        }

        onPaint: paintFrame()

        Connections {
          target: root
          function onFrameChanged() { canvas.requestPaint() }
        }

        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
      }

      FocusScope {
        id: inputCatcher
        anchors.fill: parent
        focus: true
        Keys.onPressed: function(event) {
          event.accepted = true
          if (root.inputArmed) root.stop("keyboard")
        }

        MouseArea {
          anchors.fill: parent
          acceptedButtons: Qt.AllButtons
          hoverEnabled: true
          cursorShape: Qt.BlankCursor
          onPressed: function(mouse) {
            mouse.accepted = true
            if (root.inputArmed) root.stop("pointer-button")
          }
          onPositionChanged: function(mouse) {
            if (root.inputArmed) root.stop("pointer-motion")
          }
          onWheel: function(wheel) {
            wheel.accepted = true
            if (root.inputArmed) root.stop("pointer-wheel")
          }
        }
      }
    }
  }

  ShellIpc {
    target: "firec"

    function start(): string {
      return root.start()
    }

    function stop(): string {
      return root.stop("ipc")
    }

    function status(): string {
      return root.statusJson()
    }
  }

  Component.onDestruction: {
    inputArmTimer.stop()
    root.starting = false
    if (bridge.running) bridge.running = false
  }
}
