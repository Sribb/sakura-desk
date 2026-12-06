// sakura-ask: a notification-style card in the top-right corner that can answer Claude.
//
// Simple mode (prints the label of the button clicked, or "timeout" / "closed"):
//   sakura-ask --title "Claude · euphoria" --subtitle "Wants to run a command" \
//              --body "npm run build" --buttons "Allow,Deny,Open chat" --timeout 120
//
// Spec mode (prints one JSON line): sakura-ask --spec FILE
//   {"title", "subtitle", "body", "mono": bool, "timeout": s, "sound",
//    "buttons": [{"id", "label", "primary": bool, "text": bool}],   text: also send the typed text
//    "input": {"placeholder"},                                       a text box above the buttons
//    "questions": [{"question", "header", "multi": bool, "options": [{"label", "description"}]}],
//    "other": bool}                                                  questions get an "other…" box
//   -> {"action": ID, "text": "...", "answers": {question: answer}}   or {"action": "timeout"}
//   Questions are asked one at a time; answering the last one prints {"action": "answers", ...}.
//
// It never steals focus from the app you're in (non-activating panel). Clicking a text box lets
// you type into the card without bringing any app forward. Several cards stack downward; each
// claims a slot file in $TMPDIR/sakura-ask-slots. The countdown pauses while the pointer is on it.

import AppKit

struct Btn { var id: String; var label: String; var primary = false; var text = false }
struct Opt { var label: String; var description = "" }
struct Question { var question: String; var header = ""; var multi = false; var options: [Opt] = [] }

struct Spec {
    var title = "Claude"
    var subtitle = ""
    var body = ""
    var mono = true
    var timeout: Double = 10
    var sound = "Glass"
    var buttons: [Btn] = []
    var input: String? = nil
    var questions: [Question] = []
    var other = false
    var json = false
}

func parse() -> Spec {
    var s = Spec()
    var a = Array(CommandLine.arguments.dropFirst())
    while !a.isEmpty {
        let k = a.removeFirst()
        guard !a.isEmpty else { break }
        let v = a.removeFirst()
        switch k {
        case "--title": s.title = v
        case "--subtitle": s.subtitle = v
        case "--body": s.body = v
        case "--buttons":
            s.buttons = v.split(separator: ",").map { String($0).trimmingCharacters(in: .whitespaces) }
                .filter { !$0.isEmpty }.enumerated().map { Btn(id: $1, label: $1, primary: $0 == 0) }
        case "--timeout": s.timeout = Double(v) ?? 120
        case "--sound": s.sound = v
        case "--spec": s = loadSpec(v)
        default: break
        }
    }
    if s.buttons.isEmpty && s.questions.isEmpty { s.buttons = [Btn(id: "OK", label: "OK", primary: true)] }
    return s
}

func loadSpec(_ path: String) -> Spec {
    var s = Spec()
    s.json = true
    guard let data = FileManager.default.contents(atPath: path),
          let j = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return s }
    s.title = j["title"] as? String ?? s.title
    s.subtitle = j["subtitle"] as? String ?? ""
    s.body = j["body"] as? String ?? ""
    s.mono = j["mono"] as? Bool ?? true
    s.timeout = (j["timeout"] as? NSNumber)?.doubleValue ?? 120
    s.sound = j["sound"] as? String ?? s.sound
    s.other = j["other"] as? Bool ?? false
    if let inp = j["input"] as? [String: Any] { s.input = inp["placeholder"] as? String ?? "" }
    for b in j["buttons"] as? [[String: Any]] ?? [] {
        let label = b["label"] as? String ?? "OK"
        s.buttons.append(Btn(id: b["id"] as? String ?? label, label: label,
                             primary: b["primary"] as? Bool ?? false, text: b["text"] as? Bool ?? false))
    }
    for q in j["questions"] as? [[String: Any]] ?? [] {
        var item = Question(question: q["question"] as? String ?? "", header: q["header"] as? String ?? "",
                            multi: q["multi"] as? Bool ?? false)
        for o in q["options"] as? [[String: Any]] ?? [] {
            item.options.append(Opt(label: o["label"] as? String ?? "", description: o["description"] as? String ?? ""))
        }
        s.questions.append(item)
    }
    return s
}

// Slots so several prompts stack instead of covering each other.
let slotDir = (NSTemporaryDirectory() as NSString).appendingPathComponent("sakura-ask-slots")
func claimSlot() -> (Int, String) {
    try? FileManager.default.createDirectory(atPath: slotDir, withIntermediateDirectories: true)
    for i in 0..<6 {
        let p = (slotDir as NSString).appendingPathComponent("\(i)")
        if let pidStr = try? String(contentsOfFile: p, encoding: .utf8),
           let pid = Int32(pidStr.trimmingCharacters(in: .whitespacesAndNewlines)), kill(pid, 0) == 0 {
            continue
        }
        try? "\(getpid())".write(toFile: p, atomically: true, encoding: .utf8)
        return (i, p)
    }
    return (0, "")
}

