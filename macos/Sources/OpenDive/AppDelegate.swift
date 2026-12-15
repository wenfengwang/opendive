import AppKit
import OpenDiveCore
import SwiftUI

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate {
    private var controller: PanelController!
    private var statusItem: NSStatusItem!
    private var settingsWindow: NSWindow?

    func applicationDidFinishLaunching(_ notification: Notification) {
        controller = PanelController()
        controller.openSettings = { [weak self] in self?.openSettings() }
        controller.onPhaseChange = { [weak self] _ in self?.refreshStatusItem() }

        NSApp.mainMenu = makeMainMenu()
        makeStatusItem()
        controller.showWindow()
        #if DEBUG
        DebugScript.run(on: controller) { [weak self] in self?.controller.setBarHovered($0) }
        #endif
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        controller.reopen()
        return true
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    // MARK: Menu bar item

    private func makeStatusItem() {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        let menu = NSMenu()
        menu.delegate = self
        statusItem.menu = menu
        refreshStatusItem()
    }

    private func refreshStatusItem() {
        let inSession = controller.machine.isInSession
        let image = NSImage(systemSymbolName: inSession ? "circle.fill" : "circle", accessibilityDescription: "OpenDive")
        image?.isTemplate = true
        statusItem.button?.image = image
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()
        switch controller.phase {
        case .bar, .toBar:
            menu.addItem(item("Stop Session", #selector(stopSession)))
        case .hidden:
            menu.addItem(item("Open OpenDive", #selector(reopen)))
        case .window, .toWindow:
            menu.addItem(item("Start Session", #selector(startSession)))
        }
        menu.addItem(.separator())
        menu.addItem(item("Settings…", #selector(openSettingsAction)))
        menu.addItem(item("Quit OpenDive", #selector(NSApplication.terminate(_:)), target: NSApp))
    }

    private func item(_ title: String, _ action: Selector, key: String = "", target: AnyObject? = nil) -> NSMenuItem {
        let item = NSMenuItem(title: title, action: action, keyEquivalent: key)
        item.target = target ?? self
        return item
    }

    @objc private func startSession() { controller.start() }
    @objc private func stopSession() { controller.stop() }
    @objc private func reopen() { controller.reopen() }
    @objc private func closeWindow() { controller.close() }
    @objc private func openSettingsAction() { openSettings() }

    // MARK: Main menu

    private func makeMainMenu() -> NSMenu {
        let main = NSMenu()

        let appItem = NSMenuItem()
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "About OpenDive", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        appMenu.addItem(.separator())
        appMenu.addItem(item("Settings…", #selector(openSettingsAction), key: ","))
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Hide OpenDive", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        appMenu.addItem(withTitle: "Quit OpenDive", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = appMenu
        main.addItem(appItem)

        let windowItem = NSMenuItem()
        let windowMenu = NSMenu(title: "Window")
        windowMenu.addItem(item("Close", #selector(closeWindow), key: "w"))
        windowItem.submenu = windowMenu
        main.addItem(windowItem)

        return main
    }

    // MARK: Settings

    private func openSettings() {
        if settingsWindow == nil {
            let window = NSWindow(
                contentRect: NSRect(x: 0, y: 0, width: 420, height: 220),
                styleMask: [.titled, .closable],
                backing: .buffered,
                defer: false
            )
            window.title = "Settings"
            window.isReleasedWhenClosed = false
            window.contentView = NSHostingView(rootView: SettingsView())
            window.center()
            settingsWindow = window
        }
        settingsWindow?.makeKeyAndOrderFront(nil)
        NSApp.activate()
    }
}

struct SettingsView: View {
    var body: some View {
        VStack(spacing: 8) {
            Text("Settings")
                .font(.system(size: 15, weight: .semibold))
            Text("Settings aren't designed yet.")
                .font(.system(size: 13))
                .foregroundStyle(Theme.secondaryInk)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}
