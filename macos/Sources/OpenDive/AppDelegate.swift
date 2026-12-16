import AppKit
import OpenDiveCore

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate {
    private var controller: PanelController!
    private var statusItem: NSStatusItem!
    private let settings = SettingsController()
    private var runner: LiveSessionRunner?
    private var startup: Task<Void, Never>?
    private var shutdown: Task<Void, Never>?

    func applicationDidFinishLaunching(_ notification: Notification) {
        controller = PanelController()
        controller.openSettings = { [weak self] in self?.openSettings() }
        controller.onStartRequested = { [weak self] in self?.startSession() }
        controller.onPhaseChange = { [weak self] phase in
            guard let self else { return }
            if phase == .toWindow || phase == .hidden { self.endSession() }
            self.refreshStatusItem()
        }
        settings.onClose = { [weak self] in
            guard let self, self.controller.phase.shouldYieldAfterSettings(
                isActive: NSApp.isActive, hasKeyWindow: NSApp.keyWindow != nil
            ) else { return }
            NSApp.deactivate()
        }

        NSApp.mainMenu = makeMainMenu()
        makeStatusItem()
        controller.showWindow()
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
        switch controller.phase.menuAction(hasRunner: runner != nil) {
        case .stop:
            menu.addItem(item("Stop Session", #selector(stopSession)))
        case .reopen:
            menu.addItem(item("Open OpenDive", #selector(reopen)))
        case .start:
            menu.addItem(item("Start Session", #selector(startSession)))
        case .cancelPreparation:
            menu.addItem(item("Cancel Session Start", #selector(stopSession)))
        case nil:
            break
        }
        if !menu.items.isEmpty { menu.addItem(.separator()) }
        menu.addItem(item("Settings…", #selector(openSettingsAction)))
        menu.addItem(item("Quit OpenDive", #selector(NSApplication.terminate(_:)), target: NSApp))
    }

    private func item(_ title: String, _ action: Selector, key: String = "", target: AnyObject? = nil) -> NSMenuItem {
        let item = NSMenuItem(title: title, action: action, keyEquivalent: key)
        item.target = target ?? self
        return item
    }

    @objc private func startSession() {
        guard runner == nil, controller.phase == .window else { return }
        let runner = LiveSessionRunner(panel: controller, auth: ChatGPTAuth())
        runner.onFailure = { [weak self, weak runner] message in
            guard let self, let runner, self.runner === runner else { return }
            self.failSession(message)
        }
        self.runner = runner
        controller.setPreparing(true)
        let previousShutdown = shutdown
        startup = Task {
            await previousShutdown?.value
            await SessionStartup.run(
                prepare: { try await runner.prepare() },
                showBar: {
                    settings.close()
                    controller.start()
                    await controller.waitForTransition()
                    return controller.phase == .bar && controller.barWindow.isVisible
                },
                startCapture: { try await runner.start() },
                restoreLauncher: {
                    guard self.runner === runner else { return false }
                    if controller.machine.isInSession {
                        controller.stop()
                        await controller.waitForTransition()
                    } else {
                        endSession()
                    }
                    return self.runner == nil && controller.phase == .window
                },
                showError: { settings.show(message: $0.localizedDescription) }
            )
        }
    }

    private func failSession(_ message: String) {
        if controller.machine.isInSession {
            controller.stop()
        }
        endSession()
        controller.showNotice("Session ended: \(message)")
    }

    private func endSession() {
        guard let session = runner else { return }
        runner = nil
        controller.setPreparing(false)
        let starting = startup
        startup = nil
        starting?.cancel()
        session.stop()
        shutdown = Task {
            await starting?.value
            await session.finish()
        }
    }

    func applicationWillTerminate(_ notification: Notification) {
        endSession()
    }

    private func openSettings() {
        if !controller.machine.isInSession { endSession() }
        settings.show()
    }

    @objc private func stopSession() {
        if controller.machine.isInSession { controller.stop() } else { endSession() }
    }
    @objc private func reopen() { controller.reopen() }
    @objc private func closeWindow() {
        if settings.isKeyWindow { settings.close() } else { controller.close() }
    }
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

        let editItem = NSMenuItem()
        let editMenu = NSMenu(title: "Edit")
        editMenu.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = editMenu
        main.addItem(editItem)

        let windowItem = NSMenuItem()
        let windowMenu = NSMenu(title: "Window")
        windowMenu.addItem(item("Close", #selector(closeWindow), key: "w"))
        windowItem.submenu = windowMenu
        main.addItem(windowItem)

        return main
    }
}
