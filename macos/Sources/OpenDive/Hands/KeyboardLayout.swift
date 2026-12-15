import Carbon.HIToolbox
import Foundation
import OpenDiveCore
import os

/// What the user's keyboard settings mean for synthetic key presses.
@MainActor
enum KeyboardLayout {
    private static let log = Logger(subsystem: "ai.opendive.mac", category: "hands")
    /// Time for apps to notice an input source switch before keys arrive, and after.
    private static let switchSettle: Duration = .milliseconds(40)

    /// Key codes of the character keys on the current layout, so shortcuts follow the letters
    /// printed on the user's keys. Characters the layout lacks are left out.
    static func characterKeyCodes() -> [String: UInt16] {
        guard let source = TISCopyCurrentKeyboardLayoutInputSource()?.takeRetainedValue(),
              let pointer = TISGetInputSourceProperty(source, kTISPropertyUnicodeKeyLayoutData)
        else { return KeyCodes.usCharacters }
        let data = Unmanaged<CFData>.fromOpaque(pointer).takeUnretainedValue() as Data
        let keyboardType = UInt32(LMGetKbdType())

        var codes: [String: UInt16] = [:]
        data.withUnsafeBytes { raw in
            guard let layout = raw.baseAddress?.assumingMemoryBound(to: UCKeyboardLayout.self) else { return }
            for code in UInt16(0)..<128 {
                var deadKeys: UInt32 = 0
                var length = 0
                var chars = [UniChar](repeating: 0, count: 4)
                let status = UCKeyTranslate(
                    layout, code, UInt16(kUCKeyActionDown), 0, keyboardType,
                    OptionBits(kUCKeyTranslateNoDeadKeysBit), &deadKeys, chars.count, &length, &chars)
                guard status == noErr, length > 0 else { continue }
                let character = String(utf16CodeUnits: chars, count: length).lowercased()
                // The main keys have lower codes than the keypad, so the first one wins.
                if KeyNames.characters.contains(character), codes[character] == nil {
                    codes[character] = code
                }
            }
        }
        return codes
    }

    /// Runs `body` with an ASCII keyboard layout selected when an input method (Pinyin, Kana and
    /// so on) is active, so typed text is not captured into an input method's composition. The
    /// user's input source is restored afterwards, also when `body` throws.
    static func withPlainTyping<T>(_ body: () async throws -> T) async throws -> T {
        guard let current = TISCopyCurrentKeyboardInputSource()?.takeRetainedValue(),
              !isASCIICapable(current),
              let ascii = TISCopyCurrentASCIICapableKeyboardLayoutInputSource()?.takeRetainedValue(),
              TISSelectInputSource(ascii) == noErr
        else { return try await body() }

        log.debug("Switched to an ASCII layout for typing")
        func restore() async {
            try? await Task.sleep(for: switchSettle)
            if TISSelectInputSource(current) != noErr {
                log.error("Could not restore the user's input source")
            }
        }
        do {
            try await Task.sleep(for: switchSettle)
            let result = try await body()
            await restore()
            return result
        } catch {
            await restore()
            throw error
        }
    }

    private static func isASCIICapable(_ source: TISInputSource) -> Bool {
        guard let pointer = TISGetInputSourceProperty(source, kTISPropertyInputSourceIsASCIICapable) else { return true }
        return CFBooleanGetValue(Unmanaged<CFBoolean>.fromOpaque(pointer).takeUnretainedValue())
    }
}
