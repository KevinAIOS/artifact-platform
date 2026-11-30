import CoreGraphics
import Foundation
import AppKit

// Paste (and optionally send) text into the newest Claude Desktop "New session" composer.
// Usage: desktop_code_send.swift [--send] <prompt-file>
// Prompt is read from the file so we never touch the user clipboard from Swift.

func fail(_ msg: String, _ code: Int32 = 2) -> Never {
    fputs(msg + "\n", stderr)
    exit(code)
}

var send = false
var existing = false
var path: String?
for arg in CommandLine.arguments.dropFirst() {
    if arg == "--send" { send = true }
    else if arg == "--existing" { existing = true }
    else if path == nil { path = arg }
    else { fail("unexpected argument: \(arg)") }
}
guard let path else { fail("usage: desktop_code_send.swift [--existing] [--send] <prompt-file>") }
guard let data = FileManager.default.contents(atPath: path),
      let prompt = String(data: data, encoding: .utf8),
      !prompt.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
    fail("prompt file is empty or unreadable")
}

let opts = CGWindowListOption(rawValue: 0)
let info = (CGWindowListCopyWindowInfo(opts, kCGNullWindowID) as? [[String: Any]]) ?? []
var candidates: [(id: Int, x: Double, y: Double, w: Double, h: Double, name: String)] = []
for w in info {
    let owner = w["kCGWindowOwnerName"] as? String ?? ""
    if owner != "Claude" { continue }
    let layer = w["kCGWindowLayer"] as? Int ?? -1
    if layer != 0 { continue }
    let name = w["kCGWindowName"] as? String ?? ""
    let wid = w["kCGWindowNumber"] as? Int ?? 0
    let bounds = w["kCGWindowBounds"] as? [String: Any] ?? [:]
    let width = (bounds["Width"] as? NSNumber)?.doubleValue ?? 0
    let height = (bounds["Height"] as? NSNumber)?.doubleValue ?? 0
    let x = (bounds["X"] as? NSNumber)?.doubleValue ?? 0
    let y = (bounds["Y"] as? NSNumber)?.doubleValue ?? 0
    if width < 400 || height < 300 { continue }
    if name == "New session" || name == "Claude" {
        candidates.append((wid, x, y, width, height, name))
    }
}
// Prefer a New session window, newest id first.
// --existing: use the already-open main Claude window, not a leftover floating New session.
let target = candidates
    .sorted { a, b in
        if existing {
            let aMain = a.name == "Claude"
            let bMain = b.name == "Claude"
            if aMain != bMain { return aMain && !bMain }
            let aArea = a.w * a.h
            let bArea = b.w * b.h
            if aArea != bArea { return aArea > bArea }
            return a.id > b.id
        }
        let aNew = a.name == "New session"
        let bNew = b.name == "New session"
        if aNew != bNew { return aNew && !bNew }
        return a.id > b.id
    }
    .first
guard let target else { fail("no Claude Code window found", 3) }

let clickX = target.x + target.w * 0.5
let clickY = target.y + target.h - 70

NSRunningApplication.runningApplications(withBundleIdentifier: "com.anthropic.claudefordesktop").first?.activate(options: [])
Thread.sleep(forTimeInterval: 0.35)

func click(_ x: Double, _ y: Double) {
    let p = CGPoint(x: x, y: y)
    let src = CGEventSource(stateID: .hidSystemState)
    let down = CGEvent(mouseEventSource: src, mouseType: .leftMouseDown, mouseCursorPosition: p, mouseButton: .left)
    let up = CGEvent(mouseEventSource: src, mouseType: .leftMouseUp, mouseCursorPosition: p, mouseButton: .left)
    down?.post(tap: .cghidEventTap)
    up?.post(tap: .cghidEventTap)
}
func key(_ vk: CGKeyCode, flags: CGEventFlags = []) {
    let src = CGEventSource(stateID: .hidSystemState)
    if let down = CGEvent(keyboardEventSource: src, virtualKey: vk, keyDown: true) {
        down.flags = flags
        down.post(tap: .cghidEventTap)
    }
    if let up = CGEvent(keyboardEventSource: src, virtualKey: vk, keyDown: false) {
        up.flags = flags
        up.post(tap: .cghidEventTap)
    }
}

// Escape closes the environment menu / banners focus.
key(53)
Thread.sleep(forTimeInterval: 0.12)
click(clickX, clickY)
Thread.sleep(forTimeInterval: 0.25)

// Copy prompt to clipboard just for the paste, then restore.
let pb = NSPasteboard.general
let previous = pb.pasteboardItems?.compactMap { item -> [NSPasteboard.PasteboardType: Data]? in
    var bag: [NSPasteboard.PasteboardType: Data] = [:]
    for t in item.types {
        if let d = item.data(forType: t) { bag[t] = d }
    }
    return bag.isEmpty ? nil : bag
}
pb.clearContents()
pb.setString(prompt, forType: .string)
Thread.sleep(forTimeInterval: 0.05)
key(0, flags: .maskCommand) // A — replace anything already in the box
Thread.sleep(forTimeInterval: 0.08)
key(9, flags: .maskCommand) // V
Thread.sleep(forTimeInterval: 0.2)
if send {
    key(36) // Return
    Thread.sleep(forTimeInterval: 0.05)
}

// Restore previous clipboard
pb.clearContents()
if let previous, !previous.isEmpty {
    for bag in previous {
        let item = NSPasteboardItem()
        for (t, d) in bag { item.setData(d, forType: t) }
        pb.writeObjects([item])
    }
}

print("ok window=\(target.id) name=\(target.name) send=\(send) existing=\(existing)")
