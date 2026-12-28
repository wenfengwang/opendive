// swift modes.swift: the sizes that this screen can have. With two numbers, such as 1920 1080, it takes that size for good.
import CoreGraphics

let screen = CGMainDisplayID()
let all = CGDisplayCopyAllDisplayModes(screen, [kCGDisplayShowDuplicateLowResolutionModes: kCFBooleanTrue] as CFDictionary) as! [CGDisplayMode]
let now = CGDisplayCopyDisplayMode(screen)!
print("now", now.width, now.height, "pixels", now.pixelWidth, now.pixelHeight, now.refreshRate)
for mode in all { print(mode.width, mode.height, "pixels", mode.pixelWidth, mode.pixelHeight, mode.refreshRate, mode.isUsableForDesktopGUI()) }
if CommandLine.arguments.count == 3, let width = Int(CommandLine.arguments[1]), let height = Int(CommandLine.arguments[2]) {
    guard let mode = all.first(where: { $0.width == width && $0.height == height && $0.pixelWidth == width && $0.isUsableForDesktopGUI() }) else { print("no such size"); exit(1) }
    var change: CGDisplayConfigRef?
    CGBeginDisplayConfiguration(&change)
    CGConfigureDisplayWithDisplayMode(change, screen, mode, nil)
    print("changed", CGCompleteDisplayConfiguration(change, .permanently) == .success)
}
