import Testing
@testable import OpenDiveCore

@Suite("Focus memory")
struct FocusMemoryTests {
    @Test func remembersTheLastOtherApp() {
        var memory = FocusMemory(ownProcess: 1)
        memory.activated(42)
        memory.activated(43)
        #expect(memory.appToRestore == 43)
    }

    @Test func ignoresOpenDiveItself() {
        var memory = FocusMemory(ownProcess: 1)
        memory.activated(42)
        memory.activated(1)
        #expect(memory.appToRestore == 42)
    }

    @Test func forgetsAnAppThatQuit() {
        var memory = FocusMemory(ownProcess: 1)
        memory.activated(42)
        memory.terminated(42)
        #expect(memory.appToRestore == nil)
    }

    @Test func anotherAppQuittingKeepsTheMemory() {
        var memory = FocusMemory(ownProcess: 1)
        memory.activated(42)
        memory.terminated(77)
        #expect(memory.appToRestore == 42)
    }

    @Test func startsEmpty() {
        #expect(FocusMemory(ownProcess: 1).appToRestore == nil)
    }
}
