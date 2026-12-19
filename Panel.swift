import AppKit
import SwiftUI

struct Snapshot: Decodable {
    let sections: [StorageSection]
    let settings: [Choice]
    let updated, configError: String
}

struct StorageSection: Decodable {
    let title, summary, tip: String
    let percent: String?
    let tint: WarningTint?
    let rows: [StorageRow]
}

struct WarningTint: Decodable {
    let light, dark: Int

    func color(_ scheme: ColorScheme) -> Color {
        let rgb = scheme == .dark ? dark : light
        return Color(red: Double(rgb >> 16) / 255, green: Double((rgb >> 8) & 255) / 255,
                     blue: Double(rgb & 255) / 255)
    }
}

struct CloudAccount: Decodable {
    enum Provider: String, Decodable { case icloud, googleDrive, rclone }

    let provider: Provider
    let executable, remote, backend: String?
    let canDisconnect: Bool?
}

struct StorageRow: Decodable {
    let name, meter, amount, image, tip: String
    let tint: WarningTint?
    let cloud: CloudAccount?
    let href: URL?
    let eject, reconnect: [String]?

    var hasAction: Bool { eject != nil || cloud != nil }
}

struct Choice: Decodable {
    let label: String
    let checked: Bool?
    let image: String?
    let args: [String]?
    let children: [Choice]?
}

let build = URL(fileURLWithPath: CommandLine.arguments[0]).standardizedFileURL.deletingLastPathComponent()
let script = build.deletingLastPathComponent().appendingPathComponent("cheekbar.5m.py")

func refresh() {
    var url = URLComponents(string: "swiftbar://refreshplugin")!
    // SwiftBar identifies an executable plugin by its resolved file path.
    url.queryItems = [URLQueryItem(name: "plugin", value: script.resolvingSymlinksInPath().path)]
    NSWorkspace.shared.open(url.url!)
}

func icon(_ base64: String) -> Image {
    let data = Data(base64Encoded: base64) ?? Data()
    let image = NSImage(data: data) ?? NSImage()
    image.isTemplate = true
    return Image(nsImage: image)
}

struct Choices: View {
    let items: [Choice]
    let select: ([String]) -> Void

    var body: some View {
        ForEach(items.indices, id: \.self) { index in
            let item = items[index]
            if let children = item.children {
                Menu(item.label) { Choices(items: children, select: select) }
            } else {
                Button { select(item.args ?? []) } label: {
                    HStack {
                        if item.checked == true { Image(systemName: "checkmark") }
                        if let image = item.image { icon(image) }
                        Text(item.label)
                    }
                }
            }
        }
    }
}

private enum Layout {
    static let row: CGFloat = 24
    static let header: CGFloat = 22
    static let inset: CGFloat = 6
    static let padding: CGFloat = 4
    static let iconWidth: CGFloat = 22
    static let iconGap: CGFloat = 5
    static let travel: CGFloat = 21
    static let separator: CGFloat = 5
    static let footer: CGFloat = 24
    static let radius: CGFloat = 13
}

struct DiskRow: View {
    // Use the property wrapper on Command Line Tools SDKs that omit the State macro plugin.
    private typealias HoverFlag = State<Bool>

    let row: StorageRow
    let nameWidth: CGFloat
    let open: () -> Void
    let select: ([String]) -> Void
    @Environment(\.accessibilityReduceMotion) private var reduced
    @Environment(\.colorScheme) private var scheme
    @HoverFlag private var inside = false
    @HoverFlag private var revealed = false
    @HoverFlag private var ready = false
    @HoverFlag private var overButton = false

