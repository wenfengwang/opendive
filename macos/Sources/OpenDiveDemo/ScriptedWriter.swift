import OpenDiveCore

enum Prompt: String {
    case introduction = "Write two paragraphs about Open Skydive."
    case correction = "改成一句简短的中文。"

    var reply: String {
        switch self {
        case .introduction:
            """
            Open Skydive explores a way to guide your Mac by voice. You could start a draft and change direction while the first line is still appearing.

            If you take over, your edits should stay yours. Stopping the task should leave the draft exactly where you left it.
            """
        case .correction:
            "Open Skydive 让你用语音控制 Mac。"
        }
    }
}

struct ScriptedWriter: DraftModel {
    enum Failure: Error { case unknownPrompt }

    let delay: Duration

    init(delay: Duration = .milliseconds(50)) {
        self.delay = delay
    }

    func generate(
        _ request: DraftRequest,
        emit: @escaping @Sendable (String) async -> Void
    ) async throws {
        guard let prompt = Prompt(rawValue: request.instruction) else { throw Failure.unknownPrompt }
        let reply = prompt.reply
        let prefix = reply.hasPrefix(request.draft) ? request.draft : ""

        // The first delta replaces the previous draft, including when resuming mid-sentence.
        var rest = reply.dropFirst(prefix.count)
        try await Task.sleep(for: delay)
        await emit(prefix + rest.prefix(1))
        rest = rest.dropFirst()
        for character in rest {
            try await Task.sleep(for: delay)
            await emit(String(character))
        }
    }
}