final class KeyPanel: NSPanel {
    override var canBecomeKey: Bool { true }      // so its text boxes take typing (still never activates the app)
}

final class HoverView: NSVisualEffectView {
    var onHover: ((Bool) -> Void)?
    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        trackingAreas.forEach(removeTrackingArea)
        addTrackingArea(NSTrackingArea(rect: bounds, options: [.mouseEnteredAndExited, .activeAlways, .inVisibleRect], owner: self))
    }
    override func mouseEntered(with e: NSEvent) { onHover?(true) }
    override func mouseExited(with e: NSEvent) { onHover?(false) }
}

let sakura = NSColor(calibratedRed: 0.96, green: 0.62, blue: 0.75, alpha: 1)
let soft = NSColor(white: 0.86, alpha: 1)
let faint = NSColor(white: 0.62, alpha: 1)
let width: CGFloat = 400

final class Card: NSObject, NSApplicationDelegate, NSTextFieldDelegate {
    let s: Spec
    var left: Double = 0
    var paused = false
    var typing = false
    var touched = false                          // once the pointer has been on it, it stays until answered
    var panel: KeyPanel!
    var blur: HoverView!
    var slot = 0
    var slotPath = ""
    var done = false
    var qi = 0                                   // which question is showing
    var answers: [String: String] = [:]
    var picked: Set<String> = []                 // multi-select ticks for the current question
    var textBox: NSTextField?
    var otherBox: NSTextField?
    var timerLabel: NSTextField?

    init(_ s: Spec) { self.s = s }

    func emit(_ obj: [String: Any]) {
        if done { return }
        done = true
        if s.json {
            if let d = try? JSONSerialization.data(withJSONObject: obj), let line = String(data: d, encoding: .utf8) { print(line) }
        } else {
            print(obj["action"] as? String ?? "closed")
        }
        fflush(stdout)
        if !slotPath.isEmpty { try? FileManager.default.removeItem(atPath: slotPath) }
        NSAnimationContext.runAnimationGroup({ ctx in
            ctx.duration = 0.18
            panel.animator().alphaValue = 0
        }, completionHandler: { exit(0) })
    }

    // ---- actions ----
    @objc func button(_ b: NSButton) {
        guard let btn = s.buttons.first(where: { $0.id == b.identifier?.rawValue }) else { return }
        var out: [String: Any] = ["action": btn.id]
        if btn.text, let t = textBox?.stringValue.trimmingCharacters(in: .whitespacesAndNewlines), !t.isEmpty { out["text"] = t }
        if btn.label != btn.id && !s.json { out["action"] = btn.label }
        emit(out)
    }

    @objc func option(_ b: NSButton) {
        let label = b.identifier?.rawValue ?? b.title
        let q = s.questions[qi]
        if q.multi {
            if b.state == .on { picked.insert(label) } else { picked.remove(label) }
            return
        }
        answer(label)
    }

    @objc func nextMulti(_ b: NSButton) {
        let q = s.questions[qi]
        var chosen = q.options.map { $0.label }.filter { picked.contains($0) }
        if let o = otherBox?.stringValue.trimmingCharacters(in: .whitespacesAndNewlines), !o.isEmpty { chosen.append(o) }
        guard !chosen.isEmpty else { NSSound.beep(); return }
        answer(chosen.joined(separator: ", "))
    }

    @objc func useOther(_ sender: Any) {
        guard let o = otherBox?.stringValue.trimmingCharacters(in: .whitespacesAndNewlines), !o.isEmpty else { NSSound.beep(); return }
        if s.questions[qi].multi { nextMulti(NSButton()) } else { answer(o) }
    }

    func answer(_ a: String) {
        answers[s.questions[qi].question] = a
        qi += 1
        picked = []
        if qi >= s.questions.count { emit(["action": "answers", "answers": answers]) } else { build() }
    }

    // Enter in a text box: "other…" answers, the main box presses the first button that sends text.
    func control(_ control: NSControl, textView: NSTextView, doCommandBy sel: Selector) -> Bool {
        guard sel == #selector(NSResponder.insertNewline(_:)) else { return false }
        if control === otherBox { useOther(control); return true }
        if let btn = s.buttons.first(where: { $0.text }), let b = findButton(btn.id) { button(b); return true }
        return false
    }

    func controlTextDidBeginEditing(_ n: Notification) { typing = true }