    var body: some View {
        ZStack(alignment: .trailing) {
            Button(action: open) {
                HStack(spacing: 0) {
                    icon(row.image).resizable().interpolation(.none).frame(width: Layout.iconWidth, height: 14)
                        .padding(.trailing, Layout.iconGap)
                    Text(row.name).frame(width: nameWidth, alignment: .leading)
                    Text(row.meter).layoutPriority(1)
                        .padding(.trailing, row.hasAction && row.amount.isEmpty ? Layout.travel : 0)
                    Spacer(minLength: 6)
                    Text(row.amount).font(.system(size: 12, weight: .medium)).monospacedDigit()
                        .fixedSize().offset(x: revealed ? -Layout.travel : 0)
                }
                .lineLimit(1)
                .font(.custom("Menlo", size: 12))
                .foregroundStyle(row.tint?.color(scheme) ?? .primary)
                .padding(.horizontal, Layout.inset)
                .frame(height: Layout.row)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .help(row.tip.isEmpty ? row.name : row.name + " · " + row.tip)

            action
                .foregroundStyle(overButton ? Color.primary : Color.secondary)
                .animation(reduced ? nil : .easeOut(duration: 0.1), value: overButton)
                .opacity(revealed ? 1 : 0)
                .onHover { overButton = $0 }
                .allowsHitTesting(ready)
                .focusable(false)
        }
        .background(Color.accentColor.opacity(inside ? 0.12 : 0), in: RoundedRectangle(cornerRadius: 6))
        .contentShape(Rectangle())
        .onHover { hovered in
            withAnimation(reduced ? nil : .easeOut(duration: 0.1)) { inside = hovered }
        }
        // Leaving cancels a pending reveal, including when skimming several rows.
        .task(id: inside) {
            guard row.hasAction else { return }
            ready = false
            if inside {
                do { try await Task.sleep(for: .milliseconds(90)) } catch { return }
            }
            withAnimation(reduced ? nil : .easeOut(duration: inside ? 0.22 : 0.17)) {
                revealed = inside
                if !inside { overButton = false }
            }
            if inside {
                // The new target only takes over clicks after the amount has cleared it.
                if !reduced {
                    do { try await Task.sleep(for: .milliseconds(135)) } catch { return }
                }
                ready = true
            }
        }
    }

    private func symbol(_ name: String) -> some View {
        Image(systemName: name)
            .font(.system(size: 11))
            .frame(width: 24, height: Layout.row)
            .contentShape(Rectangle())
    }

    @ViewBuilder private var action: some View {
        if let args = row.eject {
            Button { select(args) } label: { symbol("eject.fill") }
                .buttonStyle(.plain)
                .help("Eject the entire disk containing " + row.name)
                .accessibilityLabel("Eject disk containing " + row.name)
        } else if let cloud = row.cloud {
            Menu {
                Button("Manage Account…") { manage(cloud) }
                if let remote = cloud.remote, let executable = cloud.executable {
                    Button("Reconnect…") {
                        openTerminal([executable, "config", "reconnect", remote])
                        NSApp.terminate(nil)
                    }
                    if cloud.canDisconnect == true, let backend = cloud.backend {
                        Button("Disconnect…", role: .destructive) {
                            select(["disconnect", remote, backend])
                        }
                    }
                }
                Divider()
                Button("Hide") { select(["hide", row.name]) }
            } label: { symbol("ellipsis") }
            .menuStyle(.borderlessButton)
            .menuIndicator(.hidden)
            .fixedSize()
            .accessibilityLabel("Account options for " + row.name)
            .help("Account options for " + row.name)
        }
    }
}

struct StorageMenu: View {
    @Environment(\.colorScheme) private var scheme
    let data: Snapshot
    let select: ([String]) -> Void
    let open: (StorageRow) -> Void
    let maxHeight: CGFloat
    let nameWidth: CGFloat
    let width: CGFloat

    init(data: Snapshot, maxHeight: CGFloat, select: @escaping ([String]) -> Void,
         open: @escaping (StorageRow) -> Void) {
        self.data = data
        self.select = select
        self.open = open
        self.maxHeight = maxHeight - (data.configError.isEmpty ? 0 : 28)
        let rows = data.sections.flatMap(\.rows)
        let font = NSFont(name: "Menlo", size: 12) ?? .monospacedSystemFont(ofSize: 12, weight: .regular)
        let sizes = NSFont.monospacedDigitSystemFont(ofSize: 12, weight: .medium)
        func measure(_ text: String, _ font: NSFont) -> CGFloat {
            ceil((text as NSString).size(withAttributes: [.font: font]).width)
        }
        nameWidth = min(155, (rows.map { measure($0.name, font) }.max() ?? 0) + 7)
        // Reserve button travel once, so hovering never resizes the panel.
        let columns = rows.map { row in
            let gap = row.hasAction ? Layout.travel + 6 : 6
            return min(135, measure(row.meter, font)) + measure(row.amount, sizes) + gap
        }.max() ?? 0
        let fixed = 2 * (Layout.padding + Layout.inset) + Layout.iconWidth + Layout.iconGap
        width = max(258, fixed + nameWidth + columns)
    }

    var body: some View {
        VStack(spacing: 0) {
            ScrollView {
                VStack(spacing: 0) {
                    ForEach(data.sections.indices, id: \.self) { index in
                        let section = data.sections[index]
                        if index > 0 { Divider().padding(.horizontal, Layout.inset).frame(height: Layout.separator) }
                        Button { select([]) } label: {
                            HStack(spacing: 0) {
                                Text(section.title).font(.system(size: 12, weight: .semibold))
                                Text(section.summary).foregroundStyle(.secondary)
                                    .lineLimit(1).minimumScaleFactor(0.87)
                                Spacer(minLength: 4)
                                Text(section.percent ?? "").fixedSize()
                                    .foregroundStyle(section.tint?.color(scheme) ?? .secondary)
                            }
                            .font(.system(size: 11)).monospacedDigit()
                            .padding(.horizontal, Layout.inset).frame(height: Layout.header).contentShape(Rectangle())
                        }
                        .buttonStyle(.plain).help(section.tip)
                        ForEach(section.rows.indices, id: \.self) { i in
                            let row = section.rows[i]
                            DiskRow(row: row, nameWidth: nameWidth, open: { open(row) }, select: select)
                        }
                    }
                }
            }
            .scrollBounceBehavior(.basedOnSize)
            .frame(height: min(maxHeight - 60, contentHeight))
            if !data.configError.isEmpty {
                Button("Config file error · Click to fix") { select(["edit"]) }
                    .foregroundStyle(.red).help(data.configError)
            }
            Divider().padding(.horizontal, Layout.inset).frame(height: Layout.separator)
            HStack {
                Menu { Choices(items: data.settings, select: select) } label: {
                    Label("Settings", systemImage: "gearshape")
                }
                .menuStyle(.borderlessButton).controlSize(.small).fixedSize()
                Spacer()
                Button { select([]) } label: {
                    Label("Refresh", systemImage: "arrow.clockwise")
                }
                .buttonStyle(.plain).help("Updated " + data.updated)
            }
            .font(.system(size: 12)).padding(.horizontal, Layout.inset).frame(height: Layout.footer)
        }
        .padding(Layout.padding).frame(width: width)
        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: Layout.radius))
        .overlay(RoundedRectangle(cornerRadius: Layout.radius).strokeBorder(.primary.opacity(0.09)))
    }

    private var contentHeight: CGFloat {
        let rows = data.sections.reduce(0) { $0 + $1.rows.count }
        let sections = data.sections.count
        return CGFloat(rows) * Layout.row + CGFloat(sections) * Layout.header
            + CGFloat(max(0, sections - 1)) * Layout.separator
    }
}