    func findButton(_ id: String) -> NSButton? {
        func walk(_ v: NSView) -> NSButton? {
            if let b = v as? NSButton, b.identifier?.rawValue == id, b.action == #selector(button(_:)) { return b }
            for c in v.subviews { if let f = walk(c) { return f } }
            return nil
        }
        return walk(blur)
    }

    // ---- layout ----
    func label(_ text: String, size: CGFloat, weight: NSFont.Weight, color: NSColor, lines: Int) -> NSTextField {
        let t = NSTextField(wrappingLabelWithString: text)
        t.font = .systemFont(ofSize: size, weight: weight)
        t.textColor = color
        t.maximumNumberOfLines = lines
        t.lineBreakMode = .byTruncatingTail
        t.isSelectable = false
        t.preferredMaxLayoutWidth = width - 32
        return t
    }

    func full(_ v: NSView, in stack: NSStackView) {
        stack.addArrangedSubview(v)
        v.widthAnchor.constraint(equalTo: stack.widthAnchor, constant: -32).isActive = true
    }

    func bodyView(_ text: String) -> NSView {
        let lines = text.split(separator: "\n", omittingEmptySubsequences: false).count
        if lines <= 6 && text.count <= 420 {
            let b = label(text, size: 12, weight: .regular, color: soft, lines: 8)
            if s.mono { b.font = .monospacedSystemFont(ofSize: 11.5, weight: .regular) }
            return b
        }
        // long text (a plan, a big diff): a scrollable box, so the card stays a card
        let tv = NSTextView()
        tv.string = text
        tv.isEditable = false
        tv.isSelectable = true
        tv.drawsBackground = false
        tv.textColor = soft
        tv.font = s.mono ? .monospacedSystemFont(ofSize: 11.5, weight: .regular) : .systemFont(ofSize: 12)
        tv.textContainerInset = NSSize(width: 0, height: 2)
        tv.isVerticallyResizable = true
        tv.autoresizingMask = [.width]
        tv.textContainer?.widthTracksTextView = true
        let sv = NSScrollView()
        sv.documentView = tv
        sv.hasVerticalScroller = true
        sv.drawsBackground = false
        sv.borderType = .noBorder
        sv.heightAnchor.constraint(equalToConstant: 220).isActive = true
        return sv
    }

    func textField(_ placeholder: String) -> NSTextField {
        let f = NSTextField()
        f.placeholderString = placeholder
        f.font = .systemFont(ofSize: 12.5)
        f.bezelStyle = .roundedBezel
        f.focusRingType = .none
        f.delegate = self
        return f
    }

    func build() {
        let stack = NSStackView()
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 6
        stack.edgeInsets = NSEdgeInsets(top: 14, left: 16, bottom: 14, right: 16)

        let head = NSStackView()
        head.orientation = .horizontal
        head.addArrangedSubview(label("🌸  " + s.title, size: 13, weight: .semibold, color: .white, lines: 1))
        let tl = label("", size: 11, weight: .regular, color: faint, lines: 1)
        tl.setContentHuggingPriority(.required, for: .horizontal)
        timerLabel = tl
        head.addArrangedSubview(NSView())
        head.addArrangedSubview(tl)
        full(head, in: stack)
        if !s.subtitle.isEmpty { stack.addArrangedSubview(label(s.subtitle, size: 12.5, weight: .medium, color: sakura, lines: 3)) }

        textBox = nil
        otherBox = nil
        if qi < s.questions.count {
            let q = s.questions[qi]
            var top = q.header.isEmpty ? "" : q.header.uppercased()
            if s.questions.count > 1 { top += (top.isEmpty ? "" : "  ·  ") + "\(qi + 1) of \(s.questions.count)" }
            if !top.isEmpty { stack.addArrangedSubview(label(top, size: 10.5, weight: .bold, color: faint, lines: 1)) }
            full(label(q.question, size: 13, weight: .medium, color: .white, lines: 4), in: stack)
            if q.multi { stack.addArrangedSubview(label("pick any, then Submit", size: 11, weight: .regular, color: faint, lines: 1)) }
            for o in q.options {
                let b: NSButton
                if q.multi {
                    b = NSButton(checkboxWithTitle: o.label, target: self, action: #selector(option(_:)))
                    b.state = picked.contains(o.label) ? .on : .off
                } else {
                    b = NSButton(title: o.label, target: self, action: #selector(option(_:)))
                    b.bezelStyle = .rounded
                    b.alignment = .left
                }
                b.identifier = NSUserInterfaceItemIdentifier(o.label)
                full(b, in: stack)
                if !o.description.isEmpty {
                    let d = label(o.description, size: 11, weight: .regular, color: faint, lines: 3)
                    full(d, in: stack)
                    stack.setCustomSpacing(8, after: d)
                }
            }
            if s.other {
                let row = NSStackView()
                row.orientation = .horizontal
                row.spacing = 6
                let f = textField("Other… type your own answer")
                otherBox = f
                row.addArrangedSubview(f)
                let go = NSButton(title: q.multi ? "Add" : "Send", target: self, action: #selector(useOther(_:)))
                go.bezelStyle = .rounded
                go.setContentHuggingPriority(.required, for: .horizontal)
                row.addArrangedSubview(go)
                full(row, in: stack)
            }
            if q.multi {
                let sub = NSButton(title: qi + 1 < s.questions.count ? "Next" : "Submit", target: self, action: #selector(nextMulti(_:)))
                sub.bezelStyle = .rounded
                sub.bezelColor = sakura
                stack.addArrangedSubview(sub)
            }
        } else if !s.body.isEmpty {
            full(bodyView(s.body), in: stack)
        }
        if qi >= s.questions.count, let ph = s.input {
            let f = textField(ph)
            textBox = f
            full(f, in: stack)
        }

        let row = NSStackView()
        row.orientation = .horizontal
        row.spacing = 8
        for btn in s.buttons {
            let b = NSButton(title: btn.label, target: self, action: #selector(button(_:)))
            b.identifier = NSUserInterfaceItemIdentifier(btn.id)
            b.bezelStyle = .rounded
            if btn.primary { b.bezelColor = sakura }
            row.addArrangedSubview(b)
        }
        if !s.buttons.isEmpty {
            if let last = stack.arrangedSubviews.last { stack.setCustomSpacing(10, after: last) }
            stack.addArrangedSubview(row)
        }

        blur.subviews.forEach { $0.removeFromSuperview() }
        stack.translatesAutoresizingMaskIntoConstraints = false
        blur.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: blur.leadingAnchor),
            stack.trailingAnchor.constraint(equalTo: blur.trailingAnchor),
            stack.topAnchor.constraint(equalTo: blur.topAnchor),
            stack.bottomAnchor.constraint(equalTo: blur.bottomAnchor),
            stack.widthAnchor.constraint(equalToConstant: width),
        ])
        stack.layoutSubtreeIfNeeded()
        place(stack.fittingSize)
    }

    func place(_ size: NSSize) {
        let screen = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
        let h = min(size.height, screen.height - 24)
        let top = screen.maxY - 12 - CGFloat(slot) * 40           // stacked cards peek out under each other
        panel.setFrame(NSRect(x: screen.maxX - size.width - 12, y: top - h, width: size.width, height: h), display: true)
    }

    func applicationDidFinishLaunching(_ n: Notification) {
        let (sl, path) = claimSlot()
        slot = sl
        slotPath = path

        blur = HoverView()
        blur.onHover = { [weak self] h in
            self?.paused = h
            if h, let self, !self.touched { self.touched = true; self.timerLabel?.stringValue = "stays until you answer" }
        }
        blur.material = .hudWindow
        blur.blendingMode = .behindWindow
        blur.state = .active
        blur.wantsLayer = true
        blur.layer?.cornerRadius = 14
        blur.layer?.masksToBounds = true
        blur.layer?.borderWidth = 1
        blur.layer?.borderColor = sakura.withAlphaComponent(0.45).cgColor

        panel = KeyPanel(contentRect: NSRect(x: 0, y: 0, width: width, height: 120),
                         styleMask: [.nonactivatingPanel, .borderless], backing: .buffered, defer: false)
        panel.isFloatingPanel = true
        panel.level = .statusBar
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        panel.backgroundColor = .clear
        panel.isOpaque = false
        panel.hasShadow = true
        panel.hidesOnDeactivate = false
        panel.becomesKeyOnlyIfNeeded = true                       // key only when a text box is clicked
        panel.contentView = blur
        build()

        panel.alphaValue = 0
        panel.orderFrontRegardless()
        NSAnimationContext.runAnimationGroup { ctx in
            ctx.duration = 0.2
            panel.animator().alphaValue = 1
        }
        NSSound(named: NSSound.Name(s.sound))?.play()
        // Count down only until the pointer first touches the card; after that it waits for an answer.
        left = s.timeout
        Timer.scheduledTimer(withTimeInterval: 0.25, repeats: true) { [weak self] _ in
            guard let self, !self.paused, !self.typing, !self.touched else { return }
            self.left -= 0.25
            if self.left <= 30 { self.timerLabel?.stringValue = "\(Int(self.left.rounded(.up)))s" }
            if self.left <= 0 { self.emit(["action": "timeout"]) }
        }
    }
}

signal(SIGTERM) { _ in print("closed"); exit(0) }
let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let card = Card(parse())
app.delegate = card
app.run()