final class Panel: NSPanel {
    override var canBecomeKey: Bool { true }
    override func cancelOperation(_ sender: Any?) { NSApp.terminate(nil) }
}

func present(_ data: Snapshot) {
    let anchor = NSEvent.mouseLocation
    guard let screen = NSScreen.screens.first(where: { $0.frame.contains(anchor) }) ?? NSScreen.main else {
        NSApp.terminate(nil)
        return
    }
    let bounds = screen.visibleFrame.insetBy(dx: 5, dy: 4)
    let panel = Panel(contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel],
                      backing: .buffered, defer: false)
    panel.isOpaque = false
    panel.backgroundColor = .clear
    panel.hasShadow = true
    panel.level = .popUpMenu
    panel.collectionBehavior = [.moveToActiveSpace, .fullScreenAuxiliary]
    panel.hidesOnDeactivate = false
    panel.isReleasedWhenClosed = false

    func select(_ args: [String]) {
        panel.orderOut(nil)
        if !args.isEmpty {
            let process = Process()
            process.executableURL = script
            process.arguments = args.map { $0.addingPercentEncoding(withAllowedCharacters: .alphanumerics)! }
            do {
                try process.run()
                process.waitUntilExit()
            } catch {
                NSAlert(error: error).runModal()
            }
        }
        refresh()
        NSApp.terminate(nil)
    }

    func open(_ row: StorageRow) {
        if let url = row.href {
            NSWorkspace.shared.open(url)
        } else if let command = row.reconnect {
            openTerminal(command)
        } else {
            select([])
            return
        }
        NSApp.terminate(nil)
    }

    let view = NSHostingView(rootView: StorageMenu(data: data, maxHeight: bounds.height, select: select, open: open))
    panel.contentView = view
    let size = view.fittingSize
    let left = max(bounds.minX, min(anchor.x - size.width / 2, bounds.maxX - size.width))
    panel.setFrame(NSRect(x: round(left), y: bounds.maxY - size.height,
                          width: size.width, height: size.height), display: false)
    NSEvent.addGlobalMonitorForEvents(matching: [.leftMouseDown, .rightMouseDown, .otherMouseDown]) { _ in
        if panel.isVisible { NSApp.terminate(nil) }
    }
    panel.makeKeyAndOrderFront(nil)
}

func manage(_ cloud: CloudAccount) {
    let workspace = NSWorkspace.shared
    switch cloud.provider {
    case .icloud:
        workspace.open(URL(string: "x-apple.systempreferences:com.apple.systempreferences.AppleIDSettings")!)
    case .googleDrive:
        if let app = workspace.urlForApplication(withBundleIdentifier: "com.google.drivefs") {
            workspace.open(app)
        } else {
            workspace.open(URL(string: "https://support.google.com/drive/answer/13470231")!)
        }
    case .rclone:
        if cloud.backend == "dropbox" {
            workspace.open(URL(string: "https://www.dropbox.com/account/connected_apps")!)
        } else if let executable = cloud.executable {
            openTerminal([executable, "config"])
        }
    }
    NSApp.terminate(nil)
}

func openTerminal(_ args: [String]) {
    let file = build.appendingPathComponent(UUID().uuidString + ".command")
    let command = args.map { "'" + $0.replacingOccurrences(of: "'", with: "'\\''") + "'" }.joined(separator: " ")
    let contents = "#!/bin/sh\nrm -f \"$0\"\nexec " + command + "\n"
    do {
        try contents.write(to: file, atomically: true, encoding: .utf8)
        try FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: file.path)
        NSWorkspace.shared.open(file)
    } catch {
        NSAlert(error: error).runModal()
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
do {
    let snapshot = try JSONDecoder().decode(Snapshot.self, from: Data(contentsOf: build.appendingPathComponent("menu.json")))
    DispatchQueue.main.async { present(snapshot) }
    app.run()
} catch {
    refresh()
    NSLog("Cheekbar could not load the panel snapshot: %@", error.localizedDescription)
}
